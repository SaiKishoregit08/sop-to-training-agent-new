"""Offline by default. Render existing recordings without contacting a provider."""
import argparse
import json
from collections import Counter
from html import escape
from pathlib import Path
from unittest.mock import patch

from src.first_stage import pdf_inventory
from src.first_stage.classifier import load_category_template
from src.prompt_engine.training_intelligence.agents import Provider
from .phase1_run import (main, SOURCES, controlled, Settings, IntermediateJSONPackage, analyze,
                         Budget, read, validate_source_grounding, VIEWS)

EXPORTS = dict(teach="SELECTED_TRAINING_CONTENT", exclude="EXCLUDED_CONTENT",
               reference="SUPPORTING_REFERENCES", review="UNRESOLVED_CONTENT")
HTML = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>Training selection review</title><style>
body{margin:3vw;font:15px/1.5 system-ui;color:#152d40;background:#f4f7fa}
h1{letter-spacing:-1px}article{background:white;padding:18px;border-radius:12px;margin:18px 0}
nav{position:sticky;top:0;background:#15384a;color:white;padding:12px;border-radius:8px}
input,select{font:inherit;max-width:32%;padding:6px;border-radius:4px}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{padding:10px;vertical-align:top;
border-bottom:1px solid #ccd6dc;text-align:left;overflow-wrap:anywhere}th{color:#346775}
td:first-child{width:32%}tr[data-view=review]{background:#fff3da}tr[data-view=exclude]{background:#f3f6fa}
summary{cursor:pointer;color:#146d70}details{max-width:80vw}small{display:block;color:#526673}
</style><h1>Training selection review</h1><p>Advisory only · Source text is authoritative.
Controlled runs use scripted responses. Model reason codes describe proposals, not verified facts.</p>
<nav><input type=search placeholder="Search source or ID" aria-label="Search">
<select aria-label="Disposition"><option value="">All decisions</option><option>teach</option>
<option>reference</option><option>exclude</option><option>review</option></select>
<select aria-label="Document"><option value="">All documents</option>OPTIONS</select> <output></output></nav>"""
SCRIPT = """<script>
const [q,view,doc]=document.querySelectorAll('input,select');
function update(){let n=0; for(const a of document.querySelectorAll('article')){
let shown=0;for(const r of a.querySelectorAll('tbody tr')){
r.hidden=!!((doc.value&&doc.value!==a.id)||(view.value&&view.value!==r.dataset.view)||
!r.textContent.toLowerCase().includes(q.value.toLowerCase()));if(!r.hidden)shown++}
a.hidden=!shown;n+=shown}document.querySelector('output').value=n+' decisions'}
for(const x of [q,view,doc])x.oninput=update;update()</script></html>"""


def render(folder, files):
    sections, options = [], []
    exports = {k:[] for k in [*EXPORTS.values(),"DOCUMENT_UNDERSTANDING","EXISTING_VS_AI_COMPARISON"]}
    for path in files:
        data = read(path)
        if not isinstance(data, dict) or "decisions" not in data:
            continue
        name = path.stem
        m, u = data["metrics"], data["understanding"]
        source = {r["id"]:r for r in data["inventory"]["units"]}
        totals = Counter(VIEWS[d["final"]] for d in data["decisions"])
        purpose = [i["quote"] for i in u["interpretations"] if i["kind"] in ("purpose","scope")]
        obj = [o["skill"]+" · "+o["outcome"] for o in u["objectives"]]
        usage = m["transport"]
        model = sorted({t.get("returned_model") or m["configured_model"] for t in usage})
        info = (f'{m.get("source_type","Synthetic")} · {m["provider"]} · {m.get("strategy","combined")} · '
                f'{", ".join(model) or "no model"} · {len(usage)} HTTP · '
                f'{sum(t.get("total_tokens",0) for t in usage)} known tokens · {m["seconds"]:.2f}s · '
                f'{len(data["decisions"])} units · {m["mandatory"]} protected · {m["candidates"]} consolidation candidates · '
                + " · ".join(f"{totals[k]} {k}" for k in EXPORTS))
        desc = "Purpose / scope — "+(" | ".join(purpose) or "unspecified")+" · Audience — "+", ".join(u["audience"])
        exports["DOCUMENT_UNDERSTANDING"].append(f"## {name}\n{info}\n\n{desc}\n\n"+"\n".join(obj))
        options.append(f"<option>{escape(name)}</option>")
        sections.append(f'<article id="{escape(name)}"><h2>{escape(name)}</h2>{escape(info)}<p>{escape(desc)}</p>'
                        f'<details><summary>{len(obj)} objectives and consolidation candidates</summary>'
                        +escape(" | ".join(obj))+escape(str(u["consolidation_candidates"]))+"</details>"
                        "<table><thead><tr><th>Source</th><th>Importance / original</th><th>Final / basis</th>"
                        "<th>Validation / repair</th></tr></thead><tbody>")
        for d in data["decisions"]:
            key = d["id"]
            t = source[key]
            view = VIEWS[d["final"]]
            first = [p for a in m.get("audit",[]) if a.get("repair")==0 for p in a["raw"]["decisions"] if p["id"]==key]
            p = (first[0] if first else {}) if "audit" in m else d["proposed"] or {}
            repair = sum(key in r["ids"] and r["repair"] for r in m["requests"])
            intro = f'{name} · {key} · {d["citation"]} · {t["text"]}'
            proposal = f'{p.get("roles",[])} · {p.get("disposition","missing")}'
            reason = d.get("reason_code","unverified")
            result = f'{d["final"]} · {reason}'
            latest = d.get("reconciled") or {}
            audience = latest.get("audience","unknown")
            validation = f'{d["status"]} · {d["findings"]} · {repair} repair attempts · actor {audience}'
            if "protection" in t:
                concepts = [a["kind"] for a in u["interpretations"] if a["evidence"] == key]
                basis = (latest.get("relevance") or {}).get("basis")
                result += f' · {t["protection"]} · concepts {concepts}'
                if basis:
                    result += " · " + basis
                validation += f' · dependencies {d["related"]}'
                if repair:
                    validation += " · " + str([a["rejected"].get(key) for a in m.get("transactions",[])
                                                if key in a["rejected"]])
            line = f'- {intro} · protected={d["mandatory"]} · {proposal} → {result} · {validation}'
            exports[EXPORTS[view]].append(line)
            exports["EXISTING_VS_AI_COMPARISON"].append(line)
            sections.append(f'<tr data-view="{view}"><td>{escape(t["text"])}<small>{escape(key)} · '
                            f'{escape(d["citation"])} · protected {d["mandatory"]}</small></td>'
                            f'<td>{escape(proposal)}</td><td>{escape(result)}</td><td>{escape(validation)}</td></tr>')
        sections.append("</tbody></table></article>")
    for k,v in exports.items():
        (folder/(k+".md")).write_text("# "+k+"\n\n"+"\n".join(v), encoding="utf8")
    (folder/"TRAINING_SELECTION_REPORT.html").write_text(
        HTML.replace("OPTIONS","".join(options))+"".join(sections)+SCRIPT,encoding="utf8")


def evaluate(args):
    cfg = Settings().model_copy(update={"allow_unapproved_draft_review": args.draft_review})
    provider = controlled
    if args.live:
        if not args.consent or not args.limits or min(args.limits) <= 0:
            raise PermissionError("Require explicit external processing consent and limits")
        calls, inp, out = args.limits
        provider = Provider(cfg, consent=True, max_requests=calls, max_input=inp, max_output=out)
        provider.ledger = args.output/"ledger.json"
    for name,path in (SOURCES if args.samples else {args.source.stem:args.source}).items():
        grounding = None
        if path.suffix.lower() == ".pdf":
            if not args.category:
                raise ValueError("Supply a confirmed T05 category for offline classification")
            doc = main.ingest_sop_pdf(path,cfg)
            classification = load_category_template(args.category).classification
            with patch.object(pdf_inventory,"classify_sop",return_value=classification):
                pkg = pdf_inventory.extract_pdf_inventory(doc,cfg)
            grounding = validate_source_grounding(doc,pkg,verify_claims=True,verify_sequence=True)
        else:
            raw = read(path)
            pkg = IntermediateJSONPackage.model_validate(raw.get("intermediate_package",raw))
        for strategy in (["combined","sequential"] if args.both else ["combined"]):
            if args.live:
                provider.tag = name+"-"+strategy
            r = analyze(pkg,cfg,provider,strategy=strategy,grounding=grounding,budget=Budget(output_tokens=1500))
            r.metrics["source_type"] = path.suffix
            (args.output/f"{name}-{strategy}.json").write_text(r.model_dump_json(indent=2),encoding="utf8")


def cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--samples",action="store_true")
    group.add_argument("--source",type=Path)
    group.add_argument("--report",type=Path,nargs="+")
    p.add_argument("--category")
    p.add_argument("--limits",type=int,nargs=3)
    for flag in ["draft-review","live","consent","both"]:
        p.add_argument("--"+flag,action="store_true")
    args = p.parse_args()
    args.output.mkdir(parents=True)
    if not args.report:
        evaluate(args)
    render(args.output, [f for d in args.report or [args.output] for f in sorted(d.glob("*.json"))])


if __name__ == "__main__":
    cli()
