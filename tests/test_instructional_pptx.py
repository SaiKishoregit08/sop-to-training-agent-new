"""Exercise PDF uploads through the production direct-deck route."""

from io import BytesIO
import json
import os
from pathlib import Path
import re
import textwrap
from zipfile import ZipFile

from fastapi.testclient import TestClient
from pptx import Presentation
import pymupdf
import pytest

from src.api import main
from src.core.config import Settings, get_settings
from src.first_stage import classifier, mapper
from src.ppt_builder.animation_metadata import read_deck_state
from src.ppt_builder.animation_policy import AnimationOptions, slide_effects
from src.ppt_builder.composition import conditional_parts
from tests.test_phase7_acceptance import _table


ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
RULES = (
    ("M01", "1.0 Purpose", "Purpose",
     "This procedure establishes standardized rules for routine seal integrity inspection of the training fixture."),
    ("M02", "2.0 Safety", "Isolate the fixture", "Operators must isolate the fixture before opening the test cover."),
    ("M04", "3.0 Inspection procedure", "Fixture alignment", "Inspect the alignment marks on the fixture."),
    ("M04", "3.0 Inspection procedure", "Seal integrity test", "Perform the seal integrity test on the training fixture."),
    ("M04", "3.0 Inspection procedure", "Fixture release", "Upon satisfactory seal integrity test results, release the fixture to the training bench."),
    ("M06", "4.0 Deviations", "Unsuccessful seal test", "If the seal integrity test fails, quarantine the fixture and record the result in the training log."),
)


def synthetic_pdf() -> bytes:
    with pymupdf.open() as pdf:
        cover = pdf.new_page()
        lines = [
            "SOP-TEST-072: Routine Seal Integrity Inspection", "SYNTHETIC TEST FIXTURE",
            "Version: 1.0", "Department: Test Engineering", "Approval Status: APPROVED",
            "Approved By: Fixture Quality Assurance", "Approval Date: 2026-01-01",
            "Effective Date: 2026-01-02", "",
        ]
        previous = None
        for _, section, _, statement in RULES:
            if section != previous:
                lines.extend(("", section))
            lines.extend(textwrap.wrap(statement, width=92))
            previous = section
        for index, text in enumerate(lines):
            cover.insert_text((42, 46 + index * 19), text, fontsize=11)
        checklist = pdf.new_page()
        checklist.insert_text((42, 44), "Annexure 1 - FORM-TEST-72A: Training Fixture Checklist", fontsize=13)
        _table(checklist, 75, ("Step", "Inspection activity", "Acceptance criteria", "Recorded result"),
               [("1", "Seal integrity test", "No visible bubbles", "")], (50, 155, 165, 125))
        return pdf.tobytes()


def synthetic_completion(client, *, settings, response_model, messages):
    """Replay typed replies for the unfamiliar fixture at the provider boundary."""
    if response_model is classifier.LLMClassificationResponse:
        return response_model(is_in_scope=True, subcategory_code="T05-07", confidence=0.99,
                              matched_topics=["Routine seal inspection"], rationale="Synthetic equipment inspection.")
    if response_model is mapper.HeaderExtractionResponse:
        return response_model(
            sop_id="SOP-TEST-072", title="Routine Seal Integrity Inspection", version="1.0",
            department="Test Engineering", approval_status="APPROVED",
            approved_by=["Fixture Quality Assurance"], effective_date="2026-01-02",
            approval_date="2026-01-01", blocking_reasons=[],
        )
    prompt = messages[-1]["content"]
    section = next(line.removeprefix("Section: ") for line in prompt.splitlines() if line.startswith("Section: "))
    page = int(re.search(r"Page Range: (\d+) to (\d+)", prompt)[1])
    if response_model is mapper.ChunkAnnexuresResponse:
        return response_model(annexures=[{
            "annexure_id": "FORM-TEST-72A", "title": "Training Fixture Checklist", "annexure_type": "checklist_form",
            "purpose": "Record the seal inspection result.", "source": {"section": section, "page": page},
            "related_module_ids": ["M04"],
        }] if "FORM-TEST-72A" in prompt else [])
    normalized = " ".join(re.split(r"\s+", prompt))
    requirements = [mapper.RawExtractedRequirement(
        module_id=module_id, group_label=label, statement=statement, verbatim_limits=[], exceptions=[],
        presentation="step_sequence" if module_id == "M04" else "warning_callout",
        source_section=section, source_page=page, visual_asset_ids=[],
    ) for module_id, citation, label, statement in RULES if section.startswith(citation.split()[0])
        and statement in normalized]
    return response_model(requirements=requirements, annexures=[])


def upload_review_bundle(client, pdf, filename, *, preview=False, ai=False, visual_review=None,
                         strict_grounding=False, save_actual=False):
    response = client.post(
        "/api/v1/sops/generate-pptx-from-pdf",
        params={"training_mode": "balanced", "preview": preview, "ai_storyboard": ai,
                "strict_grounding": strict_grounding, "save_actual": save_actual},
        files={"file": (filename, pdf, "application/pdf")},
        data={"visual_review": json.dumps(visual_review)} if visual_review is not None else None,
    )
    assert response.status_code == 200, response.text
    with ZipFile(BytesIO(response.content)) as archive:
        artifacts = {name: archive.read(name) for name in archive.namelist()}
    report = next(json.loads(data) for name, data in artifacts.items() if name.endswith("_VALIDATION.json"))
    return {"report": report, "artifacts": artifacts}


@pytest.mark.parametrize("name", ["SOP-ENG-047", "SOP-WH-082", "SOP-TEST-072"])
def test_upload_builds_source_grounded_instructional_deck(name, monkeypatch):
    from tests.pdf_samples import source_package

    fixture = name != "SOP-TEST-072"
    live = os.environ.get("SOP_PHASE72_LIVE") == "1"
    export = os.environ.get("SOP_PHASE72_EXPORT")
    if fixture:
        filename, = (SAMPLES / "input_sops").glob(f"{name.replace('-', '_')}(*.pdf")
        pdf = filename.read_bytes()
        package = source_package(name)
    else:
        filename = Path(f"{name}.pdf")
        pdf = synthetic_pdf()

    if not live and fixture:
        monkeypatch.setattr(
            main, "_classify_and_map", lambda parsed, settings: mapper.reconcile_source_requirements(parsed, package)
        )
    elif not live:
        for module in (classifier, mapper):
            monkeypatch.setattr(module, "create_instructor_client", lambda settings: object())
            monkeypatch.setattr(module, "call_structured_completion", synthetic_completion)
    settings = Settings(ingestion_provider="pdf_reader") if live else Settings(_env_file=None)
    monkeypatch.setitem(main.app.dependency_overrides, get_settings, lambda: settings)
    with TestClient(main.app) as client:
        result = upload_review_bundle(client, pdf, filename.name, preview=bool(export))
    report, artifacts = result["report"], result["artifacts"]
    stem = report["sop_id"]
    trace = json.loads(artifacts[f"{stem}_TRACEABILITY.json"])
    assert report["approval"] == "SME_QA_REVIEW_REQUIRED"
    if export:
        folder = Path(export).resolve() / name
        folder.mkdir(parents=True, exist_ok=True)
        for artifact, content in artifacts.items():
            (folder / artifact).write_bytes(content)
        if not fixture:
            (folder / filename).write_bytes(pdf)
        print(name, report["validation_status"], report["grounding"]["status"], sorted(artifacts))
    if live:
        # The live provider may produce a different requirement set or trigger a
        # legitimate gate. Capture the real report, including any withholding.
        return
    assert report["validation_status"] == "REVIEW REQUIRED", report["issues"]
    deck = Presentation(BytesIO(artifacts[f"{stem}_TRAINING.pptx"]))
    run = read_deck_state(artifacts[f"{stem}_TRAINING.pptx"])
    assert any(slide_effects(slide, AnimationOptions()) for slide in run.slides)
    assert all(req["verified"] for req in trace["requirements"])
    assert "Training deck: REVIEW REQUIRED" in "\n".join(
        shape.text for shape in deck.slides[0].shapes if shape.has_text_frame)
    if name == "SOP-WH-082":
        text = "\n".join(shape.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
        assert "20 kg per single operator" in text and "two-person mechanical assists" in text
        assert not trace["annexure_criteria"]
        assert report["source_visuals"] == 5
        assert any(item["source_page"] == 2 and item["kind"] == "table" and item["status"] == "verified"
                   for item in trace["visuals"]["placements"])
        return

    placements = {req["requirement_id"]: req["slides"][0] for req in trace["requirements"]}
    if fixture:
        def source_id(label):
            return next(req.req_id for module in package.modules for req in module.requirements
                        if label.casefold() in req.group_label.casefold())

        operation = source_id("No-Load Trial Run")
        branch = source_id("Failed Inspection or Interlock Fault")
        release = source_id("Status Tag Update & Handover")
    else:
        operation, branch, release = "M04-REQ-002", "M06-REQ-001", "M04-REQ-003"
    assert placements[operation] < placements[branch] < placements[release]
    decisions = [shape.table for shape in deck.slides[placements[branch] - 1].shapes
                 if shape.name == "Decision_Table"]
    assert len(decisions) == 1
    assert decisions[0].cell(1, 0).text.startswith("If ")
    assert decisions[0].cell(1, 1).text.startswith("abort" if fixture else "quarantine")
    assert any(placements[operation] in item["slides"] for item in trace["annexure_criteria"]
               if ("no abnormal noise" if fixture else "No visible bubbles") in item["criterion"])
    if fixture:
        tool_count = next(item for item in trace["annexure_criteria"] if item["row"] == 2)
        assert tool_count["slides"][0] == placements[source_id("Reconcile Shadow-Board Tools")]
        assert placements[source_id("Reassembly & Tool Reconciliation")] not in tool_count["slides"]
        assert report["source_visuals"] == 5
        assert sum(len(shape.table.rows) - 1 for slide in deck.slides
                   for shape in slide.shapes if shape.name == "Technical_Table") == 13
    else:
        text = "\n".join(shape.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
        assert "Inspect the alignment marks on the fixture." in text
        assert "Inspect the hinge" not in text


def test_condition_split_preserves_enumeration_and_requires_an_explicit_response():
    source = "If the tray is cracked, chipped, or wet, immediately hold it for inspection."
    condition, response = conditional_parts(source)
    assert condition.endswith("or wet, ")
    assert response == "immediately hold it for inspection."
    assert condition + response == source
    assert conditional_parts("If wet or cracked, pending review.") is None
