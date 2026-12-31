"""Exercise generic source repairs, visual classification, and layout invariance."""
from io import BytesIO

import pytest
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches

from src.voice_generator.src.voice_engine import presentation as p
from src.voice_generator.src.voice_engine.narration_repair import Candidate, RepairFinding, removable_tail
from tests.benchmarks.presenter_phase5 import panels, table, text
from tests.test_automatic_narration_repair import CAPTURE, SETTINGS
from tests.test_powerpoint_voice import presenter_draft
from tests.test_semantic_teaching_plan_phase3 import deck_bytes, prepared, source_for


def node(slide, wording, left=1, top=1):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(2), Inches(.6))
    shape.text = wording
    return shape


def edge(slide, origin, destination, label="", arrow="tailEnd"):
    line = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(1), Inches(2), Inches(3), Inches(4))
    line.begin_connect(origin, 0)
    line.end_connect(destination, 1)
    if arrow:
        props = OxmlElement("a:ln")
        marker = OxmlElement(f"a:{arrow}")
        marker.set("type", "triangle")
        props.append(marker)
        line._element.xpath("./p:spPr")[0].append(props)
    line._element.xpath("./p:nvCxnSpPr/p:cNvPr")[0].set("descr", label)
    return line


def simulate(monkeypatch, source, first, *, repair_response=None):
    calls = []

    def provider(settings, instructions, payload, schema):
        calls.append(schema)
        if schema is p.PresenterDraft:
            return presenter_draft(payload, first if calls.count(schema) == 1 else repair_response or first)
        if schema is p.SemanticReview:
            coverage = []
            for fact in payload["evidence"]:
                fact_text = fact["text"].lower()
                target = fact_text.partition(", ")[2].rstrip(".") if fact_text.startswith("if ") and ". " not in fact_text else ""
                exact = [slot for slot, sentence in payload["script_passages"].items()
                         if target and target in sentence.lower()]
                coverage.append({"fact_id": fact["fact_id"], "excerpts": exact or list(payload["script_passages"])})
            return schema(findings=[], coverage=coverage)
        return schema(findings=[])

    monkeypatch.setattr(p, "request_narration_json", provider)
    result, = p.preview_presentation(source, CAPTURE, SETTINGS).slides
    return result, calls


def test_three_way_decision_uses_explicit_actions_and_repairs_a_swapped_branch(monkeypatch):
    deck = Presentation()
    slide = text(deck, "Community hall scheduling")
    origin = node(slide, "Booking classification")
    branch_pairs = [("Regular", "File the reservation"), ("Priority", "Notify the venue lead"),
                    ("Waitlist", "Record the applicant")]
    for index, (label, target) in enumerate(branch_pairs, 1):
        edge(slide, origin, node(slide, target, 4, index), label)
    source = source_for(deck)
    facts = [fact for fact in p.classify_presenter_sources(source.slides[0], "") if fact.role == "instruction"]
    assert len(facts) == 3 and all(fact.text.startswith("If the outcome at Booking classification is") for fact in facts)
    original = " ".join(fact.text for fact in facts)
    bad = original.replace("file the reservation", "record the applicant", 1)
    result, calls = simulate(monkeypatch, source, bad)
    assert result.instructor_review and result.script == original
    assert result.diagnostics.selection_reason == "verified_restore_decision_meaning"
    assert calls == [p.PresenterDraft, p.SemanticReview, p.PresenterQualityReview]


def test_branch_graph_uses_explicit_direction_nesting_and_convergence():
    deck = Presentation()
    slide = text(deck, "Applications")
    start, review, done = [node(slide, label) for label in ("Application classification", "Routing review", "File the request")]
    hold, parked = node(slide, "Hold the application"), node(slide, "Submit the form")
    edge(slide, review, start, "External", arrow="headEnd")
    edge(slide, start, done, "Internal")
    edge(slide, review, done, "Accepted")
    edge(slide, review, hold, "Unresolved")
    edge(slide, hold, review)  # Explicit loop, with no branch label.
    edge(slide, start, parked, arrow="")  # Undirected is preserved, never promoted to a branch.
    result = prepared(source_for(deck))
    connections = result.native_connections
    assert {(item.source_label, item.target_label) for item in connections if item.direction == "forward"} >= {
        ("Application classification", "Routing review"), ("Routing review", "File the request"),
        ("Hold the application", "Routing review"),
    }
    assert any(item.direction == "undirected" and not item.condition for item in connections)
    assert all(item.target_shape_id for item in connections)


@pytest.mark.parametrize(("label", "script", "expected"), [
    ("", "Save the archive before you open the folder.", "After you open the folder, save the archive."),
    ("In parallel", "Open the folder, then save the archive.", "While you open the folder, save the archive."),
])
def test_explicit_order_and_concurrency_can_be_recovered(monkeypatch, label, script, expected):
    deck = Presentation()
    slide = text(deck, "Document handling")
    edge(slide, node(slide, "Open the folder"), node(slide, "Save the archive", 4), label)
    result, calls = simulate(monkeypatch, source_for(deck), script)
    assert result.instructor_review and result.script == expected
    assert calls == [p.PresenterDraft, p.SemanticReview, p.PresenterQualityReview]


@pytest.mark.parametrize(("source_line", "candidate"), [
    ("If the deadline is missed, notify the scheduling lead.", "If either deadline is missed, notify the scheduling lead."),
    ("If the approval is missing, hold the application.", "Hold the application if any approval is missing."),
    ("Notify the steward if the condition is unmet.", "Notify the steward if both conditions are unmet."),
    ("If both limits are exceeded, stop the run.", "If any limit is exceeded, stop the run."),
])
def test_scope_repair_preserves_other_passages_and_rechecks(monkeypatch, source_line, candidate):
    deck = Presentation()
    unaffected = "The operations desk provides the daily schedule."
    text(deck, "Operational exception", "The operations desk issues the daily schedule.", source_line)
    result, calls = simulate(monkeypatch, source_for(deck), f"{unaffected} {candidate}")
    assert result.instructor_review, result.diagnostics
    assert result.script.startswith(unaffected + " ")
    assert any(attempt.strategy == "restore_evidence_span" for attempt in result.draft_attempts)
    assert [kind for kind in calls if kind is p.PresenterDraft] == [p.PresenterDraft]
    assert calls[-2:] == [p.SemanticReview, p.PresenterQualityReview]


@pytest.mark.parametrize("mode", ["decorative", "logo", "plain", "caption", "accessible", "watermark", "photo", "screenshot"])
def test_picture_evidence_requires_supported_visual_signals(mode):
    deck = Presentation()
    data = BytesIO()
    pixels = Image.new("RGBA", (180, 120), (75, 80, 150, 25))
    if mode in {"photo", "screenshot"}:
        draw = ImageDraw.Draw(pixels)
        draw.rectangle((5, 8, 175, 112), fill="white", outline="gray", width=2)
        if mode == "screenshot":
            draw.text((18, 30), "Confirm charger mode", fill="black")
            draw.rectangle((18, 65, 100, 100), fill="gray")
        else:
            draw.ellipse((24, 18, 156, 110), fill="gray")
            draw.line([(30, 98), (150, 22)], fill="black", width=7)
    pixels.save(data, format="PNG")
    for _ in range(2):
        slide = text(deck, "Orientation", "The registrar collects the visitor badge at the exit.")
        picture = slide.shapes.add_picture(BytesIO(data.getvalue()), Inches(.02), Inches(.02), Inches(.5), Inches(.5))
        props = picture._element.xpath("./p:nvPicPr/p:cNvPr")[0]
        if mode in {"decorative", "logo", "accessible", "watermark", "photo", "screenshot"}:
            props.set("descr", {"decorative": "Decorative icon", "logo": "Company logo", "accessible": "West: badge tray",
                                "watermark": "Decorative background", "photo": "", "screenshot": ""}[mode])
        if mode == "caption":
            slide.shapes.add_textbox(Inches(1), Inches(5), Inches(4), Inches(.5)).text_frame.text = "Figure 1"
    result = prepared(source_for(deck))
    assert result.needs_description is (mode in {"plain", "caption", "photo", "screenshot"})
    assert result.pictures[0].classification == (
        "decorative" if mode in {"decorative", "logo", "watermark"} else "described" if mode == "accessible" else "unresolved"
    )


@pytest.mark.parametrize("layout", ["paragraph", "paragraphs", "bullets", "nested", "boxes", "columns", "table", "group", "diagram", "notes"])
def test_condition_invariance_through_the_pipeline(layout):
    deck = Presentation()
    action = "Notify the duty steward"
    condition = "if the door alarm is active"
    statement = f"{action} {condition}."
    if layout == "paragraph":
        text(deck, "Visitor access", statement)
    elif layout == "paragraphs":
        text(deck, "Guide to visitor access", statement, "The duty steward holds the visitor roster.")
    elif layout in {"bullets", "nested"}:
        slide = text(deck, "Onsite controls", statement)
        slide.shapes[-1].text_frame.paragraphs[0].level = int(layout == "nested")
    elif layout == "boxes":
        slide = text(deck, "Venue checks")
        node(slide, statement, 4, 3)
    elif layout == "columns":
        panels(deck, "Entry procedure", [("Alarm response", [statement]), ("Coverage", ["The schedule covers weekdays."])])
    elif layout == "table":
        table(deck, "Alarm matrix", [("Trigger", "Action"), (condition.capitalize(), action)])
    elif layout == "group":
        slide = text(deck, "Controls")
        grouping = slide.shapes.add_group_shape()
        grouping.shapes.add_textbox(Inches(1), Inches(2), Inches(6), Inches(.8)).text_frame.text = statement
    elif layout == "diagram":
        slide = text(deck, "Alarm procedure")
        edge(slide, node(slide, "Door alarm"), node(slide, action, 5), condition.capitalize())
    else:
        slide = text(deck, "Door controls", "The entry desk monitors the door.")
        slide.notes_slide.notes_text_frame.text = statement
    result = prepared(source_for(deck))
    points = " ".join(point.teaching_point.lower() for point in result.plan.writing_plan.teaching_points)
    assert "notify the duty steward" in points and "door alarm is active" in points
    assert "notify the duty steward" in result.script.lower() and "door alarm is active" in result.script.lower()
    assert not result.needs_description


def test_repeated_relationship_with_a_new_condition_cannot_be_removed():
    script = "Check the roster. Record the desk ID. Check the roster again if a guest arrives."
    candidate = Candidate.create(1, script)
    fact = p.PresenterFact(fact_id="rule", kind="text", text="Check the roster again if a guest arrives.")
    review = p.SemanticReview(findings=[], coverage=[{"fact_id": "rule", "excerpts": [candidate.passages[-1]]}])
    finding = RepairFinding(stage="presenter_quality", kind="repetition", severity="delivery_blocker",
                            problem="S3 repeats S1.", repair_objective="Remove the repeat.",
                            passage_ids=[candidate.ids()["S3"]])
    assert removable_tail(candidate, review, [fact], finding, "explanation") is None


@pytest.mark.parametrize(("bound", "unit", "actor"), [(18, "kPa", "keeper"), (41, "bar", "dispatcher")])
def test_changed_numbers_units_and_actors_are_taken_from_current_source(bound, unit, actor):
    deck = Presentation()
    text(deck, "Regional operations", f"Keep pressure at or below {bound} {unit}. Notify the {actor} if the limit is exceeded.")
    preview = prepared(source_for(deck))
    claims = " ".join(claim.text for claim in preview.plan.writing_plan.claims)
    assert f"{bound} {unit}" in claims and f"the {actor}" in claims


@pytest.mark.parametrize(("original", "changed"), [
    ("The coordinator may archive the note.", "The coordinator must archive the note."),
    ("Do not publish the visitor list.", "Publish the visitor list."),
])
def test_permission_and_prohibition_are_protected_when_the_reviewer_passes(monkeypatch, original, changed):
    deck = Presentation()
    text(deck, "Publishing permissions", original)
    result, _ = simulate(monkeypatch, source_for(deck), changed)
    assert not result.instructor_review and result.narration_status != "ready"


@pytest.mark.parametrize("different_crop", [False, True])
def test_same_position_picture_duplicate_needs_identical_crop(different_crop):
    deck = Presentation()
    slide = text(deck, "Visitor entrance", "Use the west entrance.")
    data = BytesIO()
    Image.new("RGB", (48, 48), "red").save(data, format="PNG")
    source = slide.shapes.add_picture(BytesIO(data.getvalue()), Inches(1), Inches(4), Inches(2), Inches(2))
    source._element.xpath("./p:nvPicPr/p:cNvPr")[0].set("descr", "The west entrance has a red sign.")
    duplicate = slide.shapes.add_picture(BytesIO(data.getvalue()), Inches(1), Inches(4), Inches(2), Inches(2))
    if different_crop:
        duplicate.crop_left = .15
    result = prepared(source_for(deck))
    assert result.needs_description is different_crop
    assert result.pictures[-1].classification == ("unresolved" if different_crop else "duplicate")


def test_faithful_unspecified_limit_keeps_a_source_finding(monkeypatch):
    deck = Presentation()
    source = "Keep pressure below 25 kPa. Hold temperature at or below 19 degrees Celsius. If the limit is exceeded, stop the run."
    text(deck, "Equipment limits", source)
    slide, _ = simulate(monkeypatch, source_for(deck), source)
    assert slide.instructor_review and slide.script == source
    assert any(issue.code == "SOURCE_TRIGGER_UNSPECIFIED" for issue in slide.issues)


@pytest.mark.parametrize(("wording", "finding"), [
    ("West has the highest count at 32. East falls between the others at 29, while Central has the lowest at 26.", None),
    ("West has the most returns, with 32. East follows with 29, while Central has the fewest, with 26.", None),
    ("West has the most returns, with 32. Central has the fewest, with 26, while East falls between them at 29.", None),
    ("East has 29 returns. Central falls somewhere between those counts at 26. West has 32 returns.", "chart rank"),
    ("West has the lowest count at 32. East falls between the others at 29, while Central has the highest at 26.", "chart rank"),
    ("West has the most returns, with 32. East follows with 26, while Central has the fewest, with 29.", "period and value"),
])
def test_static_chart_rank_does_not_become_a_time_trend(monkeypatch, wording, finding):
    deck = Presentation()
    slide = text(deck, "Returns by service center")
    data = CategoryChartData()
    data.categories = ["Central", "West", "East"]
    data.add_series("Returns", [26, 32, 29])
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(2), Inches(7), Inches(4), data)
    result, calls = simulate(monkeypatch, source_for(deck), wording)
    assert bool(result.instructor_review) is (finding is None)
    if finding:
        assert any(finding in failure.message for failure in result.diagnostics.rejections)
    else:
        assert calls == [p.PresenterDraft, p.SemanticReview, p.PresenterQualityReview]


def test_most_recent_quarter_is_not_a_claim_about_the_highest_value(monkeypatch):
    deck = Presentation()
    slide = text(deck, "Completion rate")
    data = CategoryChartData()
    data.categories = ["Q1", "Q2", "Q3"]
    data.add_series("Completion", [.84, .91, .88], number_format="0%")
    slide.shapes.add_chart(XL_CHART_TYPE.LINE, Inches(1), Inches(2), Inches(7), Inches(4), data)
    result, _ = simulate(monkeypatch, source_for(deck),
                         "Completion was 84% in Q1 and 91% in Q2. In the most recent quarter, Q3, completion was 88%.")
    assert result.instructor_review


def test_decline_between_explicit_quarters_is_still_validated(monkeypatch):
    deck = Presentation()
    slide = text(deck, "Completion rate")
    data = CategoryChartData()
    data.categories = ["Q1", "Q2"]
    data.add_series("Completion", [.84, .91], number_format="0%")
    slide.shapes.add_chart(XL_CHART_TYPE.LINE, Inches(1), Inches(2), Inches(7), Inches(4), data)
    result, _ = simulate(monkeypatch, source_for(deck),
                         "Completion falls between Q1 and Q2. It was 84% in Q1 and 91% in Q2.")
    assert not result.instructor_review


def test_renaming_reordering_and_restyling_preserve_the_control():
    line = "If the permit expires, suspend the booking and notify the duty steward."
    results = []
    for variant, filename in enumerate(("training.pptx", "layout-edition.pptx")):
        deck = Presentation()
        if variant:
            text(deck, "Opening information", "The front desk issues passes.")
        slide = text(deck, "Booking controls" if not variant else "Venue rules", line)
        shape = slide.shapes[-1]
        if variant:
            shape.left, shape.top = Inches(2), Inches(3)
            font = shape.text_frame.paragraphs[0].runs[0].font
            font.name = "Georgia"
            font.color.rgb = RGBColor(30, 90, 110)
        source = p.read_presentation(BytesIO(deck_bytes(deck)), filename)
        result = prepared(source, 1 + variant)
        plan = result.plan.writing_plan
        relation, = [relation for relation in plan.relationships if relation.kind == "conditional_outcome"]
        results.append((relation.explanation, [claim.text for claim in plan.claims if claim.text == line]))
    assert results == [(line, [line]), (line, [line])]
