"""Unit tests for deterministic PowerPoint prompt compilation in compiler.py."""

import json
from pathlib import Path

from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine.compiler import compile_powerpoint_prompt
from src.prompt_engine.eligibility import DRAFT_WATERMARK_BANNER, evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_T05_07 = REPO_ROOT / "templates" / "categories" / "t05_07_maintenance.json"


def _load_package(*, draft: bool = False) -> IntermediateJSONPackage:
    """Load validated T05-07 template package in APPROVED or DRAFT posture."""
    with TEMPLATE_T05_07.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if draft:
        payload["review_status"]["approval_status"] = "DRAFT"
        payload["review_status"]["is_training_eligible"] = False
        payload["review_status"]["watermark_required"] = True
        payload["review_status"]["blocking_reasons"] = ["Pending QA approval"]
    return IntermediateJSONPackage.model_validate(payload)


def test_guardrail_4_renders_cleanly_for_approved_and_draft_sops() -> None:
    """Guardrail #4 never emits awkward 'If NONE is non-empty' text on approved SOPs."""
    approved_pkg = _load_package(draft=False)
    approved_decision = evaluate_eligibility(
        approved_pkg, Settings(allow_unapproved_draft_review=False)
    )
    approved_plan = build_slide_plan(approved_pkg, approved_decision)
    approved_prompt = compile_powerpoint_prompt(approved_pkg, approved_plan)

    assert "If NONE is non-empty" not in approved_prompt
    assert "If `NONE` is non-empty" not in approved_prompt
    assert (
        "4. **Watermark Enforcement:** Document status is APPROVED; "
        "do NOT render any draft or internal-review watermark banner."
    ) in approved_prompt
    assert DRAFT_WATERMARK_BANNER not in approved_prompt
    governance_header = approved_prompt.split("## 2. Mandatory Rendering", maxsplit=1)[0]
    assert "Total Slides Planned" not in governance_header
    assert "Generate exactly `" in approved_prompt
    assert "No Filler Slides" in approved_prompt
    assert "Do not add slides that are not explicitly present in Section 3" in approved_prompt
    draft_pkg = _load_package(draft=True)
    draft_decision = evaluate_eligibility(
        draft_pkg, Settings(allow_unapproved_draft_review=True)
    )
    draft_plan = build_slide_plan(draft_pkg, draft_decision)
    draft_prompt = compile_powerpoint_prompt(draft_pkg, draft_plan)

    assert (
        '4. **Watermark Enforcement:** MANDATORY WATERMARK: Render '
        f'"{DRAFT_WATERMARK_BANNER}" prominently on the Title Slide '
        "and in the header of every subsequent slide."
    ) in draft_prompt


def test_external_prompt_renders_archetype_native_content_and_slide_footers() -> None:
    payload = _load_package().model_dump(mode="json")
    for module in payload["modules"]:
        module["requirements"] = []
    payload["annexures"] = []
    payload["modules"][3]["requirements"] = [
        {
            "req_id": "M04-REQ-001",
            "group_label": "Execution",
            "statement": "Verify the equipment status before starting the operation.",
            "verbatim_limits": [],
            "exceptions": [],
            "source": {"section": "Section 4.1", "page": 3, "page_end": None},
            "presentation": "step_sequence",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        }
    ]
    payload["modules"][4]["requirements"] = [
        {
            "req_id": "M05-REQ-001",
            "group_label": "Parameters",
            "statement": "Parameter: Temperature; Limit: 2-8 C",
            "verbatim_limits": ["2-8 C"],
            "exceptions": [],
            "source": {"section": "Section 5.1", "page": 4, "page_end": None},
            "presentation": "table",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        },
        {
            "req_id": "M05-REQ-002",
            "group_label": "Parameters",
            "statement": "Parameter: Humidity; Limit: <= 60%",
            "verbatim_limits": ["<= 60%"],
            "exceptions": [],
            "source": {"section": "Section 5.1", "page": 4, "page_end": None},
            "presentation": "table",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        },
    ]
    package = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(package, Settings())
    plan = build_slide_plan(package, decision)
    prompt = compile_powerpoint_prompt(
        package, plan, include_internal_traceability=False
    )
    section_3 = prompt.split("## 3. Slide-by-Slide Generation Plan", maxsplit=1)[1]

    assert "| Parameter | Limit | Source |" in section_3
    assert "| Temperature | 2-8 C | Section 5.1 \\| p. 4 |" in section_3
    assert "1. **Requirement:** Verify the equipment status before starting the operation." in section_3
    assert all("- **Footer Citation:** " + slide.footer_citation in section_3 for slide in plan.module_slides)
    assert "- **Slide Archetype:** `data_table`" in section_3
    assert "- **Slide Archetype:** `numbered_steps`" in section_3


def test_external_scope_and_role_grid_keep_exclusions_and_role_labels() -> None:
    payload = _load_package().model_dump(mode="json")
    scope = payload["modules"][0]["requirements"][0]
    role = payload["modules"][6]["requirements"][0]
    for module in payload["modules"]:
        module["requirements"] = []
    payload["annexures"] = []
    exclusion = "Equipment awaiting release is excluded."
    payload["modules"][0]["requirements"] = [
        scope | {
            "group_label": "Purpose and Scope",
            "statement": "This procedure applies to released equipment.",
            "exceptions": [exclusion],
        }
    ]
    payload["modules"][6]["requirements"] = [
        role | {
            "req_id": f"M07-REQ-{index:03d}",
            "group_label": name,
            "statement": statement,
            "source": {"section": "Responsibilities", "page": 10},
        }
        for index, (name, statement) in enumerate(
            [("Operator", "Record the result."), ("Supervisor", "Review the record.")], start=1
        )
    ]
    package = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(package, Settings())
    plan = build_slide_plan(package, decision)
    prompt = compile_powerpoint_prompt(package, plan, include_internal_traceability=False)

    assert [slide.slide_archetype for slide in plan.module_slides] == ["two_column_scope", "role_grid"]
    assert f"**Explicit Exclusions:** {exclusion}" in prompt
    assert prompt.count(exclusion) == 1
    assert "- **Operator:** Record the result." in prompt
    assert "- **Supervisor:** Review the record." in prompt
