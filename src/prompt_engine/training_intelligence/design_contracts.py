"""Versioned instructional design sidecar and the separate advisory wire contract."""
from typing import Literal

from pydantic import Field

from src.core.schemas import SourceCitation
from .contracts import Frozen, Link


ObjectiveVerb = Literal["Know", "Understand", "Recognize", "Perform", "Distinguish",
                        "Avoid", "Respond", "Document"]
Strategy = Literal["concept_explanation", "procedure", "rule_exception", "decision",
                   "technical_control", "form_walkthrough", "responsibility", "safety"]


class DesignProposal(Frozen):
    requirement_id: str
    evidence_ids: tuple[str, ...] | None = None
    objective: ObjectiveVerb | None = None
    strategy: Strategy | None = None
    lines: tuple[str, ...] | None = None
    join_previous: bool | None = None
    introduce_early: bool | None = None


class DesignResponses(Frozen):
    schema_version: Literal["1.0"] = "1.0"
    items: tuple[DesignProposal, ...]


class DesignBudget(Frozen):
    requests: int = Field(default=12, ge=0)
    estimated_input: int = Field(default=45_000, ge=0)
    max_output: int = Field(default=10_800, ge=0)
    output_per_call: int = Field(default=900, ge=1)
    repair_requests: int = Field(default=3, ge=0)
    items_per_call: int = Field(default=4, ge=1, le=12)


class LearningObjective(Frozen):
    id: str
    verb: ObjectiveVerb
    focus: str
    audience: tuple[str, ...]
    evidence_ids: tuple[str, ...]


class InstructionalPoint(Frozen):
    requirement_id: str
    module_id: str
    evidence_ids: tuple[str, ...]
    span_ids: tuple[str, ...]
    citation: SourceCitation
    original: str
    lines: tuple[str, ...]
    limits: tuple[str, ...]
    exceptions: tuple[str, ...]
    protected_facts: tuple[tuple[str, str, str], ...]
    visual_ids: tuple[str, ...]


class DesignUnit(Frozen):
    id: str
    title: str
    objective_ids: tuple[str, ...]
    strategy: Strategy
    points: tuple[InstructionalPoint, ...]
    dependency_ids: tuple[str, ...]


class DesignCorrection(Frozen):
    requirement_id: str
    fields: tuple[str, ...]
    findings: tuple[str, ...]
    mechanism: Literal["targeted_ai", "source_fallback", "repair_denied", "rejected_scope"]
    revalidated: bool


class EvidenceDisposition(Frozen):
    evidence_id: str
    parent_id: str
    span_id: str | None = None
    citation: str
    original: str
    protected: bool
    protected_facts: tuple[tuple[str, str, str], ...]
    limits: tuple[str, ...]
    exceptions: tuple[str, ...]
    disposition: Literal["teaching", "reference", "excluded", "unresolved", "ineligible"]
    findings: tuple[str, ...] = ()
    unit_id: str | None = None


class InstructionalDesignPackage(Frozen):
    version: Literal["1.0"] = "1.0"
    mode: Literal["shadow"] = "shadow"
    source_digest: str
    sop_id: str
    revision: str
    approval_status: str
    watermark: str
    grounding: str
    objectives: tuple[LearningObjective, ...]
    units: tuple[DesignUnit, ...]
    learning_sequence: tuple[str, ...]
    operational_relationships: tuple[Link, ...]
    evidence_coverage: tuple[EvidenceDisposition, ...]
    annexure_ids: tuple[str, ...]
    corrections: tuple[DesignCorrection, ...]
    requests: tuple[dict, ...]
    status: Literal["verified", "review_required"]
