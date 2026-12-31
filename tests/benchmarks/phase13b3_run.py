"""Replay the archived V2.1 decisions or run a frozen synthetic-only reassessment."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

from src.core.config import Settings
from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.wire import request_v2
from .phase0_run import offline
from .phase12_cases import package
from .phase13b1_score import disposition, metrics
from .phase13b2_live import IndexedMeter, LIMIT, MODEL, PILOT, cases as archived_cases, mock, run
from .phase13b2_score import FirstResponses, transport
from .phase1_run import VIEWS, read, save

BASE = Path("output/intelligent-training-engine/phase1_3b_2/run-01")
BLIND = Path(__file__).with_name("phase13b3_blind_v1.json")
INITIAL = 54
CAPS = (68, 275000, 61200)


def cases():
    documents = archived_cases()
    for item in read(BLIND):
        pkg = package("d0")
        labels = {}
        for req, (wording, label) in zip(pkg.modules[0].requirements, item["items"], strict=True):
            req.statement = wording
            labels[req.req_id + "/1"] = label
        documents["blind3-" + item["document"]] = pkg, labels
    return documents


class Meter(IndexedMeter):
    caps = CAPS
    initial = INITIAL


class Scripted:
    protocol = "2.1"

    def __init__(self, labels):
        self.labels = labels

    def __call__(self, payload, limit):
        _, compact, expand = request_v2(payload, indexed=True)
        rows = []
        for target, named in zip(payload["targets"], compact["targets"], strict=True):
            expected = self.labels[target["id"]]
            proposed = {"teach": "REVIEW_REQUIRED", "review": "TEACH_DIRECTLY",
                        "reference": "SUPPORTING_REFERENCE", "exclude": "EXCLUDE_NON_INSTRUCTIONAL"}[expected]
            rows.append(dict(id=named["id"], span_id=named["span_id"], disposition=proposed))
        return expand({"items": rows}, {})


def score(documents, folder, *, replay):
    cfg = offline(draft=True, llm_model=MODEL)
    rows, corrections = [], []
    archived = {(r["document"], r["id"]): r for r in read(BASE/"LIVE_REASSESSMENT_RESULTS.json")["rows"]}
    for tag, (pkg, labels) in documents.items():
        options = dict(budget=Budget(output_tokens=LIMIT, repairs=0), semantic_recovery=True)
        artifact = folder/(tag+".json")
        scripted = replay and tag.startswith("blind3-")
        if scripted:
            result = analyze(pkg, cfg, Scripted(labels), **options)
            before = analyze(pkg, cfg, Scripted(labels), **dict(options, semantic_recovery=False))
        elif artifact.exists():
            captured = Result.model_validate(read(artifact))
            assert captured.inventory.source_json == pkg.model_dump_json()
            tape = captured.metrics["transactions"]
            if replay:
                result = analyze(pkg, cfg, FirstResponses(tape), **options)
                before = captured
            else:
                result = captured
                before = analyze(pkg, cfg, FirstResponses(tape), **options)
        else:
            if replay:
                raise FileNotFoundError(artifact)
            continue
        handoff = build_handoff(pkg, cfg, result)
        teaching = {key: row for row in handoff.units for key in row.evidence_ids}
        units = {u.id: u for u in result.inventory.units}
        previous = {d.id: d for d in before.decisions}
        for decision in result.decisions:
            key = decision.id
            old = previous[key]
            unit = units[key]
            row = teaching.get(key)
            if decision.resolution == "source_fallback":
                assert row and decision.reconciled.basis == unit.text
                assert row.wording == unit.original and row.requirement_id == unit.parent
            archive_row = archived.get((tag, key), {})
            rows.append(dict(document=tag, id=key, expected=labels[key], mandatory=decision.mandatory,
                             raw=disposition(decision.proposed), before=VIEWS[old.final],
                             final=VIEWS[decision.final], baseline=archive_row.get("final"),
                             baseline_no_ai=archive_row.get("no_ai"), source=unit.model_dump(mode="json"),
                             proposed=decision.proposed, reconciled=decision.reconciled,
                             initial_findings=archive_row.get("pre_repair_findings", list(old.findings)),
                             final_findings=decision.findings, dependencies=decision.related,
                             handoff=row, revision=pkg.document_metadata.version,
                             source_digest=handoff.source_digest, resolution=decision.resolution,
                             origin="scripted" if scripted else "archived" if replay else "live"))
        corrections.extend(dict(document=tag, **e.model_dump(mode="json")) for e in result.corrections)
    cohorts = defaultdict(list)
    for row in rows:
        name = row["document"].split("-")[0]
        cohorts[name].append(row)
        if name != "blind3":
            cohorts["matched"].append(row)
        if name in {"historical", "development", "fresh", "independent"}:
            cohorts["primary"].append(row)
    scores = {}
    for name, items in cohorts.items():
        scores[name] = {key: metrics(items, key) for key in ("raw", "before", "final")}
        scores[name]["harmful"] = sum(r["expected"] == r["before"] != r["final"] for r in items)
        scores[name]["handoff_coverage"] = [sum(r["mandatory"] and r["handoff"] is not None for r in items),
                                             sum(r["mandatory"] for r in items)]
    return json.loads(json.dumps(dict(scores=scores, rows=rows, corrections=corrections),
                                 default=lambda obj: obj.model_dump(mode="json")))


def execute(root, mode):
    docs = cases()
    if mode == "replay":
        result = score(docs, BASE/"live", replay=True)
        save(root/"OFFLINE_EVALUATION_RESULTS.json", result)
        save(root/"CORRECTION_EVENT_LOG.json", {"offline": result["corrections"]})
        return
    cfg = Settings().model_copy(update={"allow_unapproved_draft_review": True})
    if cfg.llm_model != MODEL or cfg.llm_provider.lower() != "openai":
        raise ValueError("Configured model/provider differs from the frozen Luna deployment")
    files = [BLIND, Path(__file__), *sorted(Path("tests/benchmarks").glob("phase*.py")),
             *sorted(Path("tests/benchmarks").glob("phase*.json")),
             *sorted(Path("src/prompt_engine/training_intelligence").glob("*.py")),
             Path("src/core/llm_options.py")]
    meta = dict(files={str(p): sha256(p.read_bytes()).hexdigest() for p in files},
                sources={k: sha256(p.model_dump_json().encode()).hexdigest() for k, (p, _) in docs.items()},
                labels={k: sha256(json.dumps(l, sort_keys=True).encode()).hexdigest() for k, (_, l) in docs.items()},
                caps=list(CAPS), model=MODEL, provider=cfg.llm_provider)
    if mode == "live" and meta != read(root/"preflight/fingerprints.json"):
        raise ValueError("Frozen code, input or budget changed")
    folder = root/("live" if mode == "live" else "preflight")
    folder.mkdir()
    save(folder/"fingerprints.json", meta)
    if mode == "preflight":
        cfg = cfg.model_copy(update={"llm_api_key": "offline", "llm_base_url": "https://offline.invalid/v1"})
    meter = Meter(cfg, folder, mode == "preflight")
    if mode == "preflight":
        with patch.object(meter.client.client._client, "_send_single_request", side_effect=mock):
            run(folder, cfg, docs, meter, semantic_recovery=True)
        assert meter.pilot_passed and len(meter.usage) == INITIAL
        save(folder/"plan.json", dict(initial=INITIAL, documents=len(docs), units=sum(len(l) for _, l in docs.values()),
                                     estimated_input=sum(r["estimated_input"] for r in meter.usage),
                                     groups=Counter(r["tag"].split("-")[0] for r in meter.usage), caps=CAPS))
    else:
        run(folder, cfg, docs, meter, semantic_recovery=True)
        result = score(docs, folder, replay=False)
        ledger = read(folder/"ledger.json")
        usage = transport(ledger, read(folder/"tool-evidence.json"))
        result.update(status="complete" if len(result["rows"]) == sum(len(l) for _, l in docs.values()) else "partial",
                      pilot=meter.pilot_passed, provider_usage=usage, caps=CAPS)
        save(root/"LIVE_REASSESSMENT_RESULTS.json", result)
        events = read(root/"CORRECTION_EVENT_LOG.json")
        save(root/"CORRECTION_EVENT_LOG.json", {**events, "live": result["corrections"]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--preflight", action="store_true")
    group.add_argument("--authorized-luna", action="store_true")
    args = parser.parse_args()
    execute(args.root, "live" if args.authorized_luna else "preflight" if args.preflight else "replay")
