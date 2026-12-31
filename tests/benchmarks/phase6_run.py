"""Reproducible Phase 6 shadow benchmark, blinded packet and guarded Luna preflight."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit

from src.assessment import shadow
from src.assessment.service import generate_assessment
from src.assessment.shadow_adviser import AssessmentProvider
from src.core.config import get_settings
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from src.shadow.master import BUILD_FILES, Inputs, Master, Request
from tests.benchmarks.phase6_cases import CASES, scenario
from tests.test_phase322_presentation import mock_settings, tool_reply, valid_arguments
from tests.test_phase4_master import approved, pdf_replay
from tests.test_phase6_assessment import FAULTS, damage


ROOT = Path("output/intelligent-training-engine/phase6/run-01")
MODEL = "gpt-5.6-luna"
LIMIT = 540
BUDGET = DesignBudget(requests=15, estimated_input=72000, max_output=8100, repair_requests=3,
                      output_per_call=LIMIT, items_per_call=2)
HOLDOUT = ("inclusive_limit", "ordered", "two_actions", "role", "range", "prohibition")
RUBRIC = ("Source fidelity", "Correct-answer accuracy", "Question clarity", "Learning objective alignment",
          "Scenario relevance", "Distractor plausibility", "Answer uniqueness", "Appropriate cognitive complexity",
          "Coverage and question diversity", "Overall assessment usefulness")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sources():
    files = {Path("src", path) for path in BUILD_FILES}
    files.update(Path("src/prompt_engine/training_intelligence").glob("*.py"))
    files.update(map(Path, (
        "src/assessment/shadow_adviser.py", "src/prompt_engine/training_intelligence/presentation_provider.py",
        "src/core/llm_options.py", "src/core/config.py", "src/core/schemas.py",
        "src/first_stage/source_obligations.py", "src/prompt_engine/eligibility.py",
        "src/prompt_engine/training_content.py",
        "tests/benchmarks/phase6_run.py", "tests/benchmarks/phase6_cases.py", "tests/test_phase6_assessment.py",
        "tests/test_phase322_presentation.py", "tests/test_phase4_master.py",
        "tests/benchmarks/phase12_cases.py",
    )))
    return {path.as_posix(): sha256(path.read_bytes()).hexdigest() for path in sorted(files)}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def deployment_fingerprint(config):
    url = urlsplit(config.llm_base_url or "")
    return shadow.fingerprint([config.llm_provider, config.llm_model, url.scheme, url.hostname, url.port, url.path])


def packets(output, dataset, labels):
    examples = output / "ASSESSMENT_EXAMPLES"
    packet = output / "ASSESSMENT_REVIEW_PACKET"
    key = {}
    cards = []
    for name, data in dataset.items():
        p = IntermediateJSONPackage.model_validate(data)
        plan = shadow.prepare(p, mock_settings(), count=len(labels[name]))
        baseline = generate_assessment(p, mock_settings(), count=len(labels[name]))
        draft = shadow.assemble_draft(plan, shadow.default_choices(plan))
        shadow.verify_draft(plan, draft)
        write(examples / (name + ".json"), {"source": data, "baseline": baseline, "enhanced": draft})
        submitted = {"baseline": baseline, "enhanced": draft}
        sides = list(submitted)
        Random("phase6/" + name).shuffle(sides)
        key[name] = dict(zip(("A", "B"), sides, strict=True))
        card = {"case": name, "source": [entry for module in data["modules"] for entry in module["requirements"]],
                "versions": {}}
        for code, side in key[name].items():
            result = submitted[side]
            card["versions"][code] = {
                "question_set": result["learner_quiz"]["items"], "reviewer_key": result["answer_key"]["items"],
                "objectives": [{k: row[k] for k in ("question_id", "objective", "requirement_id")} for row
                               in result["assessment_blueprint"]["items"]],
                "coverage": sorted({row["requirement_id"] for row in result["answer_key"]["items"]}),
            }
        cards.append(card)
    write(packet / "BLINDED_CASES.json", cards)
    write(output / "RESTRICTED_REVIEW_KEY" / "VERSION_KEY.json", key)
    write(packet / "SCORING_FORM.json", {
        "reviewer_name": None, "qualification": None, "date": None,
        "case_scores": {name: {option: {criterion: None for criterion in RUBRIC} for option in ("A", "B")}
                        for name in dataset},
        "critical_answer_or_source_errors": [], "ambiguity_findings": [], "comparative_findings": [],
        "status": "PENDING_QUALIFIED_REVIEW",
    })
    (packet / "README.md").write_text(
        "# Blinded assessment review\n\nReview the source and variants A and B in each case. Their ordering varies. "
        "Keep the separate version key sealed until scores are saved. Each case includes reviewer-only answers "
        "and rationales. Score each dimension from 1 (unacceptable) to 5 (excellent). Use N/A only for a dimension "
        "with no opportunity and explain why in the findings. Record all critical errors with a source citation.\n\n"
        + "\n".join(f"- {item}" for item in RUBRIC)
        + "\n\nAcceptance requires an overall mean of at least 4.0/5, zero critical answer or source/safety "
        "errors, no material increase in ambiguity, and a documented assessment quality improvement. "
        "Record reviewer qualifications and rationale before releasing the comparison key.\n",
        encoding="utf-8",
    )


def local_replay(output):
    from tests.test_training_content import ENG_047_PATH, WH_082_PATH, _load

    reports = {}
    for family, path in (("Engineering", ENG_047_PATH), ("Warehouse", WH_082_PATH)):
        row = reports[family] = {"available": path.is_file()}
        if not path.is_file():
            continue
        package = _load(path)
        row.update(source_sha256=digest(path), sop_id=package.document_metadata.sop_id,
                   approval=package.review_status.approval_status)
        try:
            baseline = generate_assessment(package, mock_settings(), count=16)
            row["baseline"] = {"questions": len(baseline["quiz_package"]["questions"]),
                               "status": baseline["validation_report"]["structural_status"]}
            prepared = shadow.prepare(package, mock_settings(), count=16)
            draft = shadow.assemble_draft(prepared, shadow.default_choices(prepared))
            shadow.verify_draft(prepared, draft)
            row.update(status="verified_offline_draft", count=draft["assessment_intelligence"]["question_count"],
                       formats=draft["assessment_intelligence"]["question_type_counts"])
            write(output / "ASSESSMENT_EXAMPLES" / "LOCAL_ONLY" / f"{family}.json",
                  {"baseline": baseline, "enhanced": draft})
        except shadow.AssessmentReviewRequired as exc:
            row.update(status="review_required", reason=str(exc), evidence=exc.evidence)
        except ValueError as exc:
            row.update(status="validation_blocked", reason=str(exc))
    write(output / "LOCAL_APPROVED_ASSESSMENT_REPLAY.json", reports)


def additional_cases(output):
    source = scenario("record", "role", "consultation", "ordered", "alarm_response", "exception")
    rows = sorted((row for module in source.modules for row in module.requirements),
                  key=lambda row: row.source.section)
    statements = (
        "A blue marker means the case is ready for review.",
        "Check the left tray and inspect the right tray for cracks.",
        "While inspecting the tray, record the display reading in the log.",
        "Operators may consult Guide A for further reading.",
        "Typesetting credits.",
        "Record the inspection result on the approval sheet.",
    )
    for row, text in zip(rows, statements, strict=True):
        row.statement = text
        row.group_label = row.source.section
        row.exceptions = []
    prepared = shadow.prepare(source, mock_settings(), count=6)
    result = shadow.assemble_draft(prepared, shadow.default_choices(prepared))
    shadow.verify_draft(prepared, result)
    excluded = result["assessment_intelligence"]["excluded"]
    assert len(excluded) == 2 and all(reason == "administrative_or_optional_reference" for reason in excluded.values())
    answers = {answer["evidence_quote"]: answer["correct_answers"][0] for answer in result["answer_key"]["items"]}
    assert set(answers) == set(statements) - {statements[3], statements[4]}
    assert all(value == rule for rule, value in answers.items())

    long_document = scenario(*(["record"] * 30))
    candidates = long_document.modules[6].requirements
    for row, number in zip(candidates, range(1, 31), strict=True):
        row.statement = f"Record the reading from indicator {number} on inspection sheet {number}."
        row.group_label = f"Indicator {number}"
    long_plan = shadow.prepare(long_document, mock_settings(), count=30)
    slots = list(long_plan[1])
    bound = []
    for start in range(0, len(slots), 5):
        subset = slots[start:start + 5]
        payload = shadow.decision_payload(long_plan, phase="assessment_questions", slots=subset)
        request = shadow.BoundRequest(payload)
        wire = json.dumps({"request_id": request.id, "decisions": {key: next(iter(value))
                           for key, value in request.options.items()}})
        response = request.decode(wire)
        assert response.complete and set(response.accepted) == set(subset)
        bound.append(response.accepted)
    draft = shadow.assemble_draft(long_plan, {slot: choice for batch in bound for slot, choice in batch.items()})
    shadow.verify_draft(long_plan, draft)
    assert len(draft["learner_quiz"]["items"]) == 30
    write(output / "ADDITIONAL_OFFLINE_CASES.json", {
        "source_scope": {"answer_checks": answers, "excluded": excluded},
        "multi_batch": {"questions": len(slots), "batches": len(bound), "unique_short_answers": 30},
    })


def freeze(output):
    collections = [tuple(key for key in CASES if key not in HOLDOUT), HOLDOUT]
    dataset, labels = {}, {}
    for cohort, keys in zip(("development", "holdout"), collections, strict=True):
        for index, start in enumerate(range(0, len(keys), 2), 1):
            group = keys[start:start + 2]
            name = f"{cohort}-{index:02}"
            p = scenario(*group)
            dataset[name] = p.model_dump(mode="json")
            labels[name] = {}
            for k, case in enumerate(group, 1):
                module, _, _, _, _, answer, strategy = CASES[case]
                labels[name][f"{module}-REQ-{k:03}"] = {
                    "family": case, "answer_fragment": answer, "preferred_strategy": strategy,
                    "citation": {"section": f"Section {k}", "page": 1}, "cohort": cohort,
                }
    write(output / "SYNTHETIC_EVIDENCE.json", dataset)
    write(output / "FROZEN_LABELS.json", labels)
    write(output / "SOURCE_FINGERPRINTS.json", sources())
    plan = {
        "model": MODEL, "dataset_sha256": digest(output / "SYNTHETIC_EVIDENCE.json"),
        "deployment_fingerprint": deployment_fingerprint(get_settings()),
        "labels_sha256": digest(output / "FROZEN_LABELS.json"),
        "source_manifest_sha256": digest(output / "SOURCE_FINGERPRINTS.json"),
        "initial_blueprint": len(dataset), "initial_question_selection": len(dataset),
        "initial_total": 2 * len(dataset), "pilot": 2,
        "budget": BUDGET.model_dump(mode="json"), "per_call_output": LIMIT,
        "reasoning_effort": "none", "temperature": "omitted", "retries": 0,
        "scope": "exact frozen synthetic cases only", "provider_behavior": "finite option selection",
    }
    write(output / "FROZEN_LIVE_PLAN.json", plan)
    return dataset, labels


def score(prepared, decisions, labels, draft=None):
    items = {i["question_id"]: i["requirement_id"] for i in prepared[0]["items"]}
    checks = []
    for slot, choice in decisions.items():
        rid = items[slot]
        e = prepared[2]["evidence"][rid]
        expected = labels[rid]
        answer = prepared[1][slot][choice].answer
        if draft is not None:
            key = next(q for q in draft["answer_key"]["items"] if q["question_id"] == slot)
            learner = next(q for q in draft["learner_quiz"]["items"] if q["question_id"] == slot)
            answer = key["correct_answers"][0]
            assert not learner["options"] or learner["options"].count(answer) == 1
            assert key["source"]["section"] == expected["citation"]["section"]
        preserved = expected["answer_fragment"] in answer or (
            # A complete extractive response also satisfies a labeled response or expression.
            expected["answer_fragment"] in e["wording"] and answer.startswith(e["wording"]))
        checks.append({"slot": slot, "requirement": rid, "answer_supported": preserved,
                       "preferred_strategy": choice == expected["preferred_strategy"],
                       "source_citation": all(e["citation"][key] == value
                                              for key, value in expected["citation"].items())})
    return checks


def evaluate(output, dataset, labels, provider):
    records = []
    for index, (name, data) in enumerate(dataset.items()):
        package = IntermediateJSONPackage.model_validate(data)
        prepared = shadow.prepare(package, mock_settings(), count=len(labels[name]))
        chosen = {}
        first_responses = {}
        for phase in ("assessment_blueprint", "assessment_questions"):
            payload = shadow.decision_payload(prepared, phase=phase, blueprint_choices=chosen or None)
            provider.tag = name
            provider.reserve = BUDGET.repair_requests - sum(row["phase"] == "repair" for row in provider.usage)
            first = provider(payload, LIMIT)
            first_responses[phase] = {"raw_arguments": first.raw_arguments, "accepted": first.accepted,
                                      "request_id": first.request_id, "findings": first.findings}
            write(output / "INITIAL_RESPONSES" / f"{name}.json", first_responses)
            if index == 0 and not first.complete:
                raise ValueError("Pilot returned incomplete or invalid assessment decisions")
            if phase == "assessment_blueprint":
                chosen, _ = shadow.recover_choices(prepared, first)
                if index == 0 and not all(row["answer_supported"] and row["source_citation"]
                                           for row in score(prepared, chosen, labels[name])):
                    raise ValueError("Pilot blueprint failed source validation")
        initial = first.accepted
        deterministic, _ = shadow.recover_choices(prepared, first)

        def repair(payload):
            if sum(row["phase"] == "repair" for row in provider.usage) >= BUDGET.repair_requests:
                return None
            return provider(payload, LIMIT)

        hybrid, events = shadow.recover_choices(prepared, first, repair=repair if index else None)
        result = shadow.assemble_draft(prepared, hybrid, events=events)
        shadow.verify_draft(prepared, result)
        assert all(hybrid[key] == value for key, value in initial.items())
        checked = score(prepared, hybrid, labels[name], result)
        if not all(row["answer_supported"] and row["source_citation"] for row in checked):
            raise ValueError("Final saved assessment answer or citation failed independent labels")
        write(output / "FINAL_DRAFTS" / f"{name}.json", result)
        records.append({
            "case": name, "raw_initial": first_responses, "validated": score(prepared, initial, labels[name]),
            "deterministic": score(prepared, deterministic, labels[name]), "hybrid": checked, "events": events,
        })
        write(output / "MATCHED_COMPARISON.json", records)
    return records


def mock_preflight(output, dataset, labels):
    sent = []

    def respond(request):
        body = json.loads(request.content)
        assert body["model"] == MODEL and body["max_completion_tokens"] == LIMIT
        assert body["reasoning_effort"] == "none" and "temperature" not in body
        assert body["tools"][0]["function"]["strict"] is True
        arguments = valid_arguments(body)
        payload = json.loads(body["messages"][1]["content"])
        assert "preferred_strategy" not in body["messages"][1]["content"]
        sent.append(payload)
        if len(sent) == 4:
            arguments["decisions"].pop("Q001")
        return tool_reply(request, json.dumps(arguments))

    provider = AssessmentProvider(mock_settings(), BUDGET, consent=True)
    with patch.object(provider.client.client._client, "_send_single_request", side_effect=respond):
        result = evaluate(output / "MOCK_PREFLIGHT", dataset, labels, provider)
    assert len(sent) == 13 and provider.client.client.max_retries == 0
    assert len([row for row in provider.usage if row["phase"] == "repair"]) == 1
    assert all(row["returned_model"] == MODEL for row in provider.usage)
    write(output / "MOCK_SDK_LEDGER.json", provider.usage)

    other = AssessmentProvider(mock_settings(), BUDGET, consent=True)

    def invalid(request):
        data = valid_arguments(json.loads(request.content))
        data["decisions"] = {}
        return tool_reply(request, json.dumps(data))

    with patch.object(other.client.client._client, "_send_single_request", side_effect=invalid):
        try:
            evaluate(output / "MOCK_PILOT_STOP", dataset, labels, other)
        except ValueError as exc:
            assert "Pilot" in str(exc)
        else:
            raise AssertionError("Incomplete pilot allowed")
    assert len(other.usage) == 1
    return result


def offline(output):
    dataset, labels = freeze(output)
    prior = read(output / "BASELINE_BEFORE_IMPLEMENTATION.json") if (output / "BASELINE_BEFORE_IMPLEMENTATION.json").exists() else None
    if prior:
        assert prior == generate_assessment(approved(), mock_settings(), count=4)
    packets(output, dataset, labels)
    local_replay(output)
    additional_cases(output)
    checks = []
    formats = Counter()
    for name, data in dataset.items():
        sample = IntermediateJSONPackage.model_validate(data)
        plan = shadow.prepare(sample, mock_settings(), count=len(labels[name]))
        default = shadow.default_choices(plan)
        final = shadow.assemble_draft(plan, default)
        checks.extend(score(plan, default, labels[name], final))
        formats.update(row["question_type"] for row in final["learner_quiz"]["items"])
    assert all(row["answer_supported"] and row["source_citation"] for row in checks)
    template = shadow.prepare(scenario("fixture_limit", "exception", "alarm_response"), mock_settings())
    choices = shadow.default_choices(template)
    good = shadow.assemble_draft(template, choices)
    faults = []
    for fault in FAULTS:
        damaged = damage(good, fault)
        try:
            shadow.verify_draft(template, damaged)
        except ValueError:
            restored = shadow.restore_draft(template, damaged, choices)
            events = restored["assessment_intelligence"]["events"]
            restored["assessment_intelligence"]["events"] = []
            assert restored == good and events
            faults.append({"fault": fault, "detected": True, "restored": True, "events": events,
                           "unrelated_changes": 0})
        else:
            raise AssertionError(f"Fault escaped verification: {fault}")
    write(output / "CONTROLLED_FAULT_RECOVERY_RESULTS.json", faults)
    write(output / "CORRECTION_EVENT_LOG.json", [dict(event, fault=row["fault"])
                                                for row in faults for event in row["events"]])
    with TemporaryDirectory(dir=output) as temp:
        master = Master(Path(temp))
        req = Request(version="1.2", outputs=("assessment",), assessment_scope="instructional_design")
        inputs = pdf_replay()
        first = master.run(req, inputs)
        second = master.run(req.model_copy(update={"reuse": first.id}), inputs)
        assert first.delivered == second.delivered == ("assessment",)
        assert second.usage.stage_attempts == 0
        write(output / "MASTER_SHADOW_REUSE.json", {
            "first": first.model_dump(mode="json"), "reused": second.model_dump(mode="json"),
        })
    result = mock_preflight(output, dataset, labels)
    write(output / "BENCHMARK_RESULTS.json", {
        "kind": "offline; independent development and holdout labels; scripted SDK transport",
        "cases": len(dataset), "labeled_questions": len(checks), "source_answers": checks,
        "formats": dict(formats), "restored_artifact_faults": len(faults),
        "mock_initial": 2 * len(dataset), "mock_initial_complete": sum(
            not response["findings"] for item in result for response in item["raw_initial"].values()),
        "mock_repairs": 1, "mock_pilot_stop": True, "fresh_provider_requests": 0,
    })
    write(output / "PROVIDER_USAGE_REPORT.json", dict(paid_requests=0, live_latency=None, live_tokens=None,
          mock_http_requests=13, additional_pilot_abort_mock_requests=1, pricing="unverified",
          mock_transport_ledger="MOCK_SDK_LEDGER.json"))
    write(output / "SHADOW_REQUEST.json", {"version": "1.2", "outputs": ["assessment"], "assessment_count": 2})
    write(output / "SHADOW_SOURCE.json", next(iter(dataset.values())))


def live(output, approved_hash):
    path = output / "FROZEN_LIVE_PLAN.json"
    if digest(path) != approved_hash:
        raise ValueError("Approved plan fingerprint mismatch")
    plan = read(path)
    if any(digest(output / filename) != plan[field] for filename, field in (
        ("SYNTHETIC_EVIDENCE.json", "dataset_sha256"), ("FROZEN_LABELS.json", "labels_sha256"),
        ("SOURCE_FINGERPRINTS.json", "source_manifest_sha256"),
    )) or read(output / "SOURCE_FINGERPRINTS.json") != sources():
        raise ValueError("Frozen evidence, labels or candidate fingerprint mismatch")
    configured = get_settings()
    if (configured.llm_model != MODEL or plan["model"] != MODEL or plan["budget"] != BUDGET.model_dump(mode="json")
            or plan["deployment_fingerprint"] != deployment_fingerprint(configured)):
        raise ValueError("Frozen provider identity or usage limits mismatch")
    provider = AssessmentProvider(configured, BUDGET, consent=True)
    execution = output / "LIVE_RUN_01"
    execution.mkdir(exist_ok=False)
    provider.ledger = execution / "HTTP_LEDGER.json"
    try:
        records = evaluate(execution, read(output / "SYNTHETIC_EVIDENCE.json"), read(output / "FROZEN_LABELS.json"),
                           provider)
        status = "completed"
    except Exception as exc:
        write(execution / "STATUS.json", {"status": "stopped", "exception": type(exc).__name__,
                                          "requests": len(provider.usage)})
        raise
    else:
        write(execution / "STATUS.json", {"status": status, "cases": len(records),
                                          "requests": len(provider.usage), "remaining": provider.remaining})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT)
    parser.add_argument("--authorized-plan-sha256")
    args = parser.parse_args()
    if args.authorized_plan_sha256:
        live(args.output, args.authorized_plan_sha256)
    else:
        offline(args.output)


if __name__ == "__main__":
    main()
