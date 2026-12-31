"""Separately versioned Phase 2 Pydantic v2 contracts for the standalone Voice Engine."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from ..core.schemas import ApprovalStatus, ModuleID, SourceCitation, StrictContractModel

ElementType = Literal[
    "title",
    "requirement",
    "table_row",
    "warning",
    "flow_step",
    "annexure",
    "visual",
    "recap",
]
ExternalElementType = Literal[
    "title",
    "bullet",
    "bullets",
    "table",
    "table_row",
    "checklist",
    "procedure_step",
    "flow_step",
    "flowchart",
    "safety_warning",
    "warning",
    "timeline_sla",
    "image",
    "diagram",
    "visual",
    "annexure",
    "recap",
    "requirement",
    "text",
]
NarrationGranularity = Literal["slide", "element"]
VoiceInputMode = Literal["plain_text", "narration_json", "slide_blueprint", "sop_package", "powerpoint"]
NarrationAuthorshipMode = Literal["deterministic", "llm"]
PresenterStyle = Literal["brief", "presenter", "detailed"]
GenerationStatus = Literal["generated", "cached", "regenerated", "failed"]


class SlideDimensions(StrictContractModel):
    """Physical slide canvas dimensions in English Metric Units (EMU)."""

    width_emu: int = Field(..., ge=1)
    height_emu: int = Field(..., ge=1)


class ElementCoordinates(StrictContractModel):
    """Optional physical element bounding box supplied by an external PPT Generator."""

    x: float
    y: float
    width: float = Field(..., gt=0)
    height: float = Field(..., gt=0)
    unit: Literal["emu", "pt", "px", "in"] = "emu"


class ExternalSourceRef(StrictContractModel):
    """Flexible source reference accepted from external blueprints or narration JSON."""

    section: str | None = None
    page: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    citation: str | None = None

    @model_validator(mode="after")
    def validate_page_order(self) -> "ExternalSourceRef":
        if self.page is not None and self.page_end is not None and self.page_end < self.page:
            raise ValueError("page_end must be >= page.")
        if not self.section and self.page is None and not self.citation:
            raise ValueError("Source reference must include at least section, page, or citation.")
        return self

    def to_source_citation(self) -> SourceCitation:
        """Convert to canonical SourceCitation while preserving section/citation text."""
        section_label = self.section or self.citation or "Unspecified section"
        return SourceCitation(
            section=section_label,
            page=self.page if self.page is not None else 1,
            page_end=self.page_end,
        )


class BlueprintElement(StrictContractModel):
    """Deterministic slide element mapped back to requirement IDs and SOP citations."""

    element_id: str
    ppt_shape_name: str
    element_type: ElementType
    reading_order: int = Field(..., ge=1)
    text: str
    req_ids: list[str]
    source_citations: list[SourceCitation]
    coordinates: ElementCoordinates | None = None


class BlueprintSlide(StrictContractModel):
    """Single post-layout slide entry in a SlideBlueprint."""

    slide_id: str
    slide_number: int = Field(..., ge=1)
    slide_title: str
    lesson_kind: str
    module_id: ModuleID | None = None
    part_indicator: str
    elements: list[BlueprintElement]


class SlideBlueprint(StrictContractModel):
    """Separately versioned post-layout SlideBlueprint contract (v1.0.0)."""

    schema_version: str = "1.0.0"
    blueprint_id: str
    sop_id: str
    version: str
    source_sha256: str
    watermark_banner: str
    slide_size_emu: SlideDimensions
    slides: list[BlueprintSlide]


class ExternalBlueprintElement(StrictContractModel):
    """Standardized element supplied by an external PPT Generator (Mode C)."""

    element_id: str = Field(..., min_length=1)
    element_type: ExternalElementType
    content: str | list[str] | dict[str, Any]
    reading_order: int = Field(..., ge=1)
    req_ids: list[str] = Field(default_factory=list)
    source_refs: list[ExternalSourceRef] = Field(default_factory=list)
    coordinates: ElementCoordinates | None = None
    visual_description: str | None = None
    caption: str | None = None
    ppt_shape_name: str | None = None


class ExternalBlueprintSlide(StrictContractModel):
    """Standardized slide supplied by an external PPT Generator (Mode C)."""

    slide_id: str = Field(..., min_length=1)
    slide_number: int = Field(..., ge=1)
    slide_title: str = Field(..., min_length=1)
    slide_role: str | None = None
    module_id: ModuleID | None = None
    part_indicator: str = "Single Slide"
    elements: list[ExternalBlueprintElement] = Field(..., min_length=1)

    @model_validator(mode="after")
    def unique_elements(self) -> "ExternalBlueprintSlide":
        if len({element.element_id for element in self.elements}) != len(self.elements):
            raise ValueError("Element IDs must be unique within each slide.")
        return self


class ExternalSlideBlueprint(StrictContractModel):
    """Versioned external PPT Generator integration input contract (Mode C, v1.0.0)."""

    schema_version: str = "1.0.0"
    presentation_id: str = Field(..., min_length=1)
    sop_id: str | None = None
    title: str = Field(..., min_length=1)
    version: str | None = None
    source_sha256: str | None = None
    approval_status: ApprovalStatus | None = None
    allow_unapproved_draft_review: bool = False
    is_training_sop: bool = True
    watermark_banner: str = ""
    slide_size_emu: SlideDimensions | None = None
    slides: list[ExternalBlueprintSlide] = Field(..., min_length=1)

    @model_validator(mode="after")
    def unique_slides(self) -> "ExternalSlideBlueprint":
        if len({slide.slide_id for slide in self.slides}) != len(self.slides):
            raise ValueError("Slide IDs must be unique within each blueprint.")
        if len({slide.slide_number for slide in self.slides}) != len(self.slides):
            raise ValueError("Slide numbers must be unique within each blueprint.")
        return self


class PlainTextVoiceRequest(StrictContractModel):
    """Mode A — Plain text demonstration request (independent of SOP/PPT)."""

    text: str = Field(..., min_length=1)
    title: str = "Demonstration Voice Test"
    provider_id: Literal["kokoro_onnx", "piper_tts"] | None = None
    voice_id: str | None = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    include_mp3: bool = True


class NarrationInputSegment(StrictContractModel):
    """Single structured segment for Mode B — Narration JSON."""

    segment_id: str = Field(..., pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    slide_id: str | None = None
    element_id: str | None = None
    text: str = Field(..., min_length=1)
    reading_order: int = Field(..., ge=1)
    req_ids: list[str] = Field(default_factory=list)
    source_refs: list[ExternalSourceRef] = Field(default_factory=list)


class NarrationInputRequest(StrictContractModel):
    """Mode B — Structured Narration JSON request."""

    schema_version: str = "1.0.0"
    presentation_id: str = "NARRATION-JSON"
    title: str = "Structured Narration Audio"
    sop_id: str | None = None
    approval_status: ApprovalStatus | None = None
    allow_unapproved_draft_review: bool = False
    is_training_sop: bool = False
    segments: list[NarrationInputSegment] = Field(..., min_length=1)
    provider_id: Literal["kokoro_onnx", "piper_tts"] | None = None
    voice_id: str | None = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    include_mp3: bool = True

    @model_validator(mode="after")
    def unique_segments(self) -> "NarrationInputRequest":
        segment_ids = {segment.segment_id.casefold() for segment in self.segments}
        if len(segment_ids) != len(self.segments) or "combined" in segment_ids:
            raise ValueError("Use unique segment IDs. The ID 'combined' is reserved for the full track.")
        return self


class BlueprintVoiceRequest(StrictContractModel):
    """Mode C — Slide Blueprint JSON synthesis or narration request."""

    blueprint: ExternalSlideBlueprint
    granularity: NarrationGranularity = "slide"
    narration_mode: NarrationAuthorshipMode = "deterministic"
    allow_external_llm: bool = False
    slide_id: str | None = None
    edited_scripts: dict[str, str] = Field(default_factory=dict)
    presenter_style: PresenterStyle = "presenter"
    target_duration_seconds: int | None = Field(default=None, ge=10, le=900)
    instructor_reviews: dict[str, str] = Field(default_factory=dict)
    review_confirmed: bool = False
    provider_id: Literal["kokoro_onnx", "piper_tts"] | None = None
    voice_id: str | None = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    include_mp3: bool = True


class NarrationRevalidateRequest(StrictContractModel):
    """Revalidate user-edited narration segments against GxP & numeric rules."""

    original_scripts: dict[str, str]
    edited_scripts: dict[str, str]
    is_sop_training: bool = True


class VoiceOption(StrictContractModel):
    """Discovered local TTS voice metadata."""

    provider_id: str
    voice_id: str
    display_name: str
    gender: Literal["female", "male", "neutral", "unknown"]
    accent: str
    license_spdx: str


class VoiceValidationIssue(StrictContractModel):
    """Structured validation finding or limitation notice."""

    code: str
    severity: Literal["info", "warning", "error"]
    slide_id: str | None = None
    element_id: str | None = None
    segment_id: str | None = None
    message: str


class VoiceValidationReport(StrictContractModel):
    """Explicit compliance and limitation summary for generated narration and audio."""

    validation_status: Literal["PASS", "PASS_WITH_WARNINGS", "DEMO_AUDIO_ONLY", "BLOCKED"]
    is_sop_training_validated: bool
    no_question_rule_passed: bool
    eligibility_passed: bool
    source_traceability_complete: bool
    edited_narration_revalidated: bool = True
    unsupported_visual_count: int = 0
    issues: list[VoiceValidationIssue] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class VoiceErrorResponse(StrictContractModel):
    """Standardized API error payload for external PPT integration."""

    error_code: str
    detail: str
    contract_version: str = "1.0.0"


class PronunciationEntry(StrictContractModel):
    """An ordered speech transformation over a half-open span of the raw script."""

    token: str
    spoken_form: str
    category: Literal["unit", "acronym", "identifier", "symbol", "number", "date", "time", "currency"]
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    reason: str | None = None
    verified: bool = False


class NarrationSegment(StrictContractModel):
    """Single narrated slide-level or element-level audio segment with GxP traceability."""

    segment_id: str
    slide_id: str
    slide_number: int = Field(..., ge=1)
    granularity: NarrationGranularity
    target_element_id: str | None
    script_raw: str
    script_spoken: str
    pronunciation_entries: list[PronunciationEntry] = Field(default_factory=list)
    req_ids: list[str]
    source_citations: list[SourceCitation]
    audio_asset_id: str = ""
    audio_wav_path: str | None
    audio_mp3_path: str | None
    audio_sha256: str
    sample_rate_hz: int = Field(..., ge=8000)
    duration_ms: int = Field(..., ge=0)
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., ge=0)
    slide_start_ms: int = Field(default=0, ge=0)
    slide_end_ms: int = Field(default=0, ge=0)
    voice_id: str = ""
    provider_id: str = ""
    generation_status: GenerationStatus = "generated"


class PresenterFact(StrictContractModel):
    fact_id: str
    text: str
    role: Literal["instruction", "presentation_metadata", "source_validation"] = "instruction"
    kind: str
    req_ids: list[str] = Field(default_factory=list)
    source_citations: list[SourceCitation] = Field(default_factory=list)
    facets: list[str] = Field(default_factory=list)
    subject_label: str | None = None
    table_period_values: dict[str, str] = Field(default_factory=dict)
    chart_period: str | None = None
    chart_value: str | None = None
    chart_raw_value: str | None = None
    chart_series_id: str | None = None
    chart_series_required: bool = False
    chart_point_order: int | None = None


class PresenterCoverage(StrictContractModel):
    fact_id: str
    excerpts: list[str] = Field(min_length=1)


PresenterAccuracyStatus = Literal["SOURCE_VERIFIED", "PPTX_GROUNDED_REVIEW_REQUIRED", "BLUEPRINT_GROUNDED_REVIEW_REQUIRED",
                                  "REVIEW_REQUIRED", "FAILED"]
PresenterQualityStatus = Literal["PASS", "REVIEW_REQUIRED", "FAIL"]


class PresenterScriptMetrics(StrictContractModel):
    word_count: int = 0
    longest_sentence_words: int = 0
    repeated_sentences: int = 0
    copied_word_percent: int = 0
    metadata_matches: int = 0
    facts_checked: int = 0
    source_word_count: int = 0
    prepared_word_count: int = 0
    mandatory_fact_count: int = 0
    protected_fact_count: int = 0
    protected_facts_checked: int = 0
    shared_requirement_groups: int = 0
    teaching_point_count: int = 0
    generic_opening: bool = False
    table_label_readbacks: int = 0


class PresenterTeachingPoint(StrictContractModel):
    teaching_point: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class PresenterSlideContext(StrictContractModel):
    slide_number: int
    topic: str
    objective_hint: str


class PresenterClaim(StrictContractModel):
    claim_id: str
    evidence_id: str
    text: str
    start: int
    end: int
    disposition: Literal["core_message", "required_instruction", "protected_detail", "supporting_explanation",
                         "verified_repetition", "visual_reference", "metadata", "unresolved"]
    subject: str | None = None
    action: str | None = None
    object_text: str | None = None
    condition: str | None = None
    recipient: str | None = None
    timing: str | None = None
    obligation: str | None = None
    exception: str | None = None
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    protected_terms: list[str] = Field(default_factory=list)
    technical_expressions: list[str] = Field(default_factory=list)


class PresenterRelationMember(StrictContractModel):
    claim_id: str
    role: Literal["condition", "response", "step", "observation", "evidence"]
    start: int | None = None
    end: int | None = None


class PresenterObservation(StrictContractModel):
    period: str
    value: str


class PresenterTeachingRelation(StrictContractModel):
    kind: Literal["shared_requirement", "table_comparison", "chart_comparison", "explicit_sequence",
                  "conditional_outcome", "native_connection", "verified_repeat", "value_comparison"]
    evidence_ids: list[str]
    explanation: str
    members: list[PresenterRelationMember] = Field(default_factory=list)
    subject: str | None = None
    unit: str | None = None
    observations: list[PresenterObservation] = Field(default_factory=list)
    direction: Literal["higher", "lower", "equal"] | None = None


class PresenterWritingPlan(StrictContractModel):
    objective: str
    key_message: str | None = None
    purpose: Literal["orientation", "definition", "comparison", "procedure", "decision", "responsibility", "recap", "explanation"]
    teaching_points: list[PresenterTeachingPoint]
    mandatory_fact_ids: list[str]
    emphasis_fact_ids: list[str]
    previous_context: PresenterSlideContext | None = None
    next_context: PresenterSlideContext | None = None
    review_state: Literal["readable", "review_required", "empty"]
    unresolved_evidence_ids: list[str]
    suggested_words: int
    slide_purposes: list[str] = Field(default_factory=list)
    claims: list[PresenterClaim] = Field(default_factory=list)
    relationships: list[PresenterTeachingRelation] = Field(default_factory=list)
    previously_introduced: list[str] = Field(default_factory=list)
    section_title: str | None = None
    focus_evidence_ids: list[str] = Field(default_factory=list)
    planning_mode: Literal["local", "model_assisted", "local_after_rejection"] = "local"


class PresenterNarrationPlan(StrictContractModel):
    """Reviewable, versioned plan for the explanation spoken over one slide."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    presentation_id: str
    slide_id: str
    slide_number: int = Field(ge=1)
    learning_objective: str
    key_verified_fact_ids: list[str]
    required_spoken_fact_ids: list[str]
    presenter_intro: str = ""
    spoken_explanation: str
    critical_point_emphasis: str = ""
    slide_transition: str = ""
    full_spoken_script: str
    script_spoken: str | None = None
    speech_preparation_version: str | None = None
    speech_locale: str | None = None
    source_evidence_ids: list[str]
    verification_status: Literal["source_preserving", "independently_reviewed", "blocked"]
    source_readback_approved: bool = False
    manual_review_findings: list[VoiceValidationIssue] = Field(default_factory=list)
    style: PresenterStyle = "presenter"
    source_basis: Literal["slide_evidence", "blueprint_evidence", "linked_approved_sop"] = "slide_evidence"
    estimated_duration_seconds: int
    target_duration_seconds: int | None = None
    fact_coverage: list[PresenterCoverage] = Field(default_factory=list)
    source_review_status: Literal["SOURCE_VERIFIED", "PPTX_GROUNDED_REVIEW_REQUIRED", "BLUEPRINT_GROUNDED_REVIEW_REQUIRED", "VALIDATION_FAILED"] = "PPTX_GROUNDED_REVIEW_REQUIRED"
    accuracy_status: PresenterAccuracyStatus = "REVIEW_REQUIRED"
    presenter_quality_status: PresenterQualityStatus = "REVIEW_REQUIRED"
    content_types: list[str] = Field(default_factory=list)
    metrics: PresenterScriptMetrics = Field(default_factory=PresenterScriptMetrics)
    model_draft_calls: int = 0
    model_review_calls: int = 0
    model_draft_responses: int = 0
    model_review_responses: int = 0
    model_quality_calls: int = 0
    model_quality_responses: int = 0
    model_planning_calls: int = 0
    writing_plan: PresenterWritingPlan | None = None

    @property
    def presenter_verified(self) -> bool:
        return (self.verification_status == "independently_reviewed" and self.presenter_quality_status == "PASS"
                and self.accuracy_status in {"SOURCE_VERIFIED", "PPTX_GROUNDED_REVIEW_REQUIRED", "BLUEPRINT_GROUNDED_REVIEW_REQUIRED"})

    def spoken_sections(self) -> list[str]:
        return [part for part in (
            self.presenter_intro, self.spoken_explanation, self.critical_point_emphasis, self.slide_transition,
        ) if part.strip()]


class NarrationManifest(StrictContractModel):
    """Complete narration and audio artifact manifest (v1.0.0)."""

    schema_version: str = "1.0.0"
    presentation_id: str = ""
    input_mode: VoiceInputMode = "sop_package"
    sop_id: str
    version: str
    source_sha256: str
    blueprint_id: str
    provider_id: str
    voice_id: str
    license_spdx: str
    watermark_banner: str
    content_notice: str = ""
    no_question_rule_passed: bool
    pronunciation_lexicon_applied: list[PronunciationEntry]
    total_duration_ms: int = Field(..., ge=0)
    generation_time_ms: int = Field(default=0, ge=0)
    combined_wav_path: str | None
    combined_mp3_path: str | None
    validation_report: VoiceValidationReport | None = None
    segments: list[NarrationSegment]
    presenter_plans: list[PresenterNarrationPlan] = Field(default_factory=list)


class SlideTiming(StrictContractModel):
    """Aggregated audio timeline window for one slide."""

    slide_id: str
    slide_number: int = Field(..., ge=1)
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., ge=0)
    duration_ms: int = Field(..., ge=0)
    segment_ids: list[str]


class SegmentTiming(StrictContractModel):
    """Timing entry for a single segment; word_timings is reserved for Phase 2.2."""

    segment_id: str
    slide_id: str
    target_element_id: str | None
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., ge=0)
    slide_start_ms: int = Field(default=0, ge=0)
    slide_end_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(..., ge=0)
    word_timings: list[dict[str, Any]] = Field(default_factory=list)


class AudioTimingManifest(StrictContractModel):
    """Separately versioned audio timeline manifest (v1.0.0)."""

    schema_version: str = "1.0.0"
    presentation_id: str = ""
    sop_id: str
    blueprint_id: str
    provider_id: str
    sample_rate_hz: int = Field(..., ge=8000)
    total_duration_ms: int = Field(..., ge=0)
    generation_time_ms: int = Field(default=0, ge=0)
    slide_timings: list[SlideTiming]
    segment_timings: list[SegmentTiming]
    sync_events: list[dict[str, Any]] = Field(default_factory=list)
