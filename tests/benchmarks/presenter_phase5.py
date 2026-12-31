"""Create synthetic PowerPoints and benchmark both presenter revisions using real providers."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from time import perf_counter
import wave
from zipfile import ZipFile

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "output" / "presenter-phase5"
FIXTURES = OUTPUT / "fixtures"


def text(deck, title, *paragraphs, layout=5):
    slide = deck.slides.add_slide(deck.slide_layouts[layout])
    slide.shapes.title.text = title
    slide.shapes.add_textbox(Inches(.65), Inches(1.55), Inches(8.7), Inches(3.6)).text = "\n".join(paragraphs)
    return slide


def table(deck, title, rows, intro=None):
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = title
    top = 1.6
    if intro:
        slide.shapes.add_textbox(Inches(.65), Inches(1.15), Inches(8.7), Inches(.45)).text = intro
        top = 1.9
    cells = slide.shapes.add_table(len(rows), len(rows[0]), Inches(.65), Inches(top), Inches(8.7), Inches(3.3)).table
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            cells.cell(row, column).text = value
    return slide


def panels(deck, title, columns):
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = title
    for index, (heading, lines) in enumerate(columns):
        x = Inches(.65 + index * 4.5)
        slide.shapes.add_textbox(x, Inches(1.45), Inches(4.1), Inches(.38)).text = heading
        slide.shapes.add_textbox(x, Inches(2), Inches(4.1), Inches(4)).text = "\n".join(lines)


def image_slide(deck, title, description=None, instruction=None):
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = title
    image = Image.new("RGB", (320, 160), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, 300, 140), outline="#102346", width=3)
    draw.rectangle((110, 45, 225, 115), fill="#315caa")
    raw = BytesIO()
    image.save(raw, format="PNG")
    raw.seek(0)
    shape = slide.shapes.add_picture(raw, Inches(1), Inches(2), width=Inches(5))
    if description:
        shape._element.nvPicPr.cNvPr.set("descr", description)
    if instruction:
        slide.shapes.add_textbox(Inches(.7), Inches(5), Inches(8), Inches(.8)).text = instruction


def create_fixtures():
    FIXTURES.mkdir(parents=True, exist_ok=True)
    decks = []
    deck = Presentation()
    text(deck, "Calibration bench orientation", "Learning objective: Carry out the bench verification before the afternoon run.",
         "Record the reference block identifier in the calibration log for each check.")
    text(deck, "Calibration verification sequence", "1. Confirm the fixture is empty.", "2. Seat the reference block in the guide.",
         "3. Record the display result in the calibration log.", "4. Remove the reference block after recording the result.")
    table(deck, "Reference block specifications", [("Component", "Acceptance", "Failure response"),
          ("Alignment pin", "Clearance from 18 to 24 mm", "If outside the range, suspend the check."),
          ("Spring gauge", "No more than 32 N", "If above the limit, notify the metrology lead."),
          ("Holding timer", "At least 45 seconds", "If below the limit, repeat the timer check.")])
    text(deck, "Calibration acceptance", "Keep the reference block seated during the check. Do not release the fixture unless the metrology lead approves.",
         "Record the approval in the calibration log before releasing the fixture.")
    decks.append(("01-technical-sop", deck, ["technical SOP", "ordered procedure", "technical specifications", "conditional approval"]))

    deck = Presentation()
    text(deck, "Visitor route safety", "Learning objective: Keep the marked visitor route clear during the open studio.",
         "Only floor marshals may remove a route barrier.")
    text(deck, "Obstructed visitor route", "If a crate blocks the marked route, stop visitor entry and inform the floor marshal immediately.",
         "Do not reopen the route until the floor marshal confirms it is clear.")
    table(deck, "Studio access decisions", [("Area", "Condition", "Required action"),
          ("Loading corridor", "Cart is moving", "Keep visitors behind the marked line."),
          ("Demonstration bay", "Tool cover is open", "Ask visitors to wait at the entrance.")])
    decks.append(("02-safety-training", deck, ["safety scope", "prohibition", "condition-response table"]))

    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(12), Inches(7.5)
    text(deck, "New colleague orientation", "Learning objective: Complete the first workday setup.",
         "The onboarding session covers access, the welcome meeting, and the buddy check-in.", layout=1)
    table(deck, "Onboarding responsibilities", [("Role", "Responsibility"),
          ("Office coordinator", "Issues temporary access badges."), ("Team manager", "Schedules the welcome meeting."),
          ("Buddy", "Shows the new colleague where shared supplies are kept.")])
    text(deck, "First-week handoff", "Before the welcome meeting ends, record the agreed next action in the onboarding log.",
         "If the buddy has not been assigned by Thursday, notify the team manager.")
    decks.append(("03-onboarding", deck, ["wide template", "HR", "responsibility matrix", "conditional handoff"]))

    deck = Presentation()
    text(deck, "Results in the service desk", "The March review tracks tickets resolved, renewal revenue, and completion on time.",
         "Resolved tickets exclude duplicates reopened in March.")
    table(deck, "Quarterly performance", [("Metric", "Quarter one", "Quarter two"),
          ("Renewal revenue", "$36,400", "$41,700"), ("Resolved tickets", "320", "380"),
          ("On-time completion", "84%", "91%"), ("Customer credits", "$4,100", "$3,600")])
    text(deck, "On-time completion", "On-time completion was 91% in quarter two.",
         "Summary: On-time completion was 91% in quarter two.",
         "The result excludes cases that were formally withdrawn.")
    panels(deck, "Finance and service interpretation", [
        ("Finance", ["Renewal revenue includes service renewals only.", "Customer credits are reported separately from renewal revenue."]),
        ("Service", ["A resolved ticket has a recorded resolution.", "A withdrawn ticket is excluded from on-time completion.",
                     "Only reopened duplicates are excluded from the resolved-ticket count."]),
    ])
    decks.append(("04-business-kpis", deck, ["business narrative", "financial and KPI table", "display repeat", "dense columns"]))

    deck = Presentation()
    text(deck, "Reference terminology", "A dispatch window is the interval between collection opening and the final handoff.",
         "An exception log stores the reason a dispatch window was missed and the name of the coordinator who reviewed the entry.")
    slide = table(deck, "Parcel categories", [("Shipment group", "Classification", "Required record"),
                  ("Local service", "Class Amber", "Daily route sheet"), ("Local service", "Class Jade", "Exception log"),
                  ("Partner service", "Class Birch", "Partner transfer sheet")])
    native = slide.shapes[-1].table
    native.cell(1, 0).merge(native.cell(2, 0))
    native.cell(1, 0).text = "Local service"
    text(deck, "Dispatch reference sheet", "Use the Dispatch Register to record the parcel identifier and the handoff timestamp in the same entry.",
         "Reference: dispatch record fields.")
    deck.slides[-1].notes_slide.notes_text_frame.text = "Use the entry timestamp from the handoff, rather than the collection opening time."
    decks.append(("05-definitions-reference", deck, ["definition", "merged table", "speaker notes", "reference slide"]))

    deck = Presentation()
    image_slide(deck, "Visitor entrance photo")
    image_slide(deck, "Pickup desk diagram", instruction="Collect the visitor card from the reception desk before entering the studio.")
    image_slide(deck, "Marked studio entry", description="A blue placard marks the visitor entrance.")
    deck.slides.add_slide(deck.slide_layouts[6])
    decks.append(("06-visual-evidence", deck, ["visual-only", "partially readable", "alt text", "blank slide"]))

    manifest = []
    for name, deck, categories in decks:
        path = FIXTURES / f"{name}.pptx"
        deck.save(path)
        manifest.append({"deck": name, "file": path.name, "slides": len(deck.slides), "categories": categories,
                         "sha256": sha256(path.read_bytes()).hexdigest()})
    (FIXTURES / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def run_benchmark(tree, label):
    from openai.resources.chat.completions import Completions

    sys.path.insert(0, str(tree))
    from src.voice_generator.src.core.config import Settings
    from src.voice_generator.src.voice_engine import presentation as engine

    settings = Settings(_env_file=ROOT / ".env")
    if not settings.llm_api_key.strip():
        raise RuntimeError("The configured narration provider has no API key.")
    model = getattr(settings, "narration_model", None) or settings.model_dump().get("openai_model")
    if not model:
        from dotenv import dotenv_values

        model = dotenv_values(ROOT / ".env").get("OPENAI_MODEL") or settings.llm_model
        settings = settings.model_copy(update={"llm_model": model})
    if not Path(engine.__file__).is_relative_to(tree):
        raise RuntimeError(f"Unexpected narration source path: {engine.__file__}")

    scope = ContextVar("phase5_usage", default=None)
    stage = ContextVar("phase5_stage", default="unknown")
    create = Completions.create
    request = engine.request_narration_json

    def measured_create(client, *args, **kwargs):
        calls = scope.get()
        start = perf_counter()
        reply = None
        try:
            reply = create(client, *args, **kwargs)
            return reply
        finally:
            if calls is not None:
                calls.append({"kind": stage.get(), "requested_model": kwargs.get("model"),
                              "returned_model": getattr(reply, "model", None),
                              "seconds": round(perf_counter() - start, 3),
                              "usage": reply.usage.model_dump(mode="json") if reply and reply.usage else None})

    def measured_request(settings, prompt, payload, response_model):
        token = stage.set(response_model.__name__)
        try:
            return request(settings, prompt, payload, response_model)
        finally:
            stage.reset(token)

    Completions.create = measured_create
    engine.request_narration_json = measured_request
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    sources = {entry["deck"]: engine.read_presentation(BytesIO((FIXTURES / entry["file"]).read_bytes()), entry["file"])
               for entry in manifest}

    def preview(item):
        name, number = item
        usage = []
        token = scope.set(usage)
        try:
            flags = {"single_slide_review": True, "include_rejected_draft": True}
            options = engine.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True, slide_number=number,
                                                        **{key: value for key, value in flags.items()
                                                           if key in engine.PresentationPreviewOptions.model_fields})
            slide, = engine.preview_presentation(sources[name], options, settings).slides
            result = slide.model_dump(mode="json", exclude={"instructor_review", "source_shapes"})
            result["receipt_issued"] = bool(slide.instructor_review)
            result["usage"] = usage
            result["deck"] = name
            result["instruction_evidence"] = [fact.model_dump(mode="json") for fact in engine.classify_presenter_sources(slide, "")
                                              if fact.role == "instruction"]
            print(label, name, number, slide.ai_status, len(usage), flush=True)
            return name, number, result, slide
        finally:
            scope.reset(token)

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(preview, [(name, slide.slide_number) for name, source in sources.items() for slide in source.slides]))
    capture = {"label": label, "provider": settings.llm_provider, "requested_model": model, "fixtures": manifest,
               "slides": [result for _, _, result, _ in results]}
    (OUTPUT / f"{label}.json").write_text(json.dumps(capture, ensure_ascii=False, indent=2), encoding="utf-8")
    if label == "current":
        run_audio(engine, settings, sources, results)


def run_audio(engine, settings, sources, results):
    from fastapi.testclient import TestClient
    from src.voice_generator.src.voice_engine import api

    app = api.voice_app
    app.dependency_overrides[api.get_settings] = lambda: settings
    artifacts = OUTPUT / "audio"
    artifacts.mkdir(exist_ok=True)
    records = []
    with TestClient(app) as client:
        for name, source in sources.items():
            slides = [slide for key, _, _, slide in results if key == name]
            filename = str(source.filename)
            file = (FIXTURES / filename).read_bytes()
            route = "/api/v1/voice/presentations/synthesize"
            audio_mode = "llm"
            if any(slide.script and not slide.instructor_review for slide in slides):
                audio_mode = "deterministic"
            ai_options = {"source_sha256": source.source_sha256, "review_confirmed": True, "narration_mode": "llm",
                          "scripts": {slide.slide_number: slide.script for slide in slides},
                          "instructor_reviews": {slide.slide_number: slide.instructor_review for slide in slides if slide.instructor_review}}

            def post(options):
                return client.post(route, files={"file": (filename, file)}, data={"options": json.dumps(options)})

            approval_reject = post({**ai_options, "review_confirmed": False}).status_code
            fallback_reject = post(ai_options).status_code if audio_mode == "deterministic" else None
            if audio_mode == "deterministic":
                slides = engine.preview_presentation(source, engine.PresentationPreviewOptions(), settings).slides
            options = {**ai_options, "narration_mode": audio_mode, "include_mp3": True,
                       "scripts": {slide.slide_number: slide.script for slide in slides},
                       "instructor_reviews": {slide.slide_number: slide.instructor_review for slide in slides if slide.instructor_review}}
            providers = ["kokoro_onnx", "piper_tts"] if name in {"03-onboarding", "06-visual-evidence"} else ["kokoro_onnx"]
            for provider in providers:
                response = post({**options, "provider_id": provider})
                entry = {"deck": name, "provider": provider, "mode": audio_mode, "approval_reject": approval_reject,
                         "fallback_reject": fallback_reject, "synthesis": response.status_code}
                if response.is_success:
                    entry.update(verify_audio(client, response.json(), artifacts / f"{name}-{provider}.zip"))
                else:
                    entry["detail"] = response.text
                print("audio", entry, flush=True)
                records.append(entry)
                (OUTPUT / "audio.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def verify_audio(client, result, path):
    root = f"/api/v1/voice/jobs/{result['job_id']}"
    content = client.get(f"{root}/bundle")
    content.raise_for_status()
    path.write_bytes(content.content)
    manifest = result["narration_manifest"]
    timing = result["audio_timing_manifest"]
    segments = timing["segment_timings"]
    assert len(segments) == len(manifest["segments"])
    assert all(item["end_ms"] - item["start_ms"] == item["duration_ms"] > 0 for item in segments)
    assert all(left["end_ms"] <= right["start_ms"] for left, right in zip(segments, segments[1:]))
    assert abs(segments[-1]["end_ms"] - manifest["total_duration_ms"]) <= 2
    with ZipFile(BytesIO(content.content)) as archive:
        names = set(archive.namelist())
        wav_bytes = archive.read(manifest["combined_wav_path"])
        with wave.open(BytesIO(wav_bytes)) as wav:
            duration = round(wav.getnframes() * 1000 / wav.getframerate())
            sample_rate = wav.getframerate()
        assert abs(duration - manifest["total_duration_ms"]) <= 2
        assert manifest["combined_mp3_path"] in names
        assert archive.read(manifest["combined_mp3_path"]).startswith(b"ID3")
        assert all(item["audio_wav_path"] in names and item["audio_mp3_path"] in names for item in manifest["segments"])
        assert len(timing["slide_timings"]) == len({item["slide_number"] for item in manifest["segments"]})
        assert all(slide["segment_ids"] for slide in timing["slide_timings"])
    audio = client.get(f"{root}/audio/combined")
    audio.raise_for_status()
    assert audio.content == wav_bytes
    return {"sample_rate": sample_rate, "duration_ms": duration, "segments": len(manifest["segments"]),
            "timed_slides": len(timing["slide_timings"]), "bundle": path.name, "formats": ["wav", "mp3"]}


def audit_approved_source(pdf, package_path, deck):
    sys.path.insert(0, str(ROOT))
    from src.core.schemas import IntermediateJSONPackage
    from src.ingestion.parser import parse_sop_pdf_with_pdf_reader
    from src.validation.source_grounding_gate import validate_source_grounding
    from src.voice_generator.src.core.config import Settings
    from src.voice_generator.src.voice_engine import presentation as engine

    package_bytes = package_path.read_bytes()
    package = IntermediateJSONPackage.model_validate_json(package_bytes)
    parsed = parse_sop_pdf_with_pdf_reader(pdf, assets_output_dir=OUTPUT / "source-audit-assets")
    if parsed.quality_report.source_sha256 != package.document_metadata.source_sha256:
        raise ValueError("The PDF digest does not match the saved source package.")
    grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                         verify_claims=True, verify_sequence=True)
    source = engine.read_presentation(BytesIO(deck.read_bytes()), deck.name)
    data = {"sop": package.document_metadata.sop_id, "source_approval": package.review_status.approval_status,
            "source_training_eligible": package.review_status.is_training_eligible, "pdf_hash_matches": True,
            "grounding": grounding.model_dump(mode="json"), "slides": len(source.slides)}
    report_file = package_path.with_name("VALIDATION_REPORT.json")
    trace_file = package_path.with_name("TRACEABILITY_REPORT.json")
    if report_file.exists() and trace_file.exists():
        saved_report = json.loads(report_file.read_text(encoding="utf-8"))
        trace = json.loads(trace_file.read_text(encoding="utf-8"))
        data["saved_deck_audit"] = {
            "deck_hash_matches": source.source_sha256 == saved_report.get("pptx_sha256"),
            "trace_source_hash_matches": parsed.quality_report.source_sha256 == trace.get("source_sha256"),
            "validation_status": saved_report.get("validation_status"),
            "traced_requirements": len(trace["requirements"]),
            "verified_traces": sum(row["verified"] for row in trace["requirements"]),
        }
    try:
        source = engine.attach_approved_sop(source, package_bytes)
    except ValueError as exc:
        data["link_error"] = str(exc)
    else:
        data["linked_slides"] = sum(bool(slide.certified_facts) for slide in source.slides)
        data["covered_requirements"] = len({identifier for slide in source.slides for fact in slide.certified_facts for identifier in fact.req_ids})

    # Compare local readback for the offline audit without creating the missing source link.
    requirements = {item.req_id: item for module in package.modules for item in module.requirements if item.eligibility.include_in_ppt}
    preview = engine.preview_presentation(source, engine.PresentationPreviewOptions(), Settings(_env_file=None))
    data["readback"] = []

    def citation_key(citation):
        return citation.section, citation.page, citation.page_end or citation.page

    for slide in preview.slides:
        script_tokens = " ".join(engine._meaning_tokens(slide.script))
        refs = engine._source_requirements(slide)
        matching = [requirements[key] for key, citation in refs.items() if key in requirements
                    and citation_key(requirements[key].source) == citation_key(citation)]
        literal = [item.req_id for item in matching if " ".join(engine._meaning_tokens(item.statement)) in script_tokens]
        data["readback"].append({"slide": slide.slide_number, "title": slide.title, "status": slide.plan.accuracy_status,
                                 "matched_citations": [item.req_id for item in matching], "contiguous_statements": literal,
                                 "script": slide.script})
    (OUTPUT / "approved-source-audit.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(data["sop"], data["source_approval"], grounding.status, len(grounding.claim_evidence), data.get("linked_slides"),
          data.get("covered_requirements"), data.get("link_error", ""), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", action="store_true")
    parser.add_argument("--approved-source", nargs=3, type=Path, metavar=("PDF", "PACKAGE", "PPTX"))
    parser.add_argument("--tree", type=Path, default=ROOT)
    parser.add_argument("--label", default="current")
    args = parser.parse_args()
    if args.fixtures:
        create_fixtures()
    elif args.approved_source:
        audit_approved_source(*args.approved_source)
    else:
        run_benchmark(args.tree.resolve(), args.label)
