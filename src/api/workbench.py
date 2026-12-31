"""Local React workbench, existing engine API, and isolated refinement downloads."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from lxml.etree import XMLSyntaxError
from pptx import Presentation
from pptx.exc import PackageNotFoundError
from pydantic import TypeAdapter, ValidationError
import pymupdf

from src.api.actual_ppt import bundle_files
from src.api.hybrid import hybrid_routes
from src.api.prompt_scope import scope_routes
from src.api.main import (
    _pptx_bundle_response, _register_exception_handlers, _sanitize_sop_id, _sanitize_upload_filename,
    app as engine, ingest_sop_pdf,
)
from src.api.visual_training_artifacts import DECK, VALIDATION, _previews, make_visual_review
from src.core.config import Settings, get_settings
from src.core.schemas import SUBCATEGORY_NAMES, SubcategoryCode
from src.core.source_visuals import VisualRegionReview
from src.first_stage.pdf_inventory import SourceInventoryError, extract_pdf_inventory
from src.ingestion.parser import collect_annexure_criteria
from src.ingestion.source_visuals import bind_source_visuals, extract_source_visual_inventory
from src.ppt_builder.full_sop_refinement import refine_verified_deck
from src.ppt_builder.visual_design_director import request_rankings
from src.prompt_engine.eligibility import evaluate_eligibility
from src.validation.pptx_render import _renderer, inspect_rendered_deck
from src.validation.source_grounding_gate import validate_source_grounding

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
app = FastAPI(title="SOP Training Workbench", docs_url=None, redoc_url=None, openapi_url=None)
_register_exception_handlers(app)
workbench_routes = APIRouter()


def _json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")


def _digest(content: bytes) -> str:
    return sha256(content).hexdigest()


def _comparison_deck(upload: UploadFile | None, digest: str | None, source_hash: str) -> bytes | None:
    if upload is None and not digest:
        return None
    if upload is None or not re.fullmatch(r"[a-fA-F0-9]{64}", digest or ""):
        raise HTTPException(422, "Supply both the previous verified PowerPoint and its SHA-256 digest.")
    data = upload.file.read()
    if _digest(data) != digest.lower():
        raise HTTPException(422, "The previous PowerPoint does not match its supplied SHA-256 digest.")
    try:
        deck = Presentation(BytesIO(data))
        notes = {token for slide in deck.slides if slide.has_notes_slide
                 for token in slide.notes_slide.notes_text_frame.text.split()}
    except (ValueError, OSError, KeyError, BadZipFile, XMLSyntaxError, PackageNotFoundError) as exc:
        raise HTTPException(422, "The previous file is not a readable PowerPoint.") from exc
    if deck.core_properties.subject != "REVIEW REQUIRED" or source_hash not in notes:
        raise HTTPException(422, "The previous PowerPoint must be a review deck for the exact original PDF revision.")
    return data


@workbench_routes.get("/workbench/status")
def status(settings: Settings = Depends(get_settings)) -> dict:
    return {
        "ai_configured": bool(settings.llm_api_key.strip()),
        "external_powerpoint_configured": bool(settings.ppt_api_url and settings.ppt_api_key),
        "libreoffice_available": bool(_renderer(settings.pptx_render_executable)),
        "refinement_categories": SUBCATEGORY_NAMES,
    }


@workbench_routes.post("/workbench/refine")
def refine(
    file: UploadFile = File(...),
    visual_review: str | None = Form(default=None),
    previous: UploadFile | None = File(default=None),
    previous_sha256: str | None = Form(default=None),
    ai_ranking: bool = Query(default=False),
    verified_category: SubcategoryCode | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Refine a verified full-SOP baseline in a request-local directory."""
    filename = _sanitize_upload_filename(file.filename)
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(422, "Upload the original SOP as a PDF.")
    settings = settings.model_copy(update={"allow_unapproved_draft_review": False})
    if ai_ranking and not settings.llm_api_key.strip():
        raise HTTPException(503, "AI ranking requires a configured model provider.")
    if not _renderer(settings.pptx_render_executable):
        raise HTTPException(503, "Full-SOP refinement requires LibreOffice rendering.")
    try:
        reviews = TypeAdapter(tuple[VisualRegionReview, ...]).validate_json(visual_review) if visual_review else ()
    except ValidationError as exc:
        raise HTTPException(422, "Invalid visual-region review JSON.") from exc
    with TemporaryDirectory(prefix="sop_workbench_") as temporary:
        work = Path(temporary)
        source = work / filename
        with source.open("wb") as target:
            shutil.copyfileobj(file.file, target)
        captured = []
        try:
            parsed = ingest_sop_pdf(source, settings, asset_directory=work / "assets", source_visuals=captured,
                                    reviews=reviews, separate_reviewed_figure_text=True)
            package = extract_pdf_inventory(parsed, settings, verified_category=verified_category)
        except SourceInventoryError as exc:
            raise HTTPException(422, str(exc)) from exc
        evaluate_eligibility(package, settings)
        meta = package.document_metadata
        if meta.source_sha256 != _digest(source.read_bytes()):
            raise HTTPException(422, "The parsed revision differs from the uploaded PDF.")
        prior = _comparison_deck(previous, previous_sha256, meta.source_sha256)
        grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                              verify_claims=True, verify_sequence=True)
        inventory = (bind_source_visuals(package, meta.source_sha256, captured)
                     if settings.ingestion_provider == "pdf_reader" or not grounding.passed else
                     extract_source_visual_inventory(source, package, work / "assets" / "original", reviews))
        criteria = collect_annexure_criteria(parsed, package.annexures) if grounding.passed else ()
        baseline = make_visual_review(parsed, package, grounding, inventory, criteria, source, work, settings,
                                      ai_requested=False, stage_times={})
        report = json.loads(baseline[VALIDATION])
        stem = _sanitize_sop_id(meta.sop_id)
        if (DECK not in baseline or not report["automated_checks_passed"] or report["render_status"] != "passed"
                or grounding.status != "PASS" or any(claim.status != "verified" for claim in grounding.claim_evidence)):
            baseline.pop(DECK, None)
            report.update(automated_checks_passed=False, status="failed", pptx_sha256=None)
            report["issues"].append({"severity": "error", "code": "REFINEMENT_BASELINE",
                                     "message": "Refinement requires strict source and LibreOffice verification."})
            baseline[VALIDATION] = _json(report)
            return _pptx_bundle_response(bundle_files(baseline), stem)

        telemetry = []

        def advise(catalog):
            proposals, records = request_rankings((catalog,), settings)
            telemetry.extend(records)
            return proposals.get(catalog.evidence.inputs.case_id)

        before = baseline["RENDERED_DECK.pdf"]
        if prior:
            rendered = work / "previous"
            if inspect_rendered_deck(prior, rendered, settings.pptx_render_executable)[0] != "passed":
                raise HTTPException(422, "The previous PowerPoint did not pass LibreOffice verification.")
            before = (rendered / "training.pdf").read_bytes()
        try:
            result = refine_verified_deck(baseline, grounding, work, settings, previous=prior,
                                          advisory=advise if ai_ranking else None)
        except ValueError as exc:
            raise HTTPException(422, f"Refinement verification withheld the PowerPoint. {exc}") from exc
        # Keep the baseline reports with their original checksums and identify the refined run separately.
        artifacts = {f"baseline/{name}": value for name, value in baseline.items() if name.endswith(".json")}
        summary = {key: report[key] for key in (
            "sop_id", "version", "source_filename", "source_sha256", "source_pages", "requirements",
            "verified_requirements", "source_visuals", "approval", "validation_status", "grounding",
        )}
        summary.update(presentation_mode="refined", status="manual_review_required", automated_checks_passed=True,
                       render_status="passed", slide_count=len(result.pages), pptx_sha256=_digest(result.content),
                       refinement_comparison="previous_verified_deck" if prior else "verified_baseline",
                       issues=[issue for issue in report["issues"] if issue["code"] == "original_artwork_small"])
        _, previews = _previews(result.pdf, len(result.pages))
        artifacts.update(previews)
        artifacts.update({
            f"{stem}_TRAINING_REFINED.pptx": result.content,
            "FINAL_VALIDATION_REPORT.json": _json(summary),
            "SOURCE_INVENTORY.json": baseline["SOURCE_INVENTORY.json"],
            "SOURCE_TO_REFINED_SLIDE_CROSSWALK.json": _json(result.crosswalk),
            "REFINEMENT_DECISIONS.json": _json(result.pages),
            "BASELINE_PREVIEW.pdf": before,
        })
        with pymupdf.open(stream=before, filetype="pdf") as original, pymupdf.open(stream=result.pdf, filetype="pdf") as after:
            for row, old, new in zip(result.pages, original, after, strict=True):
                if row["disposition"] == "incumbent" and old.get_pixmap().samples == new.get_pixmap().samples:
                    continue
                # Both source pages come from the LibreOffice verification runs.
                with pymupdf.open() as joined:
                    page = joined.new_page(width=old.rect.width + new.rect.width, height=max(old.rect.height, new.rect.height))
                    page.show_pdf_page(pymupdf.Rect(0, 0, old.rect.width, old.rect.height), original, old.number)
                    page.show_pdf_page(pymupdf.Rect(old.rect.width, 0, page.rect.width, new.rect.height), after, new.number)
                    artifacts[f"comparisons/{row['slide']:03}.png"] = page.get_pixmap(alpha=False).tobytes("png")
        if ai_ranking:
            artifacts["ADVISORY_PROVIDER_TELEMETRY.json"] = _json(telemetry)
        return _pptx_bundle_response(bundle_files(artifacts), stem)


def _library() -> dict:
    evidence = ROOT / "output/refined_sop_training_evidence/3aff2c1871fc4076bf2b5c5ac8a9a97e"
    pilot = ROOT / "samples/output/phase10g03_pilot"
    correction = ROOT / "samples/output/phase10g03_corrections/runs/dc546f7700d6416f8b77d5f966f12e2d"
    entries = {}
    for id_, sop_id, title in (("engineering", "SOP-ENG-047", "Engineering training"),
                               ("warehouse", "SOP-WH-082", "Warehouse training")):
        case = evidence / sop_id
        entries[id_] = (title, sop_id, {
            "Refined PowerPoint": ROOT / f"output/refined_sop_training/{sop_id}_TRAINING_REFINED.pptx",
            "Original training PowerPoint": ROOT / f"output/final_sop_training/{sop_id}_TRAINING_REVIEW.pptx",
            "LibreOffice preview": case / "RENDERED_DECK.pdf",
            "Source crosswalk": case / "SOURCE_TO_REFINED_SLIDE_CROSSWALK.json",
            "Refinement decisions": case / "REFINEMENT_DECISIONS.json",
            "Validation report": case / VALIDATION,
            **{f"Slide {path.stem} comparison": path for path in sorted((case / "COMPARISONS").glob("*.png"))},
        })
    entries["pilot"] = ("Blinded review packet", "Phase 10G0.3", {
        "Blinded packet and scorecard": pilot / "BLINDED_REVIEW.zip",
    })
    entries["corrections"] = ("Visual design corrections", "Phase 10G0.3", {
        "Correction report": ROOT / "docs/PHASE_10G03_CORRECTION_REPORT.md",
        "Corrected PowerPoint": correction / "CORRECTED_REVIEW_SLIDES.pptx",
        "LibreOffice preview": correction / "RENDERED_DECK.pdf",
        "Saved and rendered validation": correction / "SAVED_AND_RENDERED_VALIDATION.json",
        "Relationship audit": correction / "RELATIONSHIP_AUDIT.json",
        "Source crosswalk": correction / "SOURCE_TO_VISUAL_CROSSWALK.json",
        **{f"{path.stem} comparison": path for path in sorted((correction / "COMPARISONS").glob("*.png"))},
    })
    return entries


def _available(path: Path) -> bool:
    return path.resolve() == path and path.is_file()


def _file_id(label: str) -> str:
    return label.casefold().replace(" ", "-")


@workbench_routes.get("/workbench/library")
def library() -> list[dict]:
    return [{"id": key, "title": title, "reference": reference, "status": "REVIEW REQUIRED",
             "files": [{"label": label, "type": path.suffix[1:], "url": f"/workbench/library/{key}/{_file_id(label)}"}
                       for label, path in files.items() if _available(path)]}
            for key, (title, reference, files) in _library().items()]


@workbench_routes.api_route("/workbench/library/{entry}/{file_id}", methods=["GET", "HEAD"])
def download(entry: str, file_id: str) -> FileResponse:
    entries = _library()
    candidates = entries[entry][2] if entry in entries else {}
    path = next((path for label, path in candidates.items() if _file_id(label) == file_id), None)
    if path is None or not _available(path):
        raise HTTPException(404, "Review artifact unavailable.")
    return FileResponse(path, filename=path.name,
                        content_disposition_type="inline" if path.suffix in {".pdf", ".png"} else "attachment",
                        headers={"X-Content-Type-Options": "nosniff"})


workbench_routes.include_router(hybrid_routes)
workbench_routes.include_router(scope_routes)
api_app = FastAPI(title="SOP Training Workbench API", docs_url=None, redoc_url=None, openapi_url=None)
_register_exception_handlers(api_app)
api_app.include_router(workbench_routes)
api_app.mount("/", engine)


@app.get("/", include_in_schema=False)
def frontend() -> FileResponse:
    if not (FRONTEND / "dist/main.js").is_file():
        raise HTTPException(503, "Build the workbench with npm --prefix frontend run build.")
    return FileResponse(FRONTEND / "index.html")


app.include_router(workbench_routes)
app.mount("/assets", StaticFiles(directory=FRONTEND / "dist", check_dir=False), name="frontend-assets")
app.mount("/", engine)
