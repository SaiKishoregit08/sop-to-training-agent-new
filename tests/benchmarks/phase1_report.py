"""Compile sidecar views from saved results. Never invokes the provider."""
import sys
from collections import Counter
from pathlib import Path
from tests.benchmarks.phase1_run import labels, quality, read, save, VIEWS


def line(text):
    return str(text).replace("|", r"\|").replace("\n", " ")


def summarize(root):
    docs = {}
    scores = {}
    for run in ("live", "constrained-live"):
        if not (root/run/"usage.json").is_file():
            continue
        cases = {}
        for file in sorted((root/run).glob("??-*.json")):
            data = read(file)
            cases[file.stem] = labels(file.stem[3:], data)
            docs[run+"/"+file.stem] = data
        scores[run] = quality(cases)
        scores[run]["usage"] = read(root/run/"usage.json")
        scores[run]["tokens"] = {k: sum(row.get(k, 0) for row in scores[run]["usage"])
                                 for k in ("estimated_input","input_tokens","output_tokens","total_tokens")}
    save(root/"LIVE_AI_VALIDATION.json", scores or {"status": "UNVERIFIED"})
    current = root/"verification" if (root/"verification/controlled").is_dir() else root
    for path in sorted((current/"controlled").rglob("result.json")):
        docs[path.parent.relative_to(current).as_posix()] = read(path)
    fields = {name:{} for name in ("SOURCE_EVIDENCE_INVENTORY","DOCUMENT_UNDERSTANDING","AUDIENCE_ANALYSIS",
        "LEARNING_OBJECTIVES","TRAINING_CONTENT_SELECTION","SEMANTIC_RELATIONSHIPS","CONSOLIDATION_CANDIDATES",
        "SOURCE_RECONCILIATION","MANDATORY_CONTENT_COVERAGE","TOKEN_AND_COST_METRICS")}
    views = {k: [f"# {k} · advisory evaluation"] for k in set(VIEWS.values())}
    table = ["| Document | Eligible | Analysed / units | Mandatory | Teach | Reference | Exclude | Review | Mandatory taught / retained | Calls | Tokens | Seconds |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    comparison = ["# Source and recommendation comparison",
                  "Only live and constrained-live rows used a provider. All reasons are untrusted suggestions.",
                  "","| Case | Source | Interpretation | Objective | Importance | Proposed | Final | Reason | Protected facts | Source link | Status |",
                  "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, data in docs.items():
        inv, understanding, decisions, m = (data[k] for k in ("inventory","understanding","decisions","metrics"))
        for dest, obj in zip(fields, [inv,understanding,understanding["audience"],understanding["objectives"],
                                     decisions,understanding["relationships"],understanding["consolidation_candidates"]]):
            fields[dest][name] = obj
        index = {u["id"]:u for u in inv["units"] if u["eligible"]}
        assert len(index)==len(decisions) and set(index)=={d["id"] for d in decisions}
        mandatory = [d for d in decisions if d["mandatory"]]
        taught = sum(VIEWS[d["final"]]=="teach" for d in mandatory)
        held = sum(d["final"]=="REVIEW_REQUIRED" for d in mandatory)
        assert taught+held==len(mandatory)
        counts = Counter(VIEWS[d["final"]] for d in decisions)
        fields["SOURCE_RECONCILIATION"][name] = dict(eligible=m["eligible"], units=len(index),
                disposition=counts, findings=data["findings"], unavailable=inv["inaccessible"],
                verification=Counter(d["status"] for d in decisions))
        fields["MANDATORY_CONTENT_COVERAGE"][name] = dict(total=len(mandatory), taught=taught,
                review=held, lost=0, protected=m["protected"], ids=[d["id"] for d in mandatory])
        fields["TOKEN_AND_COST_METRICS"][name] = dict(m, price=None, pricing="No billing data supplied")
        tokens = sum(t["total_tokens"] for t in m["transport"]) if m["transport"] else (
            "~"+str(sum(t["estimated_input"]+t.get("estimated_output",0) for t in m["requests"])))
        values = [name,m["eligible"],str(m["analyzed"])+"/"+str(m["units"]),m["mandatory"],
                  *[counts[c] for c in ("teach","reference","exclude","review")],
                  f"{taught}/{taught+held}",m["calls"],tokens,round(m["seconds"],3)]
        table.append("| "+" | ".join(map(str,values))+" |")
        for d in decisions:
            u = index[d["id"]]
            p = d["proposed"] or {}
            reason = p.get("reason","Missing provider proposal")
            ref = u["id"]+" "+u["citation"]
            views[VIEWS[d["final"]]].append(f"- {name} · {ref} · {u['text']} — {reason} ({d['status']})")
            values = [name,u["text"],[x["kind"] for x in understanding["interpretations"] if x["evidence"]==u["id"]],
                      [o["skill"]+" · "+o["outcome"] for o in d["objectives"]],p.get("roles"),
                      p.get("disposition"),d["final"],reason,[f[2] for f in u["facts"]],ref,d["status"]+" "+str(d["findings"])]
            comparison.append("| "+" | ".join(map(line,values))+" |")
    for name, output in fields.items():
        save(root/(name+".json"),output)
    for name, output in zip(["SELECTED_TRAINING_CONTENT","SUPPORTING_REFERENCES","EXCLUDED_CONTENT_WITH_REASONS",
                             "UNRESOLVED_CONTENT","COMPARISON","DOCUMENT_METRICS"],
                            [views["teach"],views["reference"],views["exclude"],views["review"],comparison,table]):
        (root/(name+".md")).write_text("\n".join(output)+"\n",encoding="utf8")


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
