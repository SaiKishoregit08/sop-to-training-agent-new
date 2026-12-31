"""Frozen indexed-evidence evaluation. Default execution uses local SDK mocks."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch
import httpx

from src.core.config import Settings
from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.orchestrator import analyze
from .phase1_run import digest, read, save
from .phase12_cases import package
from .phase13b1_live import Meter as V2Meter, cases as previous_cases

MODEL = "gpt-5.6-luna"
PILOT = ("historical-table","historical-definition","historical-scope")
INITIAL = 50
LIMIT = 900
CAP = (62,250000,55800)
REPAIR_ALLOCATION = 2
BLIND = Path(__file__).with_name("phase13b2_blind_v1.json")


def cases():
    documents = previous_cases()
    for document in read(BLIND):
        pkg = package("d0")
        labels = {}
        for req,(wording,label) in zip(pkg.modules[0].requirements, document["items"],strict=True):
            req.statement = wording
            labels[req.req_id+"/1"] = label
        documents["newblind-"+document["document"]] = (pkg,labels)
    return documents


class IndexedMeter(V2Meter):
    caps = CAP
    initial = INITIAL

    def __init__(self,cfg,folder,simulation):
        Provider.__init__(self,cfg,consent=True,max_requests=self.caps[0],max_input=self.caps[1],
                          max_output=self.caps[2],protocol="2.1")
        self.ledger = folder/"ledger.json"
        self.raw_file = folder/"tool-evidence.json"
        self.records = []
        self.pilot_passed = False
        self.simulation = simulation

    def preflight(self,req):
        body=json.loads(req.content)
        data=json.loads(body["messages"][-1]["content"])
        if (body.get("model")!=MODEL or body.get("max_completion_tokens")!=LIMIT
                or body.get("reasoning_effort")!="none" or "temperature" in body or not body.get("tools")
                or data.get("selection_contract")!="2.1"):
            self.stopped=True
            raise PermissionError("Unexpected V2.1 model request")
        if not self.pilot_passed and (self.phase=="repair" or len(self.usage)>=len(PILOT)):
            raise PermissionError("Pilot quota exhausted")
        cohort=self.tag.split("-")[0]
        if self.phase=="repair":
            submitted=sum(r["phase"]=="repair" and r["tag"].split("-")[0]==cohort for r in self.usage)
            if submitted>=REPAIR_ALLOCATION:
                raise PermissionError("Cohort repair allocation exhausted")
        elif sum(r["phase"]!="repair" for r in self.usage)>=self.initial:
            raise PermissionError("Initial allocation exhausted")
        Provider.preflight(self,req)
        self.records.append(dict(request=len(self.usage),tag=self.tag,phase=self.phase,
                                 target_keys=[t["id"] for t in data["targets"]],
                                 spans={t["id"]:t["span_id"] for t in data["targets"]},
                                 repair=data["repair"],status=None))
        save(self.raw_file,self.records)


def mock(req):
    body=json.loads(req.content)
    targets=json.loads(body["messages"][-1]["content"])["targets"]
    rows=[dict(id=t["id"],span_id=t["span_id"],disposition="TEACH_DIRECTLY") for t in targets]
    calls=[dict(id="offline",type="function",function=dict(name=body["tools"][0]["function"]["name"],
                                                           arguments=json.dumps({"items":rows})))]
    return httpx.Response(200,request=req,json=dict(id="offline",created=0,object="chat.completion",model=MODEL,
        choices=[dict(index=0,finish_reason="tool_calls",message=dict(role="assistant",tool_calls=calls))],
        usage=dict(prompt_tokens=0,completion_tokens=0,total_tokens=0)))


def run(folder,cfg,documents,meter,*, semantic_recovery=False):
    for tag in list(PILOT)+[k for k in documents if k not in PILOT]:
        meter.tag=tag
        start=len(meter.usage)
        pkg,labels=documents[tag]
        result=analyze(pkg,cfg,meter,budget=Budget(output_tokens=LIMIT,repairs=0 if tag in PILOT else 1),
                       semantic_recovery=semantic_recovery)
        assert {d.id for d in result.decisions}==labels.keys()
        save(folder/(tag+".json"),result.model_dump(mode="json"))
        ledger=meter.usage[start:]
        print(tag,result.metrics["dispositions"],len(meter.usage),flush=True)
        if meter.stopped or not ledger or (tag in PILOT and any(r["status"]!=200 for r in ledger)):
            break
        if tag==PILOT[-1]:
            meter.pilot_passed = len(meter.usage)==3 and all(
                r.get("returned_model")==MODEL and r.get("status")==200 and "error" not in r
                and r.get("usable_decisions")==len(t["target_keys"])
                and r.get("foreign_items")==0 for r,t in zip(meter.usage,meter.records,strict=True)
            )
            save(folder/"pilot.json",dict(passed=meter.pilot_passed,requests=len(meter.usage)))
            if not meter.pilot_passed:
                break


def execute(root,live):
    cfg=Settings().model_copy(update={"allow_unapproved_draft_review":True})
    if cfg.llm_model!=MODEL or cfg.llm_provider.lower()!="openai":
        raise ValueError("Configured model/provider differs from evaluated deployment")
    documents=cases()
    files=[BLIND,Path(__file__),Path("src/core/llm_options.py"),
           *sorted(Path("src/prompt_engine/training_intelligence").glob("*.py"))]
    meta=json.loads(json.dumps(dict(files={p.as_posix():digest(p) for p in files},
        sources={k:sha256(p.model_dump_json().encode()).hexdigest() for k,(p,_) in documents.items()},
        labels={k:sha256(json.dumps(labels,sort_keys=True).encode()).hexdigest() for k,(_,labels) in documents.items()},
        caps=CAP,model=MODEL,provider=cfg.llm_provider,interval=cfg.llm_request_interval_seconds)))
    if live and meta!=read(root/"preflight/fingerprints.json"):
        raise ValueError("Frozen preflight configuration or code changed")
    folder=root/("live" if live else "preflight")
    folder.mkdir()
    save(folder/"fingerprints.json",meta)
    if not live:
        cfg=cfg.model_copy(update={"llm_api_key":"offline","llm_base_url":"https://offline.invalid/v1"})
    meter=IndexedMeter(cfg,folder,not live)
    if live:
        run(folder,cfg,documents,meter)
    else:
        with patch.object(meter.client.client._client,"_send_single_request",side_effect=mock):
            run(folder,cfg,documents,meter)
        assert len(meter.usage)==INITIAL
        save(folder/"plan.json",dict(initial=INITIAL,input_estimate=sum(r["estimated_input"] for r in meter.usage),
            groups_by_cohort=Counter(r["tag"].split("-")[0] for r in meter.usage),caps=CAP,
            documents=len(documents),units=sum(len(labels) for _,labels in documents.values())))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--authorized-luna",action="store_true")
    args=parser.parse_args()
    execute(args.root,args.authorized_luna)

