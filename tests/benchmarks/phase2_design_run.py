"""Offline evidence package for Phase 2 instructional design."""
import json
from pathlib import Path
import subprocess
import sys

from src.first_stage.source_obligations import QUANTITY_RE
from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.evidence_index import build
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from tests.test_phase2_5_semantic_and_benchmark import ENG_047_PATH, WH_082_PATH, _load
from tests.test_phase2_design import CONFIRMATION, HOLDOUT, FixedSelection, fixture, flatten, valid_items
from .phase0_run import offline
from .phase13b3_run import cases
from .phase13b4_replay import digest, verified_inputs
from .phase1_run import read, save


PHASE1 = Path("output/intelligent-training-engine/phase1_3b_4/run-01")
CAPTURES = PHASE1.parent.parent / "phase1_3b_3/run-01/live"
RUBRIC = Path(__file__).with_name("phase2_design_rubric_v1.json")


def teaching(result):
    return {row.evidence_id for row in result.evidence_coverage if row.disposition == "teaching"}


def evaluate(root):
    root.mkdir(parents=True, exist_ok=True)
    manifest = read(PHASE1/"SHA256.json")["files"]
    assert all(digest(PHASE1/name) == expected for name, expected in manifest.items())
    archived = { (row["document"], row["id"]): row
                 for row in read(PHASE1/"COVERAGE_DENOMINATOR_RECONCILIATION.json")["evidence"] }
    docs = cases()
    fingerprints = verified_inputs(docs)
    fpaths = [HOLDOUT, CONFIRMATION, RUBRIC, Path(__file__), Path("tests/test_phase2_design.py"),
              *sorted(Path("src/prompt_engine/training_intelligence").glob("design*.py"))]
    fingerprints["phase2"] = {p.as_posix(): digest(p) for p in fpaths}
    selected_count = protected = accounted = handoff_count = 0
    regressions, archive_cases, rewrites = [], [], []
    source_words = delivery_words = 0
    cfg = offline(draft=True, llm_model="gpt-5.6-luna")
    for name, (pkg, labels) in docs.items():
        selection = Result.model_validate(read(CAPTURES/(name+".json")))
        design = design_instruction(pkg, cfg, selection)
        selected = teaching(design)
        expected = {key for key, val in labels.items() if val == "teach"}
        originally_delivered = {key for key in labels if archived[name, key]["handoff"]}
        if originally_delivered != selected:
            regressions.append(dict(document=name, lost=sorted(originally_delivered-selected),
                                    added=sorted(selected-originally_delivered)))
        handoff_count += len(expected)
        selected_count += len(expected & selected)
        protected += sum(u.mandatory for u in selection.inventory.units)
        accounted += sum(u.protected for u in design.evidence_coverage)
        assert not any(u.disposition == "excluded" and u.protected for u in design.evidence_coverage)
        conflict = {d.id for d in selection.decisions if d.status == "conflict"}
        assert not conflict & selected
        for point in flatten(design).values():
            delivered = " ".join(point.lines)
            source_words += len(point.original.split())
            delivery_words += len(delivered.split())
            if delivered != point.original:
                rewrites.append(dict(document=name, requirement=point.requirement_id, source=point.original,
                                     teaching=point.lines))
        archive_cases.append(dict(document=name, source_digest=design.source_digest,
                                  labeled=[len(expected & selected), len(expected)],
                                  actual=len(selected), blocked=sorted(conflict)))

    holdouts, fault_results, audit = [], [], []
    packages = {}
    for document in [*read(HOLDOUT), *read(CONFIRMATION)]:
        pkg, cfg, selection, labels, expected_verbs = fixture(document)
        baseline = design_instruction(pkg, cfg, selection)
        result = design_instruction(pkg, cfg, selection, provider=lambda p, _: {"items": valid_items(p)})
        packages[document["document"]] = result.model_dump(mode="json")
        names = {objective.id[4:]: objective.verb for objective in result.objectives}
        point_by_id = flatten(result)
        expected = {key for key,val in labels.items() if val == "teach"}
        matches = {key: dict(expected=verb, observed=names.get(key)) for key, verb in expected_verbs.items() if verb}
        numeric = {key: point for key, point in point_by_id.items() if QUANTITY_RE.search(point.original)}
        numeric_ok = sum(tuple(m.group() for m in QUANTITY_RE.finditer(point.original))
                         == tuple(m.group() for m in QUANTITY_RE.finditer(" ".join(point.lines)))
                         for point in numeric.values())
        holdouts.append(dict(document=document["document"], expected_teaching=len(expected),
                             delivered=len(teaching(result) & expected),
                             objective_matches=sum(x["expected"]==x["observed"] for x in matches.values()),
                             objectives=matches, first_pass_complete=sum(r["complete"] for r in result.requests),
                             first_pass_requests=len(result.requests), verified_numeric=[numeric_ok, len(numeric)],
                             original_words=sum(len(p.original.split()) for p in point_by_id.values()),
                             instructional_words=sum(len(" ".join(p.lines).split()) for p in point_by_id.values()),
                             requests=result.requests))
        first = next(iter(point_by_id))
        faults = (
            ("wrong_quantity", "lines", ("Keep the temperature at 95 °C.",)),
            ("wrong_actor", "lines", ("The audit manager releases the platform.",)),
            ("wrong_condition", "lines", ("Do not open it even after clearance.",)),
            ("learner_question", "lines", ("What should you do?",)),
            ("unbound_evidence", "evidence_ids", ("foreign-id",)),
            ("unsupported_grouping", "join_previous", True),
            ("unsupported_strategy", "strategy", "form_walkthrough"),
            ("missing_row", None, None),
            ("scoped_correction", "lines", ("Use whichever procedure is convenient.",)),
        )
        for name, field, bad in faults:
            target = next(iter(numeric), first) if name == "wrong_quantity" else first
            if name == "wrong_quantity" and target in numeric:
                original = numeric[target].original
                match = QUANTITY_RE.search(original)
                bad = (original[:match.start()] + "99" + original[match.end():],)

            def faulty(payload, limit):
                rows = valid_items(payload)
                if payload["repair"]:
                    if name == "scoped_correction":
                        return {"items": [{"requirement_id": target, "lines": rows[0]["lines"]}]}
                    return {"items": []}
                for row in rows:
                    if row["requirement_id"] == target and field:
                        row[field] = bad
                if field is None:
                    rows = [row for row in rows if row["requirement_id"] != target]
                return {"items": rows}
            tested = design_instruction(pkg, cfg, selection, provider=faulty)
            corrected = flatten(tested) == flatten(baseline) and tested.objectives == baseline.objectives
            fault_results.append(dict(document=document["document"], fault=name, target=target,
                                      recovered=corrected, harmful_unrelated=sum(
                                          k != target and p != flatten(tested).get(k) for k,p in point_by_id.items())))
            audit.extend(dict(document=document["document"], fault=name, **c.model_dump(mode="json"))
                         for c in tested.corrections)

    samples = []
    for path in (ENG_047_PATH, WH_082_PATH):
        try:
            pkg = _load(path)
            local = offline()
            inv = build(pkg, local)
            labels = {unit.id: "reference" if unit.module == "annex" else "teach" for unit in inv.units if unit.eligible}
            selection = analyze(pkg, local, FixedSelection(labels), budget=Budget(repairs=0))
            handoff = build_handoff(pkg, local, selection)
            result = design_instruction(pkg, local, selection)
            samples.append(dict(sop_id=pkg.document_metadata.sop_id, approval=result.approval_status,
                                source_digest=result.source_digest, units=len(result.units),
                                selection_handoff=len(handoff.units), evidence=len(result.evidence_coverage),
                                status=result.status, provider="offline scripted selection"))
        except (ValueError, FileNotFoundError) as exc:
            samples.append(dict(path=str(path), status="unavailable_or_held", diagnostic=str(exc)))
    demo, local, _, demo_labels, _ = fixture(read(HOLDOUT)[0])
    purpose = demo.modules[0].requirements[0]
    purpose.group_label = "Purpose"
    purpose.statement = "This standard operating procedure outlines optical inspection of marked panels."
    demo_input = analyze(demo, local, FixedSelection(demo_labels), budget=Budget(repairs=0))
    demo_design = design_instruction(demo, local, demo_input)
    point = flatten(demo_design)[purpose.req_id]
    assert len(" ".join(point.lines).split()) < len(purpose.statement.split())
    summary_example = dict(source=purpose.statement, teaching=point.lines,
                           citation=point.citation.model_dump(mode="json"))
    save(root/"INSTRUCTIONAL_DESIGN_PACKAGE.json", next(iter(packages.values())))
    save(root/"CORRECTION_EVENT_LOG.json", audit)
    result = dict(fingerprints=fingerprints, head=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
                  rubric=read(RUBRIC), archive=dict(teaching_delivery=[selected_count, handoff_count],
                      protected_retention=[accounted, protected], changes=regressions, cases=archive_cases,
                      source_words=source_words, instructional_words=delivery_words, rewrites=rewrites),
                  holdouts=holdouts, holdout_packages=packages, repairs=fault_results, samples=samples,
                  safe_compression_example=summary_example,
                  provider_calls=0, human_review="not performed")
    save(root/"INSTRUCTIONAL_BENCHMARK_RESULTS.json", result)
    print("Teaching delivery", selected_count, handoff_count, "protected", accounted, protected, "changes", regressions)
    print("Holdout objectives", [(i["document"], i["objective_matches"], len(i["objectives"])) for i in holdouts])
    print("Controlled recovery", sum(r["recovered"] for r in fault_results), len(fault_results))
    print("Samples", samples)


if __name__ == "__main__":
    evaluate(Path(sys.argv[1]))
