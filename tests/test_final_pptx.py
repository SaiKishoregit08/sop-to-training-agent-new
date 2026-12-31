"""Check the saved PPTX bytes and the end-to-end download contract."""

from hashlib import sha256
import json
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.api import main
from src.api.pptx_artifacts import make_pptx_bundle
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.first_stage.mapper import reconcile_source_requirements
from src.ingestion.source_visuals import extract_source_visual_inventory
from src.ppt_builder import PPTX_MEDIA_TYPE, build_powerpoint
from src.validation.final_pptx import validate_saved_deck
from src.validation.source_grounding_gate import GroundingIssue, SourceGroundingReport
from tests.pdf_samples import source_package, source_pdf

BASE = "/api/v1/sops"


def _package(sop="SOP-ENG-047"):
    return source_package(sop)


def _saved(deck):
    result = BytesIO()
    deck.save(result)
    return result.getvalue()


def _draft(package):
    payload = package.model_dump()
    payload["review_status"].update(
        approval_status="DRAFT", is_training_eligible=False, watermark_required=True,
    )
    return IntermediateJSONPackage.model_validate(payload)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(main.app.dependency_overrides, get_settings, lambda: Settings(_env_file=None))
    return TestClient(main.app)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    package = _package()
    asset_root = tmp_path_factory.mktemp("verified-original-visuals")
    inventory = extract_source_visual_inventory(source_pdf("SOP-ENG-047"), package, asset_root)
    result = build_powerpoint(package, Settings(_env_file=None), asset_root=asset_root,
                              visual_inventory=inventory)
    assert result.final_validation.automated_checks_passed
    return package, inventory, result, asset_root


@pytest.mark.parametrize("damage", [
    "requirement", "value", "table", "flow", "visual", "image_bytes", "citation", "corrupt",
    "empty_limit", "invalid_limit", "small_form",
])
def test_readback_blocks_tampered_files(built, damage):
    package, inventory, result, _ = built
    deck = Presentation(BytesIO(result.content))
    if damage == "requirement":
        original = next(item for item in result.expectations.shapes
                        if any(a.startswith("M01-REQ-") for a in item.audits))
        shape = next(s for s in deck.slides[original.slide - 1].shapes if s.shape_id == original.shape_id)
        shape._element.getparent().remove(shape._element)
        code = "REQUIREMENT_NOT_VERIFIED"
    elif damage == "value":
        edits = 0
        for slide in deck.slides:
            for shape in slide.shapes:
                frames = [cell.text_frame for cell in shape.table.iter_cells()] if shape.has_table else (
                    [shape.text_frame] if shape.has_text_frame else []
                )
                for frame in frames:
                    for paragraph in frame.paragraphs:
                        if "18–22 N·m" in paragraph.text:
                            paragraph.text = paragraph.text.replace("18–22 N·m", "18–25 N·m")
                            edits += 1
        assert edits
        code = "REQUIREMENT_NOT_VERIFIED"
    elif damage == "table":
        table = next(s.table for slide in deck.slides for s in slide.shapes if s.has_table)
        first = table.cell(1, 0).text
        table.cell(1, 0).text = table.cell(1, 1).text
        table.cell(1, 1).text = first
        code = "CONTENT_OR_TABLE_MAPPING"
    elif damage == "flow":
        arrow = next(s for slide in deck.slides for s in slide.shapes if s.name.startswith("Flow_Connector_"))
        arrow._element.getparent().remove(arrow._element)
        code = "FLOW_ORDER_CHANGED"
    elif damage in {"visual", "image_bytes"}:
        picture = next(s for slide in deck.slides for s in slide.shapes
                       if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
        if damage == "visual":
            picture._element.getparent().remove(picture._element)
            code = "SOURCE_VISUAL_NOT_VERIFIED"
        else:
            picture.part.related_part(picture._pic.blip_rId)._blob = b"corrupt image bytes"
            code = "IMAGE_UNREADABLE"
    elif damage == "citation":
        source = next(s for slide in deck.slides for s in slide.shapes if s.name == "Chrome: visual citation")
        source.text = "Source visual"
        code = "VISUAL_CITATION_MISSING"
    elif damage in {"empty_limit", "invalid_limit"}:
        shape = next(s for slide in deck.slides for s in slide.shapes if s.name.startswith("Procedure_Step_"))
        shape.text += "\nLimit: " + ("EQ-PRD-014" if damage == "invalid_limit" else "")
        code = "INVALID_LIMIT_LABEL"
    elif damage == "small_form":
        form = next(p for p in result.visual_traceability.placements if p.kind == "annexure")
        picture = next(s for s in deck.slides[form.ppt_slide - 1].shapes
                       if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
        picture.width //= 4
        picture.height //= 4
        code = "SMALL_FORM_PLACEMENT"
    else:
        code = "PPTX_UNREADABLE"
    report = validate_saved_deck(
        b"not a PowerPoint" if damage == "corrupt" else _saved(deck), package, result.expectations,
        inventory=inventory, visual_report=result.visual_traceability,
    )
    assert report.status == "failed"
    assert code in {issue.code for issue in report.issues}


def test_pdf_upload_downloads_two_isolated_original_sop_decks(client, monkeypatch, tmp_path):
    packages = {sop: _package(sop) for sop in ("SOP-ENG-047", "SOP-WH-082")}
    by_hash = {package.document_metadata.source_sha256: package for package in packages.values()}
    paths = []

    def map_fixture(parsed, classification, settings):
        paths.append(Path(parsed.quality_report.file_path).parent)
        return reconcile_source_requirements(parsed, by_hash[parsed.quality_report.source_sha256], recover_tables=True)

    # Keep real file intake, PyMuPDF, grounding, visual inventory, planning,
    # writing, and saved-file validation. Only the provider calls are fixtures.
    monkeypatch.setattr(main, "classify_sop", lambda parsed, settings: by_hash[
        parsed.quality_report.source_sha256
    ].classification)
    monkeypatch.setattr(main, "map_parsed_sop_to_package", map_fixture)
    monkeypatch.setattr(main.tempfile, "tempdir", str(tmp_path))
    for sop in packages:
        pdf = source_pdf(sop)
        response = client.post(
            f"{BASE}/generate-pptx-from-pdf?strict_grounding=true",
            files={"file": ("same-upload-name.pdf", pdf.read_bytes(), "application/pdf")},
        )
        assert response.status_code == 200, response.text[:350]
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["content-disposition"].endswith(f'"{sop}_PPTX_ARTIFACTS.zip"')
        with ZipFile(BytesIO(response.content)) as bundle:
            assert {name for name in bundle.namelist() if "_FORM_" not in name} == {
                f"{sop}_TRAINING.pptx", f"{sop}_VALIDATION.json", f"{sop}_TRACEABILITY.json",
            }
            report = json.loads(bundle.read(f"{sop}_VALIDATION.json"))
            trace = json.loads(bundle.read(f"{sop}_TRACEABILITY.json"))
            assert report["approval"] == "SME_QA_REVIEW_REQUIRED"
            assert report["status"] == "manual_review_required"
            assert report["grounding"]["status"] == "PASS"
            assert report["verified_requirements"] >= (46 if sop == "SOP-ENG-047" else 44)
            deck = Presentation(BytesIO(bundle.read(f"{sop}_TRAINING.pptx")))
            assert len(deck.slides) == report["slide_count"]
            assert trace["sop_id"] == sop
            assert trace["source_visual_inventory"]
            assert all("file_ref" not in item for item in trace["source_visual_inventory"])
            forms = [item for item in trace["visuals"]["placements"] if item["kind"] == "annexure"]
            assert len(forms) == 2 and all(item["status"] == "verified" for item in forms)
            annexure_assets = {item["asset_id"]: item for item in trace["source_visual_inventory"]
                               if item["kind"] == "annexure"}
            for form in forms:
                name = next(name for name in bundle.namelist() if f"_FORM_{form['asset_id']}." in name)
                assert sha256(bundle.read(name)).hexdigest() == annexure_assets[form["asset_id"]]["sha256"]
    assert len(set(paths)) == 2
    assert all(not path.exists() for path in paths)
    assert not list(tmp_path.iterdir())


def test_json_download_and_draft_watermarks(client, monkeypatch):
    package = _package()
    payload = package.model_dump(mode="json")
    binary = client.post(f"{BASE}/generate-pptx-from-json", json=payload)
    assert binary.headers["content-type"] == PPTX_MEDIA_TYPE
    with ZipFile(BytesIO(client.post(f"{BASE}/generate-pptx-from-json?bundle=true", json=payload).content)) as zipfile:
        report = json.loads(zipfile.read(f"{package.document_metadata.sop_id}_VALIDATION.json"))
        assert report["validation_status"] == "REVIEW REQUIRED"
        assert any(issue["code"] == "SOURCE_GROUNDING_NOT_CHECKED" for issue in report["issues"])
    draft = _draft(package).model_dump(mode="json")
    assert client.post(f"{BASE}/generate-pptx-from-json?bundle=true", json=draft).status_code == 403
    monkeypatch.setitem(main.app.dependency_overrides, get_settings, lambda: Settings(
        _env_file=None, allow_unapproved_draft_review=True,
    ))
    response = client.post(f"{BASE}/generate-pptx-from-json", json=draft)
    assert response.status_code == 200
    for slide in Presentation(BytesIO(response.content)).slides:
        assert any(shape.has_text_frame and shape.text == "NOT APPROVED / INTERNAL REVIEW" for shape in slide.shapes)


def test_source_failure_withholds_pptx_even_when_saved_requirement_checks_pass(client, monkeypatch):
    sop = "SOP-WH-082"
    older_extraction = _package(sop)
    pdf = source_pdf(sop)
    table_module = next(module for module in older_extraction.modules if module.module_id == "M05")
    table_module.requirements.remove(next(req for req in table_module.requirements if req.presentation == "table"))
    monkeypatch.setattr(main, "_classify_and_map", lambda parsed, settings: older_extraction)
    monkeypatch.setattr(main, "build_powerpoint", lambda *args, **kwargs: pytest.fail("Grounding must precede planning."))
    response = client.post(
        f"{BASE}/generate-pptx-from-pdf",
        files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")},
    )
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as bundle:
        assert not any(name.endswith(".pptx") for name in bundle.namelist())
        report = json.loads(bundle.read(f"{sop}_VALIDATION.json"))
        assert report["validation_status"] == report["grounding"]["status"] == "FAIL"
        assert report["verified_requirements"] == 0 and report["slide_count"] == 0
        assert any(issue["code"] == "MANDATORY_TABLE_VALUE_MISSING" for issue in report["grounding"]["issues"])


def test_pdf_withholds_confirmed_unsupported_inventory_instruction(client, monkeypatch):
    from tests.test_source_completeness import _chunk, _doc, _package as empty_package, _req

    package = empty_package()
    original = "Use only the tools listed below."
    added = "Use the tools in the approved inventory list provided separately."
    package.modules[0].requirements.extend([
        _req(original, "5.0"), _req(added, "5.0").model_copy(update={"req_id": "M02-REQ-002"}),
    ])
    parsed = _doc(package, _chunk("5.0", "Equipment", original))
    monkeypatch.setattr(main, "ingest_sop_pdf", lambda *args, **kwargs: parsed)
    monkeypatch.setattr(main, "_classify_and_map", lambda *args: package)
    monkeypatch.setattr(main, "build_powerpoint", lambda *args, **kwargs: pytest.fail("Unsupported text reached planning."))
    response = client.post(f"{BASE}/generate-pptx-from-pdf?ai_storyboard=true",
                           files={"file": ("test.pdf", b"fixture", "application/pdf")})
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        assert all(not name.endswith(".pptx") for name in archive.namelist())
        trace = json.loads(archive.read(next(name for name in archive.namelist() if name.endswith("_TRACEABILITY.json"))))
        report = json.loads(archive.read(next(name for name in archive.namelist() if name.endswith("_VALIDATION.json"))))
    assert report["validation_status"] == "FAIL" and report["storyboard"]["outcome"] == "source_review"
    assert trace["claim_evidence"][1]["reason"] == "unsupported_separate_document"
    assert trace["claim_evidence"][1]["learner_facing_wording"] is None


@pytest.mark.parametrize("strict_mode", [False, True])
def test_source_uncertainty_stays_review_required(built, tmp_path, strict_mode):
    package, inventory, result, _ = built
    grounding = SourceGroundingReport(
        sop_id=package.document_metadata.sop_id, status="REVIEW REQUIRED", passed=False, strict_mode=strict_mode,
        total_source_chunks=1, extracted_requirements_count=46, extracted_annexures_count=2,
        missing_numeric_tokens=[], uncovered_binding_sections=[], unindexed_annexure_sections=[],
        issues=[GroundingIssue(code="SOURCE_CLAUSE_REVIEW", severity="warning", message="Review source wording.")],
    )
    bundle = make_pptx_bundle(
        result, package, "training", tmp_path, Settings(_env_file=None),
        preview=False, grounding=grounding, inventory=inventory,
    )
    with ZipFile(BytesIO(bundle)) as archive:
        assert ("training_TRAINING.pptx" in archive.namelist()) is not strict_mode
        assert "training_TRACEABILITY.json" in archive.namelist()
        report = json.loads(archive.read("training_VALIDATION.json"))
        assert report["validation_status"] == "REVIEW REQUIRED"
        assert report["grounding"]["status"] == "REVIEW REQUIRED"


def test_failed_bundle_exposes_reports_without_deck(client, monkeypatch, built):
    package, inventory, _, asset_root = built
    inventory = inventory.model_copy(deep=True)
    first = next(item for item in inventory.assets if item.mandatory)
    first.file_ref = None
    result = build_powerpoint(package, Settings(_env_file=None), asset_root=asset_root,
                              visual_inventory=inventory)
    assert not result.final_validation.automated_checks_passed
    monkeypatch.setattr(main, "build_powerpoint", lambda *args, **kwargs: result)
    response = client.post(f"{BASE}/generate-pptx-from-json?bundle=true", json=package.model_dump(mode="json"))
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as bundle:
        assert not any(name.endswith(".pptx") for name in bundle.namelist())
        report = json.loads(bundle.read("SOP-ENG-047_VALIDATION.json"))
        assert report["status"] == "failed"
        assert any(issue["code"] == "SOURCE_VISUAL_NOT_VERIFIED" for issue in report["issues"])


def test_preview_is_downloaded_and_render_failure_blocks_deck(client, monkeypatch):
    from src.api import pptx_artifacts
    from src.validation.final_pptx import DeckIssue

    package = _package().model_dump(mode="json")
    marker = b"\x89PNG\r\n\x1a\n"
    for passed in (True, False):
        issues = [] if passed else [DeckIssue(code="RENDERED_TEXT_MISSING", message="Render lost content.")]
        monkeypatch.setattr(pptx_artifacts, "inspect_rendered_deck", lambda *args: (
            "passed" if passed else "failed", issues, marker,
        ))
        response = client.post(f"{BASE}/generate-pptx-from-json?bundle=true&preview=true", json=package)
        with ZipFile(BytesIO(response.content)) as bundle:
            assert bundle.read("SOP-ENG-047_PREVIEW.png") == marker
            assert ("SOP-ENG-047_TRAINING.pptx" in bundle.namelist()) == passed
            report = json.loads(bundle.read("SOP-ENG-047_VALIDATION.json"))
            assert report["automated_checks_passed"] == passed
