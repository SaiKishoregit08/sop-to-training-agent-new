"""Freeze and assess the Phase 3.2.2 request-bound presentation candidate."""
import argparse
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
from importlib.metadata import version
import json
from math import ceil
from pathlib import Path
from statistics import median
from unittest.mock import patch

import httpx

from src.core.config import get_settings
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from src.prompt_engine.training_intelligence.presentation import (
    _handoff, _layouts, _whole_catalog, compile_presentation, plan_presentation,
)
from src.prompt_engine.training_intelligence.presentation_provider import PresentationProvider
from src.prompt_engine.training_intelligence.presentation_wire import BoundRequest, PROTOCOL
from tests.test_phase321_presentation import long_fixture
from tests.test_phase322_presentation import diagnostic_document, mock_settings, tool_reply, valid_arguments
from .phase321_run import (
    BASE, Result, archive_cases, code_fingerprints, design_instruction,
    digest, group_scores, lesson_cases, local_cases, metric_row, offline, read, review_packet,
    save, synthetic_snapshot,
)


BASELINE = BASE / "phase3_2_1/run-01"
PILOT = 3
OUTPUT_PER_CALL = 600
INPUT_CEILING = 240_000
BATCH = 8


def cases_and_labels():
    cases = list(lesson_cases())
    original = {name: dict(teaching=labels, grouping=frozen) for name, _, labels, frozen, _ in cases}
    assert read(BASELINE / "SYNTHETIC_EVALUATION_DATASET.json") == synthetic_snapshot(cases)
    assert read(BASELINE / "FROZEN_EVALUATION_LABELS.json") == original
    diagnostic = diagnostic_document()
    args, labels = long_fixture(diagnostic)
    grouping = {name: diagnostic[name] for name in ("required_pairs", "allowed_pairs", "isolated")}
    return [(diagnostic["id"], args, labels, grouping, "contract_pilot"), *cases]


def inventory(cases):
    rows = {}
    for name, args, _, _, cohort in cases:
        pkg, cfg, _, design = args
        options, _, _ = _whole_catalog(pkg, cfg, design, _handoff(*args, None), PROTOCOL)
        counts = {key: sum(len(choices) > 1 for choices in _layouts(slides, PROTOCOL).values())
                  for key, slides in options.items()}
        assert len({ceil(n / BATCH) for n in counts.values()}) == 1
        topic_calls = ceil(next(iter(counts.values())) / BATCH)
        rows[name] = dict(cohort=cohort, global_calls=int(len(options) > 1), layout_calls=topic_calls,
                          blueprint_options={key: len(slides) for key, slides in options.items()},
                          layout_choices=counts, items_per_call=BATCH,
                          repairs=int(cohort in {"contract_pilot", "long", "blind"}))
    pilot = next(iter(rows.values()))
    assert pilot["global_calls"] == 1 and pilot["layout_calls"] == PILOT - 1
    return rows


def fingerprint():
    paths = [Path(__file__), Path("tests/test_phase322_presentation.py"),
             Path("tests/benchmarks/phase321_run.py"), Path("tests/benchmarks/phase32_run.py")]
    return {**code_fingerprints(), **{str(p.relative_to(Path.cwd()) if p.is_absolute() else p):
                                     digest(p) for p in paths}}


def budget_for(row):
    calls = row["global_calls"] + row["layout_calls"] + row["repairs"]
    return DesignBudget(requests=calls, estimated_input=INPUT_CEILING, max_output=calls*OUTPUT_PER_CALL,
                        output_per_call=OUTPUT_PER_CALL, repair_requests=row["repairs"], items_per_call=BATCH)


def mock_http(request):
    body = json.loads(request.content)
    assert body["model"] == "gpt-5.6-luna" and body["reasoning_effort"] == "none"
    assert body["max_completion_tokens"] == OUTPUT_PER_CALL and "temperature" not in body
    assert len(body["tools"]) == 1 and body["tools"][0]["function"]["strict"] is True
    task = json.loads(body["messages"][1]["content"])
    response = valid_arguments(body)
    assert response["request_id"] == task["request_id"]
    assert set(response["decisions"]) == set(task["required_scopes"]) == set(task["blocks"])
    assert all(token in task["allowed_decisions"][scope] for scope, token in response["decisions"].items())
    return tool_reply(request, json.dumps(response))


class Evaluation:
    def __init__(self, meter, pilot=0):
        self.meter = meter
        self.pilot = pilot
        self.stop = None
        self.raw = []
        self.replay = {}

    def send(self, payload, limit):
        if self.stop:
            raise PermissionError(self.stop)
        before = len(self.meter.usage)
        if before < self.pilot and payload["repair"]:
            self.stop = "Pilot repair is unauthorized"
            raise PermissionError(self.stop)
        request = BoundRequest(payload)
        row = dict(scope=list(payload["blocks"]), request_id=request.id, route=payload["lesson"]["phase"],
                   repair=bool(payload["repair"]), authorized_options=request.options)
        self.raw.append(row)
        try:
            response = self.meter(payload, limit)
            row.update(asdict(response))
            if not payload["repair"]:
                self.replay[request.id] = response
            if before < self.pilot and not response.complete:
                self.stop = "Pilot response incomplete or invalid"
            return response
        except Exception as exc:
            row["error"] = type(exc).__name__
            last = self.meter.usage[-1] if len(self.meter.usage) > before else None
            if not last:
                self.stop = "Transport budget denied or provider stopped before dispatch"
            elif last.get("status") == 200 and last.get("returned_model") != "gpt-5.6-luna":
                self.stop = "Provider returned a different or missing model identity"
            elif last.get("status") != 200:
                self.stop = f"Transport failed or returned HTTP {last.get('status')}"
            elif before < self.pilot:
                self.stop = "Pilot response could not be decoded"
            raise

    def initial_only(self, payload, _limit):
        assert not payload["repair"]
        request = BoundRequest(payload)
        return self.replay.get(request.id, request.failure("tool_response"))


def run_synthetic(root, cases, rows, meter, *, fresh):
    results, packet, repairs = [], [], []
    for name, args, labels, grouping, cohort in cases:
        meter.tag = name
        before_http = len(meter.usage)
        run = Evaluation(meter, PILOT if fresh else 0)
        budget = budget_for(rows[name])
        plan = plan_presentation(*args, version=PROTOCOL, provider=run.send, budget=budget)
        local = plan_presentation(*args, version=PROTOCOL, provider=run.initial_only,
                                  budget=budget.model_copy(update={"repair_requests": 0}))
        prev = plan_presentation(*args, version="1.3")
        prompt = compile_presentation(*args, plan)
        baseline = compile_presentation(*args, prev)
        fallback = compile_presentation(*args, local)
        folder = root / ("live" if fresh else "cases") / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "PHASE_3_2_1.md").write_text(baseline, encoding="utf-8")
        (folder / "PHASE_3_2_2.md").write_text(prompt, encoding="utf-8")
        (folder / "DETERMINISTIC_ONLY.md").write_text(fallback, encoding="utf-8")
        pre_correction = [row["validation"] for row in plan.requests if "validation" in row]
        valid_choices = {scope: opt for row in pre_correction for scope, opt in row["accepted"].items()}
        repaired = {event["block"] for event in plan.corrections if event["mechanism"] == "targeted_ai"}
        assert not repaired & valid_choices.keys()
        calls = meter.usage[before_http:]
        attempted = sum(row["phase"] != "repair" for row in calls)
        planned = rows[name]["global_calls"] + rows[name]["layout_calls"]
        if not run.stop:
            assert attempted == planned
        evidence = dict(raw=run.raw, pre_correction=pre_correction, deterministic=local.model_dump(mode="json"),
                        hybrid=plan.model_dump(mode="json"), stop=run.stop)
        save(folder / "MATCHED_ARMS.json", evidence)
        result = metric_row(name, args, labels, grouping, cohort, prev, plan, prompt)
        result.update(route_first_pass=[sum(row.get("structured_valid", False) for row in calls
                                            if row["phase"] != "repair"), planned],
                      actual_initial=attempted, same_as_deterministic=prompt == fallback,
                      same_as_previous=prompt == baseline,
                      local_single_options=len(plan.slides) - rows[name]["layout_choices"][plan.blueprint.option_id]
                      + int(not rows[name]["global_calls"]),
                      deterministic_grouping=group_scores(prev, local, grouping), stop=run.stop)
        results.append(result)
        repairs.extend(dict(document=name, **event) for event in plan.corrections)
        if cohort in {"contract_pilot", "long", "blind"}:
            old = BASELINE / "cases" / name / "D_PHASE_3_2.md"
            if not old.exists():
                old = folder / "PHASE_3_2_1.md"
            comparison = old.read_text(encoding="utf-8")
            packet.append((name, args, dict(earlier=comparison, phase321=baseline, phase322=prompt)))
        if run.stop:
            return results, packet, repairs, run.stop
    return results, packet, repairs, None


def preserved_local(root):
    for name, args, labels, grouping, cohort in local_cases(BASELINE):
        before = plan_presentation(*args, version="1.3")
        plan = plan_presentation(*args, version=PROTOCOL)
        prompt = compile_presentation(*args, plan)
        old = BASELINE / "cases" / name
        assert prompt == (old / "E_PHASE_3_2_1.md").read_text(encoding="utf-8")
        folder = root / "cases" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "PHASE_3_2_2.md").write_text(prompt, encoding="utf-8")
        packet = dict(production=(BASE / "phase3_2/run-01/cases" / name / "A_PRODUCTION.md").read_text(encoding="utf-8"),
                      phase321=(old / "E_PHASE_3_2_1.md").read_text(encoding="utf-8"), phase322=prompt)
        yield metric_row(name, args, labels, grouping, cohort, before, plan, prompt), (name, args, packet)


def archived_teaching():
    total = 0
    for name, (pkg, labels) in archive_cases().items():
        cfg = offline(draft=True)
        selected = Result.model_validate(read(BASE / "phase1_3b_3/run-01/live" / f"{name}.json"))
        args = (pkg, cfg, selected, design_instruction(pkg, cfg, selected))
        plan = plan_presentation(*args, version=PROTOCOL)
        compile_presentation(*args, plan)
        expected = {key for key, label in labels.items() if label == "teach"}
        assert expected <= {eid for slide in plan.slides for point in slide.points for eid in point.evidence_ids}
        total += len(expected)
    return total


def usage_report(meter, inventory_rows, budget, status):
    counts = {}
    for route, key in (("global_blueprint", "global_calls"), ("topic_layout", "layout_calls")):
        rows = [r for r in meter.usage if r.get("request_type") == route and r["phase"] != "repair"]
        counts[route] = dict(complete=sum(bool(r.get("structured_valid")) for r in rows), observed=len(rows),
                             planned=sum(row[key] for row in inventory_rows.values()))
    corrections = [r for r in meter.usage if r["phase"] == "repair"]
    elapsed = sorted(r["seconds"] for r in meter.usage if "seconds" in r)
    return dict(status=status, limits=budget, routes=counts, usage=meter.usage,
                repairs=[sum(bool(r.get("structured_valid")) for r in corrections), len(corrections)],
                requests=len(meter.usage), estimated_input=sum(r["estimated_input"] for r in meter.usage),
                reserved_output=sum(r["max_output"] for r in meter.usage),
                reported_input=sum(r.get("input_tokens", 0) for r in meter.usage),
                reported_output=sum(r.get("output_tokens", 0) for r in meter.usage),
                unknown_usage=sum(r["unknown_usage"] for r in meter.usage),
                median_latency=median(elapsed) if elapsed else None,
                p95_latency=elapsed[ceil(.95*len(elapsed))-1] if elapsed else None)


def controlled_transport_faults(args, row):
    outcomes = []
    for defect in ("missing_lesson", "http", "identity", "budget", "missing_usage"):
        budget = budget_for(row)
        meter = PresentationProvider(mock_settings(), budget, consent=True)
        evaluation = Evaluation(meter, PILOT if defect in {"http", "identity", "budget"} else 0)
        if defect == "budget":
            meter.remaining[0] = 0
        dispatched = 0

        def send(request):
            nonlocal dispatched
            dispatched += 1
            if defect == "missing_lesson" and dispatched == 1:
                empty = valid_arguments(json.loads(request.content))
                empty["decisions"].clear()
                return tool_reply(request, json.dumps(empty))
            if defect == "http":
                return httpx.Response(400, request=request, json={"error": {"message": "Mock failure"}})
            if defect == "identity":
                return tool_reply(request, "{}", model="unexpected")
            return mock_http(request)

        with patch.object(meter.client.client._client, "_send_single_request", side_effect=send):
            plan = plan_presentation(*args, version=PROTOCOL, provider=evaluation.send, budget=budget)
        assert compile_presentation(*args, plan) == compile_presentation(*args, plan_presentation(*args, version=PROTOCOL))
        if defect == "missing_lesson":
            assert len(plan.corrections) == 1 and plan.corrections[0]["mechanism"] == "targeted_ai"
            assert sum(r["phase"] == "repair" for r in meter.usage) == 1
        elif defect == "missing_usage":
            assert len(meter.usage) == PILOT and all(r["unknown_usage"] for r in meter.usage)
        else:
            assert evaluation.stop and dispatched == int(defect != "budget")
        outcomes.append(dict(defect=defect, dispatches=dispatched, stop=evaluation.stop, events=plan.corrections,
                             same_verified_prompt=True))
    return outcomes


def execute(root, live):
    cases = cases_and_labels()
    rows = inventory(cases)
    source = fingerprint()
    synthetic = synthetic_snapshot(cases)
    labels = {name: dict(teaching=label, grouping=grading) for name, _, label, grading, _ in cases}
    initial = sum(r["global_calls"] + r["layout_calls"] for r in rows.values())
    repairs = sum(r["repairs"] for r in rows.values())
    limits = dict(initial=initial, repairs=repairs, requests=initial+repairs, estimated_input=INPUT_CEILING,
                  max_output=(initial+repairs)*OUTPUT_PER_CALL, per_call=OUTPUT_PER_CALL,
                  pilot=PILOT, automatic_retries=0)
    assert initial <= 60 and repairs <= 15 and limits["requests"] <= 75
    plan_file = root / "FROZEN_LIVE_PLAN.json"
    dataset_file = root / "SYNTHETIC_EVALUATION_DATASET.json"
    labels_file = root / "FROZEN_EVALUATION_LABELS.json"
    models = dict(model="gpt-5.6-luna", reasoning_effort="none", temperature="omitted")
    if not live:
        save(dataset_file, synthetic)
        save(labels_file, labels)
    frozen = dict(source=source, protocol=PROTOCOL, inventory=rows, limits=limits, models=models,
                  dataset_sha256=digest(dataset_file), labels_sha256=digest(labels_file),
                  dependencies={p:version(p) for p in ("openai","instructor","httpx","pydantic")})
    if live:
        approved = read(root / "USER_LIVE_AUTHORIZATION.json")
        if (approved != dict(frozen_plan_sha256=digest(plan_file), limits=limits) or read(plan_file) != frozen
                or read(dataset_file) != synthetic or read(labels_file) != labels):
            raise PermissionError("Approval or frozen evaluation fingerprint differs")
        cfg = get_settings()
        if cfg.llm_model != models["model"] or not cfg.llm_api_key:
            raise ValueError("Configured Luna deployment unavailable")
        with (root / "LIVE_ATTEMPT.json").open("x", encoding="utf-8") as marker:
            json.dump({"frozen_plan": digest(plan_file), "status": "running"}, marker)
    else:
        save(plan_file, frozen)
        cfg = mock_settings()
    transport_budget = DesignBudget(requests=limits["requests"], repair_requests=repairs,
                                    estimated_input=INPUT_CEILING, max_output=limits["max_output"])
    meter = PresentationProvider(cfg, transport_budget, consent=True)
    meter.ledger = root / ("LIVE_TRANSPORT_LEDGER.json" if live else "MOCK_TRANSPORT_LEDGER.json")
    if live:
        result, packet, correction, stop = run_synthetic(root, cases, rows, meter, fresh=True)
        status = "stopped" if stop else "complete"
        save(root / "LIVE_ATTEMPT.json", {"frozen_plan": digest(plan_file), "status": status})
        usage = usage_report(meter, rows, limits, status)
        pilot = [r for r in meter.usage if r["tag"] == cases[0][0]]
        save(root / "LIVE_PILOT_RESULTS.json",
             dict(planned=PILOT, observed=len(pilot), strict_complete=sum(bool(r.get("structured_valid")) for r in pilot),
                  status="passed" if len(pilot) == PILOT and all(r.get("structured_valid") for r in pilot) else "failed",
                  usage=pilot, stop=stop if len(result) == 1 else None))
        save(root / "LIVE_EVALUATION_RESULTS.json", dict(status=status, stop=stop, results=result))
        save(root / "PROVIDER_USAGE_REPORT.json", usage)
        save(root / "LIVE_CORRECTION_EVENT_LOG.json", correction)
        if not stop:
            packet.extend(entry for _, entry in preserved_local(root))
            review_packet(root, packet)
        print(status, stop, usage["routes"])
        return
    with patch.object(meter.client.client._client, "_send_single_request", side_effect=mock_http):
        result, packet, correction, stop = run_synthetic(root, cases, rows, meter, fresh=False)
    assert not stop and len(meter.usage) == initial
    assert all(row["structured_valid"] for row in meter.usage)
    assert all(row["same_as_previous"] for row in result if row["cohort"] != "contract_pilot")
    for row, entry in preserved_local(root):
        result.append(row)
        packet.append(entry)
    review_packet(root, packet)
    save(root / "OFFLINE_METRICS.json", dict(results=result, archived_teaching=archived_teaching()))
    save(root / "MOCK_PREFLIGHT.json", usage_report(meter, rows, limits, "mock"))
    save(root / "CORRECTION_EVENT_LOG.json",
         dict(sdk_faults=controlled_transport_faults(cases[0][1], rows[cases[0][0]]), mock_inventory=correction))
    save(root / "SOURCE_FINGERPRINTS.json", source)
    print("Frozen", digest(plan_file), limits, Counter(r["request_type"] for r in meter.usage))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--authorized-luna", action="store_true")
    options = parser.parse_args()
    execute(options.root, options.authorized_luna)
