"""Capture a PowerPoint narration run using the real pipeline and frozen fixtures."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
from time import perf_counter
from unittest.mock import patch

from src.voice_generator.src.core.config import get_settings
from src.voice_generator.src.voice_engine import presentation as p
from src.voice_generator.src.voice_engine.narrator import VoiceNarrationProviderError

ROOT = Path("output/presenter-v2")
FIXTURES = {
    "pilot": ROOT / "phase3/SYNTHETIC_PILOT.pptx",
    "holdout": ROOT / "phase4/FROZEN_HOLDOUT.pptx",
    "dense": ROOT / "phase5a/fixtures/DENSE_MIXED.pptx",
}
HISTORY = {"pilot": "RELEASE_PILOT_SCOPED", "holdout": "RELEASE_HOLDOUT_GUARD"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def git(*args):
    return subprocess.check_output(["git", "-c", "core.safecrlf=false", *args])


def build_identity():
    paths = sorted(Path("src/voice_generator/src").rglob("*.py")) + [Path("frontend/src/voice.jsx")]
    return {
        "head": git("rev-parse", "HEAD").decode().strip(),
        "tracked_diff_sha256": digest(git("diff", "--binary", "HEAD")),
        "voice_sources": {path.as_posix(): digest(path.read_bytes()) for path in paths},
    }


def recorded(name):
    path = ROOT / "phase4" / f"{HISTORY[name]}_LIVE.jsonl"
    return {row["number"]: row for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())}


def generate(run, name, mode, targets=None, *, evidence_root=None, fixture=None):
    out = (evidence_root or ROOT / "phase5a") / run / name
    out.mkdir(parents=True, exist_ok=False)
    path = fixture or FIXTURES[name]
    with path.open("rb") as handle:
        source = p.read_presentation(handle, path.name)
    settings = get_settings()
    options = p.PresentationPreviewOptions(
        narration_mode="deterministic" if mode == "offline" else "llm",
        allow_external_llm=mode != "offline", include_rejected_draft=True, slide_numbers=targets,
    )
    if mode != "live":
        settings = settings.model_copy(update={"llm_api_key": "local-simulation"})
    identity = build_identity()
    write(out / "manifest.json", {
        "mode": mode, "build": identity, "source_sha256": source.source_sha256,
        "filename": path.name, "slides": len(source.slides),
        "requested": len(targets) if targets else len(source.slides),
        "provider": settings.llm_provider, "model": settings.narration_model,
        "endpoint_sha256": digest((settings.llm_base_url or "").encode()),
        "options": options.model_dump(mode="json"),
    })
    previous = recorded(name) if mode == "replay" else {}
    by_title = {row["title"]: row for row in previous.values()}
    for slide in source.slides:
        if previous:
            row = previous[slide.slide_number]
            assert (row["title"], row["source_sha256"], row["diagnostics"]["slide_id"]) == (
                slide.title, source.source_sha256, f"slide-{slide.slide_number:03d}")
    active = {}
    traces = []
    original = p.request_narration_json

    def request(settings, instructions, payload, schema):
        traces.append({"schema": schema.__name__, "prompt_chars": len(instructions),
                       "schema_chars": len(json.dumps(schema.model_json_schema())),
                       "payload_chars": len(json.dumps(payload, ensure_ascii=False))})
        if mode == "live":
            return original(settings, instructions, payload, schema)
        if mode == "outage":
            raise VoiceNarrationProviderError("Simulated exhausted connection retries.")
        row = by_title.get(payload.get("title")) or active["row"]
        if schema is p.PresenterDraft:
            active["row"] = row
            plan = payload["writing_plan"]
            return p.PresenterDraft(spoken_explanation=row["script"],
                                    teaching_plan={"learning_objective": plan["objective"], "groups": plan["teaching_points"]})
        if schema is p.SemanticReview:
            proof = row["plan"]["fact_coverage"]
            return p.SemanticReview(findings=[], coverage=proof)
        return schema(findings=[])

    started = perf_counter()
    counts = Counter()
    totals = Counter()
    by_stage = {}
    with patch.object(p, "request_narration_json", request), (out / "slides.jsonl").open("x", encoding="utf-8") as log:
        for slide in p.iter_presentation_preview(source, options, settings):
            d = slide.diagnostics
            calls = (d.generation_attempts, d.review_attempts, d.quality_review_attempts, d.planning_calls)
            totals.update(dict(zip(("writer", "source_review", "delivery_review", "planning"), calls)))
            totals.update({"reported_tokens": d.total_tokens or 0, "http_attempts": d.provider_http_attempts or 0})
            for stage, usage in d.model_dump().get("tokens_by_stage", {}).items():
                by_stage.setdefault(stage, Counter()).update(usage)
            counts[slide.narration_status] += 1
            counts["signed"] += bool(slide.instructor_review)
            counts["first_draft"] += d.selection_reason == "first_verified"
            counts["repaired"] += bool(slide.instructor_review and (d.selection_reason or "").startswith("verified_"))
            evidence = [item.model_dump(mode="json") for item in p.classify_presenter_sources(
                source.slides[slide.slide_number - 1], "")]
            row = {
                "number": slide.slide_number, "title": slide.title, "slide_id": d.slide_id,
                "script": slide.script, "status": slide.narration_status, "signed": bool(slide.instructor_review),
                "provider_pause": getattr(slide, "provider_pause", None),
                "issues": [issue.model_dump(mode="json") for issue in slide.issues],
                "plan": slide.plan.model_dump(mode="json"), "source_evidence": evidence,
                "diagnostics": d.model_dump(mode="json"),
                "attempts": [attempt.model_dump(mode="json") for attempt in slide.draft_attempts],
                "requests": list(traces), "elapsed_seconds": round(perf_counter() - started, 3),
            }
            traces.clear()
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            print(run, name, slide.slide_number, slide.narration_status, d.selection_reason, flush=True)
    processed = sum(counts[key] for key in ("ready", "skipped", "failed", "needs_attention"))
    write(out / "summary.json", {"counts": dict(counts), "calls": dict(totals), "reported_tokens_by_stage": by_stage,
          "processed": processed, "pending": (len(targets) if targets else len(source.slides)) - processed,
          "manual_retries": len(targets) if targets else 0,
          "complete_ai_deck": (mode in {"live", "replay"} and counts["signed"] == counts["ready"]
                               and counts["ready"] + counts["skipped"] == len(source.slides)),
          "elapsed_seconds": round(perf_counter() - started, 3), "build_unchanged": identity == build_identity()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run")
    parser.add_argument("mode", choices=("live", "offline", "replay", "outage"))
    parser.add_argument("fixtures", nargs="+", choices=tuple(FIXTURES))
    parser.add_argument("--slides", type=int, nargs="+")
    args = parser.parse_args()
    for fixture in args.fixtures:
        generate(args.run, fixture, args.mode, set(args.slides) if args.slides else None)
