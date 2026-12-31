"""Run frozen narration fixtures and inspect company visuals within the local workspace."""
import argparse
from collections import Counter
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
from statistics import mean, median
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree

from fastapi.testclient import TestClient
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
import pymupdf

from src.api.workbench import app
from src.voice_generator.src.core.config import Settings
from src.voice_generator.src.voice_engine import presentation as p
from src.voice_generator.src.voice_engine.visual_evidence import visual_labels
from tests.benchmarks.narration_readiness import FIXTURES, build_identity, digest, generate, write
from tests.benchmarks.narration_readiness_audio import sample_provider
from tests.benchmarks.phase5a1_audit import OUT
from tests.benchmarks.presenter_phase5 import text
from tests.test_powerpoint_voice import _post, presenter_draft
from tests.test_semantic_teaching_plan_phase3 import deck_bytes
from tests.test_phase5a1_narration import edge, node

PREVIOUS = OUT.parent / "phase5a"
REGRESSION = ("pilot", "holdout", "dense")
UNSEEN_LIVE = ("human-resources", "research", "warehouse")
DEVELOPMENT = "decision-analogue"
DECORATIVE = "decorative-analogue"
COMPANY = {
    "engineering_workbench": Path("output/visual_training_visual_lessons/SOP-ENG-047_VISUAL_TRAINING.pptx"),
    "warehouse_workbench": Path("output/visual_training_visual_lessons/SOP-WH-082_VISUAL_TRAINING.pptx"),
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(folder):
    path = folder / "slides.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def run_synthetic(run, mode, names, numbers=None):
    reserved = read(OUT / "PHASE5A_GAP_MATRIX.json")["reserved"]
    for name in names:
        path = FIXTURES.get(name, OUT / "fixtures" / f"{name}.pptx")
        if name == DEVELOPMENT and not path.is_file():
            deck = Presentation()
            slide = text(deck, "Museum catalog disposition")
            origin = node(slide, "Catalog assessment")
            for index, (label, action) in enumerate((("Display", "File the exhibit card"),
                                                      ("Reserve", "Notify the collection steward"),
                                                      ("Return", "Record the lender ID")), 1):
                edge(slide, origin, node(slide, action, 4, index), label)
            text(deck, "Gallery admission", "Check the group balance before entry. If the requirement is unmet, hold the booking and notify the guide.")
            path.write_bytes(deck_bytes(deck))
        if name == DECORATIVE and not path.is_file():
            deck = Presentation()
            slide = text(deck, "Municipal service desk", "The host issues a visitor pass. Return the pass to the host before departure.")
            image = BytesIO()
            Image.new("RGBA", (48, 48), (70, 100, 130, 120)).save(image, format="PNG")
            picture = slide.shapes.add_picture(BytesIO(image.getvalue()), Inches(8), Inches(.2), Inches(.4), Inches(.4))
            picture._element.xpath("./p:nvPicPr/p:cNvPr")[0].set("descr", "Decorative graphic")
            path.write_bytes(deck_bytes(deck))
        if name not in {*FIXTURES, DEVELOPMENT, DECORATIVE} and digest(path.read_bytes()) != reserved[path.name]:
            raise ValueError("A reserved fixture changed after the baseline freeze")
        generate(run, name, mode, numbers, evidence_root=OUT, fixture=path)


def audit_image(shape, ocr_executable, native_words):
    image = shape.image
    record = {"shape_id": shape.shape_id, "sha256": digest(image.blob), "pixel_dimensions": image.size,
              "encoding": image.ext, "nondefault_alt": bool(visual_labels(shape)), "ocr_status": "unavailable"}
    if not ocr_executable:
        return record
    try:
        with Image.open(BytesIO(image.blob)) as pixels:
            if pixels.width * pixels.height > 16_000_000:
                record["ocr_status"] = "image_exceeds_local_audit_budget"
                return record
            rgba = pixels.convert("RGBA")
            alpha = rgba.getchannel("A").histogram()
            record["transparent_pixel_percent"] = round(100 * alpha[0] / (pixels.width * pixels.height), 2)
            base = Image.new("RGBA", pixels.size, "white")
            base.alpha_composite(rgba)
            base.thumbnail((1800, 1800))
            buffer = BytesIO()
            base.convert("RGB").save(buffer, format="PNG")
        response = subprocess.run([ocr_executable, "stdin", "stdout", "--psm", "11"],
                                  input=buffer.getvalue(), capture_output=True, timeout=12, check=True)
        rendered = response.stdout.decode("utf-8", errors="replace")
        words = set(re.findall(r"\b[\w-]{3,}\b", rendered.casefold()))
        record.update({"ocr_status": "completed", "recognized_distinct_words": len(words),
                       "recognized_words_also_native": len(words & native_words),
                       "document_cues": sorted(words & {"signature", "form", "date", "checklist", "approved", "page"}),
                       "visual_type": "document_or_text_image" if len(words) >= 12 else "image_with_unresolved_contents"})
    except (OSError, ValueError, subprocess.SubprocessError):
        record["ocr_status"] = "failed_or_timed_out"
    return record


def audit_company(reuse_visuals=False):
    before = read(PREVIOUS / "company-local-upload.json")["decks"]
    supplied_hash = before["engineering_supplied"]["source_sha256"]
    supplied = next(path for path in Path("inuput").glob("*.pptx") if digest(path.read_bytes()) == supplied_hash)
    possible = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")
    ocr = shutil.which("tesseract") or (str(possible) if possible.is_file() else None)
    office = shutil.which("soffice") or "C:/Program Files/LibreOffice/program/soffice.exe"
    findings = {}
    previous_path = OUT / "COMPANY_PRESENTATION_VALIDATION.json"
    previous = read(previous_path)["decks"] if reuse_visuals and previous_path.is_file() else {}
    with TestClient(app) as client:
        for name, path in {**COMPANY, "engineering_supplied": supplied}.items():
            data = path.read_bytes()
            original = Presentation(BytesIO(data))
            reply = _post(client, "preview", data, {"narration_mode": "deterministic", "allow_external_llm": False}, path.name)
            reply.raise_for_status()
            result = reply.json()
            assert result["source_sha256"] == before[name]["source_sha256"]
            assert len(result["slides"]) == before[name]["slides"]
            held = {row["slide"] for row in before[name]["visual_findings"] if row["unresolved_visuals"]}
            earlier = previous.get(name, {})
            cached_rows = {row["slide"]: row for row in earlier.get("previously_held_slides", [])} if (
                earlier.get("source_sha256") == result["source_sha256"]) else {}
            rendered = ({number: row.get("rendered_slide") for number, row in cached_rows.items()} if cached_rows
                        else inspect_company_render(data, held, office))
            records = []
            for slide in result["slides"]:
                number = slide["slide_number"]
                if number not in held:
                    continue
                raw = original.slides[number - 1]
                local = {item["shape_id"]: item for item in slide["pictures"]}
                native = [item for item in slide["evidence"] if item["kind"] != "visual"]
                words = set(re.findall(r"\b[\w-]{3,}\b", " ".join(item["text"] for item in native).casefold()))
                pictures = []
                for shape, _ in p._native_shape_anchors(raw.shapes):
                    if getattr(shape.shape_type, "name", "") != "PICTURE":
                        continue
                    asset_hash = digest(shape.image.blob)
                    cached = next((image for image in cached_rows.get(number, {}).get("pictures", [])
                                   if image["sha256"] == asset_hash and image["shape_id"] == shape.shape_id), None)
                    observed = dict(cached) if cached else audit_image(shape, ocr, words)
                    observed["local_classification"] = local.get(shape.shape_id)
                    pictures.append(observed)
                records.append({
                    "slide": number, "title": slide["title"], "before": "needs_attention",
                    "local_status": slide["narration_status"], "native_evidence": dict(Counter(item["kind"] for item in native)),
                    "visual_count": len(pictures),
                    "pictures": pictures, "issues": [issue["code"] for issue in slide["issues"]],
                    "rendered_slide": rendered.get(number, rendered.get("error")),
                    "unresolved_evidence": [item["evidence_id"] for item in slide["evidence"] if item["kind"] == "visual" and not item["text"]],
                    "followup": ("Verify the visual's instructional details or mark confirmed decoration in the source."
                                 if slide["needs_description"] else None),
                })
            findings[name] = {
                "source_sha256": result["source_sha256"], "slides": len(result["slides"]),
                "baseline_statuses": before[name]["statuses"],
                "local_statuses": dict(Counter(slide["narration_status"] for slide in result["slides"])),
                "render_and_ocr_reused_for_identical_bytes": bool(cached_rows),
                "previously_held_slides": records, "external_ai": "unverified",
            }
            occurrences = Counter(picture["sha256"] for row in records for picture in row["pictures"])
            for row in records:
                for picture in row["pictures"]:
                    picture["appearances_among_held_slides"] = occurrences[picture["sha256"]]
    report = {"build": build_identity(), "mode": "local upload and local OCR audit",
              "ocr": "Tesseract" if ocr else "unavailable", "decks": findings}
    write(OUT / "COMPANY_PRESENTATION_VALIDATION.json", report)
    write(OUT / "VISUAL_EVIDENCE_BEFORE_AFTER.json", {
        "baseline": before, "after": findings, "note": "OCR strings were excluded. Text recognition informs the visual audit only.",
    })


def inspect_company_render(data: bytes, numbers: set[int], executable: str):
    """Render read-only copies locally and retain metrics, never slide pixels or document text."""
    if not Path(executable).is_file():
        return {"error": "Local renderer unavailable"}
    with TemporaryDirectory(prefix="visual-audit-", dir=OUT) as directory:
        path = Path(directory).resolve()
        (path / "deck.pptx").write_bytes(data)
        command = [executable, f"-env:UserInstallation={(path / 'profile').as_uri()}", "--headless",
                   "--convert-to", "pdf", "--outdir", str(path), str(path / "deck.pptx")]
        try:
            subprocess.run(command, capture_output=True, timeout=90, check=True)
            with pymupdf.open(path / "deck.pdf") as pdf:
                return {number: {"page_image_blocks": len(pdf[number - 1].get_image_info()),
                                 "embedded_text_words": len(pdf[number - 1].get_text("words"))}
                        for number in sorted(numbers) if 1 <= number <= len(pdf)}
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            return {"error": "Local rendering unavailable or exceeded its budget"}


def audio():
    fixture = Presentation()
    text(fixture, "Badge handoff", "The field office issues the orange ALG badge.", "Arrive at 3 PM.")
    data = deck_bytes(fixture)
    out = OUT / "audio"
    out.mkdir(exist_ok=True)
    with TestClient(app) as client:
        recordings = [sample_provider(client, data, name, out) for name in ("kokoro_onnx", "piper_tts")]
    write(OUT / "AUDIO_VALIDATION.json", {"providers": recordings, "listener_assessed": False,
                                         "narration": "Simulated writer and actual local engines"})


def replay_failures():
    cases = [
        ("holdout", "holdout", 7, PREVIOUS / "frozen-live" / "holdout", 0),
        ("dense", "dense", 2, PREVIOUS / "frozen-live" / "dense", 0),
        ("research_rank", "research", 1, OUT / "frozen-live" / "research", 1),
        ("research_punctuation", "research", 1, OUT / "release-live" / "research", 1),
        ("research_static_construction", "research", 1, OUT / "verified-live" / "research", 1),
    ]
    results = {}
    for case, name, number, log, attempt in cases:
        recorded = next(row for row in rows(log) if row["number"] == number)
        original = recorded["attempts"][attempt]["original_script"]
        fixture = FIXTURES.get(name, OUT / "fixtures" / f"{name}.pptx")
        with fixture.open("rb") as handle:
            source = p.read_presentation(handle, fixture.name)
        calls = []

        def provider(settings, instructions, payload, schema):
            calls.append(schema.__name__)
            if schema is p.PresenterDraft:
                return presenter_draft(payload, original)
            if schema is p.SemanticReview:
                return schema(findings=[], coverage=[
                    {"fact_id": fact["fact_id"], "excerpts": list(payload["script_passages"])}
                    for fact in payload["evidence"]
                ])
            return schema(findings=[])

        options = p.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True,
                                               slide_number=number, include_rejected_draft=True)
        with patch.object(p, "request_narration_json", provider):
            slide, = p.preview_presentation(source, options, Settings(_env_file=None, llm_api_key="fixture")).slides
        results[case] = {"slide": number, "source_sha256": source.source_sha256, "seeded_candidate": original,
                         "selection": slide.diagnostics.selection_reason, "signed": bool(slide.instructor_review),
                         "script": slide.script, "status": slide.narration_status, "simulated_calls": calls,
                         "attempts": [item.model_dump(mode="json") for item in slide.draft_attempts]}
    write(OUT / "RECORDED_FAILURE_REPLAY.json", {"build": build_identity(), "mode": "Recorded writer and simulated reviews",
                                                "results": results})


def report():
    manifests = {}
    cost = {}
    readiness = {}
    for path in sorted(OUT.glob("*/*/manifest.json")):
        folder = path.parent
        key = folder.relative_to(OUT).as_posix()
        summary = read(folder / "summary.json") if (folder / "summary.json").is_file() else None
        manifests[key] = {**read(path), "summary": summary}
        captures = rows(folder)
        if not captures:
            continue
        elapsed = [row["diagnostics"]["elapsed_ms"] for row in captures]
        if summary:
            costs = summary["calls"]
        else:
            diagnostic_fields = {"writer": "generation_attempts", "source_review": "review_attempts",
                                 "delivery_review": "quality_review_attempts", "planning": "planning_calls",
                                 "http_attempts": "provider_http_attempts", "reported_tokens": "total_tokens"}
            costs = {key: sum(row["diagnostics"].get(field) or 0 for row in captures)
                     for key, field in diagnostic_fields.items()}
        calls = sum(costs.get(stage, 0) for stage in ("writer", "source_review", "delivery_review", "planning"))
        cost[key] = {**costs, "stage_tokens": summary.get("reported_tokens_by_stage") if summary else None,
                     "average_slide_ms": mean(elapsed), "median_slide_ms": median(elapsed), "slide_ms": elapsed,
                     "elapsed_seconds": captures[-1]["elapsed_seconds"], "external_visual_calls": 0,
                     "observed_rows_only": summary is None,
                     "transport_retries": max(0, costs.get("http_attempts", 0) - calls),
                     "local_repairs": sum(row["diagnostics"]["local_repair_attempts"] for row in captures)}
        requested = manifests[key].get("requested", manifests[key]["slides"])
        instructional = requested - sum(row["status"] == "skipped" for row in captures)
        signed = sum(row["signed"] for row in captures)
        readiness[key] = {"slides": requested, "visited": len(captures),
                          "signed": sum(row["signed"] for row in captures),
                          "instructional_completion_percent": round(signed / instructional * 100, 2)
                          if instructional and manifests[key]["mode"] == "live" else None,
                          "first_draft": sum(row["diagnostics"]["selection_reason"] == "first_verified" for row in captures),
                          "after_repair": sum(row["signed"] and (row["diagnostics"]["selection_reason"] or "").startswith("verified_")
                                              for row in captures),
                          "skipped": sum(row["status"] == "skipped" for row in captures),
                          "pending": requested - len(captures),
                          "unresolved": [{"slide": row["number"], "reason": row["diagnostics"]["reason_code"],
                                          "issues": [issue["code"] for issue in row["issues"]]}
                                         for row in captures if row["status"] not in {"ready", "skipped"}],
                          "complete": bool(summary and summary["complete_ai_deck"]),
                          "mode": manifests[key]["mode"]}
    final = [manifest for key, manifest in manifests.items() if key.startswith("freeze-live/")]
    if final:
        keys = ("build", "model", "provider", "endpoint_sha256", "options")
        assert all(all(run[key] == final[0][key] for key in keys) for run in final)
        assert all(run["summary"]["build_unchanged"] for run in final if run["summary"])
    write(OUT / "FINAL_RUN_MANIFEST.json", manifests)
    baseline = read(PREVIOUS / "run-manifest.json")
    company_file = OUT / "COMPANY_PRESENTATION_VALIDATION.json"
    local_visual = {}
    if company_file.exists():
        for name, deck in read(company_file)["decks"].items():
            images = [image for row in deck["previously_held_slides"] for image in row["pictures"]]
            local_visual[name] = {"picture_inspections": len(images),
                                  "ocr_outcomes": dict(Counter(image["ocr_status"] for image in images)),
                                  "reused_for_identical_source": deck.get("render_and_ocr_reused_for_identical_bytes", False)}
    write(OUT / "CALL_TOKEN_AND_TIMING_TOTALS.json", {"runs": cost, "local_company_visual_audit": local_visual, "baseline": {
        name: {**baseline[f"frozen-live/{name}"]["summary"],
               "average_slide_ms": mean([row["diagnostics"]["elapsed_ms"] for row in rows(PREVIOUS / "frozen-live" / name)]),
               "median_slide_ms": median([row["diagnostics"]["elapsed_ms"] for row in rows(PREVIOUS / "frozen-live" / name)])}
        for name in REGRESSION
    }})
    release = [result for key, result in readiness.items() if key.startswith("freeze-live/")]
    total_instructional = sum(result["slides"] - result["skipped"] for result in release)
    write(OUT / "COMPLETE_DECK_READINESS.json", {
        "release_live": {
            "decks": len(release), "complete": sum(result["complete"] for result in release),
            "unresolved": sum(not result["complete"] for result in release),
            "complete_decks_percent": round(100 * sum(result["complete"] for result in release) / len(release), 2)
            if release else None,
            "instructional_slides": total_instructional, "signed": sum(result["signed"] for result in release),
            "instructional_slides_percent": round(100 * sum(result["signed"] for result in release) / total_instructional, 2)
            if total_instructional else None,
        },
        "runs": readiness,
    })
    reserved = set(read(OUT / "PHASE5A_GAP_MATRIX.json")["reserved"])
    write(OUT / "GENERIC_PRESENTATION_RESULTS.json", {key: value for key, value in readiness.items()
                                                      if key.startswith("freeze-domains/")
                                                      and key.split("/")[-1] + ".pptx" in reserved})
    write(OUT / "UNSEEN_HOLDOUT_RESULTS.json", {key: value for key, value in readiness.items()
                                               if key.split("/")[-1] in UNSEEN_LIVE})
    case_map = {"DECISION_NARRATION_RESULTS.json": ("holdout", 7), "CONDITION_SCOPE_RESULTS.json": ("dense", 2)}
    for output, (name, number) in case_map.items():
        write(OUT / output, {phase: [row for row in rows(folder) if row["number"] == number]
                             for phase, folder in {"phase5a": PREVIOUS / "frozen-live" / name,
                                                   "phase5a1_earlier": OUT / "frozen-live" / name,
                                                   "phase5a1": OUT / "freeze-live" / name,
                                                   "phase5a1_followup": OUT / "freeze-repeat" / name}.items()})
    pairs = []
    sections = ["# Phase 5A and 5A.1 frozen live scripts", ""]
    for name in REGRESSION:
        if current_manifest := manifests.get(f"freeze-live/{name}"):
            assert baseline[f"frozen-live/{name}"]["source_sha256"] == current_manifest["source_sha256"]
        earlier = rows(PREVIOUS / "frozen-live" / name)
        later = {row["number"]: row for row in rows(OUT / "freeze-live" / name)}
        for old in earlier:
            new = later.get(old["number"])
            assert not new or (old["slide_id"], old["title"]) == (new["slide_id"], new["title"])
            pairs.append({"deck": name, "slide": old["number"], "baseline": old, "final": new})
            sections.extend([f"## {name.title()} {old['number']}. {old['title']}", "",
                             f"**Phase 5A ({old['status']})**", "", f"> {old['script'] or '[No script]'}", "",
                             f"**Phase 5A.1 ({new['status'] if new else 'pending'})**", "",
                             f"> {(new or {}).get('script') or '[No script]'}", ""])
            if new and new["attempts"] and new["attempts"][0]["original_script"] != new["script"]:
                sections.extend(["**First Phase 5A.1 candidate**", "",
                                 f"> {new['attempts'][0]['original_script'] or '[No script]'}", ""])
    write(OUT / "BEFORE_AFTER_NARRATION.json", pairs)
    (OUT / "BEFORE_AFTER_NARRATION.md").write_text("\n".join(sections), encoding="utf-8")
    test_artifacts()


def test_artifacts():
    cases = {}
    for path in (OUT / "focused-freeze.xml", OUT / "phase5a1-cases.xml"):
        if not path.exists():
            continue
        for case in ElementTree.parse(path).iter("testcase"):
            cases[case.attrib["name"]] = "passed" if len(case) == 0 else case[0].tag

    def results(test):
        return [{"test": name, "result": result} for name, result in sorted(cases.items()) if test in name]

    actor = "test_reviewer_approval_cannot_override_protected_meaning"
    quantities = "test_local_accuracy_rejects_material_changes_with_cooperative_review"
    speech = "test_verification_rejects_mutated_speech_and_forged_trace"
    mutations = {
        "actor_reversal": actor,
        "pending_vs_completed": actor,
        "subject_object_reversal": actor,
        "responsibility_change": quantities,
        "permission_to_obligation": "test_permission_and_prohibition_are_protected_when_the_reviewer_passes",
        "description_to_instruction": "test_ordinary_actions_preserve_force_and_relationships",
        "removed_prohibition": "test_permission_and_prohibition_are_protected_when_the_reviewer_passes",
        "changed_recipient": quantities,
        "changed_threshold": quantities,
        "changed_comparison_operator": quantities,
        "missing_negative_sign": speech + "[negative_sign]",
        "changed_measurement_unit": quantities,
        "swapped_chart_periods": "test_chart_mutations_fail_even_with_untrustworthy_reviewer_coverage",
        "incorrect_chart_direction": "test_chart_mutations_fail_even_with_untrustworthy_reviewer_coverage",
        "incorrect_static_rank": "test_static_chart_rank_does_not_become_a_time_trend",
        "wrong_table_association": "test_table_period_and_subject_swaps_are_rejected",
        "changed_scope": "test_scope_repair_preserves_other_passages_and_rechecks",
        "missing_conditional_action": "test_holdout_unsafe_narration_rejected",
        "missing_exception": "test_holdout_unsafe_narration_rejected",
        "incorrect_branch": "test_three_way_decision_uses_explicit_actions_and_repairs_a_swapped_branch",
        "reversed_connector_direction": "test_branch_graph_uses_explicit_direction_nesting_and_convergence",
        "unsupported_chronology": "test_ordinary_actions_preserve_force_and_relationships",
        "incorrect_concurrency": "test_explicit_order_and_concurrency_can_be_recovered",
        "unsupported_cause": "test_holdout_unsafe_narration_rejected",
        "missing_identifier": quantities,
        "misclassified_visual": "test_picture_evidence_requires_supported_visual_signals",
        "repeat_with_added_qualifier": "test_repeated_relationship_with_a_new_condition_cannot_be_removed",
    }
    write(OUT / "NEGATIVE_MUTATION_COVERAGE.json", {label: results(test) for label, test in mutations.items()})
    write(OUT / "CONTENT_INVARIANCE_RESULTS.json", {
        "layouts": results("test_condition_invariance_through_the_pipeline"),
        "changed_facts": results("test_changed_numbers_units_and_actors_are_taken_from_current_source"),
        "formatting": results("test_renaming_reordering_and_restyling_preserve_the_control"),
    })
    transcripts = ("backend-full.txt", "backend-release.txt", "backend-final.txt", "backend-verified.txt",
                   "backend-freeze.txt", "focused-freeze.txt", "phase5a1-cases-grammar.txt", "browser-voice-release.txt",
                   "browser-voice-freeze.txt", "browser-workbench-freeze.txt", "frontend-build-freeze.txt", "diff-check.txt")
    report_lines = ["Phase 5A.1 regression results", ""]
    for name in transcripts:
        path = OUT / name
        if not path.exists():
            continue
        data = path.read_bytes()
        content = data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig",
                              errors="replace")
        summary = [line.strip() for line in content.splitlines()
                   if re.match(r"^\s*(?:\d+ (?:passed|failed)|Exit code)", line)]
        report_lines.extend([name, *(summary or ["No final result recorded in this transcript."]), ""])
    (OUT / "REGRESSION_TEST_RESULTS.txt").write_text("\n".join(report_lines), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("live", "offline", "company", "audio", "replay", "report"))
    parser.add_argument("--run")
    parser.add_argument("--names", nargs="+")
    parser.add_argument("--slides", type=int, nargs="+")
    parser.add_argument("--reuse-local-visuals", action="store_true")
    options = parser.parse_args()
    if options.mode in {"live", "offline"}:
        names = options.names or (REGRESSION + UNSEEN_LIVE + (DEVELOPMENT, DECORATIVE) if options.mode == "live"
                                  else tuple(Path(name).stem for name in read(OUT / "PHASE5A_GAP_MATRIX.json")["reserved"]))
        run_synthetic(options.run or ("freeze-live" if options.mode == "live" else "freeze-domains"),
                      options.mode, names, set(options.slides) if options.slides else None)
    elif options.mode == "company":
        audit_company(options.reuse_local_visuals)
    else:
        {"audio": audio, "replay": replay_failures, "report": report}[options.mode]()
