"""Unit tests for eligibility gating and elastic slide-splitting pagination."""

import copy
import json
from pathlib import Path

import pytest

from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine.eligibility import (
    DRAFT_WATERMARK_BANNER,
    EligibilityError,
    evaluate_eligibility,
)
from src.prompt_engine.paginator import _parse_table_fields, build_slide_plan

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_T05_07 = REPO_ROOT / "templates" / "categories" / "t05_07_maintenance.json"


def _load_t05_07_dict() -> dict:
    """Load base T05-07 template JSON payload."""
    with TEMPLATE_T05_07.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _make_req(
    req_id: str,
    group_label: str = "General Group",
    presentation: str = "step_sequence",
    page: int = 6,
    page_end: int | None = None,
    include_in_ppt: bool = True,
) -> dict:
    """Construct a valid RequirementItem dictionary."""
    return {
        "req_id": req_id,
        "group_label": group_label,
        "statement": f"Perform verified step for {req_id}.",
        "verbatim_limits": ["25 Nm (+/- 2 Nm)"],
        "exceptions": [],
        "source": {"section": f"Section 7.{req_id}", "page": page, "page_end": page_end},
        "presentation": presentation,
        "visual_asset_ids": [],
        "eligibility": {
            "include_in_ppt": include_in_ppt,
            "reason": None if include_in_ppt else "Excluded note",
        },
    }


def test_module_with_three_requirements_produces_single_slide() -> None:
    """A module with <=5 eligible requirements produces 1 Single Slide."""
    payload = _load_t05_07_dict()
    for mod in payload["modules"]:
        mod["requirements"] = []
    payload["annexures"] = []

    payload["modules"][3]["requirements"] = [
        _make_req("M04-REQ-001"),
        _make_req("M04-REQ-002"),
        _make_req("M04-REQ-003"),
    ]
    pkg = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(pkg, Settings())
    plan = build_slide_plan(pkg, decision, max_requirements_per_slide=5)

    assert len(plan.module_slides) == 1
    slide = plan.module_slides[0]
    assert slide.slide_number == 2
    assert slide.part_indicator == "Single Slide"
    assert slide.slide_title == "M04: Routine Inspection, Maintenance & Handover Sequence"
    assert len(slide.requirements) == 3
    assert plan.total_slides == 2


def test_module_with_twelve_requirements_splits_into_three_parts() -> None:
    """12 requirements in one module must split into 5, 5, 2 across Part 1..3 of 3."""
    payload = _load_t05_07_dict()
    for mod in payload["modules"]:
        mod["requirements"] = []
    payload["annexures"] = []

    payload["modules"][3]["requirements"] = [
        _make_req(f"M04-REQ-{i:03d}") for i in range(1, 13)
    ]
    pkg = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(pkg, Settings())
    plan = build_slide_plan(pkg, decision, max_requirements_per_slide=5)

    assert len(plan.module_slides) == 3
    assert [len(s.requirements) for s in plan.module_slides] == [5, 5, 2]
    assert [s.part_indicator for s in plan.module_slides] == [
        "Part 1 of 3",
        "Part 2 of 3",
        "Part 3 of 3",
    ]
    assert [s.slide_title for s in plan.module_slides] == [
        "M04: Routine Inspection, Maintenance & Handover Sequence (Part 1 of 3)",
        "M04: Routine Inspection, Maintenance & Handover Sequence (Part 2 of 3)",
        "M04: Routine Inspection, Maintenance & Handover Sequence (Part 3 of 3)",
    ]
    collected_ids = [r.req_id for s in plan.module_slides for r in s.requirements]
    assert collected_ids == [f"M04-REQ-{i:03d}" for i in range(1, 13)]


def test_multi_group_module_preserves_group_label_ordering_across_splits() -> None:
    """Interleaved group_label items must be stably grouped by first-appearance order."""
    payload = _load_t05_07_dict()
    for mod in payload["modules"]:
        mod["requirements"] = []
    payload["annexures"] = []

    # Interleave Group A and Group B: A1, B1, A2, B2, A3, B3, A4
    payload["modules"][3]["requirements"] = [
        _make_req("M04-REQ-001", group_label="Group A"),
        _make_req("M04-REQ-002", group_label="Group B"),
        _make_req("M04-REQ-003", group_label="Group A"),
        _make_req("M04-REQ-004", group_label="Group B"),
        _make_req("M04-REQ-005", group_label="Group A"),
        _make_req("M04-REQ-006", group_label="Group B"),
        _make_req("M04-REQ-007", group_label="Group A"),
    ]
    pkg = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(pkg, Settings())
    plan = build_slide_plan(pkg, decision, max_requirements_per_slide=5)

    assert len(plan.module_slides) == 2
    slide_1_ids = [r.req_id for r in plan.module_slides[0].requirements]
    slide_2_ids = [r.req_id for r in plan.module_slides[1].requirements]
    # All Group A items (1,3,5,7) appear first, followed by Group B (2,4,6)
    assert slide_1_ids == ["M04-REQ-001", "M04-REQ-003", "M04-REQ-005", "M04-REQ-007", "M04-REQ-002"]
    assert slide_2_ids == ["M04-REQ-004", "M04-REQ-006"]
    assert plan.module_slides[0].group_labels == ["Group A", "Group B"]
    assert plan.module_slides[1].group_labels == ["Group B"]


def test_empty_modules_skipped_and_annexures_paginate_after_modules() -> None:
    """Modules with 0 eligible items are skipped; annexures paginate at the end."""
    payload = _load_t05_07_dict()
    # Keep M01 (1 req) and M07 (1 req), empty M02..M06
    for idx in range(1, 6):
        payload["modules"][idx]["requirements"] = []
    # Add 6 annexures to verify annexure pagination (5 + 1)
    base_annex = copy.deepcopy(payload["annexures"][0])
    payload["annexures"] = []
    for i in range(1, 7):
        annex = copy.deepcopy(base_annex)
        annex["annexure_id"] = f"FORM-ENG-{100 + i}"
        payload["annexures"].append(annex)

    pkg = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(pkg, Settings())
    plan = build_slide_plan(pkg, decision, max_requirements_per_slide=5, max_annexures_per_slide=5)

    assert [s.module_id for s in plan.module_slides] == ["M01", "M07"]
    assert len(plan.annexure_slides) == 2
    assert [s.slide_number for s in plan.module_slides] == [2, 3]
    assert [s.slide_number for s in plan.annexure_slides] == [4, 5]
    assert plan.annexure_slides[0].part_indicator == "Part 1 of 2"
    assert plan.annexure_slides[1].part_indicator == "Part 2 of 2"
    assert plan.total_slides == 1 + len(plan.module_slides) + len(plan.annexure_slides) == 5


def test_draft_eligibility_fails_closed_by_default_and_allows_with_override() -> None:
    """Unapproved DRAFT fails closed unless allow_unapproved_draft_review=True."""
    payload = _load_t05_07_dict()
    payload["review_status"]["approval_status"] = "DRAFT"
    payload["review_status"]["is_training_eligible"] = False
    payload["review_status"]["watermark_required"] = True
    payload["review_status"]["blocking_reasons"] = ["Pending QA signature"]

    pkg = IntermediateJSONPackage.model_validate(payload)

    with pytest.raises(EligibilityError, match="DRAFT"):
        evaluate_eligibility(pkg, Settings(allow_unapproved_draft_review=False))

    decision = evaluate_eligibility(pkg, Settings(allow_unapproved_draft_review=True))
    assert decision.allowed is True
    assert decision.is_draft_override is True
    assert decision.watermark_banner == DRAFT_WATERMARK_BANNER


def test_parse_table_fields_preserves_semicolons_in_cells() -> None:
    assert _parse_table_fields(
        "Scale (kg): capacity 1–300 kg; readability 0.05 kg; "
        "Control / Response: Immediate hold; tag 'OUT OF SERVICE'; "
        "Note: Select the correct setting; see SOP. Caution: Keep the unit closed."
    ) == [
        ("Scale (kg)", "capacity 1–300 kg; readability 0.05 kg"),
        ("Control / Response", "Immediate hold; tag 'OUT OF SERVICE'"),
        ("Note", "Select the correct setting; see SOP. Caution: Keep the unit closed."),
    ]
    assert _parse_table_fields("Control: Stop the unit; notify the supervisor") == []


def test_layout_archetypes_are_paginated_in_homogeneous_buckets() -> None:
    payload = _load_t05_07_dict()
    for module in payload["modules"]:
        module["requirements"] = []
    payload["annexures"] = []
    payload["modules"][4]["requirements"] = [
        _make_req("M05-REQ-001", presentation="table") | {
            "statement": "Parameter: Temperature; Limit: 2-8 C",
            "group_label": "Storage Parameters",
        },
        _make_req("M05-REQ-002", presentation="table") | {
            "statement": "Confirm the instrument is ready before use.",
            "group_label": "Storage Parameters",
        },
    ]
    payload["modules"][6]["requirements"] = [
        _make_req("M07-REQ-001", presentation="checklist") | {
            "group_label": "Responsibilities and Roles",
            "source": {"section": "Section 8 Roles", "page": 4, "page_end": None},
        },
        _make_req("M07-REQ-002", presentation="checklist") | {
            "group_label": "Records",
            "source": {"section": "Section 9 Records", "page": 5, "page_end": None},
        },
    ]
    package = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(package, Settings())
    plan = build_slide_plan(package, decision)

    m05_slides = [slide for slide in plan.module_slides if slide.module_id == "M05"]
    assert [slide.slide_archetype for slide in m05_slides] == ["data_table", "compliance_checklist"]
    assert all(len(slide.requirements) == 1 for slide in m05_slides)
    m07_slides = [slide for slide in plan.module_slides if slide.module_id == "M07"]
    assert [slide.slide_archetype for slide in m07_slides] == ["role_grid", "compliance_checklist"]
    assert all(len(slide.requirements) == 1 for slide in m07_slides)


def test_dense_requirements_split_by_character_budget() -> None:
    payload = _load_t05_07_dict()
    for module in payload["modules"]:
        module["requirements"] = []
    payload["annexures"] = []
    long_text = "Perform the documented verification in the specified sequence " + ("without omitting any required condition " * 3)
    payload["modules"][3]["requirements"] = [
        _make_req(f"M04-REQ-{index:03d}") | {"statement": f"{long_text} {index}."}
        for index in (1, 2)
    ]
    package = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(package, Settings())
    plan = build_slide_plan(
        package,
        decision,
        max_requirements_per_slide=5,
        max_chars_per_slide=300,
    )
    assert [slide.part_indicator for slide in plan.module_slides] == [
        "Part 1 of 2",
        "Part 2 of 2",
    ]


def test_footer_citations_aggregate_module_and_annexure_sources() -> None:
    payload = _load_t05_07_dict()
    for module in payload["modules"]:
        module["requirements"] = []
    payload["modules"][0]["requirements"] = [
        _make_req("M01-REQ-001") | {
            "source": {"section": "Section 2.1", "page": 2, "page_end": None}
        },
        _make_req("M01-REQ-002") | {
            "source": {"section": "Section 2.2", "page": 3, "page_end": 4}
        },
    ]
    package = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(package, Settings())
    plan = build_slide_plan(package, decision)
    assert plan.module_slides[0].footer_citation == "Section 2.1 | p. 2; Section 2.2 | p. 3-4"
    assert all(slide.footer_citation for slide in plan.annexure_slides)
    for slide in plan.annexure_slides:
        for item in slide.annexures:
            expected = f"{item.source.section} | p. {item.source.page}"
            assert expected in slide.footer_citation
