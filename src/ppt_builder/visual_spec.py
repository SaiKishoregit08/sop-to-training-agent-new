"""Versioned semantic storyboard contract for a future editable slide renderer."""

from typing import Literal

from pydantic import Field

from src.core.schemas import SourceCitation, StrictContractModel
from src.core.source_visuals import Box, VisualKind
from src.ppt_builder.teaching_units import AnnexureRow, ProtectedFacet

ComponentKind = Literal[
    "action_step", "process_sequence", "decision_condition", "condition_response", "technical_parameter",
    "safety_warning", "responsibility", "checklist_criterion", "documentation_action", "source_reference",
]
RelationshipKind = Literal[
    "next_step", "prerequisite_for", "applies_when", "triggers_response",
    "requires_verification", "required_before_handover",
]
Placement = Literal["main", "supporting"]
LayoutKind = Literal["process_and_decisions", "technical_card", "evidence_cards"]


class VisualEvidenceRef(StrictContractModel):
    unit_id: str
    evidence_id: str
    facet_ids: tuple[str, ...] = Field(min_length=1)


class VisualSourceReference(StrictContractModel):
    unit_id: str
    evidence_id: str
    source_kind: Literal["sop_body", "annexure"]
    citation: SourceCitation
    requirement_id: str | None = None
    annexure_row: AnnexureRow | None = None
    original_statement: str
    source_spans: tuple[str, ...] = Field(min_length=1)
    protected_facets: tuple[ProtectedFacet, ...] = Field(min_length=1)


class OriginalVisualReference(StrictContractModel):
    asset_id: str
    source_page: int = Field(ge=1)
    source_section: str
    kind: VisualKind
    caption: str
    bbox: Box
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence: tuple[VisualEvidenceRef, ...] = Field(min_length=1)


class VisualField(StrictContractModel):
    label: str
    text: str = Field(min_length=1)


class VisualParameter(StrictContractModel):
    parameter_id: str
    values: tuple[str, ...] = Field(min_length=1)
    unit: str = Field(min_length=1)
    operator: Literal["<", "≤", ">", "≥", "±", "range"] | None = None
    source_expression: str = Field(min_length=1)
    display_value: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    evidence: VisualEvidenceRef


class VisualCondition(StrictContractModel):
    kind: Literal["prerequisite", "applicability", "decision", "monitoring"]
    statement: str = Field(min_length=1)
    evidence: VisualEvidenceRef


class VisualComponent(StrictContractModel):
    component_id: str
    kind: ComponentKind
    display_label: str = Field(min_length=1)
    placement: Placement
    evidence: tuple[VisualEvidenceRef, ...] = Field(min_length=1)
    fields: tuple[VisualField, ...] = ()
    parameters: tuple[VisualParameter, ...] = ()
    condition: VisualCondition | None = None
    member_ids: tuple[str, ...] = ()
    original_visual_ids: tuple[str, ...] = ()


class VisualNode(StrictContractModel):
    node_id: str
    component_id: str


class VisualEdge(StrictContractModel):
    edge_id: str
    kind: RelationshipKind
    from_node_id: str
    to_node_id: str
    evidence: tuple[VisualEvidenceRef, ...] = Field(min_length=1)


class VisualSlide(StrictContractModel):
    slide_id: str
    teaching_unit_ids: tuple[str, ...] = Field(min_length=1)
    title: str = Field(min_length=1)
    learning_objective: str = Field(min_length=1)
    central_message: str = Field(min_length=1)
    central_message_component_id: str
    layout: LayoutKind
    placement: Placement
    components: tuple[VisualComponent, ...] = Field(min_length=1)
    nodes: tuple[VisualNode, ...] = ()
    edges: tuple[VisualEdge, ...] = ()
    reading_order: tuple[str, ...] = Field(min_length=1)
    reveal_order: tuple[str, ...] = ()


class VisualSlideSpec(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    sop_id: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    package_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    teaching_plan_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    teaching_unit_ids: tuple[str, ...] = Field(min_length=1)
    review_status: Literal["REVIEW REQUIRED"] = "REVIEW REQUIRED"
    validation_status: Literal["pending", "verified"] = "pending"
    watermark: str = ""
    source_references: tuple[VisualSourceReference, ...] = Field(min_length=1)
    original_visual_references: tuple[OriginalVisualReference, ...] = ()
    slides: tuple[VisualSlide, ...] = Field(min_length=1)


class VisualDiagnostic(StrictContractModel):
    code: str
    message: str
    slide_id: str | None = None
    item_id: str | None = None


class VisualValidationResult(StrictContractModel):
    status: Literal["verified", "held_for_review"]
    diagnostics: tuple[VisualDiagnostic, ...] = ()
    validated_spec: VisualSlideSpec | None = None

