"""Deterministic validation for InteractiveStoryboard, compiled prompts, and optional PPTX interactions."""

from __future__ import annotations

from io import BytesIO
import re
from typing import Literal

from pptx import Presentation
from pydantic import Field

from src.core.schemas import IntermediateJSONPackage, StrictContractModel
from src.first_stage.source_obligations import QUANTITY_RE, normalized_text, quantity_key
from src.prompt_engine.compiler import format_page_citation
from src.prompt_engine.eligibility import DRAFT_WATERMARK_BANNER, EligibilityDecision
from src.prompt_engine.interaction_library import load_interaction_config
from src.prompt_engine.interactive_storyboard import CopilotSkillSlidePrompt, InteractiveStoryboard
from src.prompt_engine.paginator import SlidePlan
from src.prompt_engine.training_content import TrainingContentPackage
from src.validation.traceability_gate import (
    TraceabilityGateError,
    enforce_no_question_rule,
)

INTERACTIVE_SECTION_3_HEADER = "## 3. Interactive Slide-by-Slide Storyboard Plan"
_INTERNAL_ID_LEAK_RE = re.compile(r"\b(?:M0[1-7](?:-REQ-\d{3,})?)\b")
_SLIDE_SPLIT_RE = re.compile(r"(?=^### Slide \d+\b)", flags=re.MULTILINE)


class InteractiveValidationFinding(StrictContractModel):
    """Single validation finding for interactive storyboard or compiled prompt."""

    code: str
    severity: Literal["error", "warning"] = "error"
    target_id: str
    message: str


class PPTXInteractionInspection(StrictContractModel):
    """Actual PPTX XML inspection result (distinct from prompt-level validation)."""

    inspected: bool = False
    status: Literal["NOT_VERIFIED_FROM_PROMPT_ONLY", "INSPECTED_NO_INTERACTIVE_TRIGGERS", "INSPECTED_LINKS_OR_TIMING_PRESENT"] = (
        "NOT_VERIFIED_FROM_PROMPT_ONLY"
    )
    slide_count: int = 0
    hyperlink_count: int = 0
    slide_jump_count: int = 0
    timing_node_slides: int = 0
    notes: str = "Prompt validation alone does not verify runtime PowerPoint behavior."


class InteractiveValidationReport(StrictContractModel):
    """Machine-readable audit report distinguishing prompt spec checks from PPTX runtime checks."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    sop_id: str
    vendor_id: str
    passed: bool
    specification_status: Literal["PASS", "FAIL"]
    pptx_interaction_status: str
    total_slides_checked: int
    interactive_slides_checked: int
    objects_checked: int
    interactions_checked: int
    states_checked: int
    checks_performed: list[str] = Field(default_factory=list)
    findings: list[InteractiveValidationFinding] = Field(default_factory=list)
    pptx_inspection: PPTXInteractionInspection = Field(default_factory=PPTXInteractionInspection)


def inspect_pptx_interactions(pptx_bytes: bytes) -> PPTXInteractionInspection:
    """Inspect an exported PPTX archive for real XML hyperlinks, slide jumps, and timing nodes."""
    deck = Presentation(BytesIO(pptx_bytes))
    hyperlink_count = 0
    slide_jump_count = 0
    timing_slides = 0
    for slide in deck.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:
                        if getattr(run.hyperlink, "address", None):
                            hyperlink_count += 1
            if getattr(shape, "click_action", None) is not None:
                action = shape.click_action
                if getattr(action, "target_slide", None) is not None:
                    slide_jump_count += 1
                elif getattr(getattr(action, "hyperlink", None), "address", None):
                    hyperlink_count += 1
        # Check OpenXML timing/animation nodes directly on slide element.
        if slide._element.xpath(".//*[local-name()='timing']"):
            timing_slides += 1

    has_real = (hyperlink_count + slide_jump_count + timing_slides) > 0
    return PPTXInteractionInspection(
        inspected=True,
        status=(
            "INSPECTED_LINKS_OR_TIMING_PRESENT"
            if has_real
            else "INSPECTED_NO_INTERACTIVE_TRIGGERS"
        ),
        slide_count=len(deck.slides),
        hyperlink_count=hyperlink_count,
        slide_jump_count=slide_jump_count,
        timing_node_slides=timing_slides,
        notes=(
            "Inspected actual PPTX XML links/slide-jumps/timing nodes; full playback still requires PowerPoint desktop/Copilot verification."
            if has_real
            else "Inspected PPTX contains no XML hyperlinks, slide jumps, or animation timing nodes."
        ),
    )


def validate_interactive_specification(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    slide_plan: SlidePlan,
    storyboard: InteractiveStoryboard,
    compiled_prompt: str,
    *,
    training_content: TrainingContentPackage | None = None,
    skill_slide_prompts: list[CopilotSkillSlidePrompt] | None = None,
    pptx_bytes: bytes | None = None,
    config_path: str | None = None,
) -> InteractiveValidationReport:
    """Validate InteractiveStoryboard JSON and compiled interactive prompt against GxP & design rules."""
    config = load_interaction_config(config_path)
    valid_strategies = set(config.strategy_map())
    vendor_profile = config.get_vendor_profile(storyboard.vendor_id)

    findings: list[InteractiveValidationFinding] = []
    checks = [
        "source_content_completeness",
        "protected_numeric_limits",
        "source_citation_accuracy",
        "interaction_strategy_validity",
        "unique_object_and_interaction_ids",
        "object_reference_integrity",
        "action_response_animation_completeness",
        "state_transition_and_procedure_order",
        "checklist_initial_unchecked_and_progress",
        "scenario_branching_completeness",
        "animation_trigger_and_reset_wiring",
        "hotspot_non_overlap_and_bounds",
        "object_source_grounding_and_lifecycle",
        "popup_and_close_control_wiring",
        "navigation_and_replay_controls",
        "copilot_skill_trigger_and_structure",
        "no_question_rule_and_no_internal_ids",
        "watermark_consistency",
        "unsupported_quantity_guard",
        "vendor_capability_and_fallback",
        "contradictory_static_vs_interactive_guard",
    ]

    def add(code: str, target_id: str, message: str, severity: Literal["error", "warning"] = "error") -> None:
        findings.append(
            InteractiveValidationFinding(
                code=code,
                severity=severity,
                target_id=target_id,
                message=message,
            )
        )

    if len(storyboard.slides) != slide_plan.total_slides:
        add(
            "STORYBOARD_SLIDE_COUNT_MISMATCH",
            "storyboard",
            f"Expected {slide_plan.total_slides} slides matching SlidePlan, got {len(storyboard.slides)}.",
        )

    # 1. Unique object & interaction IDs, valid strategy IDs, complete actions/states, navigation & fallback.
    seen_object_ids: set[str] = set()
    seen_interaction_ids: set[str] = set()
    total_objects = 0
    total_interactions = 0
    total_states = 0

    for slide in storyboard.slides:
        for sid in slide.interaction_strategies:
            if sid not in valid_strategies:
                add("INVALID_STRATEGY_ID", slide.slide_id, f"Unknown interaction strategy '{sid}'.")

        if slide.is_interactive:
            if not slide.interaction_strategies:
                add("INTERACTIVE_NO_STRATEGIES", slide.slide_id, "Interactive slide has no interaction_strategies.")
            if slide.visual_scene is None or not slide.visual_scene.objects:
                add("INTERACTIVE_NO_OBJECTS", slide.slide_id, "Interactive slide must define visual_scene.objects.")
            if not slide.interactions:
                add("INTERACTIVE_NO_DEFINITIONS", slide.slide_id, "Interactive slide has no ObjectInteraction items.")
            if not slide.navigation.replay or slide.navigation.auto_advance:
                add(
                    "INVALID_INTERACTIVE_NAVIGATION",
                    slide.slide_id,
                    "Interactive slides must enable replay=True and keep auto_advance=False.",
                )
            if slide.fallback.linked_detail_slides and not slide.fallback.return_to_parent:
                add(
                    "FALLBACK_MISSING_RETURN",
                    slide.slide_id,
                    "Linked detail fallback slides must provide return_to_parent=True.",
                )

            if slide.visual_scene is not None:
                if len(slide.visual_scene.asset_generation_prompt.strip()) < 20:
                    add("WEAK_ASSET_PROMPT", slide.slide_id, "Visual asset generation prompt is too brief.")
                obj_ids_on_slide = {obj.object_id for obj in slide.visual_scene.objects}
                for obj in slide.visual_scene.objects:
                    total_objects += 1
                    if obj.object_id in seen_object_ids:
                        add("DUPLICATE_OBJECT_ID", slide.slide_id, f"Duplicate object_id '{obj.object_id}'.")
                    seen_object_ids.add(obj.object_id)
                    if not obj.source_requirement_ids:
                        add(
                            "MISSING_OBJECT_SOURCE_GROUNDING",
                            obj.object_id,
                            f"InteractiveObject '{obj.object_id}' has no source_requirement_ids provenance.",
                        )

                # Verify non-overlapping spatial hotspot geometry on slide canvas.
                bounded_objs = [o for o in slide.visual_scene.objects if o.hotspot_bounds is not None]
                for i, obj_a in enumerate(bounded_objs):
                    ba = obj_a.hotspot_bounds
                    assert ba is not None
                    if ba.x_pct + ba.width_pct > 100.0 or ba.y_pct + ba.height_pct > 100.0:
                        add(
                            "HOTSPOT_OUT_OF_BOUNDS",
                            obj_a.object_id,
                            f"Hotspot bounds exceed 100 percent slide canvas for '{obj_a.object_id}'.",
                        )
                    for obj_b in bounded_objs[i + 1 :]:
                        bb = obj_b.hotspot_bounds
                        assert bb is not None
                        overlaps = (
                            ba.x_pct < (bb.x_pct + bb.width_pct)
                            and bb.x_pct < (ba.x_pct + ba.width_pct)
                            and ba.y_pct < (bb.y_pct + bb.height_pct)
                            and bb.y_pct < (ba.y_pct + ba.height_pct)
                        )
                        if overlaps:
                            add(
                                "HOTSPOT_OVERLAP_DETECTED",
                                slide.slide_id,
                                f"Hotspots '{obj_a.object_id}' and '{obj_b.object_id}' overlap on canvas.",
                            )

                for inter in slide.interactions:
                    total_interactions += 1
                    if inter.interaction_id in seen_interaction_ids:
                        add(
                            "DUPLICATE_INTERACTION_ID",
                            slide.slide_id,
                            f"Duplicate interaction_id '{inter.interaction_id}'.",
                        )
                    seen_interaction_ids.add(inter.interaction_id)
                    if inter.target_object not in obj_ids_on_slide:
                        add(
                            "INVALID_OBJECT_REF",
                            inter.interaction_id,
                            f"Targets missing object '{inter.target_object}'.",
                        )
                    if inter.strategy_id not in valid_strategies:
                        add("INVALID_STRATEGY_ID", inter.interaction_id, f"Invalid strategy '{inter.strategy_id}'.")
                    if not inter.learner_action.strip() or not inter.response.instruction.strip() or not inter.close_action.strip():
                        add(
                            "INCOMPLETE_INTERACTION_SPEC",
                            inter.interaction_id,
                            "Interaction must define learner_action, response.instruction, and close_action.",
                        )
                    if not inter.animation.visual_state_change.strip():
                        add(
                            "INCOMPLETE_ANIMATION_SPEC",
                            inter.interaction_id,
                            "Animation must specify visual_state_change.",
                        )
                    if not inter.animation.trigger_shape_name.strip() or not inter.animation.powerpoint_animation_sequence:
                        add(
                            "MISSING_ANIMATION_TRIGGER_WIRING",
                            inter.interaction_id,
                            "Interactive animation must define trigger_shape_name and powerpoint_animation_sequence.",
                        )
                    if (
                        inter.animation.execution_mode != "learner_triggered_only"
                        or not inter.animation.close_trigger_shape.strip()
                        or not inter.animation.exit_animation_sequence
                    ):
                        add(
                            "MISSING_CLOSE_OR_RETURN_WIRING",
                            inter.interaction_id,
                            "Interactive animation must set execution_mode='learner_triggered_only' and define close_trigger_shape and exit_animation_sequence.",
                        )
                    if inter.popup_spec is None or not inter.popup_spec.close_button_id.strip():
                        add(
                            "MISSING_POPUP_SPEC",
                            inter.interaction_id,
                            "ObjectInteraction must define popup_spec with an explicit close_button_id.",
                        )
                    if inter.state_lifecycle is None or len(inter.state_lifecycle.valid_transitions) < 2:
                        add(
                            "MISSING_STATE_LIFECYCLE",
                            inter.interaction_id,
                            "ObjectInteraction must define a complete state_lifecycle with valid_transitions.",
                        )

            # Interactive Checklist (I07) initial unchecked & progress indicator validation
            if "I07" in slide.interaction_strategies:
                if slide.checklist_spec is None or not slide.checklist_spec.initially_unchecked:
                    add(
                        "CHECKLIST_NOT_INITIALLY_UNCHECKED",
                        slide.slide_id,
                        "I07 interactive checklist slide must define checklist_spec with initially_unchecked=True.",
                    )
                chk_objs = [
                    obj
                    for obj in (slide.visual_scene.objects if slide.visual_scene else [])
                    if obj.object_type == "checklist_item"
                ]
                if not chk_objs or any(obj.initial_state != "unchecked" for obj in chk_objs):
                    add(
                        "CHECKLIST_NOT_INITIALLY_UNCHECKED",
                        slide.slide_id,
                        "All I07 checklist_item objects must start with initial_state='unchecked'.",
                    )

            # Scenario Branching (I06) validation
            if "I06" in slide.interaction_strategies and not slide.scenario_branches:
                add(
                    "SCENARIO_BRANCHING_MISSING",
                    slide.slide_id,
                    "Scenario branching strategy (I06) requires explicit scenario_branches.",
                )

            if not {"Previous", "Next", "Home", "Replay_Reset"}.issubset(slide.navigation_bindings):
                add(
                    "MISSING_RESET_OR_RETURN_CONTROLS",
                    slide.slide_id,
                    "Interactive slide must bind Previous, Next, Home, and Replay_Reset navigation controls.",
                )

            # Sequential state transition checks for I04 / I05
            if any(s in slide.interaction_strategies for s in ("I04", "I05")):
                if not slide.state_transitions:
                    add(
                        "MISSING_PROCEDURE_STATES",
                        slide.slide_id,
                        "Sequential/simulation strategy (I04/I05) requires explicit state_transitions.",
                    )
                else:
                    state_ids = [st.state_id for st in slide.state_transitions]
                    for idx, st in enumerate(slide.state_transitions, start=1):
                        total_states += 1
                        if st.step_order != idx:
                            add(
                                "INVALID_STATE_ORDER",
                                st.state_id,
                                f"Expected step_order={idx}, got {st.step_order}.",
                            )
                        if not st.mandatory_order_locked:
                            add(
                                "UNSAFE_ORDER_BYPASS",
                                st.state_id,
                                "Procedure state must enforce mandatory_order_locked=True.",
                            )
                        expected_next = state_ids[idx] if idx < len(state_ids) else f"{slide.slide_id}-DONE"
                        if st.next_state != expected_next:
                            add(
                                "BROKEN_STATE_TRANSITION",
                                st.state_id,
                                f"Expected next_state='{expected_next}', got '{st.next_state}'.",
                            )

            # Vendor capability compatibility & fallback check
            for sid in slide.interaction_strategies:
                strat = config.get_strategy(sid)
                needs_fallback = any(
                    vendor_profile.capabilities.get(cap, "unverified") != "supported"
                    for cap in strat.vendor_capability_requirements
                )
                if needs_fallback and not slide.fallback.implementation.strip():
                    add(
                        "MISSING_VENDOR_FALLBACK",
                        slide.slide_id,
                        f"Vendor '{vendor_profile.vendor_id}' requires an explicit fallback for {sid}.",
                    )
        else:
            if slide.interactions or slide.state_transitions:
                add(
                    "CONTRADICTORY_STATIC_INTERACTIVE",
                    slide.slide_id,
                    "Slide marked is_interactive=False cannot carry interactions or state_transitions.",
                )

    # 2. Validate mandatory procedure sequence preservation (M04).
    source_m04_order = [r.req_id for r in eligibility.eligible_requirements_by_module.get("M04", [])]
    observed_m04_order: list[str] = []
    for slide in storyboard.slides:
        if slide.module_id == "M04":
            for inter in slide.interactions:
                for rid in inter.source_requirement_ids:
                    if rid in source_m04_order and rid not in observed_m04_order:
                        observed_m04_order.append(rid)
    expected_m04_subset = [rid for rid in source_m04_order if rid in set(observed_m04_order)]
    if observed_m04_order != expected_m04_subset:
        add(
            "PROCEDURE_SEQUENCE_ALTERED",
            "storyboard.M04",
            f"M04 interaction sequence altered: expected {expected_m04_subset}, got {observed_m04_order}.",
        )

    # 3. Validate compiled prompt Section 3 content, citations, limits, watermark, No-Question, and ID isolation.
    sec3_idx = compiled_prompt.find(INTERACTIVE_SECTION_3_HEADER)
    if sec3_idx < 0:
        add(
            "MISSING_INTERACTIVE_SECTION_3",
            "compiled_prompt",
            f"Compiled prompt missing '{INTERACTIVE_SECTION_3_HEADER}'.",
        )
    else:
        sec3 = compiled_prompt[sec3_idx:]
        sec3_norm = normalized_text(sec3.replace("\\|", " ").replace("|", " "))
        slide_blocks = [b for b in _SLIDE_SPLIT_RE.split(sec3) if b.startswith("### Slide ")]
        if len(slide_blocks) != len(storyboard.slides):
            add(
                "PROMPT_SLIDE_COUNT_MISMATCH",
                "compiled_prompt",
                f"Expected {len(storyboard.slides)} slide blocks in prompt, found {len(slide_blocks)}.",
            )
        else:
            is_skill_mode = storyboard.vendor_id == "copilot_create_interactive_slide"
            for spec, blk in zip(storyboard.slides, slide_blocks):
                if not spec.is_interactive:
                    continue
                if is_skill_mode:
                    if "Use @Create Interactive Slide to" not in blk:
                        add(
                            "SKILL_MISSING_TRIGGER",
                            spec.slide_id,
                            f"Copilot skill slide {spec.slide_id} must begin with 'Use @Create Interactive Slide to'.",
                        )
                    required_markers = (
                        "Visual Scene",
                        "Clickable Objects:",
                        "Interaction Behaviour:",
                        "Dynamic Details Panel",
                        "Animation Behaviour:",
                        "Deck-Wide Context:",
                        "Reset / Overview",
                    )
                    missing_markers = [m for m in required_markers if m not in blk]
                    if missing_markers:
                        add(
                            "SKILL_MISSING_SECTION_STRUCTURE",
                            spec.slide_id,
                            f"Copilot skill slide {spec.slide_id} missing required sections: {', '.join(missing_markers)}.",
                        )
                    legacy_tokens = ("Trigger Shape:", "Transparent Hitbox:", "BTN_", "HS_", "CLS_", "POP_")
                    found_legacy = [t for t in legacy_tokens if t in blk]
                    if found_legacy:
                        add(
                            "SKILL_CONFLICTING_LEGACY_SYNTAX",
                            spec.slide_id,
                            f"Copilot skill slide {spec.slide_id} contains conflicting conventional trigger syntax: {', '.join(found_legacy)}.",
                        )
                    if spec.checklist_spec is not None and "UNCHECKED" not in blk:
                        add(
                            "PROMPT_MISSING_CHECKLIST_STATE",
                            spec.slide_id,
                            f"Copilot skill checklist slide {spec.slide_id} missing UNCHECKED initial state.",
                        )
                    if spec.scenario_branches and "Scenario Branches:" not in blk:
                        add(
                            "PROMPT_MISSING_SCENARIO_BRANCHES",
                            spec.slide_id,
                            f"Copilot skill slide {spec.slide_id} missing Scenario Branches details.",
                        )
                else:
                    if "Trigger Shape:" not in blk or "Steps:" not in blk:
                        add(
                            "PROMPT_MISSING_TRIGGER_SEQUENCE",
                            spec.slide_id,
                            f"Compiled slide block for {spec.slide_id} is missing explicit Trigger Shape or Steps sequence.",
                        )
                    if "Close Control" not in blk:
                        add(
                            "PROMPT_MISSING_POPUP_CLOSE_WIRING",
                            spec.slide_id,
                            f"Compiled slide block for {spec.slide_id} is missing explicit Close Control wiring.",
                        )
                    if "Controls:" not in blk or "Replay & Reset:" not in blk:
                        add(
                            "PROMPT_MISSING_NAVIGATION_RESET",
                            spec.slide_id,
                            f"Compiled slide block for {spec.slide_id} is missing explicit Controls or Replay/Reset instructions.",
                        )
                    if spec.checklist_spec is not None and (
                        "UNCHECKED" not in blk or "Training Progress Indicator:" not in blk
                    ):
                        add(
                            "PROMPT_MISSING_CHECKLIST_STATE",
                            spec.slide_id,
                            f"Compiled slide block for {spec.slide_id} is missing unchecked initial state or Training Progress Indicator.",
                        )
                    if spec.scenario_branches and "Scenario Branching" not in blk:
                        add(
                            "PROMPT_MISSING_SCENARIO_BRANCHES",
                            spec.slide_id,
                            f"Compiled slide block for {spec.slide_id} is missing Scenario Branching details.",
                        )

            if is_skill_mode and skill_slide_prompts is not None:
                if len(skill_slide_prompts) != len(storyboard.slides):
                    add(
                        "SKILL_SLIDE_PROMPT_COUNT_MISMATCH",
                        "skill_slide_prompts",
                        f"Expected {len(storyboard.slides)} standalone skill slide prompts, got {len(skill_slide_prompts)}.",
                    )
                for sp in skill_slide_prompts:
                    if sp.is_interactive and not sp.prompt_markdown.lstrip().startswith("Use @Create Interactive Slide to"):
                        add(
                            "SKILL_PROMPT_TRIGGER_PREFIX_MISSING",
                            sp.slide_id,
                            f"Standalone skill prompt {sp.slide_id} must start with 'Use @Create Interactive Slide to'.",
                        )

        # Watermark check
        if eligibility.is_draft_override:
            for idx, blk in enumerate(slide_blocks, start=1):
                if DRAFT_WATERMARK_BANNER not in blk:
                    add(
                        "MISSING_DRAFT_WATERMARK",
                        f"Slide {idx}",
                        f"Slide {idx} missing mandatory '{DRAFT_WATERMARK_BANNER}' watermark.",
                    )
        elif DRAFT_WATERMARK_BANNER in sec3:
            add(
                "UNEXPECTED_DRAFT_WATERMARK",
                "compiled_prompt",
                f"Draft watermark '{DRAFT_WATERMARK_BANNER}' appeared for APPROVED SOP.",
            )

        # No-Question Rule
        try:
            enforce_no_question_rule(sec3)
        except TraceabilityGateError as exc:
            add("NO_QUESTION_RULE_VIOLATION", "compiled_prompt", str(exc))

        # Internal ID leak guard (M01-REQ-... or M01..M07 unless verbatim in SOP text)
        eligible_reqs = [
            req
            for reqs in eligibility.eligible_requirements_by_module.values()
            for req in reqs
        ]
        source_corpus = " ".join(
            f"{r.statement} {r.group_label} {' '.join(r.verbatim_limits)} {' '.join(r.exceptions)}"
            for r in eligible_reqs
        )
        for leak in sorted(set(_INTERNAL_ID_LEAK_RE.findall(sec3))):
            if not re.search(rf"\b{re.escape(leak)}\b", source_corpus):
                add("INTERNAL_ID_LEAKED", "compiled_prompt", f"Internal tracking ID '{leak}' leaked into external prompt.")

        # Relocated Priority C items (when TrainingContentPackage used) are in supporting_references, not slides
        relocated_ids = (
            {
                item.source_id
                for item in training_content.relocated_references
                if item.item_kind == "requirement"
            }
            if training_content is not None
            else set()
        )
        tp_by_req = (
            {
                rid: tp
                for tp in training_content.teaching_points
                for rid in tp.source_requirement_ids
            }
            if training_content is not None
            else {}
        )

        for req in eligible_reqs:
            if req.req_id in relocated_ids:
                continue
            cit = f"{req.source.section} | {format_page_citation(req.source)}"
            if normalized_text(cit.replace("|", " ")) not in sec3_norm:
                add(
                    "MISSING_SOURCE_CITATION",
                    req.req_id,
                    f"Source citation '{cit}' missing from interactive prompt.",
                )
            for lim in req.verbatim_limits:
                if quantity_key(lim) not in normalized_text(sec3).replace(" ", "") and lim not in sec3:
                    # Fallback normalized substring check
                    if normalized_text(lim) not in sec3_norm:
                        add(
                            "ALTERED_OR_MISSING_LIMIT",
                            req.req_id,
                            f"Protected limit '{lim}' missing from interactive prompt.",
                        )
            if req.req_id not in tp_by_req and normalized_text(req.statement) not in sec3_norm:
                add(
                    "MISSING_REQUIREMENT_CONTENT",
                    req.req_id,
                    f"Requirement '{req.req_id}' content missing from interactive prompt.",
                )

        # Guard against unsupported SOP quantities invented in Section 3
        allowed_q = {
            quantity_key(m.group())
            for req in eligible_reqs
            for txt in (req.statement, *req.verbatim_limits, *req.exceptions)
            for m in QUANTITY_RE.finditer(txt)
        }
        allowed_q.update(
            quantity_key(m.group())
            for txt in (package.document_metadata.version, package.document_metadata.sop_id)
            for m in QUANTITY_RE.finditer(txt)
        )
        expanded_allowed = set(allowed_q)
        for aq in allowed_q:
            range_m = re.match(r"^([-−]?\d+(?:\.\d+)?)[-–—]([-−]?\d+(?:\.\d+)?)([a-z°%·]+)$", aq, re.I)
            if range_m:
                expanded_allowed.add(f"{range_m.group(1)}{range_m.group(3)}")
                expanded_allowed.add(f"{range_m.group(2)}{range_m.group(3)}")

        # Exclude clearly labeled annexure form criteria & fictional worked-example rows
        # (never operational slides) from the operational unsupported-quantity scan.
        sec3_scan_lines: list[str] = []
        skip_annex_subblock = False
        for raw_ln in sec3.splitlines():
            s = raw_ln.strip()
            if s.startswith("### Slide ") or s.startswith("---"):
                skip_annex_subblock = False
            elif (
                s.startswith(("- **Worked Example (", "- **Mandatory Acceptance Criteria:**", "**Worked Example ("))
                or s == "- Mandatory Acceptance Criteria:"
            ):
                skip_annex_subblock = True
                continue
            elif skip_annex_subblock:
                if s.startswith("- **") and not any(
                    k in s for k in ("Worked Example", "Mandatory Acceptance Criteria")
                ):
                    skip_annex_subblock = False
                elif s.startswith(("### ", "---")):
                    skip_annex_subblock = False
                else:
                    continue
            sec3_scan_lines.append(raw_ln)
        sec3_scan_text = "\n".join(sec3_scan_lines)

        for qm in QUANTITY_RE.finditer(sec3_scan_text):
            qk = quantity_key(qm.group())
            if qk not in expanded_allowed:
                add(
                    "UNSUPPORTED_QUANTITY_DETECTED",
                    "compiled_prompt",
                    f"Unsupported numerical expression '{qm.group()}' detected in interactive prompt Section 3.",
                )

    # Generic semantic consistency guards: no equipment hotspots or operational simulations
    # on glossary/definition or role slides, and explicit initially-closed popup rules.
    _glossary_disallowed = {"I02", "I04", "I05", "I06", "I07", "I08"}
    for sl in storyboard.slides:
        if sl.content_bucket == "references_and_definitions":
            bad_strats = [s for s in sl.interaction_strategies if s in _glossary_disallowed]
            if bad_strats:
                add(
                    "INAPPROPRIATE_STRATEGY_ON_GLOSSARY",
                    sl.slide_id,
                    f"Glossary/definition slide '{sl.title}' cannot use operational simulation strategies {bad_strats}.",
                )
        if sl.content_bucket in {"references_and_definitions", "responsibilities"} and sl.visual_scene is not None:
            for obj in sl.visual_scene.objects:
                if obj.is_illustration_hotspot or obj.object_type == "equipment_component":
                    add(
                        "INAPPROPRIATE_HOTSPOT_ON_GLOSSARY",
                        sl.slide_id,
                        f"Non-equipment slide '{sl.title}' contains equipment/hotspot object '{obj.label}'.",
                    )
    if (
        compiled_prompt
        and storyboard.vendor_id != "copilot_create_interactive_slide"
        and any(inter.popup_spec is not None for sl in storyboard.slides for inter in sl.interactions)
        and "INITIALLY HIDDEN/CLOSED" not in compiled_prompt
    ):
        add(
            "POPUP_VISIBILITY_RULE_MISSING",
            "compiled_prompt",
            "Interactive prompt defines popups without explicit 'INITIALLY HIDDEN/CLOSED' non-obstruction rules.",
        )

    from src.validation.training_validator import validate_slide_sequencing
    for seq_f in validate_slide_sequencing(slide_plan):
        if seq_f.severity == "error":
            add(seq_f.code, seq_f.target_id, seq_f.message)

    pptx_inspection = (
        inspect_pptx_interactions(pptx_bytes)
        if pptx_bytes is not None
        else PPTXInteractionInspection()
    )
    passed = not any(f.severity == "error" for f in findings)
    return InteractiveValidationReport(
        sop_id=package.document_metadata.sop_id,
        vendor_id=storyboard.vendor_id,
        passed=passed,
        specification_status="PASS" if passed else "FAIL",
        pptx_interaction_status=pptx_inspection.status,
        total_slides_checked=len(storyboard.slides),
        interactive_slides_checked=sum(1 for s in storyboard.slides if s.is_interactive),
        objects_checked=total_objects,
        interactions_checked=total_interactions,
        states_checked=total_states,
        checks_performed=checks,
        findings=findings,
        pptx_inspection=pptx_inspection,
    )


def enforce_interactive_prompt_gate(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    slide_plan: SlidePlan,
    storyboard: InteractiveStoryboard,
    compiled_prompt: str,
    *,
    training_content: TrainingContentPackage | None = None,
    skill_slide_prompts: list[CopilotSkillSlidePrompt] | None = None,
    pptx_bytes: bytes | None = None,
    config_path: str | None = None,
) -> InteractiveValidationReport:
    """Validate interactive storyboard and prompt, raising TraceabilityGateError on failure."""
    report = validate_interactive_specification(
        package,
        eligibility,
        slide_plan,
        storyboard,
        compiled_prompt,
        training_content=training_content,
        skill_slide_prompts=skill_slide_prompts,
        pptx_bytes=pptx_bytes,
        config_path=config_path,
    )
    if not report.passed:
        summary = "; ".join(f"[{f.code}] {f.message}" for f in report.findings[:5])
        raise TraceabilityGateError(f"Interactive PPT specification validation failed closed: {summary}")
    return report
