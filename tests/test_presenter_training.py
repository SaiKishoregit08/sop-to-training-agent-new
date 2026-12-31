"""Representative presenter narration inputs with no production SOP text."""

from base64 import b64decode
from io import BytesIO

from pptx import Presentation
from pptx.util import Inches
import pytest

from src.voice_generator.src.core.config import Settings
from src.voice_generator.src.voice_engine import presentation
from src.voice_generator.src.voice_engine.contracts import PresenterCoverage
from src.voice_generator.src.voice_engine.presenter import SemanticReview, fact_changes
from src.voice_generator.src.voice_engine.presentation import (
    PresentationPreviewOptions, PresentationSynthesisOptions, prepare_presentation_audio,
    classify_presenter_sources, preview_presentation, read_presentation,
)
from tests.test_powerpoint_voice import presenter_draft


def representative_decks() -> dict[str, bytes]:
    def slide(deck, title, body=(), notes=""):
        item = deck.slides.add_slide(deck.slide_layouts[5])
        item.shapes.title.text = title
        if body:
            box = item.shapes.add_textbox(Inches(.7), Inches(1.5), Inches(8), Inches(3))
            box.text = "\n".join(body)
        if notes:
            item.notes_slide.notes_text_frame.text = notes
        return item

    def saved(deck):
        stream = BytesIO()
        deck.save(stream)
        return stream.getvalue()

    technical = Presentation()
    slide(technical, "Gauge verification — Revision 7.2", [
        "Document ID: ENG-GV-012", "Effective date: 2026-08-03", "SECTION 2.0 | P. 5",
        "Learning objective: Verify the reference gauge before recording the inspection.",
    ])
    controls = slide(technical, "Gauge limits")
    table = controls.shapes.add_table(3, 4, Inches(.7), Inches(2), Inches(8.5), Inches(1)).table
    for row, cells in enumerate([
        ("Check", "Limit", "Required response", "Source"),
        ("Reference pressure", "≤ 4 bar", "If the pressure exceeds the limit, isolate the gauge.", "p. 5"),
        ("Stabilization time", "at least 3 minutes", "Record the stabilized reading in FORM-INS-032.", "p. 6"),
    ]):
        for col, value in enumerate(cells):
            table.cell(row, col).text = value
    checks = slide(technical, "Verification sequence")
    for top, left, text in [(3.0, 5.2, "4. Sign the inspection record."), (2.0, .7, "1. Verify the gauge identifier."),
                            (2.0, 5.2, "3. Record the stabilized reading."), (3.0, .7, "2. Confirm the reference connection.")]:
        checks.shapes.add_textbox(Inches(left), Inches(top), Inches(4), Inches(.35)).text = text
    for item in technical.slides:
        item.shapes.add_textbox(Inches(.5), Inches(7), Inches(8), Inches(.25)).text = "Internal use only | page reference"

    safety = Presentation()
    slide(safety, "Handling damaged carts", [
        "The floor supervisor must stop use of a damaged cart.",
        "If a cart cannot be moved safely, isolate the area and notify the response lead.",
        "Do not return a cart to service unless the floor supervisor approves the inspection record.",
    ])
    slide(safety, "Isolation layout", notes="Presenter notes: The diagram shows a barrier between the cart and the pedestrian lane.")
    unreadable = slide(safety, "")
    image = BytesIO(b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII="))
    unreadable.shapes.add_picture(image, Inches(1), Inches(1))

    business = Presentation()
    slide(business, "Customer handoffs", [
        "A handoff transfers ownership of a request to the next team while preserving the customer context.",
        "The account lead records the open issue and named owner in the handoff log before closing the meeting.",
    ])
    slide(business, "Reviewing open requests", [
        "Review the account handoff log at the weekly meeting. Escalate a request when the owner has not accepted it by Friday.",
        "Include the customer’s requested outcome and any unresolved commitments in the escalation.",
    ])
    slide(business, "Key takeaways", ["Record the open issue and named owner. Review outstanding requests at the weekly meeting."])
    return {"technical-controls.pptx": saved(technical), "safety-training.pptx": saved(safety),
            "business-handoffs.pptx": saved(business)}


def test_representative_presentations_preserve_content_without_reading_metadata_or_placeholders():
    decks = {name: read_presentation(BytesIO(data), name) for name, data in representative_decks().items()}
    settings = Settings(_env_file=None)
    previews = {name: preview_presentation(source, PresentationPreviewOptions(), settings)
                for name, source in decks.items()}
    cover, table, procedure = previews["technical-controls.pptx"].slides
    assert "SECTION 2.0 | P. 5" in cover.audit_references
    assert all(token not in cover.script for token in ("7.2", "ENG-GV-012", "2026-08-03", "P. 5"))
    assert "at most 4 bar" in table.script and "FORM-INS-032" in table.script and "p. 5" not in table.script
    assert procedure.script.index("reference connection") < procedure.script.index("stabilized reading")
    assert "procedure" in procedure.plan.content_types
    business = previews["business-handoffs.pptx"].slides
    assert business[0].plan.metrics.word_count > 0 and "summary" in business[-1].plan.content_types
    assert "Before closing the meeting, the account lead uses the handoff log to record the open issue and named owner." in business[0].script
    assert all(slide.plan.source_review_status == "PPTX_GROUNDED_REVIEW_REQUIRED" for slide in business)
    safety = previews["safety-training.pptx"]
    assert safety.slides[2].script == "" and safety.slides[2].needs_description
    _, audio, issues, _ = prepare_presentation_audio(decks["safety-training.pptx"], PresentationSynthesisOptions(
        source_sha256=safety.source_sha256, scripts={slide.slide_number: slide.script for slide in safety.slides},
        review_confirmed=True, narration_mode="deterministic",
    ))
    assert [segment.slide_number for segment in audio] == [1, 2]
    assert any(issue.code == "EMPTY_SLIDE" for issue in issues)


def test_visual_description_only_does_not_request_an_inferred_explanation(monkeypatch):
    deck = representative_decks()["safety-training.pptx"]
    source = read_presentation(BytesIO(deck), "safety.pptx")

    def provider(settings, prompt, payload, response_model):
        if response_model is presentation.PresenterDraft:
            return presenter_draft(payload, "A barrier separates the cart from the pedestrian lane.")
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        fact, = payload["evidence"]
        return response_model(findings=[], coverage=[{"fact_id": fact["fact_id"], "excerpts": ["S1"]}])

    monkeypatch.setattr(presentation, "request_narration_json", provider)
    result = preview_presentation(source, PresentationPreviewOptions(
        narration_mode="llm", allow_external_llm=True, slide_number=2,
    ), Settings(_env_file=None, llm_api_key="fixture"))
    assert result.slides[0].script == "A barrier separates the cart from the pedestrian lane."
    assert result.slides[0].ai_status == "written" and result.slides[0].instructor_review


def test_controlled_cover_keeps_the_scope_and_copy_instruction_without_requiring_metadata():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(.5)).text = "SOP-OPS-714: Inspection handoffs"
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(2)).text = (
        "Inspection handoffs | Version 9.4 | Effective: 2026-11-08\n"
        "RECEIVING & DISPATCH\nDepartment: Receiving & Dispatch\n"
        "Document Authority\nA. Trainer (Head of Document Control)\n"
        "Supersedes v8.2; previous revisions are obsolete.\n"
        "Mandatory compliance for the receiving and dispatch teams.\n"
        "This SOP is an APPROVED controlled document. No draft watermarks apply. "
        "Printed copies are uncontrolled. Always follow the master copy."
    )
    stream = BytesIO()
    deck.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "controlled-cover.pptx")
    selected = source.slides[0]
    facts = [fact.text for fact in classify_presenter_sources(selected, "") if fact.role == "instruction"]
    assert facts == [
        "Inspection handoffs", "Mandatory compliance for the receiving and dispatch teams.",
        "Printed copies are uncontrolled. Always follow the master copy.",
    ]
    assert any("Version 9.4" in item for item in selected.audit_references)
    assert any("A. Trainer" in item for item in selected.audit_references)
    assert "RECEIVING & DISPATCH" in selected.audit_references


def test_slide_review_ignores_section_ranges_but_preserves_numeric_operating_limits(monkeypatch):
    deck = Presentation()
    first = deck.slides.add_slide(deck.slide_layouts[5])
    first.shapes.title.text = "Gauge checks"
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Test pressure"
    section = "SECTION 1.0–2.0 | P. 1"
    page_range = "Source: Sections 4.1 to 4.3 / Pages 6–7"
    inline_citation = "(Sections 3.1–3.2 | pp. 9–10)"
    requirement = "Maintain test pressure from 1.0 to 2.0 bar."
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(2)).text = (
        f"{section}\n{page_range}\n{requirement} {inline_citation}"
    )
    stream = BytesIO()
    deck.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "pressure-check.pptx")
    assert source.slides[1].audit_references == [section, page_range, inline_citation]
    evidence, = source.slides[1].evidence
    assert evidence.text == requirement
    rewritten = "The test pressure must remain between one and two bar."

    def author_and_review(settings, prompt, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        fact, = payload["evidence"]
        assert fact["text"] == requirement
        if response_model is presentation.PresenterDraft:
            assert payload["slide_number"] == 2
            return presenter_draft(payload, rewritten)
        return SemanticReview(findings=[], coverage=[PresenterCoverage(fact_id=fact["fact_id"], excerpts=[rewritten])])

    monkeypatch.setattr(presentation, "request_narration_json", author_and_review)
    options = PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True,
                                         slide_number=2, single_slide_review=True)
    result = preview_presentation(source, options, Settings(_env_file=None, llm_api_key="fixture"))
    selected, = result.slides
    assert selected.script == rewritten and selected.ai_status == "written" and selected.instructor_review


def test_table_source_header_without_powerpoint_header_flag_stays_in_audit():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(Inches(.5), Inches(.3), Inches(8), Inches(.4)).text = "Instrument limits"
    slide.shapes.add_textbox(Inches(.5), Inches(1), Inches(5), Inches(.25)).text = "SECTION 4.0 — INSTRUMENT LIMITS | P. 2"
    table = slide.shapes.add_table(2, 3, Inches(.5), Inches(2), Inches(8), Inches(2)).table
    table.first_row = False
    for number, values in enumerate((
        ("Category", "Control requirement", "Source"),
        ("Gauge EQ-OPS-014", "Maintain pressure from 5 to 50 bar.", "4.0 | p. 2"),
    )):
        for column, value in enumerate(values):
            table.cell(number, column).text = value
    stream = BytesIO()
    deck.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "limits.pptx")
    slide, = source.slides
    assert slide.title == "Instrument limits"
    assert "SECTION 4.0 — INSTRUMENT LIMITS | P. 2" in slide.audit_references
    assert "Source: 4.0 | p. 2" in slide.audit_references
    fact, = [fact for fact in classify_presenter_sources(slide, "") if fact.role == "instruction"]
    assert fact.text == "Category: Gauge EQ-OPS-014; Control requirement: Maintain pressure from 5 to 50 bar."
    assert presentation.instruction_values(fact.text) == {5, 14, 50}


def test_numbered_definition_cards_keep_terms_attached_to_definitions():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Key definitions"
    for number, (title, definition) in enumerate((
        ("Hold time", "The period for which the sample stays in the cabinet."),
        ("Release point", "The stage when review of the sample is complete."),
    ), 1):
        slide.shapes.add_textbox(Inches(.75), Inches(number + .7), Inches(.23), Inches(.24)).text = str(number)
        slide.shapes.add_textbox(Inches(1.25), Inches(number + .6), Inches(6), Inches(.24)).text = title
        slide.shapes.add_textbox(Inches(1.25), Inches(number + .9), Inches(6), Inches(.24)).text = definition
    stream = BytesIO()
    deck.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "definitions.pptx")
    slide, = source.slides
    assert [fact.text for fact in classify_presenter_sources(slide, "") if fact.role == "instruction"] == [
        "Hold time: The period for which the sample stays in the cabinet.",
        "Release point: The stage when review of the sample is complete.",
    ]


def test_horizontal_sequence_follows_the_columns_despite_staggered_card_heights():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Instrument check"
    slide.shapes.add_textbox(Inches(1), Inches(1.5), Inches(6), Inches(.25)).text = "Verification Procedure — Sequence"
    for x, y, label, body in (
        (1, 2.4, "Reference", "Confirm the reference gauge."),
        (2, 2.2, "Reading", "Record the display value."),
        (3, 2.1, "Result", "Check the recorded result."),
    ):
        slide.shapes.add_textbox(Inches(x), Inches(y), Inches(.85), Inches(.25)).text = label
        slide.shapes.add_textbox(Inches(x), Inches(y + .4), Inches(.85), Inches(.25)).text = body
    stream = BytesIO()
    deck.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "sequence.pptx")
    slide, = source.slides
    assert [item.text for item in slide.evidence] == [
        "1. Confirm the reference gauge.", "2. Record the display value.", "3. Check the recorded result.",
    ]


def test_scope_columns_keep_applicable_locations_separate_from_exclusions():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    for text, x, y in (
        ("Purpose & Scope", 0.6, 0.3), ("Applicability", 0.6, 1.2), ("Exclusions", 5.3, 1.2),
        ("This procedure applies to instrument checks conducted in:", 0.6, 1.6),
        ("Out of Scope: Installation", 5.3, 1.6), ("Test laboratory", 0.6, 2.2),
        ("Initial installation is excluded from this procedure.", 5.3, 2.0),
        ("Assembly area", 0.6, 2.6), ("Out of Scope: Routine Cleaning", 5.3, 2.7),
        ("Routine cleaning is separately controlled.", 5.3, 3.1),
    ):
        slide.shapes.add_textbox(Inches(x), Inches(y), Inches(4), Inches(.3)).text = text
    stream = BytesIO()
    deck.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "synthetic-scope.pptx")
    selected = source.slides[0]
    assert selected.title == "Purpose & Scope"
    assert [fact.text for fact in classify_presenter_sources(selected, "") if fact.role == "instruction"] == [
        "This procedure applies to instrument checks conducted in Test laboratory and Assembly area.",
        "Out of Scope: Installation. Initial installation is excluded from this procedure.",
        "Out of Scope: Routine Cleaning. Routine cleaning is separately controlled.",
    ]


def test_independent_review_feedback_explains_the_rejection():
    feedback = SemanticReview.model_validate({
        "findings": ["The draft omitted the separate cleaning procedure."],
        "coverage": [{"fact_id": "cleaning", "excerpts": []}],
    })
    with pytest.raises(presentation.VoiceGateError, match="omitted the separate cleaning procedure"):
        presentation.verify_fact_coverage([], "Review the installation procedure.", feedback)


def test_unreadable_review_retries_the_same_draft(monkeypatch):
    source = read_presentation(BytesIO(representative_decks()["technical-controls.pptx"]), "technical.pptx")
    script = "Verify the reference gauge before you record the inspection."
    requests = []

    def author_and_review(settings, prompt, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        requests.append((response_model, payload))
        if response_model is presentation.PresenterDraft:
            return presenter_draft(payload, script)
        if len(requests) == 2:
            raise presentation.VoiceNarrationResponseError("Invalid JSON response")
        fact, = payload["evidence"]
        return response_model(findings=[], coverage=[{"fact_id": fact["fact_id"], "excerpts": ["S1"]}])

    monkeypatch.setattr(presentation, "request_narration_json", author_and_review)
    options = PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True,
                                         slide_number=1, single_slide_review=True)
    result, = preview_presentation(source, options, Settings(_env_file=None, llm_api_key="fixture")).slides
    assert result.script == script and result.ai_status == "written" and result.instructor_review
    assert requests[1] == requests[2]
    assert result.plan.model_draft_calls == 1 and result.plan.model_review_calls == 2


def test_review_repairs_missing_passage_without_redrafting(monkeypatch):
    source = read_presentation(BytesIO(representative_decks()["technical-controls.pptx"]), "technical.pptx")
    script = "Confirm the reference gauge before you record the inspection."
    reviewed_scripts = []

    def author_and_review(settings, prompt, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        if response_model is presentation.PresenterDraft:
            return presenter_draft(payload, script)
        reviewed_scripts.append(payload["script"])
        fact, = payload["evidence"]
        if "required_coverage_ids" not in payload:
            return response_model.model_validate({"findings": [], "coverage": [{"fact_id": fact["fact_id"], "excerpts": []}]})
        assert payload["required_coverage_ids"] == [fact["fact_id"]]
        return response_model(findings=[], coverage=[{"fact_id": fact["fact_id"], "excerpts": ["S1"]}])

    monkeypatch.setattr(presentation, "request_narration_json", author_and_review)
    options = PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True,
                                         slide_number=1, single_slide_review=True)
    result, = preview_presentation(source, options, Settings(_env_file=None, llm_api_key="fixture")).slides
    assert result.ai_status == "written" and result.instructor_review
    assert reviewed_scripts == [script, script]
    assert result.plan.model_draft_calls == 1 and result.plan.model_review_calls == 2


def test_last_retry_rewrites_the_whole_lesson_and_keeps_the_control(monkeypatch):
    slide = presentation.PresentationSlide(slide_number=1, title="Returns desk", audit_references=[], evidence=[
        presentation.SlideEvidence(evidence_id="condition", kind="text", text="Keep returned items in the cabinet for at least 15 minutes."),
        presentation.SlideEvidence(evidence_id="handoff", kind="text", text="Notify the service lead after recording the return."),
    ])
    source = presentation.PresentationSource(filename="returns.pptx", source_sha256="a" * 64, slides=[slide],
                                             dimensions=presentation.SlideDimensions(width_emu=12, height_emu=8))
    attempts = []
    script = "Keep returned items in the cabinet for at least 15 minutes. Once you record the return, inform the service lead."

    def provider(settings, instructions, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        if response_model is presentation.PresenterDraft:
            attempts.append(payload)
            if len(attempts) < 3:
                return presenter_draft(payload, "Keep returned items in the cabinet for 20 minutes.")
            assert "missing values: 15" in payload["review_feedback"].lower()
            return presenter_draft(payload, script)
        assert payload["script"] == script
        return response_model(findings=[], coverage=[{"fact_id": "condition", "excerpts": ["S1"]},
                                                     {"fact_id": "handoff", "excerpts": ["S2"]}])

    monkeypatch.setattr(presentation, "request_narration_json", provider)
    options = PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True,
                                         slide_number=1, single_slide_review=True)
    result, = preview_presentation(source, options, Settings(_env_file=None, llm_api_key="fixture")).slides
    assert result.ai_status == "written" and result.instructor_review and result.ai_draft is None
    assert result.plan.model_draft_calls == 3 and result.plan.model_review_calls == 1


def test_review_allows_rephrased_exclusions_and_stated_benefits(monkeypatch):
    selected = Presentation()
    slide = selected.slides.add_slide(selected.slide_layouts[5])
    slide.shapes.title.text = "Procedure scope"
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(2)).text = (
        "Routine installation or initial calibration is excluded from the procedure. Adherence prevents accidental damage."
    )
    stream = BytesIO()
    selected.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "synthetic-benefit.pptx")
    script = "The procedure excludes routine installation and initial calibration. This helps prevent accidental damage."

    def author_and_review(settings, prompt, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            return response_model(findings=[])
        if response_model is presentation.PresenterDraft:
            return presenter_draft(payload, script)
        fact, = payload["evidence"]
        assert payload["script_passages"] == {
            "S1": "The procedure excludes routine installation and initial calibration.",
            "S2": "This helps prevent accidental damage.",
        }
        return SemanticReview(findings=[], coverage=[PresenterCoverage(fact_id=fact["fact_id"], excerpts=["S1", "S2"])])

    monkeypatch.setattr(presentation, "request_narration_json", author_and_review)
    options = PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True,
                                         slide_number=1, single_slide_review=True)
    result = preview_presentation(source, options, Settings(_env_file=None, llm_api_key="fixture"))
    selected, = result.slides
    assert selected.script == script and selected.ai_status == "written"
    assert " ".join(selected.plan.fact_coverage[0].excerpts) == script


def test_unlicensed_rationale_retries_then_uses_local_script(monkeypatch):
    deck = representative_decks()["technical-controls.pptx"]
    source = read_presentation(BytesIO(deck), "technical.pptx")

    def fabricated_rationale(settings, prompt, payload, response_model):
        assert response_model is presentation.PresenterDraft
        return presenter_draft(payload, "Verify the reference gauge before recording the inspection to improve product safety.")

    monkeypatch.setattr(presentation, "request_narration_json", fabricated_rationale)
    result = preview_presentation(source, PresentationPreviewOptions(
        narration_mode="llm", allow_external_llm=True, slide_number=1,
    ), Settings(_env_file=None, llm_api_key="fixture"))
    slide = result.slides[0]
    assert slide.ai_status == "needs_revision" and slide.plan.accuracy_status == "FAILED" and not slide.instructor_review
    assert slide.plan.model_draft_calls == 2 and slide.plan.model_review_calls == 0


def test_presenter_fallback_teaches_native_decisions_and_tables(monkeypatch):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Station checks"
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(2)).text = (
        "Inspect the gauge before recording the result.\n"
        "CONDITION\nIf the reading exceeds 8 bar during the test\nAbort the check immediately.\n"
        "Run a 15-minute test cycle while monitoring the display and sound level."
    )
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Roles and checks"
    cells = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(8), Inches(1)).table
    duty = "Reviews the log within 30 minutes and notifies the station lead."
    for row, values in enumerate((("Role", "Source instruction"), ("Shift Coordinator", duty))):
        for column, value in enumerate(values):
            cells.cell(row, column).text = value
    slide.notes_slide.notes_text_frame.text = duty
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Operating limits"
    cells = slide.shapes.add_table(2, 4, Inches(1), Inches(2), Inches(8), Inches(1)).table
    for row, values in enumerate((
        ("Control parameter", "Applicable material / zone", "Mandatory quantitative limit", "Monitoring method"),
        ("Hold time", "Kit staging", "NMT 4 hours unless the supervisor approves an extension", "Staging log"),
    )):
        for column, value in enumerate(values):
            cells.cell(row, column).text = value
    stream = BytesIO()
    deck.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "station.pptx")

    def unavailable(*args):
        raise presentation.VoiceNarrationProviderError("Connection unavailable")

    monkeypatch.setattr(presentation, "request_narration_json", unavailable)
    result = preview_presentation(source, PresentationPreviewOptions(
        narration_mode="llm", allow_external_llm=True,
    ), Settings(_env_file=None, llm_api_key="fixture"))
    assert all(item.ai_status == "needs_revision" and not item.script for item in result.slides)
    result = preview_presentation(source, PresentationPreviewOptions(), Settings(_env_file=None))
    checks, roles, limits = result.slides
    assert all(item.ai_status == "not_requested" for item in result.slides)
    assert "Before recording the result, inspect the gauge." in checks.script
    assert "If the reading exceeds 8 bar during the test, abort the check immediately." in checks.script
    assert "Run a 15-minute test cycle. During that test cycle, monitor the display and sound level." in checks.script
    assert roles.script == f"The Shift Coordinator {duty[0].lower()}{duty[1:]}"
    assert any(item.text == duty for item in roles.evidence)
    assert "For kit staging, the limit for hold time is no more than 4 hours unless the supervisor approves an extension." in limits.script
    assert "For monitoring, use Staging log." in limits.script
    _, drafts, _, _ = prepare_presentation_audio(source, PresentationSynthesisOptions(
        source_sha256=source.source_sha256, review_confirmed=True, narration_mode="deterministic",
        scripts={item.slide_number: item.script for item in result.slides},
    ))
    assert len(drafts) == 3


@pytest.mark.parametrize("first_failure", ["missing_evidence", "unknown_evidence", "readback", "disconnected_delivery"])
def test_ai_teaches_a_generic_slide_after_revising_the_draft(monkeypatch, first_failure):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Customer handoff"
    paragraph = (
        "Before the meeting ends, the account lead records the current state of the project and the next agreed "
        "action in the handoff log."
    )
    exception = "If the receiving team has no named owner by Friday, the account lead must notify the service manager."
    reason = "The next team uses the handoff log to pick up the agreed action."
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(2)).text = f"{exception}\n{paragraph}\n{reason}"
    stream = BytesIO()
    deck.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "handoff.pptx")
    objective = "Complete the customer handoff and handle a missing owner"
    script = (
        "Before the meeting ends, the account lead uses the handoff log to capture where the project stands and "
        "the agreed next step. The next team uses that entry to pick up the agreed action. "
        "If the receiving team has no named owner by Friday, the account lead must notify the service manager."
    )
    author_requests = []
    reviewed = []
    deliveries = []

    def provider(settings, instructions, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            assert payload["teaching_plan"]["learning_objective"] == objective
            deliveries.append(payload)
            if first_failure == "disconnected_delivery" and len(deliveries) == 1:
                return response_model(findings=["Connect the record and the missing-owner response."])
            return response_model(findings=[])
        exception_id, record_id, reason_id = (fact["fact_id"] for fact in payload["evidence"])
        if response_model is presentation.PresenterDraft:
            assert "objective_hint" in payload and "evidence_ids" in instructions
            author_requests.append(payload)
            draft = script
            groups = [
                {"teaching_point": "Capture the state and next action for the receiving team", "evidence_ids": [record_id, reason_id]},
                {"teaching_point": "Escalate if no owner is named by Friday", "evidence_ids": [exception_id]},
            ]
            if len(author_requests) == 1 and first_failure == "missing_evidence":
                groups.pop()
            if len(author_requests) == 1 and first_failure == "unknown_evidence":
                groups[-1]["evidence_ids"].append("unknown")
            if len(author_requests) == 1 and first_failure == "readback":
                draft = f"Here are the details. {exception} {paragraph} {reason}"
            if len(author_requests) == 1 and first_failure == "disconnected_delivery":
                draft = script.replace("uses that entry", "uses the handoff log")
            return response_model(spoken_explanation=draft, teaching_plan={"learning_objective": objective, "groups": groups})
        assert response_model is SemanticReview and "teaching_plan" not in payload
        reviewed.append(payload)
        if first_failure == "readback" and len(reviewed) == 1:
            return response_model(findings=[], coverage=[
                {"fact_id": fact["fact_id"], "excerpts": [fact["text"]]} for fact in payload["evidence"]
            ])
        expected = (script.replace("uses that entry", "uses the handoff log")
                    if first_failure == "disconnected_delivery" and len(reviewed) == 1 else script)
        assert payload["script"] == expected
        return response_model(findings=[], coverage=[
            {"fact_id": record_id, "excerpts": ["S1"]}, {"fact_id": reason_id, "excerpts": ["S1", "S2"]},
            {"fact_id": exception_id, "excerpts": ["S3"]},
        ])

    monkeypatch.setattr(presentation, "request_narration_json", provider)
    result, = preview_presentation(source, PresentationPreviewOptions(
        narration_mode="llm", allow_external_llm=True, slide_number=1, single_slide_review=True,
    ), Settings(_env_file=None, llm_api_key="fixture")).slides
    feedback = {
        "missing_evidence": "Missing IDs: slide-001:item-01",
        "unknown_evidence": "Remove the 1 ID(s) that are absent from the evidence.",
        "readback": "mostly reads the source prose aloud",
        "disconnected_delivery": "Connect the record and the missing-owner response",
    }
    assert feedback[first_failure] in author_requests[1]["review_feedback"]
    assert len(author_requests) == 2
    assert len(reviewed) == (2 if first_failure in {"readback", "disconnected_delivery"} else 1)
    assert result.ai_status == "written" and result.instructor_review
    assert result.script == script and result.plan.learning_objective == objective
    assert "teaching_plan" not in result.plan.model_dump()


def test_one_powerpoint_paragraph_can_support_two_reviewed_teaching_points(monkeypatch):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Handoff record"
    slide.shapes.add_textbox(Inches(1), Inches(2), Inches(7), Inches(2)).text = (
        "Before closing the meeting, record the open issue in the handoff log. "
        "If the receiving team has no named owner by Friday, notify the service lead."
    )
    stream = BytesIO()
    deck.save(stream)
    source = read_presentation(BytesIO(stream.getvalue()), "handoff.pptx")
    script = ("Use the handoff log to record the open issue before you close the meeting. "
              "Notify the service lead if the receiving team still has no named owner by Friday.")

    def provider(settings, instructions, payload, response_model):
        if response_model is presentation.PresenterQualityReview:
            assert len(payload["teaching_plan"]["groups"]) == 2
            return response_model(findings=[])
        fact, = payload["evidence"]
        fact_id = fact["fact_id"]
        if response_model is presentation.PresenterDraft:
            return response_model(spoken_explanation=script, teaching_plan={
                "learning_objective": "Complete the handoff and respond to a missing owner",
                "groups": [
                    {"teaching_point": "Record the open issue", "evidence_ids": [fact_id]},
                    {"teaching_point": "Escalate a missing owner", "evidence_ids": [fact_id]},
                ],
            })
        assert payload["script"] == script
        return response_model(findings=[], coverage=[{"fact_id": fact_id, "excerpts": ["S1", "S2"]}])

    monkeypatch.setattr(presentation, "request_narration_json", provider)
    reviewed, = preview_presentation(source, PresentationPreviewOptions(
        narration_mode="llm", allow_external_llm=True, slide_number=1, single_slide_review=True,
    ), Settings(_env_file=None, llm_api_key="fixture")).slides
    assert reviewed.script == script and reviewed.ai_status == "written" and reviewed.instructor_review
    coverage, = reviewed.plan.fact_coverage
    assert " ".join(coverage.excerpts) == script
    assert reviewed.plan.model_draft_calls == reviewed.plan.model_review_calls == 1
    options = PresentationSynthesisOptions(source_sha256=source.source_sha256, review_confirmed=True,
                                           narration_mode="llm", scripts={1: script},
                                           instructor_reviews={1: reviewed.instructor_review})
    _, drafts, _, _ = prepare_presentation_audio(source, options)
    assert script in drafts[0].script_raw
    with pytest.raises(presentation.VoiceGateError, match="exact verified script"):
        prepare_presentation_audio(source, options.model_copy(update={"scripts": {1: f"First, {script}"}}))


def test_moving_a_condition_after_notification_preserves_the_recipient():
    source = "If there is no owner by Friday, notify the service lead."
    assert not fact_changes(source, "Notify the service lead if there is no owner by Friday.")
    assert fact_changes(source, "Notify the project lead if there is no owner by Friday.") == [
        "a required recipient changed (keep service lead)",
    ]
