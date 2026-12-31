"""Generic presentation fixtures and unfamiliar domain holdouts for Phase 3."""

from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches
import pytest

from src.voice_generator.src.core.config import Settings
from src.voice_generator.src.voice_engine import presentation as p
from tests.benchmarks.presenter_phase5 import panels, table, text
from tests.test_automatic_deck_narration import AI, deck_stream, fake_ai, make_deck
from tests.test_powerpoint_voice import voice_client
from tests.test_semantic_teaching_plan_phase3 import chart_slide, source_for


def _flowchart(deck):
    slide = text(deck, "Enrollment response")
    question = slide.shapes.add_shape(MSO_SHAPE.DIAMOND, Inches(1), Inches(2), Inches(2), Inches(1))
    yes = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(4), Inches(2), Inches(2), Inches(1))
    no = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(4), Inches(4), Inches(2), Inches(1))
    question.text, yes.text, no.text = "Form complete", "File the request", "Return the request"
    for node, label in ((yes, "Complete"), (no, "Incomplete")):
        connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(3), Inches(2), Inches(4), Inches(2))
        connector.begin_connect(question, 3)
        connector.end_connect(node, 1)
        line = OxmlElement("a:ln")
        arrow = OxmlElement("a:tailEnd")
        arrow.set("type", "triangle")
        line.append(arrow)
        connector._element.xpath("./p:spPr")[0].append(line)
        connector._element.xpath("./p:nvCxnSpPr/p:cNvPr")[0].set("descr", label)


def generic_deck():
    deck = Presentation()
    text(deck, "Community studio orientation")
    text(deck, "Business performance indicators", "The program completed 320 reservations. The on-time completion rate was 84%.")
    table(deck, "Financial comparison", [("Metric", "Q1", "Q2"), ("Income", "$14100", "$15600"), ("Credits", "$520", "$390")])
    text(deck, "Technical maintenance", "Inspect the cart wheels before use. Verify the bench scale calibration each Monday.")
    text(deck, "Warehouse intake", "1. Scan the parcel ID.\n2. Record the bin location.\n3. Send the log to the inventory lead.")
    text(deck, "Employee onboarding", "Objective: Complete the day-one registration.", "New volunteers collect a badge from reception.")
    text(deck, "Software export workflow", "An archive is a file that groups several reports. Use the export action to download the archive.")
    text(deck, "Educational concepts", "A denominator names the number of equal parts. A numerator counts the selected parts.")
    text(deck, "Safety and compliance", "Never enter the marked area while the door is moving. If the signal turns red, notify the floor lead.")
    table(deck, "Roles and responsibilities", [("Role", "Duty"), ("Archivist", "Verifies the index."), ("Coordinator", "Signs the record.")])
    panels(deck, "Two service panels", [("Accepted work", ["Record walk-ins in the day ledger."]), ("Excluded work", ["Referral requests are excluded."])])
    table(deck, "Shared controls", [("Item", "Requirement", "Condition"), ("Hand cart", "Check the brakes", "Before use"),
                                    ("Bench cart", "Check the brakes", "Before use"), ("Floor cart", "Check the brakes", "After use")])
    table(deck, "Controls with exceptions", [("Item", "Acceptance", "Exception"), ("Seal", "At most 12 mm", "If beyond limit, hold the lot."),
                                             ("Latch", "At least 40 N", "If below limit, call the supervisor.")])
    _flowchart(deck)
    chart_slide(deck, XL_CHART_TYPE.LINE, (.72, .81))
    text(deck, "Definitions", "Renewal means an extension of the current subscription. Trial access means temporary access.")
    text(deck, "Mixed controls", "The scope covers only the youth program. If the gate is locked, call the custodian. The tutor records attendance.")
    text(deck, "References", "Use the Handoff Register to record the signed inventory. The Attendance Form is used for workshops.")
    text(deck, "Attendance recap", "The tutor records attendance. Leave the duty roster with the site coordinator.")
    text(deck, "Dense instrument specifications", "Keep chamber pressure at or below 25 kPa. Maintain setpoint from 18 to 24 degrees Celsius. "
         "Record the probe identifier and timestamp before transfer. If the limit is exceeded, stop the run and notify the duty lead.")
    return deck


GENERIC_CASES = (
    "title", "business KPIs", "financial comparison", "maintenance", "warehouse", "onboarding", "software",
    "education", "safety", "responsibility", "multi-column", "shared table", "table exceptions", "flowchart",
    "chart", "definition", "mixed", "reference", "repeated context", "dense technical",
)


def holdout_deck():
    deck = Presentation()
    text(deck, "Community telescope briefing", "Learning objective: Review public observing access.")
    text(deck, "Observing access scope", "Public bookings include the main dome and the west platform. "
         "Remote bookings are excluded. Handle the instrument while the assistant keeps the walkway clear.")
    table(deck, "Lens lending records", [("Item", "Required record", "When"),
         ("Green lens", "Borrower register", "Before loan"), ("Silver lens", "Borrower register", "Before loan"),
         ("Reference lens", "Exception log", "After approval")])
    chart_slide(deck, XL_CHART_TYPE.BAR_CLUSTERED, (3, -2), percent=False)
    return deck


@pytest.mark.parametrize(("fixture", "expected_count"), [(generic_deck, 20), (holdout_deck, 4)])
def test_generic_and_unfamiliar_decks_produce_traceable_plans(fixture, expected_count):
    source = source_for(fixture())
    slides = p.preview_presentation(source, p.PresentationPreviewOptions(), Settings(_env_file=None)).slides
    assert len(slides) == expected_count
    assert all(slide.narration_status == "ready" for slide in slides)
    for slide in slides:
        plan = slide.plan.writing_plan
        assert plan.claims and plan.slide_purposes
        assert set(plan.mandatory_fact_ids) == {key for point in plan.teaching_points for key in point.evidence_ids}
        assert set(plan.mandatory_fact_ids) <= {claim.evidence_id for claim in plan.claims}
    assert any(relation.kind == "shared_requirement" for slide in slides for relation in slide.plan.writing_plan.relationships)
    assert any(slide.native_charts for slide in slides)


@pytest.mark.parametrize("count", [10, 30, 100, 160])
def test_large_deck_uses_one_local_plan_per_slide_without_planner_traffic(voice_client, fake_ai, count):
    slides, events = deck_stream(voice_client, make_deck(count), **AI)
    metrics = events[-1]["metrics"]
    assert len(slides) == count
    assert metrics["local_plans"] == metrics["writer_calls"] == metrics["source_review_calls"] == metrics["quality_review_calls"] == count
    assert metrics["planning_calls"] == metrics["model_assisted_plans"] == 0
    assert metrics["planning_ms"] >= 0 and metrics["context_index_ms"] >= 0
