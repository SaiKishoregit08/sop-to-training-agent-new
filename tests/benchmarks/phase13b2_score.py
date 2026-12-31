"""Score the frozen indexed run and revalidate identical first responses offline."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from .phase0_run import offline
from .phase1_run import VIEWS, read, save
from .phase13b1_score import disposition, metrics, ratio
from .phase13b2_live import CAP, LIMIT, MODEL, cases


class FirstResponses(Provider):
    def __init__(self, tape):
        self.protocol = "2.1"
        self.usage = []
        self.stopped = False
        self.tape = {tuple(t["targets"]):t["returned"] for t in tape if not t["attempt"]}

    def __call__(self, data, limit):
        result = self.tape[tuple(t["id"] for t in data["targets"])]
        if result is None:
            raise ValueError("Archived initial group failure")
        return result


def transport(ledger,evidence):
    groups=defaultdict(Counter)
    for r,e in zip(ledger,evidence,strict=True):
        stage="repair" if r["phase"]=="repair" else "initial"
        counts=groups[e["tag"].split("-")[0]+"/"+stage]
        counts["requests"]+=1
        counts["unknown_usage"]+=int(r["unknown_usage"])
        counts["http_failures"]+=int(r["status"]!=200)
        counts["sdk_parse"]+=int(r["status"]==200 and "error" not in r)
        counts["recovered_groups"]+=int(r.get("salvaged",0)>0)
        for key in ("estimated_input","max_output","input_tokens","output_tokens","seconds"):
            counts[key]+=r.get(key,0)
        expected=e["spans"]
        counts["planned_items"]+=len(expected)
        try:
            rows=json.loads(e["calls"][0]["arguments"])["items"]
            ids=Counter(item["id"] for item in rows)
        except (KeyError,ValueError,TypeError,IndexError):
            continue
        counts["complete_parse"]+=int(ids==Counter(expected.keys()) and r["status"]==200 and "error" not in r)
        counts["bound_items"]+=sum(item.get("span_id")==expected.get(item["id"]) and item["id"] in expected
                                   and ids[item["id"]]==1 for item in rows)
        counts["wrong_or_missing_bindings"]+=len(expected)-sum(
            item.get("span_id")==expected.get(item["id"]) and item["id"] in expected
            and ids[item["id"]]==1 for item in rows)
        counts["missing_ids"]+=len(expected.keys()-ids.keys())
        counts["foreign_ids"]+=sum(n for k,n in ids.items() if k not in expected)
        counts["duplicate_ids"]+=sum(n-1 for n in ids.values())
    return groups


def execute(root):
    cfg=offline(draft=True,llm_model=MODEL)
    folder=root/"live"
    reports, events, rows = {}, [], defaultdict(list)
    changes=Counter()
    for tag,(pkg, labels) in cases().items():
        path=folder/(tag+".json")
        if not path.exists():
            continue
        live=Result.model_validate(read(path))
        assert live.inventory.source_json==pkg.model_dump_json()
        tape=live.metrics["transactions"]
        first=analyze(pkg,cfg,FirstResponses(tape),budget=Budget(output_tokens=LIMIT,repairs=0),allow_fallback=False)
        by_id={d.id:d for d in first.decisions}
        reports[tag]=dict(handoff=build_handoff(pkg,cfg,live).model_dump(mode="json"))
        for tx in tape:
            if tx["attempt"]:
                assert not set(tx["targets"]).intersection(tx["before"])
        for d in live.decisions:
            before=by_id[d.id]
            assert d.proposed==before.proposed
            cls=VIEWS[d.final]
            expected=labels[d.id]
            raw=disposition(d.proposed)
            no=VIEWS[before.final]
            assert not d.mandatory or cls in {"teach","review"}
            changes["improved"]+=int(no!=expected==cls)
            changes["harmed"]+=int(no==expected!=cls)
            rows[tag.split("-")[0]].append(dict(document=tag,id=d.id,expected=expected,mandatory=d.mandatory,
                raw=raw,no_ai=no,final=cls,citation=d.citation,proposal=d.proposed,accepted=d.reconciled,
                pre_repair_findings=before.findings,final_findings=d.findings,resolution=d.resolution))
        events.extend(dict(document=tag,**e.model_dump(mode="json")) for e in live.corrections)
    primary=[r for group,items in rows.items() if group not in {"blind","newblind"} for r in items]
    overall=[r for items in rows.values() for r in items]
    scores={cohort:{field:metrics(items,field) for field in ("raw","no_ai","final")}
            for cohort,items in {**rows,"primary":primary,"overall":overall}.items()}
    ledger=read(folder/"ledger.json")
    raw=read(folder/"tool-evidence.json")
    summed=transport(ledger,raw)
    usage={stage:Counter() for stage in ("initial","repair")}
    for key,value in summed.items():
        usage[key.split("/")[-1]].update(value)
    assert len(ledger)<=CAP[0] and sum(r["estimated_input"] for r in ledger)<=CAP[1]
    assert sum(r["max_output"] for r in ledger)<=CAP[2]
    d=dict(status="complete" if len(overall)==184 else "partial",
           counts=dict(documents=len(reports),units=len(overall)),scores=scores,rows=overall,handoffs=reports,
           corrections=events,changes=changes,usage=usage,by_cohort=summed,
           first_pass_reliability=ratio(usage["initial"]["complete_parse"],usage["initial"]["requests"]),
           binding_coverage=ratio(usage["initial"]["bound_items"],usage["initial"]["planned_items"]),
           caps=CAP,verified_cost=None)
    save(root/"LIVE_REASSESSMENT_RESULTS.json",json.loads(json.dumps(d,default=lambda x:x.model_dump(mode="json"))))
    for k,v in scores.items():
        print(k,[s["accuracy"]["numerator"] for s in v.values()],v["final"]["macro_f1"])
    print("usage",usage,"changes",changes)


if __name__=="__main__":
    execute(Path(sys.argv[1]))

