"""Replay frozen Phase 1.3B.3 provider responses and audit the verified handoff."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.protection import protection_provenance
from .phase0_run import offline
from .phase13b1_score import disposition, metrics
from .phase13b2_live import LIMIT, MODEL, PILOT
from .phase13b2_score import FirstResponses
from .phase13b3_run import Scripted, cases
from .phase1_run import VIEWS, read, save

ENGINE_OUTPUT = Path("output/intelligent-training-engine")
BASE = ENGINE_OUTPUT / "phase1_3b_3/run-01"
ARMS = {
    "A_original": (False, False),
    "B_provenance": (True, False),
    "C_prohibition": (False, True),
    "D_combined": (True, True),
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class RecordedResponses(FirstResponses):
    def __init__(self, transactions):
        super().__init__(transactions)
        self.repairs = {tuple(tx["targets"]): tx["returned"] for tx in transactions if tx["attempt"]}
        self.unavailable = []

    def __call__(self, data, limit):
        if not data["repair"]:
            return super().__call__(data, limit)
        ids = tuple(t["id"] for t in data["targets"])
        if ids not in self.repairs:
            self.unavailable.append(ids)
            raise PermissionError("No exact archived repair response for this scope")
        return self.repairs[ids]


def verified_inputs(documents):
    manifests = {}
    for file in sorted(ENGINE_OUTPUT.glob("*/run-01/SHA256.json")):
        if file.parent.parent.name == "phase1_3b_4":
            continue
        manifest = read(file)
        entries = manifest.get("files", manifest)
        if not isinstance(entries, dict):
            continue
        bad = [k for k, expected in entries.items() if not (file.parent/k).is_file()
               or digest(file.parent/k) != expected]
        if bad:
            raise ValueError(f"Archive manifest mismatch in {file}: {bad}")
        manifests[str(file)] = len(entries)
    old = read(BASE/"live/fingerprints.json")
    for tag, (pkg, labels) in documents.items():
        assert sha256(pkg.model_dump_json().encode()).hexdigest() == old["sources"][tag]
        assert sha256(json.dumps(labels, sort_keys=True).encode()).hexdigest() == old["labels"][tag]
    tracked_prior = {}
    for name, expected in old["files"].items():
        path = Path(name)
        if path.is_file() and digest(path) != expected:
            tracked_prior[name] = {"archived": expected, "current": digest(path)}
    files = [Path(__file__), Path(__file__).with_name("phase13b4_contrast_v1.json"),
             Path("tests/test_phase13b4.py"),
             *sorted(Path("src/prompt_engine/training_intelligence").glob("*.py"))]
    return dict(revision=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                manifests=manifests, sources=old["sources"], labels=old["labels"],
                changed_since_baseline=tracked_prior, candidate={f.as_posix(): digest(f) for f in files})


def rows_for(pkg, tag, labels, result, provenance, cfg):
    handoff = build_handoff(pkg, cfg, result)
    taught = {key: row for row in handoff.units for key in row.evidence_ids}
    units = {u.id: u for u in result.inventory.units}
    records = {r.evidence_id: r for r in provenance.records} if provenance else {}
    requirements = {r.req_id: r for m in pkg.modules for r in m.requirements}
    rows = []
    for d in result.decisions:
        unit, row = units[d.id], taught.get(d.id)
        if row is not None:
            req = requirements[unit.parent]
            assert row.requirement_id == req.req_id and d.id in row.evidence_ids
            assert row.source == req.source and row.wording == unit.original == req.statement
            assert row.limits == unit.limits and row.exceptions == unit.exceptions
            assert row.fact_ids == tuple(f[0] for f in unit.facts) and row.visual_ids == unit.visuals
        if d.resolution == "source_fallback":
            assert row is not None and d.reconciled.basis == unit.text
        assert "conflict" not in d.findings or row is None
        rows.append(dict(document=tag, id=d.id, expected=labels[d.id], mandatory=unit.mandatory,
                         raw=disposition(d.proposed), final=VIEWS[d.final], findings=d.findings,
                         dependencies=d.related, proposed=d.proposed, reconciled=d.reconciled,
                         resolution=d.resolution, handoff=row, source=unit, provenance=records.get(d.id)))
    return rows


def denominator(rows):
    protected = [r for r in rows if r["mandatory"]]
    labeled_teach = [r for r in rows if r["expected"] == "teach"]
    labeled_reference = [r for r in rows if r["expected"] == "reference"]
    confirmed = [r for r in rows if r["provenance"] and r["provenance"].mandatory_teaching]
    return dict(
        protected_retention=[len(protected), len(protected)],
        labeled_selection=[sum(r["final"] == "teach" for r in labeled_teach), len(labeled_teach)],
        labeled_handoff=[sum(r["handoff"] is not None for r in labeled_teach), len(labeled_teach)],
        handoff_protected=[sum(r["handoff"] is not None for r in protected), len(protected)],
        source_confirmed_handoff=[sum(r["handoff"] is not None for r in confirmed), len(confirmed)],
        source_confirmed_gold_overlap=sum(r["expected"] == "teach" for r in confirmed),
        source_confirmed_gold_non_teaching=sum(r["expected"] != "teach" for r in confirmed),
        protected_gold_overlap=sum(r["expected"] == "teach" for r in protected),
        supporting_reference=[sum(r["final"] == "reference" for r in labeled_reference), len(labeled_reference)],
        unresolved_protected=sum(r["final"] == "review" for r in protected),
        contested_protection=sum(r["source"].protection == "contested" and r["final"] == "review"
                                 for r in protected),
        mandatory_exclusions=sum(r["final"] == "exclude" for r in protected),
        incorrectly_accepted_teaching=sum(r["expected"] != "teach" and r["final"] == "teach" for r in rows),
    )


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        group = row["document"].split("-")[0]
        groups[group].append(row)
        if group in {"historical", "development", "fresh", "independent"}:
            groups["primary"].append(row)
        groups["overall"].append(row)
    return {name: dict(selection=metrics(items, "final"), coverage=denominator(items))
            for name, items in groups.items()}


def execute(root, *, approved_teaching_gate=False):
    cfg = offline(draft=True, llm_model=MODEL)
    documents = cases()
    source_fingerprints = verified_inputs(documents)
    published = read(BASE/"LIVE_REASSESSMENT_RESULTS.json")
    gold_rows = {(r["document"],r["id"]): r for r in published["rows"]}
    results, all_rows = {}, {}
    for arm, (with_provenance, controls) in ARMS.items():
        rows, scripted, unavailable = [], [], []
        for tag, (pkg, labels) in documents.items():
            live = Result.model_validate(read(BASE/"live"/(tag+".json")))
            assert live.inventory.source_json == pkg.model_dump_json()
            provider = RecordedResponses(live.metrics["transactions"])
            result = analyze(pkg, cfg, provider, budget=Budget(output_tokens=LIMIT, repairs=int(tag not in PILOT)),
                             semantic_recovery=True, conditional_controls=controls)
            provenance = protection_provenance(pkg, result.inventory) if with_provenance else None
            rows.extend(rows_for(pkg, tag, labels, result, provenance, cfg))
            unavailable.extend(dict(document=tag, targets=ids) for ids in provider.unavailable)
            if tag.startswith("blind3-"):
                injected = analyze(pkg, cfg, Scripted(labels), semantic_recovery=True,
                                   conditional_controls=controls, budget=Budget(output_tokens=LIMIT, repairs=0))
                scripted.extend(rows_for(pkg, tag, labels, injected, None, cfg))
        baseline = all_rows.get("A_original")
        if baseline is None:
            for r in rows:
                archived = gold_rows[r["document"],r["id"]]
                assert r["expected"] == archived["expected"] and r["raw"] == archived["raw"]
                assert r["final"] == archived["final"], (r["document"], r["id"])
                assert (r["handoff"] is not None) == (archived["handoff"] is not None)
        else:
            assert [(r["document"], r["id"]) for r in rows] == [
                (r["document"], r["id"]) for r in baseline]
        results[arm] = dict(scores=summarize(rows), rows=rows, scripted=scripted,
                            controlled_recovered=[sum(r["handoff"] is not None and r["expected"] == "teach"
                                                     for r in scripted),
                                                   sum(r["expected"] == "teach" for r in scripted)],
                            harmful_changes=sum(a["final"] == a["expected"] != b["final"]
                                                for a,b in zip(baseline or rows, rows, strict=True)),
                            unavailable_archived_repairs=unavailable)
        all_rows[arm] = rows
    combined = all_rows["D_combined"]
    root.mkdir(parents=True, exist_ok=True)
    def emit(name, data):
        save(root/name, json.loads(json.dumps(data, default=lambda obj: obj.model_dump(mode="json"))))
    emit("OFFLINE_REPLAY_RESULTS.json", dict(fingerprints=source_fingerprints, arms=results,
                                             baseline_first_pass=published["provider_usage"]))
    totals = denominator(combined)
    delivered, labeled = totals["labeled_handoff"]
    retained, protected = totals["protected_retention"]
    emit("COVERAGE_DENOMINATOR_RECONCILIATION.json", dict(
        legacy_gate={"threshold": 0.95, "approved_replacement": approved_teaching_gate,
                     "coverage": totals["handoff_protected"]},
        approved_teaching_gate={
            "approved": approved_teaching_gate,
            "threshold": 0.95,
            "basis": "Verified handoff delivery of independently labeled teaching duties and essential context.",
            "coverage": [delivered, labeled],
            "passed": bool(approved_teaching_gate and labeled and 100 * delivered >= 95 * labeled),
            "protected_retention_passed": retained == protected,
            "mandatory_exclusions_passed": totals["mandatory_exclusions"] == 0,
        },
        totals=totals, protected_gaps=[r for r in combined if r["mandatory"] and not r["handoff"]],
        evidence=combined,
    ))
    for name, result in results.items():
        print(name, result["scores"]["overall"], result["controlled_recovered"], result["harmful_changes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--approved-teaching-gate", action="store_true",
                        help="Apply the revised reporting gate after explicit user approval.")
    args = parser.parse_args()
    execute(args.root, approved_teaching_gate=args.approved_teaching_gate)
