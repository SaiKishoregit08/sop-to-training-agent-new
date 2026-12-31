"""Synthetic-only Phase 1.3B.1 evaluation, metered at HTTP transport."""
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
from .phase12_cases import expected, package
from .phase12_run import GROUPS
from .phase1_run import read, save, digest

BASE = Path("output/intelligent-training-engine")
MODEL = "gpt-5.6-luna"
PILOT = ("historical-scope", "historical-table", "historical-definition")
LIMIT = 900
INITIAL = 46
REPAIRS_PER_COHORT = 2
CAP = (56, 300000, 50400)
BLIND = Path(__file__).with_name("phase13b_blind_v1.json")
FILES = [BLIND, Path(__file__), Path(__file__).with_name("phase12_cases.py"),
         Path(__file__).with_name("phase11_cases.py"), Path(__file__).with_name("phase1_cases.py"),
         Path("src/core/llm_options.py"), *sorted(Path("src/prompt_engine/training_intelligence").glob("*.py"))]


def cases():
    documents = {}
    for cohort, names in GROUPS.items():
        if cohort=="repeat":
            continue
        for name in names:
            pkg = package(name)
            tag = cohort+"-"+name
            record = read(BASE/"phase1_2b/run-01/no-reasoning"/(tag+".json"))
            if record["inventory"]["source_json"] != pkg.model_dump_json():
                raise ValueError("Frozen package changed")
            labels = {u["id"]:expected(name,u["parent"]) for u in record["inventory"]["units"] if u["eligible"]}
            documents[tag] = (pkg, labels)
    for document in read(BLIND):
        pkg = package("d0")
        labels = {}
        for req, (text, label) in zip(pkg.modules[0].requirements, document["items"], strict=True):
            req.statement = text
            labels[req.req_id+"/1"] = label
        documents["blind-"+document["document"]] = (pkg, labels)
    return documents


class Meter(Provider):
    def __init__(self, cfg, folder, simulation):
        super().__init__(cfg, consent=True, max_requests=CAP[0], max_input=CAP[1], max_output=CAP[2], protocol="2.0")
        self.ledger = folder/"ledger.json"
        self.simulation = simulation
        self.pilot_passed = False
        self.records = []
        self.raw_file = folder/"tool-evidence.json"

    def preflight(self, req):
        body = json.loads(req.content)
        if (body.get("model") != MODEL or body.get("max_completion_tokens") != LIMIT
                or body.get("reasoning_effort") != "none" or "temperature" in body or not body.get("tools")):
            self.stopped = True
            raise PermissionError("Unexpected serialized Luna request")
        if not self.pilot_passed and (self.phase == "repair" or len(self.usage)>=len(PILOT)):
            raise PermissionError("Pilot is capped at three initial calls")
        cohort = self.tag.split("-")[0]
        if self.phase == "repair":
            if sum(r["phase"]=="repair" and r["tag"].split("-")[0]==cohort for r in self.usage)>=REPAIRS_PER_COHORT:
                raise PermissionError("Cohort repair limit reached")
        elif sum(r["phase"]!="repair" for r in self.usage)>=INITIAL:
            raise PermissionError("Initial call allocation exhausted")
        super().preflight(req)
        user = json.loads(body["messages"][-1]["content"])
        self.records.append(dict(request=len(self.usage), tag=self.tag, phase=self.phase,
                                 target_keys=[t["id"] for t in user["targets"]], status=None))
        save(self.raw_file,self.records)

    def record(self, response):
        super().record(response)
        entry = self.records[-1]
        entry["status"] = response.status_code
        try:
            body = response.json()
            if response.status_code == 200:
                choice = body["choices"][0]
                calls = choice["message"].get("tool_calls", [])
                entry.update(model=body.get("model"), finish=choice.get("finish_reason"),
                             calls=[c.get("function") for c in calls], refusal=bool(choice["message"].get("refusal")))
            else:
                err = body.get("error", {})
                entry["error"] = {k:err.get(k) for k in ("code","type","param")}
        except (KeyError,IndexError,ValueError,TypeError,AttributeError):
            entry["invalid_envelope"] = True
        if response.status_code == 200 and entry.get("model") != MODEL:
            self.stopped = True
        save(self.raw_file,self.records)


def mock(req):
    body = json.loads(req.content)
    data = json.loads(body["messages"][-1]["content"])
    items = [dict(id=t["id"],disposition="TEACH_DIRECTLY",basis=t["text"]) for t in data["targets"]]
    return httpx.Response(200,request=req,json=dict(id="offline",created=0,model=MODEL,object="chat.completion",
        choices=[dict(index=0,finish_reason="tool_calls",message=dict(role="assistant",tool_calls=[
            dict(id="mock",type="function",function=dict(name=body["tools"][0]["function"]["name"],
                                                         arguments=json.dumps(dict(items=items))))]))],
        usage=dict(prompt_tokens=0,completion_tokens=0,total_tokens=0)))


def fingerprint(cfg, documents):
    paths = {p.as_posix():digest(p) for p in FILES}
    return dict(files=paths, documents={k:sha256(p.model_dump_json().encode()).hexdigest()
                 for k,(p,_) in documents.items()},
                config=dict(model=cfg.llm_model,provider=cfg.llm_provider,
                            caps=CAP,protocol="2.0", output_per_call=LIMIT,
                            interval=cfg.llm_request_interval_seconds))


def run(folder, cfg, documents, meter):
    order = list(PILOT)+[tag for tag in documents if tag not in PILOT]
    for tag in order:
        pkg, labels = documents[tag]
        meter.tag = tag
        offset = len(meter.usage)
        result = analyze(pkg,cfg,meter,budget=Budget(output_tokens=LIMIT, repairs=0 if tag in PILOT else 1))
        if {d.id for d in result.decisions}!=labels.keys():
            raise AssertionError("Evidence accounting changed")
        save(folder/(tag+".json"),result.model_dump(mode="json"))
        ledger = meter.usage[offset:]
        print(tag,result.metrics["dispositions"],len(meter.usage),flush=True)
        if (meter.stopped or not ledger or (tag in PILOT and any(r["status"]!=200 for r in ledger))):
            break
        if tag == PILOT[-1]:
            meter.pilot_passed = (
                len(meter.usage)==len(PILOT)
                and sum("error" not in r for r in meter.usage)>=2
                and all(r.get("returned_model")==MODEL for r in meter.usage)
            )
            save(folder/"pilot.json",dict(passed=meter.pilot_passed, requests=len(meter.usage)))
            if not meter.pilot_passed:
                break


def execute(root,live=False):
    cfg = Settings().model_copy(update={"allow_unapproved_draft_review":True})
    if cfg.llm_model!=MODEL or cfg.llm_provider.lower()!="openai":
        raise ValueError("Luna evaluation requires the existing OpenAI Luna configuration")
    documents = cases()
    fp = fingerprint(cfg,documents)
    folder = root/("live" if live else "preflight")
    if live and fp != read(root/"preflight/fingerprints.json"):
        # JSON represents tuples as arrays.
        if json.loads(json.dumps(fp))!=read(root/"preflight/fingerprints.json"):
            raise ValueError("Preflight fingerprints changed")
    folder.mkdir()
    save(folder/"fingerprints.json",fp)
    if not live:
        cfg=cfg.model_copy(update={"llm_api_key":"offline","llm_base_url":"https://offline.invalid/v1"})
    meter=Meter(cfg,folder,not live)
    if live:
        run(folder,cfg,documents,meter)
    else:
        with patch.object(meter.client.client._client,"_send_single_request",side_effect=mock):
            run(folder,cfg,documents,meter)
        assert len(meter.usage)==INITIAL
        save(folder/"plan.json",dict(initial=INITIAL,input_estimate=sum(r["estimated_input"] for r in meter.usage),
                                    repair_per_cohort=REPAIRS_PER_COHORT,caps=CAP,documents=len(documents),
                                    units=sum(len(labels) for _,labels in documents.values()),
                                    groups_by_cohort=Counter(r["tag"].split("-")[0] for r in meter.usage)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--authorized-luna",action="store_true")
    args=parser.parse_args()
    execute(args.root,args.authorized_luna)

