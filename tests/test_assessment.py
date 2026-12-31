"""Separate assessment pipeline tests, using the validated Intermediate JSON contract."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from src.api.main import app, get_output_dir
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.assessment.service import generate_assessment

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_PATH = REPO_ROOT / "templates" / "categories" / "t05_08_material.json"


def _load_package(*, draft: bool = False) -> IntermediateJSONPackage:
    payload = json.loads(PACKAGE_PATH.read_text(encoding="utf-8"))
    if draft:
        payload["review_status"].update(
            approval_status="DRAFT",
            is_training_eligible=False,
            watermark_required=True,
            blocking_reasons=["Pending QA approval"],
        )
    return IntermediateJSONPackage.model_validate(payload)


@pytest.fixture(autouse=True)
def _reset_dependency_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def test_assessment_auto_plans_from_sop_and_returns_separate_draft_artifacts() -> None:
    package = _load_package()

    result = generate_assessment(package, Settings(), mode="demo", count=None)

    blueprint = result["assessment_blueprint"]
    validation = result["validation_report"]
    planned_items = blueprint["items"]
    assert result["status"] == "DRAFT_REVIEW_ONLY"
    assert blueprint["assessment_strategy"]["quantity_mode"] == "dynamic_coverage_driven_auto"
    assert len(result["learner_quiz"]["items"]) == len(planned_items)
    assert len(result["answer_key"]["items"]) == len(planned_items)
    assert result["practical_checklist"]["status"] == "DRAFT_REVIEW_ONLY"
    assert result["quiz_prompt"]
    assert all(item["source"] for item in planned_items)
    assert all(item["evidence"]["statement"] in result["quiz_prompt"] for item in planned_items)
    assert validation["structural_status"] == "PASS"
    assert validation["release_status"] == "BLOCKED_PENDING_SME_QA"


def test_assessment_fails_closed_for_unapproved_sop() -> None:
    with pytest.raises(ValueError, match="not eligible"):
        generate_assessment(_load_package(draft=True), Settings(), mode="demo")


def test_assessment_rejects_package_without_requirements() -> None:
    package = _load_package()
    empty_modules = [module.model_copy(update={"requirements": []}) for module in package.modules]
    empty_package = package.model_copy(update={"modules": empty_modules})

    with pytest.raises(ValueError, match="no assessable requirements"):
        generate_assessment(empty_package, Settings(), mode="demo")


def test_llm_mode_requires_key_and_never_silently_falls_back_to_demo() -> None:
    with pytest.raises(RuntimeError, match="LLM_API_KEY is not configured"):
        generate_assessment(
            _load_package(),
            Settings(_env_file=None, llm_api_key=""),
            mode="llm",
            count=1,
        )


def test_assessment_rejects_requirement_source_page_end_outside_document() -> None:
    package = _load_package()
    payload = package.model_dump(mode="json")
    requirement = next(
        requirement
        for module in payload["modules"]
        for requirement in module["requirements"]
    )
    requirement["source"]["page_end"] = package.document_metadata.total_pages + 1
    invalid_package = IntermediateJSONPackage.model_validate(payload)

    with pytest.raises(ValueError, match="Invalid or duplicate requirement"):
        generate_assessment(invalid_package, Settings(), mode="demo")


def test_assessment_api_returns_and_saves_all_outputs_separately(tmp_path: Path) -> None:
    package = _load_package()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    app.dependency_overrides[get_settings] = lambda: Settings()
    client = TestClient(app)

    response = client.post(
        "/api/v1/assessments/generate?save_to_disk=true",
        json={"intermediate_package": package.model_dump(mode="json"), "mode": "demo"},
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "DRAFT_REVIEW_ONLY"
    assert data["validation_report"]["release_status"] == "BLOCKED_PENDING_SME_QA"
    assert data["quiz_prompt"]
    assert "practical_checklist" in data

    output_dir = tmp_path / "assessments" / package.document_metadata.sop_id
    for artifact in (
        "assessment_blueprint.json",
        "quiz_prompt.md",
        "quiz_package.json",
        "learner_quiz.json",
        "answer_key.json",
        "practical_checklist.json",
        "validation_report.json",
    ):
        assert (output_dir / artifact).is_file()
