"""Capture real pipeline artifacts, with provider-free input or a deterministic Mode C replay."""

import hashlib
import json
import sys
import tracemalloc
from collections import Counter
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from statistics import mean
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

from src.api import main
from src.branding.schemas import BrandingSnapshot, Profile
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine import paginator, training_content
from src.prompt_engine.benchmark import measure_visible_learner_words
from src.prompt_engine.semantic_propositions import extract_propositions
from src.validation import training_validator
from src.validation.traceability_gate import TraceabilityGateError
from tests.benchmarks.phase0_fixtures import NEUTRAL, SIZES, VARIATIONS, fixture
from tests.benchmarks.phase0_pdf import save
from tests.test_branding import FIXTURE_SETTINGS
from tests.test_phase2_5_semantic_and_benchmark import ENG_047_PATH, WH_082_PATH

MODES = ("mode_a_baseline", "mode_b_deterministic", "mode_c_hybrid_llm")
SOURCES = {"engineering": ENG_047_PATH, "warehouse": WH_082_PATH}


def offline(**kwargs):
    return Settings(_env_file=None, llm_api_key="", max_requirements_per_slide=5,
                    allow_unapproved_draft_review=kwargs.pop("draft", False), **kwargs)


def replay(client, *, settings, response_model, messages):
    payload = json.loads(messages[1]["content"])
    if "checks" in payload:
        return response_model(verdicts=[dict(req_id=i["req_id"], semantically_equivalent=True, discrepancies=[])
                                        for i in payload["checks"]])
    return response_model(items=[dict(req_id=i["req_id"], bullets=[i["statement"]],
                                      contextual_priority=i["current_sub_priority"]) for i in payload["items"]])


def execute(package, settings, **kwargs):
    timings = Counter()
    capacities = []
    comparisons = 0
    observed = {}
    validate = training_validator.validate_training_content_and_prompt

    def observe_validation(*args, **kw):
        report = validate(*args, **kw)
        observed.update(training_content=args[2], slide_plan=args[3], external_prompt=args[4],
                        content_validation_report=report)
        return report
    paginate = paginator._paginate_tps_balanced
    consolidate = training_content._should_consolidate_conservatively

    def track(points, *limits, **options):
        chunks = paginate(points, *limits, **options)
        for index, chunk in enumerate(chunks):
            capacities.append(dict(limits=limits, index=index, group_size=len(points),
                                   lead=bool(options.get("lead_in")) and index == 0,
                                   points=[t.teaching_point_id for t in chunk]))
        return chunks

    def count(*args, **kw):
        nonlocal comparisons
        comparisons += 1
        return consolidate(*args, **kw)

    def timer(name):
        original = getattr(main, name)

        def timed(*args, **kw):
            start = perf_counter()
            try:
                return original(*args, **kw)
            finally:
                timings[name] += perf_counter()-start
        return timed

    with ExitStack() as stack:
        stack.enter_context(patch.object(training_validator, "validate_training_content_and_prompt", observe_validation))
        stack.enter_context(patch.object(paginator, "_paginate_tps_balanced", track))
        stack.enter_context(patch.object(training_content, "_should_consolidate_conservatively", count))
        stack.enter_context(patch.object(training_content, "create_instructor_client", lambda _: object()))
        stack.enter_context(patch.object(training_content, "call_structured_completion", replay))
        for name in ("evaluate_eligibility", "prepare_training_content", "build_slide_plan_from_training_content",
                     "build_training_slide_plan", "compile_supporting_references_markdown",
                     "compile_powerpoint_prompt", "enforce_traceability_gate", "enforce_external_prompt_gate",
                     "validate_training_content_and_prompt"):
            stack.enter_context(patch.object(main, name, timer(name)))
        if kwargs.get("summarization_mode") == MODES[2]:
            settings = settings.model_copy(update={"llm_api_key": "offline-replay"})
        start = perf_counter()
        try:
            result = main.run_deterministic_prompt_stages(package, settings, **kwargs)
        except TraceabilityGateError as exc:
            if not observed or observed["content_validation_report"].passed:
                raise
            # Retain the rejected inputs to the real gate for offline diagnostics only.
            result = SimpleNamespace(**observed, compiled_prompt_markdown=observed["external_prompt"],
                                     traceability_passed=False, rejection=str(exc))
        timings["pipeline"] = perf_counter()-start
    return result, timings, capacities, comparisons


def capture(folder, source, settings, **kwargs):
    folder.mkdir(parents=True, exist_ok=True)
    raw = source.read_bytes()
    start = perf_counter()
    package = IntermediateJSONPackage.model_validate_json(raw)
    read_time = perf_counter()-start
    meta = package.document_metadata
    eligible = main.evaluate_eligibility(package, settings)
    ids = [r.req_id for group in eligible.eligible_requirements_by_module.values() for r in group]
    data = dict(input=source.name, sha256=hashlib.sha256(raw).hexdigest(), pages=meta.total_pages,
                requirements=sum(len(m.requirements) for m in package.modules), eligible=len(ids),
                annexures=len(package.annexures), visual_assets=len(package.visual_asset_manifest),
                json_validation_seconds=read_time, model_calls=0, retries=0, actual_tokens=None)
    save(folder / "eligible.json", ids)
    try:
        result, times, caps, pairs = execute(package, settings, **kwargs)
    except (ValueError, RuntimeError) as exc:
        return dict(data, status="blocked", reason=str(exc))
    prompt = result.compiled_prompt_markdown
    if result.traceability_passed:
        (folder / "prompt.md").write_bytes(prompt.encode())
        save(folder / "response.json", result.model_dump(mode="json"))
    else:
        save(folder / "rejected.json", dict(reason=result.rejection, compiled_prompt_markdown=prompt,
             slide_plan=result.slide_plan.model_dump(mode="json"),
             training_content=result.training_content.model_dump(mode="json")))
    save(folder / "capacities.json", caps)
    tc = result.training_content
    plan = result.slide_plan
    words = measure_visible_learner_words(prompt)[3]
    counts = [words[s.slide_number-1][1] for s in plan.module_slides]
    data.update(status="pass" if result.traceability_passed else "blocked", slides=plan.total_slides,
                instructional=len(plan.module_slides), title=1, annexure_slides=len(plan.annexure_slides),
                supporting_slides=sum(s.slide_kind == "references" for s in plan.module_slides),
                min_words=min(counts, default=0), max_words=max(counts, default=0),
                avg_words=round(mean(counts), 2) if counts else None, characters=len(prompt),
                estimated_tokens=(len(prompt)+3)//4, timing=times, consolidation_checks=pairs)
    if tc:
        data.update(tc.summary_stats)
        data.update(mode=tc.summarization_mode, mock_calls=tc.telemetry.get("llm_invocations", 0),
                    one=sum(len(s.teaching_points) == 1 for s in plan.module_slides),
                    two=sum(len(s.teaching_points) == 2 for s in plan.module_slides),
                    relocated=len(tc.relocated_references),
                    consolidated_ids=sum(len(g.source_requirement_ids) for g in tc.consolidated_groups),
                    validation=result.content_validation_report.model_dump(mode="json"))
    return data


def deck(folder, package, mode):
    folder.mkdir(exist_ok=True)
    start = perf_counter()
    result = main.build_powerpoint(package, offline(), training_mode=mode)
    elapsed = perf_counter()-start
    (folder / "deck.pptx").write_bytes(result.content)
    with ZipFile(BytesIO(result.content)) as archive:
        parts = {p: hashlib.sha256(archive.read(p)).hexdigest() for p in archive.namelist()
                 if p.startswith("ppt/")}
    save(folder / "parts.json", parts)
    save(folder / "training.json", result.training_plan.model_dump(mode="json"))
    report = result.final_validation.model_dump(mode="json")
    save(folder / "validation.json", report)
    return dict(slides=result.slide_count, main=result.main_slide_count, seconds=elapsed,
                checks=report.get("automated_checks_passed"), warnings=result.visual_warnings,
                model_calls=result.storyboard_audit.provider_invocations)


def routes(folder, package):
    body = package.model_dump(mode="json")
    endpoints = {
        "video": ("sops/compile-video-from-json?narration_mode=deterministic&save_to_disk=false", body),
        "voice": ("sops/voice-blueprint", body),
        "assessment": ("assessments/generate", dict(intermediate_package=body, mode="demo")),
        "static": ("sops/compile-from-json?save_to_disk=false", body),
    }
    summary = {}
    with patch.dict(main.app.dependency_overrides, {get_settings: lambda: offline(), main.get_output_dir: lambda: folder}):
        with TestClient(main.app) as client:
            for name, (url, payload) in endpoints.items():
                response = client.post("/api/v1/"+url, json=payload)
                save(folder / f"{name}.json", response.json())
                summary[name] = response.status_code
    return summary


def samples(root, stage):
    data = {}
    for name, path in SOURCES.items():
        destination = root / stage / name
        destination.mkdir(exist_ok=True)
        package = IntermediateJSONPackage.model_validate_json(path.read_bytes())
        data[name] = row = dict(source=path.as_posix(), prompts={}, decks={})
        brand = BrandingSnapshot(profile=Profile(id="a"*32, name="Example", version=1, settings=FIXTURE_SETTINGS))
        cases = {mode: dict(summarization_mode=mode) for mode in MODES}
        cases.update(verbatim=dict(summarize_training_content=False), branded=dict(branding=brand))
        for key, kwargs in cases.items():
            row["prompts"][key] = capture(destination / key, path, offline(), **kwargs)
        row["routes"] = routes(destination, package)
        for mode in ("concise", "balanced", "comprehensive"):
            row["decks"][mode] = deck(destination / mode, package, mode)
        row["capacity"] = {}
        for limit in (3, 5, 8, 12):
            config = offline().model_copy(update={"max_requirements_per_slide": limit})
            row["capacity"][limit] = execute(package, config)[0].total_slides
        pdf = next((root / stage).glob("SOP_"+("ENG" if name == "engineering" else "WH")+"*"))
        row["offline_inventory"] = capture(destination / "offline", pdf / "inventory.json", offline())
        save(root / stage / "samples.json", data)


def synthetic(root, stage):
    cases = {f"category-{i}": fixture(i) for i in range(1, 9)}
    cases.update({f"variation-{v}": fixture(variant=v) for v in VARIATIONS})
    cases["holdout/cradle"] = fixture(holdout=True)
    cases.update({f"scale-{n}": fixture(pages=n) for n in SIZES})
    data = {}
    for name, pkg in cases.items():
        source = root / "generic-fixtures" / f"{name}.json"
        source.parent.mkdir(exist_ok=True)
        if not source.exists():
            save(source, pkg.model_dump(mode="json"))
        if name.startswith("scale"):
            tracemalloc.start()
        row = capture(root / stage / name, source, offline(draft=True))
        if tracemalloc.is_tracing():
            row["peak_python_bytes"] = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
        data[name] = row
        save(root / stage / "synthetic.json", data)
    neutral = {}
    for name, text in NEUTRAL.items():
        req = fixture().modules[3].requirements[0].model_copy(update={"statement": text})
        neutral[name] = dict(scope="unsupported outside T05", statement=text,
                             propositions=[p.model_dump(mode="json") for p in extract_propositions(req, "procedures")],
                             priority=training_content._classify_priority_contextual("M04", "procedures", req)[:3])
    save(root / stage / "neutral.json", neutral)


if __name__ == "__main__":
    root, stage, task = sys.argv[1:]
    {"samples": samples, "synthetic": synthetic}[task](Path(root), stage)
