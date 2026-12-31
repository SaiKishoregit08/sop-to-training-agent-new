"""Validate proposed design choices against independently supplied source certificates."""

from collections import Counter
from decimal import Decimal, InvalidOperation
import re
from typing import Literal

from pydantic import Field

from src.core.schemas import StrictContractModel
from src.ppt_builder.operational_fact_graph import OperationalFactGraph, digest
from src.ppt_builder.visual_storyboard import parse_table_fields

DesignType = Literal["process", "conditional_response", "swimlane", "checklist", "parameter_hero",
                     "comparison_matrix", "timeline", "document_zoom", "bar", "line", "pie", "donut", "source_prose"]
CATALOG = {
    "process": "Complete verified ordered steps with connected endpoints.",
    "conditional_response": "One exact trigger group and its documented response, preserving AND or OR.",
    "swimlane": "Verified handoff between visibly identified source actors.",
    "checklist": "Independently checkable source obligations, without inferred order.",
    "parameter_hero": "Highlight a certified quantity while keeping the full scope and alternatives visible.",
    "comparison_matrix": "Parallel exact source rows or an explicit condition/response or rule/exception pairing.",
    "timeline": "Ordered source timing checkpoints with matching clock and duration.",
    "document_zoom": "Checksum-certified source excerpt with its intact scope, title and citation.",
    "bar": "Comparable numeric points with a shared source scope and unit.",
    "line": "Verified ordered numeric observations with a common measure.",
    "pie": "Verified pieces of one sourced whole, with an exact denominator.",
    "donut": "Verified pieces of one sourced whole, with an exact denominator.",
    "source_prose": "Keep the complete exact source wording in editable text.",
}


class AIVisualIntentProposal(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    case_id: str
    learning_objective_id: str
    visual_type: DesignType
    fact_ids: tuple[str, ...] = Field(min_length=1, max_length=200)
    edge_ids: tuple[str, ...] = ()
    emphasis_fact_ids: tuple[str, ...] = ()
    dataset_id: str | None = None
    source_asset_id: str | None = None
    placement: Literal["main", "supporting"]
    fallback: Literal["source_prose"] = "source_prose"
    design_rationale: str = Field(min_length=1, max_length=220)


class VisualIntentValidation(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    case_id: str
    status: Literal["verified", "rejected"]
    evidence_sha256: str
    proposal_sha256: str
    findings: tuple[str, ...]


def chart_values(graph: OperationalFactGraph, proposal: AIVisualIntentProposal):
    """Resolve the chart solely from a trusted dataset and exact source-number facts."""
    dataset = next((x for x in graph.datasets if x.dataset_id == proposal.dataset_id), None)
    if dataset is None:
        raise ValueError("unverified_chart_dataset")
    required_kind = {"pie": "part_of_whole", "donut": "part_of_whole", "bar": "comparison",
                     "line": "time_series"}[proposal.visual_type]
    if dataset.kind != required_kind:
        raise ValueError("incompatible_chart_dataset")
    facts = {f.fact_id: f for f in graph.facts}
    blocks = {b.block_id: b for b in graph.blocks}

    def value(fact_id):
        fact = facts[fact_id]
        if fact.kind != "numerical_limit" or not re.fullmatch(r"[-+]?[0-9]+(?:\.[0-9]+)?", fact.text):
            raise ValueError("ambiguous_chart_value")
        return Decimal(fact.text)

    if (facts[dataset.unit_fact_id].kind != "unit" or facts[dataset.scope_fact_id].kind != "scope"
            or len({point.category_block_id for point in dataset.points}) != len(dataset.points)
            or len({point.value_fact_id for point in dataset.points}) != len(dataset.points)):
        raise ValueError("invalid_chart_series")
    labels = tuple(blocks[point.category_block_id].label for point in dataset.points)
    values = tuple(value(point.value_fact_id) for point in dataset.points)
    if required_kind == "part_of_whole":
        if (not dataset.denominator_fact_id or min(values) < 0
                or sum(values) <= 0 or sum(values) != value(dataset.denominator_fact_id)):
            raise ValueError("wrong_chart_denominator")
    return labels, values, facts[dataset.unit_fact_id].text


def validate_visual_intent(graph: OperationalFactGraph, proposal: AIVisualIntentProposal, *,
                           trusted: OperationalFactGraph) -> VisualIntentValidation:
    """Prove coverage independently of layout selection and of the legacy v1 storyboards."""
    findings = []
    if graph != trusted:
        findings.append("altered_semantic_evidence")
    if (proposal.case_id, proposal.learning_objective_id, proposal.placement) != (
            trusted.case_id, trusted.learning_objective_id, trusted.placement):
        findings.append("wrong_objective_or_placement")
    facts = {f.fact_id: f for f in trusted.facts}
    edges = {e.edge_id: e for e in trusted.relations}
    fact_counts, edge_counts = Counter(proposal.fact_ids), Counter(proposal.edge_ids)
    if any(n > 1 for n in (*fact_counts.values(), *edge_counts.values())):
        findings.append("duplicate_component")
    if set(fact_counts) - facts.keys() or set(edge_counts) - edges.keys():
        findings.append("invalid_source_id")
    if facts.keys() - set(fact_counts):
        findings.append("missing_required_fact")
    if edges.keys() - set(edge_counts):
        findings.append("missing_verified_relationship")
    kind = proposal.visual_type
    relation_kinds = tuple(edge.kind for edge in trusted.relations)
    block_kinds = {b.kind for b in trusted.blocks}
    emphases = proposal.emphasis_fact_ids
    if len(set(emphases)) != len(emphases) or any(f not in facts for f in emphases):
        findings.append("invalid_emphasis")
    if kind == "parameter_hero":
        if (len(trusted.blocks) > 2 or len(emphases) != 1 or any(
                f not in facts or facts[f].kind != "numerical_limit" or len(facts[f].block_ids) != 1
                or not re.search(r"[0-9]", facts[f].text) for f in emphases)
                or any(e.kind == "triggers_response" for e in trusted.relations)):
            findings.append("unsupported_parameter_scope")
    elif emphases:
        findings.append("unsupported_emphasis")
    if kind == "conditional_response" and relation_kinds != ("triggers_response",):
        findings.append("unsupported_branch")
    if kind == "process" and (len(relation_kinds) != len(trusted.blocks) - 1 or not relation_kinds
                               or set(relation_kinds) != {"next_step"}):
        findings.append("unsupported_chronology")
    if kind == "swimlane":
        actors = {block.block_id: {f.text for f in facts.values()
                                   if f.kind == "actor" and block.block_id in f.block_ids} for block in trusted.blocks}
        handoffs = [edge for edge in trusted.relations if edge.kind == "handoff"]
        if not handoffs or any(not actors.get(edge.from_block_id) or not actors.get(edge.to_block_id)
                              or actors[edge.from_block_id] == actors[edge.to_block_id] for edge in handoffs):
            findings.append("unverified_handoff")
    if kind == "timeline" and (not relation_kinds or set(relation_kinds) != {"next_step"}
                                or not any(f.kind == "unit" and f.text in {"seconds", "minutes", "hours", "days",
                                                                         "minute", "second"} for f in facts.values())):
        findings.append("unverified_timeline")
    if kind == "checklist" and (relation_kinds or len(trusted.blocks) < 2 or
                                not block_kinds & {"action", "verification", "record", "prerequisite"}):
        findings.append("unsupported_checklist")
    if kind == "comparison_matrix" and not (
            all(parse_table_fields(b.evidence.source_text) for b in trusted.blocks)
            or relation_kinds == ("triggers_response",) or
            len(trusted.blocks) == 2 and "exception" in block_kinds):
        findings.append("unsupported_comparison")
    if kind in {"bar", "line", "pie", "donut"}:
        try:
            chart_values(trusted, proposal)
        except (ValueError, KeyError, InvalidOperation) as exc:
            findings.append(str(exc) if isinstance(exc, ValueError) else "invalid_chart_series")
    elif proposal.dataset_id is not None:
        findings.append("unexpected_chart_dataset")
    if kind == "document_zoom":
        asset = next((asset for asset in trusted.source_zooms if asset.asset_id == proposal.source_asset_id), None)
        if not asset or asset.source_fact_id not in facts or facts[asset.source_fact_id].kind != "source_asset":
            findings.append("misbound_source_image")
    elif proposal.source_asset_id is not None:
        findings.append("unexpected_source_image")
    return VisualIntentValidation(case_id=trusted.case_id, status="rejected" if findings else "verified",
                                  evidence_sha256=digest(trusted), proposal_sha256=digest(proposal),
                                  findings=tuple(dict.fromkeys(findings)))
