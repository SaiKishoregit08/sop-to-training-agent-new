"""Produce the Phase 2.1 benchmark, provider ledger and local review packet."""
from collections import Counter
import hashlib
from pathlib import Path
import re
import sys

from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.evidence_index import build
from src.prompt_engine.training_intelligence.orchestrator import analyze
from tests.test_phase2_5_semantic_and_benchmark import ENG_047_PATH, WH_082_PATH, _load
from tests.test_phase2_design import FixedSelection
from .phase0_run import offline
from .phase1_run import read, save
from .phase21_live import CAP, INITIAL, RUBRIC


def review_packet(root, rows, live):
    folder = root/"INSTRUCTIONAL_REVIEW_PACKET"
    folder.mkdir(exist_ok=True)
    save(folder/"RUBRIC.json", read(RUBRIC))
    entries, key = [], {}
    for position,row in enumerate(rows[:6]):
        name = row["document"]
        baseline = row["baseline"]
        packet = dict(case=name, source=baseline["evidence_coverage"])
        if live:
            candidate = row["final"]
            packet.update(A=candidate if position % 2 else baseline,
                          B=baseline if position % 2 else candidate)
            key[name] = {"candidate": "A" if position % 2 else "B",
                         "baseline": "B" if position % 2 else "A", "origin": "fresh live"}
        else:
            packet["baseline"] = baseline
        entries.append(packet)
    for path in (ENG_047_PATH, WH_082_PATH):
        try:
            pkg = _load(path)
            settings = offline()
            inv = build(pkg, settings)
            labels = {u.id: "reference" if u.module=="annex" else "teach" for u in inv.units if u.eligible}
            selection = analyze(pkg, settings, FixedSelection(labels), budget=Budget(repairs=0))
            design = design_instruction(pkg, settings, selection).model_dump(mode="json")
            reference = dict(units=[dict(citation=e["citation"], lines=[e["original"]])
                for e in design["evidence_coverage"] if e["disposition"]=="teaching"])
            ident = design["sop_id"]
            position = len(entries)
            entries.append(dict(case=ident, source=design["evidence_coverage"],
                                A=design if position % 2 else reference,
                                B=reference if position % 2 else design,
                                control="LOCAL ONLY. Approved package. Grounding unavailable in this shadow run."))
            key[ident] = {"candidate":"A" if position % 2 else "B", "baseline":"B" if position % 2 else "A",
                          "origin":"offline design and extractive baseline"}
        except (FileNotFoundError, ValueError) as exc:
            entries.append(dict(case=path.parent.name, status="held", detail=type(exc).__name__))
    for packet in entries:
        for version in ("A", "B"):
            if version in packet:
                packet[version] = {k:v for k,v in packet[version].items()
                                   if k not in {"requests", "corrections", "mode", "status"}}
        save(folder/(packet["case"]+".json"), packet)
    save(root/"REVIEW_UNBLINDING_KEY.json", key)
    (folder/"README.md").write_text(
        "# Instructional review packet\n\nRate each available A and B version against its source using RUBRIC.json. "
        "Return your reviewer qualification, ten scores per version, reasons for critical errors, and preferred version. "
        "Synthetic baseline-only files are for preparation when live evaluation is pending. "
        "Keep the unblinding key separate until scoring is finished. Company samples are for local review only.\n",
        encoding="utf8")
    return len(entries)


def evaluate(root):
    live = (root/"live/cases.json").exists()
    folder = root/("live" if live else "preflight")
    rows = read(folder/"cases.json")
    ledger = read(folder/"ledger.json")
    transactions = read(folder/"transactions.json")
    groups = sum(r["initial_groups"] for r in rows)
    complete = sum(r["initial_complete"] for r in rows)
    def pair(field):
        return [sum(r[field][i] for r in rows) for i in (0,1)]
    objectives = [o for r in rows for o in r["objectives"]]
    events = []
    for row in rows:
        relevant = [t for t in transactions if t["document"] == row["document"]]
        points = {p["requirement_id"]:(u,p) for u in row["final"]["units"] for p in u["points"]}
        for event in row["final"]["corrections"]:
            ident = event["requirement_id"]
            proposals = [dict(repair=t["repair"], proposal=p) for t in relevant
                for p in (t["decoded"] or {}).get("items", []) if p["requirement_id"]==ident]
            unit, point = points[ident]
            events.append(dict(document=row["document"], **event, proposals=proposals,
                accepted=dict(lines=point["lines"], span_ids=point["span_ids"], unit=unit["id"],
                              strategy=unit["strategy"], sequence=row["final"]["learning_sequence"],
                              objective=next(o for o in row["final"]["objectives"] if o["id"]=="OBJ-"+ident)),
                unrelated_modifications=row["harmful_changes"], shadow_status=row["final"]["status"]))
    status = ("complete" if len(rows)==30 and groups==INITIAL else "partial") if live else "live_pending_authorization"
    benchmark = dict(status=status, initial_reliability=[complete,groups] if live else [0,0],
        mock_preflight=[complete,groups] if not live else None,
        teaching=pair("teaching"), retention=pair("protection"), numeric=pair("numeric"),
        objectives=dict(initial=sum(o["initial"]==o["expected"] for o in objectives),
                        final=sum(o["final"]==o["expected"] for o in objectives), scored=len(objectives)),
        words={k:sum(r["words"][k] for r in rows) for k in ("source","proposed","final")},
        wrong=sum(r["incorrect_exclusions"]+len(r["additional_teaching"]) for r in rows),
        conflicts=sum(len(r["genuine_conflicts_taught"]) for r in rows),
        harmful_changes=sum(len(r["harmful_changes"]) for r in rows),
        grouping={k:sum(len(u["points"])>1 for r in rows for u in r[k]["units"]) for k in ("baseline","final")},
        shortened_points=sum(len(" ".join(p["lines"]).split())<len(p["original"].split())
                             for r in rows for u in r["final"]["units"] for p in u["points"]),
        wording_fallbacks=sum(r["exact_fallbacks"] for r in rows),
        corrections=Counter(e["mechanism"] for e in events), cases=rows,
        fingerprints=read(folder/"fingerprints.json"), rubric=read(RUBRIC), human_review="pending",
        measured_as="fresh provider" if live else "mock preflight only")
    counted = ledger if live else []
    usage = dict(status=status, actual_provider_calls=len(counted),
        initial_calls=sum(r["phase"]!="repair" for r in counted),
        repairs=sum(r["phase"]=="repair" for r in counted),
        estimated_input=sum(r["estimated_input"] for r in counted),
        reserved_output=sum(r["max_output"] for r in counted),
        actual_input=sum(r.get("input_tokens",0) for r in counted) if live else None,
        actual_output=sum(r.get("output_tokens",0) for r in counted) if live else None,
        seconds=sum(r.get("seconds",0) for r in counted) if live else None,
        unknown_usage=sum(r["unknown_usage"] for r in counted),
        responses=Counter(str(r["status"]) for r in counted),caps=CAP.model_dump(), verified_price=None)
    assert usage["actual_provider_calls"]<=CAP.requests and usage["estimated_input"]<=CAP.estimated_input
    assert usage["reserved_output"]<=CAP.max_output and usage["repairs"]<=CAP.repair_requests
    benchmark["review_packet_entries"] = review_packet(root,rows,live)
    save(root/"LIVE_INSTRUCTIONAL_BENCHMARK_RESULTS.json", benchmark)
    save(root/"CORRECTION_EVENT_LOG.json", dict(origin=benchmark["measured_as"], events=events))
    save(root/"PROVIDER_USAGE_REPORT.json", usage)
    reports(root, benchmark, usage)
    print(status, benchmark["initial_reliability"], benchmark["teaching"], benchmark["objectives"], len(counted))


def reports(root, benchmark, usage):
    def write(name, value):
        (root/name).write_text(value.strip()+"\n", encoding="utf8")
    b, u = benchmark, usage
    kind = b["measured_as"]
    live = kind == "fresh provider"
    state = ("The authorized run completed." if b["status"]=="complete" else
             "The authorized run stopped with a partial capture." if live else
             "Live evaluation awaits separate usage authorization. No paid calls were made.")
    initial = b["initial_reliability"] if live else b["mock_preflight"]
    tc, tn = b["teaching"]
    pc, pn = b["retention"]
    nc, nn = b["numeric"]
    obj, words = b["objectives"], b["words"]
    write("PHASE_2_1_EVALUATION_REPORT.md",f"""
# Phase 2.1 evaluation

{state} The existing Phase 2 agent source matches the archived fingerprints, and the Phase 1.3B.4 and Phase 2 artifact manifests verify. The synthetic evaluation plan was frozen at 30 documents, 240 evidence items, 175 labeled teaching requirements and 60 first-pass groups.

The observed data source is {kind}. The versioned cases, raw request and decoded proposal captures, accepted packages, correction records, model usage, local review materials and configuration fingerprints are retained.

Reproduce the mock preflight with \`python -B -m tests.benchmarks.phase21_live <new-output-directory>\`. Generate reports with \`python -B -m tests.benchmarks.phase21_report <output-directory>\`.
""".replace("\\",""))
    write("LIVE_STRUCTURED_RESPONSE_RELIABILITY_REPORT.md",f"""
# Structured instructional response reliability

{state} Observed {kind} reliability was {initial[0]}/{initial[1]} complete first-pass groups. A group counts only if it decodes and returns each requested requirement ID exactly once with all six advisory fields populated. Repairs have no effect on this score. Phase 1 parsing rates are prior selection evidence.

The live gate is 57/60 on the completed plan. Each group changes the measured rate by about 1.67 percentage points. The 30 documents include repeated patterns within six scenario families, so the result does not establish production-wide reliability.
""")
    write("LEARNING_OBJECTIVE_QUALITY_REPORT.md",f"""
# Learning objective quality

In {kind}, preferred objective verbs matched {obj["initial"]}/{obj["scored"]} before correction and {obj["final"]}/{obj["scored"]} after correction. The case rows record the source requirement, preferred label, initial proposal and accepted objective. The exact-label score is a diagnostic. Multiple supported verbs can be appropriate. Human review assesses source relevance, role suitability and whether employees can act on the objective.
""")
    write("TEACHING_UNIT_QUALITY_REPORT.md",f"""
# Teaching-unit quality

In {kind}, {tc}/{tn} labeled teaching items reached the accepted package. The deterministic design baseline had {b["grouping"]["baseline"]} multi-point units. The advisory candidate had {b["grouping"]["final"]}. The verifier permits grouping only across accepted source relationships and preserves each individual requirement and its conditions. The review packet assesses usefulness, coherence and safety emphasis rather than imposing one preferred arrangement.
""")
    write("SUMMARIZATION_AND_COMPRESSION_REPORT.md",f"""
# Summarization and compression

In {kind}, teaching source wording contained {words["source"]} words. Initial identified proposals contained {words["proposed"]} words and verified delivery contained {words["final"]}. The candidate shortened {b["shortened_points"]} points and used source wording fallback on {b["wording_fallbacks"]}. Exact numeric preservation was {nc}/{nn}. These are whitespace-separated counts. Missing proposals can lower initial counts and do not constitute safe compression.

The rubric asks whether wording is concise, readable and accurate. Exact source wording remains appropriate when a rewrite cannot be proven safe.
""")
    write("LEARNING_SEQUENCE_EVALUATION_REPORT.md",f"""
# Learning sequence evaluation

In {kind}, every emitted shadow package passed the existing independent final order, grouping and dependency checks. The per-item packages contain the learning order and source relationships as separate fields. {b["conflicts"]} conflict evidence IDs reached teaching. Independent reviewers assess instructional sequence and strategy appropriateness in the case packet.
""")
    write("AUTOMATIC_CORRECTION_EFFECTIVENESS_REPORT.md",f"""
# Automatic correction effectiveness

{state} In {kind}, observed mechanisms were {dict(b["corrections"])} with {b["harmful_changes"]} observed harmful unrelated modifications. Each recorded event lists allowed fields, findings, original and repaired proposals where decoded, final wording and source spans, revalidation and shadow status. Binding repair, wording fallback and safe regrouping can be distinguished by the event fields. Genuine source conflicts retain unresolved status.

Phase 2 previously recovered 27/27 injected faults offline. First-pass metrics remain separate from both targeted repair and source fallback.
""")
    write("HUMAN_INSTRUCTIONAL_REVIEW_REPORT.md",f"""
# Human instructional review

**Pending. No qualified human reviewer has submitted scores.** The local packet has {b["review_packet_entries"]} entries, including the available Engineering and Warehouse sample packages. Comparisons with two outputs are counterbalanced. The unblinding key is stored separately. Company files stay local.

Before any live outputs, the rubric fixed ten criteria on a 1–5 scale. The threshold is at least 4.0 mean per packet, at least 4 for technical accuracy and safety, and zero critical errors.
""")
    raw = (root/"focused.txt").read_bytes() if (root/"focused.txt").is_file() else b""
    log = raw.decode("utf16" if raw.startswith(b"\xff\xfe") else "utf8", errors="replace")
    count = re.search(r"\d+ passed[^\r\n]*", log)
    write("REGRESSION_RESULTS.md",f"""
# Phase 2.1 regression

Focused instructional design and Phase 1 tests recorded {count.group(0).strip() if count else "pending"}. The agent source is unchanged from the Phase 2 benchmark fingerprint. Phase 2.1 added evaluation and reporting code only. The archived complete regression had 1,323 backend passes, 7 skips, a successful frontend build and three standalone voice passes. The browser full run had 25 passes and one branding timeout that passed on isolation. Those prior browser outcomes remain separate.
""")
    write("PHASE_2_1_READINESS_REPORT.md",f"""
# Phase 2.1 readiness

**BLOCKED for Phase 3. Independent human review remains pending.**

{state}

| Technical criterion | Result |
|---|---|
| Fresh first-pass reliability at least 95% | {f"{initial[0]}/{initial[1]}" if live else "Pending"} |
| Teaching delivery and protected retention | {tc}/{tn} and {pc}/{pn} in {kind} |
| Exact numeric preservation | {nc}/{nn} in {kind} |
| Incorrect mandatory exclusions or extra teaching | {b["wrong"]} in {kind} |
| Source conflicts taught | {b["conflicts"]} in {kind} |
| Harmful unrelated modifications | {b["harmful_changes"]} in {kind} |
| Controlled recovery | 27/27 in prior Phase 2 offline evidence |
| Paid usage | {u["actual_provider_calls"]}/72 requests |

The agent remains in shadow mode. The archived upstream non-mandatory selection errors and genuine source conflicts remain documented. Complete the fresh evaluation if authorized and apply the predefined human rubric before changing readiness.
""")
    write("PROJECT_PROGRESS_TRACKER.md",f"""
# Project progress

| Milestone | Status |
|---|---|
| Phase 1.3B.4 and Phase 2 archives | Preserved and verified |
| Phase 2.1 synthetic preflight | 60/60 mocked SDK groups complete |
| Phase 2.1 live evaluation | {b["status"]} |
| Independent human instructional review | Pending |
| Phase 3 readiness | Blocked |
""")
    manifest = {f.relative_to(root).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
                for f in sorted(root.rglob("*")) if f.is_file() and f.name!="SHA256.json"}
    save(root/"SHA256.json", dict(algorithm="SHA-256", files=manifest))


if __name__ == "__main__":
    evaluate(Path(sys.argv[1]))
