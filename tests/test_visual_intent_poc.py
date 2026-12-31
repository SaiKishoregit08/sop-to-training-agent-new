"""Phase 10G0 acceptance and adversarial checks for independent design validation."""

from io import BytesIO
from types import SimpleNamespace

from pptx import Presentation
from pptx.util import Pt
from pydantic import ValidationError
import pytest

from samples.phase10g0_poc import pilot_graphs, proposal_for, replay
from src.core.config import Settings
from src.ppt_builder.operational_fact_graph import ChartPoint, SourceDataset
from src.ppt_builder.visual_intent_provider import SYSTEM_PROMPT, request_visual_intents
from src.ppt_builder.visual_intent_rendering import quality_regression, render_intents, validate_intent_deck
from src.validation.visual_intent import AIVisualIntentProposal, validate_visual_intent


@pytest.fixture(scope="module")
def graphs():
    return {g.case_id: g for g in pilot_graphs()[0]}


@pytest.mark.parametrize("case", ["eng-interlock", "wh-damage", "wh-mal", "wh-lift", "eng-count", "wh-crt", "wh-exception"])
def test_valid_design_and_exact_prose_alternative_both_pass(graphs, case):
    graph = graphs[case]
    for proposal in (replay(graph), proposal_for(graph, "source_prose", "Exact fallback.")):
        assert validate_visual_intent(graph, proposal, trusted=graph).status == "verified"
        choices = [(graph, proposal)]
        proof = validate_intent_deck(render_intents(choices), choices)
        assert proof["passed"], proof["issues"]
        assert len(proof["crosswalk"]) == len(graph.facts)


def test_valid_trigger_matrix_and_native_link_are_distinct_choices(graphs):
    graph = graphs["eng-interlock"]
    alternate = proposal_for(graph, "comparison_matrix", "Keep the source trigger and response adjacent.")
    assert validate_visual_intent(graph, alternate, trusted=graph).status == "verified"
    native, matrix = [(graph, replay(graph))], [(graph, alternate)]
    assert validate_intent_deck(render_intents(native), native)["slides"][0]["native_connectors"] == 1
    assert validate_intent_deck(render_intents(matrix), matrix)["slides"][0]["native_tables"] == 1


@pytest.mark.parametrize("edit,case,changes,expected", [
    ("invented branch", "wh-mal", {"visual_type": "conditional_response"}, "unsupported_branch"),
    ("invalid source ID", "eng-interlock", {"fact_ids": ("F999",)}, "invalid_source_id"),
    ("duplicate component", "eng-count", {"fact_ids": ("F001", "F001")}, "duplicate_component"),
    ("missing exception", "wh-exception", {"fact_ids": ("F001",)}, "missing_required_fact"),
    ("false chronology", "wh-exception", {"visual_type": "process"}, "unsupported_chronology"),
    ("fabricated series", "wh-crt", {"visual_type": "line", "dataset_id": "invented"}, "unverified_chart_dataset"),
    ("pie with no data", "wh-crt", {"visual_type": "pie"}, "unverified_chart_dataset"),
    ("misbound original", "eng-count", {"visual_type": "document_zoom", "source_asset_id": "WH-foreign"}, "misbound_source_image"),
    ("wrong placement", "wh-damage", {"placement": "supporting"}, "wrong_objective_or_placement"),
    ("unsupported handoff", "wh-mal", {"visual_type": "swimlane"}, "unverified_handoff"),
])
def test_rejects_unsafe_proposal(graphs, edit, case, changes, expected):
    graph = graphs[case]
    submitted = replay(graph).model_copy(update=changes)
    result = validate_visual_intent(graph, submitted, trusted=graph)
    assert result.status == "rejected" and expected in result.findings, edit


@pytest.mark.parametrize("case,original,modified", [
    ("wh-lift", "20 kg", "25 kg"),
    ("wh-lift", "maximum", "minimum"),
    ("wh-lift", "per single operator", "per team"),
    ("eng-interlock", "or if bearing", "and if bearing"),
    ("eng-interlock", "15-minute", "10-minute"),
    ("eng-interlock", "notify Engineering Supervisor and QA.", "notify QA."),
    ("wh-exception", "provided each batch", "whether or not each batch"),
])
def test_rejects_tampered_source_semantics(graphs, case, original, modified):
    graph = graphs[case]
    index = next(i for i, b in enumerate(graph.blocks) if original in b.evidence.source_text)
    blocks = list(graph.blocks)
    blocks[index] = blocks[index].model_copy(update={"evidence": blocks[index].evidence.model_copy(
        update={"source_text": blocks[index].evidence.source_text.replace(original, modified)})})
    tampered = graph.model_copy(update={"blocks": tuple(blocks)})
    result = validate_visual_intent(tampered, replay(graph), trusted=graph)
    assert result.status == "rejected" and "altered_semantic_evidence" in result.findings


def test_rejects_wrong_chart_denominator(graphs):
    graph = graphs["wh-lift"]
    anchor = graph.facts[0]
    facts = tuple(anchor.model_copy(update={"fact_id": id, "kind": kind, "text": text})
                  for id, kind, text in (("a", "numerical_limit", "3"), ("b", "numerical_limit", "4"),
                                         ("total", "numerical_limit", "8"), ("unit", "unit", "items"),
                                         ("scope", "scope", "Same verified whole")))
    dataset = SourceDataset(dataset_id="fixture", kind="part_of_whole", scope_fact_id="scope", unit_fact_id="unit",
                            points=(ChartPoint(category_block_id="B01", value_fact_id="a"),
                                    ChartPoint(category_block_id="B02", value_fact_id="b")),
                            denominator_fact_id="total")
    fixture = graph.model_copy(update={"facts": facts, "datasets": (dataset,)})
    proposal = proposal_for(fixture, "donut", "Attempt an inconsistent part-to-whole comparison.", dataset_id="fixture")
    result = validate_visual_intent(fixture, proposal, trusted=fixture)
    assert result.status == "rejected" and "wrong_chart_denominator" in result.findings


@pytest.mark.parametrize("mutation", ["tiny_required_fact", "hidden_required_fact", "changed_edge", "deleted_scope"])
def test_mutated_native_deck_is_held(graphs, mutation):
    graph = graphs["eng-interlock"]
    choices = [(graph, replay(graph))]
    deck = Presentation(BytesIO(render_intents(choices)))
    slide = deck.slides[0]
    body = next(s for s in slide.shapes if s.name == "B02/text/2")
    if mutation == "tiny_required_fact":
        for p in body.text_frame.paragraphs:
            for r in p.runs:
                r.font.size = Pt(8)
    elif mutation == "hidden_required_fact":
        body._element.xpath("./*/p:cNvPr")[0].set("hidden", "1")
    elif mutation == "changed_edge":
        edge = next(s for s in slide.shapes if s.name == "E01")
        edge._element.xpath(".//a:endCxn")[0].set("id", str(body.shape_id))
    else:
        body.text_frame.text = body.text.replace("Engineering Supervisor and QA", "QA")
    output = BytesIO()
    deck.save(output)
    assert not validate_intent_deck(output.getvalue(), choices)["passed"]


def test_quality_gate_retains_better_verified_fallback():
    candidate = {"passed": True, "slides": [{"min_critical_font_pt": 15}]}
    fallback = {"passed": True, "slides": [{"min_critical_font_pt": 18}]}
    assert quality_regression(candidate, fallback)
    assert not quality_regression(fallback, fallback)


def test_provider_schema_rejects_copy_coordinates_and_overrides(graphs):
    example = replay(graphs["wh-lift"]).model_dump(mode="json")
    for field, value in (("operational_copy", "Lift 25 kg"), ("x", 1), ("limit_override", "25 kg")):
        with pytest.raises(ValidationError):
            AIVisualIntentProposal.model_validate(dict(example, **{field: value}))


def test_provider_connector_replays_usage_and_reports_a_failure_without_secrets(graphs):
    graph = graphs["wh-mal"]
    expected = replay(graph)

    def request(**kwargs):
        assert kwargs["response_model"] is AIVisualIntentProposal
        assert kwargs["messages"][0]["content"] == SYSTEM_PROMPT
        return expected, SimpleNamespace(model="fixture", usage=SimpleNamespace(prompt_tokens=75, completion_tokens=21))

    com = SimpleNamespace(create_with_completion=request)
    client = SimpleNamespace(chat=SimpleNamespace(completions=com))
    settings = Settings(_env_file=None)
    received, report = request_visual_intents([graph], settings, client=client)
    assert received[graph.case_id] == expected and report[0]["input_tokens"] == 75

    def failed(**kwargs):
        raise RuntimeError("would include sensitive provider material")

    com.create_with_completion = failed
    received, report = request_visual_intents([graph], settings, client=client)
    assert not received and report[0]["status"] == "request_failed"
    assert "sensitive" not in str(report)
