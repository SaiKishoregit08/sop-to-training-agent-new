import json

import httpx
import pytest

from src.core.llm_options import completion_options
from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.wire import request_v2
from src.validation.source_grounding_gate import SourceGroundingReport
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase12_cases import package
from tests.benchmarks.phase1_control import controlled


def choice(key, basis, disposition="TEACH_DIRECTLY"):
    return dict(id=key, disposition=disposition, basis=basis)


def test_v2_recovers_core_and_isolates_ids():
    data = dict(targets=[dict(id=k) for k in ("a", "b", "c")], repair=None)
    _, _, expand = request_v2(data)
    row = {}
    batch = expand({"items": [dict(choice("E1", "x"), concepts=["invalid"]),
                               choice("E2", "y"), choice("E2", "z"),
                               choice("E3", "z", "invalid"), choice("FOREIGN", "x")],
                    "links": ["malformed"]}, row)
    assert [d.id for d in batch.decisions] == ["a"]
    assert {r.code for r in batch.wire_findings} == {
        "dropped_optional_metadata", "duplicate_decision", "invalid_core_fields"}
    assert row["foreign_items"] == 1
    _, _, repair = request_v2(dict(data, repair={"a": {"findings": ["missing_decision"]}}))
    with pytest.raises(ValueError, match="Foreign repair target"):
        repair({"items": [choice("FOREIGN", "x")]}, {})


@pytest.mark.parametrize("model", ["gpt-5.6-luna", "gpt-4o-mini"])
def test_sdk_budget_and_partial_response(monkeypatch, model):
    settings = offline(draft=True).model_copy(update=dict(llm_model=model, llm_api_key="offline-only",
                                                            llm_base_url="https://offline.invalid/v1"))
    client = Provider(settings, consent=True, protocol="2.0", max_requests=1, max_input=20000, max_output=900)
    assert client.client.client.max_retries == 0

    def answer(request):
        body = json.loads(request.content)
        assert body["model"] == model
        expected = "max_completion_tokens" if model == "gpt-5.6-luna" else "max_tokens"
        assert body[expected] == 900
        if model == "gpt-5.6-luna":
            assert body["reasoning_effort"] == "none" and "temperature" not in body
        targets = json.loads(body["messages"][-1]["content"])["targets"]
        rows = [choice(target["id"], target["text"]) for target in targets]
        rows[-1]["disposition"] = "invalid"
        calls = [dict(id="fixture", type="function", function=dict(
            name=body["tools"][0]["function"]["name"], arguments=json.dumps({"items": rows})))]
        return httpx.Response(200, request=request, json=dict(
            id="fixture", model=model, created=0, object="chat.completion",
            choices=[dict(index=0, finish_reason="stop",
                          message=dict(role="assistant", tool_calls=calls))]))

    monkeypatch.setattr(client.client.client._client, "_send_single_request", answer)
    result = analyze(package("roles"), settings, client, budget=Budget(output_tokens=900))
    assert len(client.usage) == 1 and client.usage[0]["unknown_usage"]
    assert client.usage[0]["salvaged"] == 1
    assert [d.final for d in result.decisions] == ["TEACH_DIRECTLY", "REVIEW_REQUIRED"]


def sample():
    pkg = package("roles")
    req = pkg.modules[0].requirements[0]
    req.statement = "Before release, the operator must keep the chamber below 65 \u00b0C."
    req.verbatim_limits = ["65 \u00b0C"]
    claims = [dict(requirement_id=r.req_id, source=r.source, action_or_condition=r.statement,
                   group_label=r.group_label, source_spans=[r.statement], status="verified", reason="fixture")
              for r in pkg.modules[0].requirements]
    grounding = SourceGroundingReport(sop_id=pkg.document_metadata.sop_id, passed=True, strict_mode=True,
        total_source_chunks=2, extracted_requirements_count=2, extracted_annexures_count=0,
        missing_numeric_tokens=[], uncovered_binding_sections=[], unindexed_annexure_sections=[],
        issues=[], claim_evidence=claims)
    return pkg, grounding


def test_scoped_quantity_correction_and_handoff():
    pkg, grounding = sample()
    settings = offline(draft=True)

    def wrong(data, n):
        _, compact, expand = request_v2(data)
        targets = compact["targets"]
        rows = [choice(t["id"], t["text"].replace("65", "70").replace("\u00b0C", "\u00b0F")) for t in targets]
        return expand({"items": rows}, {})

    result = analyze(pkg, settings, wrong, grounding=grounding, corrections=True)
    event, = result.corrections
    assert event.mechanism == "deterministic" and event.revalidated
    assert "70 \u00b0F" in event.before.basis and "65 \u00b0C" in event.corrected.basis
    handoff = build_handoff(pkg, settings, result, grounding=grounding)
    assert handoff.units[0].limits == ("65 \u00b0C",)
    assert handoff.watermark == result.inventory.watermark
    assert handoff.ready_for_experimental_design
    pkg.modules[0].requirements[0].source.page = 2
    with pytest.raises(ValueError, match="match"):
        build_handoff(pkg, settings, result, grounding=grounding)


def test_fallback_requires_exact_claim():
    pkg, grounding = sample()

    def outage(*args):
        raise TimeoutError

    opts = dict(corrections=True, budget=Budget(repairs=0))
    assert all(d.final == "REVIEW_REQUIRED" for d in analyze(pkg, offline(draft=True), outage, **opts).decisions)
    result = analyze(pkg, offline(draft=True), outage, grounding=grounding, **opts)
    assert all(d.final == "TEACH_DIRECTLY" for d in result.decisions)
    assert len(result.corrections) == 2
    grounding.claim_evidence[0].source_spans = ["unrelated"]
    result = analyze(pkg, offline(draft=True), outage, grounding=grounding, **opts)
    assert result.decisions[0].final == "REVIEW_REQUIRED"


def test_provider_options_keep_non_luna_route_policy():
    assert completion_options("openai", "gpt-4o-mini", temperature=0.2, limit=17) == {
        "temperature": 0.2, "max_tokens": 17}
    assert completion_options("azure", "deployment", limit=17, completion_limit=True) == {
        "max_completion_tokens": 17}



@pytest.mark.parametrize("status", [400, 429, None])
def test_provider_transport_failures_are_bounded(monkeypatch, status):
    settings = offline(draft=True).model_copy(update=dict(llm_model="gpt-5.6-luna", llm_api_key="offline-only",
                                                            llm_base_url="https://offline.invalid/v1"))
    client = Provider(settings, consent=True, protocol="2.0", max_requests=2, max_input=20000, max_output=1800)

    def fail(request):
        if status is None:
            raise httpx.ReadTimeout("offline fixture", request=request)
        return httpx.Response(status, request=request, json={"error": {"message": "offline fixture"}})

    monkeypatch.setattr(client.client.client._client, "_send_single_request", fail)
    result = analyze(package("roles"), settings, client, budget=Budget(output_tokens=900, repairs=0))
    assert len(client.usage) == 1 and client.usage[0]["status"] == status
    assert client.usage[0]["unknown_usage"] and client.stopped == (status == 400)
    assert all(d.final == "REVIEW_REQUIRED" for d in result.decisions)


def test_targeted_repair_records_affected_only():
    def respond(data, limit):
        batch = controlled(data, limit)
        if not data["repair"]:
            batch["decisions"].pop()
        else:
            assert len(data["targets"]) == 1
            assert data["repair"][data["targets"][0]["id"]]["findings"] == ["missing_decision"]
        return batch

    result = analyze(package("roles"), offline(draft=True), respond, corrections=True)
    event, = result.corrections
    assert event.mechanism == "targeted_ai" and event.revalidated
    assert event.finding.evidence_id == result.decisions[1].id
    assert result.decisions[0].proposed == result.decisions[0].reconciled


def test_wrong_condition_prevents_quantity_repair():
    pkg, grounding = sample()

    def propose(data, limit):
        _, compact, expand = request_v2(data)
        return expand({"items": [choice(t["id"], t["text"].replace("Before release", "After release")
                                        .replace("65", "70")) for t in compact["targets"]]}, {})
    result = analyze(pkg, offline(draft=True), propose, grounding=grounding,
                     corrections=True, budget=Budget(repairs=0))
    assert result.decisions[0].final == "REVIEW_REQUIRED"
    assert not result.corrections


@pytest.mark.parametrize(("text", "final"), [
    ("Operators may consult the atlas for illustrations.", "SUPPORTING_REFERENCE"),
    ("Operators must consult the atlas before release.", "REVIEW_REQUIRED"),
    ("Operators may consult the atlas only after clearance.", "REVIEW_REQUIRED"),
])
def test_optional_consultation_retains_mandatory_distinction(text, final):
    pkg = package("roles")
    pkg.modules[0].requirements[0].statement = text

    def propose(data, limit):
        _, compact, expand = request_v2(data)
        return expand({"items": [
            choice(t["id"], t["text"], "SUPPORTING_REFERENCE" if t["text"] == text else "TEACH_DIRECTLY")
            for t in compact["targets"]
        ]}, {})

    result = analyze(pkg, offline(draft=True), propose, corrections=True, budget=Budget(repairs=0))
    assert result.decisions[0].final == final
