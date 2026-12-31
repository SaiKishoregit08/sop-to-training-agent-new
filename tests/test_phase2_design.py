import json
from pathlib import Path

import httpx
import pytest

from src.prompt_engine.eligibility import EligibilityError
from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget, InstructionalDesignPackage
from src.prompt_engine.training_intelligence.design_provider import InstructionalDesignProvider
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.wire import request_v2
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase12_cases import package
from tests.benchmarks.phase1_run import read


HOLDOUT = Path(__file__).with_name("benchmarks") / "phase2_design_holdout_v1.json"
CONFIRMATION = HOLDOUT.with_name("phase2_design_confirmation_v1.json")


class FixedSelection:
    protocol = "2.1"

    def __init__(self, labels):
        self.labels = labels

    def __call__(self, payload, limit):
        _, compact, expand = request_v2(payload, indexed=True)
        mapping = {"teach": "TEACH_DIRECTLY", "reference": "SUPPORTING_REFERENCE",
                   "exclude": "EXCLUDE_NON_INSTRUCTIONAL", "review": "REVIEW_REQUIRED"}
        rows = [dict(id=alias["id"], span_id=alias["span_id"], disposition=mapping[self.labels[item["id"]]])
                for item, alias in zip(payload["targets"], compact["targets"], strict=True)]
        return expand({"items": rows}, {})


def fixture(document):
    pkg = package("d0")
    labels, objectives = {}, {}
    reqs = pkg.modules[0].requirements
    for req, (wording, label, verb) in zip(reqs, document["items"], strict=True):
        req.statement = wording
        labels[req.req_id + "/1"] = label
        objectives[req.req_id] = verb
    cfg = offline(draft=True)
    selection = analyze(pkg, cfg, FixedSelection(labels), budget=Budget(repairs=0))
    return pkg, cfg, selection, labels, objectives


def valid_items(payload):
    return [dict(requirement_id=row["requirement_id"], evidence_ids=row["evidence_ids"],
                 objective=row["objective_options"][0], strategy=row["strategy_options"][0],
                 lines=row["verified_concise_option"], join_previous=False, introduce_early=False)
            for row in payload["targets"]]


def flatten(result):
    return {point.requirement_id: point for unit in result.units for point in unit.points}


@pytest.mark.parametrize("document", read(HOLDOUT))
def test_independent_holdout(document):
    pkg, cfg, selection, labels, _ = fixture(document)
    result = design_instruction(pkg, cfg, selection, provider=lambda p, _: {"items": valid_items(p)})
    assert result == InstructionalDesignPackage.model_validate_json(result.model_dump_json())
    assert {r.evidence_id for r in result.evidence_coverage if r.disposition == "teaching"} == {
        key for key, label in labels.items() if label == "teach"}
    assert len(result.evidence_coverage) == len(labels)
    assert all(row["complete"] for row in result.requests)
    assert not result.corrections


def test_confirmation_objectives():
    pkg, cfg, selection, _, verbs = fixture(read(CONFIRMATION)[0])
    result = design_instruction(pkg, cfg, selection)
    assert {o.id[4:]: o.verb for o in result.objectives} == {
        key: verb for key, verb in verbs.items() if verb}


@pytest.mark.parametrize(("field", "bad"), [
    ("lines", ("Raise the limit to 95 cm.",)),
    ("lines", ("Would you open the shutter?",)),
    ("lines", ("The supervisor may verify the release seal.",)),
    ("objective", "Document"),
    ("strategy", "form_walkthrough"),
    ("join_previous", True),
    ("introduce_early", True),
    ("evidence_ids", ("foreign",)),
])
def test_scoped_repair_preserves_unrelated_units(field, bad):
    pkg, cfg, selection, _, _ = fixture(read(HOLDOUT)[1])
    first_key = pkg.modules[0].requirements[2].req_id
    baseline = design_instruction(pkg, cfg, selection)
    calls = []

    def provider(payload, _):
        calls.append(payload)
        items = valid_items(payload)
        if payload["repair"]:
            assert list(payload["repair"]) == [first_key]
            assert payload["repair"][first_key]["allowed_fields"] == [field]
            return {"items": [{"requirement_id": first_key, field: items[0][field]}]}
        for row in items:
            if row["requirement_id"] == first_key:
                row[field] = bad
        return {"items": items}

    result = design_instruction(pkg, cfg, selection, provider=provider)
    assert flatten(result) == flatten(baseline) and result.objectives == baseline.objectives
    assert any(event.revalidated and field in event.fields for event in result.corrections)
    assert len([p for p in calls if p["repair"]]) == int(field != "evidence_ids")


def test_rejects_unrelated_repair_and_restores_missing_rows():
    pkg, cfg, selection, _, _ = fixture(read(HOLDOUT)[0])
    baseline = design_instruction(pkg, cfg, selection)

    def provider(payload, _):
        return {"items": [{"requirement_id": "foreign"}]} if payload["repair"] else {"items": []}

    result = design_instruction(pkg, cfg, selection, provider=provider)
    assert flatten(result) == flatten(baseline)
    assert any(c.mechanism == "repair_denied" for c in result.corrections)
    assert all(r.disposition != "teaching" for r in result.evidence_coverage if r.unit_id is None)


def test_related_grouping_and_foundation_order():
    pkg, cfg, selection, _, _ = fixture(read(HOLDOUT)[0])
    def provider(payload, _):
        choices = valid_items(payload)
        for choice, target in zip(choices, payload["targets"], strict=True):
            choice["join_previous"] = bool(target["join_previous"])
        return {"items": choices}
    result = design_instruction(pkg, cfg, selection, provider=provider)
    assert len(result.units[0].points) == 2
    assert result.learning_sequence[0] == result.units[0].id


def test_budget_zero_preserves_content_without_provider_call():
    pkg, cfg, selection, _, _ = fixture(read(HOLDOUT)[0])
    def forbidden(*_):
        pytest.fail("provider call exceeded budget")
    result = design_instruction(pkg, cfg, selection, provider=forbidden, budget=DesignBudget(requests=0))
    assert result.units and not result.requests


def test_mismatched_package_is_rejected():
    pkg, cfg, selection, _, _ = fixture(read(HOLDOUT)[0])
    pkg.document_metadata.title = "Different document"
    with pytest.raises(ValueError, match="Handoff source and eligibility"):
        design_instruction(pkg, cfg, selection)


def test_approval_gate_and_draft_label():
    pkg, cfg, _, labels, _ = fixture(read(HOLDOUT)[0])
    pkg.review_status.approval_status = "DRAFT"
    pkg.review_status.is_training_eligible = False
    selection = analyze(pkg, cfg, FixedSelection(labels), budget=Budget(repairs=0))
    assert design_instruction(pkg, cfg, selection).watermark == "NOT APPROVED / INTERNAL REVIEW"
    with pytest.raises(EligibilityError):
        design_instruction(pkg, offline(), selection)


def test_real_sdk_wire_with_mock_http(monkeypatch):
    pkg, cfg, selection, _, _ = fixture(read(HOLDOUT)[0])
    cfg = cfg.model_copy(update=dict(llm_model="gpt-5.6-luna", llm_api_key="fixture-only",
                                     llm_base_url="https://offline.invalid/v1", llm_request_interval_seconds=0))
    budget = DesignBudget(requests=2, repair_requests=0)
    client = InstructionalDesignProvider(cfg, budget, consent=True)

    def mock(req):
        wire = json.loads(req.content)
        assert wire["model"] == "gpt-5.6-luna" and wire["reasoning_effort"] == "none"
        assert wire["max_completion_tokens"] == 900 and "temperature" not in wire
        payload = json.loads(wire["messages"][1]["content"])
        calls = [dict(id="fixture", type="function", function=dict(
            name=wire["tools"][0]["function"]["name"], arguments=json.dumps({"items": valid_items(payload)})))]
        return httpx.Response(200, request=req, json=dict(
            id="fixture", model=cfg.llm_model, created=0, object="chat.completion",
            choices=[dict(index=0, finish_reason="tool_calls", message=dict(role="assistant", tool_calls=calls))],
            usage=dict(prompt_tokens=100, completion_tokens=50, total_tokens=150)))

    monkeypatch.setattr(client.client.client._client, "_send_single_request", mock)
    result = design_instruction(pkg, cfg, selection, provider=client, budget=budget)
    assert len(client.usage) == 2 and all(row["complete"] for row in result.requests)
    assert not result.corrections
