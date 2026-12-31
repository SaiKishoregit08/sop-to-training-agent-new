"""Unit tests for Pydantic v2 T05 Intermediate JSON Package schemas (v1.2.0)."""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.core.schemas import IntermediateJSONPackage

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_T05_07 = REPO_ROOT / "templates" / "categories" / "t05_07_maintenance.json"
TEMPLATE_T05_08 = REPO_ROOT / "templates" / "categories" / "t05_08_material.json"


def _load_template(path: Path) -> dict:
    """Load a JSON category template dictionary from disk."""
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@pytest.mark.parametrize("template_path", [TEMPLATE_T05_07, TEMPLATE_T05_08])
def test_category_templates_validate_cleanly(template_path: Path) -> None:
    """Both base category JSON templates must validate against IntermediateJSONPackage."""
    payload = _load_template(template_path)
    package = IntermediateJSONPackage.model_validate(payload)
    assert package.schema_version == "1.2.0"
    assert len(package.modules) == 7


def test_realistic_multi_requirement_package_passes() -> None:
    """A realistic multi-requirement T05-07 package with >5 items in M04 validates cleanly."""
    payload = _load_template(TEMPLATE_T05_07)
    m04 = payload["modules"][3]
    assert m04["module_id"] == "M04"

    base_req = copy.deepcopy(m04["requirements"][0])
    m04["requirements"] = []
    for idx in range(1, 8):
        req = copy.deepcopy(base_req)
        req["req_id"] = f"M04-REQ-{idx:03d}"
        req["group_label"] = "Preventive Maintenance Execution" if idx <= 4 else "Post-PM Handover"
        req["statement"] = f"Execute routine maintenance step {idx} per calibrated torque spec 25 Nm."
        req["source"] = {"section": f"Section 7.{idx}", "page": 6 + (idx // 3), "page_end": None}
        req["visual_asset_ids"] = ["VIS-001"] if idx == 1 else []
        m04["requirements"].append(req)

    package = IntermediateJSONPackage.model_validate(payload)
    assert len(package.modules[3].requirements) == 7


def test_extra_field_forbidden() -> None:
    """Unknown/extra fields at any level must fail validation (extra='forbid')."""
    payload = _load_template(TEMPLATE_T05_07)
    payload["unexpected_top_level_key"] = "drift"

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        IntermediateJSONPackage.model_validate(payload)


def test_missing_module_fails() -> None:
    """Omitting any of the 7 mandatory T05 modules (M01-M07) must fail."""
    payload = _load_template(TEMPLATE_T05_07)
    payload["modules"].pop()  # Drop M07

    with pytest.raises(ValidationError, match="exact ordered pairs"):
        IntermediateJSONPackage.model_validate(payload)


def test_out_of_order_modules_fail() -> None:
    """Swapping module order (e.g., M02 before M01) must fail."""
    payload = _load_template(TEMPLATE_T05_08)
    payload["modules"][0], payload["modules"][1] = payload["modules"][1], payload["modules"][0]

    with pytest.raises(ValidationError, match="exact ordered pairs"):
        IntermediateJSONPackage.model_validate(payload)


def test_duplicate_req_id_across_modules_fails() -> None:
    """Duplicate req_id across different modules must fail global uniqueness."""
    payload = _load_template(TEMPLATE_T05_07)
    payload["modules"][1]["requirements"][0]["req_id"] = payload["modules"][0]["requirements"][0]["req_id"]

    with pytest.raises(ValidationError, match="Duplicate req_id"):
        IntermediateJSONPackage.model_validate(payload)


def test_dangling_visual_asset_id_fails() -> None:
    """Referencing a visual_asset_id absent from visual_asset_manifest must fail."""
    payload = _load_template(TEMPLATE_T05_08)
    payload["modules"][0]["requirements"][0]["visual_asset_ids"] = ["VIS-999"]

    with pytest.raises(ValidationError, match="unknown visual_asset_ids"):
        IntermediateJSONPackage.model_validate(payload)


def test_source_page_end_less_than_page_fails() -> None:
    """source.page_end < source.page must fail SourceCitation validation."""
    payload = _load_template(TEMPLATE_T05_07)
    payload["modules"][0]["requirements"][0]["source"] = {
        "section": "Section 4.1",
        "page": 5,
        "page_end": 3,
    }

    with pytest.raises(ValidationError, match="page_end"):
        IntermediateJSONPackage.model_validate(payload)


def test_invalid_presentation_enum_fails() -> None:
    """Invalid presentation hint outside the 7 allowed enum values must fail."""
    payload = _load_template(TEMPLATE_T05_08)
    payload["modules"][0]["requirements"][0]["presentation"] = "quiz_card"

    with pytest.raises(ValidationError):
        IntermediateJSONPackage.model_validate(payload)


def test_inconsistent_fail_closed_draft_eligible_fails() -> None:
    """Non-APPROVED status with is_training_eligible=True must fail closed."""
    payload = _load_template(TEMPLATE_T05_07)
    payload["review_status"]["approval_status"] = "DRAFT"
    payload["review_status"]["is_training_eligible"] = True
    payload["review_status"]["watermark_required"] = True

    with pytest.raises(ValidationError, match="Fail-closed violation"):
        IntermediateJSONPackage.model_validate(payload)
