"""Local Phase 1 evaluation. The default execution path contains no model client."""
import argparse
import json
import tracemalloc
from pathlib import Path

from src.api import main
from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage
from src.first_stage.pdf_inventory import extract_pdf_inventory
from src.prompt_engine.training_intelligence.orchestrator import analyze, Budget
from src.validation.source_grounding_gate import validate_source_grounding
from tests.benchmarks.phase0_diagnostics import digest, normalized
from tests.benchmarks.phase0_fixtures import NEUTRAL
from tests.benchmarks.phase0_pdf import save
from tests.benchmarks.phase0_run import offline, SOURCES
from tests.benchmarks.phase01_cases import contextual_examples, CONTEXTS, exercise_rows, integrated_holdout
from tests.benchmarks.phase1_cases import CASES, package
from tests.benchmarks.phase1_control import controlled, mutate, CASES as MUTATIONS

PRIOR = Path("output/intelligent-training-engine/phase0_1/run-01")
VIEWS = {"TEACH_DIRECTLY": "teach", "TEACH_CONCISELY": "teach", "SUPPORTING_REFERENCE": "reference",
         "EXCLUDE_NON_INSTRUCTIONAL": "exclude", "REVIEW_REQUIRED": "review"}


def read(path):
    return json.loads(path.read_text("utf8"))


def evaluate(folder, pkg, settings, grounding=None):
    folder.mkdir(parents=True, exist_ok=False)
    result = analyze(pkg, settings, controlled, grounding=grounding)
    data = result.model_dump(mode="json")
    save(folder / "result.json", data)
    units = {u.id: u for u in result.inventory.units if u.eligible}
    assert set(units) == {d.id for d in result.decisions}
    assert set(result.inventory.eligible_ids) <= {d.parent for d in result.decisions}
    assert all(units[d.id].facts == () or tuple(f[0] for f in units[d.id].facts) == d.protected
               for d in result.decisions)
    assert pkg.model_dump_json() == result.inventory.source_json
    return result


def labels(name, data):
    rows = []
    for d in data["decisions"]:
        expected = CASES[name][int(d["parent"].split("-")[-1])-1][1]
        proposed = d["proposed"]
        rows.append(dict(id=d["id"], expected=expected, final=VIEWS[d["final"]],
                         proposed=VIEWS[proposed["disposition"]] if proposed else "missing",
                         mandatory=d["mandatory"], findings=d["findings"]))
    return rows


def quality(cases):
    rows = [r for case in cases.values() for r in case]
    def ratio(a, b):
        return a / b if b else None
    def score(actual):
        tp = sum(r[actual] == r["expected"] == "teach" for r in rows)
        return dict(correct=sum(r[actual] == r["expected"] for r in rows),
                    accuracy=ratio(sum(r[actual] == r["expected"] for r in rows), len(rows)),
                    precision=ratio(tp, sum(r[actual] == "teach" for r in rows)),
                    recall=ratio(tp, sum(r["expected"] == "teach" for r in rows)),
                    correct_teach=tp, correct_reference=sum(r[actual] == r["expected"] == "reference" for r in rows),
                    correct_exclusion=sum(r[actual] == r["expected"] == "exclude" for r in rows),
                    incorrect_exclusions=sum(r[actual] == "exclude" != r["expected"] for r in rows),
                    incorrect_teach=sum(r[actual] == "teach" != r["expected"] for r in rows),
                    review=sum(r[actual] == "review" for r in rows),
                    missing_mandatory=sum(r["mandatory"] and r[actual] not in {"teach", "review"} for r in rows))
    return dict(n=len(rows), proposed=score("proposed"), final=score("final"),
                all_teach_correct=sum(r["expected"] == "teach" for r in rows), cases=cases)


def benchmark(root):
    assert json.loads(json.dumps(CASES)) == read(root/"baseline/labels.json")
    settings = offline(draft=True)
    measured, scale, scored = {}, {}, {}
    baseline = read(PRIOR/"after/synthetic.json")
    for name, row in baseline.items():
        path = PRIOR/"generic-fixtures"/(name+".json")
        assert digest(path) == row["sha256"]
        pkg = IntermediateJSONPackage.model_validate_json(path.read_bytes())
        # Real unchanged static gates run independently of shadow mode.
        production = main.run_deterministic_prompt_stages(pkg, settings)
        assert production.traceability_passed and production.content_validation_report.passed
        assert production.compiled_prompt_markdown.encode() == (PRIOR/"after"/name/"prompt.md").read_bytes()
        tracemalloc.start()
        r = evaluate(root/"controlled"/name, pkg, settings)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        info = dict(r.metrics, sha256=row["sha256"], peak_bytes=peak, unchanged_prompt=True)
        assert info["eligible"] == row["eligible"]
        assert info["analyzed"] == info["units"]
        measured[name] = info
        if name.startswith("scale-"):
            targets = {req.req_id: req.statement for m in pkg.modules for req in m.requirements if req.source.page >= 6}
            preserved = {u.parent: u.original for u in r.inventory.units if u.parent in targets}
            assert targets == preserved
            assert info["mandatory_selected"] == info["mandatory"]
            scale[name] = dict(info, station_duties=len(targets), phase01=read(
                PRIOR/"LARGE_DOCUMENT_BEFORE_AFTER.json")[name]["after"])
    save(root/"LARGE_DOCUMENT_BENCHMARK.json", scale)
    for name, source in SOURCES.items():
        pkg = IntermediateJSONPackage.model_validate_json(source.read_bytes())
        measured[name] = evaluate(root/"controlled"/name, pkg, offline()).metrics
    for name in CASES:
        result = evaluate(root/"controlled"/"labelled"/name, package(name), settings)
        measured[name] = result.metrics
        scored[name] = labels(name, result.model_dump(mode="json"))
    for name, text in NEUTRAL.items():
        from src.prompt_engine.semantic_propositions import extract_propositions
        req = package("scope").modules[0].requirements[0].model_copy(update={"statement": text})
        save(root/f"component-{name}.json", [p.model_dump(mode="json") for p in extract_propositions(req,"procedures")])
    save(root/"GENERIC_DOCUMENT_RESULTS.json", dict(documents=measured, controlled=quality(scored),
         components=list(NEUTRAL), tables=exercise_rows(), context={w:contextual_examples(w) for w in CONTEXTS}))
    save(root/"INDEPENDENT_HOLDOUT_RESULTS.json", dict(controlled=quality({"holdout":scored["holdout"]}),
         prior=integrated_holdout()["checks"]))
    mutations = []
    for i, (name, case) in enumerate(MUTATIONS):
        bad = analyze(package(case), settings, mutate(i), budget=Budget(repairs=0))
        def recover(data, limit):
            return controlled(data, limit) if data["repair"] else mutate(i)(data, limit)
        repaired = analyze(package(case), settings, recover)
        assert any(d.status != "verified" for d in bad.decisions)
        mutations.append(dict(case=name, rejected=bad.findings, after_repair=repaired.findings,
                              repairs=repaired.metrics["repairs"], final=repaired.metrics["dispositions"]))
    from tests.test_phase01 import test_all_targets_survive
    test_all_targets_survive()
    save(root/"NEGATIVE_MUTATION_RESULTS.json", dict(controlled=mutations, station_preserved=True,
         historical=read(root/"after/mutations.json")))


def compatibility(root):
    path = root/"after/api.json"
    path.write_text(json.dumps(main.app.openapi(), sort_keys=True), encoding="utf8")
    checks = {"api": digest(path) == digest(root/"baseline/api.json")}
    for name in SOURCES:
        for p in (root/"after"/name).rglob("*"):
            if not p.is_file() or p.suffix == ".pptx":
                continue
            rel = p.relative_to(root/"after")
            checks[str(rel)] = normalized(p, root, "after") == normalized(PRIOR/"after"/rel, PRIOR, "after")
    save(root/"BACKWARD_COMPATIBILITY_REPORT.json", checks)
    print("Differences", [k for k,v in checks.items() if not v])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--draft-review", action="store_true")
    parser.add_argument("--consent-pdf-classification", action="store_true")
    args = parser.parse_args()
    if args.source:
        config = Settings().model_copy(update={"allow_unapproved_draft_review": args.draft_review})
        report = None
        if args.source.suffix.lower() == ".pdf":
            if not args.consent_pdf_classification:
                parser.error("Existing PDF classification requires explicit external processing consent")
            doc = main.ingest_sop_pdf(args.source, config)
            pkg = extract_pdf_inventory(doc, config)
            report = validate_source_grounding(doc, pkg, verify_claims=True, verify_sequence=True)
        else:
            raw = read(args.source)
            pkg = IntermediateJSONPackage.model_validate(raw.get("intermediate_package", raw))
        evaluate(args.output, pkg, config, report)
    else:
        import shutil
        from tests.benchmarks.phase0_run import samples
        from tests.benchmarks.phase0_mutations import mutations
        if args.output.exists():
            parser.error("Choose a new directory. Existing captures are immutable.")
        args.output.mkdir(parents=True)
        (args.output/"baseline").mkdir()
        (args.output/"after").mkdir()
        frozen = Path(__file__).with_name("phase1_cases.py")
        save(args.output/"baseline/labels.json", CASES)
        save(args.output/"baseline/fixture_hash.json", {"sha256": digest(frozen)})
        (args.output/"baseline/api.json").write_text(json.dumps(main.app.openapi(), sort_keys=True), encoding="utf8")
        for folder in (PRIOR/"after").glob("SOP*"):
            out = args.output/"after"/folder.name
            out.mkdir()
            for name in ("parsed.json", "inventory.json"):
                shutil.copyfile(folder/name, out/name)
        samples(args.output,"after")
        save(args.output/"after/mutations.json", mutations(args.output/"after"))
        compatibility(args.output)
        benchmark(args.output)
