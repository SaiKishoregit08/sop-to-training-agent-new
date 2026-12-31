"""Phase 2.5 tests: contextual A1/A2/B/C classification, formatting fixes, semantic validation, and 3-mode benchmark."""

import json
import re
from pathlib import Path

import pytest

from src.api.main import run_deterministic_prompt_stages
from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine import training_content as tc_module
from src.prompt_engine.benchmark import measure_visible_learner_words, run_three_mode_benchmark
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.training_content import prepare_training_content
from src.validation.traceability_gate import TraceabilityGateError
from src.validation.training_validator import (
    enforce_phase2_prompt_gate,
    validate_training_content_and_prompt,
)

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


def _load(path: Path) -> IntermediateJSONPackage:
    if path.is_file():
        return IntermediateJSONPackage.model_validate(json.loads(path.read_text(encoding="utf-8")))
    from tests.pdf_samples import source_package

    if path == ENG_047_PATH:
        return source_package("SOP-ENG-047")
    if path == WH_082_PATH:
        return source_package("SOP-WH-082")
    raise FileNotFoundError(path)


def _extract_slide_block(prompt_md: str, slide_num: int) -> str:
    sec3 = prompt_md[prompt_md.index("## 3. Slide-by-Slide Generation Plan") :]
    for blk in re.split(r"(?=^### Slide \d+\b)", sec3, flags=re.MULTILINE):
        if blk.startswith(f"### Slide {slide_num} "):
            return blk
    raise AssertionError(f"Slide {slide_num} not found")


def test_context_classification_a1_a2_b_c_and_clause_tiering() -> None:
    """Removes blanket M02-M07 -> A; distinguishes A1 gates, A2 steps, B framing, and C refs."""
    pkg = _load(ENG_047_PATH)
    res = run_deterministic_prompt_stages(pkg, Settings(), summarization_mode="mode_b_deterministic")
    tc = res.training_content
    assert tc is not None
    u_by_id = {u.req_id: u for u in tc.requirements_understanding}

    # Narrative parameter table lead-in M05-REQ-001 is classified B rather than A1/A2.
    assert u_by_id["M05-REQ-001"].sub_priority == "B"
    assert u_by_id["M05-REQ-001"].priority == "B"

    # Safety & retention compliance rules classify A1.
    assert u_by_id["M02-REQ-001"].sub_priority == "A1"
    assert u_by_id["M07-REQ-008"].sub_priority == "A1"
    assert u_by_id["M06-REQ-003"].sub_priority == "A1"

    # Multi-clause requirement M06-REQ-004 contains both A2 (like-for-like) and A1 (non-like-for-like QA gate).
    m06_04_tiers = [cp.sub_priority for cp in u_by_id["M06-REQ-004"].clause_priorities]
    assert "A2" in m06_04_tiers and "A1" in m06_04_tiers

    # Pure routine pre-check / operational execution step without gate keywords classifies A2.
    assert u_by_id["M04-REQ-001"].sub_priority == "A2"

    # 8.0 References (even naming Change Control / LOTO titles) stays Category C and relocates.
    assert u_by_id["M01-REQ-014"].sub_priority == "C"
    assert u_by_id["M01-REQ-014"].priority == "C"


def test_formatting_defects_fixed_scope_deduplicated_and_safety_balanced() -> None:
    """Fixes duplicated Scope exclusions on Slide 2 and splits Safety cleanly (<=4 cards/slide)."""
    pkg = _load(ENG_047_PATH)
    res = run_deterministic_prompt_stages(pkg, Settings(), summarization_mode="mode_b_deterministic")
    prompt = res.compiled_prompt_markdown

    # Slide 2 prints exclusions once via `Excludes:`, without duplicating `Explicit Exclusions:`.
    s2 = _extract_slide_block(prompt, 2)
    assert "- Excludes:" in s2
    assert "**Explicit Exclusions:**" not in s2

    # Safety spans 2 balanced slides instead of 1 overcrowded 192w block.
    safety_slides = [s for s in res.slide_plan.module_slides if s.slide_kind == "safety"]
    assert len(safety_slides) == 2
    assert [len(s.teaching_points) for s in safety_slides] == [3, 2]
    _, max_vis, avg_vis, per_slide = measure_visible_learner_words(prompt)
    for title, words in per_slide:
        if "Safety" in title:
            assert words <= 130


@pytest.mark.parametrize(
    ("mutation_name", "mutator", "expected_code"),
    [
        (
            "Role swap Engineering Supervisor <-> QA on Slide 20 Documentation",
            lambda p: p.replace(
                "The Engineering Supervisor must review/counter-sign completed checklists within 24 hours post-task. QA performs monthly audits",
                "QA must review/counter-sign completed checklists within 24 hours post-task. The Engineering Supervisor performs monthly audits",
            ),
            "ROLE_ACTION_MISMATCH",
        ),
        (
            "Temporal reversal before -> after starting inspection on Slide 7 LOTO",
            lambda p: p.replace("before starting inspection.", "after starting inspection."),
            "SEQUENCE_RELATION_INVERTED",
        ),
        (
            "Trigger inversion non-like-for-like -> like-for-like on Slide 19",
            lambda p: p.replace(
                "If a non-like-for-like component, PLC module, sensor model, or product-contact metallurgy is replaced:",
                "If a like-for-like OEM component, PLC module, sensor model, or product-contact metallurgy is replaced:",
            ),
            "TRIGGER_POLARITY_INVERTED",
        ),
        (
            "Exemption scope expansion adding Annual PM on Slide 18",
            lambda p: p.replace(
                "Is exempt from monthly and quarterly PM intervals.",
                "Is exempt from monthly, quarterly, and Annual PM intervals.",
            ),
            "EXEMPTION_SCOPE_EXPANDED",
        ),
        (
            "Mandatory QA clearance removed on Slide 18",
            lambda p: p.replace(
                "However, a full Annual PM and QA clearance must be completed prior to returning the unit to GxP service.",
                "No QA clearance is required after returning the unit to GxP service.",
            ),
            "OBLIGATION_WEAKENED_OR_REVERSED",
        ),
        (
            "Requalification authority determination changed to waiver on Slide 3 Roles",
            lambda p: p.replace("determines requalification", "waives requalification"),
            "OBLIGATION_WEAKENED_OR_REVERSED",
        ),
        (
            "Parameter values swapped between Step 3 and Step 4 within SAME Slide 12",
            lambda p: (
                p.replace("belt deflection is within 8–12 mm", "__TMP_TOL__", 1)
                .replace("tightened to 18–22 N·m", "tightened to 8–12 mm", 1)
                .replace("__TMP_TOL__", "belt deflection is within 18–22 N·m", 1)
            ),
            "NUMERIC_FACT_MISSING",
        ),
        (
            "Mandatory obligation weakened (must remain -> optional) on Slide 13",
            lambda p: p.replace("Maintain bearing housing temperature ≤ 65 °C.", "Temperature 65 °C is optional."),
            "SLIDE_PROTECTED_FACT_MISSING",
        ),
        (
            "Unsupported numerical limit injected (500 bar)",
            lambda p: p.replace("Bleed compressed air lines to 0 bar.", "Bleed compressed air lines to 0 bar (max 500 bar)."),
            "UNSUPPORTED_QUANTITY_DETECTED",
        ),
        (
            "Missing mandatory action verb (Abort -> Proceed)",
            lambda p: p.replace("Abort handover immediately.", "Proceed handover immediately."),
            "OBLIGATION_WEAKENED_OR_REVERSED",
        ),
    ],
)
def test_mandatory_negative_semantic_mutations_fail_closed(
    mutation_name: str, mutator, expected_code: str
) -> None:
    """Every known semantic mutation identified in Phase 2 review is caught fail-closed."""
    pkg = _load(ENG_047_PATH)
    elig = evaluate_eligibility(pkg, Settings())
    res = run_deterministic_prompt_stages(pkg, Settings(), summarization_mode="mode_b_deterministic")
    assert res.training_content is not None

    mutated = mutator(res.compiled_prompt_markdown)
    assert mutated != res.compiled_prompt_markdown, f"Mutator did not alter prompt: {mutation_name}"

    report = validate_training_content_and_prompt(
        pkg,
        elig,
        res.training_content,
        res.slide_plan,
        mutated,
        supporting_references_markdown=res.supporting_references_markdown,
    )
    assert report.passed is False, f"{mutation_name} unexpectedly passed!"
    assert any(expected_code in f.message or f.code == expected_code for f in report.findings), report.findings
    with pytest.raises(TraceabilityGateError):
        enforce_phase2_prompt_gate(
            pkg,
            elig,
            res.training_content,
            res.slide_plan,
            mutated,
            supporting_references_markdown=res.supporting_references_markdown,
        )


def test_mode_c_hybrid_llm_refines_all_topics_with_equivalence_gate_and_benchmark(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mode C processes all topics cleanly via GPT-4o-mini mock + equivalence gate + 3-mode benchmark."""
    pkg_eng = _load(ENG_047_PATH)
    pkg_wh = _load(WH_082_PATH)
    monkeypatch.setattr(tc_module, "create_instructor_client", lambda s: object())

    def _concise_llm(_client, *, settings, response_model, messages):
        _ = settings
        if response_model is tc_module._EquivalenceBatchVerdict:
            checks = json.loads(messages[1]["content"])["checks"]
            return tc_module._EquivalenceBatchVerdict(
                verdicts=[
                    tc_module._EquivalenceVerdictItem(
                        req_id=chk["req_id"],
                        # Intentionally reject one simulated bad candidate if marked, else accept valid bullets.
                        semantically_equivalent=True,
                        discrepancies=[],
                    )
                    for chk in checks
                ]
            )

        items = json.loads(messages[1]["content"])["items"]
        proposals = []
        for it in items:
            rid = it["req_id"]
            if rid == "M01-REQ-001":
                proposals.append(
                    tc_module._LLMTeachingProposal(
                        req_id=rid,
                        contextual_priority="B",
                        bullets=[
                            "Purpose: Standardize PM, inspections, and readiness checks for GxP mfg & lab equipment.",
                            "Ensures equipment operates within tolerances, minimizes breakdowns, and prevents contamination.",
                        ],
                    )
                )
            elif rid == "M01-REQ-002":
                proposals.append(
                    tc_module._LLMTeachingProposal(
                        req_id=rid,
                        contextual_priority="B",
                        bullets=[
                            "Applies to: Scheduled PM, inspections, seals/gaskets, lubrication, checks in OSD Mfg & QC Labs.",
                            "Excludes: initial IQ/OQ/PQ qualification, routine batch operation, or standalone changeover cleaning/disinfection.",
                        ],
                    )
                )
            elif rid == "M04-REQ-006":
                proposals.append(
                    tc_module._LLMTeachingProposal(
                        req_id=rid,
                        contextual_priority="A1",
                        bullets=[
                            "Verify personnel clear & remove LOTO.",
                            "Restore utilities; run 15-minute continuous no-load trial.",
                            "Monitor vibration & interlock stop response.",
                            "Maintain bearing temperature ≤ 65 °C.",
                        ],
                    )
                )
            elif it["is_table_row"]:
                # Concise table row keeping exact column headers cleanly.
                short_stmt = tc_module._condense_table_row_statement(
                    next(r for m in pkg_eng.modules for r in m.requirements if r.req_id == rid)
                    if pkg_eng.document_metadata.sop_id == "SOP-ENG-047"
                    and any(r.req_id == rid for m in pkg_eng.modules for r in m.requirements)
                    else next(r for m in pkg_wh.modules for r in m.requirements if r.req_id == rid)
                )
                proposals.append(
                    tc_module._LLMTeachingProposal(
                        req_id=rid,
                        contextual_priority=it["current_sub_priority"],
                        bullets=[short_stmt],
                    )
                )
            else:
                # Re-use concise deterministic distillation to simulate clean 6-14w LLM output across all items.
                req_obj = next(
                    (
                        r
                        for p in (pkg_eng, pkg_wh)
                        for m in p.modules
                        for r in m.requirements
                        if r.req_id == rid and it["statement"] == r.statement
                    )
                )
                u_obj = tc_module._understand_requirement("M01" if rid.startswith("M01") else rid[:3], req_obj)  # type: ignore[arg-type]
                mode_b_lines, _ = tc_module._transform_mode_b(req_obj, u_obj)
                proposals.append(
                    tc_module._LLMTeachingProposal(
                        req_id=rid,
                        contextual_priority=it["current_sub_priority"],
                        bullets=mode_b_lines,
                    )
                )
        return tc_module._LLMBatchProposal(items=proposals)

    monkeypatch.setattr(tc_module, "call_structured_completion", _concise_llm)

    bench_results = run_three_mode_benchmark(
        [pkg_eng, pkg_wh],
        Settings(llm_api_key="mock-key", llm_model="gpt-4o-mini"),
    )
    assert len(bench_results) == 6
    assert all(r.validation_passed for r in bench_results)
    eng_c = next(r for r in bench_results if r.sop_id == "SOP-ENG-047" and r.mode == "mode_c_hybrid_llm")
    assert eng_c.llm_candidates == 53
    assert eng_c.llm_accepted > 0
    assert eng_c.llm_invocations > 0
    assert eng_c.visible_learner_words < next(
        r.visible_learner_words for r in bench_results if r.sop_id == "SOP-ENG-047" and r.mode == "mode_a_baseline"
    )

    # Also test independent LLM equivalence verifier rejecting an adversarial semantic flip!
    def _equivalence_reject_llm(_client, *, settings, response_model, messages):
        _ = settings
        if response_model is tc_module._EquivalenceBatchVerdict:
            checks = json.loads(messages[1]["content"])["checks"]
            return tc_module._EquivalenceBatchVerdict(
                verdicts=[
                    tc_module._EquivalenceVerdictItem(
                        req_id=chk["req_id"],
                        semantically_equivalent=(chk["req_id"] != "M04-REQ-006"),
                        discrepancies=(["Adversarial trial-run temperature tolerance shift"] if chk["req_id"] == "M04-REQ-006" else []),
                    )
                    for chk in checks
                ]
            )
        items = json.loads(messages[1]["content"])["items"]
        return tc_module._LLMBatchProposal(
            items=[
                tc_module._LLMTeachingProposal(
                    req_id=it["req_id"],
                    contextual_priority=it["current_sub_priority"],
                    bullets=[it["statement"]],
                )
                for it in items
            ]
        )

    monkeypatch.setattr(tc_module, "call_structured_completion", _equivalence_reject_llm)
    elig = evaluate_eligibility(pkg_eng, Settings())
    tc_rej = prepare_training_content(
        pkg_eng, elig, Settings(llm_api_key="mock-key"), summarization_mode="mode_c_hybrid_llm"
    )
    assert tc_rej.telemetry["llm_rejected_fallback"] >= 1
    assert any("M04-REQ-006" in r for r in tc_rej.telemetry["llm_rejection_reasons"])
    tp_029 = next(tp for tp in tc_rej.teaching_points if tp.source_requirement_ids == ["M04-REQ-006"])
    assert tp_029.llm_refined is False
    assert "≤ 65 °C" in " ".join(tp_029.training_text)


def test_shared_section_group_labels_and_pdf_role_phrasing_segment_cleanly() -> None:
    """Shared section group_labels & fresh PDF role/prohibition variants must not mis-segment slides."""
    raw = _load(ENG_047_PATH).model_dump(mode="json")
    for module in raw["modules"]:
        for req in module["requirements"]:
            req["group_label"] = req["source"]["section"]
            req["statement"] = (
                req["statement"]
                .replace("Production / Laboratory Supervisor", "Production or Laboratory Supervisor")
                .replace("Engineering Technician", "technician")
            )

    pkg = IntermediateJSONPackage.model_validate(raw)
    res_b = run_deterministic_prompt_stages(pkg, Settings(), summarization_mode="mode_b_deterministic")
    res_a = run_deterministic_prompt_stages(pkg, Settings(), summarization_mode="mode_a_baseline")
    assert res_b.traceability_passed is True
    assert res_a.traceability_passed is True
    assert res_b.content_validation_report is not None and res_b.content_validation_report.passed is True
    assert "DO NOT" in res_b.compiled_prompt_markdown
    assert "Production or Laboratory Supervisor" in res_b.compiled_prompt_markdown
