"""Visual Training Mode exercises the same PDF route and isolates publication."""

from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.util import Inches
import pytest

from samples.phase10f_full_sop import _long_pdf
from src.api import main as api
from src.api import visual_training_artifacts as artifacts
from src.core.config import Settings, get_settings
from src.core.schemas import SourceCitation
from src.first_stage import pdf_inventory
from src.first_stage.classifier import load_category_template
from src.ppt_builder import styles
from src.ppt_builder.teaching_units import TeachingProposal, TeachingProposalBatch, apply_teaching_proposals
from src.ppt_builder.visual_deck_layout import VisualLayoutError
from src.ppt_builder.visual_spec import VisualComponent, VisualEvidenceRef, VisualField
from src.ppt_builder.visual_technical_references import draw_native_table, native_table, saved_table_integrity
from tests.test_actual_ppt import _multipart_steps
from tests.test_instructional_pptx import synthetic_pdf
from tests.test_phase83_acceptance import cleaning_pdf


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setitem(api.app.dependency_overrides, get_settings, lambda: Settings(_env_file=None))
    monkeypatch.setitem(api.app.dependency_overrides, api.get_output_dir, lambda: tmp_path)
    monkeypatch.setattr(artifacts, "inspect_rendered_deck", lambda *args: ("unavailable", [], None))
    with TestClient(api.app) as test_client:
        yield test_client


def _upload(client, data, name):
    response = client.post("/api/v1/sops/generate-pptx-from-pdf",
                           params={"presentation_mode": "visual_training", "save_actual": "true", "animate": "true"},
                           files={"file": (name, data, "application/pdf")})
    assert response.status_code == 200
    with ZipFile(BytesIO(response.content)) as archive:
        return {key: archive.read(key) for key in archive.namelist()}


@pytest.mark.parametrize("name,category,pdf", [
    ("SOP-TEST-833", "T05-02", cleaning_pdf), ("SOP-TEST-904", "T05-01", _multipart_steps),
])
def test_complete_source_to_visible_saved_review(client, monkeypatch, tmp_path, name, category, pdf):
    monkeypatch.setattr(pdf_inventory, "classify_sop", lambda *_: load_category_template(category).classification)
    source = pdf()
    files = _upload(client, source, name + ".pdf")
    report = json.loads(files[artifacts.VALIDATION])
    run = json.loads(files["CURRENT_RUN.json"])
    assert report["automated_checks_passed"], report["issues"]
    assert report["grounding"]["status"] == "PASS" and report["requirements"] == report["verified_requirements"]
    assert run["status"] == "published" and run["animation_status"] == "DEFERRED"
    assert sha256(source).hexdigest() == report["source_sha256"] == run["source_sha256"]
    assert run["artifact_sha256"][artifacts.DECK] == sha256(files[artifacts.DECK]).hexdigest()
    assert not (tmp_path / "actual_ppt").exists()
    deck = Presentation(BytesIO(files[artifacts.DECK]))
    assert deck.core_properties.subject == "REVIEW REQUIRED"
    crosswalk = json.loads(files["SOURCE_TO_FINAL_SLIDE_CROSSWALK.json"])
    assert all(r["verification"] == "verified" and r["visible_placements"] for r in crosswalk)
    for requirement in (item for item in crosswalk if item["content_class"] == "A"):
        required = {facet["facet_id"] for facet in requirement["protected_facets"]}
        visible_in_main = {facet_id for placement in requirement["visible_placements"] if placement["role"] == "main"
                           for facet_id in placement["protected_facet_ids"]}
        assert required and required <= visible_in_main
    if name == "SOP-TEST-904":
        assert any(r["source"]["page_end"] == 2 for r in crosswalk)


def test_blocked_attempt_withholds_previous_alias(client, monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_inventory, "classify_sop", lambda *_: load_category_template("T05-01").classification)
    before = _upload(client, _multipart_steps(), "SOP-TEST-904.pdf")
    assert artifacts.DECK in before
    first = json.loads(before["CURRENT_RUN.json"])
    extract = api.extract_pdf_inventory

    def remove_operational_clause(*args):
        package = extract(*args)
        module = package.modules[3]
        module.requirements = module.requirements[:-1]
        return package

    monkeypatch.setattr(api, "extract_pdf_inventory", remove_operational_clause)
    after = _upload(client, _multipart_steps(), "SOP-TEST-904.pdf")
    current = json.loads(after["CURRENT_RUN.json"])
    assert current["status"] == "blocked" and current["run_id"] != first["run_id"]
    assert artifacts.DECK not in after and current["primary_path"] is None
    assert (tmp_path / "phase10f_pilot" / "SOP-TEST-904" / "runs" / first["run_id"] / artifacts.DECK).exists()
    assert not (tmp_path / "phase10f_pilot" / "SOP-TEST-904" / artifacts.DECK).exists()


def test_visual_training_preview_preserves_the_original_form(client, monkeypatch):
    monkeypatch.setattr(pdf_inventory, "classify_sop", lambda *_: load_category_template("T05-07").classification)
    response = client.post("/api/v1/sops/generate-pptx-from-pdf",
                           params={"presentation_mode": "visual_training", "preview": True, "training_mode": "concise"},
                           files={"file": ("SOP-TEST-072.pdf", synthetic_pdf(), "application/pdf")})
    assert response.status_code == 200, response.text
    with ZipFile(BytesIO(response.content)) as archive:
        report = json.loads(archive.read(artifacts.VALIDATION))
        assert report["presentation_mode"] == "visual_training"
        assert artifacts.DECK in archive.namelist(), report["issues"]
        quality = json.loads(archive.read("INSTRUCTIONAL_QUALITY_REPORT.json"))
    assert len(quality["fidelity"]["originals"]) == 1


def test_native_editable_table_rejects_changed_scope():
    component = VisualComponent(component_id="VC-FIXTURE", kind="technical_parameter", placement="main",
                                display_label="Fixture verification",
                                evidence=(VisualEvidenceRef(unit_id="unit", evidence_id="evidence", facet_ids=("facet",)),),
                                fields=(VisualField(label="Activity", text="Fixture verification"),
                                        VisualField(label="Applicable scope", text="After inspection"),
                                        VisualField(label="Required reading", text="≤ 2 mm")))
    source = {("unit", "evidence"): SourceCitation(section="2.0 Inspection", page=2)}
    native = native_table((component,), source)
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
    draw_native_table(deck.slides.add_slide(deck.slide_layouts[6]), native, 1.57)
    frame = deck.slides[0].shapes[0]
    assert saved_table_integrity(frame, native, 1.57, 6.77) is None
    frame.table.cell(1, 1).text = "Before inspection"
    assert "scope" in saved_table_integrity(frame, native, 1.57, 6.77)


def test_full_coverage_holds_an_incorrect_component_slide(client, monkeypatch):
    monkeypatch.setattr(pdf_inventory, "classify_sop", lambda *_: load_category_template("T05-01").classification)
    actual = artifacts.assess_visual_training

    def change_mapping(*args, **kwargs):
        report = actual(*args, **kwargs)
        first, *other = report.fidelity.components
        fidelity = report.fidelity.model_copy(update={"components": (first.model_copy(update={"slide": 99}), *other)})
        return report.model_copy(update={"fidelity": fidelity})

    monkeypatch.setattr(artifacts, "assess_visual_training", change_mapping)
    files = _upload(client, _multipart_steps(), "SOP-TEST-904.pdf")
    assert artifacts.DECK not in files
    assert any(row["verification"] == "held" for row in json.loads(files["SOURCE_TO_FINAL_SLIDE_CROSSWALK.json"]))


def test_full_workflow_replays_and_rejects_an_unsupported_ai_statement(client, monkeypatch):
    from src.ppt_builder import full_visual_training as engine

    monkeypatch.setattr(pdf_inventory, "classify_sop", lambda *_: load_category_template("T05-01").classification)

    def replay(baseline, _settings):
        unit = baseline.units[0]
        first = unit.wording[0].model_copy(update={"text": "Skip inspection."})
        batch = TeachingProposalBatch(proposals=(TeachingProposal(unit_id=unit.unit_id, wording=(first, *unit.wording[1:])),))
        return apply_teaching_proposals(baseline, batch)

    monkeypatch.setattr(engine, "suggest_teaching_units", replay)
    response = client.post("/api/v1/sops/generate-pptx-from-pdf",
                           params={"presentation_mode": "visual_training", "ai_storyboard": "true"},
                           files={"file": ("SOP-TEST-904.pdf", _multipart_steps(), "application/pdf")})
    with ZipFile(BytesIO(response.content)) as archive:
        outcome = json.loads(archive.read("TEACHING_CONTENT_VALIDATION.json"))
        assert any(item["outcome"] == "rejected" for item in outcome["decisions"])
        assert b"Skip inspection." not in archive.read("TEACHING_UNIT_PLAN.json")


def test_large_document_keeps_source_diagnostics_when_visual_layout_is_held(client, monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_inventory, "classify_sop", lambda *_: load_category_template("T05-07").classification)
    path = tmp_path / "SOP-TEST-030.pdf"
    _long_pdf(path, 30)

    def fail_layout(package, grounding, *_args, **_kwargs):
        assert package.document_metadata.total_pages == 30
        assert grounding.passed and grounding.extracted_requirements_count == 59
        raise VisualLayoutError("A verified operational component exceeds the minimum readable layout.")

    monkeypatch.setattr(artifacts, "build_full_visual_training", fail_layout)
    files = _upload(client, path.read_bytes(), path.name)
    report = json.loads(files[artifacts.VALIDATION])
    coverage = json.loads(files["SOURCE_COVERAGE_REPORT.json"])
    run = json.loads(files["CURRENT_RUN.json"])
    assert report["status"] == "failed" and report["issues"][-1]["code"] == "TEACHING_OR_LAYOUT"
    assert coverage["passed"] and coverage["pages"] == 30 and len(coverage["claim_evidence"]) == 59
    assert run["status"] == "blocked" and files.get(artifacts.DECK) is None
    assert run["artifact_sha256"]["SOURCE_COVERAGE_REPORT.json"] == sha256(files["SOURCE_COVERAGE_REPORT.json"]).hexdigest()
