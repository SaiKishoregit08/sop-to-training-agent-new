"""Verify meaning, delivery, and provider recovery through the PowerPoint pipeline."""
from threading import Event

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches
import pytest

from src.voice_generator.src.voice_engine import narrator, presentation as p
from tests.benchmarks.presenter_phase5 import panels, table, text
from tests.test_automatic_deck_narration import AI, deck_stream, fake_ai, fake_presenter, make_deck, voice_client
from tests.test_automatic_narration_repair import CAPTURE, SETTINGS
from tests.test_powerpoint_voice import presenter_draft
from tests.test_semantic_teaching_plan_phase3 import prepared, source_for


@pytest.mark.parametrize(("source_text", "script", "verified"), [
    ("Pending review means the request has been assigned and is waiting for a reviewer.",
     "The first status, Pending review, shows that the request is already assigned, but a reviewer is still waiting to review it.", False),
    ("Pending review means the request has been assigned and is waiting for a reviewer.",
     "The request has been assigned. It is still waiting for a reviewer. This is pending review.", True),
    ("The application is awaiting approval.",
     "The approver is waiting for the application.", False),
    ("The application is awaiting approval.",
     "The application has already been approved.", False),
    ("The application is awaiting approval.",
     "Approval is still pending for the application.", True),
    ("The shipment is awaiting inspection.",
     "The inspector is waiting for the shipment.", False),
    ("The shipment is awaiting inspection.",
     "The shipment is still waiting to be inspected.", True),
    ("The host has confirmed the venue and the producer has confirmed the schedule.",
     "The producer has confirmed the venue and the host has confirmed the schedule.", False),
    ("The host has confirmed the venue and the producer has confirmed the schedule.",
     "The schedule was confirmed by the producer. The venue was confirmed by the host.", True),
    ("The application has been approved by the director.",
     "The director must approve the application.", False),
    ("The Assignment Register lists the owner of each ticket.",
     "Update the Assignment Register with the owner of each ticket.", False),
    ("Check the entry before you close the register.",
     "Close the register before you check the entry.", False),
])
def test_reviewer_approval_cannot_override_protected_meaning(monkeypatch, source_text, script, verified):
    deck = Presentation()
    text(deck, "Work states and assignments", source_text)
    calls = []

    def trusting_reviewer(settings, instructions, payload, schema):
        calls.append(schema)
        if schema is p.PresenterDraft:
            return presenter_draft(payload, script)
        if schema is p.SemanticReview:
            return schema(findings=[], coverage=[
                {"fact_id": fact["fact_id"], "excerpts": list(payload["script_passages"])}
                for fact in payload["evidence"]
            ])
        return schema(findings=[])

    monkeypatch.setattr(p, "request_narration_json", trusting_reviewer)
    slide, = p.preview_presentation(source_for(deck), CAPTURE, SETTINGS).slides
    assert p.SemanticReview in calls
    assert (slide.narration_status == "ready") is verified, slide.diagnostics
    assert bool(slide.instructor_review) is verified
    if verified:
        assert calls == [p.PresenterDraft, p.SemanticReview, p.PresenterQualityReview]


def test_clear_definitions_need_no_paraphrase_or_extra_calls(monkeypatch):
    definitions = [
        "Pending review means the request has been assigned and is waiting for a reviewer.",
        "Closed means the reviewer has confirmed the category and the coordinator has recorded the outcome.",
    ]
    deck = Presentation()
    text(deck, "Status definitions", *definitions)
    calls = []

    def provider(settings, instructions, payload, schema):
        calls.append(schema)
        if schema is p.PresenterDraft:
            assert "prose_segments" not in payload["content_structure"]
        if schema is p.PresenterQualityReview:
            assert payload["teaching_plan"] and payload["verified_teaching_points"]
            assert len(payload["source_wording"]) == 2
        return fake_presenter(settings, instructions, payload, schema)

    monkeypatch.setattr(p, "request_narration_json", provider)
    slide, = p.preview_presentation(source_for(deck), CAPTURE, SETTINGS).slides
    assert slide.script == " ".join(definitions)
    assert slide.narration_status == "ready" and slide.instructor_review
    assert calls == [p.PresenterDraft, p.SemanticReview, p.PresenterQualityReview]


@pytest.mark.parametrize(("error", "failed", "outcome"), [
    (narrator.VoiceNarrationServiceError, 2, "provider_paused"),
    (narrator.VoiceNarrationTimeoutError, 2, "provider_paused"),
    (narrator.VoiceNarrationRateLimitError, 1, "provider_paused"),
    (narrator.VoiceNarrationConfigurationError, 1, "configuration_error"),
    (narrator.VoiceNarrationRequestError, 4, "complete"),
    (narrator.VoiceNarrationBudgetError, 4, "complete"),
])
def test_stream_provider_failure_preserves_ready_and_allows_retry(
    voice_client, fake_ai, monkeypatch, error, failed, outcome,
):
    deck = make_deck(5)

    def provider(settings, instructions, payload, schema):
        if schema is p.PresenterDraft and payload["slide_number"] > 1:
            raise error("Simulated provider response.")
        return fake_presenter(settings, instructions, payload, schema)

    monkeypatch.setattr(p, "request_narration_json", provider)
    slides, events = deck_stream(voice_client, deck, **AI)
    assert [slide["narration_status"] for slide in slides] == ["ready", *(["failed"] * failed)]
    assert slides[0]["instructor_review"]
    assert all(not slide["instructor_review"] and slide["plan"]["source_review_status"] != "VALIDATION_FAILED"
               for slide in slides[1:])
    assert events[-1]["outcome"] == outcome
    assert events[-1]["metrics"]["writer_calls"] == failed + 1
    assert [event["slide_number"] for event in events if event["type"] == "writing"] == list(range(1, failed + 2))
    monkeypatch.setattr(p, "request_narration_json", fake_presenter)
    retried, _ = deck_stream(voice_client, deck, **AI, slide_numbers=[2, 3, 4, 5])
    assert len(retried) == 4 and all(slide["instructor_review"] for slide in retried)


def test_a_success_resets_consecutive_outages_and_cancellation_stops_dispatch(monkeypatch):
    deck = Presentation()
    for i in range(1, 5):
        text(deck, f"Slide {i}", "Close the folder before you leave.")
    source = source_for(deck)
    calls = []

    def provider(settings, instructions, payload, schema):
        if schema is p.PresenterDraft:
            number = payload["slide_number"]
            calls.append(number)
            if number % 2:
                raise narrator.VoiceNarrationServiceError("Simulated loss of connection.")
        return fake_presenter(settings, instructions, payload, schema)

    monkeypatch.setattr(p, "request_narration_json", provider)
    slides = list(p.iter_presentation_preview(source, CAPTURE, SETTINGS))
    assert [slide.narration_status for slide in slides] == ["failed", "ready", "failed", "ready"]
    assert calls == [1, 2, 3, 4]
    stop = Event()
    results = p.iter_presentation_preview(source, CAPTURE, SETTINGS, cancellation=stop)
    assert next(results).slide_number == 1
    stop.set()
    assert list(results) == [] and calls == [1, 2, 3, 4, 1]


@pytest.mark.parametrize("layout", ["paragraph", "shapes", "table"])
def test_condition_and_both_responses_stay_together_in_each_layout(layout):
    deck = Presentation()
    trigger = "If the stand latch is loose"
    response = "tag the stand and notify the floor lead."
    if layout == "table":
        table(deck, "Equipment checks", [("Condition", "Response"), (trigger, response)])
    elif layout == "shapes":
        panels(deck, "Equipment checks", [("Controls", [f"{trigger}, {response}"]),
                                          ("Separate duty", ["Record the desk identifier before handover."])])
    else:
        text(deck, "Equipment checks", f"{trigger}, {response} Record the desk identifier before handover.")
    plan = prepared(source_for(deck)).plan.writing_plan
    relation, = [relation for relation in plan.relationships if relation.kind == "conditional_outcome"]
    explanation = relation.explanation.casefold()
    assert all(part in explanation for part in ("stand latch is loose", "tag the stand", "notify the floor lead"))
    assert "desk identifier" not in explanation


def test_one_chart_sentence_can_share_the_turning_point(monkeypatch):
    deck = Presentation()
    slide = text(deck, "Completion rate")
    chart = CategoryChartData()
    chart.categories = ["Q1", "Q2", "Q3"]
    chart.add_series("Completion rate", [.84, .91, .88], number_format="0%")
    slide.shapes.add_chart(XL_CHART_TYPE.LINE, Inches(1), Inches(2), Inches(7), Inches(4), chart)
    script = "Completion rose from 84% in Q1 to 91% in Q2, then fell to 88% in Q3."
    calls = []

    def provider(settings, instructions, payload, schema):
        calls.append(schema)
        if schema is p.PresenterDraft:
            return presenter_draft(payload, script)
        if schema is p.SemanticReview:
            return schema(findings=[], coverage=[{"fact_id": fact["fact_id"], "excerpts": ["S1"]}
                                                 for fact in payload["evidence"]])
        return schema(findings=[])

    monkeypatch.setattr(p, "request_narration_json", provider)
    result, = p.preview_presentation(source_for(deck), CAPTURE, SETTINGS).slides
    assert result.script == script and result.instructor_review
    assert calls == [p.PresenterDraft, p.SemanticReview, p.PresenterQualityReview]
