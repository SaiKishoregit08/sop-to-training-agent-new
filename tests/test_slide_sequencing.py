"""Generic slide-sequencing tests across unseen SOP structures, all planners, and direct PPTX."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import json
import pytest
from pptx import Presentation

from src.api.main import run_deterministic_prompt_stages
from src.core.config import Settings
from src.core.requirement_text import (
    is_reference_heading,
    is_standalone_reference_requirement,
    is_technical_limit,
)
from src.core.schemas import IntermediateJSONPackage, RequirementItem
from src.ppt_builder.builder import build_powerpoint
from src.ppt_builder.composition import compose_lessons
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import (
    ModuleSlide,
    SlidePlan,
    _classify_training_topic,
    build_slide_plan,
    build_training_slide_plan,
)
from src.validation.training_validator import validate_slide_sequencing

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_T05_07 = REPO_ROOT / "templates" / "categories" / "t05_07_maintenance.json"


def _base_pkg() -> dict:
    with TEMPLATE_T05_07.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    for mod in data["modules"]:
        mod["requirements"] = []
    data["annexures"] = []
    return data


def _req(req_id: str, section: str, label: str, statement: str, page: int = 1, presentation: str = "checklist") -> dict:
    return {
        "req_id": req_id,
        "group_label": label,
        "statement": statement,
        "verbatim_limits": [],
        "exceptions": [],
        "source": {"section": section, "page": page, "page_end": None},
        "presentation": presentation,
        "visual_asset_ids": [],
        "eligibility": {"include_in_ppt": True, "reason": None},
    }


@pytest.mark.parametrize(
    "heading,expected",
    [
        ("8.0 References", True),
        ("2.0 Regulatory References & Guidelines", True),
        ("References and Associated Documents", True),
        ("Normative References", True),
        ("10.0 External References", True),
        ("Applicable Documents & Cross-References", True),
        ("Bibliography", True),
        ("Related Documents", True),
        ("Supporting Documents", True),
        ("Reference List", True),
        ("7.2.2 Reference Standard and Reagent Handling", False),
        ("5.1 Reference Thermometer Verification", False),
        ("Reference Buffer Preparation", False),
        ("Reference Sample Storage", False),
        ("6.0 Safety and Precautions", False),
    ],
)
def test_reference_heading_classification_generic(heading: str, expected: bool) -> None:
    assert is_reference_heading(heading) is expected


def test_usp_chapter_angle_brackets_not_treated_as_limits() -> None:
    assert is_technical_limit("USP General Chapter <41> — Balances") is False
    assert is_technical_limit("USP <791> pH") is False
    assert is_technical_limit("< 41 CFU") is True
    assert is_technical_limit("NMT 100 CFU") is True


def test_unseen_sop_with_references_in_m01_m04_and_m07_always_deferred_to_end() -> None:
    """Even when References appear at the start, mid-procedure, or inside M07, all planners defer them."""
    data = _base_pkg()
    data["modules"][0]["requirements"] = [
        _req("M01-REQ-001", "1.0 Purpose", "Purpose", "Define standard execution steps.", page=1),
        _req("M01-REQ-002", "2.0 Regulatory References & Guidelines", "Regulatory References", "ISO standard listing.", page=1),
        _req("M01-REQ-003", "3.0 Equipment List", "Equipment", "Use calibrated measuring devices.", page=2),
    ]
    data["modules"][1]["requirements"] = [
        _req("M02-REQ-001", "4.0 Safety Precautions", "Safety", "Wear required PPE before entry.", page=2, presentation="warning_callout"),
    ]
    data["modules"][3]["requirements"] = [
        _req("M04-REQ-001", "5.1 Execution Step One", "Step 1", "Prepare work area.", page=3, presentation="step_sequence"),
        _req("M04-REQ-002", "5.2 Related Documents", "Related Documents", "See external quality manual.", page=3),
        _req("M04-REQ-003", "5.3 Reference Standard and Reagent Handling", "Reference Standard Handling", "Verify label before weighing standard.", page=3, presentation="step_sequence"),
    ]
    data["modules"][6]["requirements"] = [
        _req("M07-REQ-001", "6.0 Records", "Records", "Complete log entry contemporaneously.", page=4),
        _req("M07-REQ-002", "7.0 Normative References & Standards", "Normative References", "External regulatory citation list.", page=4),
    ]
    pkg = IntermediateJSONPackage.model_validate(data)
    settings = Settings(allow_unapproved_draft_review=True)
    elig = evaluate_eligibility(pkg, settings)

    # Operational 'Reference Standard Handling' must NOT be treated as standalone references.
    assert is_standalone_reference_requirement("5.3 Reference Standard and Reagent Handling", "Reference Standard Handling") is False
    assert _classify_training_topic("M04", pkg.modules[3].requirements[2]) == "procedures"
    assert _classify_training_topic("M04", pkg.modules[3].requirements[1]) == "references"
    assert _classify_training_topic("M07", pkg.modules[6].requirements[1]) == "references"

    # All 3 planners must emit zero sequencing errors and place References strictly last.
    for plan in (build_slide_plan(pkg, elig), build_training_slide_plan(pkg, elig)):
        assert validate_slide_sequencing(plan) == []
        assert plan.module_slides[-1].slide_kind == "references"
        ref_req_ids = {r.req_id for r in plan.module_slides[-1].requirements}
        assert ref_req_ids == {"M01-REQ-002", "M04-REQ-002", "M07-REQ-002"}
        # Operational M04-REQ-003 stays inside operational content before References.
        op_req_ids = {r.req_id for s in plan.module_slides[:-1] for r in s.requirements}
        assert "M04-REQ-003" in op_req_ids

    # Static & Interactive prompts pass validation with zero sequencing findings.
    res = run_deterministic_prompt_stages(
        pkg, settings, use_training_arrangement=True, summarize_training_content=True,
        summarization_mode="mode_b_deterministic", interactive=True,
    )
    assert validate_slide_sequencing(res.slide_plan) == []
    assert res.content_validation_report.passed is True
    assert res.interactive_validation_report.passed is True

    # Direct PPTX composition also places References strictly last.
    lessons = compose_lessons(elig)
    assert lessons[-1].kind == "references"
    assert {e.primary.req_id for e in lessons[-1].entries} == {"M01-REQ-002", "M04-REQ-002", "M07-REQ-002"}
    pptx_res = build_powerpoint(pkg, settings)
    prs = Presentation(BytesIO(pptx_res.content))
    last_text = " ".join(sh.text_frame.text for sh in prs.slides[-1].shapes if sh.has_text_frame)
    assert "Supporting references" in last_text


def test_validator_catches_misplaced_mixed_and_inverted_slides() -> None:
    """Generic sequencing validator flags early refs, mixed refs, late purpose, and late definitions."""
    data = _base_pkg()
    pkg = IntermediateJSONPackage.model_validate(data)
    settings = Settings(allow_unapproved_draft_review=True)
    ref_req = RequirementItem.model_validate(
        _req("M01-REQ-REF", "8.0 References", "References", "External bibliography.")
    )
    op_req = RequirementItem.model_validate(
        _req("M04-REQ-001", "7.1 Procedure", "Step 1", "Execute process step.", presentation="step_sequence")
    )
    def_req = RequirementItem.model_validate(
        _req("M01-REQ-DEF", "4.0 Definitions", "Term", "Definition text.")
    )
    purp_req = RequirementItem.model_validate(
        _req("M01-REQ-PURP", "1.0 Purpose", "Purpose", "Purpose text.")
    )

    def _sl(num: int, title: str, mod: str, key: str, kind: str, reqs: list) -> ModuleSlide:
        return ModuleSlide(
            slide_number=num, slide_title=title, module_id=mod, module_key=key,
            part_index=1, total_parts=1, part_indicator="Single Slide",
            group_labels=[r.group_label for r in reqs],
            primary_presentation_hint=reqs[0].presentation,
            visual_asset_refs=[], requirements=reqs, slide_kind=kind,
        )

    plan = SlidePlan(
        total_slides=5,
        watermark_banner="",
        module_slides=[
            _sl(2, "Early References", "M01", "equipment", "references", [ref_req]),
            _sl(3, "Mixed Slide", "M01", "equipment", "equipment", [op_req, ref_req]),
            _sl(4, "Procedure", "M04", "practical_sequence", "procedures", [op_req]),
            _sl(5, "Late Purpose", "M01", "equipment", "purpose_scope", [purp_req]),
            _sl(6, "Late Definitions", "M01", "equipment", "definitions", [def_req]),
        ],
        annexure_slides=[],
    )
    codes = {f.code for f in validate_slide_sequencing(plan)}
    assert {
        "REFERENCE_SLIDE_BEFORE_CORE_CONTENT",
        "REFERENCE_MIXED_WITH_OPERATIONAL_CONTENT",
        "PURPOSE_AFTER_OPERATIONAL_CONTENT",
        "DEFINITIONS_AFTER_PROCEDURES",
    }.issubset(codes)
