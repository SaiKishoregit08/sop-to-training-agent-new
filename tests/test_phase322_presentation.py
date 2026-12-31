"""Request completeness, safe partial recovery and unchanged prompt safeguards."""
import json
from unittest.mock import patch

import httpx
import pytest

from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from src.prompt_engine.training_intelligence.presentation import compile_presentation, plan_presentation
from src.prompt_engine.training_intelligence.presentation_provider import PresentationProvider
from src.prompt_engine.training_intelligence.presentation_wire import BoundRequest, PROTOCOL, TOOL_NAME
from tests.benchmarks.phase0_run import offline
from tests.test_phase321_presentation import long_fixture


def diagnostic_document():
    from tests.test_phase321_presentation import SYNTHETIC, read

    source = read(SYNTHETIC)["documents"][0]
    source["id"] = "lens-preflight-options"
    source["title"] = "Synthetic lens station readiness"
    source["items"].insert(3, dict(source["items"][0], text="Check the station light for a current inspection tag."))
    source["required_pairs"] = [[1, 2], [2, 3], [5, 6]]
    source["allowed_pairs"] = [[1, 3], [1, 4], [2, 4], [3, 4]]
    source["isolated"] = [n+1 for n in source["isolated"]]
    return source


def tool_reply(request, arguments, *, model="gpt-5.6-luna", calls=1):
    body = json.loads(request.content)
    tool = {"id": "mock", "type": "function", "function": {
        "name": body["tools"][0]["function"]["name"], "arguments": arguments,
    }}
    return httpx.Response(200, request=request, json={
        "id": "mock", "object": "chat.completion", "created": 0, "model": model,
        "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
            "role": "assistant", "tool_calls": [tool] * calls,
        }}],
    })


def mock_settings():
    return offline(llm_model="gpt-5.6-luna").model_copy(update={
        "llm_api_key": "offline", "llm_base_url": "https://offline.invalid/v1",
        "llm_request_interval_seconds": 0,
    })


def valid_arguments(body):
    params = body["tools"][0]["function"]["parameters"]
    fields = params["properties"]["decisions"]["properties"]
    return dict(request_id=params["properties"]["request_id"]["enum"][0],
                decisions={key: spec["enum"][0] for key, spec in fields.items()})


@pytest.mark.parametrize(("variant", "finding"), [
    ("empty", "missing_scope"), ("missing", "missing_scope"), ("duplicate", "duplicate_scope"),
    ("foreign", "foreign_scope"), ("unknown", "invalid_option"), ("cross_scope", "invalid_option"),
    ("null", "invalid_option"), ("number", "invalid_option"), ("object", "invalid_option"),
    ("extra", "response_fields"), ("incomplete", "invalid_json"), ("stale", "stale_request"),
    ("old_shape", "response_fields"), ("reordered", None),
])
def test_exact_scope_contract(variant, finding):
    contract = BoundRequest({"blocks": {"LESSON": {"O1": [], "O2": []}, "SLIDE-2": {"O1": []}}, "repair": {}})
    choices = {"LESSON": "LESSON:O1", "SLIDE-2": "SLIDE-2:O1"}
    data = {"request_id": contract.id, "decisions": choices}
    if variant == "empty":
        choices.clear()
    elif variant == "missing":
        choices.pop("LESSON")
    elif variant == "foreign":
        choices["SLIDE-3"] = "SLIDE-3:O1"
    elif variant in {"unknown", "cross_scope", "null", "number", "object"}:
        choices["LESSON"] = {"unknown": "LESSON:O9", "cross_scope": "SLIDE-2:O1", "null": None,
                             "number": 1, "object": {"option": "LESSON:O1"}}[variant]
    elif variant == "extra":
        data["note"] = "extra field"
    elif variant == "stale":
        data["request_id"] = "stale"
    elif variant == "old_shape":
        data = {"items": []}
    elif variant == "reordered":
        data["decisions"] = dict(reversed(tuple(choices.items())))
    raw = json.dumps(data)
    if variant == "duplicate":
        raw = raw.replace('"LESSON": "LESSON:O1"', '"LESSON": "LESSON:O1", "LESSON": "LESSON:O2"')
    if variant == "incomplete":
        raw = raw[:-1]
    result = contract.decode(raw)
    assert result.complete == (finding is None)
    if finding:
        assert finding in {reason for _, reason in result.findings}
    if variant in {"duplicate", "missing", "cross_scope"}:
        assert result.accepted == {"SLIDE-2": "O1"}


@pytest.mark.parametrize("fault", ["missing", "duplicate", "foreign", "cross_scope", "multiple", "bad_repair"])
def test_real_sdk_scoped_repair(fault):
    settings = mock_settings()
    args, _ = long_fixture(diagnostic_document())
    budget = DesignBudget(requests=15, repair_requests=2, items_per_call=8, estimated_input=100_000)
    provider = PresentationProvider(settings, budget, consent=True)
    injected = False
    scopes = []

    def respond(request):
        nonlocal injected
        body = json.loads(request.content)
        assert body["reasoning_effort"] == "none" and "temperature" not in body
        assert body["tool_choice"]["function"]["name"] == TOOL_NAME
        assert body["tools"][0]["function"]["strict"] is True
        payload = json.loads(body["messages"][1]["content"])
        valid = valid_arguments(body)
        decisions = valid["decisions"]
        shape = body["tools"][0]["function"]["parameters"]
        assert set(shape["properties"]["decisions"]["required"]) == set(payload["blocks"])
        if payload["repair"]:
            assert set(payload["repair"]) == set(decisions)
            scopes.append(set(decisions))
            if fault == "bad_repair":
                decisions["foreign"] = "foreign:O1"
        if not injected and len(decisions) > 1:
            injected = True
            first, second = list(decisions)[:2]
            if fault == "multiple":
                return tool_reply(request, json.dumps(valid), calls=2)
            if fault == "foreign":
                decisions[first] = "foreign:O1"
                decisions["foreign"] = "foreign:O1"
            elif fault == "cross_scope":
                decisions[first] = decisions[second]
            elif fault == "duplicate":
                raw = json.dumps(valid)
                pair = json.dumps({first: decisions[first]})[1:-1]
                return tool_reply(request, raw.replace(pair, pair + ", " + pair))
            else:
                del decisions[first]
        return tool_reply(request, json.dumps(valid))

    with patch.object(provider.client.client._client, "_send_single_request", side_effect=respond):
        actual = plan_presentation(*args, version=PROTOCOL, provider=provider, budget=budget)
    expected = plan_presentation(*args, version=PROTOCOL)
    assert compile_presentation(*args, actual) == compile_presentation(*args, expected)
    assert injected and len(scopes) == 1
    assert len(scopes[0]) == (8 if fault == "multiple" else 1)
    assert sum(not r["structured_valid"] for r in provider.usage) == (2 if fault == "bad_repair" else 1)
    assert all(e["mechanism"] == ("verified_fallback" if fault == "bad_repair" else "targeted_ai")
               for e in actual.corrections)


def test_nonmatching_repair_scope_rejected_before_sdk():
    with pytest.raises(ValueError, match="Repair findings"):
        BoundRequest({"blocks": {"LESSON": {"O1": []}}, "repair": {"foreign": {}}})


@pytest.mark.parametrize("fault", [
    "missing_teaching", "incompatible_group", "unsupported_sequence", "visual_connector",
    "changed_value", "missing_citation", "unjustified_split", "overcrowded",
])
def test_uncertified_plan_mutations_use_verified_fallback(fault):
    args, _ = long_fixture(diagnostic_document())
    expected = plan_presentation(*args, version=PROTOCOL)
    slides = list(expected.slides)
    first, second = slides[:2]
    point = first.points[0]
    if fault == "missing_teaching":
        slides.pop()
    elif fault == "incompatible_group":
        slides[0] = first.model_copy(update={"points": (*first.points[:-1], slides[-1].points[0])})
    elif fault == "unsupported_sequence":
        slides[0], slides[1] = second, first
    elif fault == "visual_connector":
        slides[0] = first.model_copy(update={"layout": "Draw arrows connecting all checks in execution order."})
    elif fault == "changed_value":
        index, slide = next((i, s) for i, s in enumerate(slides)
                            if any("4 mm" in line for point in s.points for line in point.lines))
        altered = tuple(p.model_copy(update={"lines": tuple(line.replace("4 mm", "9 mm") for line in p.lines)})
                        for p in slide.points)
        slides[index] = slide.model_copy(update={"points": altered})
    elif fault == "missing_citation":
        slides[0] = first.model_copy(update={"points": (point.model_copy(update={
            "citation": point.citation.model_copy(update={"section": ""}),
        }), *first.points[1:])})
    elif fault == "unjustified_split":
        slides[:1] = [first.model_copy(update={"points": (p,)}) for p in first.points]
    else:
        slides[0] = first.model_copy(update={"points": (*first.points, *second.points)})
    invalid = expected.model_copy(update={"slides": tuple(slides)})
    with pytest.raises(ValueError):
        compile_presentation(*args, invalid)
    assert compile_presentation(*args, plan_presentation(*args, version=PROTOCOL)) == compile_presentation(*args, expected)
