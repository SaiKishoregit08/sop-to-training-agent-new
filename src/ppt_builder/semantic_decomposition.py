"""Source-bound semantic-decomposition sidecar for the isolated Phase 10G0.1 pilot."""

from dataclasses import dataclass
import re
from typing import Literal

from pydantic import Field

from src.core.schemas import SourceCitation, StrictContractModel
from src.first_stage.source_obligations import normalized_text
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.teaching_units import ProtectedFacet, TeachingUnitPlan
from src.validation.source_grounding_gate import SourceGroundingReport

UnitKind = Literal["action", "condition", "response", "exception", "prerequisite", "scope", "limit", "monitoring",
                   "record", "role", "prohibition", "source"]
RelationKind = Literal["mandated_sequence", "source_listed_order", "prerequisite", "triggers_response",
                       "independent", "unverified"]
Design = Literal["steps", "decision", "escalation", "parameter", "checklist", "responsibility",
                 "exception_comparison", "table", "form_walkthrough", "bar", "line", "pie", "source_prose"]


class CertifiedStatement(StrictContractModel):
    source_id: str
    requirement_id: str
    citation: SourceCitation
    original_statement: str
    source_spans: tuple[str, ...] = Field(min_length=1)
    label: str
    verbatim_limits: tuple[str, ...]
    exceptions: tuple[str, ...]
    protected_facets: tuple[ProtectedFacet, ...] = Field(min_length=1)
    certificate: str


class SemanticInput(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    case_id: str
    sop_id: str
    title: str
    source_sha256: str
    statements: tuple[CertifiedStatement, ...] = Field(min_length=1)


class UnitSuggestion(StrictContractModel):
    source_id: str
    anchor: str = Field(min_length=1, max_length=100)
    kind: UnitKind


class RelationSuggestion(StrictContractModel):
    from_unit: int = Field(ge=1)
    to_unit: int = Field(ge=1)
    kind: RelationKind
    witness: str = Field(min_length=1, max_length=180)


class EmphasisSuggestion(StrictContractModel):
    source_id: str
    quote: str = Field(min_length=1, max_length=160)


class SemanticProposal(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    case_id: str
    units: tuple[UnitSuggestion, ...] = Field(min_length=1, max_length=16)
    relations: tuple[RelationSuggestion, ...] = Field(default=(), max_length=20)
    emphasis: EmphasisSuggestion | None = None
    visual_type: Design
    design_reason: str = Field(min_length=1, max_length=180)


class Atom(StrictContractModel):
    unit_id: str
    source_id: str
    requirement_id: str
    citation: SourceCitation
    start: int
    end: int
    text: str
    kind: UnitKind
    protected_facet_ids: tuple[str, ...]
    certificate: str


class Relation(StrictContractModel):
    from_unit: str
    to_unit: str
    kind: RelationKind
    source_id: str
    citation: SourceCitation
    witnesses: tuple[str, str]
    certificate: str


class Decomposition(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    case_id: str
    source_binding: str
    atoms: tuple[Atom, ...]
    relationships: tuple[Relation, ...]
    origin: Literal["verified_prompt_proposal", "verified_local_analysis", "exact_source_fallback"]


class SemanticValidation(StrictContractModel):
    status: Literal["verified", "held"]
    issues: tuple[str, ...]
    proposal_sha256: str | None = None
    verified: Decomposition | None = None


def certify_inputs(plan: TeachingUnitPlan, grounding: SourceGroundingReport, *, case_id: str,
                   title: str, requirement_ids: tuple[str, ...]) -> SemanticInput:
    if (plan.watermark or not grounding.strict_mode or not grounding.passed or
            grounding.status != "PASS" or grounding.sop_id != plan.sop_id):
        raise ValueError("Semantic evaluation requires the approved strict source certificate.")
    records = {e.requirement_id: (u, e) for u in plan.units for e in u.evidence if e.requirement_id}
    claims = {c.requirement_id: c for c in grounding.claim_evidence if c.status == "verified"}
    statements = []
    for index, key in enumerate(requirement_ids, 1):
        unit, evidence = records[key]
        claim = claims[key]
        if (evidence.citation != claim.source or tuple(claim.source_spans) != evidence.source_spans or
                normalized_text(evidence.original_statement) != normalized_text(claim.action_or_condition)):
            raise ValueError(f"Source certificate mismatch for {case_id}/{key}.")
        facets = tuple(f for f in unit.protected_facets if f.evidence_id == evidence.evidence_id)
        for f in facets:
            field = getattr(evidence, f.field)
            if f.field_index is not None:
                field = field[f.field_index]
            if field[f.start:f.end] != f.source_text:
                raise ValueError(f"A protected span differs from its source for {case_id}/{key}.")
        statements.append(CertifiedStatement(
            source_id=f"S{index:02}", requirement_id=key, citation=evidence.citation,
            original_statement=evidence.original_statement, source_spans=evidence.source_spans, label=evidence.label,
            verbatim_limits=evidence.verbatim_limits, exceptions=evidence.exceptions, protected_facets=facets,
            certificate=digest([plan.source_sha256, claim.model_dump(mode="json"),
                                [f.model_dump(mode="json") for f in facets]])))
    return SemanticInput(case_id=case_id, sop_id=plan.sop_id, title=title, source_sha256=plan.source_sha256,
                         statements=tuple(statements))


_VERB = (
    r"abort|retain|notify|halt|contain|move|affix|log|quarantine|open|roll|close|wait|verify|transfer|complete|"
    r"remove|perform|reinstall|download|review|record|document|check|confirm|reconcile|obtain|secure|initiate|"
    r"sign|sign off|archive|update|inspect|ensure|store|place|return|clean|record|enter"
)
_ACTION = re.compile(rf"(?:,|;|\band)\s+(?:(?:and|then)\s+)?(?=(?:immediately\s+)?(?:{_VERB})\b)", re.I)
_SENTENCE = re.compile(r"[.!?;]\s+(?=[A-Z]|however\b)")
_CONDITION = re.compile(r"^(?:If|When|Unless)\b", re.I)
_TECHNICAL = re.compile(r"(?:^|;\s*)(?=(?:Control Parameter|Applicable Material / Zone|Mandatory Quantitative Limit|"
                        r"Monitoring Method|Maintenance / Inspection Parameter|Required Frequency|"
                        r"Permitted Grace Window / Acceptance Limit|Escalation Trigger):)")
_PASSIVE_BOUND = re.compile(r"\bmust be moved\b", re.I)
_NEGATIVE = re.compile(r"\b(?:never|prohibited|do not|shall not|strictly one)\b", re.I)


@dataclass(frozen=True)
class Boundary:
    start: int
    end: int
    kind: UnitKind
    triggered_by: int | None = None


def _classify(text: str) -> UnitKind:
    lowered = text.strip().casefold()
    if lowered.startswith(("however", "provided")):
        return "prerequisite"
    if "is exempt" in lowered or "permitted only" in lowered:
        return "exception"
    if _NEGATIVE.search(text):
        return "prohibition"
    if re.match(r"^(manual lifting|applicable material / zone)", lowered):
        return "scope"
    if lowered.startswith(("mandatory quantitative limit:", "required frequency:", "permitted grace window")):
        return "limit"
    if lowered.startswith("monitoring method:"):
        return "monitoring"
    if re.match(r"^(record|log|document|archive|sign off)\b", lowered):
        return "record"
    if re.match(rf"^(?:{_VERB}|count)\b", lowered) or re.match(r"^on the clean side,\s+open\b", lowered):
        return "action"
    return "source"


def _outside_groups(text: str, offset: int) -> bool:
    prefix = text[:offset]
    return prefix.count("(") == prefix.count(")") and prefix.count('"') % 2 == 0


def trusted_boundaries(source: CertifiedStatement) -> tuple[Boundary, ...]:
    """Certify boundaries independently by lexical scope. Unclear spans stay intact."""
    text = source.original_statement
    if len(_TECHNICAL.findall(text)) > 1:
        starts = [m.end() for m in _TECHNICAL.finditer(text)] + [len(text)]
        return tuple(Boundary(a, b, _classify(text[a:b])) for a, b in zip(starts, starts[1:]))
    sentence_starts = [0, *(m.end() for m in _SENTENCE.finditer(text) if _outside_groups(text, m.start())), len(text)]
    result = []
    for start, end in zip(sentence_starts, sentence_starts[1:]):
        sentence = text[start:end]
        starts = [start]
        trigger = None
        role = _classify(sentence)
        actions = [start + m.end() for m in _ACTION.finditer(sentence) if _outside_groups(sentence, m.start())]
        if _CONDITION.match(sentence) and actions:
            trigger, role = start, "condition"
            starts.extend(actions)
        elif re.search(r"\bexceeding\b", sentence, re.I) and (match := _PASSIVE_BOUND.search(sentence)):
            trigger, role = start, "condition"
            starts.append(start + match.start())
        elif role in {"action", "record"}:
            # Keep coordinated verbs sharing one object intact, and split only separate imperative clauses.
            for pos in actions:
                prefix = text[start:pos].strip()
                if re.fullmatch(r"(?:immediately\s+)?[A-Za-z]+\s+and", prefix, re.I) or re.fullmatch(
                        r"(?:on|at|in|for)\s+[^,]+,", prefix, re.I):
                    continue
                starts.append(pos)
        starts.append(end)
        for n, (a, b) in enumerate(zip(starts, starts[1:])):
            kind = role if n == 0 else "response" if trigger is not None else _classify(text[a:b])
            result.append(Boundary(a, b, kind, trigger if n else None))
    return tuple(result)


def _attached_facets(source: CertifiedStatement, start: int, end: int) -> tuple[str, ...]:
    text = source.original_statement[start:end]
    ids = []
    for facet in source.protected_facets:
        if facet.field == "original_statement":
            bound = facet.start < end and facet.end > start
        elif facet.field == "label":
            bound = start == 0 and facet.source_text in source.label
        else:
            bound = normalized_text(facet.source_text) in normalized_text(text)
        if bound:
            ids.append(facet.facet_id)
    return tuple(ids)


def verified_decomposition(inputs: SemanticInput, *, exact=False,
                           origin="verified_local_analysis") -> Decomposition:
    """Produce only source text and evidence attached independently of the model."""
    atoms, relations = [], []
    for src in inputs.statements:
        positions = (Boundary(0, len(src.original_statement), "source"),) if exact else trusted_boundaries(src)
        by_start = {}
        previous = None
        for edge in positions:
            text = src.original_statement[edge.start:edge.end]
            atom = Atom(unit_id=f"U{len(atoms)+1:02}", source_id=src.source_id, requirement_id=src.requirement_id,
                        citation=src.citation, start=edge.start, end=edge.end, text=text, kind=edge.kind,
                        protected_facet_ids=_attached_facets(src, edge.start, edge.end),
                        certificate=digest([src.certificate, edge.start, edge.end, text, edge.kind]))
            atoms.append(atom)
            by_start[edge.start] = atom
            relation = None
            if edge.triggered_by is not None:
                relation = (by_start[edge.triggered_by], "triggers_response")
            elif previous and previous.kind in {"action", "record"} and atom.kind in {"action", "record"}:
                explicit = re.search(r"\bthen\s*$", previous.text, re.I)
                relation = (previous, "mandated_sequence" if explicit else "source_listed_order")
            if relation:
                first, kind = relation
                relations.append(Relation(from_unit=first.unit_id, to_unit=atom.unit_id, kind=kind, source_id=src.source_id,
                                          citation=src.citation, witnesses=(first.text, atom.text),
                                          certificate=digest([first.certificate, atom.certificate, kind])))
            previous = atom
    return Decomposition(case_id=inputs.case_id, source_binding=digest(inputs), atoms=tuple(atoms),
                         relationships=tuple(relations), origin="exact_source_fallback" if exact else origin)


def coverage_issues(inputs: SemanticInput, graph: Decomposition) -> tuple[str, ...]:
    """Rebuild the exact source projection and check scope, text, witnesses and connectors."""
    expected = verified_decomposition(inputs, exact=graph.origin == "exact_source_fallback", origin=graph.origin)
    issues = []
    if graph.source_binding != digest(inputs) or graph.case_id != inputs.case_id:
        issues.append("source_certificate_mismatch")
    if graph.atoms != expected.atoms:
        issues.append("altered_atomic_meaning_or_witness")
    if graph.relationships != expected.relationships:
        issues.append("unsupported_or_changed_relationship")
    for source in inputs.statements:
        parts = [atom for atom in graph.atoms if atom.source_id == source.source_id]
        if "".join(atom.text for atom in parts) != source.original_statement:
            issues.append(f"lost_or_reordered_statement:{source.source_id}")
        wanted = {f.facet_id for f in source.protected_facets}
        if wanted - {f for atom in parts for f in atom.protected_facet_ids}:
            issues.append(f"missing_protected_facet:{source.source_id}")
        extras = (*source.verbatim_limits, *source.exceptions)
        if any(normalized_text(item) not in normalized_text(source.original_statement) for item in extras):
            issues.append(f"detached_protected_source_field:{source.source_id}")
    return tuple(issues)


def validate_semantics(inputs: SemanticInput, proposal: SemanticProposal) -> SemanticValidation:
    """A model may identify atomic spans, but only exact source text is materialized."""
    trusted = verified_decomposition(inputs, origin="verified_prompt_proposal")
    issues = list(coverage_issues(inputs, trusted))
    if proposal.case_id != inputs.case_id:
        issues.append("wrong_case")
    locations = []
    for item in proposal.units:
        # Documentary quotation matching is exact apart from harmless case and outer whitespace.
        anchor = item.anchor.strip().casefold()
        found = [a for a in trusted.atoms if a.source_id == item.source_id and a.text.strip().casefold().startswith(anchor)]
        if len(anchor) < 3 or len(found) != 1:
            issues.append(f"unverified_or_ambiguous_anchor:{item.source_id}")
            locations.append(None)
            continue
        atom = found[0]
        compatible = {atom.kind, "source"}
        if atom.kind == "response":
            compatible.update({"action", "record"})
        if atom.kind in {"record", "action"}:
            compatible.update({"response", "action", "record"})
        if atom.kind == "source" and item.kind in {"scope", "role", "record", "prohibition"}:
            present = {f.kind for s in inputs.statements for f in s.protected_facets
                       if f.facet_id in atom.protected_facet_ids}
            if {"role": "role", "record": "record", "scope": "technical_row", "prohibition": "prohibition"}[item.kind] in present:
                compatible.add(item.kind)
        if item.kind not in compatible:
            issues.append(f"unsupported_semantic_role:{atom.unit_id}:{item.kind}")
        locations.append(atom.unit_id)
    expected = [a.unit_id for a in trusted.atoms]
    if len(locations) != len(set(locations)):
        issues.append("duplicate_or_contradictory_unit")
    if set(expected) - set(locations):
        issues.append("lost_atomic_action_or_clause")
    if [x for x in locations if x is not None] != expected and set(locations) == set(expected):
        issues.append("reversed_source_sequence")
    edges = {(e.from_unit, e.to_unit, e.kind): e for e in trusted.relationships}
    seen = set()
    for item in proposal.relations:
        if max(item.from_unit, item.to_unit) > len(locations):
            issues.append("unknown_relationship_endpoint")
            continue
        key = (locations[item.from_unit-1], locations[item.to_unit-1], item.kind)
        if key in seen:
            issues.append("duplicate_relationship")
        seen.add(key)
        if key not in edges:
            issues.append(f"unsupported_relationship:{item.kind}")
        elif not any(normalized_text(item.witness) in normalized_text(witness) for witness in edges[key].witnesses):
            issues.append("missing_relationship_witness")
    return SemanticValidation(status="held" if issues else "verified", issues=tuple(dict.fromkeys(issues)),
                              proposal_sha256=digest(proposal), verified=None if issues else trusted)
