"""Instructional plan fidelity, provider rejection and saved-deck verification."""

from io import BytesIO
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.util import Inches
import pytest

from src.api import main
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.first_stage import classifier, mapper
from src.ppt_builder import build_powerpoint
from src.ppt_builder import instructional_designer as designer
from src.ppt_builder.operational_wording import compact_operational_points
from src.ppt_builder.layouts import Layout, Row, paginate_rows
from src.validation.final_pptx import validate_saved_deck
from tests.test_instructional_pptx import SAMPLES, synthetic_completion, synthetic_pdf, upload_review_bundle


from tests.pdf_samples import source_package


def _package():
    return source_package()


def _replay_storyboard(client, *, settings, response_model, messages):
    payload = json.loads(messages[-1]["content"])
    topics = []
    for topic in payload["topics"]:
        selected = next((item for item in topic["requirements"] if item["category"] == "B"), None)
        teaching_points = []
        if selected and payload["mode"] != "comprehensive":
            readout = selected["verified_background_options"]
            teaching_points.append({"requirement_id": selected["id"],
                                    "text": readout[-1] if readout else [designer._sentences(selected["statement"])[0]]})
        topic_title = "Perform the documented steps" if "Perform the documented steps" in topic["title_options"] else (
            topic["title_options"][0]
        )
        topics.append({
            "topic_id": topic["topic_id"], "title": topic_title,
            "learning_objective": topic["objective_options"][0],
            "layout": topic["layout_options"][0], "teaching_points": teaching_points,
        })
    return response_model(topics=topics, suggested_main_slides=18)


@pytest.mark.parametrize("invalid", ["number", "missing condition", "unsupported title", "wrong source"])
def test_storyboard_rejects_unsupported_essential_values(monkeypatch, invalid):
    def propose(client, *, settings, response_model, messages):
        topic = next(item for item in json.loads(messages[-1]["content"])["topics"] if any(
            "18–22 N·m" in req["statement"] for req in item["requirements"]
        ))
        source = next(req for req in topic["requirements"] if "18–22 N·m" in req["statement"])
        text = source["statement"]
        choices = {
            "number": text.replace("18–22 N·m", "18–25 N·m"),
            "missing condition": text.split(";")[0],
        }
        return response_model(topics=[{
            "topic_id": topic["topic_id"],
            "title": "Release without verification" if invalid == "unsupported title" else topic["title_options"][0],
            "learning_objective": topic["objective_options"][0], "layout": topic["layout_options"][0],
            "teaching_points": [{"requirement_id": "UNKNOWN" if invalid == "wrong source" else source["id"],
                                 "text": [choices.get(invalid, text)]}],
        }])

    monkeypatch.setattr(designer, "create_instructor_client", lambda settings: object())
    monkeypatch.setattr(designer, "_request_storyboard", lambda client, settings, mode, topics: (
        propose(client, settings=settings, response_model=designer._StoryboardProposal,
                messages=[{"content": json.dumps({"topics": topics})}])
        if any("18–22 N·m" in req["statement"] for topic in topics for req in topic["requirements"])
        else designer._StoryboardProposal(topics=[])
    ))
    result = build_powerpoint(_package(), Settings(_env_file=None), training_mode="balanced", ai_storyboard=True)
    assert result.final_validation.automated_checks_passed
    assert any("rejected unsupported" in item for item in result.training_plan.diagnostics)
    assert all("18–25 N·m" not in text for topic in result.training_plan.topics
               for point in topic.teaching_points for text in point.text)


def test_training_plan_preserves_source_and_gates_saved_text():
    package = _package()
    before = package.model_dump_json()
    result = build_powerpoint(package, Settings(_env_file=None), training_mode="balanced")
    assert package.model_dump_json() == before
    assert result.final_validation.automated_checks_passed
    assert "B" in {point.category for topic in result.training_plan.topics for point in topic.teaching_points}
    assert all(placement.slides and placement.verified for placement in result.final_validation.requirements)
    deck = Presentation(BytesIO(result.content))
    added = deck.slides[0].shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(0.5))
    added.text = "Release equipment without waiting."
    modified = BytesIO()
    deck.save(modified)
    audit = validate_saved_deck(modified.getvalue(), package, result.expectations)
    assert not audit.automated_checks_passed
    assert any(item.code == "UNPLANNED_LEARNER_CONTENT" for item in audit.issues)


def test_binding_purpose_is_essential():
    req = _package().modules[0].requirements[0]
    assert designer.classify_content("M01", req.model_copy(update={
        "statement": "This procedure describes the work. Operators hold all equipment before inspection.",
    })) == "A"


def test_verified_background_summary_is_used_in_the_saved_deck(monkeypatch):
    monkeypatch.setattr(designer, "create_instructor_client", lambda settings: object())
    monkeypatch.setattr(designer, "call_structured_completion", _replay_storyboard)
    package = _package()
    result = build_powerpoint(package, Settings(_env_file=None), training_mode="balanced", ai_storyboard=True)
    point = next(p for topic in result.training_plan.topics for p in topic.teaching_points if p.category == "B")
    assert result.training_plan.schema_version == "1.2"
    assert point.sections[0].text == point.text[0]
    assert point.sections[0].kind == "context" and "This Standard Operating Procedure" not in point.text[0]
    assert len(point.text[0].split()) < len(point.source.statement.split())
    assert result.storyboard_audit.teaching_text_changes
    assert result.final_validation.automated_checks_passed
    deck = Presentation(BytesIO(result.content))
    assert any(point.text[0] in shape.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
    assert not designer.verify_point(
        point.model_copy(update={"text": ("Inspect equipment only when instructed.",)}), point.source, "B", "balanced"
    )


def test_compact_operational_wording_preserves_limits_actions_and_order():
    package = _package()
    req = next(req for module in package.modules for req in module.requirements
               if "18–22 N·m" in req.statement and req.presentation == "step_sequence")
    points = compact_operational_points(req)
    assert points and len(points) == 3
    assert "18–22 N·m" in points[0] and "calibrated" in points[0]
    assert points[1].startswith("Inspect ") and points[2].startswith("Drain ")
    assert compact_operational_points(req.model_copy(update={
        "statement": "Inspect the housings and check each valve for leakage.",
    })) is None
    assert compact_operational_points(req.model_copy(update={
        "statement": "Inspect the housing after shutdown and drain the reservoir.",
    })) is None
    assert compact_operational_points(req.model_copy(update={
        "statement": "Inspect the housing by means of the approved instrument.",
        "verbatim_limits": ["by means of the approved instrument"],
    })) is None
    result = build_powerpoint(package, Settings(_env_file=None), training_mode="balanced")
    point = next(p for topic in result.training_plan.topics for p in topic.teaching_points if p.source == req)
    assert point.text == points
    assert designer.verify_point(point, req, "A", "balanced")
    assert not designer.verify_point(point, req, "A", "balanced", allow_compact=False)
    assert not designer.verify_point(point.model_copy(update={"text": tuple(reversed(points))}), req, "A", "balanced")
    assert not designer.verify_point(point.model_copy(update={"text": points[:-1]}), req, "A", "balanced")
    assert result.final_validation.automated_checks_passed


def test_word_target_preserves_intact_rows_and_counts_preface():
    row = Row(("A brief documented operation.",))
    layout = Layout("Technical specifications", word_target=10)
    assert paginate_rows([row, row], layout, title_words=2) == [[row, row]]
    assert paginate_rows([row, row], layout, title_words=2, first_page_words=1) == [[row], [row]]
    long = Row((" ".join(["word"] * 12),))
    assert paginate_rows([long], layout, title_words=2) == [[long]]


def test_storyboard_provider_failure_is_sanitized_and_explicit(monkeypatch):
    def provider(*args, **kwargs):
        raise designer.LLMResponseValidationError("Sensitive provider response text.")

    monkeypatch.setattr(designer, "create_instructor_client", lambda settings: object())
    monkeypatch.setattr(designer, "call_structured_completion", provider)
    result = build_powerpoint(_package(), Settings(_env_file=None), training_mode="balanced", ai_storyboard=True)
    assert result.final_validation.automated_checks_passed
    assert result.storyboard_audit.error == "provider_response_validation"
    assert result.storyboard_audit.provider_invocations == 1 and result.storyboard_audit.responses == 0
    assert result.storyboard_audit.fallback_topics == len(result.training_plan.topics)
    assert "Sensitive provider" not in result.training_plan.model_dump_json()


@pytest.mark.parametrize("code", ["SOP-ENG-047", "SOP-WH-082", "SOP-TEST-072"])
def test_ai_training_plan_pdf_upload_keeps_source_and_artifacts(code, monkeypatch):
    if code == "SOP-TEST-072":
        name, pdf = f"{code}.pdf", synthetic_pdf()
        for module in (mapper, classifier):
            monkeypatch.setattr(module, "create_instructor_client", lambda settings: object())
            monkeypatch.setattr(module, "call_structured_completion", synthetic_completion)
    else:
        file, = (SAMPLES / "input_sops").glob(f"{code.replace('-', '_')}(*.pdf")
        name, pdf = file.name, file.read_bytes()
        package = source_package(code)
        monkeypatch.setattr(
            main, "_classify_and_map", lambda parsed, settings: mapper.reconcile_source_requirements(parsed, package)
        )
    monkeypatch.setattr(designer, "create_instructor_client", lambda settings: object())
    monkeypatch.setattr(designer, "call_structured_completion", _replay_storyboard)
    monkeypatch.setitem(main.app.dependency_overrides, get_settings, lambda: Settings(_env_file=None))
    export = os.environ.get("SOP_PHASE8_EXPORT")
    with TestClient(main.app) as client:
        result = upload_review_bundle(client, pdf, name, preview=bool(export), ai=True)
    report, artifacts = result["report"], result["artifacts"]
    assert report["validation_status"] == "REVIEW REQUIRED", report["issues"]
    assert report["grounding"]["status"] == "PASS"
    assert report["verified_requirements"] == report["requirements"]
    assert report["storyboard"]["provider_invocations"] > 0
    assert report["storyboard"]["responses"] > 0 and report["storyboard"]["applied_topic_ids"]
    assert f"{code}_TRAINING.pptx" in artifacts
    assert f"{code}_TRAINING_REFERENCES.md" in artifacts
    plan = designer.TrainingSlidePlan.model_validate_json(artifacts[f"{code}_TRAINING_PLAN.json"])
    assert any(topic.title == "Perform the documented steps" for topic in plan.topics)
    assert all(topic.placement == "main" for topic in plan.topics
               if any(item.category == "A" for item in topic.teaching_points))
    if export:
        target = Path(export) / code
        target.mkdir(parents=True, exist_ok=True)
        for filename, content in artifacts.items():
            (target / filename).write_bytes(content)
        if code == "SOP-TEST-072":
            (target / name).write_bytes(pdf)
