"""Create the synthetic holdout and audit existing and new PowerPoint narration captures."""
import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from random import Random

from fastapi.testclient import TestClient
from pptx import Presentation

from src.api.workbench import app
from src.voice_generator.src.voice_engine import presentation as p
from tests.benchmarks.narration_readiness import FIXTURES, HISTORY, ROOT, build_identity, recorded, write
from tests.benchmarks.presenter_phase5 import image_slide, panels, table, text
from tests.test_powerpoint_voice import _post
from tests.test_semantic_teaching_plan_phase3 import deck_bytes

OUT = ROOT / "phase5a"


def create_dense_fixture():
    path = FIXTURES["dense"]
    path.parent.mkdir(parents=True, exist_ok=True)
    deck = Presentation()
    text(deck, "Community theatre equipment handover", "This orientation prepares volunteer crews for equipment handover.")
    panels(deck, "Sound desk limits and handover duties", [
        ("Output limits", ["Keep the monitor level at or below 76 dB.",
                           "Keep the practice feed between 34 and 48 dB.",
                           "If a limit is exceeded, mute the feed and notify the sound lead."]),
        ("Independent duties", ["Record the desk identifier before handover.",
                                "The house manager checks the seating roster after the doors open."]),
    ])
    table(deck, "Equipment checks",
          [("Equipment", "Action", "Timing"), ("Loan headset", "Check the cable", "Before use"),
           ("Spare headset", "Check the cable", "Before use"), ("Relay pack", "Verify the battery charge", "Each Friday"),
           ("Adapter case", "Reconcile the adapter count", "At shift end")])
    table(deck, "Handover exceptions", [
        ("Condition", "Response"),
        ("If the stand latch is loose", "Tag the stand and notify the floor lead."),
        ("If the label is unreadable", "Set the case aside and tell the desk steward."),
    ])
    text(deck, "Stage access states",
         "Pending inspection means the case has been checked in and is waiting for an inspector.",
         "Cleared means the inspector has confirmed its condition and the steward has recorded the result.")
    text(deck, "Equipment records", "Use the Handover Checklist before issuing a kit.",
         "The Checkout Register lists the steward responsible for each open kit.")
    image_slide(deck, "Ticket desk layout", description="The west counter has the ticket scanner and the east counter has the collection tray.")
    text(deck, "Handover recap", "If the stand latch is loose, tag the stand and notify the floor lead.",
         "Record the desk identifier before handover.")
    with path.open("xb") as handle:
        handle.write(deck_bytes(deck))


def audit_previous():
    directory = ROOT / "phase4"
    published = json.loads((directory / "PAIRED_SCRIPTS.json").read_text(encoding="utf-8"))["pairs"]
    baseline = json.loads((directory / "BASELINE_METADATA.json").read_text(encoding="utf-8"))
    release = json.loads((directory / "RELEASE_METADATA.json").read_text(encoding="utf-8"))
    entries = []
    for name, capture in HISTORY.items():
        path = FIXTURES[name]
        with path.open("rb") as handle:
            deck = p.read_presentation(handle, path.name)
        assert deck.source_sha256 == baseline["fixtures"][name] == release["fixtures"][name]
        logs = recorded(name)
        pairs = [row for row in published if row["fixture"] == name]
        assert len(logs) == len(pairs) == len(deck.slides)
        for slide, pair in zip(deck.slides, pairs, strict=True):
            number = slide.slide_number
            assert (slide.title, number) == (pair["title"], pair["slide"])
            for side in ("baseline", "final"):
                evidence = pair[side]
                if "source_sha256" in evidence:
                    assert evidence["source_sha256"] == deck.source_sha256
                assert evidence["diagnostics"]["slide_id"] == f"slide-{number:03d}"
                assert evidence["title"] == slide.title
            assert logs[number] == pair["final"]
        entries.append({"fixture": name, "capture": capture, "slides": len(pairs), "hash": deck.source_sha256,
                        "baseline_has_row_hashes": all("source_sha256" in row["baseline"] for row in pairs),
                        "run_specific_build_identity": None})
    write(OUT / "phase4-audit.json", {
        "mapping": entries, "phase3_worktree_metadata": baseline["tracked_worktree_diff_sha256"],
        "later_phase4_release_metadata": release["tracked_worktree_diff_sha256"], "recorded_head": release["baseline_head"],
        "run_provenance_limitation": "Phase 4 JSONL files bind the deck, not the revision or dirty source tree. The later release metadata cannot identify the two historical captures.",
        "capture_hashes": {path.name: sha256(path.read_bytes()).hexdigest() for path in directory.iterdir()
                           if path.suffix in {".jsonl", ".md", ".json"}},
        "status": recorded("pilot")[9], "receiver_limits": recorded("holdout")[4], "revenue": recorded("holdout")[6],
    })


def company_decks():
    """Exercise actual local upload endpoints and save structural metadata only."""
    company_paths = {
        "engineering_workbench": Path("output/visual_training_visual_lessons/SOP-ENG-047_VISUAL_TRAINING.pptx"),
        "warehouse_workbench": Path("output/visual_training_visual_lessons/SOP-WH-082_VISUAL_TRAINING.pptx"),
    }
    supplied = list(Path("inuput").glob("*.pptx"))
    if len(supplied) == 1:
        company_paths["engineering_supplied"] = supplied[0]
    output = {}
    with TestClient(app) as client:
        for key, path in company_paths.items():
            if not path.is_file():
                output[key] = {"blocked": "File unavailable"}
                continue
            data = path.read_bytes()
            reply = _post(client, "preview", data, {"narration_mode": "deterministic", "allow_external_llm": False})
            reply.raise_for_status()
            result = reply.json()
            assert result["source_sha256"] == sha256(data).hexdigest()
            records = []
            original = Presentation(BytesIO(data))
            for slide in result["slides"]:
                shapes = list(p._native_shape_anchors(original.slides[slide["slide_number"] - 1].shapes))
                decorative = sum(p._decorative_shape(shape) for shape, _ in shapes)
                evidence = slide["evidence"]
                kind_counts = Counter(item["kind"] for item in evidence)
                unresolved = [item for item in evidence if item["kind"] == "visual" and not item["text"]]
                described = [item for item in evidence if item["kind"] == "visual" and item["text"]]
                pictures = []
                for shape, anchor in shapes:
                    if getattr(shape.shape_type, "name", "") != "PICTURE":
                        continue
                    image = shape.image
                    pictures.append({"shape_id": anchor.shape_id, "dimensions_pixels": image.size,
                                     "encoding": image.ext, "sha256": sha256(image.blob).hexdigest(),
                                     "decorative": p._decorative_shape(shape)})
                records.append({
                    "slide": slide["slide_number"], "status": slide["narration_status"], "evidence": dict(kind_counts),
                    "required_facts": len(slide["plan"]["required_spoken_fact_ids"]),
                    "planned_claims": len((slide["plan"]["writing_plan"] or {}).get("claims", [])),
                    "explicitly_decorative_shapes": decorative, "pictures": pictures,
                    "accessible_visual_ids": [item["evidence_id"] for item in described],
                    "unresolved_visuals": [{"evidence_id": item["evidence_id"], "anchor": item["anchor"]} for item in unresolved],
                    "native_charts": [{"types": chart["kinds"], "has_unresolved_data": bool(chart["unresolved_reason"])}
                                      for chart in slide["native_charts"]],
                    "image_only": bool(unresolved and pictures and not slide["plan"]["required_spoken_fact_ids"]),
                    "issue_codes": [issue["code"] for issue in slide["issues"]],
                })
            output[key] = {"source_sha256": result["source_sha256"], "slides": len(records),
                           "statuses": dict(Counter(row["status"] for row in records)), "visual_findings": records}
    write(OUT / "company-local-upload.json", {"build": build_identity(), "mode": "Local deterministic API upload", "decks": output})


def final_report():
    runs = {}
    cost = {}
    for manifest in sorted(OUT.glob("*/*/manifest.json")):
        folder = manifest.parent
        summary = folder / "summary.json"
        key = folder.relative_to(OUT).as_posix()
        runs[key] = {
            **json.loads(manifest.read_text(encoding="utf-8")),
            "summary": json.loads(summary.read_text(encoding="utf-8")) if summary.exists() else None,
        }
        log = folder / "slides.jsonl"
        if not log.exists():
            continue
        rows = list(map(json.loads, log.read_text(encoding="utf-8").splitlines()))
        calls = Counter()
        stage_tokens = {}
        unresolved = []
        for row in rows:
            d = row["diagnostics"]
            for key_name in ("generation_attempts", "review_attempts", "quality_review_attempts", "planning_calls",
                             "provider_http_attempts", "total_tokens"):
                calls[key_name] += d.get(key_name) or 0
            for call in row["requests"]:
                calls["request_text_chars"] += call["prompt_chars"] + call["schema_chars"] + call["payload_chars"]
            for stage, tokens in d.get("tokens_by_stage", {}).items():
                stage_tokens.setdefault(stage, Counter()).update(tokens)
            if row["status"] not in {"ready", "skipped"}:
                unresolved.append({"slide": row["number"], "status": row["status"], "reason": d["reason_code"],
                                   "issue_codes": [issue["code"] for issue in row["issues"]]})
        cost[key] = {"mode": runs[key]["mode"], "calls": dict(calls), "stage_tokens": stage_tokens,
                     "elapsed_seconds": rows[-1]["elapsed_seconds"] if rows else None,
                     "unresolved": unresolved, "error_rate": len(unresolved) / len(rows) if rows else None,
                     "pending": runs[key].get("requested", runs[key]["slides"]) - len(rows)}
    write(OUT / "run-manifest.json", runs)
    write(OUT / "cost-timing-and-errors.json", cost)
    frozen = [runs.get(f"frozen-live/{name}") for name in FIXTURES]
    if all(run and run["summary"] for run in frozen):
        first = frozen[0]
        assert all((run["build"], run["options"], run["provider"], run["model"], run["endpoint_sha256"])
                   == (first["build"], first["options"], first["provider"], first["model"], first["endpoint_sha256"])
                   and run["summary"]["build_unchanged"] for run in frozen)
    matched_replay = {}
    for name in HISTORY:
        captures = []
        for run in ("baseline-recorded", "frozen-replay"):
            log = OUT / run / name / "slides.jsonl"
            if log.exists():
                captures.append({row["number"]: row for row in map(json.loads, log.read_text(encoding="utf-8").splitlines())})
        if len(captures) != 2:
            continue
        before, after = captures
        matched = [number for number in before if before[number]["signed"] and after[number]["signed"]
                   and before[number]["script"] == after[number]["script"]]
        comparison = {"matching_slides": matched}
        for label, rows in (("baseline", before), ("frozen", after)):
            requests = [call for number in matched for call in rows[number]["requests"]]
            comparison[label] = {"calls": len(requests),
                                 "request_chars": sum(call[key] for call in requests
                                                      for key in ("prompt_chars", "schema_chars", "payload_chars"))}
        matched_replay[name] = comparison
    write(OUT / "matched-replay-overhead.json", matched_replay)
    pairs = []
    for name in HISTORY:
        before = recorded(name)
        log = OUT / "frozen-live" / name / "slides.jsonl"
        after = {row["number"]: row for row in map(json.loads, log.read_text(encoding="utf-8").splitlines())} if log.exists() else {}
        for number, row in before.items():
            current = after.get(number)
            if current:
                assert (current["slide_id"], current["title"]) == (row["diagnostics"]["slide_id"], row["title"])
            pairs.append({"fixture": name, "number": number, "source_sha256": row["source_sha256"], "before": row, "after": current})
    write(OUT / "matched-scripts-and-coverage.json", pairs)
    side_by_side = ["# Original and Phase 5A narration", "",
                    "The original scripts are the published Phase 4 captures. The new scripts come from the frozen Phase 5A live run.", ""]
    for row in pairs:
        previous = row["before"]
        current = row["after"]
        side_by_side.extend([
            f"## {row['fixture'].title()} {row['number']}. {previous['title']}", "",
            f"**Phase 4 selected ({previous['status']})**", "", f"> {previous['script']}", "",
        ])
        if current:
            draft = current["attempts"][0]["original_script"] if current["attempts"] else None
            side_by_side.extend([
                "**Phase 5A first draft**", "", f"> {draft or '[Unavailable]'}", "",
                f"**Phase 5A selected ({current['status']})**", "", f"> {current['script'] or '[Unavailable]'}", "",
            ])
        else:
            side_by_side.extend(["Phase 5A has no completed candidate for this slide.", ""])
    (OUT / "side-by-side.md").write_text("\n".join(side_by_side), encoding="utf-8")
    comparisons = []
    key = {}
    rng = Random(5147)
    matched = [row for row in pairs if row["after"] and row["after"]["script"]]
    rng.shuffle(matched)
    for index, row in enumerate(matched, 1):
        left, right = ["before", "after"] if rng.randrange(2) else ["after", "before"]
        case = f"Case {index:02d}"
        key[case] = {"fixture": row["fixture"], "slide": row["number"], "A": left, "B": right}
        comparisons.append({"case": case, "A": row[left]["script"], "B": row[right]["script"],
                            "source": [fact["text"] for fact in row["after"]["source_evidence"] if fact["role"] == "instruction"]})
    write(OUT / "blinded.json", comparisons)
    write(OUT / "blinded-key.json", key)
    review = ["# Blinded narration review", "",
              "Check source fidelity, roles, timing, contrasts and conditions. Then assess ease of listening and repetition.", ""]
    for row in comparisons:
        review.extend([f"## {row['case']}", "", "Source evidence", "",
                       *[f"- {fact}" for fact in row["source"]], "",
                       "**A**", "", f"> {row['A']}", "", "**B**", "", f"> {row['B']}", ""])
    (OUT / "blinded.md").write_text("\n".join(review), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=("fixture", "audit", "local", "report"))
    choice = parser.parse_args().step
    {"fixture": create_dense_fixture, "audit": audit_previous, "local": company_decks, "report": final_report}[choice]()
