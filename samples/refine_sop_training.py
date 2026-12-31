"""Generate and compare complete source-grounded SOP training presentations."""

from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.api.main import ingest_sop_pdf
from src.api.visual_training_artifacts import DECK, VALIDATION, _previews, make_visual_review
from src.core.config import Settings
from src.first_stage import pdf_inventory
from src.first_stage.classifier import load_category_template
from src.ingestion.parser import collect_annexure_criteria
from src.ingestion.source_visuals import bind_source_visuals
from src.ppt_builder.full_sop_refinement import refine_verified_deck, slide_signature
from src.ppt_builder.visual_design_director import request_rankings
from src.prompt_engine.eligibility import evaluate_eligibility
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import validate_source_grounding


ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "samples" / "output"
OUTPUT = ROOT / "output"


def _sha(data):
    return sha256(data).hexdigest()


def _json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _protected():
    directories = [p for p in ARTIFACTS.iterdir() if p.is_dir() and (
        p.name == "actual_ppt" or p.name == "phase9_acceptance" or p.name.startswith("phase10"))]
    directories += [p for p in OUTPUT.glob("*sop_training*") if p.is_dir()
                    and not p.name.startswith(("refined_sop_training", "."))]
    paths = [item for directory in directories for item in directory.rglob("*")
             if item.is_file() and not item.name.startswith("~$")]
    paths += [ROOT / name for name in ("src/api/main.py",
                                       "src/validation/source_grounding_gate.py",
                                       "src/validation/visual_pptx.py", "src/validation/visual_spec.py")]
    return {p.relative_to(ROOT).as_posix(): _sha(p.read_bytes()) for p in paths}


def _generate(source, category, temporary, settings):
    captured = []
    parsed = ingest_sop_pdf(source, settings, asset_directory=temporary / "assets",
                            source_visuals=captured, separate_reviewed_figure_text=True)
    if category:
        # The route takes the supplied classification only; all text and evidence are freshly read.
        with patch.object(pdf_inventory, "classify_sop", return_value=load_category_template(category).classification):
            package = pdf_inventory.extract_pdf_inventory(parsed, settings)
    else:
        package = pdf_inventory.extract_pdf_inventory(parsed, settings)
    evaluate_eligibility(package, settings)
    meta = package.document_metadata
    if meta.source_sha256 != _sha(source.read_bytes()):
        raise ValueError("The parsed revision differs from the supplied original.")
    grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                         verify_claims=True, verify_sequence=True)
    if (not grounding.passed or not grounding.strict_mode or grounding.status != "PASS" or
            any(claim.status != "verified" for claim in grounding.claim_evidence)):
        raise ValueError(f"Strict source grounding withheld {meta.sop_id}: {grounding.model_dump_json()}")
    visual = bind_source_visuals(package, meta.source_sha256, captured)
    files = make_visual_review(parsed, package, grounding, visual,
                               collect_annexure_criteria(parsed, package.annexures), source, temporary,
                               settings, ai_requested=False, stage_times={})
    report = json.loads(files[VALIDATION])
    if DECK not in files or not report["automated_checks_passed"] or report["render_status"] != "passed":
        raise ValueError(f"The full document did not pass its Phase 10F baseline: {report['issues']}")
    return meta, grounding, files, report


def _prior_decks(choices):
    prior = {}
    for expected, file in choices:
        data = Path(file).read_bytes()
        if _sha(data) != expected.casefold():
            raise ValueError(f"Prior verified deck digest differs: {file}")
        deck = Presentation(BytesIO(data))
        source_hashes = {
            token
            for slide in deck.slides if slide.has_notes_slide
            for token in slide.notes_slide.notes_text_frame.text.split()
            if len(token) == 64 and all(c in "abcdef0123456789" for c in token)
        }
        if deck.core_properties.subject != "REVIEW REQUIRED" or not source_hashes:
            raise ValueError("The comparison must be a verified review deck with source notes.")
        for digest in source_hashes:
            if digest in prior and prior[digest] != data:
                raise ValueError("Several prior decks claim the same source digest.")
            prior[digest] = data
    return prior


def _metrics(content):
    deck = Presentation(BytesIO(content))
    counts = Counter()
    for slide in deck.slides:
        shapes = tuple(slide.shapes)
        lines = sum(sh.shape_type == MSO_SHAPE_TYPE.LINE for sh in shapes)
        counts["diagram_slides"] += bool(lines)
        counts["connectors"] += lines
        counts["source_pictures"] += sum(sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in shapes)
        text = [sh for sh in shapes if sh.has_text_frame and "/text/" in sh.name]
        counts["text_heavy_slides"] += sum(len(sh.text.split()) for sh in text) > 65
        area = sum(sh.width.inches * sh.height.inches for sh in text)
        counts["sparse_text_pages"] += bool(text) and area < 16
        for sh in shapes:
            if sh.has_table:
                counts["editable_tables"] += 1
                counts["technical_rows"] += len(sh.table.rows) - 1
                counts["tables_below_18pt"] += any(
                    p.font.size and p.font.size.pt < 18 for row in tuple(sh.table.rows)[1:] for cell in tuple(row.cells)[:-1]
                    for p in cell.text_frame.paragraphs if p.text)
    return {"slide_count": len(deck.slides), **counts}


def _compare(baseline, refined, before_pdf, after_pdf, artifacts, records):
    from PIL import Image, ImageDraw, ImageFont

    left, right = Presentation(BytesIO(baseline)), Presentation(BytesIO(refined))
    comparisons = []
    artifacts.mkdir()
    with pymupdf.open(stream=before_pdf) as old, pymupdf.open(stream=after_pdf) as new:
        for index, (a, b) in enumerate(zip(left.slides, right.slides, strict=True)):
            if slide_signature(a) == slide_signature(b):
                continue
            pixmaps = [pdf[index].get_pixmap(matrix=pymupdf.Matrix(960/pdf[index].rect.width,
                                                                    960/pdf[index].rect.width), alpha=False)
                       for pdf in (old, new)]
            if pixmaps[0].samples == pixmaps[1].samples:
                continue
            row = records[index]
            board = Image.new("RGB", (1952, 597), "#E8EEF2")
            draw = ImageDraw.Draw(board)
            font = ImageFont.truetype("arial.ttf", 22)
            draw.text((12, 10), f"Slide {index+1:02}  |  Previous verified design", font=font, fill="#102942")
            draw.text((984, 10), "Generic refinement  |  REVIEW REQUIRED", font=font, fill="#102942")
            for x, image in zip((10, 982), pixmaps, strict=True):
                board.paste(Image.frombytes("RGB", (image.width, image.height), image.samples), (x, 45))
            path = artifacts / f"{index+1:03}.png"
            board.save(path)
            comparisons.append({"slide": index + 1, "comparison": path.name, "disposition": row["disposition"],
                                "objective": row["objective"]})
    return comparisons


def _publish(deck_bytes):
    target = OUTPUT / "refined_sop_training"
    version = 2
    while target.exists():
        target = OUTPUT / f"refined_sop_training_{version:02d}"
        version += 1
    with TemporaryDirectory(prefix=".refined_", dir=OUTPUT) as path:
        stage = Path(path)
        for filename, deck in deck_bytes.items():
            (stage / filename).write_bytes(deck)
        stage.rename(target)
    return target


def publish_verified_run(evidence):
    evidence = Path(evidence).resolve()
    if evidence.parent != OUTPUT / "refined_sop_training_evidence":
        raise ValueError("Only a run inside the refinement evidence folder can be published.")
    summary = json.loads((evidence / "SUMMARY.json").read_bytes())
    if summary["publication"] or summary["review"] != "REVIEW REQUIRED":
        raise ValueError("This is not a pending verified review run.")
    deck_bytes = {}
    for item in summary["sources"]:
        filename = f"{item['sop_id']}_TRAINING_REFINED.pptx"
        content = (evidence / "VERIFIED_POWERPOINTS" / filename).read_bytes()
        if (_sha(content) != item["deck_sha256"] or _sha(Path(item["source_pdf"]).read_bytes()) != item["source_sha256"]
                or item["saved_and_rendered_verification"] != "passed"):
            raise ValueError("A staged deck or source digest changed before publication.")
        deck_bytes[filename] = content
    target = _publish(deck_bytes)
    summary["publication"] = str(target)
    _json(evidence / "SUMMARY.json", summary)
    return target


def run(inputs, prior_paths=(), *, ranked=False, stage_only=False):
    run_id = uuid4().hex
    evidence = OUTPUT / "refined_sop_training_evidence" / run_id
    evidence.mkdir(parents=True)
    before = _protected()
    prior = _prior_decks(prior_paths)
    settings = Settings(ingestion_provider="pdf_reader", allow_unapproved_draft_review=False)
    if ranked and not settings.llm_api_key.strip():
        raise ValueError("The explicitly requested live advisory ranking requires a configured provider.")
    deck_bytes = {}
    summaries = []
    for source_file, category in inputs:
        source = Path(source_file).resolve(strict=True)
        if source.suffix.casefold() != ".pdf":
            raise ValueError("Each original input must be a PDF.")
        with TemporaryDirectory(prefix="generic_sop_") as temp:
            directory = Path(temp)
            meta, grounding, files, base = _generate(source, None if category == "auto" else category, directory, settings)
            if not meta.sop_id or Path(meta.sop_id).name != meta.sop_id or meta.sop_id in {d["sop_id"] for d in summaries}:
                raise ValueError("Duplicate or invalid SOP ID for publication.")
            case_dir = evidence / meta.sop_id
            case_dir.mkdir()
            print(f"{meta.sop_id}: {meta.total_pages} source pages passed strict grounding. Refining the validated baseline.",
                  flush=True)
            calls = []

            def advise(catalog):
                proposals, telemetry = request_rankings((catalog,), settings)
                calls.extend(telemetry)
                return proposals.get(catalog.evidence.inputs.case_id)

            past = prior.get(meta.source_sha256)
            for name in ("SOURCE_COVERAGE_REPORT.json", "FORM_VALIDATION.json", "FINAL_VALIDATION_REPORT.json"):
                (case_dir / name).write_bytes(files[name])
            result = refine_verified_deck(files, grounding, directory, settings, previous=past,
                                          advisory=advise if ranked else None)
            _json(case_dir / "REFINEMENT_DECISIONS.json", result.pages)
            _json(case_dir / "SOURCE_TO_REFINED_SLIDE_CROSSWALK.json", result.crosswalk)
            if ranked:
                _json(case_dir / "ADVISORY_PROVIDER_TELEMETRY.json", calls)
            _, previews = _previews(result.pdf, len(result.pages))
            for name, data in previews.items():
                if "/" not in name:
                    (case_dir / name).write_bytes(data)
            if past:
                previous_render = directory / "previous"
                status, issues, _ = inspect_rendered_deck(past, previous_render, settings.pptx_render_executable)
                if status != "passed":
                    raise ValueError(f"The pinned comparison deck failed LibreOffice verification: {issues}")
                previous_pdf = (previous_render / "training.pdf").read_bytes()
            else:
                previous_pdf = files["RENDERED_DECK.pdf"]
            comparisons = _compare(past or files[DECK], result.content, previous_pdf, result.pdf, case_dir / "COMPARISONS",
                                   result.pages)
            _json(case_dir / "COMPARISONS.json", comparisons)
            dispositions = Counter(row["disposition"] for row in result.pages)
            count = sum(len(row["protected_facets"]) for row in result.crosswalk)
            summary = {"sop_id": meta.sop_id, "source_pdf": str(source), "source_sha256": meta.source_sha256,
                       "source_pages": meta.total_pages, "source_status": grounding.status,
                       "requirements": base["verified_requirements"], "protected_details": count,
                       "original_visuals": base["source_visuals"], "source_forms": base["grounding"]["extracted_annexures_count"],
                       "source_fidelity_failures": 0, "saved_and_rendered_verification": "passed",
                       "original_artwork_findings": [x for x in base["issues"] if x["code"] == "original_artwork_small"],
                       "layouts": dict(dispositions), "comparisons": len(comparisons),
                       "prior": _metrics(past or files[DECK]), "final": _metrics(result.content),
                       "render_fallbacks": sum("held the alternative" in row.get("reason", "") for row in result.pages),
                       "eligible_page_candidates": sum(len(row["candidates"]) for row in result.pages),
                       "deck_sha256": _sha(result.content)}
            summaries.append(summary)
            deck_bytes[f"{meta.sop_id}_TRAINING_REFINED.pptx"] = result.content
            print(json.dumps(summary, ensure_ascii=False), flush=True)
    if _protected() != before:
        raise ValueError("Existing application, production or pilot files changed; publication withheld.")
    if stage_only:
        stage = evidence / "VERIFIED_POWERPOINTS"
        stage.mkdir()
        for filename, deck in deck_bytes.items():
            (stage / filename).write_bytes(deck)
        target = None
    else:
        target = _publish(deck_bytes)
    _json(evidence / "SUMMARY.json", {"publication": str(target) if target else None, "review": "REVIEW REQUIRED",
                                       "live_advice": ranked, "protected_files": len(before), "sources": summaries})
    print(f"OUTPUT {target}\nEVIDENCE {evidence}", flush=True)
    return target, evidence


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--input", action="append", nargs=2, metavar=("ORIGINAL_PDF", "CATEGORY_OR_AUTO"))
    cli.add_argument("--prior", action="append", nargs=2, default=[], metavar=("VERIFIED_SHA256", "PREVIOUS_PPTX"))
    cli.add_argument("--ai-ranking", action="store_true", help="Explicitly send verified candidate catalogs to the configured provider.")
    cli.add_argument("--stage-only", action="store_true", help="Keep verified decks in the evidence directory for visual review.")
    cli.add_argument("--publish-run", type=Path, help="Publish a previously staged and visually reviewed run.")
    args = cli.parse_args()
    if args.publish_run and not args.input:
        print(publish_verified_run(args.publish_run))
    elif args.input and not args.publish_run:
        run(args.input, args.prior, ranked=args.ai_ranking, stage_only=args.stage_only)
    else:
        cli.error("Supply original inputs or one staged run to publish.")
