"""Unit tests for prompt compiler and deterministic traceability gate."""

import copy
import json
from pathlib import Path

from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine.compiler import compile_powerpoint_prompt
from src.prompt_engine.eligibility import DRAFT_WATERMARK_BANNER, evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan
from src.validation.traceability_gate import (
    SECTION_3_HEADER,
    TraceabilityGateError,
    enforce_external_prompt_gate,
    enforce_traceability_gate,
    validate_compiled_prompt,
    validate_external_prompt_content,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_T05_07 = REPO_ROOT / "templates" / "categories" / "t05_07_maintenance.json"


def _build_realistic_package(
    *,
    draft: bool = False,
    include_excluded_req: bool = False,
) -> IntermediateJSONPackage:
    """Create a realistic T05-07 package with multi-page citations, limits, assets, and annexures."""
    with TEMPLATE_T05_07.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    if draft:
        payload["review_status"]["approval_status"] = "DRAFT"
        payload["review_status"]["is_training_eligible"] = False
        payload["review_status"]["watermark_required"] = True
        payload["review_status"]["blocking_reasons"] = ["Draft review only"]

    # Add an excluded requirement in M01 to verify filtering & leak checks
    if include_excluded_req:
        excluded = copy.deepcopy(payload["modules"][0]["requirements"][0])
        excluded["req_id"] = "M01-REQ-999"
        excluded["statement"] = "Obsolete superseded lubrication note."
        excluded["verbatim_limits"] = []
        excluded["visual_asset_ids"] = []
        excluded["eligibility"] = {"include_in_ppt": False, "reason": "Superseded note"}
        payload["modules"][0]["requirements"].append(excluded)

    return IntermediateJSONPackage.model_validate(payload)


def test_end_to_end_approved_pipeline_passes_gate_without_false_positive() -> None:
    """Approved T05-07 deck compiles cleanly and passes all traceability gate checks."""
    pkg = _build_realistic_package(draft=False, include_excluded_req=True)
    settings = Settings(allow_unapproved_draft_review=False)

    decision = evaluate_eligibility(pkg, settings)
    plan = build_slide_plan(pkg, decision, max_requirements_per_slide=settings.max_requirements_per_slide)
    prompt = compile_powerpoint_prompt(pkg, plan)

    # Multi-page citation (page=6, page_end=7) from M04-REQ-001 must render as p. 6-7
    assert "[M04-REQ-001 | Section 7.2 | p. 6-7]" in prompt
    assert "[FORM-ENG-101 | Annexure 1 | p. 11-12]" in prompt
    # Excluded req must not appear in Section 3
    assert "M01-REQ-999" not in prompt.split(SECTION_3_HEADER, maxsplit=1)[1]
    governance_header = prompt.split("## 2. Mandatory Rendering", maxsplit=1)[0]
    assert "Total Slides Planned" not in governance_header
    assert f"Generate exactly `{plan.total_slides}` slides" in prompt
    assert "No Filler Slides" in prompt
    # Section 2 guardrail wording contains "quizzes" & "NOT APPROVED / INTERNAL REVIEW" — must NOT false-positive
    result = enforce_traceability_gate(pkg, decision, plan, prompt)
    assert result.passed is True
    assert result.violations == []


def test_relocated_slide_count_directive_preserves_slide_count_validation() -> None:
    package = _build_realistic_package()
    decision = evaluate_eligibility(package, Settings())
    plan = build_slide_plan(package, decision)
    prompt = compile_powerpoint_prompt(package, plan, include_internal_traceability=False)

    assert f"Generate exactly `{plan.total_slides}` slides" in prompt
    assert "Total Slides Planned" not in prompt.split("## 2. Mandatory Rendering", maxsplit=1)[0]
    assert validate_compiled_prompt(package, decision, plan, compile_powerpoint_prompt(package, plan)).passed


def test_draft_override_passes_with_watermark_and_fails_if_watermark_stripped() -> None:
    """Draft override requires watermark on every slide in Section 3."""
    pkg = _build_realistic_package(draft=True)
    settings = Settings(allow_unapproved_draft_review=True)

    decision = evaluate_eligibility(pkg, settings)
    plan = build_slide_plan(pkg, decision)
    prompt = compile_powerpoint_prompt(pkg, plan)

    result = validate_compiled_prompt(pkg, decision, plan, prompt)
    assert result.passed is True

    # Strip the watermark from Slide 2 only
    tampered = prompt.replace(f"- **Watermark:** `{DRAFT_WATERMARK_BANNER}`", "- **Watermark:** `NONE`", 1)
    failed = validate_compiled_prompt(pkg, decision, plan, tampered)
    assert failed.passed is False
    assert any(v.code == "MISSING_DRAFT_WATERMARK" for v in failed.violations)


def test_gate_fails_when_req_id_is_dropped() -> None:
    """Dropping an eligible req_id from Section 3 must fail completeness."""
    pkg = _build_realistic_package()
    decision = evaluate_eligibility(pkg, Settings())
    plan = build_slide_plan(pkg, decision)
    prompt = compile_powerpoint_prompt(pkg, plan)

    tampered = prompt.replace("M05-REQ-001", "M05-REMOVED")
    result = validate_compiled_prompt(pkg, decision, plan, tampered)
    assert result.passed is False
    assert any(v.code == "MISSING_REQ_ID" for v in result.violations)


def test_gate_fails_when_citation_section_or_page_is_altered() -> None:
    """Altering source.section or page citation in Section 3 must fail traceability."""
    pkg = _build_realistic_package()
    decision = evaluate_eligibility(pkg, Settings())
    plan = build_slide_plan(pkg, decision)
    prompt = compile_powerpoint_prompt(pkg, plan)

    tampered = prompt.replace(
        "[M04-REQ-001 | Section 7.2 | p. 6-7]",
        "[M04-REQ-001 | Section 7.2 | p. 99]",
    )
    result = validate_compiled_prompt(pkg, decision, plan, tampered)
    assert result.passed is False
    assert any(v.code == "MISSING_OR_ALTERED_CITATION" for v in result.violations)


def test_gate_fails_when_verbatim_limit_is_altered() -> None:
    """Modifying a numeric verbatim limit in Section 3 must fail limit integrity."""
    pkg = _build_realistic_package()
    decision = evaluate_eligibility(pkg, Settings())
    plan = build_slide_plan(pkg, decision)
    prompt = compile_powerpoint_prompt(pkg, plan)

    tampered = prompt.replace("25 Nm (+/- 2 Nm)", "20 Nm")
    result = validate_compiled_prompt(pkg, decision, plan, tampered)
    assert result.passed is False
    assert any(v.code == "ALTERED_OR_DROPPED_LIMIT" for v in result.violations)


def test_gate_fails_when_excluded_requirement_leaks_into_section_3() -> None:
    """An excluded requirement appearing in Section 3 must fail the gate."""
    pkg = _build_realistic_package(include_excluded_req=True)
    decision = evaluate_eligibility(pkg, Settings())
    plan = build_slide_plan(pkg, decision)
    prompt = compile_powerpoint_prompt(pkg, plan)

    tampered = prompt + "\n- **[M01-REQ-999]** Leaked excluded item.\n"
    result = validate_compiled_prompt(pkg, decision, plan, tampered)
    assert result.passed is False
    assert any(v.code == "EXCLUDED_REQ_LEAKED" for v in result.violations)


def test_gate_fails_when_quiz_or_question_is_injected_into_section_3() -> None:
    """Injecting a learner quiz or question into Section 3 must violate No-Question Rule."""
    pkg = _build_realistic_package()
    decision = evaluate_eligibility(pkg, Settings())
    plan = build_slide_plan(pkg, decision)
    prompt = compile_powerpoint_prompt(pkg, plan)

    injected = prompt + "\n### Slide 99 — Knowledge Check\n1. What is the torque tolerance?\n"
    result = validate_compiled_prompt(pkg, decision, plan, injected)
    assert result.passed is False
    assert any(v.code == "NO_QUESTION_RULE_VIOLATION" for v in result.violations)

    try:
        enforce_traceability_gate(pkg, decision, plan, injected)
        raise AssertionError("Expected TraceabilityGateError to be raised")
    except TraceabilityGateError as exc:
        assert "NO_QUESTION_RULE_VIOLATION" in str(exc)


def _build_table_archetype_package() -> IntermediateJSONPackage:
    payload = _build_realistic_package().model_dump(mode="json")
    for module in payload["modules"]:
        module["requirements"] = []
    payload["annexures"] = []
    source = {"section": "Section 5.1", "page": 4, "page_end": None}
    eligibility = {"include_in_ppt": True, "reason": None}
    payload["modules"][4]["requirements"] = [
        {
            "req_id": "M05-REQ-001",
            "group_label": "Storage Parameters",
            "statement": (
                "Parameter: Bench scale (capacity 1–300 kg; readability 0.05 kg); "
                "Method: Point-of-use; Limit: 0.05 kg"
            ),
            "verbatim_limits": ["0.05 kg"],
            "exceptions": ["If outside range, stop operation."],
            "source": source,
            "presentation": "table",
            "visual_asset_ids": [],
            "eligibility": eligibility,
        },
        {
            "req_id": "M05-REQ-002",
            "group_label": "Storage Parameters",
            "statement": (
                "Parameter: Floor scale (capacity 1–300 kg; readability 0.05 kg); "
                "Method: Point-of-use; Immediate hold; tag 'OUT OF SERVICE'; Limit: 0.05 kg"
            ),
            "verbatim_limits": ["0.05 kg"],
            "exceptions": [],
            "source": source,
            "presentation": "table",
            "visual_asset_ids": [],
            "eligibility": eligibility,
        },
    ]
    return IntermediateJSONPackage.model_validate(payload)


def test_external_gate_accepts_markdown_table_and_rejects_missing_cell_limit_or_footer() -> None:
    package = _build_table_archetype_package()
    decision = evaluate_eligibility(package, Settings())
    plan = build_slide_plan(package, decision)
    prompt = compile_powerpoint_prompt(
        package, plan, include_internal_traceability=False
    )
    assert [slide.slide_archetype for slide in plan.module_slides] == ["data_table"]
    assert "| Bench scale (capacity 1–300 kg; readability 0.05 kg) | Point-of-use |" in prompt
    assert (
        "| Floor scale (capacity 1–300 kg; readability 0.05 kg) | "
        "Point-of-use; Immediate hold; tag 'OUT OF SERVICE' |"
    ) in prompt
    assert [line for line in prompt.splitlines() if line.startswith("- **Verbatim Limits:**")] == [
        "- **Verbatim Limits:** 0.05 kg",
    ]
    assert enforce_external_prompt_gate(package, decision, plan, prompt).passed

    missing_cell = prompt.replace("Point-of-use", "", 1)
    result = validate_external_prompt_content(
        package, decision, plan, missing_cell
    )
    assert any(item.code == "EXTERNAL_REQUIREMENT_MISSING" for item in result.violations)

    missing_limit = prompt.replace("0.05 kg", "")
    result = validate_external_prompt_content(
        package, decision, plan, missing_limit
    )
    assert any(item.code == "EXTERNAL_REQUIREMENT_DETAIL_MISSING" for item in result.violations)

    footer = f"- **Footer Citation:** {plan.module_slides[0].footer_citation}"
    assert footer in prompt
    missing_footer = prompt.replace(footer, "", 1)
    result = validate_external_prompt_content(
        package, decision, plan, missing_footer
    )
    assert any(item.code == "EXTERNAL_FOOTER_CITATION_MISSING" for item in result.violations)


def test_external_gate_checks_verbatim_statements_on_table_fallback() -> None:
    payload = _build_table_archetype_package().model_dump(mode="json")
    requirements = payload["modules"][4]["requirements"]
    requirements[0]["statement"] = "Parameter: Temperature; Method: Probe A | Probe B; Limit: 2-8 C"
    requirements[1]["statement"] = "Parameter: Floor scale; Response: Hold the equipment."
    package = IntermediateJSONPackage.model_validate(payload)
    decision = evaluate_eligibility(package, Settings())
    plan = build_slide_plan(package, decision)
    assert [slide.slide_archetype for slide in plan.module_slides] == ["data_table"]

    prompt = compile_powerpoint_prompt(package, plan, include_internal_traceability=False)
    for requirement in requirements:
        assert f"**Requirement:** {requirement['statement']}" in prompt
    assert enforce_external_prompt_gate(package, decision, plan, prompt).passed

    damaged_prompt = prompt.replace(requirements[1]["statement"], "")
    result = validate_external_prompt_content(package, decision, plan, damaged_prompt)
    assert any(item.code == "EXTERNAL_REQUIREMENT_MISSING" for item in result.violations)
