"""Internal sidecar only. No mutation of the intermediate package."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Budget(Frozen):
    input_tokens: int = Field(default=12000, ge=1)
    output_tokens: int = Field(default=3600, ge=1)
    calls: int = Field(default=512, ge=1)
    repairs: int = Field(default=1, ge=0, le=3)


class EvidenceUnit(Frozen):
    id: str
    parent: str
    module: str
    citation: str
    label: str
    text: str
    original: str
    eligible: bool
    mandatory: bool
    protection: Literal["confirmed", "contested", "unmarked"] = "unmarked"
    facts: tuple[tuple[str, str, str], ...]
    fields: tuple[tuple[str, str, str], ...] = ()
    limits: tuple[str, ...] = ()
    exceptions: tuple[str, ...] = ()
    visuals: tuple[str, ...] = ()
    signals: tuple[str, ...] = ()


class EvidenceSpan(Frozen):
    id: str
    evidence_id: str
    parent: str
    citation: str
    text: str
    parent_text: str
    facts: tuple[tuple[str, str, str], ...]
    limits: tuple[str, ...]
    exceptions: tuple[str, ...]
    related: tuple[str, ...]


class Inventory(Frozen):
    version: Literal["1.0"] = "1.0"
    digest: str
    source_schema: str
    source_json: str
    grounding: str
    grounding_json: str | None
    watermark: str
    eligible_ids: tuple[str, ...]
    inaccessible: tuple[str, ...]
    units: tuple[EvidenceUnit, ...]


Role = Literal["MUST_KNOW", "MUST_PERFORM", "MUST_AVOID", "DECISION", "EXCEPTION", "PREREQUISITE",
               "ESSENTIAL_EXPLANATION", "SUPPORTING_CONTEXT", "REFERENCE_INFORMATION",
               "NON_INSTRUCTIONAL", "UNCERTAIN"]
Disposition = Literal["TEACH_DIRECTLY", "TEACH_CONCISELY", "SUPPORTING_REFERENCE",
                      "EXCLUDE_NON_INSTRUCTIONAL", "REVIEW_REQUIRED"]


class Interpretation(Frozen):
    kind: Literal["purpose", "scope", "exclusion", "audience", "responsibility", "primary_process",
                  "supporting_process", "decision", "action", "prohibition", "prerequisite", "exception",
                  "escalation", "technical_control", "safety", "quality", "record", "definition",
                  "reference", "form", "concept", "conflict", "gap"]
    evidence: str
    quote: str


class Objective(Frozen):
    evidence: str
    skill: Literal["Explain", "Recognize", "Demonstrate", "Distinguish", "Identify"]
    outcome: str


class Link(Frozen):
    source: str
    target: str
    kind: Literal["actor", "object", "response", "exception", "escalation", "limit", "method",
                  "field", "deadline", "prerequisite", "before", "after", "concurrent", "independent",
                  "alternative", "definition", "reference", "related", "duplicate", "conflict"]


class Relevance(Frozen):
    operational: Literal["Y", "N", "U"]
    learning: Literal["Y", "N", "U"]
    dependency: Literal["Y", "N", "U"]
    consultation: Literal["Y", "N", "U"]
    administrative: Literal["Y", "N", "U"]
    uncertain: Literal["Y", "N", "U"]
    basis: str = Field(min_length=1)


class Proposal(Frozen):
    id: str
    roles: tuple[Role, ...] = Field(min_length=1)
    disposition: Disposition
    audience: str
    reason: str = Field(min_length=1)
    uncertain: bool
    relevance: Relevance | None = None
    basis: str | None = None
    span_id: str | None = None


class WireFinding(Frozen):
    id: str
    code: Literal["duplicate_decision", "invalid_core_fields", "dropped_optional_metadata"]


class ValidationFinding(Frozen):
    code: str
    evidence_id: str
    citation: str
    layer: Literal["structural", "formatting", "grounding", "semantic", "safety", "execution"] = "semantic"


class CorrectionEvent(Frozen):
    finding: ValidationFinding
    mechanism: Literal["deterministic", "targeted_ai", "source_fallback", "repair_denied", "repair_unsuccessful", "unresolved"]
    before: Proposal | None
    corrected: Proposal | None
    revalidated: bool
    dependencies: tuple[str, ...] = ()
    attempt: int
    usage: tuple[dict, ...] = ()
    final: Disposition


class Batch(Frozen):
    analysis: tuple[Interpretation, ...]
    objectives: tuple[Objective, ...]
    links: tuple[Link, ...]
    decisions: tuple[Proposal, ...]
    wire_findings: tuple[WireFinding, ...] = ()


class Decision(Frozen):
    id: str
    parent: str
    citation: str
    mandatory: bool
    protected: tuple[str, ...]
    proposed: Proposal | None
    reconciled: Proposal | None = None
    reason_code: str = "INSUFFICIENT_EVIDENCE"
    annotations: tuple[str, ...] = ()
    final: Disposition
    status: Literal["verified", "retained", "unresolved", "conflict", "provider_failure"]
    findings: tuple[str, ...]
    related: tuple[str, ...]
    objectives: tuple[Objective, ...]
    validation: tuple[ValidationFinding, ...] = ()
    resolution: Literal["first_attempt", "deterministic", "targeted_ai", "source_fallback",
                        "required_dependency", "unresolved"] | None = None


class Understanding(Frozen):
    interpretations: tuple[Interpretation, ...]
    audience: tuple[str, ...]
    objectives: tuple[Objective, ...]
    relationships: tuple[Link, ...]
    consolidation_candidates: tuple[Link, ...]


class Result(Frozen):
    version: Literal["1.0"] = "1.0"
    inventory: Inventory
    understanding: Understanding
    decisions: tuple[Decision, ...]
    findings: tuple[str, ...]
    metrics: dict
    corrections: tuple[CorrectionEvent, ...] = ()

    @property
    def views(self) -> dict[str, tuple[Decision, ...]]:
        """Primary views are disjoint. Join to the immutable inventory by id."""
        return {
            "instruction": tuple(d for d in self.decisions if d.final in {"TEACH_DIRECTLY", "TEACH_CONCISELY"}),
            "reference": tuple(d for d in self.decisions if d.final == "SUPPORTING_REFERENCE"),
            "exclusion": tuple(d for d in self.decisions if d.final == "EXCLUDE_NON_INSTRUCTIONAL"),
            "review": tuple(d for d in self.decisions if d.final == "REVIEW_REQUIRED"),
        }
