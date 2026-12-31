"""Exercise production PDF inventory and safe actual PowerPoint publication."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient
from pptx import Presentation
import pymupdf
import pytest

from src.api import main
from src.api.actual_ppt import bundle_files, publish_actual_ppt
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.first_stage import classifier
from src.first_stage import pdf_inventory
from src.ingestion.parser import parse_sop_pdf_with_pdf_reader
from src.ppt_builder import instructional_designer as designer
from src.validation.source_grounding_gate import validate_source_grounding
from tests.test_instructional_pptx import synthetic_completion, synthetic_pdf, upload_review_bundle
from tests.test_phase7_acceptance import _test_provider, make_synthetic_sop
from tests.test_phase83_acceptance import _VISUAL_REVIEW, cleaning_completion, cleaning_pdf
from tests.test_training_designer import _replay_storyboard


def _multipart_steps() -> bytes:
    with pymupdf.open() as pdf:
        cover = pdf.new_page()
        lines = (
            "SOP-TEST-904: Positioning Demonstration Fixtures",
            "Version: 1.0", "Department: Test Engineering", "Approval Status: APPROVED",
            "Approved By: Fixture Quality Assurance", "Approval Date: 2026-01-01", "Effective Date: 2026-01-02",
            "1.0 Purpose", "This procedure covers positioning inert demonstration fixtures.",
            "2.0 Procedure", "1. Positioning: Place the fixture on the alignment plate",
            "and verify that the locking pins",
        )
        for index, text in enumerate(lines):
            cover.insert_text((42, 44 + index * 21), text, fontsize=11)
        continuation = pdf.new_page()
        continuation.insert_text((42, 44), "are seated before adjusting the fixture.", fontsize=11)
        continuation.insert_text((42, 66), "2. Adjustment: Tighten the retaining screw to 5 N-m.", fontsize=11)
        continuation.insert_text((42, 110), "3.0 Records", fontsize=11)
        continuation.insert_text((42, 133), "Record the fixture position in the setup log.", fontsize=11)
        return pdf.tobytes()


@pytest.mark.parametrize("case", ["operation", "seal", "technical", "complex", "scan"])
def test_actual_pdf_workflow(case, monkeypatch, tmp_path):
    review = None
    if case == "operation":
        sop, pdf, provider = "SOP-TEST-833", cleaning_pdf(), cleaning_completion
    elif case == "seal":
        sop, pdf, provider = "SOP-TEST-072", synthetic_pdf(), synthetic_completion
    elif case == "technical":
        sop, pdf, provider = "SOP-TEST-904", _multipart_steps(), _test_provider("SOP-TEST-904")
    else:
        sop = "SOP-TEST-702" if case == "scan" else "SOP-TEST-701"
        pdf, provider, review = make_synthetic_sop(sop, scanned=case == "scan"), _test_provider(sop), _VISUAL_REVIEW
    for target, response in ((classifier, provider), (designer, _replay_storyboard)):
        monkeypatch.setattr(target, "create_instructor_client", lambda settings: object())
        monkeypatch.setattr(target, "call_structured_completion", response)
    export = os.getenv("SOP_PHASE9_ACCEPTANCE_OUTPUT")
    destination = Path(export) if export else tmp_path
    monkeypatch.setitem(main.app.dependency_overrides, main.get_output_dir, lambda: destination)
    monkeypatch.setitem(main.app.dependency_overrides, get_settings, lambda: Settings(_env_file=None))
    with TestClient(main.app) as client:
        outcome = upload_review_bundle(client, pdf, f"{sop}.pdf", ai=True, save_actual=True,
                                       visual_review=review, preview=bool(export))
    artifacts, report = outcome["artifacts"], outcome["report"]
    saved = json.loads(artifacts["ACTUAL_PPT_RUN.json"])
    assert report["approval"] == "SME_QA_REVIEW_REQUIRED"
    assert Path(saved["run_directory"], "SOURCE_GROUNDING_REPORT.json").is_file()
    if case == "scan":
        assert saved["status"] == "blocked" and "ACTUAL_PPT.pptx" not in artifacts
        assert any(item["code"] == "SOURCE_PAGE_TEXT_UNREADABLE" for item in report["grounding"]["issues"])
        assert not (destination / "actual_ppt" / sop / "ACTUAL_PPT.pptx").exists()
    else:
        assert saved["status"] == "published", report
        path = destination / "actual_ppt" / sop / "ACTUAL_PPT.pptx"
        assert path.read_bytes() == artifacts["ACTUAL_PPT.pptx"]
        deck = Presentation(path)
        assert len(deck.slides) == report["slide_count"]
        assert report["grounding"]["status"] == "PASS"
        assert report["validation_status"] == "REVIEW REQUIRED"
        source = IntermediateJSONPackage.model_validate_json(artifacts["SOURCE_INVENTORY.json"])
        assert sum(len(module.requirements) for module in source.modules) == report["verified_requirements"]
        plan = json.loads(artifacts[f"{sop}_TRAINING_PLAN.json"])
        assert plan["package_sha256"] == designer.package_digest(source)
        if case == "complex":
            assert report["source_visuals"] >= 5 and report["editable_technical_rows"] == 10
            assert any(visual["kind"] == "flowchart" and visual["status"] == "verified" for visual in json.loads(
                artifacts[f"{sop}_TRACEABILITY.json"]
            )["visuals"]["placements"])
        if case == "technical":
            grounded = json.loads(artifacts["SOURCE_GROUNDING_REPORT.json"])
            step = next(c for c in grounded["claim_evidence"] if "locking pins are seated" in c["action_or_condition"])
            assert (step["source"]["page"], step["source"]["page_end"]) == (1, 2)
            assert any("5 N-m" in shape.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
    if export:
        (Path(saved["run_directory"]) / f"{sop}.pdf").write_bytes(pdf)


def test_source_gate_detects_missing_conditions_limits_and_steps_out_of_order(monkeypatch, tmp_path):
    source = tmp_path / "procedure.pdf"
    source.write_bytes(_multipart_steps())
    parsed = parse_sop_pdf_with_pdf_reader(source, tmp_path / "assets")
    classification = classifier.load_category_template("T05-07").classification
    monkeypatch.setattr(pdf_inventory, "classify_sop", lambda parsed, settings: classification)
    package = pdf_inventory.extract_pdf_inventory(parsed, Settings(_env_file=None))

    def diagnostics(candidate):
        report = validate_source_grounding(parsed, candidate, strict=True, raise_on_strict=False,
                                           verify_claims=True, verify_sequence=True)
        return report.status, {item.code for item in report.issues}

    assert diagnostics(package) == ("PASS", set())
    altered = package.model_copy(deep=True)
    procedure = next(module for module in altered.modules if module.module_id == "M04")
    procedure.requirements.reverse()
    status, codes = diagnostics(altered)
    assert status == "FAIL" and "SOURCE_STEP_ORDER" in codes

    procedure.requirements[0].statement = "Tighten the retaining screw to 5."
    procedure.requirements[0].verbatim_limits = []
    procedure.requirements[1].statement = "Place the fixture on the alignment plate."
    status, codes = diagnostics(altered)
    assert status == "FAIL" and {"MANDATORY_SOURCE_CLAUSE_MISSING", "MISSING_NUMERIC_TOKEN"} <= codes


def test_merged_glossary_columns_keep_complete_terms_and_definitions(tmp_path):
    from src.first_stage.source_obligations import definition_entries
    from tests.pdf_samples import source_pdf

    parsed = parse_sop_pdf_with_pdf_reader(source_pdf("SOP-WH-082"), tmp_path)
    definitions = {term: (page, text) for chunk in parsed.chunks for page, term, text in definition_entries(chunk)}
    assert definitions["Material Airlock (MAL)"][1].endswith("cleanroom manufacturing areas.")
    assert definitions["Cold-Chain Excursion"] == (
        2, "Any documented exposure of temperature-sensitive materials outside the validated 2 °C to 8 °C storage or transit range.",
    )


def test_blocked_or_corrupt_run_cannot_replace_current_powerpoint(tmp_path):
    buf = BytesIO()
    Presentation().save(buf)
    original = buf.getvalue()
    sop = "SOP-TEST-PUBLISH"
    report = {
        "automated_checks_passed": True, "validation_status": "REVIEW REQUIRED",
        "grounding": {"status": "PASS"}, "pptx_sha256": sha256(original).hexdigest(),
    }

    def attempt(contents, findings):
        bundle = bundle_files({
            f"{sop}_VALIDATION.json": json.dumps(findings).encode(),
            f"{sop}_TRACEABILITY.json": b"{}",
            f"{sop}_TRAINING.pptx": contents,
        })
        return publish_actual_ppt(bundle, sop, tmp_path, mode="balanced", animate=False)

    attempt(original, report)
    primary = tmp_path / "actual_ppt" / sop / "ACTUAL_PPT.pptx"
    pointer = primary.with_name("CURRENT_RUN.json").read_bytes()
    for data, evidence in ((b"bad bytes", report), (original, {**report, "grounding": {"status": "FAIL"}})):
        with ZipFile(BytesIO(attempt(data, evidence))) as blocked:
            assert "ACTUAL_PPT.pptx" not in blocked.namelist()
            assert json.loads(blocked.read("ACTUAL_PPT_RUN.json"))["primary_path"] is None
        assert primary.read_bytes() == original
        assert primary.with_name("CURRENT_RUN.json").read_bytes() == pointer
