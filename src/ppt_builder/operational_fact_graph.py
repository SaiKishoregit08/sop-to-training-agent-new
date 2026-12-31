"""Source-certified visual design evidence for the isolated Phase 10G0 pilot."""

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Literal

from pydantic import Field

from src.core.schemas import SourceCitation, StrictContractModel
from src.first_stage.source_obligations import normalized_text
from src.ppt_builder.teaching_units import TeachingUnitPlan
from src.ppt_builder.visual_storyboard import teaching_plan_digest
from src.validation.source_grounding_gate import SourceGroundingReport

FactKind = Literal["action", "condition", "alternative_trigger", "prerequisite", "scope", "numerical_limit",
                   "unit", "comparator", "monitoring", "failure_response", "actor", "record", "prohibition",
                   "exception", "source_asset", "source_clause"]
RelationKind = Literal["next_step", "triggers_response", "applies_when", "verification", "depends_on", "handoff",
                       "same_scope"]
Digest = Field(pattern=r"^[a-f0-9]{64}$")
KINDS = {"response": "failure_response", "criterion": "numerical_limit", "quantity": "numerical_limit",
         "role": "actor", "technical_row": "scope", "reference": "source_clause"}


def digest(value) -> str:
    if isinstance(value, StrictContractModel):
        value = value.model_dump(mode="json")
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


class Witness(StrictContractModel):
    requirement_id: str
    evidence_id: str
    facet_ids: tuple[str, ...] = Field(min_length=1)
    citation: SourceCitation
    field: Literal["original_statement", "label", "verbatim_limits", "exceptions"]
    field_index: int | None = None
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    source_text: str = Field(min_length=1)
    grounded_spans: tuple[str, ...] = Field(min_length=1)
    certificate: str = Digest


class OperationalFact(StrictContractModel):
    fact_id: str
    kind: FactKind
    text: str = Field(min_length=1)
    evidence: Witness
    block_ids: tuple[str, ...] = Field(min_length=1)


class OperationalRelation(StrictContractModel):
    edge_id: str
    kind: RelationKind
    from_block_id: str
    to_block_id: str
    connective: Literal["single", "any", "all"] = "single"
    evidence: tuple[Witness, ...] = Field(min_length=1)
    certificate: str = Digest


class SourceBlock(StrictContractModel):
    block_id: str
    label: str
    kind: FactKind
    evidence: Witness


class ChartPoint(StrictContractModel):
    category_block_id: str
    value_fact_id: str


class SourceDataset(StrictContractModel):
    dataset_id: str
    kind: Literal["comparison", "time_series", "part_of_whole"]
    points: tuple[ChartPoint, ...] = Field(min_length=2)
    scope_fact_id: str
    unit_fact_id: str
    denominator_fact_id: str | None = None


class SourceZoom(StrictContractModel):
    asset_id: str
    source_fact_id: str
    original_sha256: str = Digest
    excerpt_sha256: str = Digest
    region: tuple[float, float, float, float]


class OperationalFactGraph(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    case_id: str
    sop_id: str
    source_sha256: str = Digest
    teaching_sha256: str = Digest
    grounding_sha256: str = Digest
    title: str
    learning_objective_id: str
    learning_objective: str
    placement: Literal["main", "supporting"] = "main"
    blocks: tuple[SourceBlock, ...] = Field(min_length=1)
    facts: tuple[OperationalFact, ...] = Field(min_length=1)
    relations: tuple[OperationalRelation, ...] = ()
    datasets: tuple[SourceDataset, ...] = ()
    source_zooms: tuple[SourceZoom, ...] = ()


@dataclass(frozen=True)
class SourceSlice:
    requirement_id: str
    # Each marker starts an exact contiguous segment. Markers and labels are trusted pilot inputs.
    segments: tuple[tuple[str, FactKind, str], ...]


@dataclass(frozen=True)
class RelationSlice:
    origin: int
    target: int
    kind: RelationKind
    connective: Literal["single", "any", "all"] = "single"


def build_operational_fact_graph(
    plan: TeachingUnitPlan, grounding: SourceGroundingReport, *, case_id: str, title: str,
    objective: str, slices: tuple[SourceSlice, ...], relations: tuple[RelationSlice, ...] = (),
) -> OperationalFactGraph:
    """Bind checked-in selections to exact, already verified source and protected-facet spans."""
    if (grounding.sop_id != plan.sop_id or not grounding.strict_mode or not grounding.passed
            or grounding.status != "PASS" or plan.watermark):
        raise ValueError("Phase 10G0 requires a strict approved-source teaching plan.")
    choices = {item.requirement_id: (u, item) for u in plan.units for item in u.evidence if item.requirement_id}
    claims = {c.requirement_id: c for c in grounding.claim_evidence if c.status == "verified"}
    blocks, facts = [], []
    for selection in slices:
        unit, item = choices[selection.requirement_id]
        claim = claims[selection.requirement_id]
        statement = item.original_statement
        if (claim.source != item.citation or normalized_text(claim.action_or_condition) != normalized_text(statement)
                or item.source_spans != tuple(claim.source_spans)):
            raise ValueError(f"Grounding and teaching certificates disagree for {selection.requirement_id}.")
        facets = tuple(f for f in unit.protected_facets if f.evidence_id == item.evidence_id)

        def witness(field, index, start, end, ids):
            content = getattr(item, field)
            span = (content if index is None else content[index])[start:end]
            payload = {"requirement_id": selection.requirement_id, "evidence_id": item.evidence_id,
                       "facet_ids": ids, "citation": item.citation.model_dump(mode="json"), "field": field,
                       "field_index": index, "start": start, "end": end, "source_text": span,
                       "grounded_spans": claim.source_spans}
            return Witness(**payload, certificate=digest([plan.source_sha256, claim.model_dump(mode="json"), payload]))

        positions = [statement.index(mark) for mark, _, _ in selection.segments] + [len(statement)]
        if positions[0] != 0 or positions != sorted(set(positions)):
            raise ValueError("Selected clauses must partition the exact source statement in order.")
        selected = []
        for i, (_, kind, label) in enumerate(selection.segments):
            start, end = positions[i:i + 2]
            covering = tuple(f.facet_id for f in facets if f.field == "original_statement"
                             and f.start < end and f.end > start)
            reference = witness("original_statement", None, start, end, covering)
            block = SourceBlock(block_id=f"B{len(blocks) + 1:02}", label=label, kind=kind, evidence=reference)
            blocks.append(block)
            selected.append(block)
            facts.append(OperationalFact(fact_id=f"F{len(facts) + 1:03}", kind=kind,
                                        text=reference.source_text, evidence=reference, block_ids=(block.block_id,)))

        for facet in facets:
            reference = witness(facet.field, facet.field_index, facet.start, facet.end, (facet.facet_id,))
            if facet.source_text != reference.source_text:
                raise ValueError("A protected facet differs from the verified field span.")
            if facet.field == "original_statement":
                hosting = tuple(block.block_id for block in selected if
                                block.evidence.start < facet.end and block.evidence.end > facet.start)
            elif facet.field == "label":
                hosting = tuple(block.block_id for block in selected if block.label == facet.source_text)
            else:
                hosting = tuple(block.block_id for block in selected if facet.source_text in block.evidence.source_text)
            if not hosting:
                raise ValueError(f"Selected slice does not visibly cover {facet.facet_id}.")
            fact_kinds = [(KINDS.get(facet.kind, facet.kind), facet.source_text)]
            if facet.kind == "quantity":
                fact_kinds.extend((kind, lexeme) for kind, lexeme in (("unit", facet.unit), ("comparator", facet.comparator))
                                  if lexeme and lexeme in facet.source_text)
            for kind, text in fact_kinds:
                facts.append(OperationalFact(fact_id=f"F{len(facts) + 1:03}", kind=kind, text=text,
                                            evidence=reference, block_ids=hosting))
    edges = []
    for i, link in enumerate(relations, 1):
        origin, target = blocks[link.origin], blocks[link.target]
        w = (origin.evidence, target.evidence)
        if w[0].requirement_id != w[1].requirement_id or w[0].start >= w[1].start:
            raise ValueError("The pilot only certifies explicitly ordered relationships inside a single source clause.")
        if link.kind not in {"next_step", "triggers_response"} or w[0].end != w[1].start:
            raise ValueError("The selected source does not prove this direct relationship.")
        if link.kind == "next_step" and (origin.kind, target.kind) != ("action", "action"):
            raise ValueError("Ordered procedure endpoints must be adjacent source actions.")
        if link.kind == "triggers_response" and (origin.kind not in {"condition", "alternative_trigger"}
                                                   or target.kind != "failure_response"
                                                   or not w[0].source_text.casefold().startswith(("if ", "when "))):
            raise ValueError("A trigger must bind its complete condition and source response.")
        connective = "or" if link.connective == "any" else "and"
        if link.connective != "single" and (origin.kind != "alternative_trigger" or not
                re.search(rf"\b{connective}\b", origin.evidence.source_text, re.I)):
            raise ValueError("The connective is absent from the selected source clause.")
        binding = [link.kind, link.connective, origin.block_id, target.block_id, *(e.certificate for e in w)]
        edges.append(OperationalRelation(edge_id=f"E{i:02}", kind=link.kind, from_block_id=origin.block_id,
                                         to_block_id=target.block_id, connective=link.connective,
                                         evidence=w, certificate=digest(binding)))
    return OperationalFactGraph(case_id=case_id, sop_id=plan.sop_id, source_sha256=plan.source_sha256,
                                teaching_sha256=teaching_plan_digest(plan), grounding_sha256=digest(grounding),
                                title=title, learning_objective_id=f"{case_id}-objective", learning_objective=objective,
                                blocks=tuple(blocks), facts=tuple(facts), relations=tuple(edges))
