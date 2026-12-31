"""Source boundaries and matched-provider controls for the long-lesson shadow path."""
from pathlib import Path

import pytest

from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.presentation import compile_presentation, plan_presentation
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase12_cases import package
from tests.benchmarks.phase1_run import read
from tests.test_phase2_design import FixedSelection
from tests.test_phase32_presentation import choose_first


SYNTHETIC = Path(__file__).with_name("benchmarks") / "phase321_synthetic.json"


def long_fixture(document):
    pkg = package("d0")
    pkg.document_metadata.sop_id = document["id"]
    pkg.document_metadata.title = document["title"]
    reqs = pkg.modules[0].requirements
    template = reqs[0]
    reqs.clear()
    labels = {}
    for index, item in enumerate(document["items"], 1):
        req = template.model_copy(deep=True)
        req.req_id = f"M01-REQ-{index:03}"
        req.statement = item["text"]
        req.group_label = f"Synthetic source item {index}"
        req.presentation = "checklist"
        req.source.section = item["section"]
        reqs.append(req)
        labels[req.req_id + "/1"] = item["label"]
    cfg = offline(draft=True)
    selection = analyze(pkg, cfg, FixedSelection(labels), budget=Budget(repairs=0))
    return (pkg, cfg, selection, design_instruction(pkg, cfg, selection)), labels


def membership(plan):
    return [tuple(int(p.requirement_id.rsplit("-", 1)[1]) for p in s.points) for s in plan.slides]


@pytest.mark.parametrize("document", read(SYNTHETIC)["documents"])
def test_certified_long_lessons(document):
    args, labels = long_fixture(document)
    baseline = plan_presentation(*args, version="1.2")
    calls = []

    def provider(payload, limit):
        calls.append(payload)
        return choose_first(payload, limit)

    plan = plan_presentation(*args, version="1.3", provider=provider,
                             budget=DesignBudget(items_per_call=3, estimated_input=200_000))
    assert calls[0]["lesson"]["phase"] == "global_blueprint"
    assert len(calls) > 3
    assert all(call["lesson"]["phase"] == "topic_layout" for call in calls[1:])
    assert len(calls[0]["lesson"]["inventory"]) == sum(v == "teach" for v in labels.values())
    assert len(plan.slides) < len(baseline.slides)
    groups = membership(plan)
    for pair in document["required_pairs"]:
        assert any(set(pair) <= set(group) for group in groups)
    for item in document["isolated"]:
        assert (item,) in groups
    assert {eid for s in plan.slides for p in s.points for eid in p.evidence_ids} == {
        eid for eid, disposition in labels.items() if disposition == "teach"
    }
    prompt = compile_presentation(*args, plan)
    assert "NOT APPROVED / INTERNAL REVIEW" in prompt
    assert "M01-REQ" not in prompt and "during the transport check" not in prompt


def test_foreign_topic_response_is_scoped_and_fallback_matches():
    args, _ = long_fixture(read(SYNTHETIC)["documents"][0])
    injected = False

    def provider(payload, limit):
        nonlocal injected
        decision = choose_first(payload, limit)
        if payload["lesson"]["phase"] == "topic_layout" and not injected:
            injected = True
            decision["items"][0]["option_id"] = "foreign"
        return decision

    repaired = plan_presentation(*args, version="1.3", provider=provider)
    offline_plan = plan_presentation(*args, version="1.3")
    assert compile_presentation(*args, repaired) == compile_presentation(*args, offline_plan)
    assert len(repaired.corrections) == 1
    assert repaired.corrections[0]["mechanism"] == "targeted_ai"
    assert len([r for r in repaired.requests if r["repair"]][0]["scope"]) == 1
    assert any(row.get("validation", {}).get("rejected") for row in repaired.requests)
