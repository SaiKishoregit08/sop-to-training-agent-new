"""Read the captured requests and evaluate matching initial responses offline."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.wire import request_v2
from tests.test_phase13b import choice, sample
from .phase0_run import offline
from .phase1_run import VIEWS
from .phase12_cases import package
from .phase13b1_live import BASE, CAP, LIMIT, MODEL, cases, read, save


class InitialTape(Provider):
    def __init__(self, records):
        self.protocol = "2.0"
        self.usage = []
        self.stopped = False
        self.records = {tuple(tx["targets"]): tx["returned"] for tx in records if not tx["attempt"]}

    def __call__(self, data, limit):
        captured = self.records.get(tuple(t["id"] for t in data["targets"]))
        if captured is None:
            raise ValueError("No valid recorded group")
        return captured


def disposition(proposal):
    return VIEWS[proposal.disposition] if proposal else "missing"


def ratio(yes, total):
    return dict(numerator=yes, denominator=total, rate=yes/total if total else None)


def metrics(rows, field):
    counts = Counter((r["expected"], r[field]) for r in rows)
    classes = {}
    for label in ("teach","reference","exclude"):
        tp = counts[label,label]
        got = sum(n for (_, actual),n in counts.items() if actual==label)
        wanted = sum(n for (truth, _),n in counts.items() if truth==label)
        classes[label] = dict(precision=ratio(tp,got), recall=ratio(tp,wanted), f1=ratio(2*tp,got+wanted))
    fs = [c["f1"]["rate"] for c in classes.values() if c["f1"]["rate"] is not None]
    matrix = {truth:{actual:counts[truth,actual] for actual in ("teach","reference","exclude","review","missing")}
              for truth in ("teach","reference","exclude","review")}
    return dict(accuracy=ratio(sum(n for (truth, actual),n in counts.items() if truth==actual),len(rows)),
                classes=classes,macro_f1=sum(fs)/len(fs) if fs else None,matrix=matrix,
                reviews=sum(r[field]=="review" for r in rows),
                avoidable_reviews=ratio(sum(r[field]=="review" and r["expected"]!="review" for r in rows),
                                        sum(r["expected"]!="review" for r in rows)),
                mandatory_coverage=ratio(sum(r["mandatory"] and r[field]=="teach" for r in rows),
                                         sum(r["mandatory"] for r in rows)),
                mandatory_exclusions=sum(r["mandatory"] and r[field]=="exclude" for r in rows))


def faults():
    """Known repairable and irreducible controls using fixture claims and no HTTP."""
    outputs, events = {}, []
    p, grounding = sample()
    settings = offline(draft=True)
    for name in ("number","unit","wrapper","missing_core","missing_item","wrong_disposition",
                 "provider_error","budget","repeated_invalid","wrong_condition","unbound_source","contradictory_source"):
        pkg = p.model_copy(deep=True)
        report = grounding
        if name=="unbound_source":
            report = grounding.model_copy(deep=True)
            report.claim_evidence[0].source_spans = ["Unrelated source."]
        if name=="contradictory_source":
            pkg = package("new6")
            report = None

        def provider(data, limit):
            if name in {"provider_error","unbound_source","contradictory_source"}:
                raise TimeoutError("fixture outage")
            if name=="budget" and data["repair"]:
                raise PermissionError("fixture budget")
            _, compact, expand = request_v2(data)
            entries = [choice(t["id"],t["text"]) for t in compact["targets"]]
            if not data["repair"] or name=="repeated_invalid":
                first = entries[0]
                if name=="number":
                    first["basis"] = first["basis"].replace("65","70")
                elif name=="unit":
                    first["basis"] = first["basis"].replace("\u00b0C","\u00b0F")
                elif name=="wrapper":
                    first["basis"] = '"'+first["basis"]+'"'
                elif name in {"missing_core","repeated_invalid","budget"}:
                    first.pop("basis")
                elif name=="missing_item":
                    entries.pop(0)
                elif name=="wrong_disposition":
                    first["disposition"]="SUPPORTING_REFERENCE"
                elif name=="wrong_condition":
                    first["basis"]=first["basis"].replace("Before release","After release").replace("65","70")
            return expand({"items":entries},{})

        repairs = 0 if name=="wrong_condition" else 1
        result = analyze(pkg,settings,provider,grounding=report,corrections=True,budget=Budget(repairs=repairs))
        handoff = build_handoff(pkg,settings,result,grounding=report)
        target = result.decisions[0]
        repairable = name not in {"wrong_condition","unbound_source","contradictory_source"}
        accepted = VIEWS[target.final]=="teach"
        assert accepted==repairable, (name,target)
        assert handoff.watermark==result.inventory.watermark
        outputs[name]=dict(repairable=repairable,resolution=target.resolution,accepted=accepted,
                           target=target.model_dump(mode="json"),handoff=handoff.model_dump(mode="json"))
        events.extend(dict(document=name,origin="scripted",**e.model_dump(mode="json")) for e in result.corrections)
    return outputs, events


def wire_statistics(ledger, evidence):
    cohorts = defaultdict(Counter)
    for row, record in zip(ledger,evidence,strict=True):
        stage = "repair" if row["phase"]=="repair" else "initial"
        bucket = cohorts[row["tag"].split("-")[0]+"/"+stage]
        bucket["requests"] += 1
        bucket["errors"] += int(row.get("status") != 200)
        bucket["full_sdk_parse"] += int(row.get("status")==200 and "error" not in row)
        bucket["partial_recovery"] += int(row.get("salvaged",0)>0)
        bucket["usable_decisions"] += row.get("usable_decisions",0)
        bucket["unknown_usage"] += int(row["unknown_usage"])
        required = set(record["target_keys"])
        calls = record.get("calls", [])
        if len(calls)!=1:
            bucket["missing_ids"] += len(required)
            continue
        try:
            data = json.loads(calls[0]["arguments"])
            items = data["items"]
            if not isinstance(items,list):
                raise TypeError
        except (ValueError,KeyError,TypeError):
            bucket["invalid_envelopes"] += 1
            bucket["missing_ids"] += len(required)
            continue
        ids = Counter(i.get("id") for i in items if isinstance(i,dict) and isinstance(i.get("id"),str))
        bucket["missing_ids"] += len(required-ids.keys())
        bucket["duplicate_ids"] += sum(n-1 for n in ids.values() if n>1)
        bucket["foreign_ids"] += sum(n for k,n in ids.items() if k not in required)
        bucket["invalid_dispositions"] += sum(not isinstance(i,dict) or
                                               i.get("disposition") not in VIEWS for i in items)
        bucket["optional_metadata"] += sum(isinstance(i,dict) and bool(i.keys()-{"id","basis","disposition"})
                                           for i in items) + len(data.keys()-{"items"})
        complete = ids==Counter(required) and not row.get("error") and row.get("status")==200
        bucket["complete_parse"] += int(complete)
    return {k:dict(v) for k,v in cohorts.items()}


def evaluate(root):
    controlled, events = faults()
    folder = root/"live"
    labels_and_sources = cases()
    rows_by_cohort, handoffs = defaultdict(list), {}
    initial_findings = Counter()
    repair_attempts = Counter()
    cfg = offline(draft=True,llm_model=MODEL)
    for tag,(pkg,labels) in labels_and_sources.items():
        path = folder/(tag+".json")
        if not path.is_file():
            continue
        result = Result.model_validate(read(path))
        assert pkg.model_dump_json()==result.inventory.source_json
        tape = result.metrics["transactions"]
        def replay(corrections):
            return analyze(pkg,cfg,InitialTape(tape),budget=Budget(output_tokens=LIMIT,repairs=0),
                           corrections=corrections,allow_fallback=False)
        before, no_repair = replay(False), replay(True)
        cohort = tag.split("-")[0]
        accepted = {d.id:d for d in result.decisions}
        events.extend(dict(document=tag,origin="live",**e.model_dump(mode="json")) for e in result.corrections)
        for tx in tape:
            if tx["attempt"]:
                assert not set(tx["before"]).intersection(tx["targets"])
                kind = "returned" if tx["returned"] is not None else "unavailable"
                repair_attempts[kind+"_groups"] += 1
                repair_attempts[kind+"_targets"] += len(tx["targets"])
            else:
                initial_findings.update(code for findings in tx["rejected"].values() for code in findings)
        for first, no in zip(before.decisions,no_repair.decisions,strict=True):
            final = accepted[first.id]
            assert first.id==no.id and first.proposed==final.proposed
            target_events = [e.model_dump(mode="json") for e in result.corrections if e.finding.evidence_id==final.id]
            truth = labels[final.id]
            outcome = VIEWS[final.final]
            rows_by_cohort[cohort].append(dict(document=tag,id=final.id,expected=truth,mandatory=final.mandatory,
                raw=disposition(final.proposed),pre_repair=VIEWS[first.final],no_repair=VIEWS[no.final],final=outcome,
                source=final.citation,raw_proposal=final.proposed,corrected_proposal=final.reconciled,
                pre_findings=first.findings,findings=final.findings,events=target_events,resolution=final.resolution,
                improved=no.final!=final.final and VIEWS[no.final]!=truth==outcome,
                harmed=no.final!=final.final and VIEWS[no.final]==truth!=outcome,
                previously_correct_preserved=(outcome==truth if VIEWS[no.final]==truth else None),
                repair_attempts=sum(e["mechanism"]=="targeted_ai" for e in target_events),
                source_fallback=final.resolution=="source_fallback"))
        handoff = build_handoff(pkg,cfg,result)
        by_req = {r.req_id:r for m in pkg.modules for r in m.requirements}
        for row in handoff.units:
            req = by_req[row.requirement_id]
            assert (row.source,row.wording,row.limits,row.exceptions,row.visual_ids)==(
                req.source,req.statement,tuple(req.verbatim_limits),tuple(req.exceptions),tuple(req.visual_asset_ids))
            assert all(accepted[key].protected==row.fact_ids for key in row.evidence_ids)
        handoffs[tag]=dict(handoff=handoff.model_dump(mode="json"),
                           links=result.understanding.relationships,confirmed_source_ids=len(accepted))
    primary = [r for k,v in rows_by_cohort.items() if k!="blind" for r in v]
    all_rows = [r for cohort in rows_by_cohort.values() for r in cohort]
    summary = {cohort:{stage:metrics(rows,stage) for stage in ("raw","pre_repair","no_repair","final")}
               for cohort,rows in {**rows_by_cohort,"primary":primary,"overall":all_rows}.items()}
    ledger = read(folder/"ledger.json") if (folder/"ledger.json").exists() else []
    evidence = read(folder/"tool-evidence.json") if (folder/"tool-evidence.json").exists() else []
    wire = wire_statistics(ledger,evidence)
    usage = {}
    per_cohort = defaultdict(Counter)
    for row in ledger:
        key = row["tag"].split("-")[0]+"/"+row["phase"]
        per_cohort[key]["requests"] += 1
        per_cohort[key]["unknown"] += int(row["unknown_usage"])
        for field in ("estimated_input","max_output","input_tokens","output_tokens","seconds"):
            per_cohort[key][field] += row.get(field,0)
    for initial in (True,False):
        spent = [r for r in ledger if (r["phase"]!="repair")==initial]
        usage["initial" if initial else "repair"] = dict(requests=len(spent),unknown=sum(r["unknown_usage"] for r in spent),
            models=dict(Counter(r.get("returned_model","unknown") for r in spent)),
            **{k:sum(r.get(k,0) for r in spent) for k in ("estimated_input","max_output","input_tokens","output_tokens","seconds")})
    assert len(ledger)<=CAP[0] and sum(r["estimated_input"] for r in ledger)<=CAP[1]
    assert sum(r["max_output"] for r in ledger)<=CAP[2]
    assert all(not r["mandatory"] or r["final"] in {"teach","review"} for r in all_rows)
    controlled_repairs = [x for x in controlled.values() if x["repairable"]]
    results = dict(expected_units=168,evaluated=len(all_rows),status="complete" if len(all_rows)==168 else "partial" if all_rows else "pending",
                   summary=summary,rows=all_rows,wire=wire,controlled=controlled,
                   initial_findings=initial_findings,repair_attempts=repair_attempts,
                   controlled_recovery=ratio(sum(x["accepted"] for x in controlled_repairs),len(controlled_repairs)),
                   handoffs=handoffs,comparisons=dict(corrected=sum(r["improved"] for r in all_rows),
                                                       harmed=sum(r["harmed"] for r in all_rows)))
    save(root/"LIVE_EVALUATION_RESULTS.json",json.loads(json.dumps(results,default=lambda x:x.model_dump(mode="json"))))
    save(root/"CORRECTION_EVENT_LOG.json",events)
    save(root/"PROVIDER_USAGE_REPORT.json",dict(caps=CAP,observed=usage,requests=len(ledger),
                                               monetary_cost=None,by_cohort_and_stage=per_cohort,wire=wire))
    save(root/"CONFUSION_MATRIX.json",{k:{s:m["matrix"] for s,m in v.items()} for k,v in summary.items()})
    print(results["status"],len(all_rows),results["controlled_recovery"],results["comparisons"])
    for k,v in summary.items():
        print(k,v["raw"]["accuracy"],v["no_repair"]["accuracy"],v["final"]["accuracy"],v["final"]["macro_f1"])
    print(usage)


if __name__=="__main__":
    evaluate(Path(sys.argv[1]))

