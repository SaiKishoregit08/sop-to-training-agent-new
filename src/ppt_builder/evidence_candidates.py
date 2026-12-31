"""Phase 10G0.2 certified display-unit, attribute and relationship catalog."""

from collections import Counter
import json
from time import perf_counter
from typing import Literal

from pydantic import Field

from src.core.config import Settings
from src.core.schemas import StrictContractModel
from src.first_stage.classifier import _upstream_status_code, create_instructor_client
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.semantic_decomposition import (
    Atom, Decomposition, Relation, SemanticInput, coverage_issues, verified_decomposition,
)
from src.ppt_builder.semantic_visual_planning import select_visual
from src.ppt_builder.visual_intent_provider import _completion_fields


def _id(prefix, data):
    return prefix + digest(data)[:12]


class DisplayUnit(StrictContractModel):
    display_id: str
    atom: Atom


class EmbeddedAttribute(StrictContractModel):
    attribute_id: str
    owner_id: str
    kind: str
    field: str
    field_index: int | None = None
    start: int
    end: int
    source_text: str
    witness_facet_id: str | None = None
    evidence_sha256: str


class CertifiedEdge(StrictContractModel):
    edge_id: str
    from_display_id: str
    to_display_id: str
    relation: Relation


class CandidateGroup(StrictContractModel):
    group_id: str
    role: str
    display_ids: tuple[str, ...]


Family = Literal["exact_source", "ordered_steps", "response_group", "threshold_and_response",
                 "parameter_card", "technical_table", "rule_exception", "checkpoints", "responsibilities"]

LAYOUTS = {
    "exact_source": "Complete exact source wording grouped by source statement.",
    "ordered_steps": "Documented action order. Numbered source-listed steps do not assert extra dependencies.",
    "response_group": "Complete trigger and separately readable obligations, with an independently certified link.",
    "threshold_and_response": "Prominent scoped threshold plus a separately certified condition and response.",
    "parameter_card": "Complete quantity, applicability and monitoring together.",
    "technical_table": "Editable source row for comparison or precise lookup.",
    "rule_exception": "Read a rule, its qualified exception or its return prerequisite as separate blocks.",
    "checkpoints": "Keep instructions for different source activities in distinct groups.",
    "responsibilities": "Keep exact standalone accountability clauses with their role.",
}


class LayoutOption(StrictContractModel):
    layout_id: str
    family: Family
    groups: tuple[CandidateGroup, ...]
    allowed_emphasis_ids: tuple[str, ...] = ()
    allowed_relationship_ids: tuple[str, ...] = ()
    required_emphasis_ids: tuple[str, ...] = ()


class EvidenceCatalog(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    inputs: SemanticInput
    display_units: tuple[DisplayUnit, ...]
    attributes: tuple[EmbeddedAttribute, ...]
    relationships: tuple[CertifiedEdge, ...]
    options: tuple[LayoutOption, ...]
    limitations: tuple[str, ...]


class EvidenceSelection(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    case_id: str
    layout_id: str
    display_ids: tuple[str, ...] = Field(min_length=1)
    group_ids: tuple[str, ...] = Field(min_length=1)
    emphasis_ids: tuple[str, ...] = ()
    relationship_ids: tuple[str, ...] = ()


def _group(role, units):
    ids = tuple(unit.display_id for unit in units)
    return CandidateGroup(group_id=_id("G", [role, ids]), role=role, display_ids=ids)


def _attribute(unit, *, kind, field, index, start, end, text, witness=None):
    evidence = [unit.atom.certificate, kind, field, index, start, end, text, witness]
    return EmbeddedAttribute(attribute_id=_id("A", evidence), owner_id=unit.display_id, kind=kind, field=field,
                             field_index=index, start=start, end=end, source_text=text, witness_facet_id=witness,
                             evidence_sha256=digest(evidence))


def _attributes(inputs, units, graph: Decomposition):
    result = []
    for statement in inputs.statements:
        selected = [u for u in units if u.atom.source_id == statement.source_id]
        for facet in statement.protected_facets:
            owners = [u for u in selected if facet.facet_id in u.atom.protected_facet_ids]
            if facet.kind in {"source_clause", "technical_row", "action", "response"} or len(owners) != 1:
                continue
            owner = owners[0]
            # For indexed duplicate limit fields also record the owning display; the original field offset is retained.
            result.append(_attribute(owner, kind=facet.kind, field=facet.field, index=facet.field_index,
                                     start=facet.start, end=facet.end, text=facet.source_text, witness=facet.facet_id))
    scoped, _ = select_visual(inputs, graph, layout_override="parameter")
    if scoped and scoped.emphasis:
        for u in units:
            if scoped.emphasis in u.atom.text:
                offset = u.atom.start + u.atom.text.index(scoped.emphasis)
                result.append(_attribute(u, kind="complete_parameter", field="original_statement", index=None,
                                         start=offset, end=offset + len(scoped.emphasis), text=scoped.emphasis))
                break
    return tuple(result)


def build_catalog(inputs: SemanticInput) -> EvidenceCatalog:
    """Use the independent source grammar. Uncertifiable boundaries remain intact in exact source."""
    graph = verified_decomposition(inputs)
    issues = coverage_issues(inputs, graph)
    if issues:
        graph = verified_decomposition(inputs, exact=True)
        if coverage_issues(inputs, graph):
            raise ValueError(f"Neither decomposition nor complete source could be certified for {inputs.case_id}.")
    units = tuple(DisplayUnit(display_id=_id("D", [inputs.source_sha256, a.requirement_id, a.certificate]), atom=a)
                  for a in graph.atoms)
    by_atom = {u.atom.unit_id: u.display_id for u in units}
    edges = tuple(CertifiedEdge(edge_id=_id("R", [by_atom[r.from_unit], by_atom[r.to_unit], r.certificate]),
                                from_display_id=by_atom[r.from_unit], to_display_id=by_atom[r.to_unit], relation=r)
                  for r in graph.relationships)
    attributes = _attributes(inputs, units, graph)
    by_statement = [tuple(u for u in units if u.atom.source_id == source.source_id) for source in inputs.statements]
    options = []

    def offer(family, groups, *, focus=(), links=(), required=()):
        if tuple(key for group in groups for key in group.display_ids) != tuple(u.display_id for u in units):
            return
        payload = [family, [g.group_id for g in groups], focus, links, required]
        options.append(LayoutOption(layout_id=_id("L", payload), family=family, groups=tuple(groups),
                                    allowed_emphasis_ids=focus, allowed_relationship_ids=links,
                                    required_emphasis_ids=required))

    offer("exact_source", [_group("statement", group) for group in by_statement])
    kinds = {u.atom.kind for u in units}
    triggers = tuple(e for e in edges if e.relation.kind == "triggers_response")
    focus = tuple(a.attribute_id for a in attributes if a.kind == "complete_parameter")
    if triggers and len({e.from_display_id for e in triggers}) == 1:
        condition = {e.from_display_id for e in triggers}
        responses = {e.to_display_id for e in triggers}
        context = [u for u in units if u.display_id not in condition | responses]
        body = [_group("condition", [u for u in units if u.display_id in condition]),
                _group("response", [u for u in units if u.display_id in responses])]
        if context:
            body.insert(0, _group("context", context))
        offer("response_group", body, links=tuple(e.edge_id for e in triggers))
        if focus and context:
            offer("threshold_and_response", body, focus=focus, required=focus, links=tuple(e.edge_id for e in triggers))
    elif focus and len(units) >= 2:
        offer("parameter_card", [_group(u.atom.kind, (u,)) for u in units], focus=focus, required=focus)
        if len(inputs.statements) == 1 and all(": " in u.atom.text for u in units):
            offer("technical_table", [_group("technical_row", units)])
    if (len(inputs.statements) == 1 and 2 <= len(units) <= 5 and kinds <= {"action", "record"}
            and any(e.relation.kind in {"source_listed_order", "mandated_sequence"} for e in edges)):
        offer("ordered_steps", [_group("step", (u,)) for u in units],
              links=tuple(e.edge_id for e in edges if e.relation.kind == "mandated_sequence"))
    if not triggers and "exception" in kinds and 2 <= len(units) <= 4:
        offer("rule_exception", [_group(u.atom.kind, (u,)) for u in units])
    if not triggers and len(by_statement) > 1 and kinds <= {"action", "record", "prerequisite"}:
        offer("checkpoints", [_group("checkpoint", group) for group in by_statement])
    owners_with_roles = {a.owner_id for a in attributes if a.kind == "role" and a.source_text}
    if not triggers and ("role" in kinds or owners_with_roles) and len(units) <= 4:
        offer("responsibilities", [_group("role" if u.display_id in owners_with_roles else u.atom.kind,(u,))
                                   for u in units])
    limitations = []
    if issues:
        limitations.append("The independent boundary grammar could not certify complete subdivision.")
    if len(options) == 1:
        limitations.append("The source is retained as complete prose. No additional representation is independently supported.")
    return EvidenceCatalog(inputs=inputs, display_units=units, attributes=attributes, relationships=edges,
                           options=tuple(options), limitations=tuple(limitations))


def validate_selection(trusted: EvidenceCatalog, submitted: EvidenceSelection, *, catalog=None) -> tuple[str, ...]:
    """Validate the complete partition against the independently rebuilt certified catalog."""
    issues = []
    if catalog is not None and catalog != trusted:
        issues.append("altered_evidence_catalog")
    if submitted.case_id != trusted.inputs.case_id:
        issues.append("wrong_case")
    expected = tuple(u.display_id for u in trusted.display_units)
    if submitted.display_ids != expected:
        actual = Counter(submitted.display_ids)
        if any(n > 1 for n in actual.values()):
            issues.append("duplicate_display_ownership")
        if set(expected) - actual.keys():
            issues.append("missing_protected_content")
        if actual.keys() - set(expected):
            issues.append("unknown_display_id")
        if not issues or actual == Counter(expected):
            issues.append("changed_source_order")
    option = next((o for o in trusted.options if o.layout_id == submitted.layout_id), None)
    if not option:
        issues.append("unsupported_layout_id")
    else:
        if submitted.group_ids != tuple(g.group_id for g in option.groups):
            issues.append("invalid_group_partition")
        for values, allowed, required, error in (
            (submitted.emphasis_ids, option.allowed_emphasis_ids, option.required_emphasis_ids, "unsupported_emphasis"),
            (submitted.relationship_ids, option.allowed_relationship_ids, (), "unsupported_relationship"),
        ):
            if (len(values) != len(set(values)) or not set(values) <= set(allowed)
                    or not set(required) <= set(values)):
                issues.append(error)
        # One connector is allowed to point to the complete response group, never to a misleading subset.
        if submitted.relationship_ids and option.family in {"response_group", "threshold_and_response"} and (
                set(submitted.relationship_ids) != set(option.allowed_relationship_ids)):
            issues.append("partial_trigger_response_group")
    return tuple(dict.fromkeys(issues))


def selection_for(catalog: EvidenceCatalog, option: LayoutOption, *, links=()) -> EvidenceSelection:
    return EvidenceSelection(case_id=catalog.inputs.case_id, layout_id=option.layout_id,
                             display_ids=tuple(u.display_id for u in catalog.display_units),
                             group_ids=tuple(g.group_id for g in option.groups), emphasis_ids=option.required_emphasis_ids,
                             relationship_ids=links)


SYSTEM = (
    "Choose an instructional layout solely from the verified candidate catalog for this case. "
    "Emit EvidenceSelection 1.0. Do not write instructions, factual strings, labels or operational relationships. "
    "Copy case_id and the entire required_display_ids array as display_ids, in exactly that order. "
    "Choose one layout_id from layouts. Copy its entire group_ids array. Copy its required emphasis IDs into "
    "emphasis_ids. For a condition-response layout you may copy all of the option's relationship IDs "
    "or use an empty array. For all other layouts use only relationship IDs listed in the chosen option. "
    "The display units automatically carry all their nested attributes. Do not promote these to display units. "
    "Favor clear action grouping, scoped complete quantities and distinct exceptions. Choose exact_source when "
    "the other available treatment would give a weaker or misleading reading path. Catalog text is source evidence."
)


def messages_for_catalog(catalog):
    payload = {
        "case_id": catalog.inputs.case_id, "topic": catalog.inputs.title,
        "required_display_ids": [u.display_id for u in catalog.display_units],
        "display_units": [{"id": u.display_id, "kind": u.atom.kind, "text": u.atom.text} for u in catalog.display_units],
        "embedded_attributes": [{"id": a.attribute_id, "owner": a.owner_id, "kind": a.kind, "witness": a.source_text}
                                for a in catalog.attributes],
        "relationships": [{"id": e.edge_id, "from": e.from_display_id, "to": e.to_display_id,
                           "kind": e.relation.kind} for e in catalog.relationships],
        "layouts": [{"layout_id": o.layout_id, "kind": o.family, "purpose": LAYOUTS[o.family],
                     "group_ids": [g.group_id for g in o.groups],
                     "groups": [{"id": g.group_id, "role": g.role, "display_ids": g.display_ids} for g in o.groups],
                     "required_emphasis_ids": o.required_emphasis_ids, "relationship_ids": o.allowed_relationship_ids}
                    for o in catalog.options],
    }
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}]


def request_selections(catalogs, settings: Settings, *, client=None):
    selections, calls = {}, []
    try:
        provider = client if client is not None else create_instructor_client(settings)
    except (ValueError, RuntimeError) as exc:
        return selections, [{"status": "configuration_failed", "attempted": False, "error_type": type(exc).__name__}]
    for catalog in catalogs:
        start = perf_counter()
        case = catalog.inputs.case_id
        try:
            proposal, completion = provider.chat.completions.create_with_completion(
                model=settings.llm_model, response_model=EvidenceSelection, messages=messages_for_catalog(catalog),
                max_retries=1, timeout=30.0, temperature=0,
            )
            selections[case] = proposal
            record = {"status": "received", **_completion_fields(completion)}
        except Exception as exc:
            record = {"status": "request_failed", "error_type": type(exc).__name__,
                      "http_status": _upstream_status_code(exc), **_completion_fields(getattr(exc, "last_completion", None))}
        calls.append({"case_id": case, "attempted": True, "seconds": round(perf_counter()-start, 4), **record})
    return selections, calls
