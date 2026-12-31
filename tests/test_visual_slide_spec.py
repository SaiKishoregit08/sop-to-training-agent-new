import pytest

from samples.phase10b_storyboards import load_storyboard_pilots, mutation_cases
from src.ppt_builder.teaching_units import TeachingProposalBatch, apply_teaching_proposals
from src.ppt_builder.visual_preview import render_visual_storyboard
from src.ppt_builder.visual_spec import VisualSlideSpec
from src.ppt_builder.visual_storyboard import build_visual_slide_spec
from src.validation.visual_spec import VisualSpecRejected, validate_visual_slide_spec


_MUTATIONS = {
    "trial_duration_changed": "component_semantics",
    "temperature_comparator_changed": "parameter_semantics",
    "interlock_condition_changed": "component_semantics",
    "failure_edge_removed": "missing_edge",
    "node_order_reversed": "reading_or_reveal_order",
    "notification_actor_removed": "component_semantics",
    "handover_before_verification": "edge_semantics",
    "cleaning_relationship_removed": "missing_edge",
    "unsupported_decision_outcome": "unsupported_edge",
    "wh_scope_changed": "parameter_semantics",
    "wh_alternative_invented": "component_semantics",
    "edge_evidence_missing": "edge_evidence",
    "duplicate_node": "duplicate_visual_id",
    "duplicate_edge": "duplicate_visual_id",
    "invalid_graph_endpoint": "invalid_edge_endpoint",
    "checklist_attribution_removed": "component_attribution",
    "out_of_service_removed": "component_semantics",
    "action_node_invented": "component_semantics",
    "component_evidence_missing": "component_evidence",
    "mandatory_card_removed": "missing_protected_facets",
    "procedure_cycle": "graph_cycle",
    "unknown_teaching_unit": "unknown_slide_unit",
    "cross_scope_response": "edge_semantics",
}


@pytest.fixture(scope="module")
def pilots():
    return load_storyboard_pilots()


def _check(pilot, spec):
    return validate_visual_slide_spec(spec, pilot.plan, pilot.baseline, pilot.original_visuals)


def test_eng_storyboard_has_documented_response_and_gated_handover(pilots):
    eng, _ = pilots
    spec = VisualSlideSpec.model_validate_json(eng.spec.model_dump_json())
    assert _check(eng, spec).status == "verified"
    assert spec.review_status == "REVIEW REQUIRED"
    assert len(spec.slides) == 5
    assert sum(len(s.components) for s in spec.slides) == 33
    assert sum(len(s.edges) for s in spec.slides) == 13
    trial = spec.slides[2]
    nodes = {n.node_id: n.component_id for n in trial.nodes}
    components = {c.component_id: c for c in trial.components}
    failure = next(e for e in trial.edges if e.kind == "triggers_response")
    assert {source.evidence_id for source in failure.evidence} == {"requirement:M06-REQ-003"}
    condition = components[nodes[failure.from_node_id]]
    assert "within 2 seconds" in condition.display_label
    assert {e.edge_id for e in trial.edges if e.from_node_id == failure.from_node_id} == {failure.edge_id}
    response = components[nodes[failure.to_node_id]]
    assert response.display_label == "Abort handover immediately."
    assert [field.text for field in response.fields] == [
        'retain the "OUT OF SERVICE" tag', "notify Engineering Supervisor and QA",
    ]
    assert {p.display_value for c in trial.components for p in c.parameters} >= {"15 minutes", "≤ 65 °C"}
    daily = next(c for c in trial.components if c.display_label == "Pre-Shift Visual & Safety Interlock Check")
    assert daily.placement == "supporting" and daily.evidence[0].evidence_id == "requirement:M05-REQ-002"
    assert daily.component_id not in nodes.values()
    form = next(c for c in trial.components if c.kind == "checklist_criterion")
    assert "no abnormal noise" in form.fields[0].text
    assert form.original_visual_ids == ("SRC-P006-ANNEXURE-01",)
    assert "Original annexure" in form.fields[0].label
    assert [c.evidence[0].evidence_id for s in spec.slides[:2] for c in s.components
            if c.kind == "checklist_criterion"] == ["form:FORM-ENG-047-A:6:TBL-006:2", "form:FORM-ENG-047-A:6:TBL-006:8"]
    closeout = spec.slides[3]
    assert {"applies_when", "required_before_handover", "requires_verification"} <= {e.kind for e in closeout.edges}


def test_wh_card_preserves_per_operator_scope_and_exact_alternatives(pilots):
    _, wh = pilots
    assert _check(wh, wh.spec).status == "verified"
    slide, = wh.spec.slides
    assert slide.layout == "technical_card"
    card, above, response = slide.components
    limit, = card.parameters
    assert (limit.operator, limit.values, limit.unit) == ("≤", ("20",), "kg")
    assert limit.scope == "Manual lifting · per single operator"
    assert above.display_label == "Drums or bulk containers exceeding 20 kg"
    assert above.parameters[0].display_value == "> 20 kg"
    assert response.fields[0].text == "hydraulic drum lifters, pallet jacks, or two-person mechanical assists"
    relation, = slide.edges
    assert relation.kind == "applies_when"
    assert all(ref.evidence_id == "requirement:M02-REQ-004" for ref in relation.evidence)
    assert len({p.parameter_id for c in slide.components for p in c.parameters}) == 2


@pytest.mark.parametrize("name", _MUTATIONS)
def test_corrupted_storyboard_is_held(pilots, name):
    eng, wh = pilots
    candidate = mutation_cases(eng.spec, wh.spec)[name]
    pilot = eng if candidate.sop_id == eng.spec.sop_id else wh
    result = _check(pilot, candidate)
    assert result.status == "held_for_review" and result.validated_spec is None
    assert _MUTATIONS[name] in {problem.code for problem in result.diagnostics}


def test_preview_revalidates_even_with_verified_flag(pilots):
    eng, wh = pilots
    candidate = mutation_cases(eng.spec, wh.spec)["wh_scope_changed"]
    assert candidate.validation_status == "verified"
    with pytest.raises(VisualSpecRejected, match="parameter_semantics"):
        render_visual_storyboard(candidate, wh.plan, wh.baseline, wh.original_visuals)
    preview = render_visual_storyboard(wh.spec, wh.plan, wh.baseline, wh.original_visuals)
    assert "~~~mermaid" in preview and "per single operator" in preview
    assert "Drums or bulk containers exceeding 20 kg" in preview
    assert "6.3 Ergonomic Lifting Limit · p. 3" in preview


def test_exact_source_fallback_does_not_infer_a_branch(pilots):
    eng, _ = pilots
    fallback = apply_teaching_proposals(eng.baseline, TeachingProposalBatch()).plan
    spec = build_visual_slide_spec(fallback, eng.original_visuals)
    result = validate_visual_slide_spec(spec, fallback, eng.baseline, eng.original_visuals)
    assert result.status == "verified"
    assert not any(edge.kind == "triggers_response" for slide in spec.slides for edge in slide.edges)
    fallback_fields = [field for slide in spec.slides for item in slide.components
                       if item.kind == "source_reference" for field in item.fields]
    assert any(field.label == "Exact source fallback" and "retain the" in field.text for field in fallback_fields)


def test_revision_and_original_visual_binding_required(pilots):
    eng, _ = pilots
    unbound = eng.spec.model_copy(update={
        "package_sha256": "0" * 64, "original_visual_references": (), "review_status": "APPROVED",
    })
    result = _check(eng, unbound)
    assert {"review_policy", "revision_mismatch", "original_visual_attribution"} <= {
        p.code for p in result.diagnostics
    }

