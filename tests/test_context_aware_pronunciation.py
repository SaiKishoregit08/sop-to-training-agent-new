"""Phase 2 speech integrity tests driven by independent, synthetic source examples."""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import replace
from io import BytesIO
import json
from math import ceil

from pptx import Presentation
from pptx.util import Inches
import pytest

from src.voice_generator.src.core.config import Settings, get_settings
from src.voice_generator.src.voice_engine import presentation
from src.voice_generator.src.voice_engine.api import get_standalone_voice_provider, workbench_voice_app
from src.voice_generator.src.voice_engine.cache import AudioSegmentCache, GLOBAL_AUDIO_CACHE
from src.voice_generator.src.voice_engine.narrator import VoiceGateError
from src.voice_generator.src.voice_engine.service import synthesize_from_internal_blueprint
from src.voice_generator.src.voice_engine.speech_preparation import (
    SpeechContext, build_speech_contexts, normalize_for_tts, verify_spoken_script,
)
from tests.test_automatic_deck_narration import AI, deck_stream, fake_ai
from tests.test_powerpoint_voice import TestTTS, _post, voice_client


@pytest.mark.parametrize(("raw", "expected"), [
    ("The meeting starts at 3 PM.", "The meeting starts at three P M."),
    ("Preventive maintenance, or PM, is performed monthly.",
     "Preventive maintenance, or P M, is performed monthly."),
    ("The Project Manager (PM) approved the schedule.", "The Project Manager (P M) approved the schedule."),
    ("The PM will inspect the machine at 3 PM.", "The P M will inspect the machine at three P M."),
    ("The PM approved it.", "The P M approved it."),
    ("Use ZXQ, GxP, and SQL.", "Use Z X Q, G X P, and S Q L."),
    ("IT department, it is required. US sales. Contact us.", "I T department, it is required. U S sales. Contact us."),
    ("PROJECT REVIEW", "PROJECT REVIEW"),
    ("DO NOT OPEN THE DOOR. The PM signs.", "DO NOT OPEN THE DOOR. The P M signs."),
    ("May 2026. More work may be required.", "May twenty twenty-six. More work may be required."),
    ("20 kg and 1 min", "twenty kilograms and one minute"),
    ("5\u201350 N\u00b7m", "five to fifty newton meters"),
    ("18\u201322 N\u22c5m", "eighteen to twenty-two newton meters"),
    ("\u2264 65 \u00b0C", "at most sixty-five degrees Celsius"),
    ("Keep pressure at \u2264 20.00 kPa.", "Keep pressure at most twenty point zero zero kilopascals."),
    ("Keep pressure at at most 20.00 kPa.", "Keep pressure at most twenty point zero zero kilopascals."),
    ("< 65 \u00b0C", "less than sixty-five degrees Celsius"),
    ("\u2265 10 kg", "at least ten kilograms"),
    ("> 10 kg", "greater than ten kilograms"),
    ("5\u00b10.5 kg", "five plus or minus zero point five kilograms"),
    ("5 +/- 0.50 kg", "five plus or minus zero point five zero kilograms"),
    ("\u22125 to \u22122 \u00b0C", "minus five to minus two degrees Celsius"),
    ("+2.30 V", "plus two point three zero volts"),
    ("0.05%", "zero point zero five percent"),
    ("70% v/v", "seventy percent volume per volume"),
    ("3.5 mg/mL and 12 kg/h", "three point five milligrams per milliliter and twelve kilograms per hour"),
    ("84% to 91%", "eighty-four percent to ninety-one percent"),
    ("$4,100 and \u20b925,000", "four thousand one hundred dollars and twenty-five thousand rupees"),
    ("$1.05", "one point zero five dollars"),
    ("1:4 and 1/2", "one to four and one over two"),
    ("3.0e-5 g", "three point zero times ten to the power of minus five grams"),
    ("9:30 AM", "nine thirty A M"),
    ("2:30 PM", "two thirty P M"),
    ("8:30\u20139:30 PM UTC", "eight thirty to nine thirty P M U T C"),
    ("2026-12-18", "December eighteenth, twenty twenty-six"),
    ("18 December 2026", "eighteenth of December, twenty twenty-six"),
    ("03/04/2026", "zero three slash zero four slash two zero two six"),
    ("2026-12-18T09:30Z", "December eighteenth, twenty twenty-six at nine thirty U T C"),
    ("Q1 2026", "quarter one, twenty twenty-six"),
    ("FY 2025\u20132026", "fiscal year twenty twenty-five to twenty twenty-six"),
    ("Version 2.1.04", "Version two point one point zero four"),
    ("EQ-PRD-014, SOP-QA-018", "E Q, P R D, zero one four, S O P, Q A, zero one eight"),
    ("ENG-007 and ABC-001-002", "E N G, zero zero seven and A B C, zero zero one, zero zero two"),
    ("Record batch number 00045.", "Record batch number zero zero zero four five."),
    ("ISO 9001:2015", "I S O, nine zero zero one, two zero one five"),
    ("BATCH-00045 and FORM-012", "B A T C H, zero zero zero four five and F O R M, zero one two"),
    ("SS 316, USP Class VI, NSF H1", "S S, three one six, U S P Class six, N S F, H one"),
    ("Do not exceed 20.00 kg \u2014 unless authorized.", "Do not exceed twenty point zero zero kilograms \u2014 unless authorized."),
])
def test_expected_spoken_wording_and_idempotence(raw, expected):
    spoken, entries = normalize_for_tts(raw)
    assert spoken == expected
    assert verify_spoken_script(raw, spoken, entries)
    assert all(entry.verified and raw[entry.start:entry.end] == entry.token for entry in entries)
    assert normalize_for_tts(spoken) == (spoken, [])


def test_terminology_defined_in_another_slide_or_locally():
    contexts = build_speech_contexts({
        1: ["The Project Manager (PM) signs the plan.", "Application Programming Interface (API)"],
        2: ["Approval and system access"],
        3: ["PM (preventive maintenance) is required."],
        4: ["ZT stands for Zone Technician.", "An Ordinary Heading (ZXQ)"],
    })
    raw = "The PM signs. The API is accessible."
    assert normalize_for_tts(raw, contexts[2])[0] == "The P M signs. The application programming interface is accessible."
    _, local = normalize_for_tts("PM is scheduled at 3 PM.", contexts[3])
    assert [(entry.spoken_form, entry.reason) for entry in local] == [
        ("preventive maintenance", "explicit slide definition"), ("three P M", "clock expression with time suffix"),
    ]
    assert normalize_for_tts("The PM signs.", contexts[1])[0] == "The project manager signs."
    assert normalize_for_tts("The ZT signs and the ZXQ runs.", contexts[2])[0] == "The zone technician signs and the Z X Q runs."
    # Both uses carry their explicit in-script introductions without repeating either long form.
    wording = "Project Manager (PM) is a role. Preventive maintenance, or PM, is an activity."
    spoken, entries = normalize_for_tts(wording, contexts[2])
    assert spoken == "Project Manager (P M) is a role. Preventive maintenance, or P M, is an activity."
    assert len(entries) == 2 and entries[0].start < entries[1].start
    for locale, expected in [("en-US", "March fourth, twenty twenty-six"), ("en-GB", "April third, twenty twenty-six")]:
        assert normalize_for_tts("03/04/2026", SpeechContext(locale))[0] == expected


def test_sections_share_the_approved_slide_terminology():
    context = build_speech_contexts({1: ["Project Manager (PM)"], 2: []})[2]
    sections = ["The PM records the decision.", "The PM emails the team at 3 PM."]
    raw = " ".join(sections)
    spoken, _ = normalize_for_tts(raw, context)
    assert spoken == "The P M records the decision. The P M emails the team at three P M."
    assert " ".join(normalize_for_tts(section, context.for_script(raw))[0] for section in sections) == spoken


MUTATIONS = [
    ("limit_value", "\u2264 20 kg", "twenty", "twenty-one"),
    ("negative_sign", "\u22125 to \u22122 \u00b0C", "minus five", "five"),
    ("measurement_unit", "20 kg", "kilograms", "grams"),
    ("inclusive_bound", "\u2264 20 kg", "at most", "less than"),
    ("exclusive_bound", "> 20 kg", "greater than", "at least"),
    ("identifier_zero", "CFG-00018", "zero zero zero", "zero zero"),
    ("time_period", "3 PM", "P M", "A M"),
    ("time_range", "8:30\u20139:30 PM", "nine thirty", "ten thirty"),
    ("acronym", "The PM signs.", "P M", "preventive maintenance"),
    ("duplicate_expression", "20 kg", "twenty kilograms", "twenty kilograms twenty kilograms"),
    ("decimal_digit", "5 \u00b1 0.50 kg", "point five zero", "point five"),
    ("swapped_associations", "Bay A holds 25 kg. Bay B holds 30 kg.", "twenty-five kilograms. Bay B holds thirty",
     "thirty kilograms. Bay B holds twenty-five"),
    ("removed_prohibition", "Do not exceed 20.00 kg.", "Do not", "Do"),
    ("date_order", "2026-12-18", "December eighteenth", "December eighth"),
]


@pytest.mark.parametrize(("finding", "raw", "before", "after"), MUTATIONS, ids=[case[0] for case in MUTATIONS])
def test_verification_rejects_mutated_speech_and_forged_trace(finding, raw, before, after):
    spoken, entries = normalize_for_tts(raw)
    assert before in spoken
    assert verify_spoken_script(raw, spoken, entries)
    tampered = spoken.replace(before, after, 1)
    assert not verify_spoken_script(raw, tampered, entries), finding
    assert not verify_spoken_script(raw, tampered, [
        entry.model_copy(update={"spoken_form": entry.spoken_form.replace(before, after)})
        for entry in entries
    ])
    assert not verify_spoken_script(raw, spoken, entries[1:])
    if len(entries) > 1:
        assert not verify_spoken_script(raw, spoken, reversed(entries))


def speech_fixture() -> bytes:
    deck = Presentation()
    for text in (
        "The Project Manager (PM) approved the schedule.",
        "The PM starts the meeting at 3 PM.",
        "Keep pressure at \u2264 20.00 kPa. Inspect ENG-007.",
        "Attendance increased from 84% to 91%. The budget is $4,100.",
        "The lecture starts at 9:30 AM on 2026-12-18.",
        "Preventive maintenance (PM) is performed monthly.",
    ):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text = text
    stream = BytesIO()
    deck.save(stream)
    return stream.getvalue()


class CapturingTTS(TestTTS):
    def __init__(self):
        self.inputs = []

    def synthesize(self, text, *, voice_id, speed):
        self.inputs.append(text)
        return super().synthesize(text, voice_id=voice_id, speed=speed)


@pytest.fixture
def captured_tts(monkeypatch):
    provider = CapturingTTS()
    GLOBAL_AUDIO_CACHE.clear()
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_standalone_voice_provider, lambda: provider)
    yield provider
    GLOBAL_AUDIO_CACHE.clear()


def test_verified_deck_preview_retry_receipts_audio_and_regeneration(voice_client, fake_ai, captured_tts, monkeypatch):
    deck = speech_fixture()
    slides, events = deck_stream(voice_client, deck, **AI)
    assert all(slide["narration_status"] == "ready" for slide in slides), [
        (slide["slide_number"], slide["issues"]) for slide in slides if slide["narration_status"] != "ready"
    ]
    assert slides[1]["script"] == "The PM starts the meeting at 3 PM."
    assert slides[1]["plan"]["script_spoken"] == "The P M starts the meeting at three P M."
    assert slides[1]["plan"]["estimated_duration_seconds"] == ceil(10 * 60 / 130)
    retry, _ = deck_stream(voice_client, deck, **AI, slide_numbers=[2])
    individual = _post(voice_client, "slide", deck, {**AI, "slide_number": 2}).json()["slides"][0]
    for candidate in [retry[0], individual]:
        assert candidate["script"] == slides[1]["script"]
        assert candidate["plan"]["script_spoken"] == slides[1]["plan"]["script_spoken"]
        assert candidate["instructor_review"]
    edited = _post(voice_client, "slide", deck, {**AI, "slide_number": 2, "edited_script": slides[1]["script"]})
    assert edited.is_success
    assert edited.json()["slides"][0]["plan"]["script_spoken"] == slides[1]["plan"]["script_spoken"]
    monkeypatch.setattr(presentation, "request_narration_json",
                        lambda *args: pytest.fail("Speech preparation and audio must not call the narration model."))
    options = {
        "source_sha256": events[0]["source_sha256"], "review_confirmed": True, "narration_mode": "llm", "include_mp3": False,
        "scripts": {slide["slide_number"]: slide["script"] for slide in slides},
        "instructor_reviews": {slide["slide_number"]: slide["instructor_review"] for slide in slides},
    }
    assert _post(voice_client, "synthesize", deck, {**options, "review_confirmed": False}).status_code == 422
    receipt, signature = slides[1]["instructor_review"].split(".")
    receipt_data = json.loads(urlsafe_b64decode(receipt))
    receipt_data[1]["script_spoken"] = "The preventive maintenance starts the meeting at three A M."
    forged = urlsafe_b64encode(json.dumps(receipt_data).encode()).decode() + "." + signature
    assert _post(voice_client, "synthesize", deck, {
        **options, "instructor_reviews": {**options["instructor_reviews"], 2: forged},
    }).status_code == 422
    assert not captured_tts.inputs

    response = _post(voice_client, "synthesize", deck, options)
    assert response.is_success, response.text
    job = response.json()
    segments = job["narration_manifest"]["segments"]
    expected = [presentation.REVIEW_NOTICE + " " + slides[0]["plan"]["script_spoken"], *(
        slide["plan"]["script_spoken"] for slide in slides[1:]
    )]
    assert captured_tts.inputs == expected
    assert [segment["script_spoken"] for segment in segments] == expected
    assert [segment["script_raw"].removeprefix(presentation.REVIEW_NOTICE).strip() for segment in segments] == [
        slide["script"] for slide in slides
    ]
    assert all(segment["pronunciation_entries"] for segment in segments)
    legacy_plan = presentation.PresenterNarrationPlan.model_validate(slides[0]["plan"]).model_copy(update={
        "script_spoken": None, "speech_preparation_version": None, "speech_locale": None,
    })
    source = presentation.read_presentation(BytesIO(deck), "speech.pptx")
    legacy_receipt = presentation._seal_review(source, source.slides[0], "", legacy_plan)
    assert _post(voice_client, "synthesize", deck, {
        **options, "instructor_reviews": {**options["instructor_reviews"], 1: legacy_receipt},
    }).is_success
    assert captured_tts.inputs == expected

    target = segments[1]
    endpoint = f"/api/v1/voice/jobs/{job['job_id']}/segments/{target['segment_id']}/regenerate"
    invalid = voice_client.post(endpoint, json={"new_script": target["script_raw"].replace("3 PM", "3 AM")})
    assert invalid.status_code == 422
    regenerated = voice_client.post(endpoint, json={"new_script": target["script_raw"], "include_mp3": False})
    assert regenerated.is_success, regenerated.text
    assert captured_tts.inputs == expected + [expected[1]]
    second = regenerated.json()["narration_manifest"]["segments"][1]
    assert second["script_spoken"] == expected[1]
    assert second["pronunciation_entries"] == target["pronunciation_entries"]


def test_locale_binding_and_safe_cache_key(voice_client, captured_tts, monkeypatch):
    deck = speech_fixture()
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_settings,
                        lambda: Settings(_env_file=None, tts_pronunciation_locale="en-GB"))
    preview = _post(voice_client, "slide", deck, {"slide_number": 1}).json()
    scripts, _ = deck_stream(voice_client, deck)
    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_settings,
                        lambda: Settings(_env_file=None, tts_pronunciation_locale="en-US"))
    # Obtain a signed deterministic edit using the original locale for this check.
    source = presentation.read_presentation(BytesIO(deck), "speech.pptx")
    reviewed = presentation.preview_presentation(source, presentation.PresentationPreviewOptions(
        slide_number=1, edited_script=preview["slides"][0]["script"],
    ), Settings(_env_file=None, tts_pronunciation_locale="en-GB")).slides[0]
    options = {
        "source_sha256": source.source_sha256, "narration_mode": "deterministic", "review_confirmed": True,
        "include_mp3": False, "scripts": {slide["slide_number"]: slide["script"] for slide in scripts},
        "instructor_reviews": {1: reviewed.instructor_review},
    }
    response = _post(voice_client, "synthesize", deck, options)
    assert response.status_code == 422 and "speech preparation changed" in response.text.lower()
    assert not captured_tts.inputs
    make_key = AudioSegmentCache.make_key
    keys = {
        make_key("provider", "voice", 1.0, "three P M", speech_version="2.0", locale="en-US"),
        make_key("provider", "voice", 1.0, "three A M", speech_version="2.0", locale="en-US"),
        make_key("provider", "voice", 1.0, "three P M", speech_version="1.0", locale="en-US"),
        make_key("provider", "voice", 1.0, "three P M", speech_version="2.0", locale="en-GB"),
    }
    assert len(keys) == 4


def test_source_readback_and_service_refuse_unsafe_provider_text(voice_client, captured_tts):
    deck = speech_fixture()
    source = presentation.read_presentation(BytesIO(deck), "speech.pptx")
    slides, _ = deck_stream(voice_client, deck)
    options = presentation.PresentationSynthesisOptions(
        source_sha256=source.source_sha256, scripts={slide["slide_number"]: slide["script"] for slide in slides},
        narration_mode="deterministic", review_confirmed=True, include_mp3=False,
    )
    blueprint, drafts, _, plans = presentation.prepare_presentation_audio(source, options)
    assert "at most twenty point zero zero kilopascals" in drafts[2].script_spoken
    altered = [*drafts[:2], replace(drafts[2], script_spoken=drafts[2].script_spoken.replace("at most", "less than")), *drafts[3:]]
    with pytest.raises(VoiceGateError, match="Prepared speech failed verification"):
        synthesize_from_internal_blueprint(
            blueprint=blueprint, drafts=altered, settings=Settings(_env_file=None), provider=captured_tts,
            presentation_id=source.source_sha256, input_mode="powerpoint", include_mp3=False, presenter_plans=plans,
        )
    assert not captured_tts.inputs
    assert _post(voice_client, "synthesize", deck, options.model_dump(mode="json")).is_success


def test_plain_and_structured_narration_keep_display_and_provider_input(voice_client, captured_tts):
    api = "/api/v1/voice/synthesize"
    plain = voice_client.post(f"{api}/text", json={"text": "The call starts at 3 PM.", "include_mp3": False})
    assert plain.is_success, plain.text
    segment = plain.json()["narration_manifest"]["segments"][0]
    assert segment["script_raw"] == "The call starts at 3 PM."
    assert segment["script_spoken"] == captured_tts.inputs[0] == "The call starts at three P M."
    structured = voice_client.post(f"{api}/narration", json={
        "include_mp3": False, "segments": [
            {"segment_id": "one", "slide_id": "slide-1", "reading_order": 1, "text": "Project Manager (PM)"},
            {"segment_id": "two", "slide_id": "slide-2", "reading_order": 1, "text": "The PM starts at 2:30 PM."},
        ],
    })
    assert structured.is_success, structured.text
    second = structured.json()["narration_manifest"]["segments"][1]
    assert second["script_raw"] == "The PM starts at 2:30 PM."
    expected = "The project manager starts at two thirty P M."
    assert second["script_spoken"] == captured_tts.inputs[-1] == expected
