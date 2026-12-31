"""Pydantic v2 contract models for the T05 Intermediate JSON Package (v1.2.0)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ApprovalStatus = Literal[
    "APPROVED",
    "DRAFT",
    "PENDING_APPROVAL",
    "SUPERSEDED",
    "UNKNOWN",
]
SubcategoryCode = Literal[
    "T05-01",
    "T05-02",
    "T05-03",
    "T05-04",
    "T05-05",
    "T05-06",
    "T05-07",
    "T05-08",
]
SUBCATEGORY_NAMES: dict[SubcategoryCode, str] = {
    "T05-01": "Equipment Operation",
    "T05-02": "Equipment Cleaning and Disinfection",
    "T05-03": "Laboratory Testing and Analysis",
    "T05-04": "Sample Collection and Handling",
    "T05-05": "Manufacturing and Production Operations",
    "T05-06": "Production and Laboratory Area Cleaning",
    "T05-07": "Equipment Routine Maintenance",
    "T05-08": "Material and Product Handling",
}
TrainingRigor = Literal["TR1", "TR2", "TR3", "TR4", "TR5"]
ModuleID = Literal["M01", "M02", "M03", "M04", "M05", "M06", "M07"]
ModuleKey = Literal[
    "equipment",
    "safety",
    "pre_checks",
    "practical_sequence",
    "parameters",
    "controls",
    "records",
]
PresentationHint = Literal[
    "table",
    "checklist",
    "step_sequence",
    "decision_flowchart",
    "timeline_sla",
    "warning_callout",
    "labelled_diagram",
]
AnnexureType = Literal[
    "blank_form",
    "logbook_template",
    "checklist_form",
    "reference_table",
    "diagram_exhibit",
]
VisualAssetType = Literal[
    "diagram",
    "flowchart",
    "photo",
    "table_snapshot",
    "schematic",
]
WarningSeverity = Literal["info", "warning", "critical"]

EXPECTED_MODULE_ORDER: tuple[tuple[ModuleID, ModuleKey], ...] = (
    ("M01", "equipment"),
    ("M02", "safety"),
    ("M03", "pre_checks"),
    ("M04", "practical_sequence"),
    ("M05", "parameters"),
    ("M06", "controls"),
    ("M07", "records"),
)
VALID_MODULE_IDS: frozenset[str] = frozenset(mid for mid, _ in EXPECTED_MODULE_ORDER)


class StrictContractModel(BaseModel):
    """Base contract model forbidding unknown fields to prevent schema drift."""

    model_config = ConfigDict(extra="forbid")


class DocumentMetadata(StrictContractModel):
    """Identifying SOP metadata for auditability and version tracking."""

    sop_id: str
    title: str
    version: str
    effective_date: str | None
    department: str
    total_pages: int = Field(..., ge=1)
    source_filename: str
    source_sha256: str


class ExtractionProvenance(StrictContractModel):
    """Stage 1-2 extraction tool, timestamp, and model provenance."""

    parser: str
    extracted_at: str | None
    extractor_version: str
    model_id: str | None


class Classification(StrictContractModel):
    """Active C05/T05 subcategory classification and training rigor."""

    category_code: Literal["C05"]
    structure_code: Literal["T05"]
    category_name: str
    subcategory_code: SubcategoryCode
    subcategory_name: str
    matched_topics: list[str]
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str
    training_rigor: TrainingRigor | None

    @model_validator(mode="after")
    def validate_subcategory_name(self) -> "Classification":
        """Require the canonical display name for the selected T05 code."""
        expected = SUBCATEGORY_NAMES[self.subcategory_code]
        if self.subcategory_name != expected:
            raise ValueError(
                f"subcategory_name for {self.subcategory_code} must be '{expected}'."
            )
        return self


class ReviewStatus(StrictContractModel):
    """GxP approval state and fail-closed / draft watermark controls."""

    approval_status: ApprovalStatus
    approved_by: list[str]
    approval_date: str | None
    is_training_eligible: bool
    watermark_required: bool
    blocking_reasons: list[str]


class SourceCitation(StrictContractModel):
    """Mandatory SOP section and 1-based page location citation."""

    section: str
    page: int = Field(..., ge=1)
    page_end: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_page_range(self) -> "SourceCitation":
        """Ensure page_end is greater than or equal to page when provided."""
        if self.page_end is not None and self.page_end < self.page:
            raise ValueError(
                f"source.page_end ({self.page_end}) must be >= source.page ({self.page})."
            )
        return self


class RequirementEligibility(StrictContractModel):
    """Requirement-level inclusion flag for slide compilation."""

    include_in_ppt: bool
    reason: str | None


class RequirementItem(StrictContractModel):
    """Single atomic operational requirement, rule, limit, or control."""

    req_id: str
    group_label: str
    statement: str
    verbatim_limits: list[str]
    exceptions: list[str]
    source: SourceCitation
    presentation: PresentationHint
    visual_asset_ids: list[str]
    eligibility: RequirementEligibility


class T05Module(StrictContractModel):
    """Fixed T05 backbone module containing an elastic requirements array."""

    module_id: ModuleID
    module_key: ModuleKey
    module_title: str
    requirements: list[RequirementItem]


class AnnexureItem(StrictContractModel):
    """Indexed blank form, logbook template, checklist, or exhibit."""

    annexure_id: str
    title: str
    annexure_type: AnnexureType
    purpose: str
    source: SourceCitation
    related_module_ids: list[str]


class VisualAsset(StrictContractModel):
    """Extracted figure, flowchart, photo, or diagram metadata."""

    asset_id: str
    asset_type: VisualAssetType
    caption: str
    source: SourceCitation
    file_ref: str | None


class ProcessingWarning(StrictContractModel):
    """Non-fatal ingestion or mapping notice."""

    code: str
    severity: WarningSeverity
    message: str
    source: SourceCitation | None


class IntermediateJSONPackage(StrictContractModel):
    """Canonical Intermediate JSON Package contract (v1.2.0)."""

    schema_version: str
    document_metadata: DocumentMetadata
    extraction_provenance: ExtractionProvenance
    classification: Classification
    review_status: ReviewStatus
    modules: list[T05Module]
    annexures: list[AnnexureItem]
    visual_asset_manifest: list[VisualAsset]
    warnings: list[ProcessingWarning]

    @model_validator(mode="after")
    def validate_package_invariants(self) -> "IntermediateJSONPackage":
        """Enforce cross-field GxP invariants on modules, IDs, assets, and approval state."""
        self._validate_module_order()
        self._validate_unique_req_ids()
        self._validate_visual_asset_refs()
        self._validate_annexure_module_refs()
        self._validate_fail_closed_review_status()
        return self

    def _validate_module_order(self) -> None:
        """Require exact 7-module T05 backbone in order M01..M07."""
        actual = tuple((mod.module_id, mod.module_key) for mod in self.modules)
        if actual != EXPECTED_MODULE_ORDER:
            raise ValueError(
                f"modules must contain exact ordered pairs {EXPECTED_MODULE_ORDER}; got {actual}."
            )

    def _validate_unique_req_ids(self) -> None:
        """Ensure every req_id is globally unique across all modules."""
        seen: set[str] = set()
        for module in self.modules:
            for req in module.requirements:
                if req.req_id in seen:
                    raise ValueError(f"Duplicate req_id detected: '{req.req_id}'.")
                seen.add(req.req_id)

    def _validate_visual_asset_refs(self) -> None:
        """Ensure no requirement references a visual_asset_id missing from the manifest."""
        manifest_ids = {asset.asset_id for asset in self.visual_asset_manifest}
        for module in self.modules:
            for req in module.requirements:
                missing = [vid for vid in req.visual_asset_ids if vid not in manifest_ids]
                if missing:
                    raise ValueError(
                        f"Requirement '{req.req_id}' references unknown visual_asset_ids: {missing}."
                    )

    def _validate_annexure_module_refs(self) -> None:
        """Ensure every annexure related_module_ids entry is a valid M01-M07 ID."""
        for annexure in self.annexures:
            invalid = [mid for mid in annexure.related_module_ids if mid not in VALID_MODULE_IDS]
            if invalid:
                raise ValueError(
                    f"Annexure '{annexure.annexure_id}' references invalid module IDs: {invalid}."
                )

    def _validate_fail_closed_review_status(self) -> None:
        """Enforce fail-closed consistency when SOP is not APPROVED."""
        if self.review_status.approval_status != "APPROVED":
            if self.review_status.is_training_eligible:
                raise ValueError(
                    "Fail-closed violation: is_training_eligible must be False when "
                    f"approval_status is '{self.review_status.approval_status}'."
                )
            if not self.review_status.watermark_required:
                raise ValueError(
                    "Fail-closed violation: watermark_required must be True when "
                    f"approval_status is '{self.review_status.approval_status}'."
                )


class AvatarSelection(StrictContractModel):
    """Selected presenter avatar, framing, gesture style, and voice customization."""

    avatar_id: str = "professional_female"
    position: str = "right"
    size: str = "medium"
    gesture_style: str = "natural"
    presenter_tone: str = "professional"
    speaking_speed: str | None = None
    pauses: str | None = None


class TextThemeSelection(StrictContractModel):
    """Selected text color theme identifier from the presentation catalog."""

    theme_id: str = "corporate_blue"


class TypographySettings(StrictContractModel):
    """Optional typography overrides and subtitle style preference."""

    heading_font: str | None = None
    body_font: str | None = None
    font_size: str | None = None
    font_weight: str = "regular"
    alignment: str = "left"
    subtitle_style: str = "highlighted"


class SceneAvatarOverride(StrictContractModel):
    """Optional scene-level avatar presentation override (position, size, or gesture)."""

    position: str | None = None
    size: str | None = None
    gesture_style: str | None = None


class SceneLayoutSettings(StrictContractModel):
    """Automatic or manual scene layout selection with per-scene overrides."""

    mode: Literal["automatic", "manual"] = "automatic"
    default_layout: str | None = None
    scene_overrides: dict[str, str] = Field(default_factory=dict)
    scene_avatar_overrides: dict[str, SceneAvatarOverride] = Field(default_factory=dict)


class PresentationSettings(StrictContractModel):
    """Validated user presentation customization settings for Colossyan video prompts."""

    avatar: AvatarSelection = Field(default_factory=AvatarSelection)
    text_theme: TextThemeSelection = Field(default_factory=TextThemeSelection)
    typography: TypographySettings = Field(default_factory=TypographySettings)
    scene_layout: SceneLayoutSettings = Field(default_factory=SceneLayoutSettings)
