"""Reproduce Phase 3.2.1 shadow evidence or execute its separately authorized synthetic evaluation."""
import argparse
from hashlib import sha256
from itertools import combinations
import json
from math import ceil
from pathlib import Path
from statistics import median
from unittest.mock import patch

import httpx

from src.core.config import get_settings
from src.first_stage.source_obligations import QUANTITY_RE
from src.prompt_engine.training_intelligence.evidence_index import build
from src.prompt_engine.training_intelligence.presentation import (
    Choices, _handoff, _whole_catalog, compile_presentation, plan_presentation,
)
from tests.test_phase321_presentation import SYNTHETIC, long_fixture
from tests.test_phase32_presentation import choose_first, holdout
from .phase32_run import (
    ADJ, BASE, CAP, ENG_047_PATH, HOLDOUT, WH_082_PATH, Budget, FixedSelection,
    InstructionalDesignPackage, PresentationProvider, _load, analyze, design_instruction,
    digest, documents, metrics, offline, read, save, archive_cases, Result,
)
from tests.test_phase2_design import fixture


ROUTE_LIMIT = 900
INPUT_LIMIT = 500_000
PILOT = 3


def lesson_cases():
    source = read(SYNTHETIC)
    for row in source["documents"]:
        args, labels = long_fixture(row)
        score = {
            name: row[name] for name in ("required_pairs", "allowed_pairs", "isolated")
        }
        yield row["id"], args, labels, score, "blind" if row["holdout"] else "long"
    archive = read(BASE / "phase2_1/run-01/LIVE_INSTRUCTIONAL_BENCHMARK_RESULTS.json")
    captured = {case["document"]: case["final"] for case in archive["cases"]}
    adjudication = read(ADJ)
    for row in list(documents())[:6] + [read(HOLDOUT.with_name("phase3_holdout.json"))[0],
                                       read(HOLDOUT.with_name("phase31_holdout.json"))]:
        pkg, cfg, sel, labels, _ = fixture(row)
        name = row["document"]
        design = (InstructionalDesignPackage.model_validate(captured[name]) if name in captured
                  else design_instruction(pkg, cfg, sel))
        score = dict(required_pairs=adjudication["required_pairs"].get(name, []),
                     allowed_pairs=adjudication["allowed_extra_pairs"].get(name, []),
                     isolated=adjudication["isolated"].get(name, []))
        yield name, (pkg, cfg, sel, design), labels, score, "frozen"
    args, labels = holdout()
    rack = read(HOLDOUT)
    yield rack["document"], args, labels, {
        "required_pairs": rack["required_pairs"], "allowed_pairs": rack["allowed_extra_pairs"],
        "isolated": rack["isolated"], "prohibited": rack["forbidden_pairs"],
    }, "frozen"


def local_cases(root):
    frozen = read(root / "FROZEN_LOCAL_OPPORTUNITIES.json")["documents"]
    for path in (ENG_047_PATH, WH_082_PATH):
        pkg, cfg = _load(path), offline()
        labels = {u.id: "reference" if u.module == "annex" else "teach" for u in build(pkg, cfg).units if u.eligible}
        sel = analyze(pkg, cfg, FixedSelection(labels), budget=Budget(repairs=0))
        name = pkg.document_metadata.sop_id
        score = {key: [row["requirements"] for row in frozen[name] if row["label"] == label]
                 for key, label in (("required_pairs", "required"), ("allowed_pairs", "acceptable"),
                                    ("prohibited", "prohibited"))}
        score["isolated"] = ["M02-REQ-001"] if name.startswith("SOP-ENG") else ["M03-REQ-002"]
        yield name, (pkg, cfg, sel, design_instruction(pkg, cfg, sel)), labels, score, "local"


def group_scores(before, after, frozen):
    def req(value):
        return f"M01-REQ-{value:03}" if isinstance(value, int) else value

    def pairs(plan):
        return {frozenset(pair) for group in plan.blueprint.membership for pair in combinations(group, 2)}

    def singletons(plan):
        return {group[0] for group in plan.blueprint.membership if len(group) == 1}

    required, acceptable, prohibited = (
        {frozenset(map(req, pair)) for pair in frozen.get(kind, [])}
        for kind in ("required_pairs", "allowed_pairs", "prohibited")
    )
    judged = required | acceptable | prohibited
    assessed_ids = set().union(*judged)
    planned = pairs(after)
    assessed = {pair for pair in planned if pair <= assessed_ids}
    standalone = set(map(req, frozen.get("isolated", [])))
    avoidable = set().union(*required)
    units = {m.point.requirement_id: m.unit_id for m in after.knowledge.members}
    prior_batch = {rid: i // 4 for i, group in enumerate(before.blueprint.membership) for rid in group}
    return dict(
        precision=[len(assessed & (required | acceptable)), len(assessed)],
        recall=[len(required & planned), len(required)],
        avoidable_singletons=[len(singletons(p) & avoidable) for p in (before, after)],
        standalone=[len(standalone & singletons(after)), len(standalone)],
        prohibited=len(planned & prohibited),
        unadjudicated=[sorted(pair) for pair in sorted(planned - judged, key=lambda p: sorted(p))],
        cross_unit=sum(len({units[rid] for rid in pair}) > 1 for pair in required & planned),
        across_prior_batches=sum(len({prior_batch[rid] for rid in pair}) > 1 for pair in required & planned),
    )


def synthetic_snapshot(cases):
    return {name: dict(cohort=cohort, package=args[0].model_dump(mode="json"),
                       instruction=args[3].model_dump(mode="json"))
            for name, args, _, _, cohort in cases}


def code_fingerprints():
    paths = [Path(__file__), SYNTHETIC, Path("tests/test_phase321_presentation.py"),
             Path("src/core/llm_options.py"), Path("src/core/config.py"), Path("src/first_stage/classifier.py"),
             *Path("src/prompt_engine/training_intelligence").glob("*.py")]
    return {p.relative_to(Path.cwd()).as_posix() if p.is_absolute() else p.as_posix(): digest(p)
            for p in sorted(paths)}


def request_inventory(cases):
    inventory = {}
    for name, args, _, _, cohort in cases:
        pkg, cfg, sel, design = args
        options, _, _ = _whole_catalog(pkg, cfg, design, _handoff(*args, None), "1.3")
        slide_counts = sorted({len(slides) for slides in options.values()})
        batch_size, batches = min(
            ( (size, ceil(slide_counts[-1]/size)) for size in range(1, 13)
              if ceil(slide_counts[0]/size) == ceil(slide_counts[-1]/size) ),
            key=lambda entry: (entry[1], -entry[0]),
        )
        inventory[name] = dict(cohort=cohort, global_requests=1, topic_requests=batches,
                               slide_options=slide_counts, items_per_call=batch_size,
                               repair_requests=int(name != "fixture-return"))
    return inventory


def document_budget(row):
    initial = 1 + row["topic_requests"]
    repair = row["repair_requests"]
    return CAP.model_copy(update=dict(requests=initial+repair, estimated_input=INPUT_LIMIT,
                                     max_output=(initial+repair)*ROUTE_LIMIT,
                                     output_per_call=ROUTE_LIMIT, repair_requests=repair,
                                     items_per_call=row["items_per_call"]))


def mock_http(request):
    body = json.loads(request.content)
    assert body["model"] == "gpt-5.6-luna" and body["reasoning_effort"] == "none"
    assert body["max_completion_tokens"] == ROUTE_LIMIT and "temperature" not in body
    payload = json.loads(body["messages"][1]["content"])
    assert set(payload) == {"lesson", "blocks", "repair"}
    assert payload["lesson"]["protocol"] == "1.3"
    result = choose_first(payload, ROUTE_LIMIT)
    return httpx.Response(200, request=request, json={
        "id": "mock", "object": "chat.completion", "created": 0, "model": "gpt-5.6-luna",
        "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
            "role": "assistant", "tool_calls": [{"id": "mock", "type": "function", "function": {
                "name": body["tools"][0]["function"]["name"], "arguments": json.dumps(result)}}]}}],
    })


def fault_preflight(cfg, args, inventory):
    results = []
    deterministic = plan_presentation(*args, version="1.3")
    baseline_prompt = compile_presentation(*args, deterministic)
    for fault in ("missing", "duplicate", "foreign", "unknown_option", "schema", "missing_usage",
                  "wrong_model", "provider_error", "budget_denial"):
        budget = document_budget(inventory)
        meter = PresentationProvider(cfg, budget, consent=True)
        run = MatchedEvaluation(meter, pilot=PILOT if fault in {"wrong_model", "provider_error", "budget_denial"} else 0)
        if fault == "budget_denial":
            meter.remaining[0] = 0
        seen = []

        def inject(request):
            response = mock_http(request)
            seen.append(request)
            if len(seen) > 1 or fault == "missing_usage":
                return response
            body = response.json()
            if fault == "wrong_model":
                body["model"] = "wrong-model"
            if fault == "provider_error":
                return httpx.Response(400, request=request, json={"error": {"message": "Mock failure"}})
            call = body["choices"][0]["message"]["tool_calls"][0]["function"]
            decisions = json.loads(call["arguments"])
            items = decisions["items"]
            if fault == "missing":
                items.clear()
            if fault == "duplicate":
                items.append(items[0].copy())
            if fault == "foreign":
                items[0]["block_id"] = "foreign"
            if fault == "unknown_option":
                items[0]["option_id"] = "foreign"
            if fault == "schema":
                items[0]["unsupported"] = "extra field"
            call["arguments"] = json.dumps(decisions)
            return httpx.Response(200, request=request, json=body)

        with patch.object(meter.client.client._client, "_send_single_request", side_effect=inject):
            final = plan_presentation(*args, version="1.3", provider=run.submit, budget=budget)
        assert compile_presentation(*args, final) == baseline_prompt
        if fault in {"wrong_model", "provider_error", "budget_denial"}:
            assert run.stop_reason and len(seen) == int(fault != "budget_denial")
        elif fault == "missing_usage":
            assert not final.corrections and all(row["unknown_usage"] for row in meter.usage)
        else:
            assert len(final.corrections) == 1 and final.corrections[0]["mechanism"] == "targeted_ai"
        results.append(dict(fault=fault, stop=run.stop_reason, requests=len(seen), scope=final.corrections,
                            same_verified_prompt=True, harmful_unrelated=0))
    return results


class MatchedEvaluation:
    """Keep one set of initial proposals, including failed scoped attempts."""
    def __init__(self, provider, *, pilot=0):
        self.provider = provider
        self.pilot = pilot
        self.stop_reason = None
        self.captured = []

    def submit(self, payload, limit):
        if self.stop_reason:
            raise PermissionError(self.stop_reason)
        before = len(self.provider.usage)
        if before < self.pilot and payload["repair"]:
            self.stop_reason = "Incomplete initial response during the pilot"
            raise PermissionError(self.stop_reason)
        record = dict(payload=payload, limit=limit)
        self.captured.append(record)
        try:
            result = Choices.model_validate(self.provider(payload, limit))
            record["response"] = result.model_dump(mode="json")
            counts = {}
            for item in result.items:
                counts[item.block_id] = counts.get(item.block_id, 0) + 1
            complete = (counts == dict.fromkeys(payload["blocks"], 1)
                        and all(item.option_id in payload["blocks"][item.block_id] for item in result.items))
            if before < self.pilot and not complete:
                self.stop_reason = "Pilot response did not return exactly one valid option per requested scope"
                raise ValueError(self.stop_reason)
            return result
        except Exception as exc:
            record["error"] = type(exc).__name__
            if before < self.pilot or self.provider.stopped or len(self.provider.usage) == before:
                self.stop_reason = self.stop_reason or f"Transport stopped or pilot failed ({type(exc).__name__})"
            elif self.provider.usage[-1]["status"] != 200:
                self.stop_reason = f"Provider HTTP status {self.provider.usage[-1]['status']}"
            raise
        finally:
            if len(self.provider.usage) > before:
                self.provider.usage[-1]["structured_valid"] = bool(locals().get("complete"))
                self.provider.save()

    def replay_initial(self, payload, limit):
        if payload["repair"]:
            raise AssertionError("Repair is disabled in the matched deterministic arm")
        for row in self.captured:
            if row["payload"] == payload and "response" in row:
                return row["response"]
        # A repaired global choice may introduce new layout scopes. Use certified defaults for those scopes.
        return {"items": []}


def metric_row(name, args, labels, frozen, cohort, before, after, prompt):
    taught = {eid for s in after.slides for point in s.points for eid in point.evidence_ids}
    expected = {eid for eid, label in labels.items() if label == "teach"}
    missing = expected - taught
    assert not missing, (name, sorted(missing))
    protected = {e.evidence_id for e in after.evidence if e.protected and e.disposition == "teaching"}
    numeric = sum(bool(p.limits) or any(QUANTITY_RE.search(line) for line in p.lines)
                  for s in after.slides for p in s.points)
    return dict(document=name, cohort=cohort, teaching=[len(taught & expected), len(expected)],
                protected_teaching=[len(protected & taught), len(protected)], numerical=[numeric, numeric],
                max_points=max(len(slide.points) for slide in after.slides),
                before_slides=len(before.slides), after=metrics(after,prompt),
                grouping=group_scores(before, after, frozen))


def verify_archive():
    total = 0
    for name, (pkg, labels) in archive_cases().items():
        cfg = offline(draft=True)
        selection = Result.model_validate(read(BASE / "phase1_3b_3" / "run-01" / "live" / f"{name}.json"))
        args = pkg, cfg, selection, design_instruction(pkg, cfg, selection)
        plan = plan_presentation(*args, version="1.3")
        compile_presentation(*args, plan)
        taught = {eid for slide in plan.slides for point in slide.points for eid in point.evidence_ids}
        expected = {eid for eid, label in labels.items() if label == "teach"}
        assert expected <= taught
        total += len(expected)
    return total


def review_packet(root, entries):
    packet = root / "PRESENTATION_REVIEW_PACKET"
    packet.mkdir(exist_ok=True)
    rubric = read(BASE / "phase3_2/run-01/PRESENTATION_REVIEW_PACKET/RUBRIC.json")
    save(packet / "RUBRIC.json", rubric)
    key, scorecard = {}, {}
    for name, args, variants in entries:
        folder = packet / name
        folder.mkdir(exist_ok=True)
        order = sorted(variants, key=lambda kind: sha256(f"{name}/{kind}".encode()).digest())
        key[name] = dict(zip("XYZ", order, strict=True))
        for mark, kind in key[name].items():
            (folder / f"{mark}.md").write_text(variants[kind], encoding="utf-8")
        save(folder / "SOURCE.json", [item.model_dump(mode="json") for item in args[3].evidence_coverage])
        scorecard[name] = {mark: dict(scores=dict.fromkeys(rubric["criteria"]), critical_findings=[])
                           for mark in "XYZ"}
    save(root / "REVIEW_UNBLINDING_KEY.json", key)
    save(packet / "SCORECARD_TEMPLATE.json",
         dict(reviewer_name=None, qualifications=None, date=None, cases=scorecard, preferred_variants={}))
    (packet / "README.md").write_text(
        "# Blinded presentation review\n\nScore X, Y and Z using the frozen rubric and the original evidence "
        "in each SOURCE.json. Record qualifications, critical findings, preferred variants and case-specific "
        "grouping and readability observations. Keep the comparison key separate until all scores are submitted. "
        "Keep the Engineering and Warehouse cases offline. Qualified review is pending.\n", encoding="utf-8")


def execute(root, authorized=False):
    cases = list(lesson_cases())
    inventory = request_inventory(cases)
    fingerprints = code_fingerprints()
    snapshot = synthetic_snapshot(cases)
    labels = {name: dict(teaching=labels, grouping=frozen) for name, _, labels, frozen, _ in cases}
    initial = sum(1 + row["topic_requests"] for row in inventory.values())
    repairs = sum(row["repair_requests"] for row in inventory.values())
    total = initial + repairs
    assert initial <= 60 and repairs <= 15 and total <= 75
    limits = dict(initial=initial, repairs=repairs, requests=total, estimated_input=INPUT_LIMIT,
                  max_output=total*ROUTE_LIMIT, per_call=ROUTE_LIMIT, pilot=PILOT, automatic_retries=0)
    if authorized:
        plan = read(root / "FROZEN_LIVE_PLAN.json")
        approved = read(root / "USER_LIVE_AUTHORIZATION.json")
        assert approved == dict(frozen_plan_sha256=digest(root / "FROZEN_LIVE_PLAN.json"), limits=limits)
        assert (plan["source"] == fingerprints and plan["inventory"] == inventory and plan["limits"] == limits
                and plan["dataset_sha256"] == digest(root / "SYNTHETIC_EVALUATION_DATASET.json")
                and plan["labels_sha256"] == digest(root / "FROZEN_EVALUATION_LABELS.json")
                and read(root / "SYNTHETIC_EVALUATION_DATASET.json") == snapshot
                and read(root / "FROZEN_EVALUATION_LABELS.json") == labels)
        if (root / "live-attempt.json").exists():
            raise PermissionError("A frozen live attempt already exists")
        cfg = get_settings()
        if cfg.llm_model != "gpt-5.6-luna" or not cfg.llm_api_key:
            raise ValueError("Configured Luna deployment is not available")
        save(root / "live-attempt.json", {"status": "started", "frozen_plan": approved["frozen_plan_sha256"]})
    else:
        save(root / "SYNTHETIC_EVALUATION_DATASET.json", snapshot)
        save(root / "FROZEN_EVALUATION_LABELS.json", labels)
        save(root / "FROZEN_LIVE_PLAN.json",
             dict(source=fingerprints, inventory=inventory, limits=limits,
                  dataset_sha256=digest(root / "SYNTHETIC_EVALUATION_DATASET.json"),
                  labels_sha256=digest(root / "FROZEN_EVALUATION_LABELS.json")))
        cfg = offline(llm_model="gpt-5.6-luna").model_copy(update={
            "llm_api_key": "offline", "llm_base_url": "https://offline.invalid/v1",
            "llm_request_interval_seconds": 0,
        })
    meter = PresentationProvider(cfg, CAP.model_copy(update=dict(
        requests=total, estimated_input=INPUT_LIMIT, max_output=total*ROUTE_LIMIT,
        repair_requests=repairs)), consent=True)
    meter.ledger = root / ("LIVE_TRANSPORT_LEDGER.json" if authorized else "MOCK_TRANSPORT_LEDGER.json")
    comparison, packet, events, arms = [], [], [], []
    baseline = BASE / "phase3_2/run-01"

    def run_synthetic():
        stopped = None
        for name, args, label, frozen, cohort in cases:
            if stopped:
                break
            meter.tag = name
            run = MatchedEvaluation(meter, pilot=PILOT if authorized else 0)
            budget = document_budget(inventory[name])
            hybrid = plan_presentation(*args, version="1.3", provider=run.submit, budget=budget)
            first = sum(not r["repair"] for r in hybrid.requests)
            if not run.stop_reason:
                assert first == budget.requests-budget.repair_requests
            local_only = plan_presentation(*args, version="1.3", provider=run.replay_initial,
                                           budget=budget.model_copy(update={"repair_requests": 0}))
            prompt = compile_presentation(*args, hybrid)
            plain = compile_presentation(*args, local_only)
            before = plan_presentation(*args, version="1.2")
            before_prompt = compile_presentation(*args, before)
            row = metric_row(name,args,label,frozen,cohort,before,hybrid,prompt)
            row["deterministic_only"] = metric_row(name,args,label,frozen,cohort,before,local_only,plain)
            comparison.append(row)
            folder = root / ("live" if authorized else "cases") / name
            folder.mkdir(parents=True,exist_ok=True)
            (folder/"D_PHASE_3_2.md").write_text(before_prompt,encoding="utf-8")
            (folder/"E_PHASE_3_2_1.md").write_text(prompt,encoding="utf-8")
            (folder/"C_DETERMINISTIC_ONLY.md").write_text(plain,encoding="utf-8")
            save(folder/"PLAN.json",hybrid.model_dump(mode="json"))
            save(folder/"MATCHED_ARMS.json",dict(raw=run.captured,
                 pre_correction=[r.get("validation") for r in hybrid.requests if not r["repair"]],
                 deterministic=local_only.model_dump(mode="json"),hybrid=hybrid.model_dump(mode="json")))
            arms.append(dict(document=name, initial=first, results=row, stop_reason=run.stop_reason))
            events.extend(dict(document=name, **e) for e in hybrid.corrections)
            if not authorized and cohort in {"long", "blind"}:
                from src.prompt_engine.compiler import compile_powerpoint_prompt
                from src.prompt_engine.eligibility import evaluate_eligibility
                from src.prompt_engine.paginator import build_slide_plan
                pkg, cfg, _, _ = args
                prod_plan = build_slide_plan(pkg, evaluate_eligibility(pkg, cfg))
                production = compile_powerpoint_prompt(pkg, prod_plan, include_internal_traceability=False)
                packet.append((name,args,dict(production=production, phase32=before_prompt, phase321=prompt)))
            stopped = run.stop_reason
        return stopped

    if authorized:
        stopped = run_synthetic()
        save(root / "LIVE_PRESENTATION_EVALUATION_RESULTS.json", dict(status="stopped" if stopped else "complete",
             stop_reason=stopped, results=arms))
        latency = sorted(r["seconds"] for r in meter.usage if "seconds" in r)
        first_pass = {}
        for route in ("global_blueprint", "topic_layout"):
            rows = [r for r in meter.usage if r.get("request_type")==route and r["phase"]!="repair"]
            first_pass[route] = [sum(bool(r.get("structured_valid")) for r in rows), len(rows)]
        save(root / "PROVIDER_USAGE_REPORT.json", dict(status="fresh", usage=meter.usage, limits=limits,
             first_pass=first_pass, median_seconds=median(latency) if latency else None,
             p95_seconds=latency[ceil(.95*len(latency))-1] if latency else None,
             estimated_input=sum(r["estimated_input"] for r in meter.usage),
             reserved_output=sum(r["max_output"] for r in meter.usage),
             returned_input=sum(r.get("input_tokens",0) for r in meter.usage),
             returned_output=sum(r.get("output_tokens",0) for r in meter.usage),
             unknown_usage=sum(r["unknown_usage"] for r in meter.usage)))
        save(root / "LIVE_CORRECTION_EVENT_LOG.json", events)
        return

    with patch.object(meter.client.client._client, "_send_single_request", side_effect=mock_http):
        assert not run_synthetic()
    assert len(meter.usage) == initial and all(row["structured_valid"] for row in meter.usage)
    faults = fault_preflight(cfg, cases[0][1], inventory[cases[0][0]])
    for name, args, label, frozen, cohort in local_cases(root):
        before = plan_presentation(*args, version="1.2")
        after = plan_presentation(*args, version="1.3")
        old_text, new_text = (compile_presentation(*args,p) for p in (before, after))
        row = metric_row(name,args,label,frozen,cohort,before,after,new_text)
        comparison.append(row)
        folder = root / "cases" / name
        folder.mkdir(parents=True,exist_ok=True)
        (folder/"D_PHASE_3_2.md").write_text(old_text, encoding="utf-8")
        (folder/"E_PHASE_3_2_1.md").write_text(new_text, encoding="utf-8")
        save(folder/"PLAN.json",after.model_dump(mode="json"))
        production = (baseline/"cases"/name/"A_PRODUCTION.md").read_text(encoding="utf-8")
        packet.append((name,args,dict(production=production, phase32=old_text, phase321=new_text)))
    review_packet(root, packet)
    save(root/"PRESENTATION_QUALITY_METRICS.json",comparison)
    save(root/"CORRECTION_EVENT_LOG.json",dict(mock_full_inventory=events, controlled_faults=faults, fresh=None))
    save(root/"MOCK_PREFLIGHT_SUMMARY.json",dict(limits=limits, first_pass=len(meter.usage),
         reserved_input=sum(r["estimated_input"] for r in meter.usage),
         inventory=inventory, endpoint_pricing="unverified", archived_teaching=verify_archive()))
    print([(row["document"], row["before_slides"],row["after"]["slides"]) for row in comparison])
    print(limits, "mock input", sum(r["estimated_input"] for r in meter.usage))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--authorized-luna", action="store_true")
    command = parser.parse_args()
    execute(command.root, command.authorized_luna)
