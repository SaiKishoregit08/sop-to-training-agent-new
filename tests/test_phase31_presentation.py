import json
from pathlib import Path

import httpx

from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from src.prompt_engine.training_intelligence.presentation import compile_presentation, plan_presentation, PresentationPlan
from src.prompt_engine.training_intelligence.presentation_provider import PresentationProvider
from tests.test_phase2_design import fixture
from tests.test_phase3_presentation import sample


def test_track_grouping_and_legacy_archive():
    args = sample()
    old = plan_presentation(*args,version="1.0")
    new = plan_presentation(*args)
    assert len(old.slides)==5 and len(new.slides)==3
    assert [s.visual for s in new.slides]==["independent_checks","safety_and_response","record_cards"]
    assert new.slides[0].points[-1].requirement_id.endswith("006")
    assert new.slides[0].grouping_rationale and new.slides[2].standalone_reason
    assert "no arrows" in compile_presentation(*args,new).lower()
    assert compile_presentation(*args,PresentationPlan.model_validate_json(old.model_dump_json()))


def test_labeled_holdout_and_conflicts():
    case = json.loads(Path("tests/benchmarks/phase31_holdout.json").read_text(encoding="utf8"))
    pkg,cfg,sel,_,_ = fixture(case)
    args = pkg,cfg,sel,design_instruction(pkg,cfg,sel)
    plan = plan_presentation(*args)
    indexes = {int(p.requirement_id[-3:]):s for s in plan.slides for p in s.points}
    for group in case["required_groups"]:
        assert len({indexes[k].id for k in group})==1
    assert all(len(indexes[k].points)==1 for k in case["isolated"])
    assert all(indexes[int(k)].visual==v for k,v in case["visuals"].items())
    assert "Open the staging gate" not in compile_presentation(*args,plan)
    assert sum(e.disposition=="unresolved" for e in plan.evidence)==2


def test_mock_transport_model_and_scope(monkeypatch):
    pkg,cfg,sel,design = sample()
    cfg = cfg.model_copy(update={"llm_model":"gpt-5.6-luna","llm_api_key":"offline",
                                "llm_base_url":"https://offline.invalid/v1","llm_request_interval_seconds":0})
    cap = DesignBudget(requests=2,repair_requests=1)
    provider = PresentationProvider(cfg,cap,consent=True)
    captures = []
    def reply(req):
        body=json.loads(req.content)
        assert body["model"]=="gpt-5.6-luna" and body["reasoning_effort"]=="none"
        assert "temperature" not in body and body["max_completion_tokens"]==900
        data=json.loads(body["messages"][1]["content"])
        captures.append(data)
        rows=[{"block_id":k,"option_id":next(iter(options))} for k,options in data["blocks"].items()]
        if len(captures)==1:
            rows[0]["option_id"]="invalid"
        else:
            assert len(rows)==1 and list(data["blocks"])==list(data["repair"])
        return httpx.Response(200,request=req,json={"id":"offline","object":"chat.completion","created":0,
            "model":"gpt-5.6-luna","choices":[{"index":0,"finish_reason":"tool_calls","message":{"role":"assistant",
            "tool_calls":[{"id":"mock","type":"function","function":{"name":body["tools"][0]["function"]["name"],
            "arguments":json.dumps({"items":rows})}}]}}],
            "usage":{"prompt_tokens":50,"completion_tokens":20,"total_tokens":70}})
    monkeypatch.setattr(provider.client.client._client,"_send_single_request",reply)
    plan=plan_presentation(pkg,cfg,sel,design,provider=provider,budget=cap)
    assert len(provider.usage)==2 and plan.corrections[0]["mechanism"]=="targeted_ai"
    assert compile_presentation(pkg,cfg,sel,design,plan)
