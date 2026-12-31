"""Tests for the Interactive Visual and Learner-Responsive PPT Prompt Engine."""

from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path

from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.util import Inches
import pytest

from src.api.main import app, get_output_dir, run_deterministic_prompt_stages
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine import interactive_designer as id_module
from src.prompt_engine.eligibility import DRAFT_WATERMARK_BANNER, evaluate_eligibility
from src.prompt_engine.interaction_library import load_interaction_config
from src.prompt_engine.interactive_compiler import (
    compile_interactive_powerpoint_prompt,
    compile_interactive_prompt_batches,
)
from src.prompt_engine.interactive_designer import (
    _LLMInteractiveBatchProposal,
    _LLMInteractiveSlideProposal,
    _LLMObjectEnrichment,
    build_interactive_storyboard,
)
from src.prompt_engine.paginator import build_slide_plan_from_training_content
from src.prompt_engine.training_content import prepare_training_content
from src.validation.interactive_validator import (
    enforce_interactive_prompt_gate,
    inspect_pptx_interactions,
    validate_interactive_specification,
)
from src.validation.traceability_gate import TraceabilityGateError
from tests.pdf_samples import source_package

REPO_ROOT = Path(__file__).resolve().parent.parent
CATEGORY_DIR = REPO_ROOT / "templates" / "categories"


@pytest.fixture(autouse=True)
def _clear_overrides():
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def _load_template(name: str, *, draft: bool = False) -> IntermediateJSONPackage:
    raw = json.loads((CATEGORY_DIR / name).read_text(encoding="utf-8"))
    if draft:
        raw["review_status"].update(
            approval_status="DRAFT",
            is_training_eligible=False,
            watermark_required=True,
            blocking_reasons=["Pending QA review"],
        )
    else:
        raw["review_status"].update(
            approval_status="APPROVED",
            is_training_eligible=True,
            watermark_required=False,
            blocking_reasons=[],
        )
    return IntermediateJSONPackage.model_validate(raw)


def test_interaction_library_loads_all_strategies_buckets_and_vendors() -> None:
    cfg = load_interaction_config()
    assert set(cfg.strategy_map()) == {f"I{i:02d}" for i in range(1, 11)}
    assert len(cfg.content_bucket_mappings) == 10
    assert {"microsoft_powerpoint_copilot", "gamma_ppt_api", "python_pptx_direct"} <= set(cfg.vendor_profiles)
    copilot = cfg.get_vendor_profile("microsoft_powerpoint_copilot")
    assert copilot.capabilities["native_hyperlinks"] == "supported"
    assert copilot.capabilities["interactive_overlays"] == "unverified"


def test_poc_sop_eng_047_and_wh_082_interactive_generation_and_validation() -> None:
    for sop_id in ("SOP-ENG-047", "SOP-WH-082"):
        pkg = source_package(sop_id)
        res = run_deterministic_prompt_stages(pkg, Settings(), interactive=True)
        assert res.traceability_passed is True
        sb = res.interactive_storyboard
        prompt = res.compiled_interactive_prompt_markdown
        val = res.interactive_validation_report
        assert sb is not None and prompt is not None and val is not None
        assert val.passed is True
        assert val.specification_status == "PASS"
        assert val.pptx_interaction_status == "NOT_VERIFIED_FROM_PROMPT_ONLY"
        assert sb.summary_stats["interactive_slides"] > 0
        assert sb.summary_stats["total_interactive_objects"] > 0
        assert sb.summary_stats["total_object_interactions"] > 0
        assert sb.summary_stats["total_procedure_states"] > 0
        assert sb.summary_stats["total_conversation_branches"] > 0
        assert "Learning Objective:" in prompt
        assert "Illustration Prompt:" in prompt
        assert "Fallback Visual-State Slides" in prompt
        assert "## 3. Interactive Slide-by-Slide Storyboard Plan" in prompt
        # Raw developer bracket notation must not leak into external Copilot prompts.
        assert "[clickable=True" not in prompt
        assert "states=[" not in prompt
        assert "initially_unchecked=True" not in prompt
        # Simple cover/purpose slides remain static without forced interaction.
        assert any(not s.is_interactive for s in sb.slides)
        # Active strategies cover diverse patterns (hotspots/simulation/conversation/parameters/documents).
        used_strategies = {sid for s in sb.slides for sid in s.interaction_strategies}
        assert {"I02", "I03", "I04", "I06", "I08", "I10"} & used_strategies
        # Interactive non-table slides stay visual-first without forced Markdown tables.
        non_table_nums = {
            str(s.slide_number)
            for s in sb.slides
            if s.is_interactive
            and not any(
                ms.slide_number == s.slide_number and ms.slide_archetype == "data_table"
                for ms in (res.slide_plan.module_slides if res.slide_plan else [])
            )
        }
        for section in prompt.split("### Slide ")[1:]:
            slide_num = section.split(" ", 1)[0].strip()
            if slide_num in non_table_nums:
                assert "| --- |" not in section
        learner_actions = [inter.learner_action for s in sb.slides for inter in s.interactions]
        assert len(set(learner_actions)) == len(learner_actions)
        for s in sb.slides:
            for inter in s.interactions:
                assert inter.response.instructor_explanation != inter.response.feedback_message


def test_all_eight_t05_templates_produce_valid_interactive_storyboards() -> None:
    for path in sorted(CATEGORY_DIR.glob("t05_*.json")):
        pkg = _load_template(path.name)
        res = run_deterministic_prompt_stages(pkg, Settings(), interactive=True)
        assert res.interactive_validation_report is not None
        assert res.interactive_validation_report.passed is True, path.name
        assert res.compiled_interactive_prompt_markdown is not None


def test_hybrid_llm_enrichment_accepts_grounded_and_rejects_ungrounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pkg = _load_template("t05_07_maintenance.json")
    elig = evaluate_eligibility(pkg, Settings())
    tc = prepare_training_content(pkg, elig, Settings())
    plan = build_slide_plan_from_training_content(pkg, elig, tc)
    baseline = build_interactive_storyboard(pkg, plan, Settings(), training_content=tc, use_llm=False)
    target = next(s for s in baseline.slides if s.is_interactive and s.visual_scene and s.visual_scene.objects)
    first_obj = target.visual_scene.objects[0]

    monkeypatch.setattr(id_module, "create_instructor_client", lambda _s: object())

    def _valid_llm(_client, *, settings, response_model, messages):
        _ = settings
        assert response_model is _LLMInteractiveBatchProposal
        reqs = json.loads(messages[1]["content"])["slides"]
        proposals = []
        for req in reqs:
            if req["slide_id"] != target.slide_id:
                proposals.append(
                    _LLMInteractiveSlideProposal(
                        slide_id=req["slide_id"],
                        learning_objective=f"Apply SOP requirements for {req['title']}",
                        scene_type=f"{req['content_bucket']}_scene",
                        visual_hierarchy="70 percent central illustration with 30 percent concise callouts",
                        asset_generation_prompt=f"Create a conceptual pharmaceutical illustration for {req['title']} with distinct clickable components.",
                        object_enrichments=[],
                    )
                )
            else:
                proposals.append(
                    _LLMInteractiveSlideProposal(
                        slide_id=target.slide_id,
                        learning_objective=f"Inspect and apply SOP rules for {target.title}",
                        scene_type="enriched_maintenance_bay_scene",
                        visual_hierarchy="70 percent central equipment illustration with 30 percent callouts",
                        asset_generation_prompt="Create a conceptual pharmaceutical maintenance bay illustration highlighting selectable inspection zones with clear component boundaries.",
                        object_enrichments=[
                            _LLMObjectEnrichment(
                                object_id=first_obj.object_id,
                                label=first_obj.label,
                                position="center foreground",
                                instructor_explanation=target.interactions[0].response.instruction,
                                feedback_message="SOP-grounded visual check confirmed.",
                            )
                        ],
                    )
                )
        return _LLMInteractiveBatchProposal(slides=proposals)

    monkeypatch.setattr(id_module, "call_structured_completion", _valid_llm)
    enriched = build_interactive_storyboard(
        pkg, plan, Settings(llm_api_key="test-key"), training_content=tc, use_llm=True
    )
    assert enriched.generation_mode == "hybrid_llm"
    assert enriched.llm_telemetry["llm_accepted"] >= 1
    enriched_slide = next(s for s in enriched.slides if s.slide_id == target.slide_id)
    assert enriched_slide.visual_scene is not None
    assert enriched_slide.visual_scene.scene_type == "enriched_maintenance_bay_scene"

    # Adversarial LLM injects unsupported 999 bar and quiz question -> rejected cleanly.
    def _bad_llm(_client, *, settings, response_model, messages):
        _ = (settings, response_model)
        reqs = json.loads(messages[1]["content"])["slides"]
        return _LLMInteractiveBatchProposal(
            slides=[
                _LLMInteractiveSlideProposal(
                    slide_id=req["slide_id"],
                    learning_objective="Take a quiz at 999 bar?",
                    scene_type="bad_scene",
                    visual_hierarchy="bad",
                    asset_generation_prompt="Create a bad illustration with 999 bar pressure gauge.",
                    object_enrichments=[],
                )
                for req in reqs
            ]
        )

    monkeypatch.setattr(id_module, "call_structured_completion", _bad_llm)
    fallback_sb = build_interactive_storyboard(
        pkg, plan, Settings(llm_api_key="test-key"), training_content=tc, use_llm=True
    )
    assert fallback_sb.generation_mode == "deterministic"
    assert fallback_sb.llm_telemetry["llm_accepted"] == 0
    assert fallback_sb.llm_telemetry["llm_fallback"] == fallback_sb.llm_telemetry["llm_attempted"]


def test_negative_interactive_validation_catches_mutations_and_leaks() -> None:
    pkg = source_package("SOP-ENG-047")
    elig = evaluate_eligibility(pkg, Settings())
    res = run_deterministic_prompt_stages(pkg, Settings(), interactive=True)
    assert res.interactive_storyboard is not None and res.compiled_interactive_prompt_markdown is not None
    sb = res.interactive_storyboard
    prompt = res.compiled_interactive_prompt_markdown

    # 1. Unsupported quantity in prompt Section 3
    bad_qty_prompt = prompt.replace("15-minute", "15-minute (max 999 bar)", 1)
    r1 = validate_interactive_specification(
        pkg, elig, res.slide_plan, sb, bad_qty_prompt, training_content=res.training_content
    )
    assert not r1.passed and any(f.code == "UNSUPPORTED_QUANTITY_DETECTED" for f in r1.findings)

    # 2. No-Question Rule violation in Section 3
    bad_q_prompt = prompt + "\nWhich belt deflection is correct?\n"
    r2 = validate_interactive_specification(
        pkg, elig, res.slide_plan, sb, bad_q_prompt, training_content=res.training_content
    )
    assert not r2.passed and any(f.code == "NO_QUESTION_RULE_VIOLATION" for f in r2.findings)

    # 3. Internal req_id leak in Section 3
    bad_id_prompt = prompt + "\n- Traceability leak: M04-REQ-001\n"
    r3 = validate_interactive_specification(
        pkg, elig, res.slide_plan, sb, bad_id_prompt, training_content=res.training_content
    )
    assert not r3.passed and any(f.code == "INTERNAL_ID_LEAKED" for f in r3.findings)

    # 4. Unlocked or broken procedure sequence state
    bad_sb = sb.model_copy(deep=True)
    state_slide = next(s for s in bad_sb.slides if s.state_transitions)
    state_slide.state_transitions[0].mandatory_order_locked = False
    state_slide.state_transitions[0].next_state = "WRONG-STATE"
    with pytest.raises(TraceabilityGateError):
        enforce_interactive_prompt_gate(
            pkg, elig, res.slide_plan, bad_sb, prompt, training_content=res.training_content
        )

    # 5. Overlapping hotspot bounds, missing source grounding, and missing popup/lifecycle catch
    overlap_sb = sb.model_copy(deep=True)
    hs_slide = next(s for s in overlap_sb.slides if s.is_interactive and s.visual_scene and len(s.visual_scene.objects) >= 2)
    hs_slide.visual_scene.objects[1].hotspot_bounds = hs_slide.visual_scene.objects[0].hotspot_bounds.model_copy()
    hs_slide.visual_scene.objects[0].source_requirement_ids = []
    hs_slide.interactions[0].popup_spec = None
    hs_slide.interactions[0].state_lifecycle = None
    hs_slide.interactions[0].animation.close_trigger_shape = ""
    r5 = validate_interactive_specification(
        pkg, elig, res.slide_plan, overlap_sb, prompt, training_content=res.training_content
    )
    codes = {f.code for f in r5.findings}
    assert not r5.passed
    assert {
        "HOTSPOT_OVERLAP_DETECTED",
        "MISSING_OBJECT_SOURCE_GROUNDING",
        "MISSING_POPUP_SPEC",
        "MISSING_STATE_LIFECYCLE",
        "MISSING_CLOSE_OR_RETURN_WIRING",
    } <= codes


def test_draft_watermark_and_pptx_xml_interaction_inspector() -> None:
    draft_pkg = _load_template("t05_07_maintenance.json", draft=True)
    res = run_deterministic_prompt_stages(
        draft_pkg, Settings(allow_unapproved_draft_review=True), interactive=True
    )
    assert res.compiled_interactive_prompt_markdown is not None
    assert DRAFT_WATERMARK_BANNER in res.compiled_interactive_prompt_markdown
    assert res.interactive_validation_report is not None and res.interactive_validation_report.passed

    # Static PPTX inspection reports no interactive triggers
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[6])
    s1.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.text = "Static slide"
    buf_static = BytesIO()
    prs.save(buf_static)
    insp_static = inspect_pptx_interactions(buf_static.getvalue())
    assert insp_static.status == "INSPECTED_NO_INTERACTIVE_TRIGGERS"

    # PPTX with real slide-jump click action reports real link present
    s2 = prs.slides.add_slide(prs.slide_layouts[6])
    btn = s1.shapes.add_textbox(Inches(1), Inches(2), Inches(3), Inches(0.8))
    btn.text_frame.text = "Open detail"
    btn.click_action.target_slide = s2
    buf_linked = BytesIO()
    prs.save(buf_linked)
    insp_linked = inspect_pptx_interactions(buf_linked.getvalue())
    assert insp_linked.status == "INSPECTED_LINKS_OR_TIMING_PRESENT"
    assert insp_linked.slide_jump_count == 1


def test_interactive_api_endpoints_and_vendor_fallback(tmp_path: Path) -> None:
    pkg = _load_template("t05_08_material.json")
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    # Backward compatibility: default compile-from-json keeps interactive fields None
    legacy_resp = client.post("/api/v1/sops/compile-from-json", json=pkg.model_dump(mode="json"))
    assert legacy_resp.status_code == 200
    assert legacy_resp.json()["interactive_storyboard"] is None

    # Dedicated interactive endpoint with gamma_ppt_api triggers honest fallback notes
    inter_resp = client.post(
        "/api/v1/sops/compile-interactive-from-json?vendor=gamma_ppt_api",
        json=pkg.model_dump(mode="json"),
    )
    assert inter_resp.status_code == 200
    body = inter_resp.json()
    assert body["traceability_passed"] is True
    assert body["interactive_storyboard"]["vendor_id"] == "gamma_ppt_api"
    assert body["interactive_validation_report"]["passed"] is True
    assert body["compiled_interactive_prompt_markdown"]
    assert (tmp_path / "SOP-MFG-T0508-TEMPLATE_INTERACTIVE_STORYBOARD.json").is_file()
    assert (tmp_path / "SOP-MFG-T0508-TEMPLATE_INTERACTIVE_POWERPOINT_PROMPT.md").is_file()
    assert (tmp_path / "SOP-MFG-T0508-TEMPLATE_INTERACTIVE_VALIDATION_REPORT.json").is_file()


def test_generic_checklist_illustration_hotspots_progress_and_branching() -> None:
    """Verify generic SOP inputs get unchecked checklists, paired illustration hotspots, triggers, branching, and reset."""
    pkg = _load_template("t05_06_area_cleaning.json")
    raw = pkg.model_dump(mode="json")
    raw["modules"][2]["requirements"] = [
        {
            "req_id": "M03-REQ-901",
            "group_label": "Pre-Entry Readiness",
            "statement": "Remove personal belongings and store jewelry in the personal locker before entering.",
            "verbatim_limits": [],
            "exceptions": [],
            "source": {"section": "6.1", "page": 3, "page_end": None},
            "presentation": "checklist",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        },
        {
            "req_id": "M03-REQ-902",
            "group_label": "Pre-Entry Readiness",
            "statement": "Wash hands thoroughly at the handwashing sink for a minimum of 30 seconds prior to gowning.",
            "verbatim_limits": ["minimum of 30 seconds"],
            "exceptions": [],
            "source": {"section": "6.1", "page": 3, "page_end": None},
            "presentation": "checklist",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        },
        {
            "req_id": "M03-REQ-903",
            "group_label": "Pre-Entry Readiness",
            "statement": "Verify the differential pressure indicator and door interlock are operating normally before entry.",
            "verbatim_limits": [],
            "exceptions": ["If interlock fails, do not enter and notify Area Supervisor immediately."],
            "source": {"section": "6.2", "page": 3, "page_end": None},
            "presentation": "checklist",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        },
    ]
    custom_pkg = IntermediateJSONPackage.model_validate(raw)
    res = run_deterministic_prompt_stages(custom_pkg, Settings(), interactive=True)
    assert res.traceability_passed is True
    sb = res.interactive_storyboard
    prompt = res.compiled_interactive_prompt_markdown
    assert sb is not None and prompt is not None

    m03_slide = next(s for s in sb.slides if s.module_id == "M03")
    assert m03_slide.checklist_spec is not None
    assert m03_slide.checklist_spec.initially_unchecked is True
    assert "0 of 3" in m03_slide.checklist_spec.initial_progress_label
    chk_objs = [o for o in m03_slide.visual_scene.objects if o.object_type == "checklist_item"]
    assert len(chk_objs) == 3
    assert all(o.initial_state == "unchecked" for o in chk_objs)

    hotspot_objs = [o for o in m03_slide.visual_scene.objects if o.is_illustration_hotspot]
    hotspot_labels = {o.label for o in hotspot_objs}
    assert {"Personal Locker", "Handwashing Sink", "Differential Pressure Indicator", "Door Interlock"} <= hotspot_labels
    assert all(o.hotspot_bounds is not None and o.source_requirement_ids for o in m03_slide.visual_scene.objects)
    assert all(
        i.popup_spec is not None and i.state_lifecycle is not None and i.animation.exit_animation_sequence
        for i in m03_slide.interactions
    )
    assert any(o.paired_object_ids for o in chk_objs)
    assert "Illustration Hotspot" in prompt
    assert "Transparent Hitbox:" in prompt
    assert "Learner-Triggered Only" in prompt
    assert "Close Control `" in prompt
    assert "UNCHECKED" in prompt
    assert "Trigger Shape:" in prompt
    assert "Replay & Reset:" in prompt
    # Scenario branching slides must emit structured Scenario Branching sections.
    assert any(s.scenario_branches for s in sb.slides)
    assert "Scenario Branching" in prompt


def test_dynamic_unseen_lab_sop_extracts_object_hotspots_without_hardcoding() -> None:
    """Verify completely unseen lab equipment & instrument phrases dynamically produce interactive hotspots."""
    pkg = _load_template("t05_03_laboratory_testing.json")
    raw = pkg.model_dump(mode="json")
    raw["modules"][0]["requirements"] = [
        {
            "req_id": "M01-REQ-501",
            "group_label": "Analytical Prep",
            "statement": "Operate the refrigerated centrifuge inside the biosafety cabinet and verify the calibrated pH meter before assay.",
            "verbatim_limits": [],
            "exceptions": ["If calibration status sticker is expired, place instrument out of service."],
            "source": {"section": "5.1", "page": 2, "page_end": None},
            "presentation": "labelled_diagram",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        }
    ]
    custom_pkg = IntermediateJSONPackage.model_validate(raw)
    res = run_deterministic_prompt_stages(custom_pkg, Settings(), interactive=True)
    assert res.traceability_passed is True
    assert res.interactive_validation_report is not None and res.interactive_validation_report.passed
    m01 = next(s for s in res.interactive_storyboard.slides if s.module_id == "M01")
    hs_labels = {o.label for o in m01.visual_scene.objects if o.is_illustration_hotspot}
    assert any("Centrifuge" in lbl for lbl in hs_labels)
    assert any("Cabinet" in lbl for lbl in hs_labels)
    assert any("Meter" in lbl for lbl in hs_labels)


def test_interactive_prompt_batches_preserve_global_navigation_and_traceability() -> None:
    pkg = source_package("SOP-ENG-047")
    res = run_deterministic_prompt_stages(pkg, Settings(), interactive=True, batch_size=6)
    assert res.interactive_storyboard is not None
    assert len(res.interactive_prompt_batches) >= 2
    covered_slides = []
    for batch in res.interactive_prompt_batches:
        assert f"Batch Slides `{batch.slide_start}-{batch.slide_end}` of `{batch.total_slides}`" in batch.markdown
        assert "Home -> Slide 1" in batch.markdown
        covered_slides.extend(range(batch.slide_start, batch.slide_end + 1))
    assert covered_slides == list(range(1, len(res.interactive_storyboard.slides) + 1))

    # Direct helper produces the exact same batch count.
    batches = compile_interactive_prompt_batches(
        pkg,
        res.slide_plan,
        res.interactive_storyboard,
        max_slides_per_batch=6,
    )
    assert len(batches) == len(res.interactive_prompt_batches)


def test_compile_from_json_supports_interactive_default_false_and_true_modes(tmp_path: Path) -> None:
    pkg = source_package("SOP-ENG-047")
    client = TestClient(app)

    static_resp = client.post("/api/v1/sops/compile-from-json?save_to_disk=false", json=pkg.model_dump(mode="json"))
    assert static_resp.status_code == 200
    static_body = static_resp.json()
    assert static_body["compiled_prompt_markdown"]
    assert static_body["compiled_interactive_prompt_markdown"] is None

    inter_resp = client.post(
        "/api/v1/sops/compile-from-json?save_to_disk=false&interactive=true&vendor=microsoft_powerpoint_copilot&batch_size=6",
        json=pkg.model_dump(mode="json"),
    )
    assert inter_resp.status_code == 200
    inter_body = inter_resp.json()
    assert inter_body["compiled_interactive_prompt_markdown"]
    assert inter_body["interactive_storyboard"] is not None
    assert inter_body["interactive_validation_report"]["passed"] is True
    assert len(inter_body["interactive_prompt_batches"]) >= 2


def test_copilot_create_interactive_slide_skill_mode_and_validation(tmp_path: Path) -> None:
    """Verify @Create Interactive Slide skill prompts, per-slide outputs, batches, and negative checks."""
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    for sop_id in ("SOP-ENG-047", "SOP-WH-082"):
        pkg = source_package(sop_id)
        resp = client.post(
            "/api/v1/sops/compile-from-json?save_to_disk=true&interactive=true&vendor=copilot_create_interactive_slide&batch_size=6",
            json=pkg.model_dump(mode="json"),
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["traceability_passed"] is True
        sb = body["interactive_storyboard"]
        assert sb["vendor_id"] == "copilot_create_interactive_slide"
        assert body["interactive_validation_report"]["passed"] is True
        assert body["interactive_validation_report"]["pptx_interaction_status"] == "NOT_VERIFIED_FROM_PROMPT_ONLY"
        full_md = body["compiled_interactive_prompt_markdown"]
        assert "Use @Create Interactive Slide to" in full_md
        assert "Trigger Shape:" not in full_md
        assert "Transparent Hitbox:" not in full_md
        assert "BTN_" not in full_md and "HS_" not in full_md and "CLS_" not in full_md

        slide_prompts = body["copilot_skill_slide_prompts"]
        assert len(slide_prompts) == len(sb["slides"])
        interactive_sps = [sp for sp in slide_prompts if sp["is_interactive"]]
        assert len(interactive_sps) > 0
        for sp in interactive_sps:
            assert sp["prompt_markdown"].startswith("Use @Create Interactive Slide to")
            assert "**Dynamic Details Panel" in sp["prompt_markdown"]
            assert "**Deck-Wide Context:**" in sp["prompt_markdown"]
            assert "Reset / Overview" in sp["prompt_markdown"]

        skill_dir = tmp_path / f"{sop_id}_copilot_skill_slides"
        assert skill_dir.is_dir()
        assert len(list(skill_dir.glob("Slide_*_copilot_skill.md"))) == len(slide_prompts)
        assert len(body["interactive_prompt_batches"]) >= 2

    # Negative check: missing trigger prefix and conflicting legacy trigger syntax fail validation
    pkg_eng = source_package("SOP-ENG-047")
    elig = evaluate_eligibility(pkg_eng, Settings())
    res_skill = run_deterministic_prompt_stages(
        pkg_eng,
        Settings(),
        interactive=True,
        vendor_id="copilot_create_interactive_slide",
    )
    assert res_skill.compiled_interactive_prompt_markdown is not None
    broken_skill_md = res_skill.compiled_interactive_prompt_markdown.replace(
        "Use @Create Interactive Slide to build a visual-first",
        "Trigger Shape: `BTN_FAKE` Create slide to build a visual-first",
        1,
    )
    bad_report = validate_interactive_specification(
        pkg_eng,
        elig,
        res_skill.slide_plan,
        res_skill.interactive_storyboard,
        broken_skill_md,
        training_content=res_skill.training_content,
    )
    bad_codes = {f.code for f in bad_report.findings}
    assert not bad_report.passed
    assert {"SKILL_MISSING_TRIGGER", "SKILL_CONFLICTING_LEGACY_SYNTAX"} <= bad_codes
