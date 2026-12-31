"""Compare unmodified recordings with matching documents and labels."""
from collections import Counter
from pathlib import Path
import sys
from .phase12b import PRIOR, read, save, render
from .phase12_run import GROUPS
from .phase12_score import score, VIEWS, expected


def costs(ledger):
    initial=[r for r in ledger if r["phase"]=="combined" and r["status"]==200]
    return dict(http=len(ledger),bad_request=sum(r["status"]==400 for r in ledger),
                initial=len(initial),parsed=sum("error" not in r for r in initial),
                repairs=Counter(r["tag"].split("-")[0] for r in ledger if r["phase"]=="repair"),
                models=Counter(r.get("returned_model","unconfirmed") for r in ledger),
                unknown=sum(r["unknown_usage"] for r in ledger),
                **{k:sum(r.get(k,0) for r in ledger) for k in
                   ("estimated_input","max_output","input_tokens","output_tokens","total_tokens","seconds")})


def measure(folder):
    result={}
    for group,names in GROUPS.items():
        rows=[]
        for name in names:
            tag=group+"-"+name
            data=read(folder/(tag+".json"))
            metrics=data["metrics"]
            old=read(PRIOR/"live"/(tag+".json"))
            assert old["inventory"]==data["inventory"]
            units={u["id"]:u for u in data["inventory"]["units"] if u["eligible"]}
            assert list(units)==[d["id"] for d in data["decisions"]]
            repairs=sum(t["phase"]=="repair" for t in metrics["transport"])
            targets={k for t in [t for t in metrics["transactions"] if t["attempt"]][:repairs] for k in t["targets"]}
            for d in data["decisions"]:
                k=d["id"]
                assert d["protected"]==[f[0] for f in units[k]["facts"]]
                tx=next(t for t in metrics["transactions"] if not t["attempt"] and k in t["targets"])
                raw=VIEWS[d["proposed"]["disposition"]] if d["proposed"] else "missing"
                rows.append(dict(document=name,id=k,expected=expected(name,d["parent"]),mandatory=d["mandatory"],
                                 initial=raw,first_validated=raw if k in tx["accepted"] else "review",
                                 final=VIEWS[d["final"]],first_findings=tx["rejected"].get(k,[]),
                                 targeted=k in targets,findings=d["findings"]))
        result[group]=rows
    result["primary"]=[r for k,v in result.items() if k!="repeat" for r in v]
    tables={}
    for k,rows in result.items():
        s={f:score(rows,f) for f in ("initial","first_validated","final")} if k!="repeat" else {}
        s.update(retained=len(rows),missing_proposals=sum(r["initial"]=="missing" for r in rows),
                 fully_correct_blocked=sum(r["initial"]==r["expected"] and r["first_findings"]!=[] for r in rows),
                 accepted_to_incorrect=sum(r["initial"]==r["expected"]!=r["final"] and not r["first_findings"] for r in rows),
                 first_failures=Counter(x for r in rows for x in r["first_findings"]),
                 raw_correct_lost=sum(r["initial"]==r["expected"]!=r["final"] for r in rows),
                 raw_incorrect=sum(r["initial"] not in ("missing",r["expected"]) for r in rows),
                 repaired_units=sum(r["targeted"] for r in rows),
                 corrected_by_repair=sum(r["targeted"] and r["initial"]!=r["expected"]==r["final"] for r in rows),
                 correct_after_repair=sum(r["targeted"] and r["final"]==r["expected"] for r in rows),
                 repair_losses=sum(r["targeted"] and r["initial"]==r["expected"]!=r["final"] for r in rows),
                 mandatory_excluded=sum(r["mandatory"] and r["final"]=="exclude" for r in rows))
        tables[k]=s
    return dict(metrics=tables,rows=result["primary"],repeat=result["repeat"])


def compare(root):
    folder=root/"no-reasoning"
    usage={}
    comparisons={}
    for label,path in [("mini",PRIOR/"live"),("luna",folder)]:
        ledger=read(path/"ledger.json")
        usage[label]=costs(ledger)
        usage[label]["primary_only"]=costs([r for r in ledger if not r["tag"].startswith("repeat-") and r["status"]==200])
        usage[label]["validation_types"]=dict(Counter(e["type"] for r in ledger for e in r.get("validation",[])))
        usage[label]["elapsed_document_seconds"]=sum(read(f)["metrics"]["seconds"] for f in path.glob("*-*.json"))
        comparisons[label]=measure(path)
        for group,r in comparisons[label]["metrics"].items():
            if group=="repeat":
                continue
            print(label,group,[r[f]["correct"] for f in ("initial","first_validated","final")],
                  round(r["final"]["macro_f1"],3),r["final"]["predicted"])
        print(usage[label])
    assert usage["luna"]["http"]<=60 and usage["luna"]["estimated_input"]<=360000 and usage["luna"]["max_output"]<=54000
    save(root/"MODEL_COMPARISON.json",comparisons)
    save(root/"PROVIDER_USAGE_REPORT.json",usage)
    render(root,sorted(folder.glob("*-*.json")))


if __name__=="__main__":
    compare(Path(sys.argv[1]))
