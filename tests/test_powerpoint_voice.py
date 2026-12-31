"""Verify the PPTX review flow with a native PowerPoint and predictable audio."""

from hashlib import sha256
from io import BytesIO
import json
import wave
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pymupdf
from pptx import Presentation
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Inches
import pytest

from src.api.workbench import app
from src.voice_generator.src.core.config import Settings, get_settings as get_voice_settings
from src.voice_generator.src.voice_engine import presentation
from src.voice_generator.src.voice_engine.api import get_standalone_voice_provider, workbench_voice_app
from src.voice_generator.src.voice_engine.providers import SynthesizedAudio
from src.voice_generator.src.voice_engine.contracts import PresenterCoverage
from src.voice_generator.src.voice_engine.presenter import SemanticReview, instruction_values, measurements, verify_fact_coverage
from src.voice_generator.src.voice_engine.contracts import PresenterFact


def presenter_draft(payload: dict, script: str) -> presentation.PresenterDraft:
    return presentation.PresenterDraft(
        spoken_explanation=script,
        teaching_plan={"learning_objective": payload["objective_hint"], "groups": [
            {"teaching_point": payload["objective_hint"], "evidence_ids": [fact["fact_id"] for fact in payload["evidence"]]},
        ]},
    )


def voice_presentation_fixture(*, single_slide: bool = False) -> bytes:
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    title = slide.shapes.add_textbox(Inches(.6), Inches(.4), Inches(8), Inches(.5))
    title.name, title.text = "Slide_Title", "Cold transfer"
    group = slide.shapes.add_group_shape()
    group.shapes.add_textbox(Inches(.6), Inches(2), Inches(7), Inches(.5)).text = "2. Record the temperature in the transfer log."
    group.shapes.add_textbox(Inches(.6), Inches(1.5), Inches(7), Inches(.5)).text = "1. Transfer within 30 min."
    slide.notes_slide.notes_text_frame.text = (
        "Remind learners to keep the container sealed.\n"
        "M04-REQ-001 | Section 5.2, p. 2\n"
        "Source PDF SHA-256 " + "a" * 64
    )
    slide.shapes.add_textbox(Inches(.6), Inches(7), Inches(7), Inches(.3)).text = "Internal use only"

    if single_slide:
        out = BytesIO()
        deck.save(out)
        return out.getvalue()

    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Acceptance limits"
    table = slide.shapes.add_table(2, 3, Inches(.6), Inches(2), Inches(7), Inches(1)).table
    for row_index, values in enumerate((
        ("Parameter", "Limit", "Exception"),
        ("Temperature", "2–8°C", "If outside the range, quarantine the container."),
    )):
        for column_index, value in enumerate(values):
            table.cell(row_index, column_index).text = value
    slide.shapes.add_textbox(Inches(.6), Inches(7), Inches(7), Inches(.3)).text = "Internal use only"

    slide = deck.slides.add_slide(deck.slide_layouts[6])
    with pymupdf.open() as doc:
        page = doc.new_page(width=10, height=10)
        png = page.get_pixmap().tobytes("png")
    slide.shapes.add_picture(BytesIO(png), Inches(1), Inches(1))
    out = BytesIO()
    deck.save(out)
    return out.getvalue()


class TestTTS:
    __test__ = False
    provider_id = "kokoro_onnx"
    default_voice = "af_heart"
    license_spdx = "test fixture"

    def synthesize(self, text, *, voice_id, speed):
        pcm = sha256(text.encode()).digest() * 300
        return SynthesizedAudio(pcm, 24000, 200, voice_id)


@pytest.fixture
def voice_client(monkeypatch):
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_standalone_voice_provider, TestTTS)
    return TestClient(app)


def _post(client, path, deck, options, name="transfer.pptx"):
    return client.post(f"/api/v1/voice/presentations/{path}", data={"options": json.dumps(options)},
                       files={"file": (name, deck)})


def test_powerpoint_preview_review_and_slide_audio(voice_client):
    deck = voice_presentation_fixture()
    response = _post(voice_client, "preview", deck, {})
    assert response.is_success, response.text
    preview = response.json()
    assert preview["source_sha256"] == sha256(deck).hexdigest()
    first, second, third = preview["slides"]
    assert first["title"] == "Cold transfer"
    assert "Start by completing the transfer within 30 minutes. Then use the transfer log to record the temperature" in first["script"]
    assert "Keep the container sealed" in first["script"]
    assert "Internal use only" not in first["script"]
    assert "M04-REQ-001" not in first["script"]
    assert any(reference.startswith("M04-REQ-001") for reference in first["audit_references"])
    assert "The acceptable range for temperature is 2 to 8°C" in second["script"]
    assert "If the temperature is outside that range, quarantine the container." in second["script"]
    assert "Also," not in first["script"] + second["script"]
    assert third["needs_description"]
    assert third["issues"][0]["code"] == "UNDESCRIBED_VISUAL"

    partial_options = {
        "source_sha256": preview["source_sha256"], "scripts": {2: second["script"]},
        "review_confirmed": True, "narration_mode": "deterministic", "include_mp3": False,
        "allow_partial_narration": True,
    }
    assert _post(voice_client, "synthesize", deck, {**partial_options, "allow_partial_narration": False}).status_code == 422
    assert _post(voice_client, "synthesize", deck, {**partial_options, "review_confirmed": False}).status_code == 422
    unresolved = {**partial_options, "scripts": {2: second["script"], 3: third["script"]}}
    blocked = _post(voice_client, "synthesize", deck, unresolved)
    assert blocked.status_code == 422 and "unresolved visual" in blocked.text
    assert _post(voice_client, "synthesize", deck, {**partial_options, "narration_mode": "llm"}).status_code == 422
    partial = _post(voice_client, "synthesize", deck, partial_options)
    assert partial.is_success, partial.text
    partial_result = partial.json()
    assert [s["slide_number"] for s in partial_result["slide_blueprint"]["slides"]] == [1, 2, 3]
    partial_manifest = partial_result["narration_manifest"]
    assert [s["slide_number"] for s in partial_manifest["segments"]] == [2]
    assert [i["slide_id"] for i in partial_manifest["validation_report"]["issues"]
            if i["code"] == "SLIDE_AUDIO_OMITTED"] == ["slide-001", "slide-003"]
    partial_stem = f"/api/v1/voice/jobs/{partial_result['job_id']}"
    partial_deck = voice_client.post(f"{partial_stem}/narrated-powerpoint", files={"file": ("transfer.pptx", deck)})
    assert partial_deck.is_success, partial_deck.text
    assert [bool(slide._element.xpath(".//a:audioFile"))
            for slide in Presentation(BytesIO(partial_deck.content)).slides] == [False, True, False]
    back_export = voice_client.post(f"{partial_stem}/narrated-powerpoint?back_controls=true",
                                    files={"file": ("transfer.pptx", deck)})
    assert back_export.is_success, back_export.text
    assert back_export.headers["content-disposition"].endswith('transfer_NARRATED_WITH_BACK_CONTROLS_INTERNAL_REVIEW.pptx"')
    with_back = Presentation(BytesIO(back_export.content))
    first_visible, route, second_visible, third_visible = with_back.slides
    assert [(s.slide_id, bool(s._element.xpath(".//a:audioFile"))) for s in with_back.slides
            if s._element.get("show") != "0"] == [
        (s.slide_id, i == 2) for i, s in enumerate(Presentation(BytesIO(deck)).slides, 1)
    ]
    assert route._element.get("show") == "0"
    assert route._element.xpath("./p:transition/@advTm") == ["0"]
    assert second_visible.shapes[-1].click_action.target_slide.slide_id == first_visible.slide_id
    assert third_visible.shapes[-1].click_action.target_slide.slide_id == route.slide_id
    preparation = voice_client.post(f"{partial_stem}/narrated-powerpoint?back_controls=true&prepare=true",
                                     files={"file": ("transfer.pptx", deck)})
    assert preparation.is_success, preparation.text
    descriptor = preparation.json()
    assert descriptor["filename"] == "transfer_NARRATED_WITH_BACK_CONTROLS_INTERNAL_REVIEW.pptx"
    download_url = f"{partial_stem}/narrated-powerpoint/{descriptor['download_id']}"
    downloaded = voice_client.get(download_url)
    assert downloaded.is_success, downloaded.text
    assert len(downloaded.content) == int(downloaded.headers["content-length"])
    assert downloaded.headers["content-disposition"] == f'attachment; filename="{descriptor["filename"]}"'
    with ZipFile(BytesIO(downloaded.content)) as exported:
        assert exported.testzip() is None
    resumed = voice_client.get(download_url, headers={"Range": "bytes=1024-2047"})
    assert resumed.status_code == 206
    assert resumed.content == downloaded.content[1024:2048]
    assert voice_client.get(download_url.replace(partial_result["job_id"], "wrong-job")).status_code == 404

    notes = {3: "The photograph shows the sealed transfer container."}
    revised = _post(voice_client, "preview", deck, {"slide_number": 3, "visual_descriptions": notes}).json()
    assert [slide["slide_number"] for slide in revised["slides"]] == [3]
    assert not revised["slides"][0]["needs_description"]
    scripts = {1: first["script"], 2: second["script"], 3: revised["slides"][0]["script"]}
    options = {
        "source_sha256": preview["source_sha256"], "scripts": scripts, "include_mp3": False,
        "review_confirmed": True, "visual_descriptions": notes, "narration_mode": "deterministic",
    }
    assert _post(voice_client, "synthesize", deck, {**options, "review_confirmed": False}).status_code == 422
    drifted = {**scripts, 2: scripts[2].replace("2 to 8°C", "2 to 9°C")}
    assert _post(voice_client, "synthesize", deck, {**options, "scripts": drifted}).status_code == 422
    assert _post(voice_client, "synthesize", deck, {**options, "source_sha256": "0" * 64}).status_code == 422

    response = _post(voice_client, "synthesize", deck, options)
    assert response.is_success, response.text
    result = response.json()
    manifest = result["narration_manifest"]
    segments = manifest["segments"]
    assert manifest["input_mode"] == "powerpoint"
    assert manifest["watermark_banner"] == "NOT APPROVED / INTERNAL REVIEW"
    assert [segment["slide_number"] for segment in segments] == [1, 2, 3]
    assert "30 minutes" in segments[0]["script_raw"]
    assert "thirty minutes" in segments[0]["script_spoken"]
    assert "two to eight degrees Celsius" in segments[1]["script_spoken"]
    assert segments[0]["script_raw"].startswith(presentation.REVIEW_NOTICE)
    assert all(presentation.REVIEW_NOTICE not in segment["script_raw"] for segment in segments[1:])
    assert [slide["slide_number"] for slide in result["audio_timing_manifest"]["slide_timings"]] == [1, 2, 3]
    assert not manifest["validation_report"]["is_sop_training_validated"]
    stem = f"/api/v1/voice/jobs/{result['job_id']}"
    assert voice_client.get(f"{stem}/audio/combined").content.startswith(b"RIFF")
    slide_audio = voice_client.get(f"{stem}/audio/{segments[1]['segment_id']}")
    assert "_INTERNAL_REVIEW.wav" in slide_audio.headers["content-disposition"]
    with ZipFile(BytesIO(voice_client.get(f"{stem}/bundle").content)) as bundle:
        assert all(segment["audio_wav_path"] in bundle.namelist() for segment in segments)
    regenerate = f"{stem}/segments/{segments[1]['segment_id']}/regenerate"
    rejected = voice_client.post(regenerate, json={"new_script": segments[1]["script_raw"].replace("quarantine", "release")})
    assert rejected.status_code == 422
    revised_script = segments[1]["script_raw"].replace("The acceptable range", "Take note, the acceptable range")
    updated = voice_client.post(regenerate, json={"new_script": revised_script, "include_mp3": False})
    assert updated.is_success, updated.text
    after = updated.json()["narration_manifest"]["segments"]
    assert after[1]["audio_sha256"] != segments[1]["audio_sha256"]
    for index in (0, 2):
        assert after[index]["audio_sha256"] == segments[index]["audio_sha256"]
    exported = voice_client.post(f"{stem}/narrated-powerpoint", files={"file": ("transfer.pptx", deck)})
    assert exported.is_success, exported.text
    assert exported.headers["content-disposition"].endswith('transfer_NARRATED_INTERNAL_REVIEW.pptx"')
    narrated, original = Presentation(BytesIO(exported.content)), Presentation(BytesIO(deck))
    assert [slide.slide_id for slide in narrated.slides] == [slide.slide_id for slide in original.slides]
    for slide, source, segment in zip(narrated.slides, original.slides, after, strict=True):
        assert len(slide.shapes) == len(source.shapes) + 1
        for edited, prior in zip(list(slide.shapes)[:-1], source.shapes, strict=True):
            assert edited._element.xml == prior._element.xml
        sound = slide.shapes[-1]
        assert 0 <= sound.left < sound.left + sound.width <= narrated.slide_width
        assert 0 <= sound.top < sound.top + sound.height <= narrated.slide_height
        assert sound._element.xpath(".//p:cNvPr/@descr") == ["Play slide narration (internal review)"]
        assert sound._element.xpath(".//a:hlinkClick/@action") == ["ppaction://media"]
        link, = sound._element.xpath(".//a:audioFile")
        assert sha256(slide.part.related_part(link.get(qn("r:link"))).blob).hexdigest() == segment["audio_sha256"]
        media, = slide._element.xpath(".//p:audio/p:cMediaNode")
        assert media.get("numSld") == "1"
        assert media.get("showWhenStopped") == "1"
        assert media.find(f"{qn('p:tgtEl')}/{qn('p:spTgt')}").get("spid") == str(sound.shape_id)
        assert slide._element.xpath(".//p:audio//p:stCondLst/p:cond/@delay") == ["0"]
    assert narrated.slides[0].notes_slide.notes_text_frame.text == original.slides[0].notes_slide.notes_text_frame.text
    wrong_deck = voice_client.post(f"{stem}/narrated-powerpoint", files={"file": ("transfer.pptx", deck + b" ")})
    assert wrong_deck.status_code == 422
    assert "original PowerPoint" in wrong_deck.text


@pytest.mark.parametrize("mode", ["deterministic", "llm"])
def test_reviewed_source_readback_can_narrate_slide_with_unresolved_visual(voice_client, mode):
    original = Presentation(BytesIO(voice_presentation_fixture()))
    original.slides[2].shapes.add_textbox(Inches(2), Inches(2), Inches(5), Inches(1)).text = (
        "Keep the transfer container sealed."
    )
    output = BytesIO()
    original.save(output)
    deck = output.getvalue()
    preview = _post(voice_client, "slide", deck, {"slide_number": 3, "use_source_readback": True})
    assert preview.is_success, preview.text
    result = preview.json()
    slide, = result["slides"]
    assert slide["narration_status"] == "ready" and slide["needs_description"]
    assert slide["plan"]["source_readback_approved"] and slide["instructor_review"]
    request = {"source_sha256": result["source_sha256"], "review_confirmed": True, "include_mp3": False,
               "allow_partial_narration": True, "narration_mode": mode, "scripts": {3: slide["script"]}}
    assert _post(voice_client, "synthesize", deck, request).status_code == 422
    approved = {**request, "instructor_reviews": {3: slide["instructor_review"]}}
    edited = {**approved, "scripts": {3: "Open the transfer container."}}
    assert _post(voice_client, "synthesize", deck, edited).status_code == 422
    audio = _post(voice_client, "synthesize", deck, approved)
    assert audio.is_success, audio.text
    manifest = audio.json()["narration_manifest"]
    assert [segment["slide_number"] for segment in manifest["segments"]] == [3]
    assert any(issue["code"] == "SOURCE_READBACK_APPROVED" for issue in manifest["validation_report"]["issues"])
    visual_only = _post(voice_client, "slide", voice_presentation_fixture(), {"slide_number": 3, "use_source_readback": True})
    assert visual_only.status_code == 422


def test_deck_confirmation_uses_exact_displayed_draft_with_no_ready_slides(voice_client):
    original = Presentation(BytesIO(voice_presentation_fixture(single_slide=True)))
    with pymupdf.open() as doc:
        png = doc.new_page(width=10, height=10).get_pixmap().tobytes("png")
    original.slides[0].shapes.add_picture(BytesIO(png), Inches(1), Inches(1))
    output = BytesIO()
    original.save(output)
    deck = output.getvalue()
    preview = _post(voice_client, "preview", deck, {}).json()
    slide, = preview["slides"]
    assert slide["narration_status"] == "needs_attention"
    receipt = slide["draft_review_receipt"]
    params = {
        "source_sha256": preview["source_sha256"], "narration_mode": "deterministic",
        "review_confirmed": True, "require_complete_narration": True, "include_mp3": False,
        "scripts": {1: slide["script"]}, "draft_review_receipts": {1: receipt},
    }
    assert _post(voice_client, "synthesize", deck, {**params, "review_confirmed": False}).status_code == 422
    assert _post(voice_client, "synthesize", deck, {**params, "scripts": {1: "A changed script."}}).status_code == 422
    wrong_receipt = {**params, "draft_review_receipts": {}, "instructor_reviews": {1: receipt}}
    assert _post(voice_client, "synthesize", deck, wrong_receipt).status_code == 422
    audio = _post(voice_client, "synthesize", deck, params)
    assert audio.is_success, audio.text
    manifest = audio.json()["narration_manifest"]
    segment, = manifest["segments"]
    assert segment["script_raw"].removeprefix(presentation.REVIEW_NOTICE).strip() == slide["script"]
    report = manifest["validation_report"]
    assert not report["edited_narration_revalidated"]
    assert {"MANUALLY_REVIEWED_DRAFT", "UNDESCRIBED_VISUAL"} <= {i["code"] for i in report["issues"]}


def test_presentation_ai_authors_checks_and_binds_a_refined_lesson(monkeypatch, voice_client):
    deck = voice_presentation_fixture()
    source = presentation.read_presentation(BytesIO(deck), "transfer.pptx")
    received = []

    authored = ("As you complete the transfer, keep the container sealed and finish the move within 30 minutes. "
                "Then enter the temperature in the transfer log.")
    mode = {"draft": "number", "approve": False}
    audits = []

    def proposed(settings, instructions, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        if response_model is presentation.PresenterDraft:
            received.append(payload)
            options = {"number": authored.replace("30 minutes", "90 minutes"),
                       "unsupported": "Open the container during the 30 minute transfer.", "valid": authored}
            return presenter_draft(payload, options[mode["draft"]])
        audits.append(payload)
        if not mode["approve"]:
            return SemanticReview(findings=["Opening the sealed container is unsupported."], coverage=[])
        excerpts = ["finish the move within 30 minutes", "enter the temperature in the transfer log", "keep the container sealed"]
        return SemanticReview(findings=[], coverage=[
            PresenterCoverage(fact_id=fact["fact_id"], excerpts=[part])
            for fact, part in zip(payload["evidence"], excerpts, strict=True)
        ])

    monkeypatch.setattr(presentation, "request_narration_json", proposed)
    settings = Settings(_env_file=None, llm_api_key="fixture")
    options = presentation.PresentationPreviewOptions(narration_mode="llm", slide_number=1)
    with pytest.raises(ValueError, match="allow sending"):
        presentation.preview_presentation(source, options, settings)
    assert not received
    checked = options.model_copy(update={"allow_external_llm": True})
    result = presentation.preview_presentation(source, checked, settings)
    assert received[0]["next_learning_objective"] is None  # No shared topic in the neighboring heading.
    assert "90 minutes" in result.slides[0].script and result.slides[0].instructor_review is None
    assert result.slides[0].issues[0].code == "AI_WORDING_NOT_VERIFIED"
    assert result.slides[0].plan.model_draft_responses == 2
    assert result.slides[0].plan.model_review_responses == 0
    assert result.slides[0].diagnostics.reason_code == "LOCAL_VALIDATION_FAILED"
    assert result.slides[0].diagnostics.local_validation == "failed"
    assert "Missing values: 30. Unexpected values: 90." in result.slides[0].issues[0].message

    # The same quantities do not prove that the wording preserves the actual instructions.
    mode["draft"] = "unsupported"
    result = presentation.preview_presentation(source, checked, settings)
    assert result.slides[0].issues[0].code == "AI_WORDING_NOT_VERIFIED"
    assert result.slides[0].diagnostics.source_review == "failed"
    assert result.slides[0].diagnostics.reason_code == "SOURCE_REVIEW_REJECTED"

    mode.update(draft="valid", approve=True)
    result = presentation.preview_presentation(source, checked, settings)
    lesson = result.slides[0]
    assert audits[-1]["evidence"] == [{"fact_id": f["fact_id"], "text": f["text"]} for f in received[0]["evidence"]]
    assert "draft" not in received[0] and "procedure" in received[0]["content_types"]
    assert lesson.script == authored and lesson.instructor_review and not lesson.issues
    assert lesson.diagnostics.script_origin == "ai" and lesson.diagnostics.source_review == "passed"
    assert (lesson.plan.model_draft_responses, lesson.plan.model_review_responses) == (1, 1)
    baseline = presentation.preview_presentation(source, presentation.PresentationPreviewOptions(), settings)
    scripts = {slide.slide_number: slide.script for slide in baseline.slides}
    scripts[1] = lesson.script
    request = {"source_sha256": result.source_sha256, "scripts": scripts, "review_confirmed": True,
               "include_mp3": False, "narration_mode": "llm"}
    assert _post(voice_client, "synthesize", deck, request).status_code == 422
    with_review = {**request, "instructor_reviews": {1: lesson.instructor_review}}
    assert _post(voice_client, "synthesize", deck, with_review).status_code == 422
    tampered = {**scripts, 1: authored.replace("sealed", "open")}
    assert _post(voice_client, "synthesize", deck, {**with_review, "scripts": tampered}).status_code == 422
    assert len(audits) == 2  # Identical rejected wording is not reviewed twice. Audio sends no model requests.


def test_ai_deck_stream_refreshes_every_slide_and_reports_fallbacks(voice_client, monkeypatch):
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_voice_settings,
                        lambda: Settings(_env_file=None, llm_api_key="fixture"))
    authored = ("As you complete the transfer, keep the container sealed and finish the move within 30 minutes. "
                "Then enter the temperature in the transfer log.")
    calls = []
    deck = voice_presentation_fixture()
    source = presentation.read_presentation(BytesIO(deck), "fixture.pptx")
    baseline = {slide.slide_number: slide.script for slide in presentation.preview_presentation(
        source, presentation.PresentationPreviewOptions(), Settings(_env_file=None),
    ).slides}

    def fixture(settings, instructions, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        if response_model is presentation.PresenterDraft:
            number = payload["slide_number"]
            calls.append(number)
            if number == 1:
                script = f"On this slide, we cover the transfer. {authored}" if calls.count(1) == 1 else authored
            else:
                script = baseline[number].replace("8°C", "9°C")
            return presenter_draft(payload, script)
        parts = ["finish the move within 30 minutes", "enter the temperature in the transfer log", "keep the container sealed"]
        return SemanticReview(findings=[], coverage=[
            PresenterCoverage(fact_id=fact["fact_id"], excerpts=[part])
            for fact, part in zip(payload["evidence"], parts, strict=True)
        ])

    monkeypatch.setattr(presentation, "request_narration_json", fixture)
    denied = _post(voice_client, "preview-stream", deck, {"narration_mode": "llm"})
    assert denied.status_code == 422 and not calls
    response = _post(voice_client, "preview-stream", deck, {"narration_mode": "llm", "allow_external_llm": True})
    assert response.is_success, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in response.text.splitlines()]
    assert [event["type"] for event in events] == ["start", "writing", "slide", "writing", "slide", "writing", "slide", "complete"]
    assert events[0]["total"] == 3
    assert [event["slide_number"] for event in events if event["type"] == "writing"] == [1, 2, 3]
    slides = [event["slide"] for event in events if event["type"] == "slide"]
    assert calls == [1, 1, 2, 2]
    assert [item["ai_status"] for item in slides] == ["written", "needs_revision", "needs_content"]
    assert slides[0]["script"] == authored and slides[0]["instructor_review"]
    assert "2 to 9°C" in slides[1]["script"] and slides[1]["instructor_review"] is None
    assert "changed a source value" in slides[1]["issues"][0]["message"]
    assert slides[2]["needs_description"] and slides[2]["instructor_review"] is None


def test_invalid_presentation_uploads(voice_client):
    assert _post(voice_client, "preview", b"invalid", {}).status_code == 422
    assert _post(voice_client, "preview", voice_presentation_fixture(), {}, name="transfer.ppt").status_code == 422


def test_outline_and_single_slide_approval_work_without_batch_generation(voice_client, monkeypatch):
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_voice_settings,
                        lambda: Settings(_env_file=None, llm_api_key="fixture"))
    calls = []
    valid = False
    accepted = ("As you complete the transfer, keep the container sealed and finish the move within 30 minutes. "
                "Then enter the temperature in the transfer log.")

    def model(settings, instructions, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        if response_model is presentation.PresenterDraft:
            calls.append(payload)
            assert payload["slide_number"] == 1
            assert payload["next_learning_objective"] is None
            script = accepted if valid else accepted.replace("30 minutes", "90 minutes")
            return presenter_draft(payload, script)
        excerpts = ["finish the move within 30 minutes", "enter the temperature in the transfer log", "keep the container sealed"]
        return SemanticReview(findings=[], coverage=[PresenterCoverage(fact_id=fact["fact_id"], excerpts=[excerpt])
                                                     for fact, excerpt in zip(payload["evidence"], excerpts, strict=True)])

    monkeypatch.setattr(presentation, "request_narration_json", model)
    deck = voice_presentation_fixture()
    outline = _post(voice_client, "outline", deck, {}).json()
    assert [slide["slide_number"] for slide in outline["slides"]] == [1, 2, 3]
    assert all("script" not in slide for slide in outline["slides"])
    assert calls == []
    options = {"narration_mode": "llm", "allow_external_llm": True, "include_rejected_draft": True}
    assert _post(voice_client, "slide", deck, options).status_code == 422
    rejected = _post(voice_client, "slide", deck, {**options, "slide_number": 1}).json()
    pending, = rejected["slides"]
    assert pending["ai_status"] == "needs_revision" and "90 minutes" in pending["script"] and pending["instructor_review"] is None
    assert pending["diagnostics"]["script_origin"] == "ai"
    assert pending["diagnostics"]["review_eligibility"] == "review_required"
    assert pending["ai_draft"] == pending["script"]
    assert pending["plan"]["verification_status"] == "blocked"
    assert pending["plan"]["model_draft_calls"] == 3
    local = _post(voice_client, "preview", deck, {}).json()
    scripts = {slide["slide_number"]: slide["script"] for slide in local["slides"]}
    original = {"source_sha256": rejected["source_sha256"], "review_confirmed": True, "include_mp3": False,
                "scripts": scripts, "narration_mode": "deterministic"}
    ai_request = {**original, "narration_mode": "llm"}
    assert _post(voice_client, "synthesize", deck, ai_request).status_code == 422
    source = presentation.read_presentation(BytesIO(deck), "transfer.pptx")
    old_plan = presentation.PresenterNarrationPlan.model_validate(pending["plan"])
    old_receipt = presentation._seal_review(source, source.slides[0], "", old_plan)
    assert _post(voice_client, "synthesize", deck, {**ai_request, "instructor_reviews": {1: old_receipt}}).status_code == 422
    assert _post(voice_client, "synthesize", deck, {**original, "instructor_reviews": {1: old_receipt}}).status_code == 422
    assert _post(voice_client, "synthesize", deck, original).is_success
    tampered = {**original, "scripts": {**scripts, 1: pending["ai_draft"]}}
    assert _post(voice_client, "synthesize", deck, tampered).status_code == 422
    valid = True
    response = _post(voice_client, "slide", deck, {**options, "slide_number": 1})
    assert response.is_success, response.text
    approved, = response.json()["slides"]
    assert approved["script"] == accepted and approved["instructor_review"] and len(calls) == 4


@pytest.mark.parametrize(("failure", "attempts", "code"), [
    (presentation.VoiceNarrationProviderError, 1, "PROVIDER_FAILURE"),
    (presentation.VoiceNarrationResponseError, 3, "INVALID_STRUCTURED_RESPONSE"),
])
def test_ai_draft_failure_has_diagnostics_and_no_approval_receipt(voice_client, monkeypatch, failure, attempts, code):
    settings = Settings(_env_file=None, llm_provider="openai", llm_model="gpt-4o-mini",
                        openai_model="gpt-5.6-luna", llm_api_key="fixture-only")
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_voice_settings, lambda: settings)

    def fail(runtime, instructions, payload, response_model):
        assert runtime.narration_model == "gpt-5.6-luna"
        raise failure("Synthetic draft failure")

    monkeypatch.setattr(presentation, "request_narration_json", fail)
    response = _post(voice_client, "slide", voice_presentation_fixture(), {
        "narration_mode": "llm", "allow_external_llm": True, "slide_number": 1,
    })
    assert response.is_success
    slide, = response.json()["slides"]
    diagnostic = slide["diagnostics"]
    assert slide["ai_status"] == "needs_revision" and slide["instructor_review"] is None and not slide["script"]
    assert diagnostic["llm_provider"] == "openai" and diagnostic["llm_model"] == "gpt-5.6-luna"
    assert diagnostic["generation_attempts"] == attempts and diagnostic["structured_draft_responses"] == 0
    assert diagnostic["local_validation"] == diagnostic["source_review"] == "not_run"
    assert diagnostic["reason_code"] == code and diagnostic["rejections"][-1]["stage"] == "draft"
    assert diagnostic["ai_outcome"] == "rejected" and diagnostic["review_eligibility"] == "review_required"
    assert "fixture-only" not in response.text


def test_review_provider_failure_is_distinguished_from_draft_failure(voice_client, monkeypatch):
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_voice_settings,
                        lambda: Settings(_env_file=None, llm_api_key="fixture"))

    def model(settings, instructions, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        if response_model is presentation.PresenterDraft:
            return presenter_draft(payload, "As you complete the transfer, keep the container sealed and finish the move within 30 minutes. "
                                           "Then enter the temperature in the transfer log.")
        raise presentation.VoiceNarrationProviderError("Source-review service unavailable")

    monkeypatch.setattr(presentation, "request_narration_json", model)
    response = _post(voice_client, "slide", voice_presentation_fixture(), {
        "narration_mode": "llm", "allow_external_llm": True, "slide_number": 1,
    })
    assert response.is_success
    slide, = response.json()["slides"]
    diagnostic = slide["diagnostics"]
    assert slide["ai_status"] == "needs_revision" and slide["instructor_review"] is None and "30 minutes" in slide["script"]
    assert diagnostic["structured_draft_responses"] == diagnostic["review_attempts"] == 1
    assert diagnostic["structured_review_responses"] == 0
    assert diagnostic["local_validation"] == "passed" and diagnostic["source_review"] == "failed"
    assert diagnostic["reason_code"] == "PROVIDER_FAILURE" and diagnostic["reason_stage"] == "source_review"


def test_guided_lesson_pairs_the_trigger_with_its_response():
    slide = presentation.PresentationSlide(
        slide_number=1, title="Stop transfer when the alarm activates", audit_references=[],
        evidence=[
            presentation.SlideEvidence(evidence_id="reason", kind="text",
                                       text="Why it matters: The transfer log preserves the temperature record."),
            presentation.SlideEvidence(evidence_id="condition", kind="text",
                                       text="Condition: The reading exceeds 8°C."),
            presentation.SlideEvidence(evidence_id="response", kind="text",
                                       text="Response: Quarantine the container."),
        ],
    )
    lesson, missing_visual = presentation._guided_script(slide, "")
    assert not missing_visual
    assert lesson == (
        "Stop transfer when the alarm activates. Here is why it matters. The transfer log preserves the temperature record. "
        "If the reading exceeds 8°C, quarantine the container."
    )


def test_presenter_preview_keeps_document_details_out_of_speech(voice_client):
    deck = Presentation()
    cover = deck.slides.add_slide(deck.slide_layouts[5])
    cover.shapes.title.text = "Cold transfer — Version 9.3"
    cover.shapes.add_textbox(Inches(1), Inches(1.5), Inches(8), Inches(1)).text = (
        "Version\n9.3\nEffective date: 2026-05-13\nSource SOP approved by: QA\n"
        "SOP ID: SOP-WH-123\nREVIEW REQUIRED / 01"
    )
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    heading = slide.shapes.add_textbox(Inches(1), Inches(.4), Inches(8), Inches(.5))
    heading.name, heading.text = "Chrome: visual title", "6.0 Transfer controls"
    cue = slide.shapes.add_textbox(Inches(1), Inches(1.5), Inches(8), Inches(.5))
    cue.name, cue.text = "Section 1/heading", "Maximum of 20 kg per operator"
    body = slide.shapes.add_textbox(Inches(1), Inches(2.1), Inches(8), Inches(1))
    body.name, body.text = "Section 1/text/body", (
        "Lift a maximum of 20 kg per operator. "
        "Before transfer, verify that the approved checklist is version 4.1."
    )
    source = slide.shapes.add_textbox(Inches(1), Inches(7), Inches(6), Inches(.4))
    source.name, source.text = "Chrome: source citation", "Source: 6.0 p.2"
    slide.notes_slide.notes_text_frame.text = (
        "REVIEW REQUIRED\nStoryboard section VS-123\nEvidence requirement:M04-REQ-001 · 6.0 · p. 2\n"
        "Lift a maximum of 20 kg per operator.\nPresenter notes: Remind learners to keep the container sealed."
    )
    history = deck.slides.add_slide(deck.slide_layouts[5])
    history.shapes.title.text = "Revision history"
    table = history.shapes.add_table(2, 3, Inches(1), Inches(2), Inches(7), Inches(1)).table
    for row, values in enumerate((("Revision", "Date", "Change summary"), ("9.3", "2026-05-13", "Updated document owner"))):
        for column, value in enumerate(values):
            table.cell(row, column).text = value
    data = BytesIO()
    deck.save(data)
    response = _post(voice_client, "preview", data.getvalue(), {})
    assert response.is_success, response.text
    opening, control, reference = response.json()["slides"]
    assert opening["script"].startswith("Let's walk through Cold transfer.")
    assert "Version: 9.3" in opening["audit_references"]
    assert "Source SOP approved by: QA" in opening["audit_references"]
    assert control["script"].count("20 kg") == 1
    assert "checklist is version 4.1" in control["script"]
    assert "Keep the container sealed" in control["script"]
    assert "Source:" not in control["script"] and "6.0" not in control["script"]
    assert "Source: 6.0 p.2" in control["audit_references"]
    assert reference["script"] == "" and reference["plan"]["source_review_status"] == "VALIDATION_FAILED"
    assert any("Revision: 9.3" in line for line in reference["audit_references"])


@pytest.mark.parametrize(("source", "change"), [
    ("Hold between 2 and 8 °C.", "Hold between 2 and 8 degrees Fahrenheit."),
    ("Hold for at least 15 minutes.", "Hold for more than 15 minutes."),
    ("Hold for 15 minutes.", "Hold for 15 seconds."),
    ("Transfer within 30 minutes.", "Transfer after 30 minutes."),
    ("Before transfer, verify the seal.", "After transfer, verify the seal."),
    ("Inspect the seal before recording the reading.", "Record the reading before inspecting the seal."),
    ("Check the label while the container remains in place.", "Check the label after the container remains in place."),
    ("If the seal is broken, quarantine the container.", "Quarantine the container."),
    ("Do not open the container.", "Open the container."),
    ("Notify QA and the supervisor.", "Notify QA or the supervisor."),
    ("Notify QA within 30 minutes.", "Notify Security within 30 minutes."),
    ("Warehouse Operator must record the reading.", "Supervisor must record the reading."),
    ("Complete FORM-QA-001.", "Complete FORM-QA-002."),
    ("Record the reading unless the container is quarantined.", "Record the reading."),
    ("Escalate a request if the owner has not accepted it by Friday.",
     "Escalate a request if the owner has not accepted it by Thursday."),
    ("Escalate if the owner has not accepted the request by Friday.",
     "Escalate if the request is not accepted by Friday."),
    ("The project lead must record the issue and owner.", "The project lead may record the issue and owner."),
    ("The project lead must record the issue and owner.", "The project lead should record the issue and owner."),
    ("The project lead may record the issue and owner.", "The project lead must record the issue and owner."),
    ("Keep pressure at no more than 8 bar.", "Keep pressure below eight bar."),
    ("Keep the service pressure below 9 bar.", "The service pressure should remain below 9 bar."),
    ("Hold the pressure at no more than 8 bar. If the pressure exceeds the limit, isolate the gauge.",
     "Keep pressure at most 8 bar. If the pressure reaches or exceeds 8 bar, isolate the gauge."),
    ("Hold the pressure at no more than 8 bar. If the temperature exceeds the limit, stop the pump.",
     "Keep the pressure at most 8 bar. If the temperature is above 8 bar, stop the pump."),
    ("Limit the batch to 1,200 units.", "Limit the batch to 1250 units."),
    ("Record the result in the Daily Inspection Log.", "Document the result in the Monthly Inspection Log."),
    ("Notify QA and the supervisor.", "Inform the supervisor and Security."),
])
def test_independent_hard_checks_reject_material_changes_even_with_positive_coverage(source, change):
    facts = [PresenterFact(fact_id="test", text=source, kind="text")]
    # A cooperative reviewer alone must never be enough to accept these changes.
    review = SemanticReview(findings=[], coverage=[PresenterCoverage(fact_id="test", excerpts=[change])])
    with pytest.raises(presentation.VoiceGateError):
        verify_fact_coverage(facts, change, review)


@pytest.mark.parametrize(("source", "candidate"), [
    ("Inspect the seal before recording the reading.", "Once you have examined the seal, enter the reading."),
    ("Inspect the seal before recording the reading.", "Check the seal. Then write down the reading."),
    ("Record the inspection result in the Daily Inspection Log.", "Use the Daily Inspection Log to document the inspection result."),
    ("Notify QA and the supervisor.", "Inform the supervisor and QA."),
    ("Notify QA and the supervisor.", "Inform the supervisor as well as QA."),
    ("Limit the batch to 1,200 units.", "Keep the batch to no more than 1200 units."),
    ("Hold the pressure at no more than 8 bar.", "Keep the pressure at eight bar or less."),
    ("Hold the pressure at no more than 8 bar.", "Maintain pressure at a maximum of eight bar."),
    ("Keep the service pressure below 9 bar.", "The service pressure must remain below 9 bar."),
    ("Hold the pressure at no more than 8 bar. If the pressure exceeds the limit, isolate the gauge.",
     "Keep the pressure at eight bar or less. If the pressure goes above eight bar, isolate the gauge."),
    ("Keep the temperature between 2 and 8 degrees Celsius.", "Hold the temperature from two to eight degrees Celsius."),
    ("Do not open the container.", "Don't open the container."),
    ("Step 2: Verify the reading.", "Confirm the reading."),
])
def test_meaning_equivalent_wording_passes_hard_checks(source, candidate):
    fact = PresenterFact(fact_id="fact", text=source, kind="text")
    review = SemanticReview(findings=[], coverage=[PresenterCoverage(fact_id=fact.fact_id, excerpts=[candidate])])
    assert instruction_values(source) == instruction_values(candidate)
    verify_fact_coverage([fact], candidate, review)


def test_presenter_accepts_a_grounded_rewrite_with_different_words(monkeypatch):
    slide = presentation.PresentationSlide(slide_number=1, title="Verification procedure", audit_references=[], evidence=[
        presentation.SlideEvidence(evidence_id="sequence", kind="text", text="Inspect the seal before recording the reading."),
        presentation.SlideEvidence(evidence_id="record", kind="text", text="Record the inspection result in the Daily Inspection Log."),
        presentation.SlideEvidence(evidence_id="notice", kind="text", text="Notify QA and the supervisor."),
        presentation.SlideEvidence(evidence_id="limit", kind="text", text="Hold the pressure at no more than 8 bar."),
    ])
    source = presentation.PresentationSource(filename="synthetic.pptx", source_sha256="a" * 64, slides=[slide],
                                             dimensions=presentation.SlideDimensions(width_emu=12, height_emu=8))
    excerpts = {
        "sequence": "Once you have examined the seal, enter the reading.",
        "record": "Use the Daily Inspection Log to document the inspection result.",
        "notice": "Inform the supervisor and QA.",
        "limit": "Keep the pressure at eight bar or less.",
    }
    rewritten = " ".join(excerpts.values())

    def provider(settings, instructions, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        if response_model is presentation.PresenterDraft:
            return presenter_draft(payload, rewritten)
        assert payload["script"] == rewritten
        return SemanticReview(findings=[], coverage=[
            PresenterCoverage(fact_id=fact["fact_id"], excerpts=[excerpts[fact["fact_id"]]]) for fact in payload["evidence"]
        ])

    monkeypatch.setattr(presentation, "request_narration_json", provider)
    preview = presentation.preview_presentation(source, presentation.PresentationPreviewOptions(
        narration_mode="llm", allow_external_llm=True,
    ), Settings(_env_file=None, llm_api_key="fixture"))
    result = preview.slides[0]
    assert result.ai_status == "written" and result.instructor_review
    assert result.script == rewritten
    assert (result.plan.model_draft_responses, result.plan.model_review_responses) == (1, 1)


def test_spoken_values_and_review_evidence_are_bound():
    written = "Keep within 2–8°C and do not exceed ≤ 65 °C."
    spoken = "Keep within 2 to 8 degrees Celsius and do not exceed less than or equal to 65 degrees Celsius."
    assert measurements(written) == measurements(spoken)
    fact = PresenterFact(fact_id="limit", text=written, kind="table")
    with pytest.raises(presentation.VoiceGateError, match="absent"):
        verify_fact_coverage([fact], "Keep cool.", SemanticReview(
            findings=[], coverage=[PresenterCoverage(fact_id="limit", excerpts=[spoken])]
        ))


def test_independent_review_rejects_reordered_numbered_steps():
    facts = [PresenterFact(fact_id="check", text="1. Verify the identifier.", kind="text"),
             PresenterFact(fact_id="record", text="2. Record the reading.", kind="text")]
    review = SemanticReview(findings=[], coverage=[
        PresenterCoverage(fact_id="check", excerpts=["Verify the identifier."]),
        PresenterCoverage(fact_id="record", excerpts=["Record the reading."]),
    ])
    with pytest.raises(presentation.VoiceGateError, match="explicitly numbered steps"):
        verify_fact_coverage(facts, "Record the reading. Verify the identifier.", review)
    assert measurements("4 bar or less") == measurements("≤ 4 bar")


def test_presenter_delivery_keeps_the_scope_of_a_prohibition():
    guard = "Never inspect the guides for cracks while the drive is running."
    assert presentation._presenter_delivery(guard) == guard
    assert presentation._presenter_delivery("Inspect the guides for cracks.") == "Look for cracks when you inspect the guides."
    concurrent_prohibition = "Do not run a test cycle while monitoring the console."
    assert presentation._presenter_delivery(concurrent_prohibition) == concurrent_prohibition


def test_presenter_treats_bound_abbreviations_as_inclusive():
    assert measurements("NMT 4 hours") == measurements("no more than 4 hours")
    assert measurements("NLT 4 hours") == measurements("at least 4 hours")
    assert measurements("NMT 4 hours") != measurements("less than 4 hours")


def test_duration_styles_sections_and_reviewed_edits(voice_client):
    source_deck = Presentation(BytesIO(voice_presentation_fixture()))
    original_animation = parse_xml(f'<p:par {nsdecls("p")}><p:cTn id="35" dur="400"/></p:par>')
    source_deck.slides[0]._element.get_or_add_childTnLst().append(original_animation)
    buffer = BytesIO()
    source_deck.save(buffer)
    deck = buffer.getvalue()
    brief = _post(voice_client, "preview", deck, {"style": "brief"}).json()
    detailed = _post(voice_client, "preview", deck, {"style": "detailed", "target_duration_seconds": 10}).json()
    first = detailed["slides"][0]
    plan = first["plan"]
    assert plan["schema_version"] == "1.0.0" and plan["style"] == "detailed"
    assert plan["required_spoken_fact_ids"] == brief["slides"][0]["plan"]["required_spoken_fact_ids"]
    assert plan["slide_transition"] and plan["estimated_duration_seconds"] > 10
    assert any(issue["code"] == "TARGET_DURATION_EXCEEDED" for issue in first["issues"])
    changed = _post(voice_client, "preview", deck, {"slide_number": 1, "edited_script": "Take 90 minutes for the transfer."})
    assert changed.status_code == 422
    original = _post(voice_client, "preview", deck, {"slide_number": 1}).json()["slides"][0]["script"]
    valid = _post(voice_client, "preview", deck, {"slide_number": 1, "edited_script": original})
    assert valid.is_success and valid.json()["slides"][0]["instructor_review"]
    response = _post(voice_client, "synthesize", deck, {
        "source_sha256": detailed["source_sha256"], "review_confirmed": True, "include_mp3": False,
        "narration_mode": "deterministic",
        "style": "detailed", "target_duration_seconds": 10, "segment_granularity": "section",
        "scripts": {slide["slide_number"]: slide["script"] for slide in detailed["slides"]},
    })
    assert response.is_success, response.text
    result = response.json()
    assert len(result["narration_manifest"]["presenter_plans"]) == 3
    assert len(result["audio_timing_manifest"]["slide_timings"][0]["segment_ids"]) > 1

    stem = f"/api/v1/voice/jobs/{result['job_id']}"
    exported = voice_client.post(f"{stem}/narrated-powerpoint", files={"file": ("transfer.pptx", deck)})
    assert exported.is_success, exported.text
    narrated = Presentation(BytesIO(exported.content))
    slide = narrated.slides[0]
    assert slide._element.xpath(".//p:cTn/@id") == ["1", "35", "36"]
    assert slide._element.xpath('.//p:cTn[@id="35"]/@dur') == ["400"]
    assert not narrated.slides[2]._element.xpath(".//a:audioFile")
    link, = slide._element.xpath(".//a:audioFile/@r:link")
    with wave.open(BytesIO(slide.part.related_part(link).blob)) as wav:
        slide_pcm = wav.readframes(wav.getnframes())
    segments = [segment for segment in result["narration_manifest"]["segments"] if segment["slide_number"] == 1]
    for segment in segments:
        audio = voice_client.get(f"{stem}/audio/{segment['segment_id']}")
        with wave.open(BytesIO(audio.content)) as wav:
            pcm = wav.readframes(wav.getnframes())
        start = segment["slide_start_ms"] * 24 * 2
        assert slide_pcm[start:start + len(pcm)] == pcm


def test_approved_sop_link_preserves_the_exact_citation(voice_client):
    from pathlib import Path

    data = json.loads(Path("templates/categories/t05_08_material.json").read_bytes())
    req = data["modules"][0]["requirements"][0]
    source = req["source"]
    assert req["eligibility"]["include_in_ppt"]
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Verify the handling equipment"
    slide.shapes.add_textbox(Inches(1), Inches(1.5), Inches(8), Inches(2)).text = req["statement"]
    slide.notes_slide.notes_text_frame.text = (
        "Source PDF SHA-256 " + data["document_metadata"]["source_sha256"] + "\n"
        f"{req['req_id']} | {source['section']} | p. {source['page']}"
    )
    buffer = BytesIO()
    deck.save(buffer)
    files = {"file": ("linked.pptx", buffer.getvalue()), "approved_sop": ("approved.json", json.dumps(data))}
    response = voice_client.post("/api/v1/voice/presentations/preview", files=files)
    assert response.is_success, response.text
    preview = response.json()
    assert preview["slides"][0]["plan"]["source_basis"] == "linked_approved_sop"
    options = {
        "source_sha256": preview["source_sha256"], "review_confirmed": True, "include_mp3": False,
        "narration_mode": "deterministic",
        "scripts": {"1": preview["slides"][0]["script"]},
    }
    response = voice_client.post("/api/v1/voice/presentations/synthesize", files=files, data={"options": json.dumps(options)})
    assert response.is_success, response.text
    segment = response.json()["narration_manifest"]["segments"][0]
    assert source in segment["source_citations"] and req["req_id"] in segment["req_ids"]


def test_blueprint_uses_slide_presenter_and_synthesizes_the_reviewed_wording(voice_client):
    root = "/api/v1/voice"
    options = {"include_mp3": False, "blueprint": {
        "presentation_id": "dispatch", "title": "Dispatch workflow", "is_training_sop": False, "version": "7.1",
        "slides": [
            {"slide_id": "prepare", "slide_number": 1, "slide_title": "Dispatch requirements",
             "elements": [
                 {"element_id": "record", "element_type": "procedure_step", "reading_order": 2,
                  "content": "The coordinator must record the shipment ID in FORM-SHP-12 by Friday."},
                 {"element_id": "limit", "element_type": "table", "reading_order": 1,
                  "source_refs": [{"section": "Dispatch controls", "page": 2}],
                  "content": {"headers": ["Check", "Limit", "Source"], "rows": [["Package mass", "≤ 8 kg", "p. 2"]]}},
             ]},
            {"slide_id": "diagram", "slide_number": 2, "slide_title": "Dispatch diagram",
             "elements": [{"element_id": "image", "element_type": "image", "reading_order": 1, "content": ""}]},
        ],
    }}
    preview = voice_client.post(f"{root}/narration/generate", json=options)
    assert preview.is_success, preview.text
    script, = preview.json()["segments"]
    assert "at most 8 kg" in script["script_raw"] and "p. 2" not in script["script_raw"]
    assert "FORM-SHP-12 by Friday" in script["script_raw"]
    assert script["presenter_plan"]["source_basis"] == "blueprint_evidence"
    assert script["source_citations"][0]["page"] == 2
    approved = {**options, "instructor_reviews": {script["segment_id"]: script["instructor_review"]}, "review_confirmed": True}
    changed = {script["segment_id"]: script["script_raw"].replace("Friday", "Thursday")}
    assert voice_client.post(f"{root}/synthesize/blueprint", json={**approved, "edited_scripts": changed}).status_code == 422
    rendered = voice_client.post(f"{root}/synthesize/blueprint", json=approved)
    assert rendered.is_success, rendered.text
    segment, = rendered.json()["narration_manifest"]["segments"]
    assert segment["script_raw"] == script["script_raw"]
