"""Reconcile preserved outputs offline. Never run over a sealed benchmark."""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

from tests.benchmarks.phase0_diagnostics import compare, digest, normalized, read
from tests.benchmarks.phase0_fixtures import SIZES
from tests.benchmarks.phase0_pdf import save
from tests.benchmarks.phase01_cases import (
    CLAIMS, CONTEXTS, DISTINCT, DOCUMENTATION, HOLDOUT, SEQUENCE,
    compare_pairs, contextual_examples, evaluate, exercise_rows, integrated_holdout,
)

STAGES = ("baseline", "after")


def paired(root):
    results = {}
    for name, module, cases in [
        ("SEQUENCE_VALIDATION", 4, SEQUENCE), ("UNSUPPORTED_CLAIM", 3, CLAIMS),
        ("DOCUMENTATION_COVERAGE", 7, DOCUMENTATION + [
            ("Record the date. Sign the register.", "Log the date and sign the register.", "Record the date.")
        ]), ("HOLDOUT", 3, HOLDOUT)
    ]:
        batch = [evaluate(*case, module) for case in cases]
        results[name] = batch
        for row in batch:
            row["matched"] = (not row["original"] and not any(row["accepted"].values())
                              and all(row["rejected"].values()))
        save(root / f"{name}_RESULTS.json", batch)
    integrated = integrated_holdout()
    save(root / "reports" / "integrated-holdout.json", integrated)
    rows = exercise_rows()
    save(root / "MIXED_TABLE_VALIDATION_RESULTS.json", rows)
    save(root / "CONTEXTUAL_TRIGGER_RESULTS.json", {word: contextual_examples(word) for word in CONTEXTS})
    save(root / "POSITIVE_EQUIVALENCE_RESULTS.json", {
        key: [dict(source=r["source"], candidate=r["positive"], findings=r["accepted"]) for r in batch]
        for key, batch in results.items()
    })
    return dict(matched=sum(row["matched"] for batch in results.values() for row in batch),
                tested=sum(map(len, results.values())), tables=sum(r["passed"] == r["expected"] for r in rows),
                table_cases=len(rows), integrated_holdout=integrated["checks"])


def words(text):
    # Independent reader for these fixtures only. Keep every number and condition in order.
    return re.findall(r"\b(?!the\b)[\w-]+", text.lower())


def contains(needle, haystack):
    return (" " + " ".join(words(needle)) + " ") in (" " + " ".join(words(haystack)) + " ")


def row_present(text, block):
    if text in block:
        return True
    fields = [pair.split(": ", 1) for pair in text.split("; ")]
    header, *rows = [r.strip("| ").split(" | ") for r in block.splitlines() if r.startswith("|")] or [[]]
    return (header[:-1] == [key for key, _ in fields]
            and any(row[:-1] == [value for _, value in fields] for row in rows))


def inspect_scale(root, name, stage, row):
    pkg = read(root / "generic-fixtures" / f"{name}.json")
    folder = root / stage / name
    eligible = read(folder / "eligible.json")
    data = read(folder / ("response.json" if row["status"] == "pass" else "rejected.json"))
    prompt = data["compiled_prompt_markdown"]
    blocks = {int(k): b for k, b in re.findall(r"^### Slide (\d+)\b(.*?)(?=^### Slide |\Z)", prompt, re.M | re.S)}
    training = data["training_content"]
    points = {p["teaching_point_id"]: p for p in training["teaching_points"]}
    slides = data["slide_plan"]["module_slides"]
    links = {rid: (p, s["slide_number"]) for s in slides for p in s["teaching_points"]
             for rid in p["source_requirement_ids"]}
    refs = {r["source_id"]: r for r in training["relocated_references"]}
    ledger = []
    for module in pkg["modules"]:
        for req in module["requirements"]:
            rid, text = req["req_id"], req["statement"]
            if rid not in eligible:
                continue
            if rid in refs:
                ref = refs[rid]
                rendered = data.get("supporting_references_markdown")
                ledger.append(dict(id=rid, source=req["source"], reference=ref, text=text,
                                   covered=ref["content"] == text and (not rendered or text in rendered),
                                   reference_artifact_checked=bool(rendered), clauses=[]))
                continue
            p, number = links[rid]
            assert p == points[p["teaching_point_id"]]
            body = blocks[number]
            learner = "\n".join(line for line in body.splitlines() if not any(
                token in line for token in ("**Footer Citation:", "**Source citation:", "**Exceptions:",
                                            "**Visual Guidance:", "**Verbatim Limits:", "**Layout:")))
            taught = " ".join(p["training_text"])
            citation = next((c for c in p["source_citations"]
                             if c.startswith(req["source"]["section"] + " | ")), None)
            cited = bool(citation and citation in body.replace("\\|", "|"))
            if req["presentation"] == "table":
                verified = text == taught and row_present(text, learner)
                units = text.split("; ")
            else:
                verified = contains(text, taught) and contains(text, learner)
                units = re.split(r"(?<=\.)\s+|\s+and\s+(?=sign |notify )", text)
            # A conjunct may only count if its full originating context survives, including the guard.
            clauses = [dict(key=f"{rid}/{n}", clause=unit, covered=verified and cited)
                       for n, unit in enumerate(units, 1)]
            ledger.append(dict(id=rid, source=req["source"], text=text, slide=number, citation=citation,
                               target=req["source"]["page"] >= 6, point=p["teaching_point_id"],
                               displayed=taught, clauses=clauses, covered=verified and cited,
                               protected=[(f["kind"], f["text"]) for f in p["protected_facts"]]))
    assert sorted(i["id"] for i in ledger) == sorted(eligible)
    groups = training["consolidated_groups"]
    lost = {r["id"] for r in ledger if not r["covered"]}
    bad = [g for g in groups if lost.intersection(g["source_requirement_ids"])]
    clauses = [c for r in ledger for c in r["clauses"]]
    targets = [r for r in ledger if r.get("target")]
    v = row["validation"]
    codes = Counter(f["code"] for f in v["findings"])
    bad_pairs = sum(len(g["source_requirement_ids"]) - 1 for g in groups)
    acknowledged = ("SLIDE_PROTECTED_FACT_MISSING", "SLIDE_PROPOSITION_VIOLATION")
    false_alarms = sum(1 for f in v["findings"] if f["code"] in acknowledged
                       and f["message"].startswith(("PARAMETER_COMPONENT_MISMATCH", "Missing escalation trigger: 'Hold'"))
                       and all(r["covered"] for r in ledger if r.get("point") == f["target_id"].split("/")[-1]))
    return dict(status=row["status"], eligible=len(eligible), accounted=len(ledger)-len(lost),
                missing=sorted(lost), clauses=len(clauses), clauses_supported=sum(c["covered"] for c in clauses),
                targeted=len(targets), targets_supported=sum(r["covered"] for r in targets),
                protected_checked=v["protected_facts_checked"], protected_passed=v["protected_facts_passed"],
                teaching_points=len(points), groups=len(groups), incorrect_groups=len(bad),
                largest_group=max((len(g["source_requirement_ids"]) for g in groups), default=0),
                candidates_tested=row["consolidation_checks"], accepted_pairs=bad_pairs,
                rejected_pairs=row["consolidation_checks"]-bad_pairs, findings=dict(codes),
                false_positive_findings=false_alarms, total_findings=len(v["findings"]),
                slides=row["slides"], characters=row["characters"], pipeline_seconds=row["timing"]["pipeline"],
                preparation_seconds=row["timing"]["prepare_training_content"], peak_python_bytes=row["peak_python_bytes"]), ledger


def index_reference(root):
    """Compare every pair, without short-circuiting on consumed points."""
    from itertools import combinations
    from time import perf_counter
    import tracemalloc

    from src.prompt_engine.training_content import (
        TeachingPoint, _candidate_pairs, _should_consolidate_conservatively,
    )

    results = {}
    for pages in SIZES:
        name = f"scale-{pages}"
        data = read(root / "after" / name / "response.json")["training_content"]
        # The scale corpus contains no genuinely equivalent pairs. A separate
        # mixed corpus exercises recall of three true positives and one merge.
        assert not data["consolidated_groups"]
        points = [TeachingPoint.model_validate(p) for p in data["teaching_points"]]
        results[name] = row = {}
        for approach in ("exhaustive", "indexed"):
            tracemalloc.start()
            start = perf_counter()
            buckets = ([range(len(points))] if approach == "exhaustive"
                       else _candidate_pairs(points).values())
            count = 0
            authorized = []
            for bucket in buckets:
                for i, j in combinations(bucket, 2):
                    count += 1
                    if _should_consolidate_conservatively(points[i], points[j])[0]:
                        authorized.append((i, j))
            elapsed = perf_counter() - start
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            row[approach] = dict(seconds=elapsed, points=len(points), pairs=count, matches=authorized,
                                 peak_python_bytes=peak)
        assert row["exhaustive"]["matches"] == row["indexed"]["matches"]
    return results


def pdf_results(root, artifacts):
    profiles = [read(root / "performance" / f"{stage}-pdf.json") for stage in STAGES]
    output = {}
    for name in profiles[0]:
        measurements = []
        for profile in profiles:
            row = profile[name]
            def aggregate(key, prefix):
                return sum(v for page in row[key].values() for k, v in page.items() if k.startswith(prefix))
            measurements.append(dict(status=row["status"], pages=row.get("pages"), seconds=row.get("seconds"),
                                     grounding=row.get("offline_grounding"), calls=aggregate("calls", "find_tables"),
                                     detection_seconds=aggregate("inclusive_seconds", "find_tables"),
                                     dictionaries=aggregate("calls", "get_text.dict")))
        files = {k: v for k, v in artifacts.items() if k.startswith(name + "/")
                 and (k.endswith(("parsed.json", "visuals.json", "inventory.json", "grounding.json"))
                      or "/original/" in k)}
        output[name] = dict(zip(STAGES, measurements), equal=files,
                            same_pdf=profiles[0][name]["sha256"] == profiles[1][name]["sha256"])
    return output

def explain(root, comparisons):
    """Keep source-backed change records even for metadata-only deltas."""
    changes = {}
    for path in comparisons["differences"]:
        parts = path.split("/")
        if parts[-1] not in ("response.json", "static.json") or parts[0].startswith("scale-"):
            continue
        a, b = [normalized(root / stage / path, root, stage) for stage in STAGES]
        assert a["intermediate_package"] == b["intermediate_package"]
        src = {r["req_id"]: r for m in a["intermediate_package"]["modules"] for r in m["requirements"]}
        def by_id(response, field, ids):
            return {rid: p for p in response["training_content"][field] for rid in ids(p)}
        records = {}
        for field, ids in [("teaching_points", lambda p: p["source_requirement_ids"]),
                           ("requirements_understanding", lambda u: [u["req_id"]])]:
            first, last = [by_id(r, field, ids) for r in (a, b)]
            for rid in sorted(first.keys() | last.keys()):
                previous, current = first.get(rid, {}), last.get(rid, {})
                delta = {k: [previous.get(k), current.get(k)] for k in sorted(previous.keys() | current.keys())
                         if previous.get(k) != current.get(k)}
                if delta:
                    records.setdefault(rid, dict(requirement=src[rid]))[field] = delta
        changes[path] = dict(records=records, prompt_equal=a["compiled_prompt_markdown"] == b["compiled_prompt_markdown"],
                             branding_equal=a["branding"] == b["branding"],
                             reference_equal=a["supporting_references_markdown"] == b["supporting_references_markdown"],
                             slides=[a["total_slides"], b["total_slides"]])
    save(root / "comparisons/source_deltas.json", changes)
    return {k: dict(changed_requirements=len(v["records"]), **{a: b for a, b in v.items() if a != "records"})
            for k, v in changes.items()}


def verify_prior(root):
    manifest = read(root / "PROTECTED_FILES_MANIFEST.json")
    files = manifest["sha256"]
    changed = [f for f, h in files.items() if not Path(f).is_file() or digest(Path(f)) != h]
    prefix = "output/intelligent-training-engine/phase0/run-7693d16-01/"
    old = Path(prefix) / "after"
    verified = {}
    if old.is_dir():
        for path in (root / "baseline").rglob("prompt.md"):
            relative = path.relative_to(root / "baseline")
            prior = old / relative
            verified[relative.as_posix()] = prior.is_file() and digest(prior) == digest(path)
    return dict(files_checked=len(files), changed=changed, phase0_count=sum(f.startswith(prefix) for f in files),
                phase0_changed=[f for f in changed if f.startswith(prefix)], prior_prompt_byte_equality=verified)


def evaluate_run(root):
    datasets = {s: read(root / s / "synthetic.json") for s in STAGES}
    comparison = compare(root)
    comparison["sample_and_metadata_changes"] = explain(root, comparison)
    comparison["prior_files"] = verify_prior(root)
    save(root / "BACKWARD_COMPATIBILITY_REPORT.json", comparison)
    pdf = pdf_results(root, comparison["artifacts"])
    ledger, metrics = {}, {}
    for pages in SIZES:
        name = f"scale-{pages}"
        ledger[name], metrics[name] = {}, {}
        assert datasets["baseline"][name]["sha256"] == datasets["after"][name]["sha256"]
        for stage in STAGES:
            metrics[name][stage], ledger[name][stage] = inspect_scale(root, name, stage, datasets[stage][name])
    save(root / "LARGE_DOCUMENT_BEFORE_AFTER.json", metrics)
    save(root / "CLAUSE_LEVEL_COVERAGE.json", ledger)
    for name in metrics:
        verified = metrics[name]["after"]
        assert verified["accounted"] == verified["eligible"] and not verified["total_findings"]
        assert verified["clauses_supported"] == verified["clauses"]
        assert verified["protected_passed"] == verified["protected_checked"]
        assert verified["incorrect_groups"] == 0
    assert all(r["same_pdf"] and all(r["equal"].values()) for r in pdf.values())
    save(root / "CONSOLIDATION_INTEGRITY_RESULTS.json", dict(exhaustive_check=compare_pairs(), distinctions=DISTINCT,
         scale={name: {stage: {k: data[k] for k in ("largest_group", "groups", "incorrect_groups",
                "targets_supported", "targeted", "missing")} for stage, data in measures.items()}
                for name, measures in metrics.items()}))
    save(root / "PERFORMANCE_COMPARISON.json", dict(
        pdf=pdf, reference=index_reference(root), structured={name: {stage: {k: data[k] for k in (
            "preparation_seconds", "pipeline_seconds", "peak_python_bytes", "teaching_points",
            "groups", "candidates_tested", "accepted_pairs", "rejected_pairs")}
            for stage, data in measures.items()} for name, measures in metrics.items()}))
    generic = {name: {s: {k: ds[name][k] for k in ("status", "sha256", "eligible", "slides", "validation")}
                      for s, ds in datasets.items()}
               for name in datasets["after"] if not name.startswith("scale")}
    save(root / "GENERIC_VALIDATION_RESULTS.json", dict(
        fixtures=generic, components={stage: read(root / stage / "neutral.json") for stage in STAGES}))
    mutations = {stage: read(root / stage / "mutations.json") for stage in STAGES}
    station = mutations["after"][-1]
    mutations["station_preservation"] = dict(
        verified=station["actual"] == "accept" and station["reason"] == [] and station["groups"] == [],
        test="tests/test_phase01.py::test_all_targets_survive",
        note="The unchanged runner only credits rejection. A valid intact result is independently checked.")
    save(root / "NEGATIVE_MUTATION_RESULTS.json", mutations)
    summary = dict(paired=paired(root), raw_rejections={s: sum(r["detection"] == "detected" for r in mutations[s])
                   for s in STAGES}, station=mutations["station_preservation"],
                   synthetic_pass={s: sum(r["status"] == "pass" for r in ds.values()) for s, ds in datasets.items()},
                   samples={s: {name: {mode: [r["status"], r["slides"]] for mode, r in data["prompts"].items()}
                                for name, data in read(root / s / "samples.json").items()} for s in STAGES})
    save(root / "SEMANTIC_VALIDATION_BEFORE_AFTER.json", summary)
    print(summary)


def seal(root):
    files = {p.relative_to(root).as_posix(): digest(p) for p in sorted(root.rglob("*")) if p.is_file()}
    save(root / "SHA256.json", files)


if __name__ == "__main__":
    destination = Path(sys.argv[1])
    manifest = destination / "SHA256.json"
    if manifest.exists():
        raise SystemExit("This run is sealed. Choose a fresh run directory.")
    if sys.argv[2:] == ["seal"]:
        seal(destination)
    else:
        evaluate_run(destination)
