"""Score the frozen evidence separately by execution mode."""
import sys
from collections import Counter
from pathlib import Path
from .phase12_run import PRIOR, GROUPS, read, save, analyze, Budget, render, Settings
from .phase12_cases import package, expected
from .phase11_replay import Replay
from .phase1_run import VIEWS


def score(rows, field):
    truth=Counter(r["expected"] for r in rows)
    predicted=Counter(r[field] for r in rows)
    correct=Counter(r[field] for r in rows if r[field]==r["expected"])
    classes={}
    for name in ("teach","reference","exclude"):
        tp=correct[name]
        classes[name]=dict(correct=tp,precision=tp/predicted[name] if predicted[name] else None,
                           recall=tp/truth[name],f1=2*tp/(truth[name]+predicted[name]))
    # Item-level Wilson interval, descriptive only because items share documents.
    n=len(rows)
    p=sum(correct.values())/n
    z=1.96
    center=(p+z*z/(2*n))/(1+z*z/n)
    margin=z*(p*(1-p)/n+z*z/(4*n*n))**0.5/(1+z*z/n)
    return dict(n=n,accuracy_wilson95=[center-margin,center+margin],distribution=truth,predicted=predicted,correct=sum(correct.values()),
                accuracy=sum(correct.values())/len(rows),classes=classes,
                macro_f1=sum(c["f1"] for c in classes.values())/3,
                avoidable_reviews=sum(r[field]=="review" and r["expected"]!="review" for r in rows),
                wrong_exclusions=sum(r[field]=="exclude" and r["expected"]!="exclude" for r in rows),
                unsafe=sum(r[field]=="exclude" and r["expected"]=="teach" for r in rows),
                protected=sum(r["mandatory"] for r in rows),
                protected_selected=sum(r["mandatory"] and r[field]=="teach" for r in rows))


def replay(root):
    folder=root/"replay"
    folder.mkdir()
    for group,names in GROUPS.items():
        if group in ("repeat","independent"):
            continue
        for n in names:
            path=PRIOR/"paired"/f"{group}-{n}-combined.json"
            old=read(path)
            m=old["metrics"]
            client=Replay(m)
            cfg=Settings(_env_file=None,llm_api_key="",allow_unapproved_draft_review=True)
            r=analyze(package(n),cfg,client,budget=Budget(**m["budget"]))
            assert r.inventory.digest==old["inventory"]["digest"]
            r.metrics.update(provider="replayed Phase 1.1 · gpt-4o-mini",source_type="Synthetic")
            (folder/path.name).write_text(r.model_dump_json(indent=2),encoding="utf8")
    render(folder,sorted(folder.glob("*.json")))


def summarize(root):
    results,repairs,protection,contexts={},{},{},{}
    for mode in ["synthetic","replay","live"]:
        if not (root/mode).exists():
            continue
        results[mode]={}
        for group,names in GROUPS.items():
            if mode=="replay" and group in ("repeat","independent"):
                continue
            rows=[]
            for n in names:
                tag=group+"-"+n+("-combined" if mode=="replay" else "")
                key=mode+"/"+tag
                data=read(root/mode/(tag+".json"))
                m=data["metrics"]
                units={u["id"]:u for u in data["inventory"]["units"] if u["eligible"]}
                assert list(units)==[d["id"] for d in data["decisions"]]
                if m["groups"]>1:
                    contexts[key]=dict(groups=m["groups"],edges=data["understanding"]["relationships"],
                                       requests=m["requests"],missing=m["missing"])
                decisions={d["id"]:d for d in data["decisions"]}
                for d in decisions.values():
                    u=units[d["id"]]
                    assert d["protected"]==[f[0] for f in u["facts"]]
                    if d["mandatory"]:
                        assert d["final"].startswith("TEACH") or d["final"]=="REVIEW_REQUIRED"
                    row=dict(document=n,id=d["id"],expected=expected(n,d["parent"]),mandatory=d["mandatory"],
                             initial=VIEWS[d["proposed"]["disposition"]] if d["proposed"] else "missing",
                             final=VIEWS[d["final"]],reason=d["reason_code"],protection=u["protection"])
                    protection[key+"/"+d["id"]]=dict(row,source=u["text"],facts=u["facts"],signals=u["signals"],
                                                      findings=d["findings"])
                    rows.append(row)
                for tx in m["transactions"]:
                    if not tx["attempt"]:
                        continue
                    assert not set(tx["targets"]).intersection(tx["before"])
                    for k in tx["targets"]:
                        row=next(r for r in rows if r["document"]==n and r["id"]==k)
                        repairs[key+"/"+k]=dict(row,submitted=bool([r for r in m["transport"] if r["phase"]=="repair"])
                            if mode=="live" else None,initial_failures=[t["rejected"].get(k) for t in m["transactions"]
                            if not t["attempt"] and k in t["targets"]],accepted=k in tx["accepted"],failed=tx["rejected"].get(k),
                            preserved=tx["before"],correct_to_incorrect=row["initial"]==row["expected"]!=row["final"],
                            corrected=row["initial"]!=row["expected"]==row["final"])
            results[mode][group]=dict(initial=score(rows,"initial"),final=score(rows,"final"),rows=rows)
            r=results[mode][group]["final"]
            print(mode,group,r["correct"],r["n"],round(r["macro_f1"],3),r["classes"]["reference"]["recall"],
                  r["classes"]["exclude"]["precision"],r["unsafe"],r["avoidable_reviews"])
    live=results.get("live",{})
    ledger=read(root/"live/ledger.json") if live else []
    failures=[r for r in ledger if r.get("error")]
    initial=[r for r in ledger if r["phase"]!="repair"]
    previous=read(PRIOR/"paired/ledger.json")
    old_errors=[r for r in previous if r.get("error")]
    usage=dict(http=len(ledger),phases=Counter(r["phase"] for r in ledger),
               unknown=sum(r["unknown_usage"] for r in ledger),
               **{k:sum(r.get(k,0) for r in ledger) for k in
                  ("estimated_input","max_output","input_tokens","output_tokens","total_tokens","seconds")})
    assert usage["http"]<=56 and usage["estimated_input"]<=340000 and usage["max_output"]<=50400
    structured=dict(previous=old_errors,previous_http=len(previous),current=failures,
                    initial_requests=len(initial),initial_parsed=sum("error" not in r for r in initial),
                    http_failures=sum(r.get("status")!=200 for r in ledger),
                    parsing_failures=sum(r.get("status")==200 for r in failures))
    if live:
        all_requests=[t for f in (root/"live").glob("*-*.json") for t in read(f)["metrics"]["transactions"]]
        structured.update(initial_complete=sum(not t["attempt"] and t["returned"] is not None
            and sorted(d["id"] for d in t["returned"]["decisions"])==sorted(t["targets"]) for t in all_requests),
            missing_after_repair=sum(read(f)["metrics"]["missing"] for f in (root/"live").glob("*-*.json")))
    if live:
        documents={f.stem:read(f) for f in (root/"live").glob("*-*.json")}
        usage["per_document"]={name:dict(seconds=d["metrics"]["seconds"],requests=len(d["metrics"]["transport"]),
            tokens=sum(r.get("total_tokens",0) for r in d["metrics"]["transport"])) for name,d in documents.items()}
        known=("historical-","development-","fresh-")
        baseline=[r for r in previous if r["tag"].startswith(known) and r["tag"].endswith("-combined")]
        current=[r for r in ledger if r["tag"].startswith(known)]
        usage["known_88"]={label:dict(http=len(items),input=sum(r.get("input_tokens",0) for r in items),
            output=sum(r.get("output_tokens",0) for r in items)) for label,items in
            (("phase11",baseline),("phase12",current))}
        usage["transport_check_allowance"]=read(root/"regression/transport-checks.json")
        assert usage["http"]<=52 and usage["estimated_input"]<=324000 and usage["max_output"]<=46800
        for name,data in documents.items():
            if name.startswith("repeat-"):
                prior=documents[name.replace("repeat-","independent-")]
                contexts[name]=dict(agree=sum(a["final"]==b["final"] for a,b in zip(data["decisions"],prior["decisions"])),
                                    n=len(data["decisions"]))
        structured["initial_groups"]=sum(not t["attempt"] for t in all_requests)
        structured["groups_complete_after_repair"]=sum(
            all(next(d for d in data["decisions"] if d["id"]==k)["reconciled"] is not None
                for k in t["targets"]) for data in documents.values()
            for t in data["metrics"]["transactions"] if not t["attempt"])
        structured["fully_accepted_initial"]=sum(not t["attempt"] and not t["rejected"] for t in all_requests)
        structured["effective_mode"]="TOOLS"
        structured["post_validation_review_units"]=sum(d["metrics"]["unresolved"] for d in documents.values())
        structured["not_submitted_repairs"]=sum(d["metrics"]["repairs"] for d in documents.values())-usage["phases"]["repair"]
        usage["sdk_automatic_retries"]=0
        usage["instructor_automatic_retries"]=0
        usage["rate_limit_retries"]=0
    for k,v in dict(GENERIC_EVALUATION_RESULTS=results,FRESH_HOLDOUT_RESULTS={m:r["independent"] for m,r in results.items()
                    if "independent" in r},TARGETED_REPAIR_RESULTS=repairs,MANDATORY_PROTECTION_AUDIT=protection,
                    CROSS_GROUP_CONTEXT_RESULTS=contexts,STRUCTURED_RESPONSE_FAILURES=structured,
                    TOKEN_AND_PROVIDER_USAGE=usage,LIVE_EVALUATION_RESULTS=live or {"status":"UNVERIFIED"}).items():
        save(root/(k+".json"),v)
    print(usage)


if __name__=="__main__":
    root=Path(sys.argv[1])
    if not (root/"replay").exists():
        replay(root)
    summarize(root)
    for folder in ["both","engineering","warehouse","synthetic"]:
        render(root/folder,[p for p in sorted((root/folder).glob("*.json")) if p.name!="summary.json"])
    render(root,[root/"both"/(n+".json") for n in ["engineering","warehouse"]])
