"""Isolated ablations over immutable Phase 1.3B.1 tool decisions."""
from collections import Counter, defaultdict
from pathlib import Path
import sys

from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.training_intelligence.binding import normalized_quote
from src.prompt_engine.training_intelligence.contracts import Budget, EvidenceUnit, Result
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.reconciliation import dependencies, finding_layer, relevant_context
from .phase0_run import offline
from .phase1_run import VIEWS, read, save
from .phase13b1_live import BASE, MODEL, cases
from .phase13b1_score import metrics, faults

ARMS = {
    "A_original": (False, False, False),
    "B_format": (True, False, False),
    "C_layers": (False, True, False),
    "D_scoped": (False, True, True),
    "E_combined": (True, True, True),
}


class Tape(Provider):
    def __init__(self, transactions):
        self.protocol = "2.0"
        self.usage = []
        self.stopped = False
        self.records = {(tuple(tx["targets"]), tx["attempt"]):tx for tx in transactions}
        self.misses = 0

    def __call__(self,data,limit):
        ids = tuple(t["id"] for t in data["targets"])
        phase = int(bool(data["repair"]))
        tx = self.records.get((ids,phase))
        if tx is None:
            self.misses += 1
            raise PermissionError("No matched archived target set")
        if tx["returned"] is None:
            raise PermissionError("Recorded allocation denied")
        return tx["returned"]


def categorize(truth, raw, final, initial_issues, has_repair, protection):
    flags = []
    if raw==truth==final:
        flags.append("correct_raw_and_final")
    if raw==truth!=final:
        if "unsupported_basis" in initial_issues:
            flags.append("evidence_format_rejection")
        if any(finding_layer(f)=="semantic" for f in initial_issues):
            flags.append("semantic_rejection")
        if any(finding_layer(f)=="safety" for f in initial_issues) or "conflict" in protection:
            flags.append("dependency_or_protection_rejection")
        if has_repair:
            flags.append("correct_raw_not_recovered_after_repair")
    if raw!=truth==final:
        flags.append("incorrect_raw_correct_final")
    if raw!=truth and raw==final:
        flags.append("incorrect_raw_retained")
    if truth=="review" or "conflict" in protection:
        flags.append("genuine_unresolved")
    return flags


def execute(root):
    reference = BASE/"phase1_3b_1/run-01"
    cfg = offline(draft=True,llm_model=MODEL)
    results, by_cohort, events = [], defaultdict(list), []
    for tag,(pkg, labels) in cases().items():
        archived = Result.model_validate(read(reference/"live"/(tag+".json")))
        assert archived.inventory.source_json==pkg.model_dump_json()
        units = {u.id:u for u in archived.inventory.units}
        transactions=archived.metrics["transactions"]
        eligible_units = {k:u for k,u in units.items() if u.eligible}
        edges = dependencies(eligible_units)
        historical = {}
        by_eval = {}
        missed = {}
        for key,(normalize,layers,scope) in ARMS.items():
            for repairs in (0,1):
                tape=Tape(transactions)
                result=analyze(pkg,cfg,tape,budget=Budget(output_tokens=900,repairs=repairs),corrections=True,
                               normalize_evidence=normalize,layered_validation=layers,
                               scoped_repair=scope,allow_fallback=False)
                arm=key+("_no_ai" if repairs==0 else "")
                missed[arm]=tape.misses
                by_eval[arm]={d.id:d for d in result.decisions}
                if arm=="E_combined":
                    events.extend(dict(document=tag,arm=arm,**e.model_dump(mode="json")) for e in result.corrections)
        old_repairs = {}
        for tx in transactions:
            if not tx["attempt"]:
                for k in tx["targets"]:
                    historical[k]=tx["rejected"].get(k,[])
            else:
                for k in tx["targets"]:
                    old_repairs[k]=tx
        for d in archived.decisions:
            k=d.id
            replay=by_eval["A_original"][k]
            assert replay.final==d.final, (tag,k,replay.final,d.final)
            raw=VIEWS[d.proposed.disposition] if d.proposed else "missing"
            truth=labels[k]
            final=VIEWS[d.final]
            old=old_repairs.get(k)
            flags=categorize(truth,raw,final,historical[k],bool(old and old["returned"]),d.findings)
            repair=None
            if old:
                proposed=next((x for x in (old["returned"] or {}).get("decisions",[]) if x["id"]==k),None)
                repair=dict(submitted=bool(old["returned"]),candidate=proposed,
                            validation=old["rejected"].get(k,[]),
                            feedback_reconstructed=historical[k],
                            supplied_target=units[k].text,
                            context_reconstructed=relevant_context(old["targets"],eligible_units,edges),
                            requested_fields="complete V2 item",
                            resolved=bool(k in old["accepted"]))
                if not repair["submitted"]:
                    flags.append("local_allowance_denied")
                elif not repair["resolved"]:
                    flags.append("submitted_unsuccessful")
            recoverable=bool(d.proposed and d.proposed.basis and "unsupported_basis" in historical[k]
                             and normalized_quote(d.proposed.basis,units[k]))
            row=dict(document=tag,id=k,expected=truth,mandatory=d.mandatory,
                source=units[k].model_dump(mode="json"),raw=raw, original=final,
                proposed=d.proposed.model_dump(mode="json") if d.proposed else None,
                initial_findings=historical[k], final_findings=d.findings, flags=flags, repair=repair,
                format_candidate=recoverable, unmatched_attempts=missed,
                **{a:VIEWS[items[k].final] for a,items in by_eval.items()})
            results.append(row)
            by_cohort[tag.split("-")[0]].append(row)
    by_cohort["primary"] = [r for r in results if not r["document"].startswith("blind-")]
    by_cohort["all"] = results
    comparisons={group:{key:metrics(rows,key) for key in ("raw",*ARMS,*(a+"_no_ai" for a in ARMS))}
                 for group,rows in by_cohort.items()}
    counted=[r for r in results if r["format_candidate"]]
    lost_correct=[r for r in results if r["raw"]==r["expected"]!=r["original"] and "unsupported_basis" in r["initial_findings"]]
    controlled, scripted = faults()
    save(root/"PER_ITEM_VALIDATION_FAILURE_ANALYSIS.json",results)
    save(root/"CORRECTION_EVENT_LOG.json",{"offline_replay":events,"scripted":scripted})
    stats=dict(cases=len(results),categories=Counter(c for r in results for c in r["flags"]),
               format_candidates=len(counted),binding_restored=sum(bool(normalized_quote(r["proposed"]["basis"],
                   EvidenceUnit.model_validate(r["source"]))) for r in counted),format_revalidated=sum(r["B_format_no_ai"]!="review" for r in counted),
               raw_correct_lost_with_format=len(lost_correct),
               recovered_correct_no_ai=sum(r["E_combined_no_ai"]==r["expected"] for r in lost_correct),
               controlled_cases=len(controlled),controlled_repairable=sum(r["repairable"] for r in controlled.values()),
               controlled_recovered=sum(r["accepted"] for r in controlled.values()))
    save(root/"OFFLINE_ABLATION_RESULTS.json",dict(scores=comparisons,diagnostics=stats))
    print(stats)
    for c,s in comparisons.items():
        print(c,{name:metric["accuracy"]["numerator"] for name,metric in s.items()})


if __name__=="__main__":
    execute(Path(sys.argv[1]))

