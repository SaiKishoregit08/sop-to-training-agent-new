"""Typed Pydantic v2 contracts for vendor-neutral Interactive Storyboards."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from src.core.schemas import (
    ModuleID,
    ModuleKey,
    StrictContractModel,
    SubcategoryCode,
    TrainingRigor,
)
from src.prompt_engine.interaction_library import (
    CapabilitySupport,
    ComplexityLevel,
    ContentBucket,
    CriticalityLevel,
    StrategyId,
    VendorId,
)

ClickInteractionMode = Literal[
    "click_to_popup",
    "click_to_highlight",
    "click_to_zoom",
    "click_to_demonstrate",
    "click_to_reveal",
    "click_to_check",
    "click_to_branch",
    "click_to_close",
    "click_to_reset",
]

AnimationEffect = Literal[
    "fade_in",
    "fade_out",
    "highlight_and_fade_in",
    "component_zoom",
    "sequential_reveal",
    "motion_path",
    "object_state_swap",
    "status_indicator_change",
    "animated_arrow",
    "gauge_indicator_shift",
    "stage_transition",
    "popup_panel",
    "guided_demonstration",
]


class HotspotBounds(StrictContractModel):
    """Normalized non-overlapping canvas geometry inside the 70% illustration scene."""

    x_pct: float = Field(..., ge=0.0, le=95.0)
    y_pct: float = Field(..., ge=0.0, le=95.0)
    width_pct: float = Field(..., gt=2.0, le=95.0)
    height_pct: float = Field(..., gt=2.0, le=95.0)
    canvas_zone: str = "illustration_scene"


class InteractionLifecycleSpec(StrictContractModel):
    """Explicit state machine covering selection, response, completion, close, and reset."""

    initial_state: str
    selected_state: str = "selected"
    highlighted_state: str = "highlighted"
    explanation_visible_state: str = "explanation_visible"
    demonstration_running_state: str | None = None
    demonstration_completed_state: str | None = None
    acknowledged_state: str | None = None
    closed_state: str = "closed_returned_to_scene"
    reset_state: str = "reset_to_initial_scene"
    valid_transitions: list[str] = Field(min_length=2)


class PopupOverlaySpec(StrictContractModel):
    """Object-specific instructional popup/panel and explicit close button wiring."""

    popup_id: str
    popup_title: str
    trigger_method: Literal["on_click_transparent_hotspot", "on_click_object"] = "on_click_object"
    close_button_id: str
    close_behavior: str
    magnified_view_note: str | None = None


class SourceLocationRef(StrictContractModel):
    """External-safe source citation attached to interactive scenes and actions."""

    section: str
    page: int = Field(..., ge=1)
    page_end: int | None = Field(default=None, ge=1)


class SceneCharacter(StrictContractModel):
    """Illustrated workplace character appearing in a scene or conversation."""

    character_id: str
    role: str
    appearance_and_context: str


class InteractiveObject(StrictContractModel):
    """Clickable or stateful visual object inside a slide's visual scene."""

    object_id: str
    object_type: Literal[
        "equipment_component",
        "hazard_zone",
        "material_item",
        "gauge_indicator",
        "status_badge",
        "document_field",
        "character",
        "step_stage",
        "condition_card",
        "comparison_panel",
        "checklist_item",
        "glossary_card",
        "facility_zone",
    ]
    label: str
    position: str
    relationships: list[str] = Field(default_factory=list)
    clickable: bool = True
    initial_state: str = "normal"
    subsequent_states: list[str] = Field(default_factory=list)
    visual_indicators: list[str] = Field(default_factory=list)
    is_illustration_hotspot: bool = False
    illustration_region: str = ""
    hotspot_bounds: HotspotBounds | None = None
    paired_object_ids: list[str] = Field(default_factory=list)
    source_requirement_ids: list[str] = Field(default_factory=list)
    initial_visual_cue: str = ""
    subsequent_visual_cue: str = ""


class VisualSceneSpec(StrictContractModel):
    """Detailed visual scene and illustration generation specification."""

    scene_type: str
    environment: str
    instructional_purpose: str
    background: str
    foreground: str
    characters: list[SceneCharacter] = Field(default_factory=list)
    equipment_and_materials: list[str] = Field(default_factory=list)
    visual_hierarchy: str
    labels_and_indicators: list[str] = Field(default_factory=list)
    initial_visual_state: str
    subsequent_visual_states: list[str] = Field(default_factory=list)
    sop_references: list[str] = Field(default_factory=list)
    asset_generation_prompt: str = Field(min_length=20)
    target_visual_ratio_pct: int = Field(default=70, ge=50, le=85)
    objects: list[InteractiveObject] = Field(default_factory=list)


class AnimationSpec(StrictContractModel):
    """Instructional animation and visual-state transition behavior."""

    effect: AnimationEffect
    execution_mode: Literal["learner_triggered_only"] = "learner_triggered_only"
    animation_categories: list[Literal["entrance", "emphasis", "exit", "zoom", "motion_path", "morph"]] = Field(
        default_factory=lambda: ["emphasis", "entrance", "exit"]
    )
    trigger: Literal["on_click", "with_previous", "after_previous", "state_transition"] = "on_click"
    duration_ms: int = Field(default=350, ge=150, le=2000)
    motion_path: str | None = None
    visual_state_change: str
    accelerated_demo_note: str | None = None
    trigger_shape_name: str = ""
    close_trigger_shape: str = ""
    initial_visibility: Literal["visible_neutral", "hidden_until_clicked", "dimmed_locked"] = "visible_neutral"
    powerpoint_animation_sequence: list[str] = Field(default_factory=list)
    exit_animation_sequence: list[str] = Field(default_factory=list)


class InteractionResponse(StrictContractModel):
    """Learner-facing visual response, explanation, limits, and feedback."""

    visual_state: str
    display_type: Literal[
        "explanation_panel",
        "speech_bubble",
        "animated_step_callout",
        "state_simulation_overlay",
        "branch_response_card",
        "verification_feedback",
        "gauge_readout_panel",
        "comparison_callout",
        "document_field_callout",
    ]
    instruction: str
    instructor_explanation: str
    applicable_limits: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    feedback_message: str
    next_available_actions: list[str] = Field(default_factory=list)


class ObjectInteraction(StrictContractModel):
    """Complete before/during/after interaction definition for one object."""

    interaction_id: str
    strategy_id: StrategyId
    click_interaction_modes: list[ClickInteractionMode] = Field(
        default_factory=lambda: ["click_to_popup", "click_to_highlight", "click_to_close"]
    )
    target_object: str
    learner_action: str
    trigger: str = "on_click"
    animation: AnimationSpec
    response: InteractionResponse
    popup_spec: PopupOverlaySpec | None = None
    state_lifecycle: InteractionLifecycleSpec | None = None
    close_action: str = "return_to_initial_scene"
    return_action: str = "Return to scene overview"
    replay_action: str = "Replay scene"
    repeatable: bool = True
    paired_visual_object_ids: list[str] = Field(default_factory=list)
    source_reference: SourceLocationRef
    source_requirement_ids: list[str] = Field(default_factory=list)


class ProcedureState(StrictContractModel):
    """Explicit state-transition step for guided procedures and simulations."""

    state_id: str
    step_order: int = Field(..., ge=1)
    visible_objects: list[str] = Field(min_length=1)
    object_positions_and_status: dict[str, str]
    allowed_learner_actions: list[str] = Field(min_length=1)
    transition_condition: str
    animation_behaviour: str
    instructor_response: str
    next_state: str
    reset_behaviour: str = "Reset to initial state S0"
    mandatory_order_locked: bool = True
    accelerated_demo_vs_sop_timing: str
    source_reference: SourceLocationRef


class ConversationBranch(StrictContractModel):
    """Predefined non-evaluative learner inquiry topic and SOP-grounded instructor reply."""

    branch_id: str
    topic_label: str
    learner_prompt: str
    instructor_response: str
    visual_explanation: str
    warnings_and_limits: list[str] = Field(default_factory=list)
    follow_up_options: list[str] = Field(default_factory=list)
    source_reference: SourceLocationRef


class GuidedConversation(StrictContractModel):
    """Predefined trainer/role conversation interaction (never a live chatbot or quiz)."""

    instructor_character: str
    instructor_role: str
    initial_message: str
    branches: list[ConversationBranch] = Field(min_length=1)
    return_and_reset_behaviour: str
    training_simulation_only_notice: str = (
        "Predefined SOP-grounded training dialogue only (not a live chatbot or scored assessment)."
    )


class SlideNavigation(StrictContractModel):
    """Consistent slide navigation and replay controls."""

    home: bool = True
    previous: bool = True
    next: bool = True
    replay: bool = True
    auto_advance: bool = False


class LinkedDetailSlideSpec(StrictContractModel):
    """Linked detail/state fallback slide specification when native overlays are unsupported."""

    fallback_slide_ref: str
    title: str
    trigger_label: str
    visible_summary: str
    highlighted_target: str = ""
    state_description: str = ""
    instructor_callout: str = ""
    limits_and_warnings: list[str] = Field(default_factory=list)
    source_citation: str = ""
    return_link_label: str = "Return to parent scene"


class ChecklistStateSpec(StrictContractModel):
    """Initial unchecked vs subsequent checked states and training progress bar spec for I07."""

    initially_unchecked: bool = True
    replace_static_checkmarks_rule: str = (
        "Replace all static green checkmarks with clickable unchecked checkboxes (☐); zero items pre-checked."
    )
    item_object_ids: list[str] = Field(default_factory=list)
    progress_indicator_enabled: bool = True
    initial_progress_label: str = "0 of 0 reviewed (Training Simulation Only)"
    subsequent_progress_states: list[str] = Field(default_factory=list)
    progress_implementation_note: str = ""
    reset_behaviour: str = "Clicking Replay/Reset unchecks all checklist items and resets progress to 0."


class ScenarioBranchSpec(StrictContractModel):
    """Structured condition -> action -> escalation -> comparison branch specification for I06."""

    branch_id: str
    target_object_id: str
    condition_label: str
    condition_trigger: str
    immediate_action: str
    escalation_target_and_sla: str
    visual_state_change: str
    linked_fallback_slide_ref: str
    return_and_compare_action: str = "Return to Condition Selector to compare remaining branches"
    source_reference: SourceLocationRef


class FallbackSpec(StrictContractModel):
    """Explicit vendor-safe fallback when advanced triggers are unsupported or unverified."""

    implementation: str
    return_to_parent: bool = True
    linked_detail_slides: list[LinkedDetailSlideSpec] = Field(default_factory=list)
    limitation_note: str | None = None


class MandatoryContentItem(StrictContractModel):
    """Always-visible SOP requirement/teaching point preserved on the slide."""

    group_label: str
    statement: str
    verbatim_limits: list[str] = Field(default_factory=list)
    exceptions: list[str] = Field(default_factory=list)
    source_citation: str


class InteractiveSlideSpec(StrictContractModel):
    """Complete interactive instructional specification for one training slide."""

    slide_id: str
    slide_number: int = Field(..., ge=1)
    title: str
    module_id: ModuleID | None = None
    module_key: ModuleKey | None = None
    learning_objective: str
    content_bucket: ContentBucket
    visual_strategy: str
    interaction_strategies: list[StrategyId] = Field(default_factory=list)
    interaction_modes_summary: list[ClickInteractionMode] = Field(default_factory=list)
    selection_rationale: str
    criticality_level: CriticalityLevel
    criticality_basis: str
    complexity_level: ComplexityLevel
    complexity_basis: str
    training_rigor: TrainingRigor
    is_interactive: bool = True
    static_only_reason: str | None = None
    mandatory_visible_content: list[MandatoryContentItem] = Field(default_factory=list)
    mandatory_safety_warnings: list[str] = Field(default_factory=list)
    protected_numerical_limits: list[str] = Field(default_factory=list)
    source_citations: list[str] = Field(default_factory=list)
    visual_scene: VisualSceneSpec | None = None
    interactions: list[ObjectInteraction] = Field(default_factory=list)
    state_transitions: list[ProcedureState] = Field(default_factory=list)
    scenario_branches: list[ScenarioBranchSpec] = Field(default_factory=list)
    checklist_spec: ChecklistStateSpec | None = None
    guided_conversation: GuidedConversation | None = None
    navigation: SlideNavigation = Field(default_factory=SlideNavigation)
    navigation_bindings: dict[str, str] = Field(default_factory=dict)
    fallback: FallbackSpec
    vendor_capability_notes: dict[str, CapabilitySupport] = Field(default_factory=dict)
    training_simulation_notice: str = (
        "Training simulation only; not GMP execution, QA release, or an electronic signature."
    )

    @model_validator(mode="after")
    def validate_interactive_references(self) -> "InteractiveSlideSpec":
        """Ensure interactions and procedure states reference valid objects on the slide."""
        if not self.is_interactive:
            return self
        if self.visual_scene is None:
            raise ValueError(f"{self.slide_id}: interactive slide must define visual_scene.")
        object_ids = {obj.object_id for obj in self.visual_scene.objects}
        if len(object_ids) != len(self.visual_scene.objects):
            raise ValueError(f"{self.slide_id}: duplicate object_id in visual_scene.objects.")
        seen_int_ids: set[str] = set()
        for interaction in self.interactions:
            if interaction.interaction_id in seen_int_ids:
                raise ValueError(f"{self.slide_id}: duplicate interaction_id '{interaction.interaction_id}'.")
            seen_int_ids.add(interaction.interaction_id)
            if interaction.target_object not in object_ids:
                raise ValueError(
                    f"{self.slide_id}: interaction '{interaction.interaction_id}' targets unknown object '{interaction.target_object}'."
                )
        for state in self.state_transitions:
            missing_objs = [oid for oid in state.visible_objects if oid not in object_ids]
            if missing_objs:
                raise ValueError(
                    f"{self.slide_id}: state '{state.state_id}' references unknown objects {missing_objs}."
                )
        return self


class InteractivePromptBatch(StrictContractModel):
    """Self-contained slide-range batch compiled from a validated InteractiveStoryboard."""

    batch_index: int = Field(..., ge=1)
    slide_start: int = Field(..., ge=1)
    slide_end: int = Field(..., ge=1)
    total_slides: int = Field(..., ge=1)
    label: str
    markdown: str


class CopilotSkillSlidePrompt(StrictContractModel):
    """Standalone per-slide prompt formatted for Copilot's @Create Interactive Slide skill."""

    slide_id: str
    slide_number: int = Field(..., ge=1)
    title: str
    is_interactive: bool
    trigger_prefix: str = ""
    prompt_markdown: str
    source_citations: list[str] = Field(default_factory=list)
    word_count: int = Field(..., ge=0)
    byte_count: int = Field(..., ge=0)


class InteractiveStoryboard(StrictContractModel):
    """Vendor-neutral interactive instructional storyboard derived from validated JSON + SlidePlan."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    sop_id: str
    sop_title: str
    subcategory_code: SubcategoryCode
    training_rigor: TrainingRigor
    vendor_id: VendorId
    watermark_banner: str = ""
    generation_mode: Literal["deterministic", "hybrid_llm"] = "deterministic"
    slides: list[InteractiveSlideSpec] = Field(min_length=1)
    summary_stats: dict[str, int] = Field(default_factory=dict)
    llm_telemetry: dict[str, int | str | bool] = Field(default_factory=dict)
