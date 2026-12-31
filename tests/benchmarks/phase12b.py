"""Luna-only shadow comparison. No company input path. Offline by default."""
import json
import sys
from pathlib import Path
from unittest.mock import patch

import httpx

from .phase12_run import Settings, Provider, inputs, analyze, Budget, digest, save, read, render
from .phase12_cases import expected
from src.voice_generator.src.core.config import Settings as Voice

PRIOR = Path("output/intelligent-training-engine/phase1_2/run-01")
MODEL = "gpt-5.6-luna"
PILOT = ["historical-"+n for n in ("scope","table","definition","exceptions","administration")]
CAPS = (60,360000,54000)


class Meter(Provider):
    def preflight(self, req):
        body = json.loads(req.content)
        if "max_completion_tokens" in body:
            body["max_tokens"]=body["max_completion_tokens"]
        if self.tag in self.pilot and len(self.usage)>=7:
            raise PermissionError("Pilot ceiling")
        if body.get("model") != MODEL or body.get("max_tokens") != 900 or not body.get("tools"):
            self.stopped = True
            raise PermissionError("Unexpected adapter settings")
        if self.phase=="repair":
            split=self.tag.split("-")[0]
            limit=0 if self.tag in self.pilot else 4
            used=sum(r["phase"]=="repair" and r["tag"].split("-")[0]==split for r in self.usage)
            if split=="repeat" or used>=limit:
                raise PermissionError("Split allowance exhausted")
        if "max_completion_tokens" in body:
            # Use an accounting-only copy, conservatively larger than the actual submission.
            req=httpx.Request("POST","https://offline.invalid",content=req.content[:-1]+b',"max_tokens":900}')
        super().preflight(req)

    def record(self,response):
        super().record(response)
        row=self.usage[-1]
        if response.status_code!=200:
            try:
                error=response.json()["error"]
                row["diagnostic"]={k:error.get(k) for k in ("code","type","param")}
                import re
                print("Parameter clues",re.findall(r"reasoning_effort|reasoning|none|minimal|low|medium|high|temperature|set to|only|must|cannot|with|supported|default|tools|tool_choice|requires?|enabled|disabled|remove|[01]\\.0",str(error.get("message","")),re.I),flush=True)
                row["hints"]=re.findall(r"max_completion_tokens|max_tokens|temperature|unsupported|model not found|does not exist|not supported|invalid model|not allowed|unavailable|access denied|tools|tool_choice",str(error.get("message","")),re.I)
            except Exception:
                pass
        if response.status_code!=200 or row.get("returned_model")!=MODEL:
            self.stopped=True


def local(request):
    payload=json.loads(request.content)
    data=json.loads(payload["messages"][-1]["content"])
    items=[dict(id=t["id"],reason="EXPLICIT_OPERATIONAL_DUTY",role="MUST_PERFORM",
                flags="YNNNNN",basis=t["text"],disposition="TEACH_DIRECTLY") for t in data["targets"]]
    fn=dict(name=payload["tools"][0]["function"]["name"],arguments=json.dumps(dict(items=items)))
    return httpx.Response(200,request=request,json=dict(id="mock",model=MODEL,created=0,object="chat.completion",
        choices=[dict(index=0,finish_reason="tool_calls",message=dict(role="assistant",content=None,
            tool_calls=[dict(id="m",type="function",function=fn)]))],
        usage=dict(prompt_tokens=0,completion_tokens=0,total_tokens=0)))


def execute(root, live=False, pilot_only=False, retry=None):
    cfg=Settings().model_copy(update={"allow_unapproved_draft_review":True})
    assert cfg.llm_model==Voice().narration_model==MODEL and cfg.llm_provider=="openai"
    assert digest(Path(__file__).with_name("phase12_cases.py"))==digest(PRIOR/"baseline/phase12_cases.py")
    assert all(digest(PRIOR/k)==v for k,v in read(PRIOR/"SHA256.json").items())
    cases=dict(inputs("synthetic"))
    labels=read(PRIOR/"LIVE_EVALUATION_RESULTS.json")
    for name,pkg in cases.items():
        group,n=name.split("-")
        old=read(PRIOR/"live"/(name+".json"))
        assert old["inventory"]["source_json"]==pkg.model_dump_json()
        assert [(d["id"],expected(n,d["parent"])) for d in old["decisions"]]==[
            (r["id"],r["expected"]) for r in labels[group]["rows"] if r["document"]==n]
    folder=root/(retry or ("live" if live else "offline"))
    folder.mkdir()
    if not live:
        cfg=cfg.model_copy(update={"llm_api_key":"offline","llm_base_url":"https://offline.invalid/v1"})
    caps=(7,45000,6300) if pilot_only else CAPS
    meter=Meter(cfg,consent=True,max_requests=caps[0],max_input=caps[1],max_output=caps[2])
    meter.pilot=PILOT[:4] if retry=="no-reasoning" else PILOT
    meter.ledger=folder/"ledger.json"
    assert meter.mode=="TOOLS" and meter.client.client.max_retries==0
    if retry:
        previous=read(root/("live" if retry=="completion" else "default-temp" if retry=="no-reasoning" else "completion")/"ledger.json")
        assert all(r["status"]==400 for r in previous)
        meter.usage.extend(previous)
        meter.remaining=[caps[0]-len(previous),caps[1]-sum(r["estimated_input"] for r in previous),
                         caps[2]-sum(r["max_output"] for r in previous)]
        original=meter.client.create_with_completion
        def compatible(**params):
            params["max_completion_tokens"]=params.pop("max_tokens")
            if retry=="no-reasoning":
                params["reasoning_effort"]="none"
            if retry in ("default-temp","no-reasoning"):
                params.pop("temperature")
            return original(**params)
        meter.client.create_with_completion=compatible
    if live:
        run(folder,cases,cfg,meter,True,pilot_only)
    else:
        with patch.object(meter.client.client._client,"_send_single_request",side_effect=local):
            run(folder,cases,cfg,meter,False)


def run(folder,cases,cfg,meter,live,pilot_only=False):
    files=[]
    for name in PILOT+[k for k in cases if k not in PILOT]:
        meter.tag=name
        result=analyze(cases[name],cfg,meter,budget=Budget(output_tokens=900,repairs=1))
        metrics=result.metrics
        metrics["source_type"]="Frozen synthetic"
        if not live:
            metrics["provider"]="Offline simulated transport"
        old=read(PRIOR/"live"/(name+".json"))
        assert result.inventory.model_dump(mode="json")==old["inventory"]
        assert [d.id for d in result.decisions]==[d["id"] for d in old["decisions"]]
        assert metrics["groups"]==old["metrics"]["groups"]
        files.append(folder/(name+".json"))
        files[-1].write_text(result.model_dump_json(indent=2),encoding="utf8")
        print(name,metrics["dispositions"],len(meter.usage),flush=True)
        if not metrics["transport"] or meter.stopped or meter.usage[-1].get("status")!=200:
            break
        if name==meter.pilot[-1]:
            passed=all(r.get("returned_model")==MODEL and r["status"]==200 for r in meter.usage if r["status"]!=400)
            parsed=sum(r["phase"]=="combined" and "error" not in r for r in meter.usage)
            save(folder/"pilot.json",dict(confirmed=passed,parsed=parsed,requests=len(meter.usage),simulation=not live))
            if pilot_only or not passed or not parsed:
                break
    render(folder,files)
    if not live:
        assert len(files)==27 and len(meter.usage)==44 and not any("error" in r for r in meter.usage)


if __name__=="__main__":
    if sys.argv[2:] not in ([],["--authorized-luna"],["--pilot-only"],["--authorized-luna","completion"],["--authorized-luna","default-temp"],["--authorized-luna","no-reasoning"]):
        raise SystemExit("Expected output directory and optional --authorized-luna")
    execute(Path(sys.argv[1]),len(sys.argv)>=3,'--pilot-only' in sys.argv,sys.argv[3] if len(sys.argv)>3 else None)
