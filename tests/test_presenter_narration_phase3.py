"""Evidence-driven presenter planning and the single-slide writing flow."""

from io import BytesIO

from PIL import Image
import pytest
from pptx import Presentation
from pptx.util import Inches

from src.voice_generator.src.core.config import Settings
from src.voice_generator.src.voice_engine import presentation as p
from src.voice_generator.src.voice_engine.presenter import SemanticReview
from src.voice_generator.src.voice_engine.presenter_planning import build_presenter_writing_plan, relevant_neighbor


def _add_text_slide(deck, title, text):
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = title
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(7), Inches(3)).text = text
    return slide


def _add_table_slide(deck, title, rows):
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = title
    table = slide.shapes.add_table(len(rows), len(rows[0]), Inches(1), Inches(2), Inches(7), Inches(2)).table
    for index, values in enumerate(rows):
        for column, value in enumerate(values):
            table.cell(index, column).text = value


def _source(deck):
    stream = BytesIO()
    deck.save(stream)
    stream.seek(0)
    return p.read_presentation(stream, "training.pptx")


def _writing_plan(slide, *, style="presenter", target=None):
    facts = [item for item in p.classify_presenter_sources(slide, "") if item.role == "instruction"]
    structure = p.understand_slide(slide, facts, topic=slide.title, description="")
    return build_presenter_writing_plan(structure, facts, objective=p._learning_objective(slide), style=style,
                                        target_duration_seconds=target, previous=None, following=None)


@pytest.mark.parametrize(("title", "text", "purpose"), [
    ("Mural workshop", "Learning objective: Plan the workshop stations.", "orientation"),
    ("Printing terminology", "Registration means alignment of the color layers.", "definition"),
    ("Setting up the press", "1. Center the paper.\n2. Align the registration marks.\n3. Check the proof.", "procedure"),
    ("Print drying period", "Leave each print for at least 25 minutes. If it smudges, inform the workshop lead.", "decision"),
    ("Studio safety", "Do not touch the press while the handle is moving.", "decision"),
    ("Key takeaways", "Center the paper and check the proof before printing.", "recap"),
])
def test_slide_purpose_and_mandatory_evidence(title, text, purpose):
    deck = Presentation()
    _add_text_slide(deck, title, text)
    slide, = _source(deck).slides
    plan = _writing_plan(slide)
    assert plan.purpose == purpose
    assert set(plan.mandatory_fact_ids) == {key for group in plan.teaching_points for key in group.evidence_ids}
    if purpose in {"procedure", "decision"}:
        assert plan.emphasis_fact_ids


@pytest.mark.parametrize(("title", "rows", "purpose"), [
    ("Market scenarios", [("Option", "Cost", "Run length"), ("Short run", "$1200", "3 days"), ("Full run", "$3800", "9 days")], "comparison"),
    ("Team responsibilities", [("Role", "Duty"), ("Workshop lead", "Checks the proof."), ("Studio manager", "Approves the run.")], "responsibility"),
])
def test_table_plan_keeps_rows_together(title, rows, purpose):
    deck = Presentation()
    _add_table_slide(deck, title, rows)
    slide, = _source(deck).slides
    plan = _writing_plan(slide)
    assert plan.purpose == purpose
    for row in slide.native_tables[0].rows[1:]:
        point, = [point for point in plan.teaching_points if row.evidence_id in point.evidence_ids]
        assert point.evidence_ids == [row.evidence_id]
        assert all(cell.text.rstrip(".") in point.teaching_point for cell in row.cells)


def test_word_budget_uses_concepts_and_style_without_removing_mandatory_facts():
    def planned(text):
        return p.PresentationSlide(slide_number=2, title="Workshop supplies", audit_references=[], evidence=[
            p.SlideEvidence(evidence_id="label", kind="text", text=text),
        ])

    short = planned("The cards come in blue paper.")
    verbose = planned("The cards are the items supplied as part of the set of printed materials in blue paper.")
    assert _writing_plan(short).suggested_words == _writing_plan(verbose).suggested_words
    plans = [_writing_plan(short, style=style) for style in ("brief", "presenter", "detailed")]
    assert plans[0].suggested_words < plans[1].suggested_words < plans[2].suggested_words
    timed = _writing_plan(short, style="detailed", target=5)
    assert timed.suggested_words < plans[2].suggested_words
    assert timed.mandatory_fact_ids == plans[2].mandatory_fact_ids


def test_pacing_leaves_room_for_table_relationships_and_keeps_sparse_definitions_short():
    deck = Presentation()
    _add_table_slide(deck, "Operator checks", [("Component", "Limit", "Failure response"),
                    ("Pin", "18 to 24 mm", "Suspend the check."),
                    ("Gauge", "At most 32 N", "Notify the metrology lead."),
                    ("Timer", "At least 45 seconds", "Repeat the timer check.")])
    _add_text_slide(deck, "Dispatch terminology", "A dispatch window goes from opening collection to final handoff.\n"
                    "An exception log names the reason a dispatch window was missed and the coordinator who reviewed the entry.")
    dense, sparse = _source(deck).slides
    assert _writing_plan(sparse).suggested_words < _writing_plan(dense).suggested_words < 130
    assert len(_writing_plan(dense).mandatory_fact_ids) == 3


@pytest.mark.parametrize("exhaust", [False, True])
def test_technical_terms_from_native_pptx_reach_generation_and_accuracy_review(monkeypatch, exhaust):
    deck = Presentation()
    _add_table_slide(deck, "Display intake", [("Option", "Required record"), ("Class Amber", "Intake Log")])
    slide = deck.slides[0]
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(7), Inches(.5)).text = "Inspect the HEPA filter before starting."
    slide.notes_slide.notes_text_frame.text = "Notify the QA lead if the indicator turns red."
    picture = BytesIO()
    Image.new("RGB", (10, 10)).save(picture, format="PNG")
    picture.seek(0)
    shape = slide.shapes.add_picture(picture, Inches(1), Inches(5))
    shape._element.nvPicPr.cNvPr.set("descr", "The marker is labeled VALVE-ALPHA.")
    source = _source(deck)
    sent = []
    correct = ("Before starting, inspect the HEPA filter. For Class Amber, use the Intake Log. "
               "If the indicator turns red, notify the QA lead. The marker is labeled VALVE-ALPHA.")

    def model(settings, instructions, payload, response_model):
        sent.append(response_model)
        if response_model is p.PresenterQualityReview:
            assert payload["content_structure"]["tables"]
            return response_model(findings=[])
        terms = payload["required_technical_terms"]
        assert {"HEPA", "Class Amber", "Intake Log", "QA", "VALVE-ALPHA"} <= {term for group in terms.values() for term in group}
        ids = {key: next(f["fact_id"] for f in payload["evidence"] if key in f["text"])
               for key in ("HEPA", "Class Amber", "QA", "VALVE-ALPHA")}
        if response_model is p.PresenterDraft:
            if "review_feedback" in payload:
                assert payload["review_stage"] == "local_validation"
                assert f"{ids['HEPA']}: keep HEPA" in payload["review_feedback"]
                assert payload["affected_facts"][0]["source"] == "Inspect the HEPA filter before starting."
            script = correct.replace("HEPA filter", "filter") if exhaust or len(sent) == 1 else correct
            return response_model(spoken_explanation=script, teaching_plan={"learning_objective": "Explain intake",
                                  "groups": [{"teaching_point": "Explain the controls", "evidence_ids": list(ids.values())}]})
        return response_model(findings=[], coverage=[{"fact_id": key, "excerpts": [f"S{i}"]}
                                                     for i, key in enumerate(ids.values(), 1)])

    monkeypatch.setattr(p, "request_narration_json", model)
    options = p.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True, slide_number=1,
                                          single_slide_review=True, include_rejected_draft=True)
    result, = p.preview_presentation(source, options, Settings(_env_file=None, llm_api_key="fixture")).slides
    assert result.draft_attempts[0].rejections[0].stage == "local_validation"
    if exhaust:
        assert sent == [p.PresenterDraft] * 3
        assert result.ai_status == "needs_revision" and result.plan.accuracy_status == "FAILED"
        assert result.script == correct.replace("HEPA filter", "filter") and not result.instructor_review
    else:
        assert sent == [p.PresenterDraft, p.PresenterDraft, SemanticReview, p.PresenterQualityReview]
        assert result.ai_status == "written" and result.script == correct and result.instructor_review


@pytest.mark.parametrize("text", [
    "Read the table as a list of tasks. The lead approves the work.",
    "Each row identifies a product and gives its price. Canvas costs eighty dollars.",
    "Check the proof. Sign the form. Complete each step in sequence: check, then sign.",
])
def test_delivery_gate_rejects_table_framing_and_repeated_procedure(text):
    with pytest.raises(p.PresenterDeliveryError):
        p._check_presenter_delivery(text, text, [])


@pytest.mark.parametrize(("text", "response", "facets"), [
    ("Keep the room below 22 degrees during drying.", "If it reaches 22 degrees, inform the studio manager.",
     (["technical_limits"], ["decision"])),
    ("Plan materials, facilitators, schedules, supplies, printing stations, and cleanup for the workshop.",
     "The workshop covers printmaking techniques, paper selection, registration marks, proof inspection, and drying racks.",
     (["introduction"], [])),
])
def test_phrase_overlap_check_allows_short_fixed_wording_but_rejects_lifted_prose(text, response, facets):
    script = f"{text} {response}"
    facts = [p.PresenterFact(fact_id=key, text=wording, kind="text", role="instruction", facets=tags)
             for key, wording, tags in zip(("a", "b"), (text, response), facets, strict=True)]
    p._check_presenter_delivery(script, script, facts)
    general_prose = [fact.model_copy(update={"facets": []}) for fact in facts]
    with pytest.raises(p.PresenterDeliveryError, match="reads the source prose aloud"):
        p._check_presenter_delivery(script, script, general_prose)


def test_selected_slide_gets_related_titles_and_retains_only_explicit_draft_history(monkeypatch):
    deck = Presentation()
    _add_text_slide(deck, "Workshop arrival", "Learning objective: Open the lobby at noon.")
    _add_text_slide(deck, "Workshop check-in", "Record each attendee's name in the attendance log on arrival.")
    _add_text_slide(deck, "Workshop seating", "Learning objective: Put seating cards next to the aisle.")
    _add_text_slide(deck, "Airport baggage handling", "Close the loading door.")
    source = _source(deck)
    correct = "As each attendee arrives, record their name in the attendance log."
    attempted = []

    def model(settings, instructions, payload, response_model):
        assert "noon" not in str(payload) and "seating cards" not in str(payload)
        if response_model is p.PresenterQualityReview:
            return response_model(findings=[])
        fact, = payload["evidence"]
        if response_model is p.PresenterDraft:
            assert payload["writing_plan"]["previous_context"]["topic"] == "Workshop arrival"
            assert payload["writing_plan"]["next_context"]["topic"] == "Workshop seating"
            attempted.append(payload)
            return response_model(spoken_explanation=(f"Let's discuss workshop check-in. {correct}" if len(attempted) == 1 else correct),
                                  teaching_plan={"learning_objective": "Record arrivals", "key_message": "Log each attendee on arrival",
                                                 "groups": [{"teaching_point": "Use the attendance log at arrival", "evidence_ids": [fact["fact_id"]]}]})
        return SemanticReview(findings=[], coverage=[{"fact_id": fact["fact_id"], "excerpts": [correct]}])

    monkeypatch.setattr(p, "request_narration_json", model)
    settings = Settings(_env_file=None, llm_api_key="test-only", llm_model="gpt-4o-mini", openai_model="gpt-5.6-luna")
    options = p.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True, slide_number=2,
                                          single_slide_review=True, include_rejected_draft=True)
    reviewed, = p.preview_presentation(source, options, settings).slides
    assert reviewed.slide_number == 2 and reviewed.ai_status == "written" and reviewed.script == correct
    assert reviewed.diagnostics.llm_model == "gpt-5.6-luna"
    assert reviewed.plan.writing_plan.key_message == "Record each attendee's name in the attendance log on arrival."
    assert reviewed.plan.writing_plan.teaching_points[0].evidence_ids == reviewed.plan.required_spoken_fact_ids
    rejected, accepted = reviewed.draft_attempts
    assert rejected.original_script.startswith("Let's discuss") and rejected.outcome == "rejected"
    assert rejected.rejections[0].code == "PRESENTER_QUALITY_REJECTED"
    assert accepted.outcome == "verified" and reviewed.plan.model_review_calls == 2
    private, = p.preview_presentation(source, options.model_copy(update={"include_rejected_draft": False}), settings).slides
    assert private.draft_attempts == [] and private.ai_draft is None
    assert relevant_neighbor(p.PresenterScriptGenerator(source, options, settings).outline, 2, 1, "Workshop seating") is None
