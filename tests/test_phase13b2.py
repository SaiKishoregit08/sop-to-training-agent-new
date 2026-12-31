import json
import httpx
import pytest

from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.training_intelligence.binding import normalized_quote, source_spans
from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.evidence_index import build
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.reconciliation import dependencies
from src.prompt_engine.training_intelligence.wire import request_v2
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase12_cases import package
from tests.test_phase13b import sample


@pytest.mark.parametrize("style", [
    '"{text}"', 'Source: "{text}" This statement gives the required action.',
    '{citation} \u2014 \u201c{text}\u201d', '{text} ({citation})', '**{text}**',
])
def test_exact_wrappers(style):
    pkg, _ = sample()
    unit = build(pkg, offline(draft=True)).units[0]
    assert normalized_quote(style.format(text=unit.text, citation=unit.citation), unit) == unit.text


@pytest.mark.parametrize("style", [
    'Other section | p. 12 \u2014 "{text}"', '"{text}" It applies instead during cleaning.',
    '"{text}" The limit is 70 \u00b0C.', '"{text}" The following source says "omit the condition".',
])
def test_unsafe_wrappers(style):
    pkg, _ = sample()
    unit = build(pkg, offline(draft=True)).units[0]
    assert normalized_quote(style.format(text=unit.text), unit) is None
    assert normalized_quote('"'+unit.text.replace('65','70')+'"', unit) is None
    assert normalized_quote('"'+unit.text.replace('Before release, ','')+'"', unit) is None
    repeated = unit.model_copy(update={"original":unit.text+" "+unit.text})
    assert normalized_quote('"'+unit.text+'"', repeated) is None


class Indexed:
    protocol = "2.1"

    def __init__(self, foreign=False, wrong_scope=False, deny=False):
        self.foreign = foreign
        self.wrong_scope = wrong_scope
        self.deny = deny

    def __call__(self, data, limit):
        _, compact, expand = request_v2(data,indexed=True)
        rows = [dict(id=t["id"],span_id=t["span_id"],disposition="TEACH_DIRECTLY")
                for t in compact["targets"]]
        if data["repair"]:
            feedback = next(iter(compact["repair"].values()))
            assert feedback["fields"] == ("span_id",)
            if self.deny:
                raise PermissionError("fixture quota")
            if self.wrong_scope:
                rows[0]["disposition"] = "TEACH_CONCISELY"
        elif self.foreign:
            rows[0]["span_id"] = rows[1]["span_id"]
        return expand({"items":rows},{})


def test_spans_bind_to_target_and_document():
    pkg = package("roles")
    cfg = offline(draft=True)
    inventory = build(pkg,cfg)
    def make(i):
        return source_spans(i,dependencies({u.id:u for u in i.units}))
    one = make(inventory)
    assert one == make(build(pkg,cfg))
    pkg.document_metadata.version = "fixture revision"
    two=make(build(pkg,cfg))
    assert one.keys()==two.keys() and not {s.id for s in one.values()} & {s.id for s in two.values()}
    r = analyze(pkg,cfg,Indexed(foreign=True),budget=Budget(repairs=0))
    assert r.decisions[0].final == "REVIEW_REQUIRED"
    assert r.decisions[0].validation[0].layer == "grounding"
    assert r.decisions[1].final == "TEACH_DIRECTLY"


@pytest.mark.parametrize(("wrong_scope","deny","status","event"), [
    (False,False,"TEACH_DIRECTLY","targeted_ai"),
    (True,False,"REVIEW_REQUIRED","repair_unsuccessful"),
    (False,True,"REVIEW_REQUIRED","repair_denied"),
])
def test_span_only_repair(wrong_scope,deny,status,event):
    r = analyze(package("roles"),offline(draft=True),Indexed(True,wrong_scope,deny))
    assert r.decisions[0].final==status
    assert r.corrections[0].mechanism==event
    assert r.decisions[1].resolution=="first_attempt"


def test_indexed_sdk(monkeypatch):
    cfg = offline(draft=True).model_copy(update=dict(llm_model="gpt-5.6-luna",llm_api_key="offline-only",
                                                       llm_base_url="https://offline.invalid/v1"))
    client=Provider(cfg,consent=True,max_requests=1,max_input=14000,max_output=900,protocol="2.1")
    def mock(req):
        body=json.loads(req.content)
        assert body["model"]=="gpt-5.6-luna" and body["reasoning_effort"]=="none"
        data=json.loads(body["messages"][-1]["content"])
        assert data["selection_contract"]=="2.1"
        rows=[dict(id=t["id"],span_id=t["span_id"],disposition="TEACH_DIRECTLY") for t in data["targets"]]
        calls=[dict(id="fixture",type="function",function=dict(name=body["tools"][0]["function"]["name"],
                                                               arguments=json.dumps({"items":rows})))]
        return httpx.Response(200,request=req,json=dict(id="fixture",model="gpt-5.6-luna",created=0,
            object="chat.completion",choices=[dict(index=0,finish_reason="tool_calls",
                                                 message=dict(role="assistant",tool_calls=calls))]))
    monkeypatch.setattr(client.client.client._client,"_send_single_request",mock)
    r=analyze(package("roles"),cfg,client,budget=Budget(output_tokens=900))
    assert len(client.usage)==1
    assert all(d.reconciled.basis and d.reconciled.span_id for d in r.decisions)



@pytest.mark.parametrize("disposition", ["SUPPORTING_REFERENCE", "EXCLUDE_NON_INSTRUCTIONAL"])
def test_valid_span_cannot_remove_conditional_duty(disposition):
    pkg,_ = sample()
    class Removal(Indexed):
        def __call__(self,data,limit):
            _,compact,expand=request_v2(data,indexed=True)
            return expand({"items":[dict(id=t["id"],span_id=t["span_id"],disposition=disposition)
                                     for t in compact["targets"]]}, {})
    r = analyze(pkg,offline(draft=True),Removal(),budget=Budget(repairs=0))
    assert r.decisions[0].final=="REVIEW_REQUIRED"
    assert any(f.layer=="safety" for f in r.decisions[0].validation)
    assert {e.mechanism for e in r.corrections}=={"unresolved"}
