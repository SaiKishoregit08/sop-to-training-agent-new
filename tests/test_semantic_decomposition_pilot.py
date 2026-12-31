"""Phase 10G0.1 negative mutations against independent source and saved-object proof."""

from io import BytesIO
import json

from pptx import Presentation
import pytest

from samples.phase10g01_pilot import case_inputs
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.semantic_decomposition import (
    EmphasisSuggestion, RelationSuggestion, SemanticProposal, UnitSuggestion, coverage_issues,
    validate_semantics, verified_decomposition,
)
from src.ppt_builder.semantic_visual_planning import messages_for_decomposition, select_visual
from src.ppt_builder.semantic_visual_rendering import Composition, render_semantic_deck, validate_semantic_deck


@pytest.fixture(scope="module")
def cases():
    return {c.case_id: c for c in case_inputs()[0]}


def exact_proposal(case, layout="source_prose"):
    graph = verified_decomposition(case)
    return SemanticProposal(case_id=case.case_id,
                            units=tuple(UnitSuggestion(source_id=a.source_id, anchor=a.text.strip()[:55],
                                                       kind=a.kind) for a in graph.atoms),
                            visual_type=layout, design_reason="Select the layout independently.")


def test_all_selected_sources_are_covered_and_holdouts_are_blinded(cases):
    assert len(cases) == 13
    for case in cases.values():
        graph = verified_decomposition(case)
        assert not coverage_issues(case, graph)
        payload = json.loads(messages_for_decomposition(case)[1]["content"])
        assert "expected_layout" not in payload and "atoms" not in payload and "relationships" not in payload
        assert validate_semantics(case, exact_proposal(case)).status == "verified"
    receipt = verified_decomposition(cases["wh-receipt-unseen"])
    assert receipt.atoms[0].text.startswith("On the clean side, open")
    assert len(receipt.atoms) == 4
    assert {link.kind for link in receipt.relationships} == {"source_listed_order"}
    excursion = verified_decomposition(cases["wh-excursion-unseen"])
    assert excursion.atoms[0].text.startswith("Download and review")


def test_partition_followup_uses_identical_blinded_source_input_and_verifier(cases):
    case = cases["wh-mal"]
    original, updated = messages_for_decomposition(case), messages_for_decomposition(case, partition_only=True)
    assert original[1] == updated[1]
    assert "NON-OVERLAPPING partition" in updated[0]["content"]
    assert "expected_layout" not in json.loads(updated[1]["content"])
    proposal = exact_proposal(case, "steps")
    assert validate_semantics(case, proposal).status == "verified"
    wrong_link = RelationSuggestion(from_unit=1, to_unit=2, kind="mandated_sequence", witness="Open the outer MAL door")
    result = validate_semantics(case, proposal.model_copy(update={"relations": (wrong_link,)}))
    assert result.status == "held" and "unsupported_relationship:mandated_sequence" in result.issues


@pytest.mark.parametrize("case_id,witness,changed", [
    ("eng-interlock", "within 2 seconds", "within 3 seconds"),
    ("eng-interlock", "exceeds", "below"),
    ("eng-interlock", "Engineering Supervisor and QA", "QA"),
    ("wh-exception", "provided each batch", "whether or not each batch"),
    ("wh-excursion-unseen", "15 cumulative minutes", "30 cumulative minutes"),
    ("wh-lift", "per single operator", "per team"),
    ("wh-staging-holdout", "unless specified", "always"),
])
def test_semantic_proof_holds_mutated_meaning_even_with_valid_ids(cases, case_id, witness, changed):
    case = cases[case_id]
    graph = verified_decomposition(case)
    atoms = list(graph.atoms)
    index = next(i for i,a in enumerate(atoms) if witness in a.text)
    atoms[index] = atoms[index].model_copy(update={"text": atoms[index].text.replace(witness, changed)})
    assert "altered_atomic_meaning_or_witness" in coverage_issues(case, graph.model_copy(update={"atoms": tuple(atoms)}))


@pytest.mark.parametrize("mutation,reason", [
    ("lost", "lost_atomic_action_or_clause"), ("invented", "unverified_or_ambiguous_anchor:S01"),
    ("reverse", "reversed_source_sequence"), ("duplicate", "duplicate_or_contradictory_unit"),
    ("prerequisite", "unsupported_relationship:prerequisite"), ("trigger", "unsupported_relationship:triggers_response"),
    ("witness", "missing_relationship_witness"),
])
def test_model_mutations_fail_closed(cases, mutation, reason):
    case = cases["eng-interlock"]
    model = exact_proposal(case)
    if mutation == "lost":
        altered = {"units": model.units[:-1]}
    elif mutation == "invented":
        altered = {"units": (*model.units, UnitSuggestion(source_id="S01", anchor="Restart the equipment", kind="action"))}
    elif mutation == "reverse":
        altered = {"units": tuple(reversed(model.units))}
    elif mutation == "duplicate":
        altered = {"units": (*model.units, model.units[-1].model_copy(update={"kind": "prerequisite"}))}
    else:
        link = (RelationSuggestion(from_unit=1, to_unit=2, kind="prerequisite", witness="abort handover")
                if mutation == "prerequisite" else
                RelationSuggestion(from_unit=2, to_unit=3, kind="triggers_response", witness="abort handover")
                if mutation == "trigger" else
                RelationSuggestion(from_unit=1, to_unit=2, kind="triggers_response", witness="invented clause"))
        altered = {"relations": (link,)}
    result = validate_semantics(case, model.model_copy(update=altered))
    assert result.status == "held" and reason in result.issues


@pytest.mark.parametrize("design", ["pie", "bar", "line"])
def test_no_dataset_blocks_chart_despite_complete_source_coverage(cases, design):
    case = cases["wh-crt"]
    graph = verified_decomposition(case)
    proposal = exact_proposal(case, design)
    assert select_visual(case, graph, proposal)[1] == "no_certified_chart_data"


def test_partial_temperature_or_comparator_emphasis_is_held(cases):
    case = cases["wh-crt"]
    proposal = exact_proposal(case, "parameter").model_copy(
        update={"emphasis": EmphasisSuggestion(source_id="S01",quote="15 °C")})
    assert select_visual(case, verified_decomposition(case), proposal)[1] == "emphasis_changes_scope_or_comparator"


@pytest.mark.parametrize("fault", ["changed_text", "wrong_connector", "hidden_body"])
def test_saved_native_mutations_are_held(cases, fault):
    case = cases["eng-interlock"]
    graph = verified_decomposition(case)
    plan, _ = select_visual(case, graph)
    items = (Composition(case, graph, plan),)
    deck = Presentation(BytesIO(render_semantic_deck(items)))
    slide = deck.slides[0]
    box = next(s for s in slide.shapes if s.name == "U04/text/body")
    if fault == "changed_text":
        box.text_frame.text = box.text.replace("Engineering Supervisor and QA", "QA")
    elif fault == "hidden_body":
        box._element.xpath("./*/p:cNvPr")[0].set("hidden", "1")
    else:
        connector = next(s for s in slide.shapes if s.name == "TRIGGER-RESPONSE")
        connector._element.xpath(".//a:endCxn")[0].set("id", str(box.shape_id))
    out = BytesIO()
    deck.save(out)
    assert not validate_semantic_deck(out.getvalue(), items)["passed"]


def test_visual_direct_entry_cannot_bypass_chart_gate(cases):
    case = cases["wh-crt"]
    graph = verified_decomposition(case)
    plan, _ = select_visual(case, graph)
    forged = plan.model_copy(update={"visual_type": "pie", "emphasis": None, "decomposition_sha256": digest(graph)})
    with pytest.raises(ValueError, match="visual structure"):
        render_semantic_deck((Composition(case, graph, forged),))
