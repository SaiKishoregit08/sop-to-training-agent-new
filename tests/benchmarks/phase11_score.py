"""Read recorded outcomes. Never call a model during scoring."""
import sys
from collections import Counter
from pathlib import Path
from .phase11_cases import SETS, NEW, CASES, source, T, R, X
from .phase1_run import main, read, save, VIEWS, offline, controlled


def score(rows, key):
    counts = Counter(r["expected"] for r in rows)
    actual = Counter(r[key] for r in rows)
    correct = Counter(r[key] for r in rows if r[key] == r["expected"])
    classes = {}
    for k in (T,R,X):
        tp = correct[k]
        classes[k] = dict(tp=tp, precision=tp/actual[k] if actual[k] else None,
                          recall=tp/counts[k], f1=2*tp/(actual[k]+counts[k]))
    return dict(n=len(rows), distribution=counts, predicted=actual, correct=sum(correct.values()),
                accuracy=sum(correct.values())/len(rows), classes=classes,
                macro_f1=sum(c["f1"] for c in classes.values())/3,
                wrong_exclusions=actual[X]-correct[X], review=actual["review"],
                review_rate=actual["review"]/len(rows))


def costs(ledger):
    return dict(http=len(ledger), phases=Counter(r["phase"] for r in ledger),
                failures=sum("error" in r for r in ledger), unknown=sum(r["unknown_usage"] for r in ledger),
                **{k:sum(r.get(k,0) for r in ledger) for k in
                   ("input_tokens","output_tokens","total_tokens","estimated_input","max_output","seconds")})


def run(root):
    sys.path.insert(0,str((root/"baseline").resolve()))
    from phase1.orchestrator import analyze as original
    prior = root.parents[1]/"phase1/run-01/constrained-live"
    ledger = read(root/"paired/ledger.json")
    results, comparisons, roles, relationships, repairs, cross, protections = {}, {}, {}, {}, {}, {}, {}
    lines = ["# Frozen labels and recorded results", "Macro F1 uses teach, lookup and exclude. Reviews count as misses.",
             "Original Phase 1 live results exist for historical only. Controlled is the old scripted provider.",
             "Deterministic uses production teaching point membership by requirement.",
             "|Set|Method|Correct|Macro F1|Correct exclusions|Incorrect exclusions|Reviews|",
             "|---|---|---|---|---|---|---|"]
    for section,names in SETS.items():
        rows = []
        for name in names:
            original_run = original(source(name),offline(draft=True),controlled)
            deterministic = main.run_deterministic_prompt_stages(source(name),offline(draft=True))
            taught = {k for p in deterministic.training_content.teaching_points for k in p.source_requirement_ids}
            historical = read(next(prior.glob("*-"+name+".json"))) if section == "historical" else None
            for i,d in enumerate(original_run.decisions):
                index = int(d.parent.split("-")[-1])-1
                label = NEW[name][index][0] if name in NEW else CASES[name][index][1]
                item = dict(name=name,id=d.id,expected=label,all_teach=T, deterministic=T if d.parent in taught else R,
                            phase1_controlled=VIEWS[d.final])
                if historical:
                    old = historical["decisions"][i]
                    assert old["id"] == d.id
                    item.update(phase1_live=VIEWS[old["final"]],phase1_raw=VIEWS[old["proposed"]["disposition"]])
                rows.append(item)
            for method in ("combined","sequential"):
                tag = f"{section}-{name}-{method}"
                data = read(root/"paired"/(tag+".json"))
                m = data["metrics"]
                assert data["inventory"]["digest"] == original_run.inventory.digest
                units = {u["id"]:u for u in data["inventory"]["units"] if u["eligible"]}
                assert list(units) == [d["id"] for d in data["decisions"]]
                assert all(d["protected"] == [f[0] for f in units[d["id"]]["facts"]] for d in data["decisions"])
                raw = {d["id"]:d for a in m["audit"] if a.get("repair")==0 for d in a["raw"]["decisions"]}
                roles[tag] = dict(accepted=data["understanding"]["audience"], proposals={k:v["audience"] for k,v in raw.items()},
                                  rejected=[d["id"] for d in data["decisions"] if any("actor" in f or "audience" in f for f in d["annotations"])])
                relationships[tag] = dict(verified=data["understanding"]["relationships"],
                    rejected=[(d["id"],f) for d in data["decisions"] for f in d["annotations"] if "relationship" in f],
                    profile_findings=[f for f in data["findings"] if f.startswith("profile:")])
                if m["groups"] > 1:
                    cross[tag] = dict(groups=m["groups"], profile=m["profile"],links=relationships[tag]["verified"],
                                      requests=m["requests"],missing=m["missing"])
                attempted = {k for req in m["requests"] if req["repair"] for k in req["ids"]}
                protections[tag] = dict(units=len(units),protected_facts=m["protected"], mandatory=m["mandatory"],
                                        missing_source=0,missing_proposal=m["missing"],outcomes=Counter())
                for item,d in zip(rows[-len(units):],data["decisions"],strict=True):
                    k = d["id"]
                    assert k == item["id"]
                    final = VIEWS[d["final"]]
                    first = VIEWS[raw[k]["disposition"]] if k in raw else "missing"
                    item.update({method:final,method+"_initial":first,method+"_mandatory":d["mandatory"],
                                 method+"_reason":d["reason_code"]})
                    if k in attempted:
                        repairs[tag+"/"+k] = dict(submitted=any(r["phase"]=="repair" for r in m["transport"]),
                            initial=first,final=final,expected=item["expected"],
                            findings=[f for f in data["findings"] if f.startswith(k+":")],
                            successful=final==item["expected"],changed=first!=final)
                    if d["mandatory"]:
                        bucket = ("awaiting_review" if final=="review" else "incorrectly_removed" if final!=T else
                                  "conservatively_retained" if item["expected"]!=T or "needed_context" in d["findings"]
                                  else "selected_after_repair" if k in attempted else "correctly_selected")
                        protections[tag]["outcomes"][bucket]+=1
        methods = ["all_teach","deterministic","phase1_controlled"]
        if section=="historical":
            methods += ["phase1_raw","phase1_live"]
        methods += ["combined_initial","combined","sequential_initial","sequential"]
        scores = {k:score(rows,k) for k in methods}
        results[section] = dict(rows=rows,scores=scores)
        for k,s in scores.items():
            lines.append(f'|{section}|{k}|{s["correct"]}/{s["n"]}|{s["macro_f1"]:.3f}|{s["classes"][X]["tp"]}|{s["wrong_exclusions"]}|{s["review"]}|')
        for k in ("combined","sequential"):
            tags = [f"{section}-{n}-{k}" for n in names]
            comparisons[section+"-"+k] = dict(scores[k], costs=costs([r for r in ledger if r["tag"] in tags]),
                role_rejections=sum(len(roles[t]["rejected"]) for t in tags),
                link_rejections=sum(len(relationships[t]["rejected"]) for t in tags),
                incorrect_class_reason_proxy=sum(r[k]!=r["expected"] and r[k]!="review" for r in rows),
                mandatory=sum(r[k+"_mandatory"] for r in rows),
                unsafe=sum(r[k]==X and r["expected"]==T for r in rows),
                taught_mandatory=sum(r[k+"_mandatory"] and r[k]==T for r in rows))
    for f in (root/"paired").glob("recheck*.json"):
        a = read(f)
        cross[f.stem] = dict(groups=a["metrics"]["groups"],links=a["understanding"]["relationships"],
                             missing=a["metrics"]["missing"],dispositions=a["metrics"]["dispositions"])
    for f in (root/"paired").glob("repeat*.json"):
        a = read(f)
        b = read(f.with_name(f.name.replace("repeat","historical")))
        comparisons[f.stem] = dict(same_final=[d["final"] for d in a["decisions"]]==[d["final"] for d in b["decisions"]],
                                   costs=costs(a["metrics"]["transport"]))
    usage = dict(costs(ledger), automatic_retries=0, structured_retries=0, rate_limit_retries=0,
                 limits=[72,400000,108000], by_strategy={k:costs([r for r in ledger if r["tag"].endswith(k)])
                 for k in ("combined","sequential")})
    assert usage["http"]<=72 and usage["estimated_input"]<=400000 and usage["max_output"]<=108000
    for key,data in dict(AGENT_STRATEGY_COMPARISON=comparisons, SOURCE_PROTECTION_REPORT=protections,
        AUDIENCE_VALIDATION_RESULTS=roles, RELATIONSHIP_RECONCILIATION_RESULTS=relationships,
        CROSS_GROUP_UNDERSTANDING_RESULTS=cross,LIVE_REPAIR_RESULTS=repairs,GENERIC_EVALUATION_RESULTS=results,
        INDEPENDENT_HOLDOUT_RESULTS=results["fresh"], PROVIDER_USAGE_REPORT=usage,
        ADMINISTRATIVE_SELECTION_RESULTS={k:[r for r in v["rows"] if r["expected"]==X or X in (r["combined"],r["sequential"])]
                                          for k,v in results.items()}).items():
        save(root/(key+".json"),data)
    (root/"ORIGINAL_VS_IMPROVED_SELECTION.md").write_text("\n".join(lines),encoding="utf8")
    print("\n".join(lines),usage)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
