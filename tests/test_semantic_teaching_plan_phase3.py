"""Phase 3 evidence, planning, and verification against generic and holdout layouts."""

from io import BytesIO
from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches
import pytest

from src.voice_generator.src.core.config import Settings
from src.voice_generator.src.voice_engine import presentation as p
from src.voice_generator.src.voice_engine.narrator import VoiceGateError
from src.voice_generator.src.voice_engine.presenter import SemanticReview, verify_fact_coverage
from tests.benchmarks.presenter_phase5 import panels, table, text
from tests.test_automatic_deck_narration import AI, deck_stream, fake_ai
from tests.test_powerpoint_voice import _post, voice_client


def deck_bytes(deck):
    stream = BytesIO()
    deck.save(stream)
    return stream.getvalue()


def source_for(deck):
    return p.read_presentation(BytesIO(deck_bytes(deck)), "synthetic.pptx")


def prepared(source, number=1):
    settings = Settings(_env_file=None)
    options = p.PresentationPreviewOptions(slide_number=number)
    return p.preview_presentation(source, options, settings).slides[0]


def chart_slide(deck, kind, values=(.84, .91), *, percent=True, second=None):
    slide = text(deck, "Service completion rate")
    chart_data = CategoryChartData()
    chart_data.categories = ["Q1", "Q2"]
    chart_data.add_series("Completion rate", values, number_format="0%" if percent else "0.00")
    if second:
        chart_data.add_series("First contact", second, number_format="0%" if percent else "0.00")
    slide.shapes.add_chart(kind, Inches(1), Inches(2), Inches(7), Inches(4), chart_data)
    return slide


@pytest.mark.parametrize(("kind", "expected"), [
    (XL_CHART_TYPE.BAR_CLUSTERED, "bar"), (XL_CHART_TYPE.COLUMN_CLUSTERED, "column"),
    (XL_CHART_TYPE.LINE, "line"), (XL_CHART_TYPE.PIE, "pie"),
])
def test_supported_native_charts_supply_values_in_original_format(kind, expected):
    deck = Presentation()
    chart_slide(deck, kind)
    slide = prepared(source_for(deck))
    chart, = slide.native_charts
    assert chart.kinds == [expected] and chart.unresolved_reason is None
    series, = chart.series
    assert [(point.category, point.value, point.displayed_value) for point in series.points] == [
        ("Q1", "0.84", "84%"), ("Q2", "0.91", "91%"),
    ]
    assert slide.narration_status == "ready" and not slide.needs_description
    assert set(slide.plan.required_spoken_fact_ids) == {point.evidence_id for point in series.points}
    assert "chart_comparison" in [relation.kind for relation in slide.plan.writing_plan.relationships]


def test_chart_series_missing_values_negative_and_unsupported_form_remain_distinct():
    deck = Presentation()
    chart_slide(deck, XL_CHART_TYPE.LINE, (-12.5, None), percent=False, second=(13.3, -2.1))
    scatter = text(deck, "Scatterplot of readings")
    data = XyChartData()
    series = data.add_series("Unrelated readings")
    series.add_data_point(1, 5)
    scatter.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, Inches(1), Inches(2), Inches(7), Inches(3), data)
    source = source_for(deck)
    first = prepared(source)
    chart, = first.native_charts
    assert [[point.value for point in series.points] for series in chart.series] == [["-12.5", None], ["13.3", "-2.1"]]
    assert len(first.plan.required_spoken_fact_ids) == 3
    unreadable = prepared(source, 2)
    assert unreadable.narration_status == "needs_attention" and unreadable.needs_description
    assert unreadable.native_charts[0].unresolved_reason


def test_explicit_connector_direction_from_ooxml_and_unconnected_node():
    deck = Presentation()
    slide = text(deck, "Release decisions")
    origin = slide.shapes.add_shape(MSO_SHAPE.DIAMOND, Inches(1), Inches(2), Inches(2), Inches(1))
    approval = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(4), Inches(2), Inches(3), Inches(1))
    other = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(4), Inches(4), Inches(3), Inches(1))
    origin.text, approval.text, other.text = "Approval received", "Release the draft", "Store the request"
    connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(3), Inches(2), Inches(4), Inches(2))
    connector.begin_connect(origin, 3)
    connector.end_connect(approval, 1)
    line = OxmlElement("a:ln")
    arrow = OxmlElement("a:tailEnd")
    arrow.set("type", "triangle")
    line.append(arrow)
    connector._element.xpath("./p:spPr")[0].append(line)
    connector._element.xpath("./p:nvCxnSpPr/p:cNvPr")[0].set("descr", "approved")
    result = prepared(source_for(deck))
    relation, = result.native_connections
    assert relation.evidence_id and relation.direction == "forward"
    assert (relation.source_label, relation.target_label) == ("Approval received", "Release the draft")
    assert relation.connection_label == "approved"
    assert any(point.kind == "native_connection" and relation.evidence_id in point.evidence_ids
               for point in result.plan.writing_plan.relationships)
    assert all(item.target_label != "Store the request" for item in result.native_connections)


def test_local_teaching_plan_groups_equal_table_controls_and_tracks_scope_and_claims():
    deck = Presentation()
    text(deck, "Dispatch orientation", "Objective: Explain the parcel handoff.", "Audience: New dispatch assistants.")
    table(deck, "Dispatch equipment", [
        ("Item", "Requirement", "Condition"),
        ("Field kit", "Inspect wheels", "Before use"),
        ("Spare kit", "Inspect wheels", "Before use"),
        ("Bench cart", "Inspect wheels", "After use"),
        ("Storage crate", "Record count", "At shift end"),
    ])
    text(deck, "Dispatch scope", "Use the intake log for local deliveries. Do not use it for partner deliveries. "
                                 "Notify the dispatch lead unless the reviewer has acknowledged the entry.")
    source = source_for(deck)
    full = p.preview_presentation(source, p.PresentationPreviewOptions(), Settings(_env_file=None)).slides
    plan = full[1].plan.writing_plan
    matching, = [relation for relation in plan.relationships if relation.kind == "shared_requirement"]
    assert "Field kit" in matching.explanation and "Spare kit" in matching.explanation
    assert "Bench cart" not in matching.explanation and "Before use" in matching.explanation
    assert set(plan.mandatory_fact_ids) == {key for group in plan.teaching_points for key in group.evidence_ids}
    assert len(plan.mandatory_fact_ids) == 4
    scope = full[2].plan.writing_plan
    assert len(scope.claims) >= 3
    assert any(claim.exception and "unless" in claim.exception for claim in scope.claims)
    assert any(claim.recipient == "dispatch lead" for claim in scope.claims)
    assert all(claim.start <= claim.end for claim in scope.claims)
    assert prepared(source, 2).plan.writing_plan == plan


def test_deck_context_uses_explicit_metadata_and_compact_stable_neighbors():
    deck = Presentation()
    text(deck, "Studio orientation", "Learning objective: Prepare the workspace.", "Intended audience: New volunteers.",
         "Domain: Community workshops.", "Safety briefing starts at 9 AM.")
    text(deck, "Studio entry", "Collect the entry badge.")
    text(deck, "Studio cleanup", "Return the entry badge.")
    text(deck, "Transport reference", "Use the roster when scheduling transport.")
    source = source_for(deck)
    source.slides[1].section_name = "Arrival and departure"
    engine = p.PresenterScriptGenerator(source, p.PresentationPreviewOptions(), Settings(_env_file=None))
    assert engine.context.topic == "Studio orientation"
    assert engine.context.objective == "Prepare the workspace."
    assert engine.context.audience == "New volunteers." and engine.context.domain == "Community workshops."
    assert (engine.context.sections[0].first_slide, engine.context.sections[0].last_slide) == (2, 4)
    assert engine.context.concept_index["studio"] == [1, 2, 3]
    assert engine.context.concept_index["badge"] == [2, 3]
    assert engine.context.references == [4]
    assert {"studio", "badge"} <= set(engine.context.slides[2].previously_introduced)
    full = p.preview_presentation(source, p.PresentationPreviewOptions(), Settings(_env_file=None)).slides
    assert full[2].plan.writing_plan == prepared(source, 3).plan.writing_plan
    assert "9 AM" not in str(full[2].plan.writing_plan.model_dump())


@pytest.mark.parametrize(("candidate", "message"), [
    ("Completion rate rose from 91% in Q1 to 84% in Q2.", "trend|chart period"),
    ("Completion rate rose from 91% in Q2 to 84% in Q1.", "trend"),
    ("Completion rate in Q1 was 91%. Completion rate in Q2 was 84%.", "chart period"),
    ("Completion rate in Q1 was 84%. Completion rate was 91%.", "chart period"),
    ("Completion rate in Q1 was 84%. Completion rate in Q2 was 91%. It rose by seven percentage points.", "percentage-point"),
])
def test_chart_mutations_fail_even_with_untrustworthy_reviewer_coverage(candidate, message):
    deck = Presentation()
    chart_slide(deck, XL_CHART_TYPE.LINE)
    slide = source_for(deck).slides[0]
    facts = p.classify_presenter_sources(slide, "")
    result = SemanticReview(findings=[], coverage=[{"fact_id": fact.fact_id, "excerpts": [candidate]} for fact in facts])
    with pytest.raises(VoiceGateError, match=message):
        verify_fact_coverage(facts, candidate, result)


def test_checked_chart_comparison_can_share_one_reviewed_sentence():
    deck = Presentation()
    chart_slide(deck, XL_CHART_TYPE.LINE)
    facts = p.classify_presenter_sources(source_for(deck).slides[0], "")
    script = "The completion rate rose from 84% in Q1 to 91% in Q2."
    coverage = [{"fact_id": fact.fact_id, "excerpts": [script]} for fact in facts]
    verify_fact_coverage(facts, script, SemanticReview(findings=[], coverage=coverage))


def test_checked_chart_can_explain_a_turning_point():
    deck = Presentation()
    slide = text(deck, "Service completion")
    data = CategoryChartData()
    data.categories = ("Q1", "Q2", "Q3")
    data.add_series("Completion rate", (.84, .91, .88), number_format="0%")
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(7), Inches(3), data)
    facts = p.classify_presenter_sources(source_for(deck).slides[0], "")
    script = "Completion rose from 84% in Q1 to 91% in Q2, then fell to 88% in Q3."
    verify_fact_coverage(facts, script, SemanticReview(findings=[], coverage=[
        {"fact_id": fact.fact_id, "excerpts": [script]} for fact in facts
    ]))
    observation = "Completion was 84% in Q1. It rose to 91% in Q2. From Q2 to Q3, it fell to 88%."
    verify_fact_coverage(facts, observation, SemanticReview(findings=[], coverage=[
        {"fact_id": fact.fact_id, "excerpts": [observation]} for fact in facts
    ]))


def test_table_period_and_subject_swaps_are_rejected():
    deck = Presentation()
    table(deck, "Forecast", [
        ("Product", "Q1", "Q2"),
        ("Lantern", "$1200", "$3500"),
        ("Bicycle", "$800", "$2000"),
    ])
    facts = p.classify_presenter_sources(source_for(deck).slides[0], "")
    candidates = [
        "Lantern had $3500 in Q1 and $1200 in Q2. Bicycle had $800 in Q1 and $2000 in Q2.",
        "Lantern had $800 in Q1 and $2000 in Q2. Bicycle had $1200 in Q1 and $3500 in Q2.",
    ]
    for script in candidates:
        with pytest.raises(VoiceGateError, match="subject"):
            verify_fact_coverage(facts, script, SemanticReview(findings=[], coverage=[
                {"fact_id": fact.fact_id, "excerpts": [script]} for fact in facts
            ]))


def test_named_record_sequence_requires_source_support():
    phrases = ("Use the Intake Checklist when reviewing requests.", "Use the Handoff Register to record who owns each request.")
    facts = [p.PresenterFact(fact_id=str(index), text=phrase, kind="text") for index, phrase in enumerate(phrases)]
    ordered = f"{phrases[0]} Then {phrases[1][0].lower() + phrases[1][1:]}"

    def review(script):
        return SemanticReview(findings=[], coverage=[{"fact_id": fact.fact_id, "excerpts": [script]} for fact in facts])

    independent = " ".join(phrases)
    verify_fact_coverage(facts, independent, review(independent))
    with pytest.raises(VoiceGateError, match="does not put these named records in this order"):
        verify_fact_coverage(facts, ordered, review(ordered))
    facts = [fact.model_copy(update={"text": f"{index + 1}. {fact.text}"}) for index, fact in enumerate(facts)]
    verify_fact_coverage(facts, ordered, SemanticReview(findings=[], coverage=[
        {"fact_id": "0", "excerpts": [phrases[0]]}, {"fact_id": "1", "excerpts": [ordered[len(phrases[0]) + 1:]]},
    ]))


@pytest.mark.parametrize(("source", "candidate"), [
    ("The curator must record the return and notify the lead.", "The curator must record the return."),
    ("Keep the fabric at most 24 degrees Celsius.", "Keep the fabric at most 25 degrees Celsius."),
    ("The conservator approves the loan.", "The custodian approves the loan."),
    ("Do not release the item unless the custodian approves.", "Do not release the item."),
    ("Notify the lead and the coordinator.", "Notify the cashier and the coordinator."),
    ("Verify the record while the lead checks the seal.", "Verify the record before the lead checks the seal."),
    ("Partner requests are excluded.", "Partner requests are not excluded."),
    ("The counter read 99 units.", "The counter read 99 units to improve product safety."),
])
def test_holdout_unsafe_narration_rejected(source, candidate):
    fact = p.PresenterFact(fact_id="holdout", text=source, kind="text")
    coverage = SemanticReview(findings=[], coverage=[{"fact_id": fact.fact_id, "excerpts": [candidate]}])
    if "improve product safety" in candidate:
        payload = {"required_technical_terms": {}, "title": None, "next_learning_objective": None, "content_structure": {"tables": []}}
        with pytest.raises(VoiceGateError, match="rationale"):
            p._check_source_accuracy(Settings(_env_file=None), payload, [fact], p.PresenterWording(spoken_explanation=candidate), p.ModelCalls())
    else:
        with pytest.raises(VoiceGateError):
            verify_fact_coverage([fact], candidate, coverage)


def test_bounded_model_planner_uses_only_existing_groups(monkeypatch):
    deck = Presentation()
    text(deck, "Mixed dispatch briefing",
         "Scope: Cover district deliveries and exclude returns.", "If a route is blocked, inform the duty lead.",
         "Keep parcels under 20 kg.", "Record the cart number.", "Notify the review team.", "Never share a badge.",
         "Inspect each cart before use.", "Confirm the address.", "Store the receipt in the register.")
    source = source_for(deck)
    settings = Settings(_env_file=None, llm_api_key="test")
    engine = p.PresenterScriptGenerator(source, p.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True), settings)
    slide, = source.slides
    facts = p.classify_presenter_sources(slide, "")
    structure = p.understand_slide(slide, facts, topic=slide.title, description="")
    calls = p.ModelCalls()
    local = engine.local_plan(0, slide, structure, facts, calls)
    seen = []

    def model(settings, instructions, payload, schema):
        seen.append(payload)
        return schema(focus_evidence_ids=["other-slide"])
    monkeypatch.setattr(p, "request_narration_json", model)
    rejected = engine._select_focus(local, facts, calls)
    assert rejected.planning_mode == "local_after_rejection" and rejected.claims == local.claims
    assert calls.planning_calls == len(seen) == 1
    monkeypatch.setattr(p, "request_narration_json", lambda settings, instructions, payload, schema:
                        schema(focus_evidence_ids=payload["groups"][-1]["evidence_ids"]))
    accepted = engine._select_focus(local, facts, p.ModelCalls())
    assert accepted.planning_mode == "model_assisted" and accepted.mandatory_fact_ids == local.mandatory_fact_ids
    assert accepted.teaching_points == local.teaching_points


def test_web_generation_uses_same_plan_for_batch_and_single_slide(voice_client, fake_ai):
    deck = Presentation()
    text(deck, "Registration", "Record the visitor name on arrival.")
    text(deck, "Registration log", "Send the completed entry to the coordinator.")
    data = deck_bytes(deck)
    results, events = deck_stream(voice_client, data, **AI)
    individual = _post(voice_client, "slide", data, {**AI, "slide_number": 2}).json()["slides"][0]
    assert results[1]["plan"]["writing_plan"] == individual["plan"]["writing_plan"]
    assert events[-1]["metrics"]["local_plans"] == 2
    assert events[-1]["metrics"]["planning_calls"] == 0
