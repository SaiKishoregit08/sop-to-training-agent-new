"""Project verified teaching evidence into conservative, renderer-neutral visual semantics."""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from src.core.requirement_text import parse_table_fields
from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder.teaching_units import TeachingEvidence, TeachingLine, TeachingUnit, TeachingUnitPlan
from src.ppt_builder.visual_spec import (
    ComponentKind, LayoutKind, OriginalVisualReference, Placement, RelationshipKind, VisualComponent, VisualCondition,
    VisualEdge, VisualEvidenceRef, VisualField, VisualNode, VisualParameter, VisualSlide, VisualSlideSpec,
    VisualSourceReference,
)

# Match a complete restricted-operation rule. The two subjects and both scopes
# remain distinct. Alternative equipment comes only from the matched source.
_SCOPED_MAXIMUM = re.compile(
    r"(?P<operation>[^.!?]+?) is restricted to a (?P<maximum>maximum of \d+(?:[.,]\d+)? [A-Za-z]+) "
    r"(?P<scope>per [^.!?]+)\. "
    r"(?P<condition>[^.!?]+? (?P<above>exceeding \d+(?:[.,]\d+)? [A-Za-z]+)) must be moved using "
    r"(?P<alternatives>[^.!?]+)\."
)
_ESCALATION = re.compile(
    r"(?P<action>Abort [^,.;!?]+), (?P<warning>retain the \"[^\"\n]+\" tag), and "
    r"(?P<notification>notify [^.;!?]+)\."
)
_VERIFICATION = re.compile(r"\bverif(?:y|ication|ied)\b", re.I)
_HANDOVER = re.compile(r"\bhandover\b", re.I)
_COMPARATORS = {
    "<": "<", "≤": "≤", "<=": "≤", ">": ">", "≥": "≥", ">=": "≥", "±": "±", "+/-": "±",
    "at least": "≥", "minimum of": "≥", "at most": "≤", "maximum of": "≤", "exceeding": ">",
    "over": ">", "under": "<", "greater than": ">", "more than": ">", "less than": "<",
}


class VisualSourceError(ValueError):
    """Teaching or visual evidence is inconsistent with the selected source."""


def visual_id(prefix: str, *parts: str) -> str:
    return prefix + "-" + sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]


def teaching_plan_digest(plan: TeachingUnitPlan) -> str:
    return sha256(plan.model_dump_json().encode("utf-8")).hexdigest()


def visual_source_references(plan: TeachingUnitPlan) -> tuple[VisualSourceReference, ...]:
    return tuple(VisualSourceReference(
        unit_id=unit.unit_id, evidence_id=item.evidence_id, source_kind=item.source_kind,
        citation=item.citation, requirement_id=item.requirement_id, annexure_row=item.annexure_row,
        original_statement=item.original_statement, source_spans=item.source_spans,
        protected_facets=tuple(facet for facet in unit.protected_facets if facet.evidence_id == item.evidence_id),
    ) for unit in plan.units for item in unit.evidence)


def reference_original_visuals(
    plan: TeachingUnitPlan, inventory: SourceVisualInventory | None,
) -> tuple[OriginalVisualReference, ...]:
    if inventory is None:
        return ()
    if (inventory.sop_id, inventory.source_sha256) != (plan.sop_id, plan.source_sha256):
        raise VisualSourceError("Original visual inventory refers to a different SOP or PDF revision.")
    references = []
    sources = visual_source_references(plan)
    for asset in inventory.assets:
        if asset.needs_review or asset.issue or not asset.sha256:
            continue
        linked = []
        for source in sources:
            citation = source.citation
            if not citation.page <= asset.page <= (citation.page_end or citation.page):
                continue
            if (source.annexure_row and source.annexure_row.annexure_id in asset.annexure_ids) or (
                source.requirement_id and source.requirement_id in asset.requirement_ids
            ):
                linked.append(VisualEvidenceRef(
                    unit_id=source.unit_id, evidence_id=source.evidence_id,
                    facet_ids=tuple(facet.facet_id for facet in source.protected_facets),
                ))
        if linked:
            references.append(OriginalVisualReference(
                asset_id=asset.asset_id, source_page=asset.page, source_section=asset.section,
                kind=asset.kind, caption=asset.caption, bbox=asset.bbox, content_sha256=asset.sha256,
                evidence=tuple(linked),
            ))
        elif not plan.outside_scope_requirement_ids:
            # A standalone form can be cited by the record instruction on another page.
            # Local anchors for other original images identify the review context only.
            anchors = [source for source in sources if source.requirement_id and any(
                re.search(rf"(?<![\w-]){re.escape(form)}(?![\w-])", source.original_statement, re.I)
                for form in asset.annexure_ids
            )]
            if not anchors:
                anchors = [source for source in sources if source.requirement_id
                           and source.citation.page <= asset.page <= (source.citation.page_end or source.citation.page)]
            if anchors:
                source = anchors[0]
                references.append(OriginalVisualReference(
                    asset_id=asset.asset_id, source_page=asset.page, source_section=asset.section,
                    kind=asset.kind, caption=asset.caption, bbox=asset.bbox, content_sha256=asset.sha256,
                    evidence=(VisualEvidenceRef(unit_id=source.unit_id, evidence_id=source.evidence_id,
                                               facet_ids=tuple(facet.facet_id for facet in source.protected_facets)),),
                ))
    return tuple(references)


@dataclass(frozen=True)
class UnitSemantics:
    components: tuple[VisualComponent, ...]
    nodes: tuple[VisualNode, ...]
    edges: tuple[VisualEdge, ...]
    layout: LayoutKind

    @property
    def central_component(self) -> VisualComponent:
        return next((item for item in self.components if item.condition and item.condition.kind == "prerequisite"),
                    next((item for item in self.components if item.placement == "main" and
                          item.kind in {"technical_parameter", "decision_condition"}),
                         next((item for item in self.components if item.placement == "main" and
                               item.kind != "process_sequence"), self.components[0])))

    @property
    def central_message(self) -> str:
        component = self.central_component
        if component.kind == "technical_parameter" and component.parameters:
            parameter = component.parameters[0]
            return f"{parameter.display_value} · {parameter.scope}"
        return component.display_label


def _ref(unit: TeachingUnit, evidence: TeachingEvidence, facet_ids: tuple[str, ...]) -> VisualEvidenceRef:
    return VisualEvidenceRef(unit_id=unit.unit_id, evidence_id=evidence.evidence_id, facet_ids=facet_ids)


def _parameters(unit: TeachingUnit, evidence: TeachingEvidence, ref: VisualEvidenceRef, scope: str) -> tuple[VisualParameter, ...]:
    parameters = []
    for facet in unit.protected_facets:
        if (facet.facet_id not in ref.facet_ids or facet.kind != "quantity"
                or facet.field != "original_statement" or not facet.values or not facet.unit):
            continue
        operator = _COMPARATORS.get((facet.comparator or "").casefold())
        if operator is None and len(facet.values) > 1:
            operator = "range"
        unit_name = "minutes" if facet.unit == "minute" and facet.values != ("1",) else facet.unit
        display = f"{'–'.join(facet.values)} {unit_name}"
        if operator and operator != "range":
            display = f"{operator} {display}"
        elif facet.comparator:
            display = facet.source_text
        parameters.append(VisualParameter(
            parameter_id=visual_id("VP", unit.unit_id, facet.facet_id),
            values=facet.values, unit=facet.unit, operator=operator, source_expression=facet.source_text,
            display_value=display, scope=scope,
            evidence=_ref(unit, evidence, (facet.facet_id,)),
        ))
    return tuple(parameters)


def _component(
    ref: VisualEvidenceRef, kind: ComponentKind, label: str, *,
    slot: str = "", fields: tuple[VisualField, ...] = (), parameters: tuple[VisualParameter, ...] = (),
    condition: VisualCondition | None = None, placement: Placement = "main",
) -> VisualComponent:
    return VisualComponent(
        component_id=visual_id("VC", ref.unit_id, ref.evidence_id, kind, slot, *ref.facet_ids),
        kind=kind, display_label=label, placement=placement, evidence=(ref,),
        fields=fields, parameters=parameters, condition=condition,
    )


def _lifting_card(
    unit: TeachingUnit, evidence: TeachingEvidence, line: TeachingLine,
) -> tuple[VisualComponent, VisualComponent, VisualComponent] | None:
    match = _SCOPED_MAXIMUM.fullmatch(evidence.original_statement)
    if not match or line.text != evidence.original_statement:
        return None
    facets = {f.facet_id: f for f in unit.protected_facets if f.facet_id in line.facet_ids}

    def anchor(boundary: str) -> VisualEvidenceRef:
        amount = match[boundary]
        return _ref(unit, evidence, tuple(
            f.facet_id for f in facets.values() if f.kind not in {"criterion", "quantity"} or f.source_text == amount
        ))

    maximum, above = anchor("maximum"), anchor("above")
    scope = f"{match['operation']} · {match['scope']}"
    limits = _parameters(unit, evidence, maximum, scope)
    triggers = _parameters(unit, evidence, above, match["condition"])
    if len(limits) != 1 or len(triggers) != 1 or limits[0].operator != "≤" or triggers[0].operator != ">":
        return None
    return (
        _component(maximum, "technical_parameter", evidence.label, parameters=limits,
                   fields=(VisualField(label="Scope", text=scope),)),
        _component(above, "decision_condition", match["condition"], parameters=triggers,
                   condition=VisualCondition(kind="applicability", statement=match["condition"], evidence=above)),
        _component(above, "condition_response", "Must be moved using",
                   fields=(VisualField(label="Source-approved alternatives", text=match["alternatives"]),)),
    )


def _line_component(
    unit: TeachingUnit, evidence: TeachingEvidence, line: TeachingLine, root_kind: str,
    ref: VisualEvidenceRef, *, role: str | None = None, full_document: bool = False,
) -> VisualComponent:
    if evidence.annexure_row:
        return _component(
            ref, "checklist_criterion", evidence.label, placement="supporting",
            fields=(VisualField(label=f"Original annexure · {evidence.annexure_row.annexure_id}",
                                text=evidence.original_statement),),
            parameters=_parameters(unit, evidence, ref, evidence.label),
        )
    if role:
        return _component(ref, "responsibility", role, placement="main" if full_document else "supporting",
                          fields=(VisualField(label="Source responsibility", text=line.text),),
                          parameters=_parameters(unit, evidence, ref, line.text))
    if root_kind == "technical_row":
        orig_fields = parse_table_fields(evidence.original_statement)
        cand_fields = parse_table_fields(line.text)
        fields = (
            cand_fields
            if cand_fields and (not orig_fields or [k for k, _ in cand_fields] == [k for k, _ in orig_fields])
            else orig_fields
        )
        topic = fields[0][1] if fields else evidence.label
        return _component(
            ref, "technical_parameter", topic, placement="main" if full_document else "supporting",
            fields=tuple(VisualField(label=key, text=value) for key, value in fields) if fields else
            (VisualField(label="Source technical row", text=line.text),),
            parameters=_parameters(unit, evidence, ref, line.text if fields == cand_fields else evidence.original_statement),
        )
    if root_kind in {"condition", "prerequisite", "monitoring"}:
        kind = "applicability" if line.text.casefold().startswith("whenever ") else "decision"
        if root_kind != "condition":
            kind = root_kind
        return _component(
            ref, "action_step" if kind == "monitoring" else "decision_condition", line.text,
            parameters=_parameters(unit, evidence, ref, line.text),
            condition=VisualCondition(kind=kind, statement=line.text, evidence=ref),
        )
    if root_kind == "response":
        if match := _ESCALATION.fullmatch(line.text):
            return _component(
                ref, "condition_response", f"{match['action']}.",
                fields=(VisualField(label="Equipment status", text=match["warning"]),
                        VisualField(label="Notifications", text=match["notification"])),
            )
        return _component(ref, "condition_response", line.text, parameters=_parameters(unit, evidence, ref, line.text))
    if root_kind == "record":
        return _component(ref, "documentation_action", evidence.label,
                          fields=(VisualField(label="Required record", text=line.text),),
                          parameters=_parameters(unit, evidence, ref, line.text))
    if root_kind == "reference":
        return _component(ref, "source_reference", evidence.label, placement="supporting",
                          fields=(VisualField(label="Source reference", text=line.text),))
    if full_document and root_kind in {"source_clause", "prohibition"}:
        kind: ComponentKind = ("safety_warning" if root_kind == "prohibition" else
                               "action_step" if evidence.evidence_id in unit.action_sequence else "source_reference")
        return _component(ref, kind, evidence.label, fields=(VisualField(label="Source instruction", text=line.text),),
                          parameters=_parameters(unit, evidence, ref, line.text))
    kind: ComponentKind = {
        "action": "action_step", "prohibition": "safety_warning", "criterion": "technical_parameter",
    }.get(root_kind, "action_step" if evidence.evidence_id in unit.action_sequence else "source_reference")
    return _component(ref, kind, line.text, parameters=_parameters(unit, evidence, ref, line.text))


def project_unit(unit: TeachingUnit, originals: tuple[OriginalVisualReference, ...], *,
                 full_document: bool = False) -> UnitSemantics:
    """Derive the only permitted label and relationship certificates for one teaching unit."""
    components = []
    evidence_records = {item.evidence_id: item for item in unit.evidence}
    facets = {item.facet_id: item for item in unit.protected_facets}
    root_components: dict[str, VisualComponent] = {}
    ordered_actions: dict[str, list[VisualComponent]] = defaultdict(list)
    links: list[tuple[RelationshipKind, VisualComponent, VisualComponent]] = []
    lines_by_evidence: dict[str, list[TeachingLine]] = defaultdict(list)
    for line in unit.wording:
        lines_by_evidence[line.evidence_id].append(line)
    for evidence_id, lines in lines_by_evidence.items():
        evidence = evidence_records[evidence_id]
        if len(lines) == 1 and (lifting := _lifting_card(unit, evidence, lines[0])):
            components.extend(lifting)
            links.append(("applies_when", lifting[1], lifting[2]))
            continue
        role = None
        role_facets = ()
        for line in lines:
            root = facets[line.facet_ids[0]]
            if role is None and len(lines) > 1 and root.kind == "role" and root.field == "label":
                role, role_facets = line.text, line.facet_ids
                continue
            ref = _ref(unit, evidence, (*role_facets, *line.facet_ids))
            roots = [facets[key] for key in line.facet_ids if facets[key].field == "original_statement" and
                     facets[key].parent_id is None]
            if len(roots) > 1:
                # Exact source fallback may cover several clauses in one line.
                # Keep it intact without publishing it as a partial branch.
                components.append(_component(ref, "source_reference", evidence.label,
                                             fields=(VisualField(label="Exact source fallback", text=line.text),)))
                role, role_facets = None, ()
                continue
            root_kind = "prohibition" if root.kind == "source_clause" and any(
                facets[key].kind == "prohibition" for key in line.facet_ids
            ) else root.kind
            component = _line_component(unit, evidence, line, root_kind, ref, role=role, full_document=full_document)
            role, role_facets = None, ()
            cards = tuple(parameter for parameter in component.parameters if
                          root.kind == "monitoring" or root.kind == "action" and
                          parameter.unit in {"minute", "minutes", "hour", "hours"})
            if cards:
                component = component.model_copy(update={
                    "parameters": tuple(parameter for parameter in component.parameters if parameter not in cards),
                })
            components.append(component)
            root_components[root.facet_id] = component
            if root.kind == "action" and evidence_id in unit.action_sequence:
                ordered_actions[evidence_id].append(component)
            for parameter in cards:
                components.append(_component(
                    parameter.evidence, "technical_parameter", parameter.display_value,
                    slot=parameter.parameter_id, parameters=(parameter,), placement="supporting",
                    fields=(VisualField(label="Applies to", text=parameter.scope),),
                ))
            if root.kind == "response" and (escalation := _ESCALATION.fullmatch(line.text)):
                warning = escalation["warning"]
                components.append(_component(ref, "safety_warning", warning[0].upper() + warning[1:],
                                             slot="equipment_status", placement="supporting"))
                roles = tuple(facet_id for facet_id in line.facet_ids if facets[facet_id].kind == "role")
                if roles:
                    notice = escalation["notification"]
                    notice_ref = _ref(unit, evidence, (root.facet_id, *roles))
                    components.append(_component(notice_ref, "responsibility", notice[0].upper() + notice[1:],
                                                 slot="notification", placement="supporting"))

    for facet_id, target in root_components.items():
        facet = facets[facet_id]
        for guard_id in facet.governed_by:
            guard = facets[guard_id]
            origin = root_components[guard_id]
            if guard.kind == "condition":
                kind = "triggers_response" if guard.source_text.startswith("If ") else "applies_when"
            elif guard.kind == "prerequisite":
                if _HANDOVER.search(facet.source_text):
                    kind = "required_before_handover"
                else:
                    kind = "requires_verification" if _VERIFICATION.search(guard.source_text) else "prerequisite_for"
            elif facet.kind == "monitoring" and guard.kind == "action":
                kind = "applies_when"
            else:
                raise VisualSourceError("No visual relationship is defined for the supplied teaching dependency.")
            links.append((kind, origin, target))
    for evidence_id, actions in ordered_actions.items():
        if len(actions) < 2:
            continue
        links.extend(("next_step", left, right) for left, right in zip(actions, actions[1:]))
        facet_ids = tuple(dict.fromkeys(facet_id for action in actions for facet_id in action.evidence[0].facet_ids))
        ref = _ref(unit, evidence_records[evidence_id], facet_ids)
        group = _component(ref, "process_sequence", evidence_records[evidence_id].label, slot="ordered_actions")
        components.insert(components.index(actions[0]), group.model_copy(update={
            "member_ids": tuple(action.component_id for action in actions),
        }))

    linked_components = {component.component_id for _, left, right in links for component in (left, right)}
    nodes = tuple(VisualNode(node_id=visual_id("VN", item.component_id), component_id=item.component_id)
                  for item in components if item.component_id in linked_components or not full_document and
                  item.kind in {"action_step", "decision_condition", "condition_response"})
    node_ids = {node.component_id: node.node_id for node in nodes}
    edges = tuple(VisualEdge(
        edge_id=visual_id("VE", kind, left.component_id, right.component_id), kind=kind,
        from_node_id=node_ids[left.component_id], to_node_id=node_ids[right.component_id],
        evidence=(*left.evidence, *right.evidence),
    ) for kind, left, right in links)
    bound = tuple(item.model_copy(update={"original_visual_ids": tuple(
        original.asset_id for original in originals if any(
            (link.unit_id, link.evidence_id) == (ref.unit_id, ref.evidence_id)
            for ref in item.evidence for link in original.evidence
        )
    )}) for item in components)
    layout = "technical_card" if any(c.kind == "technical_parameter" and c.placement == "main" for c in bound) else (
        "process_and_decisions" if nodes else "evidence_cards"
    )
    return UnitSemantics(bound, nodes, edges, layout)


def build_visual_slide_spec(
    plan: TeachingUnitPlan, inventory: SourceVisualInventory | None = None,
) -> VisualSlideSpec:
    """Build a pending storyboard. The independent gate verifies it before preview or use."""
    originals = reference_original_visuals(plan, inventory)
    slides = []
    for unit in plan.units:
        semantics = project_unit(unit, originals, full_document=not plan.outside_scope_requirement_ids)
        slides.append(VisualSlide(
            slide_id=visual_id("VS", unit.unit_id), teaching_unit_ids=(unit.unit_id,),
            title=unit.concept, central_message=semantics.central_message,
            central_message_component_id=semantics.central_component.component_id,
            learning_objective=unit.learning_objective,
            placement="main" if any(c.placement == "main" for c in semantics.components) else "supporting",
            layout=semantics.layout, components=semantics.components, nodes=semantics.nodes, edges=semantics.edges,
            reading_order=tuple(item.component_id for item in semantics.components),
            reveal_order=tuple(node.node_id for node in semantics.nodes),
        ))
    return VisualSlideSpec(
        sop_id=plan.sop_id, source_sha256=plan.source_sha256, package_sha256=plan.package_sha256,
        teaching_plan_sha256=teaching_plan_digest(plan), teaching_unit_ids=tuple(u.unit_id for u in plan.units),
        source_references=visual_source_references(plan), original_visual_references=originals,
        slides=tuple(slides), watermark=plan.watermark,
    )

