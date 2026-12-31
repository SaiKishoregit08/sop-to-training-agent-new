"""Fail-closed evidence and topology checks for a semantic visual storyboard."""

from collections import Counter
from graphlib import CycleError, TopologicalSorter

from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder.teaching_units import TeachingUnitError, TeachingUnitPlan, validate_teaching_units
from src.ppt_builder.visual_spec import (
    VisualDiagnostic, VisualEvidenceRef, VisualSlideSpec, VisualValidationResult,
)
from src.ppt_builder.visual_storyboard import (
    VisualSourceError, project_unit, reference_original_visuals, teaching_plan_digest,
    visual_id, visual_source_references,
)
from src.validation.traceability_gate import TraceabilityGateError, enforce_no_question_rule


class VisualSpecRejected(ValueError):
    def __init__(self, diagnostics: tuple[VisualDiagnostic, ...]) -> None:
        self.diagnostics = diagnostics
        super().__init__("Visual storyboard held for review: " + ", ".join(item.code for item in diagnostics))


def validate_visual_slide_spec(
    spec: VisualSlideSpec, plan: TeachingUnitPlan, baseline: TeachingUnitPlan,
    inventory: SourceVisualInventory | None = None,
) -> VisualValidationResult:
    """Independently check a submitted spec against source-derived semantic certificates."""
    problems: list[VisualDiagnostic] = []

    def flag(code: str, message: str, *, slide: str | None = None, item: str | None = None) -> None:
        problems.append(VisualDiagnostic(code=code, message=message, slide_id=slide, item_id=item))

    try:
        validate_teaching_units(plan, baseline)
        originals = reference_original_visuals(plan, inventory)
        certificates = {unit.unit_id: project_unit(unit, originals, full_document=not plan.outside_scope_requirement_ids)
                        for unit in plan.units}
    except (TeachingUnitError, VisualSourceError, KeyError) as exc:
        flag("unverified_source", str(exc))
        return VisualValidationResult(status="held_for_review", diagnostics=tuple(problems))
    if (spec.schema_version != "1.0" or spec.review_status != "REVIEW REQUIRED"
            or spec.validation_status not in {"pending", "verified"}):
        flag("review_policy", "The storyboard must preserve its contract version and mandatory review disposition.")
    if (spec.sop_id, spec.source_sha256, spec.package_sha256, spec.teaching_plan_sha256, spec.watermark) != (
        plan.sop_id, plan.source_sha256, plan.package_sha256, teaching_plan_digest(plan), plan.watermark
    ):
        flag("revision_mismatch", "The storyboard must bind the verified source, package, unit plan and eligibility policy.")
    expected_units = tuple(unit.unit_id for unit in plan.units)
    if spec.teaching_unit_ids != expected_units or tuple(s.teaching_unit_ids for s in spec.slides) != tuple(
        (key,) for key in expected_units
    ):
        flag("unit_coverage_or_order", "The storyboard is missing, duplicates, reorders or invents teaching units.")

    references = visual_source_references(plan)
    if spec.source_references != references:
        flag("source_attribution", "Source refs or witnesses differ from the protected teaching and annexure evidence.")
    if spec.original_visual_references != originals:
        flag("original_visual_attribution", "Original visual references differ from the verified asset inventory.")

    known_facets = {
        (source.unit_id, source.evidence_id): {facet.facet_id for facet in source.protected_facets}
        for source in references
    }
    required_facets = {(key[0], key[1], facet) for key, facets in known_facets.items() for facet in facets}
    visible_facets: set[tuple[str, str, str]] = set()

    def evidence_keys(refs: tuple[VisualEvidenceRef, ...], units: tuple[str, ...]) -> set[tuple[str, str, str]]:
        keys = set()
        for ref in refs:
            known = known_facets.get((ref.unit_id, ref.evidence_id), set())
            supplied = set(ref.facet_ids)
            if (ref.unit_id not in units or not supplied or len(supplied) != len(ref.facet_ids)
                    or not supplied <= known):
                raise VisualSourceError("Evidence or protected-facet references are missing, unknown or outside this slide.")
            keys.update((ref.unit_id, ref.evidence_id, facet_id) for facet_id in supplied)
        if not keys:
            raise VisualSourceError("No protected source evidence is attached.")
        return keys

    stable_ids = Counter(
        item_id for slide in spec.slides for item_id in (
            slide.slide_id, *(c.component_id for c in slide.components), *(n.node_id for n in slide.nodes),
            *(e.edge_id for e in slide.edges), *(p.parameter_id for c in slide.components for p in c.parameters),
        )
    )
    for item_id, count in stable_ids.items():
        if count > 1:
            flag("duplicate_visual_id", "A stable visual ID occurs more than once.", item=item_id)

    unit_map = {unit.unit_id: unit for unit in plan.units}
    for slide in spec.slides:
        sid = slide.slide_id
        if len(slide.teaching_unit_ids) != 1 or slide.teaching_unit_ids[0] not in unit_map:
            flag("unknown_slide_unit", "Each storyboard slide requires one known teaching unit.", slide=sid)
            continue
        unit = unit_map[slide.teaching_unit_ids[0]]
        allowed = certificates[unit.unit_id]
        components = {item.component_id: item for item in allowed.components}
        allowed_nodes = {node.node_id: node for node in allowed.nodes}
        allowed_edges = {edge.edge_id: edge for edge in allowed.edges}
        placement = "main" if any(c.placement == "main" for c in allowed.components) else "supporting"
        if (sid, slide.title, slide.learning_objective, slide.central_message, slide.central_message_component_id,
            slide.layout, slide.placement) != (
            visual_id("VS", unit.unit_id), unit.concept, unit.learning_objective, allowed.central_message,
            allowed.central_component.component_id, allowed.layout, placement
        ):
            flag("slide_semantics", "The slide message, placement or layout is outside the source-backed plan.", slide=sid)
        if (slide.reading_order != tuple(components) or tuple(c.component_id for c in slide.components) != tuple(components)
                or slide.reveal_order != tuple(allowed_nodes) or tuple(n.node_id for n in slide.nodes) != tuple(allowed_nodes)):
            flag("reading_or_reveal_order", "Visual reading or reveal order differs from the verified teaching order.", slide=sid)

        labels = [slide.title, slide.learning_objective, slide.central_message]
        for item in slide.components:
            cid = item.component_id
            labels.extend((item.display_label, *(field.label for field in item.fields), *(field.text for field in item.fields)))
            expected = components.get(cid)
            if expected is None:
                flag("unsupported_component", "No source-derived label or semantic role for this component.", slide=sid, item=cid)
            elif item != expected:
                if item.parameters != expected.parameters:
                    flag("parameter_semantics", "Value, unit, comparator or operating scope changed.", slide=sid, item=cid)
                if item.evidence != expected.evidence or item.original_visual_ids != expected.original_visual_ids:
                    flag("component_attribution", "The component's source or original-art attribution changed.", slide=sid, item=cid)
                flag("component_semantics", "The source-backed label, role, warning, condition or action changed.", slide=sid, item=cid)
            try:
                keys = evidence_keys(item.evidence, slide.teaching_unit_ids)
                if item == expected:
                    visible_facets.update(keys)
                for parameter in item.parameters:
                    labels.extend((parameter.scope, parameter.display_value, parameter.source_expression))
                    if not evidence_keys((parameter.evidence,), slide.teaching_unit_ids) <= keys:
                        raise VisualSourceError("A technical value is attributed outside its component.")
                if item.condition:
                    labels.append(item.condition.statement)
                    if not evidence_keys((item.condition.evidence,), slide.teaching_unit_ids) <= keys:
                        raise VisualSourceError("The condition is attributed outside its component.")
            except VisualSourceError as exc:
                flag("component_evidence", str(exc), slide=sid, item=cid)
        missing_components = components.keys() - {item.component_id for item in slide.components}
        for cid in sorted(missing_components):
            flag("missing_component", "A required source-backed component is missing.", slide=sid, item=cid)
        try:
            enforce_no_question_rule("\n".join(labels))
        except TraceabilityGateError as exc:
            flag("no_question_rule", str(exc), slide=sid)

        nodes = {node.node_id: node for node in slide.nodes}
        graph: TopologicalSorter[str] = TopologicalSorter()
        for node in slide.nodes:
            graph.add(node.node_id)
            if allowed_nodes.get(node.node_id) != node:
                flag("unsupported_node", "The graph node is unknown or attached to the wrong action or condition.",
                     slide=sid, item=node.node_id)
        for edge in slide.edges:
            if edge.from_node_id not in nodes or edge.to_node_id not in nodes:
                flag("invalid_edge_endpoint", "The relationship references a missing or foreign node.", slide=sid, item=edge.edge_id)
            else:
                graph.add(edge.to_node_id, edge.from_node_id)
            expected_edge = allowed_edges.get(edge.edge_id)
            if expected_edge is None:
                flag("unsupported_edge", "The SOP does not evidence this outcome or relationship.", slide=sid, item=edge.edge_id)
            elif expected_edge != edge:
                flag("edge_semantics", "Condition scope, source relationship or endpoint direction changed.", slide=sid, item=edge.edge_id)
            try:
                evidence_keys(edge.evidence, slide.teaching_unit_ids)
            except VisualSourceError as exc:
                flag("edge_evidence", str(exc), slide=sid, item=edge.edge_id)
        for edge_id in sorted(allowed_edges.keys() - {edge.edge_id for edge in slide.edges}):
            flag("missing_edge", "A documented decision, action sequence or prerequisite relationship is missing.",
                 slide=sid, item=edge_id)
        try:
            tuple(graph.static_order())
        except CycleError:
            flag("graph_cycle", "The claimed procedure order or condition graph contains a cycle.", slide=sid)

    if missing_facets := required_facets - visible_facets:
        flag("missing_protected_facets", f"{len(missing_facets)} protected facets lack verified visual coverage.")
    if problems:
        return VisualValidationResult(status="held_for_review", diagnostics=tuple(problems))
    return VisualValidationResult(status="verified", validated_spec=spec.model_copy(update={"validation_status": "verified"}))


def require_verified_visual_spec(result: VisualValidationResult) -> VisualSlideSpec:
    """Return the validated spec for rendering or hold it with the verifier diagnostics."""
    if result.status != "verified" or result.validated_spec is None:
        raise VisualSpecRejected(result.diagnostics)
    return result.validated_spec

