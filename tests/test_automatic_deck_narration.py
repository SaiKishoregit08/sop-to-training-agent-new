"""Exercise automatic deck narration through the mounted API with synthetic PowerPoints."""

from hashlib import sha256
from io import BytesIO
import json

import httpx
import pymupdf
import pytest
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches
from lxml import etree

from src.voice_generator.src.core.config import Settings, get_settings
from src.voice_generator.src.voice_engine import narrator, presentation
from src.voice_generator.src.voice_engine.api import workbench_voice_app
from src.voice_generator.src.voice_engine.contracts import PresenterCoverage
from tests.test_powerpoint_voice import _post, presenter_draft, voice_client


AI = {"narration_mode": "llm", "allow_external_llm": True}
GENERIC_SCRIPT = "Close the folder before you leave."


def make_deck(count, *, mixed=False, text=GENERIC_SCRIPT):
    deck = Presentation()
    for index in range(count):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        if mixed and index == 1:
            continue
        if mixed and index in {2, 3, 4}:
            if index == 3:
                chart = CategoryChartData()
                chart.categories = ["April", "May"]
                chart.add_series("Orders", [3, 5])
                slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(5), Inches(3), chart)
            elif index == 4:
                slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(1), Inches(1), Inches(2), Inches(1))
            else:
                with pymupdf.open() as doc:
                    doc.new_page(width=10, height=10)
                    image = doc[0].get_pixmap().tobytes("png")
                slide.shapes.add_picture(BytesIO(image), Inches(1), Inches(1))
            continue
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text = text
    result = BytesIO()
    deck.save(result)
    return result.getvalue()


def fake_presenter(settings, prompt, payload, model):
    if model is presentation.PresenterDraft:
        return presenter_draft(payload, " ".join(fact["text"] for fact in payload["evidence"]))
    if model is presentation.PresenterQualityReview:
        return model(findings=[])
    return model(findings=[], coverage=[
        PresenterCoverage(fact_id=fact["fact_id"], excerpts=[fact["text"]]) for fact in payload["evidence"]
    ])


@pytest.fixture
def fake_ai(monkeypatch):
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_settings,
                        lambda: Settings(_env_file=None, llm_api_key="fixture"))
    monkeypatch.setattr(presentation, "request_narration_json", fake_presenter)


def deck_stream(client, deck, **options):
    reply = _post(client, "preview-stream", deck, options)
    assert reply.is_success, reply.text
    events = [json.loads(line) for line in reply.iter_lines()]
    return [event["slide"] for event in events if event["type"] == "slide"], events


@pytest.mark.parametrize("count", [1, 10, 30, 100, 160])
def test_whole_deck_parsed_once_in_order_with_real_gates(voice_client, fake_ai, monkeypatch, count):
    from src.voice_generator.src.voice_engine import api

    parse = api.read_presentation
    calls = []

    def read_once(*args):
        calls.append(True)
        return parse(*args)

    monkeypatch.setattr(api, "read_presentation", read_once)
    slides, events = deck_stream(voice_client, make_deck(count), **AI)
    assert calls == [True]
    assert [slide["slide_number"] for slide in slides] == list(range(1, count + 1))
    assert all(slide["narration_status"] == "ready" and slide["instructor_review"] and
               slide["diagnostics"]["local_validation"] == "passed" and
               slide["diagnostics"]["source_review"] == "passed" and
               slide["diagnostics"]["presenter_quality"] == "passed" for slide in slides)
    assert len([event for event in events if event["type"] == "writing"]) == count
    metrics = events[-1]["metrics"]
    assert (metrics["ready"], metrics["skipped"], metrics["unresolved"]) == (count, 0, 0)
    assert metrics["model_calls"] == count * 3 and metrics["draft_retries"] == 0


def test_blank_visual_chart_and_diagram_and_targeted_retry(voice_client, fake_ai):
    deck = make_deck(6, mixed=True)
    slides, _ = deck_stream(voice_client, deck, **AI)
    assert [slide["narration_status"] for slide in slides] == [
        "ready", "skipped", "needs_attention", "ready", "needs_attention", "ready",
    ]
    assert slides[1]["issues"][0]["code"] == "BLANK_SLIDE" and slides[1]["script"] == ""
    assert all(slides[index]["needs_description"] and not slides[index]["instructor_review"] for index in (2, 4))
    assert slides[3]["instructor_review"] and "Orders in April: 3." in slides[3]["script"]
    descriptions = {
        3: "The image shows a blue folder.",
        5: "The arrow points to the review column.",
    }
    retried, events = deck_stream(voice_client, deck, **AI, slide_numbers=[5, 3],
                                  source_sha256=sha256(deck).hexdigest(), visual_descriptions=descriptions)
    assert events[0]["total"] == 6 and events[0]["requested"] == 2
    assert [slide["slide_number"] for slide in retried] == [3, 5]
    assert all(slide["narration_status"] == "ready" for slide in retried), retried
    selected = {slide["slide_number"]: slide for slide in [*slides, *retried]}
    audio = {
        "source_sha256": sha256(deck).hexdigest(), "review_confirmed": True, "include_mp3": False,
        "narration_mode": "llm", "require_complete_narration": True, "visual_descriptions": descriptions,
        "scripts": {key: slide["script"] for key, slide in selected.items()},
        "instructor_reviews": {key: slide["instructor_review"] for key, slide in selected.items() if slide["instructor_review"]},
    }
    assert _post(voice_client, "synthesize", deck, {**audio, "review_confirmed": False}).status_code == 422
    assert _post(voice_client, "synthesize", deck, {**audio, "visual_descriptions": {}}).status_code == 422
    assert _post(voice_client, "synthesize", deck, {**audio, "scripts": {**audio["scripts"], 1: "Close the door."}}).status_code == 422
    changed = make_deck(6, mixed=True, text="Keep the door open.")
    assert _post(voice_client, "synthesize", changed, audio).status_code == 422
    assert _post(voice_client, "preview-stream", changed, {**AI, "source_sha256": audio["source_sha256"]}).status_code == 422
    response = _post(voice_client, "synthesize", deck, audio)
    assert response.is_success, response.text
    segments = response.json()["narration_manifest"]["segments"]
    assert [segment["slide_number"] for segment in segments] == [1, 3, 4, 5, 6]
    assert segments[0]["script_raw"].endswith(GENERIC_SCRIPT)


def test_decorative_and_accessible_pictures(voice_client, fake_ai):
    deck = Presentation(BytesIO(make_deck(5, mixed=True)))
    picture = deck.slides[2].shapes[0]
    picture._element.xpath("./*/p:cNvPr")[0].set("descr", "The image shows a blue folder.")
    chart = deck.slides[3].shapes[0]
    properties = chart._element.xpath("./*/p:cNvPr")[0]
    extension_list = etree.SubElement(properties, "{http://schemas.openxmlformats.org/drawingml/2006/main}extLst")
    extension = etree.SubElement(extension_list, "{http://schemas.openxmlformats.org/drawingml/2006/main}ext", uri="fixture")
    etree.SubElement(extension, "{http://schemas.microsoft.com/office/drawing/2017/decorative}decorative", val="1")
    buffer = BytesIO()
    deck.save(buffer)
    slides, _ = deck_stream(voice_client, buffer.getvalue(), **AI)
    assert slides[2]["narration_status"] == "ready"
    assert slides[3]["narration_status"] == "skipped"


def test_unreadable_slide_evidence_is_not_silence(voice_client, fake_ai, monkeypatch):
    read_slide = presentation._slide_evidence

    def read_available(slide, number, *layout):
        if number == 2:
            raise ValueError("Malformed shape in test fixture.")
        return read_slide(slide, number, *layout)

    monkeypatch.setattr(presentation, "_slide_evidence", read_available)
    deck = make_deck(3)
    slides, _ = deck_stream(voice_client, deck, **AI)
    assert [slide["narration_status"] for slide in slides] == ["ready", "failed", "ready"]
    assert slides[1]["extraction_failed"] and slides[1]["issues"][0]["code"] == "SLIDE_PROCESSING_FAILED"
    options = {
        "source_sha256": sha256(deck).hexdigest(), "review_confirmed": True, "narration_mode": "llm",
        "scripts": {slide["slide_number"]: slide["script"] for slide in slides},
        "instructor_reviews": {slide["slide_number"]: slide["instructor_review"]
                               for slide in slides if slide["instructor_review"]},
    }
    assert _post(voice_client, "synthesize", deck, options).status_code == 422


def test_bounded_repairs_and_failed_slides_do_not_stop_the_deck(voice_client, fake_ai, monkeypatch):
    calls = []

    def model(settings, instructions, payload, schema):
        if schema is presentation.PresenterDraft:
            number = payload["slide_number"]
            calls.append(number)
            if number == 1 and calls.count(1) == 1:
                raise narrator.VoiceNarrationResponseError("Invalid response fixture.")
            if number == 2:
                raise narrator.VoiceNarrationTimeoutError("Timeout fixture.")
            if number == 3:
                raise RuntimeError("sensitive content omitted from ordinary errors")
        return fake_presenter(settings, instructions, payload, schema)

    monkeypatch.setattr(presentation, "request_narration_json", model)
    deck = make_deck(4)
    slides, events = deck_stream(voice_client, deck, **AI)
    assert calls == [1, 1, 2, 3, 4]
    assert [slide["narration_status"] for slide in slides] == ["ready", "failed", "failed", "ready"]
    assert slides[0]["diagnostics"]["rejections"][0]["code"] == "INVALID_STRUCTURED_RESPONSE"
    assert slides[1]["script"] == "" and slides[1]["instructor_review"] is None
    assert slides[1]["diagnostics"]["reason_code"] == "PROVIDER_TIMEOUT"
    assert slides[2]["diagnostics"]["reason_code"] == "SLIDE_PROCESSING_FAILED"
    assert "sensitive content" not in json.dumps(events)
    assert events[-1]["metrics"]["draft_retries"] == 1
    assert events[-1]["metrics"]["model_calls"] == 9
    explicit = _post(voice_client, "slide", deck, {"slide_number": 2}).json()["slides"][0]
    assert explicit["script"] and explicit["ai_status"] == "not_requested"


def test_deck_configuration_failure_stops_model_work_and_missing_credentials_are_preflight(voice_client, monkeypatch):
    deck = make_deck(8)
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_settings, lambda: Settings(_env_file=None))
    called = []

    def unauthorized(*args):
        called.append(True)
        raise narrator.VoiceNarrationConfigurationError("The narration provider rejected the credentials.")

    monkeypatch.setattr(presentation, "request_narration_json", unauthorized)
    assert _post(voice_client, "preview-stream", deck, AI).status_code == 422
    assert not called
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_settings,
                        lambda: Settings(_env_file=None, llm_api_key="fixture"))
    slides, events = deck_stream(voice_client, deck, **AI)
    assert called == [True] and len(slides) == 1
    assert events[-2]["type"] == "error" and events[-1]["outcome"] == "configuration_error"


def test_sdk_recovers_a_transport_timeout_and_records_reported_tokens(monkeypatch):
    from openai import OpenAI

    attempts = []

    def send(request):
        attempts.append(True)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("fixture", request=request)
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": '{"findings":[]}'}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
        })

    def client(**settings):
        return OpenAI(**settings, http_client=httpx.Client(transport=httpx.MockTransport(send)))

    monkeypatch.setattr("openai.OpenAI", client)
    usage = []
    token = narrator.narration_token_usage.set(usage)
    try:
        result = narrator.request_narration_json(Settings(_env_file=None, llm_api_key="fixture"),
                                                "Synthetic test.", {}, presentation.PresenterQualityReview)
    finally:
        narrator.narration_token_usage.reset(token)
    assert result.findings == [] and attempts == [True, True]
    assert usage == [7]
