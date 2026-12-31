"""Vendor-aware Interactive PPT Prompt Compiler (natural-language Copilot optimization + batch export)."""

from __future__ import annotations

from pathlib import Path
import re

from src.core.instructional_evidence import AnnexureFormSpec
from src.core.numerical_semantics import format_labeled_quantities
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine.compiler import _format_external_archetype_block, format_markdown_requirement_table
from src.prompt_engine.interaction_library import (
    VendorId,
    load_interaction_config,
)
from src.prompt_engine.interactive_storyboard import (
    CopilotSkillSlidePrompt,
    InteractivePromptBatch,
    InteractiveSlideSpec,
    InteractiveStoryboard,
)
from src.prompt_engine.paginator import ModuleSlide, SlidePlan

DEFAULT_INTERACTIVE_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "templates"
    / "prompts"
    / "interactive_ppt_prompt_template.md"
)
DEFAULT_COPILOT_SKILL_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "templates"
    / "prompts"
    / "copilot_interactive_slide_template.md"
)
COPILOT_SKILL_VENDOR_ID: VendorId = "copilot_create_interactive_slide"
COPILOT_SKILL_TRIGGER_PREFIX = "Use @Create Interactive Slide to"

_HTML_COMMENT_RE = re.compile(r"\s*<!--.*?-->", flags=re.DOTALL)
_UNREPLACED_TOKEN_RE = re.compile(r"\{\{[^{}]+\}\}")


def _format_vendor_capability_block(vendor_id: VendorId, config_path: str | None = None) -> str:
    config = load_interaction_config(config_path)
    profile = config.get_vendor_profile(vendor_id)
    grouped: dict[str, list[str]] = {"supported": [], "unverified": [], "unsupported": []}
    for cap, status in profile.capabilities.items():
        grouped.setdefault(status, []).append(cap.replace("_", " "))
    lines = [f"   - **Capability Summary ({profile.display_name}):**"]
    if grouped["supported"]:
        lines.append(f"     - Supported: {', '.join(grouped['supported'])}")
    if grouped["unverified"]:
        lines.append(f"     - Unverified (use fallback): {', '.join(grouped['unverified'])}")
    if grouped["unsupported"]:
        lines.append(f"     - Unsupported (omit/fallback): {', '.join(grouped['unsupported'])}")
    lines.append(f"   - **Fallback Strategy:** `{profile.preferred_fallback}` — {profile.notes}")
    return "\n".join(lines)


def _render_cover_slide(
    package: IntermediateJSONPackage,
    spec: InteractiveSlideSpec,
    watermark_banner: str,
) -> str:
    meta = package.document_metadata
    cls = package.classification
    rev = package.review_status
    display_category = (
        cls.category_name
        if cls.category_name and cls.category_name != "Manufacturing and Laboratory"
        else (cls.subcategory_name if cls.confidence >= 0.7 else "General / Cross-Functional (Review Recommended)")
    )
    lines = [
        f"### Slide {spec.slide_number} — {spec.title}",
        "- **Layout:** Title & GxP Document Control Cover (Static)",
        f"- **Subtitle:** {display_category} | Version {meta.version} | Effective: {meta.effective_date or 'Unassigned'}",
        f"- **Department & Approval:** {meta.department} | {rev.approval_status} ({', '.join(rev.approved_by) if rev.approved_by else 'None Listed'})",
    ]
    if watermark_banner:
        lines.append(f"- **Banner / Watermark:** `{watermark_banner}`")
    lines.extend(
        [
            "- **Controls:** Next (`Slide 2`) | Auto-Advance: Off",
            f"- **Footer Citation:** {', '.join(spec.source_citations)}",
        ]
    )
    return "\n".join(lines)


def _render_visible_sop_content(
    spec: InteractiveSlideSpec,
    mod_slide: ModuleSlide | None,
) -> str:
    """Render exact always-visible SOP content, using structured tables only when genuine tabular data exists."""
    if mod_slide is not None and mod_slide.slide_archetype == "data_table" and format_markdown_requirement_table(mod_slide) is not None:
        return _format_external_archetype_block(mod_slide)

    lines: list[str] = []
    for item in spec.mandatory_visible_content:
        extras: list[str] = []
        if item.verbatim_limits:
            for lbl, joined in format_labeled_quantities(
                item.verbatim_limits, item.statement, group_label=item.group_label, section=item.source_citation
            ):
                extras.append(f"{lbl}: {joined}")
        if item.exceptions:
            extras.append(f"Exceptions: {'; '.join(item.exceptions)}")
        extra_suffix = f" ({' | '.join(extras)})" if extras else ""
        lines.append(f"  - **{item.group_label}:** {item.statement}{extra_suffix} — *{item.source_citation}*")
    return "\n".join(lines)


def _human_env(environment: str) -> str:
    text = environment.replace("_", " ").strip()
    return text[len("conceptual ") :] if text.startswith("conceptual ") else text


def _render_interactive_slide(
    spec: InteractiveSlideSpec,
    mod_slide: ModuleSlide | None,
    watermark_banner: str,
    config_path: str | None = None,
) -> str:
    config = load_interaction_config(config_path)
    strategy_map = config.strategy_map()
    lines: list[str] = [f"### Slide {spec.slide_number} — {spec.title}"]
    if watermark_banner:
        lines.append(f"- **Watermark:** `{watermark_banner}`")

    lines.append(f"- **Learning Objective:** {spec.learning_objective}")

    is_tabular = (
        mod_slide is not None
        and mod_slide.slide_archetype == "data_table"
        and format_markdown_requirement_table(mod_slide) is not None
    )
    is_glossary_only = (
        spec.content_bucket == "references_and_definitions"
        and spec.interaction_strategies == ["I01"]
    )
    if spec.interaction_strategies:
        strat_names = ", ".join(f"{strategy_map[sid].name} ({sid})" for sid in spec.interaction_strategies)
        mode_labels = ", ".join(m.replace("_", "-") for m in spec.interaction_modes_summary)
        mode_suffix = f" | Behaviors: {mode_labels}" if mode_labels else ""
        if is_glossary_only:
            comp_note = "Clean visual glossary card layout (term cards with compact click-to-reveal definitions; NO industrial room backdrop or zoom overlay)"
        elif is_tabular:
            comp_note = "Structured comparison table paired with interactive parameter gauges"
        else:
            comp_note = f"Visual-first layout (~70 percent visual scene / ~30 percent concise callouts) using {spec.visual_strategy}"
        lines.append(f"- **Design & Interaction Modes:** {strat_names}{mode_suffix} | {comp_note}")
    else:
        lines.append(f"- **Design Posture:** Static visual explanation ({spec.visual_strategy}) — {spec.static_only_reason or spec.selection_rationale}")

    if not spec.is_interactive or spec.visual_scene is None:
        lines.append("- **Mandatory SOP Content & Citations (Always Visible):**")
        lines.append(_render_visible_sop_content(spec, mod_slide))
        if spec.mandatory_safety_warnings:
            for w in spec.mandatory_safety_warnings:
                lines.append(f"  - **WARNING:** {w}")
        lines.extend(
            [
                f"- **Visual Layout:** Clean static visual ({spec.visual_strategy}) with balanced readability and zero unnecessary interactions.",
                "- **Controls:** Previous | Next | Home (Slide 1) | Auto-Advance: Off",
                f"- **Footer Citation:** {'; '.join(spec.source_citations)}",
            ]
        )
        return "\n".join(lines)

    vs = spec.visual_scene
    obj_by_id = {obj.object_id: obj for obj in vs.objects}
    char_note = (
        f" Characters: {'; '.join(f'{c.role} ({c.appearance_and_context})' for c in vs.characters)}."
        if vs.characters
        else ""
    )
    lines.extend(
        [
            f"- **Visual Scene & Illustration ({vs.target_visual_ratio_pct} percent visual canvas preference):** "
            f"Conceptual {_human_env(vs.environment)} scene ({vs.background} Foreground: {vs.foreground}).{char_note}",
            f"  - **Illustration Prompt:** {vs.asset_generation_prompt}",
            f"  - **Layout Hierarchy:** {vs.visual_hierarchy}",
        ]
    )

    has_popups = any(inter.popup_spec is not None for inter in spec.interactions)
    if has_popups:
        lines.append(
            "- **Popup Panel Rules (Anti-Obstruction):** ALL popups/detail panels start INITIALLY HIDDEN/CLOSED. "
            "On click, open ONE compact side-anchored or lower-margin panel (max one-third of slide width and height) "
            "that MUST NOT cover the main visual scene or obstruct unselected cards/hotspots. "
            "Clicking another item replaces the active panel; Close [X] restores the unobstructed initial view."
        )
    lines.append("- **Interactive Objects, Learner Triggers & Responses:**")
    inter_by_target = {inter.target_object: inter for inter in spec.interactions}
    for obj in vs.objects:
        inter = inter_by_target.get(obj.object_id)
        if inter is None:
            continue
        anim = inter.animation
        resp = inter.response
        src_cit = (
            f"{inter.source_reference.section} | p. {inter.source_reference.page}"
            if inter.source_reference.page_end is None or inter.source_reference.page_end == inter.source_reference.page
            else f"{inter.source_reference.section} | p. {inter.source_reference.page}-{inter.source_reference.page_end}"
        )
        role_tag = "Illustration Hotspot" if obj.is_illustration_hotspot else obj.object_type.replace("_", " ").title()
        paired_names = [obj_by_id[pid].label for pid in inter.paired_visual_object_ids if pid in obj_by_id]
        pair_txt = f" | Highlights illustration: {', '.join(paired_names)}" if paired_names else ""
        init_txt = "UNCHECKED (☐)" if obj.initial_state == "unchecked" else obj.initial_state.replace("_", " ")
        hb_txt = (
            f" | Transparent Hitbox: {obj.hotspot_bounds.canvas_zone.replace('_', ' ')} (non-overlapping)"
            if obj.hotspot_bounds is not None and obj.is_illustration_hotspot
            else ""
        )
        modes_txt = "/".join(m.replace("_", "-") for m in inter.click_interaction_modes[:3])
        modes_tag = f" | Modes: {modes_txt}" if modes_txt else ""
        steps_txt = " ; ".join(anim.powerpoint_animation_sequence) if anim.powerpoint_animation_sequence else anim.visual_state_change
        lim_pairs = format_labeled_quantities(
            resp.applicable_limits, resp.instructor_explanation, group_label=obj.label, section=src_cit
        ) if resp.applicable_limits else []
        lim_txt = "".join(f" | {lbl}: {joined}" for lbl, joined in lim_pairs)
        warn_txt = f" | Warnings: {'; '.join(resp.warnings)}" if resp.warnings else ""
        timing_txt = f" ({anim.accelerated_demo_note})" if anim.accelerated_demo_note else ""
        pop_txt = (
            f"Popup '{inter.popup_spec.popup_id}'"
            + (f" [{inter.popup_spec.magnified_view_note}]" if inter.popup_spec.magnified_view_note else "")
            if inter.popup_spec is not None
            else f"State `{resp.visual_state}`"
        )
        close_txt = (
            f" | Close Control `{inter.popup_spec.close_button_id}`: {inter.popup_spec.close_behavior}"
            if inter.popup_spec is not None
            else ""
        )
        lines.extend(
            [
                f"  - **{obj.label}** ({role_tag}, {obj.position}{hb_txt} | Initial: `{init_txt}` | Trigger Shape: `{anim.trigger_shape_name or obj.object_id}`{modes_tag}):",
                f"    - Action (Learner-Triggered Only): {inter.learner_action}",
                f"    - Animation ({anim.effect}, {anim.duration_ms} ms) — Steps: {steps_txt}{timing_txt}",
                f"    - Response ({pop_txt} -> `{resp.visual_state}`{pair_txt}): {resp.instructor_explanation} Feedback: {resp.feedback_message}{lim_txt}{warn_txt}{close_txt} *(Citation: {src_cit})*",
            ]
        )

    if spec.checklist_spec is not None:
        chk = spec.checklist_spec
        item_names = ", ".join(obj_by_id[i].label if i in obj_by_id else i for i in chk.item_object_ids)
        lines.extend(
            [
                f"- **Interactive Checklist State (`I07`):** {chk.replace_static_checkmarks_rule} Items initially UNCHECKED: {item_names}.",
                f"  - **Training Progress Indicator:** Starts at `{chk.initial_progress_label}` -> {' -> '.join(chk.subsequent_progress_states)}. ({chk.progress_implementation_note})",
            ]
        )

    if spec.state_transitions:
        lines.append("- **Sequential Procedure Demo (Order-Locked Simulation):**")
        for st in spec.state_transitions:
            lines.append(
                f"  - Step {st.step_order} (`{st.state_id}` -> `{st.next_state}`): {' ; '.join(st.allowed_learner_actions)} "
                f"| Condition: {st.transition_condition} | Visual: {st.animation_behaviour} ({st.accelerated_demo_vs_sop_timing})"
            )

    if spec.scenario_branches:
        lines.append("- **Scenario Branching (`I06`):**")
        for sb_item in spec.scenario_branches:
            sb_cit = (
                f"{sb_item.source_reference.section} | p. {sb_item.source_reference.page}"
                if sb_item.source_reference.page_end is None or sb_item.source_reference.page_end == sb_item.source_reference.page
                else f"{sb_item.source_reference.section} | p. {sb_item.source_reference.page}-{sb_item.source_reference.page_end}"
            )
            lines.append(
                f"  - `{sb_item.branch_id}` (**{sb_item.condition_label}**): If {sb_item.condition_trigger} -> "
                f"Action: {sb_item.immediate_action} | Escalation: {sb_item.escalation_target_and_sla} | "
                f"Fallback `{sb_item.linked_fallback_slide_ref}` ({sb_item.return_and_compare_action}) [{sb_cit}]"
            )

    if spec.guided_conversation is not None:
        gc = spec.guided_conversation
        lines.append(
            f"- **Guided Instructor Dialogue ({gc.instructor_role}):** Greeting: \"{gc.initial_message}\" ({gc.training_simulation_only_notice})"
        )
        for br in gc.branches:
            lines.append(
                f"  - Topic `{br.branch_id}` (**{br.topic_label}**): {br.learner_prompt} -> {br.instructor_response} "
                f"| Visual: {br.visual_explanation} | Next: {', '.join(br.follow_up_options)}"
            )

    if is_glossary_only:
        # Glossary slides already carry exact definitions + citations inside each Click-to-Reveal card;
        # avoid repeating the exact same definitions a second and third time on the same slide.
        if spec.mandatory_safety_warnings:
            for w in spec.mandatory_safety_warnings:
                lines.append(f"  - **WARNING:** {w}")
    else:
        lines.append("- **Mandatory SOP Content & Citations (Always Visible):**")
        lines.append(_render_visible_sop_content(spec, mod_slide))
        if spec.mandatory_safety_warnings:
            for w in spec.mandatory_safety_warnings:
                lines.append(f"  - **WARNING:** {w}")

    reset_detail = (
        spec.checklist_spec.reset_behaviour
        if spec.checklist_spec is not None
        else "Clicking Replay/Reset restores initial scene state, closes all open panels, clears active highlights, and returns step simulations to Step 1."
    )
    lines.append(
        f"- **Controls & Replay:** Controls: Previous | Next | Home (Slide 1) | Close [X] (returns to overview) | Replay & Reset: {reset_detail}"
    )
    if spec.fallback.linked_detail_slides and not is_glossary_only:
        fb_summaries = " ; ".join(
            f"`{fb.fallback_slide_ref}` ({fb.trigger_label} -> {fb.visible_summary} -> {fb.return_link_label})"
            for fb in spec.fallback.linked_detail_slides
        )
        lim = f" Note: {spec.fallback.limitation_note}" if spec.fallback.limitation_note else ""
        lines.append(f"- **Fallback Visual-State Slides (`{spec.fallback.implementation}`):** {fb_summaries}.{lim}")
    lines.append(f"- **Footer Citation:** {'; '.join(spec.source_citations)} | *Training simulation only*")
    return "\n".join(lines)


def _skill_layout_guidance(spec: InteractiveSlideSpec, *, is_tabular: bool) -> str:
    """Adapt skill layout dynamically without forcing a uniform card grid across all slides."""
    if is_tabular:
        return (
            "Structured comparison layout pairing a compact reference table with an interactive illustration and "
            "a dynamic right-hand details panel (~30 percent space), Reset/Overview control, and minimal navigation."
        )
    if spec.checklist_spec is not None:
        return (
            "Interactive verification layout with illustrated scene hotspots and UNCHECKED items across the left "
            "canvas (~70 percent space), synced to a dynamic verification details panel (~30 percent space) with "
            "simulated progress milestone indicator and Reset control."
        )
    if any(s in spec.interaction_strategies for s in ("I04", "I05")):
        return (
            "Sequential visual demonstration layout with ordered stage illustrations across the primary canvas "
            "(~70 percent space) and a dynamic step details panel (~30 percent space) plus Replay and Reset controls."
        )
    if "I06" in spec.interaction_strategies:
        return (
            "Decision-branch visual layout showing condition triggers on the primary diagram (~70 percent space) "
            "linked to a dynamic response and escalation details panel (~30 percent space) with Reset/Overview control."
        )
    if "I10" in spec.interaction_strategies:
        return (
            "Clean illustrated document layout showing controlled form/record zones on the left (~70 percent space) "
            "and a dynamic field-rule details panel on the right (~30 percent space) with Reset/Overview button."
        )
    return (
        "Clean split-screen layout: interactive conceptual illustration on the left (~70 percent width), dynamic "
        "details panel on the right (~30 percent width) replacing prior details on each click, Reset/Overview "
        "button, and minimal Previous/Next/Home links."
    )


def _skill_animation_summary(spec: InteractiveSlideSpec) -> str:
    """Describe meaningful learner-responsive animations without low-level shape/ms boilerplate."""
    parts = ["Visually highlight and subtly focus the selected object in the illustration while smoothly updating the Dynamic Details Panel"]
    if "I02" in spec.interaction_strategies or any(o.is_illustration_hotspot for o in (spec.visual_scene.objects if spec.visual_scene else [])):
        parts.append("zoom/emphasize fine equipment or facility details on click and restore neutral state on Reset")
    if any(s in spec.interaction_strategies for s in ("I04", "I05")):
        parts.append(
            "animate directional flow connectors and step state changes strictly in mandatory SOP order (accelerated instructional visuals clearly separated from real SOP durations)"
        )
    if spec.checklist_spec is not None:
        parts.append("animate clicked checklist boxes from unchecked (☐) to checked (☑) alongside paired scene highlights")
    if "I06" in spec.interaction_strategies:
        parts.append("illuminate condition-to-escalation decision arrows cleanly when exploring exception branches")
    if "I08" in spec.interaction_strategies:
        parts.append("shift parameter gauge indicators smoothly to illustrate in-spec and excursion bands")
    return "; ".join(parts) + "."


def _render_copilot_skill_slide_prompt(
    package: IntermediateJSONPackage,
    spec: InteractiveSlideSpec,
    mod_slide: ModuleSlide | None,
    watermark_banner: str,
) -> str:
    """Compile one self-contained Copilot @Create Interactive Slide prompt from verified spec."""
    meta = package.document_metadata
    if not spec.is_interactive or spec.visual_scene is None:
        if spec.slide_number == 1 and spec.module_id is None:
            return _render_cover_slide(package, spec, watermark_banner)
        return _render_interactive_slide(spec, mod_slide, watermark_banner)

    vs = spec.visual_scene
    obj_by_id = {obj.object_id: obj for obj in vs.objects}
    is_tabular = (
        mod_slide is not None
        and mod_slide.slide_archetype == "data_table"
        and format_markdown_requirement_table(mod_slide) is not None
    )

    lines: list[str] = [
        f"{COPILOT_SKILL_TRIGGER_PREFIX} build a visual-first interactive training slide for Slide {spec.slide_number} "
        f'("{spec.title}") of {meta.sop_id}: {meta.title} (Version {meta.version}, {package.classification.subcategory_name}).'
    ]
    if watermark_banner:
        lines.append(f"- **Mandatory Watermark Banner:** Display `{watermark_banner}` prominently at the top of this slide and any fallback views.")

    lines.append(f"- **Learning Objective:** {spec.learning_objective}")

    char_note = (
        f" Include illustrated personnel roles: {', '.join(c.role for c in vs.characters)}."
        if vs.characters
        else ""
    )
    scene_prompt = re.sub(
        r"\s*Arrange all visual elements cleanly with distinct component boundaries so each can receive clickable PowerPoint trigger shapes\.?",
        "",
        vs.asset_generation_prompt,
    ).strip()
    lines.append(
        f"- **Visual Scene (~70 percent canvas preference):** {scene_prompt}{char_note} "
        "Prioritize a realistic, instructionally meaningful illustration or process diagram rather than generic text boxes or card grids."
    )

    clickable_descriptions: list[str] = []
    for obj in vs.objects:
        role_label = "illustrated component" if obj.is_illustration_hotspot else obj.object_type.replace("_", " ")
        init_note = " — initially UNCHECKED (☐)" if obj.initial_state == "unchecked" else ""
        clickable_descriptions.append(f"**{obj.label}** ({role_label}, {obj.position}{init_note})")
    lines.append(f"- **Clickable Objects:** {'; '.join(clickable_descriptions)}.")

    behavior_clauses = [
        "Make each listed visual object directly clickable in the scene and display a concise hover tooltip identifying the component",
        "clicking any object visually highlights it inside the illustration and updates the right-hand Dynamic Details Panel, replacing the previous selection's details",
        "include a working Reset / Overview button that clears highlights/popups and restores the initial neutral scene",
    ]
    if spec.checklist_spec is not None:
        behavior_clauses.append(
            f"render all verification items initially UNCHECKED (☐) with simulated training progress ({spec.checklist_spec.initial_progress_label}); clicking acknowledges the check (☐ -> ☑) as training-only simulation, never live GMP sign-off"
        )
    if spec.state_transitions:
        behavior_clauses.append(
            "enforce mandatory step order across procedure stages so learners explore steps sequentially with Replay support"
        )
    if spec.scenario_branches:
        behavior_clauses.append(
            "let learners click conditions/exceptions to trace immediate containment and escalation paths cleanly"
        )
    if spec.guided_conversation is not None:
        behavior_clauses.append(
            f"allow selecting predefined inquiry topics to reveal verified {spec.guided_conversation.instructor_role} coaching (predefined SOP guidance only, non-evaluative)"
        )
    lines.append(f"- **Interaction Behaviour:** {'; '.join(behavior_clauses)}.")

    lines.append("- **Dynamic Details Panel (Verified Content per Clickable Object):**")
    inter_by_target = {inter.target_object: inter for inter in spec.interactions}
    for obj in vs.objects:
        inter = inter_by_target.get(obj.object_id)
        if inter is None:
            continue
        resp = inter.response
        src_cit = (
            f"{inter.source_reference.section} | p. {inter.source_reference.page}"
            if inter.source_reference.page_end is None or inter.source_reference.page_end == inter.source_reference.page
            else f"{inter.source_reference.section} | p. {inter.source_reference.page}-{inter.source_reference.page_end}"
        )
        paired_names = [obj_by_id[pid].label for pid in inter.paired_visual_object_ids if pid in obj_by_id]
        pair_txt = f" (also highlights: {', '.join(paired_names)})" if paired_names else ""
        lim_pairs = format_labeled_quantities(
            resp.applicable_limits, resp.instructor_explanation, group_label=obj.label, section=src_cit
        ) if resp.applicable_limits else []
        lim_txt = "".join(f" | {lbl}: {joined}" for lbl, joined in lim_pairs)
        warn_txt = f" | Warnings: {'; '.join(resp.warnings)}" if resp.warnings else ""
        lines.append(
            f"  - **{obj.label}{pair_txt}:** {resp.instructor_explanation} {resp.feedback_message}{lim_txt}{warn_txt} *({src_cit})*"
        )

    if spec.state_transitions:
        step_list = " ; ".join(
            f"Step {st.step_order} (`{st.state_id}` -> `{st.next_state}`): {' / '.join(st.allowed_learner_actions)}"
            for st in spec.state_transitions
        )
        lines.append(f"  - **Order-Locked Sequence:** {step_list}")

    if spec.scenario_branches:
        br_list = " ; ".join(
            f"{br.condition_label}: If {br.condition_trigger} -> {br.immediate_action} | Escalation: {br.escalation_target_and_sla}"
            for br in spec.scenario_branches
        )
        lines.append(f"  - **Scenario Branches:** {br_list}")

    lines.append("- **Mandatory SOP Content & Warnings (Always Visible):**")
    lines.append(_render_visible_sop_content(spec, mod_slide))
    for w in spec.mandatory_safety_warnings:
        lines.append(f"  - **WARNING:** {w}")

    lines.append(f"- **Animation Behaviour:** {_skill_animation_summary(spec)}")
    lines.append(
        f"- **Deck-Wide Context:** Scan existing slides in this `{meta.sop_id}` presentation to surface supporting prerequisites, "
        "related parameters, and workflow handoffs, while treating the verified SOP rules and citations in this prompt as authoritative; "
        "report any conflict rather than inventing or choosing unverified values."
    )
    lines.append(f"- **Layout:** {_skill_layout_guidance(spec, is_tabular=is_tabular)}")
    lines.append(
        "- **Navigation:** Concise hover tooltips on clickable elements, a working Reset / Overview button (plus Replay for sequences), "
        "and unobtrusive Controls: Previous | Next | Home (Slide 1) | Auto-Advance: Off."
    )
    lines.append(
        "- **Content Restrictions:** Preserve exact SOP statements, numerical limits, operators, safety warnings, and `Section | p. N` citations verbatim. "
        "Do not invent procedures or equipment specs, and keep interactions strictly non-evaluative (no scored testing). Training simulation only."
    )
    fb_refs = ", ".join(f"`{fb.fallback_slide_ref}`" for fb in spec.fallback.linked_detail_slides[:6])
    fb_note = f" (linked detail fallback slides: {fb_refs} with Return to Slide {spec.slide_number})" if fb_refs else ""
    lines.append(
        f"- **Functional Expectation:** Implement genuine working interactive selection, highlighting, dynamic details updates, and Reset controls "
        f"rather than static graphics; if native `@Create Interactive Slide` runtime features (HTML rendering, hover tooltips, or dynamic overlays) are "
        f"unavailable in the target PowerPoint environment, fall back to native click triggers or linked visual-state slides{fb_note}."
    )
    lines.append(f"- **Footer Citation:** {'; '.join(spec.source_citations)} | *Training simulation only*")
    return "\n".join(lines)


def compile_copilot_skill_slide_prompts(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    storyboard: InteractiveStoryboard,
    *,
    slide_start: int | None = None,
    slide_end: int | None = None,
    branding_section: str = "",
) -> list[CopilotSkillSlidePrompt]:
    """Compile standalone @Create Interactive Slide prompts (one per slide in scope)."""
    total_slides = len(storyboard.slides)
    start_num = slide_start or 1
    end_num = min(slide_end or total_slides, total_slides)
    module_by_num = {s.slide_number: s for s in slide_plan.module_slides}
    results: list[CopilotSkillSlidePrompt] = []
    for spec in storyboard.slides:
        if not (start_num <= spec.slide_number <= end_num):
            continue
        md = _render_copilot_skill_slide_prompt(
            package,
            spec,
            module_by_num.get(spec.slide_number),
            storyboard.watermark_banner,
        ).strip() + "\n"
        if branding_section:
            md += "\n" + branding_section + "\n"
        results.append(
            CopilotSkillSlidePrompt(
                slide_id=spec.slide_id,
                slide_number=spec.slide_number,
                title=spec.title,
                is_interactive=spec.is_interactive,
                trigger_prefix=COPILOT_SKILL_TRIGGER_PREFIX if spec.is_interactive else "",
                prompt_markdown=md,
                source_citations=list(spec.source_citations),
                word_count=len(md.split()),
                byte_count=len(md.encode("utf-8")),
            )
        )
    return results


def _format_interactive_annexure_forms_md(
    package: IntermediateJSONPackage,
    annexure_forms: tuple[AnnexureFormSpec, ...],
) -> str:
    """Render blank form structures, criteria, and clearly labeled worked examples for annexure slides."""
    if not annexure_forms:
        return ""
    lines = ["", "- **Blank Form Structures & Worked Examples:**"]
    for form in annexure_forms:
        lines.append(f"  - **{form.annexure_id} — {form.title}** (`{form.form_kind}` | {form.section} | p. {form.page})")
        if form.header_fields:
            lines.append("    - Header Fields: " + "; ".join(form.header_fields))
        if form.column_headings:
            lines.append("    - Column Headings: " + " | ".join(form.column_headings))
        if form.criteria_rows:
            lines.append("    - Mandatory Acceptance Criteria:")
            for cr in form.criteria_rows:
                lines.append(f"      - Step {cr.row}: {cr.activity} — {cr.criterion}")
        if form.recording_rules:
            lines.append("    - Recording Rules: " + " ".join(form.recording_rules[:3]))
        if form.example_rows and form.column_headings:
            lines.append(f"    - **Worked Example ({form.example_label}):**")
            lines.append("      | " + " | ".join(form.column_headings) + " |")
            lines.append("      | " + " | ".join(["---"] * len(form.column_headings)) + " |")
            for er in form.example_rows:
                lines.append("      | " + " | ".join(er) + " |")
    return "\n".join(lines)


def compile_interactive_powerpoint_prompt(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    storyboard: InteractiveStoryboard,
    *,
    template_path: Path | None = None,
    config_path: str | None = None,
    slide_start: int | None = None,
    slide_end: int | None = None,
    annexure_forms: tuple[AnnexureFormSpec, ...] = (),
    branding_section: str = "",
) -> str:
    """Compile an external-safe interactive PowerPoint prompt (full deck or global slide-range batch)."""
    is_skill_mode = storyboard.vendor_id == COPILOT_SKILL_VENDOR_ID
    resolved = template_path or (
        DEFAULT_COPILOT_SKILL_TEMPLATE_PATH if is_skill_mode else DEFAULT_INTERACTIVE_TEMPLATE_PATH
    )
    template_text = resolved.read_text(encoding="utf-8")

    total_slides = len(storyboard.slides)
    start_num = slide_start or 1
    end_num = slide_end or total_slides
    if start_num < 1 or end_num < start_num or start_num > total_slides:
        raise ValueError(f"Invalid slide range {start_num}-{end_num} for {total_slides} slides.")
    end_num = min(end_num, total_slides)

    selected_specs = [
        spec for spec in storyboard.slides if start_num <= spec.slide_number <= end_num
    ]
    module_by_num = {s.slide_number: s for s in slide_plan.module_slides}
    rendered_slides: list[str] = []
    for spec in selected_specs:
        if is_skill_mode:
            if spec.slide_number == 1 and spec.module_id is None:
                rendered_slides.append(_render_cover_slide(package, spec, storyboard.watermark_banner))
            elif not spec.is_interactive:
                rendered_slides.append(
                    _render_interactive_slide(
                        spec,
                        module_by_num.get(spec.slide_number),
                        storyboard.watermark_banner,
                        config_path=config_path,
                    )
                    + (
                        _format_interactive_annexure_forms_md(package, annexure_forms)
                        if spec.module_id is None and spec.slide_number > 1 and annexure_forms
                        else ""
                    )
                )
            else:
                body = _render_copilot_skill_slide_prompt(
                    package,
                    spec,
                    module_by_num.get(spec.slide_number),
                    storyboard.watermark_banner,
                )
                rendered_slides.append(f"### Slide {spec.slide_number} — {spec.title}\n\n{body}")
        else:
            if spec.slide_number == 1 and spec.module_id is None:
                rendered_slides.append(_render_cover_slide(package, spec, storyboard.watermark_banner))
            else:
                rendered_slides.append(
                    _render_interactive_slide(
                        spec,
                        module_by_num.get(spec.slide_number),
                        storyboard.watermark_banner,
                        config_path=config_path,
                    )
                    + (
                        _format_interactive_annexure_forms_md(package, annexure_forms)
                        if spec.module_id is None and spec.slide_number > 1 and annexure_forms
                        else ""
                    )
                )

    slides_block = "\n\n---\n\n".join(rendered_slides)
    config = load_interaction_config(config_path)
    vendor_profile = config.get_vendor_profile(storyboard.vendor_id)
    watermark_text = storyboard.watermark_banner or "NONE"

    if storyboard.watermark_banner:
        watermark_rule = (
            f'MANDATORY WATERMARK: Render "{storyboard.watermark_banner}" prominently on Slide 1 '
            "and in the header of every subsequent slide and linked detail slide."
        )
        watermark_header = f"- **Watermark Banner:** `{storyboard.watermark_banner}`"
    else:
        watermark_rule = (
            "Document status is APPROVED; do NOT render any draft or internal-review watermark banner."
        )
        watermark_header = ""

    scope_label = (
        f"All `{total_slides}` primary slides (plus linked fallback detail slides where specified)"
        if start_num == 1 and end_num == total_slides
        else f"Batch Slides `{start_num}-{end_num}` of `{total_slides}` (keep exact global Slide N numbering, Home -> Slide 1, and Previous/Next navigation links)"
    )

    meta = package.document_metadata
    cls = package.classification
    rev = package.review_status
    display_category = (
        cls.category_name
        if cls.category_name and cls.category_name != "Manufacturing and Laboratory"
        else (cls.subcategory_name if cls.confidence >= 0.7 else "General / Cross-Functional (Review Recommended)")
    )
    replacements = {
        "SOP_ID": meta.sop_id,
        "SOP_TITLE": meta.title,
        "SOP_VERSION": meta.version,
        "EFFECTIVE_DATE": meta.effective_date or "Unassigned",
        "DEPARTMENT": meta.department,
        "SUBCATEGORY_NAME": display_category,
        "TRAINING_RIGOR": storyboard.training_rigor,
        "APPROVAL_STATUS": rev.approval_status,
        "WATERMARK_HEADER_LINE": watermark_header,
        "WATERMARK_RULE": watermark_rule,
        "VENDOR_DISPLAY_NAME": vendor_profile.display_name,
        "VENDOR_ID": vendor_profile.vendor_id,
        "TOTAL_SLIDES": str(total_slides),
        "SLIDE_SCOPE_LABEL": scope_label,
        "VENDOR_CAPABILITY_BLOCK": _format_vendor_capability_block(storyboard.vendor_id, config_path),
        "INTERACTIVE_SLIDES_BLOCK": slides_block,
        "WATERMARK_BANNER": watermark_text,
    }
    compiled = _HTML_COMMENT_RE.sub("", template_text)
    if branding_section:
        marker = "## 3. Interactive Slide-by-Slide Storyboard Plan"
        if compiled.count(marker) != 1:
            raise ValueError("Interactive template requires a unique storyboard heading.")
        compiled = compiled.replace(marker, "{{BRANDING_SECTION}}\n\n" + marker, 1)
        replacements["BRANDING_SECTION"] = branding_section
    for k, v in replacements.items():
        compiled = compiled.replace(f"{{{{{k}}}}}", v)
    compiled = re.sub(r"\n{3,}", "\n\n", compiled).strip() + "\n"

    remaining = _UNREPLACED_TOKEN_RE.findall(compiled)
    if remaining:
        raise ValueError(f"Unreplaced interactive template placeholders: {sorted(set(remaining))}")
    return compiled


def compile_interactive_prompt_batches(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    storyboard: InteractiveStoryboard,
    *,
    max_slides_per_batch: int = 8,
    template_path: Path | None = None,
    config_path: str | None = None,
    branding_section: str = "",
    annexure_forms: tuple[AnnexureFormSpec, ...] = (),
) -> list[InteractivePromptBatch]:
    """Split a full interactive prompt into self-contained Copilot-friendly slide batches."""
    if max_slides_per_batch < 1:
        raise ValueError("max_slides_per_batch must be >= 1.")
    total = len(storyboard.slides)
    batches: list[InteractivePromptBatch] = []
    batch_idx = 1
    for start in range(1, total + 1, max_slides_per_batch):
        end = min(start + max_slides_per_batch - 1, total)
        md = compile_interactive_powerpoint_prompt(
            package,
            slide_plan,
            storyboard,
            template_path=template_path,
            config_path=config_path,
            slide_start=start,
            slide_end=end,
            branding_section=branding_section,
            annexure_forms=annexure_forms,
        )
        batches.append(
            InteractivePromptBatch(
                batch_index=batch_idx,
                slide_start=start,
                slide_end=end,
                total_slides=total,
                label=f"Slides {start}-{end} of {total}",
                markdown=md,
            )
        )
        batch_idx += 1
    return batches
