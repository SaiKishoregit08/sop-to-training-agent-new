"""Phase 2 tests for content understanding, classification, summarization, and validation."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from src.api.main import app, get_output_dir, run_deterministic_prompt_stages
from src.assessment.service import generate_assessment
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.ppt_builder.builder import build_powerpoint
from src.prompt_engine import training_content as tc_module
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan_from_training_content
from src.prompt_engine.training_content import prepare_training_content
from src.validation.traceability_gate import TraceabilityGateError
from src.validation.training_validator import enforce_phase2_prompt_gate, validate_training_content_and_prompt

REPO_ROOT = Path(__file__).resolve().parent.parent
ENG_047_PATH = (
    REPO_ROOT
    / "samples"
    / "output"
    / "actual_ppt"
    / "SOP-ENG-047"
    / "runs"
    / "3a379e063d78468fbe7fb14637734c21"
    / "SOURCE_INVENTORY.json"
)
WH_082_PATH = (
    REPO_ROOT
    / "samples"
    / "output"
    / "actual_ppt"
    / "SOP-WH-082"
    / "runs"
    / "40781f49949741b789536a845e419d54"
    / "SOURCE_INVENTORY.json"
)
CATEGORY_DIR = REPO_ROOT / "templates" / "categories"


def _load(path: Path) -> IntermediateJSONPackage:
    if path.is_file():
        return IntermediateJSONPackage.model_validate(json.loads(path.read_text(encoding="utf-8")))
    from tests.pdf_samples import source_package, wh_082_60req_fallback

    if path == ENG_047_PATH:
        return source_package("SOP-ENG-047")
    if path == WH_082_PATH:
        return wh_082_60req_fallback()
    raise FileNotFoundError(path)


def test_sop_eng_047_phase2_classification_summarization_and_artifacts() -> None:
    """SOP-ENG-047 produces verified A/B/C classifications, condensed bullets, and passes gates."""
    pkg = _load(ENG_047_PATH)
    res = run_deterministic_prompt_stages(pkg, Settings())
    assert res.traceability_passed is True
    assert res.training_content is not None
    assert res.supporting_references_markdown is not None
    assert res.content_validation_report is not None
    assert res.content_validation_report.passed is True

    stats = res.training_content.summary_stats
    assert stats["total_eligible_requirements"] == 54
    assert stats["essential_priority_a"] == 45
    assert stats["essential_priority_a1"] > 0 and stats["essential_priority_a2"] > 0
    assert stats["supporting_priority_b"] == 8
    assert stats["reference_priority_c"] == 1
    assert stats["relocated_annexures"] == 2
    assert stats["teaching_points_count"] == 53
    assert stats["verbatim_fallback_count"] == 0

    # No duplicate or conflicting legacy M04/M05/M06 consolidation: all stay distinct.
    assert stats["consolidated_groups_count"] == 0

    # Check M04-REQ-006 trial-run decomposition matches instructional learning points.
    tp_029 = next(tp for tp in res.training_content.teaching_points if tp.source_requirement_ids == ["M04-REQ-006"])
    assert any("15-minute continuous no-load trial run" in line for line in tp_029.training_text)
    assert any("Maintain bearing housing temperature ≤ 65 °C." == line for line in tp_029.training_text)
    assert any("Monitor motor vibration and interlock stop response." == line for line in tp_029.training_text)

    # Check critical controls appear cleanly in final Gamma prompt Section 3.
    prompt = res.compiled_prompt_markdown
    assert "Verified Training Content Fidelity" in prompt
    sec3 = prompt[prompt.index("## 3. Slide-by-Slide Generation Plan"):]
    for marker in (
        "Maintain bearing housing temperature ≤ 65 °C.",
        "≤ 2 seconds",
        "±5 calendar days",
        "±10 calendar days",
        "±15 calendar days",
        "3 or more unplanned breakdowns",
        "90-day rolling period",
        "on the same shift",
        "within 24 hours",
        "minimum of 7 years",
        "whichever is longer",
    ):
        assert marker in sec3

    # Reference C items relocated cleanly to supporting_references_markdown.
    refs_md = res.supporting_references_markdown
    assert "M01-REQ-014" in refs_md
    assert "FORM-ENG-047-A" in refs_md
    assert "FORM-ENG-047-B" in refs_md


def test_sop_wh_082_and_all_eight_t05_templates_phase2() -> None:
    """Phase 2 works generically across SOP-WH-082 (T05-08) and all T05-01..T05-08 templates."""
    wh_pkg = _load(WH_082_PATH)
    wh_res = run_deterministic_prompt_stages(wh_pkg, Settings())
    assert wh_res.traceability_passed is True
    assert wh_res.training_content is not None
    u_by_id = {u.req_id: u for u in wh_res.training_content.requirements_understanding}
    # WH-082 definitions containing mandatory obligations stay Priority A (mandatory takes priority).
    assert u_by_id["M01-REQ-008"].priority == "A"
    assert u_by_id["M01-REQ-012"].priority == "A"
    assert u_by_id["M01-REQ-001"].priority == "B"
    assert u_by_id["M01-REQ-020"].priority == "C"

    template_files = sorted(CATEGORY_DIR.glob("t05_*.json"))
    assert len(template_files) == 8
    for template_path in template_files:
        raw = json.loads(template_path.read_text(encoding="utf-8"))
        raw["review_status"]["approval_status"] = "APPROVED"
        raw["review_status"]["is_training_eligible"] = True
        raw["review_status"]["watermark_required"] = False
        raw["review_status"]["blocking_reasons"] = []
        pkg = IntermediateJSONPackage.model_validate(raw)
        res = run_deterministic_prompt_stages(pkg, Settings())
        assert res.traceability_passed is True, template_path.name
        assert res.content_validation_report is not None and res.content_validation_report.passed


def test_conservative_duplicate_consolidation_merges_only_true_equivalents() -> None:
    """Exact duplicate non-sequential rules consolidate cleanly without merging distinct rules."""
    pkg = _load(ENG_047_PATH)
    raw = pkg.model_dump(mode="json")
    for mod in raw["modules"]:
        if mod["module_id"] == "M03":
            dup = copy.deepcopy(mod["requirements"][0])
            dup["req_id"] = "M03-REQ-099"
            mod["requirements"].append(dup)
            break
    mod_pkg = IntermediateJSONPackage.model_validate(raw)
    res = run_deterministic_prompt_stages(mod_pkg, Settings())
    assert res.traceability_passed is True
    assert res.training_content is not None
    assert len(res.training_content.consolidated_groups) == 1
    merged_group = res.training_content.consolidated_groups[0]
    assert set(merged_group.source_requirement_ids) == {"M03-REQ-001", "M03-REQ-099"}
    u_map = {u.req_id: u for u in res.training_content.requirements_understanding}
    assert u_map["M03-REQ-099"].disposition == "Consolidated with equivalent content"


def test_hybrid_llm_refinement_accepts_grounded_and_rejects_corrupted_proposals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Configured LLM refinement is accepted when grounded and rejected on fact mutation."""
    pkg = _load(ENG_047_PATH)
    elig = evaluate_eligibility(pkg, Settings())
    monkeypatch.setattr(tc_module, "create_instructor_client", lambda s: object())

    # 1. Valid grounded refinement for M01-REQ-001 (Purpose).
    def _valid_llm(_client, *, settings, response_model, messages):
        _ = (settings, messages)
        if response_model is tc_module._EquivalenceBatchVerdict:
            return tc_module._EquivalenceBatchVerdict(
                verdicts=[
                    tc_module._EquivalenceVerdictItem(req_id="M01-REQ-001", semantically_equivalent=True)
                ]
            )
        return tc_module._LLMBatchProposal(
            items=[
                tc_module._LLMTeachingProposal(
                    req_id="M01-REQ-001",
                    contextual_priority="B",
                    bullets=[
                        "Standardize routine PM, mechanical/sensor checks, and readiness inspections on GxP manufacturing and lab equipment.",
                        "Operate equipment within tolerances, reduce breakdowns, and prevent contamination.",
                    ],
                )
            ]
        )

    monkeypatch.setattr(tc_module, "call_structured_completion", _valid_llm)
    tc_ok = prepare_training_content(pkg, elig, Settings(llm_api_key="test-key"), use_llm=True)
    tp1 = next(tp for tp in tc_ok.teaching_points if tp.source_requirement_ids == ["M01-REQ-001"])
    assert "Standardize routine PM" in tp1.training_text[0]

    # 2. Adversarial LLM output weakens <= 65 C to < 65 C and invents 999 bar -> rejected cleanly.
    def _corrupted_llm(_client, *, settings, response_model, messages):
        _ = (settings, response_model, messages)
        return tc_module._LLMBatchProposal(
            items=[
                tc_module._LLMTeachingProposal(
                    req_id="M04-REQ-006",
                    bullets=[
                        "Confirm clear, remove LOTO, restore utilities, run 15-minute trial at < 65 °C and 999 bar.",
                    ],
                )
            ]
        )

    monkeypatch.setattr(tc_module, "call_structured_completion", _corrupted_llm)
    tc_fallback = prepare_training_content(pkg, elig, Settings(llm_api_key="test-key"), use_llm=True)
    tp6 = next(tp for tp in tc_fallback.teaching_points if tp.source_requirement_ids == ["M04-REQ-006"])
    assert "≤ 65 °C" in " ".join(tp6.training_text)
    assert "999 bar" not in " ".join(tp6.training_text)


@pytest.mark.parametrize(
    ("find_text", "replace_text", "expected_code"),
    [
        ("≤ 65 °C", "< 65 °C", "SLIDE_PROTECTED_FACT_MISSING"),
        ("on the same shift", "within 24 hours", "SLIDE_PROTECTED_FACT_MISSING"),
        (", whichever is longer", "", "SLIDE_PROTECTED_FACT_MISSING"),
        ("Never remove", "Always remove", "SLIDE_PROTECTED_FACT_MISSING"),
        ("Engineering Supervisor", "Junior Technician", "SLIDE_PROTECTED_FACT_MISSING"),
        ("3 or more unplanned breakdowns", "10 or more unplanned breakdowns", "SLIDE_PROTECTED_FACT_MISSING"),
        ("≤ 65 °C", "≤ 999 °C", "UNSUPPORTED_QUANTITY_DETECTED"),
    ],
)
def test_negative_mutations_fail_closed_in_phase2_validator(
    find_text: str, replace_text: str, expected_code: str
) -> None:
    """Tampered limits, operators, timings, negations, roles, or thresholds fail validation."""
    pkg = _load(ENG_047_PATH)
    elig = evaluate_eligibility(pkg, Settings())
    res = run_deterministic_prompt_stages(pkg, Settings())
    assert res.training_content is not None

    assert find_text in res.compiled_prompt_markdown
    mutated_prompt = res.compiled_prompt_markdown.replace(find_text, replace_text, 1)

    report = validate_training_content_and_prompt(
        pkg,
        elig,
        res.training_content,
        res.slide_plan,
        mutated_prompt,
        supporting_references_markdown=res.supporting_references_markdown,
    )
    assert report.passed is False
    assert any(f.code == expected_code for f in report.findings)
    with pytest.raises(TraceabilityGateError):
        enforce_phase2_prompt_gate(
            pkg,
            elig,
            res.training_content,
            res.slide_plan,
            mutated_prompt,
            supporting_references_markdown=res.supporting_references_markdown,
        )


def test_negative_procedure_reordering_fails_validation() -> None:
    """Swapping step sequence order in SlidePlan is caught by sequence-ordering validation."""
    pkg = _load(ENG_047_PATH)
    elig = evaluate_eligibility(pkg, Settings())
    res = run_deterministic_prompt_stages(pkg, Settings())
    assert res.training_content is not None

    bad_plan = res.slide_plan.model_copy(deep=True)
    for slide in bad_plan.module_slides:
        if slide.slide_kind == "procedures" and len(slide.teaching_points) >= 2:
            slide.teaching_points[0], slide.teaching_points[1] = (
                slide.teaching_points[1],
                slide.teaching_points[0],
            )
            break

    report = validate_training_content_and_prompt(
        pkg,
        elig,
        res.training_content,
        bad_plan,
        res.compiled_prompt_markdown,
        supporting_references_markdown=res.supporting_references_markdown,
    )
    assert report.passed is False
    assert any(f.code == "PROCEDURE_ORDER_ALTERED" for f in report.findings)


def test_phase2_api_persists_new_artifacts_and_isolates_sibling_pipelines(tmp_path: Path) -> None:
    """FastAPI persists finalized artifacts while leaving Direct PPTX, Video, and Assessment intact."""
    pkg = _load(ENG_047_PATH)
    pptx_res = build_powerpoint(pkg, Settings())
    assert pptx_res.final_validation is not None and pptx_res.final_validation.automated_checks_passed
    assess_res = generate_assessment(pkg, Settings(), count=3, mode="demo")
    assert assess_res["status"] in {"PASS", "PASS_DEMO", "PASS_WITH_WARNINGS"} or "quiz_package" in assess_res
    assert len(assess_res["quiz_package"]["questions"]) == 3

    app.dependency_overrides.clear()
    app.dependency_overrides[get_settings] = lambda: Settings(allow_unapproved_draft_review=False)
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/v1/sops/compile-from-json",
            json=copy.deepcopy(pkg.model_dump(mode="json")),
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["training_content"]["summary_stats"]["total_eligible_requirements"] == 54
        assert body["content_validation_report"]["passed"] is True
        assert (tmp_path / "SOP-ENG-047_FINALIZED_TRAINING_CONTENT.json").exists()
        assert (tmp_path / "SOP-ENG-047_SUPPORTING_REFERENCES.md").exists()
        assert (tmp_path / "SOP-ENG-047_CONTENT_VALIDATION_REPORT.json").exists()

        video_resp = client.post(
            "/api/v1/sops/compile-video-from-json?narration_mode=deterministic",
            json=copy.deepcopy(pkg.model_dump(mode="json")),
        )
        assert video_resp.status_code == 200
        assert video_resp.json()["traceability_passed"] is True
    finally:
        app.dependency_overrides.clear()
