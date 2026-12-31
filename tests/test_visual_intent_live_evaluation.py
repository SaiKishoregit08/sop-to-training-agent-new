"""Holdout provenance, authorization and redaction for the live evaluation runner."""

import json
from types import SimpleNamespace

from samples import phase10g0_live_evaluation as evaluation
from src.core.config import Settings
from src.ppt_builder.visual_intent_provider import messages_for, request_visual_intents
from src.validation.visual_intent import CATALOG, validate_visual_intent


def test_holdout_cases_use_new_grounded_evidence_without_reference_designs():
    graphs, positions, unseen = evaluation.evaluation_graphs()
    assert len(graphs) == 10 and len(unseen) == 3
    assert set(evaluation._archive_replay()).isdisjoint(unseen)
    for graph in graphs:
        message = json.loads(messages_for(graph)[1]["content"])
        assert positions[graph.case_id] and message["allowed_types"] == CATALOG
        assert "expected_visual_type" not in message and "archived_replay" not in message
        assert len(message["facts"]) == len(graph.facts)
        chart = evaluation.proposal_for(graph, "pie", "Unsupported chart.")
        assert "unverified_chart_dataset" in validate_visual_intent(graph, chart, trusted=graph).findings
    cold = next(graph for graph in graphs if graph.case_id == "wh-excursion-unseen")
    assert cold.relations[0].connective == "any"
    assert "(or drops below" in cold.relations[0].evidence[0].source_text


def test_explicit_coverage_prompt_keeps_visual_type_blind_and_partial_range_is_held():
    graphs, _, _ = evaluation.evaluation_graphs()
    graph = next(g for g in graphs if g.case_id == "wh-crt")
    payload = json.loads(evaluation.explicit_coverage_messages(graph)[1]["content"])
    required = payload["required_output_fields"]
    assert required["fact_ids"] == [f.fact_id for f in graph.facts]
    assert required["edge_ids"] == [] and "visual_type" not in required
    first_limit = next(f for f in graph.facts if f.kind == "numerical_limit" and f.text.startswith("15"))
    hero = evaluation.proposal_for(graph, "parameter_hero", "Draw attention to the first number.",
                                   emphasis_fact_ids=(first_limit.fact_id,))
    assert validate_visual_intent(graph, hero, trusted=graph).status == "verified"
    assert not evaluation._hero_scope_is_complete(graph, hero)


def test_configured_credentials_require_authorization_before_requests(monkeypatch, tmp_path):
    original, controls, unseen = evaluation.evaluation_graphs()
    graphs = original[:1]
    monkeypatch.setattr(evaluation, "OUT", tmp_path)
    monkeypatch.setattr(evaluation, "_protect", lambda: {})
    monkeypatch.setattr(evaluation, "evaluation_graphs", lambda: (graphs, controls, unseen))
    monkeypatch.setattr(evaluation, "_control_evidence", lambda *_: {graphs[0].case_id: []})
    monkeypatch.setattr(evaluation, "Settings", lambda: Settings(_env_file=None, llm_api_key="fixture-key"))
    monkeypatch.setattr(evaluation, "_comparison_pngs", lambda *_: None)
    monkeypatch.setattr(evaluation, "_render_bundle",
                        lambda *_: {"slides": [{"case_id": graphs[0].case_id}], "crosswalk": []})
    def should_not_invoke(*_args, **_kwargs):
        raise AssertionError("The provider must stay idle without authorization.")
    monkeypatch.setattr(evaluation, "request_visual_intents", should_not_invoke)
    run = evaluation._run_evaluation(authorized=False)
    report = json.loads((run / "PROVIDER_INVOCATION_REPORT.json").read_bytes())
    manifest = json.loads((run / "CURRENT_RUN.json").read_bytes())
    assert report["credentials_present"] and report["status"] == "LIVE NOT RUN"
    assert report["attempts"] == 0 and report["reported_input_tokens"] is None
    assert manifest["live_decks"] == [] and manifest["status"] == "live_not_run"


def test_provider_capture_keeps_response_metadata_and_redacts_raw_payload():
    graphs, _, _ = evaluation.evaluation_graphs()
    graph = graphs[0]
    proposal = evaluation.proposal_for(graph, "conditional_response", "redact this free text")
    raw = proposal.model_dump(mode="json")
    raw["unexpected"] = "fixture credential 123"
    raw["dataset_id"] = "sk-test-secret"
    message = SimpleNamespace(tool_calls=[SimpleNamespace(function=SimpleNamespace(arguments=json.dumps(raw)))])
    response = SimpleNamespace(id="chatcmpl-test", model="stub-model-version", _request_id="req-test",
                               usage=SimpleNamespace(prompt_tokens=17, completion_tokens=5, total_tokens=22),
                               choices=[SimpleNamespace(message=message)])
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create_with_completion=lambda **_: (proposal, response))))
    intents, logs = request_visual_intents([graph], Settings(_env_file=None), client=client, capture_raw=True)
    assert intents[graph.case_id] == proposal
    event = logs[0]
    assert event["response_id"] == "chatcmpl-test" and event["total_tokens"] == 22
    assert event["raw_structured_redacted"]["unrecognized_field_count"] == 1
    fields = event["raw_structured_redacted"]["fields"]
    assert fields["design_rationale"] == "[redacted rationale]" and fields["dataset_id"] == "[redacted]"
    assert "fixture credential" not in str(event)
