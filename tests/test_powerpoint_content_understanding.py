"""Native PowerPoint evidence and its narration interpretation stay linked."""

from io import BytesIO

import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from src.voice_generator.src.core.config import Settings
from src.voice_generator.src.voice_engine import presentation as presenter
from src.voice_generator.src.voice_engine.presenter import SemanticReview


def _slide(title=None):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5 if title else 6])
    if title:
        slide.shapes.title.text = title
    return deck, slide


def _text(shapes, words, x, y, width=3, height=.3):
    box = shapes.add_textbox(Inches(x), Inches(y), Inches(width), Inches(height))
    box.text = words
    return box


def _table(slide, values):
    table = slide.shapes.add_table(len(values), len(values[0]), Inches(.8), Inches(2), Inches(8), Inches(2)).table
    for row, cells in enumerate(values):
        for column, value in enumerate(cells):
            table.cell(row, column).text = value
    return table


def _preview(deck, *, use_ai=False):
    buffer = BytesIO()
    deck.save(buffer)
    source = presenter.read_presentation(BytesIO(buffer.getvalue()), "synthetic.pptx")
    options = presenter.PresentationPreviewOptions(narration_mode="llm" if use_ai else "deterministic", allow_external_llm=use_ai)
    result, = presenter.preview_presentation(source, options, Settings(_env_file=None, llm_api_key="fixture")).slides
    assert result.evidence == source.slides[0].evidence
    assert result.native_tables == source.slides[0].native_tables
    return result


@pytest.mark.parametrize(("headers", "row", "subject", "values"), [
    (("Category", "Specification", "Required action"), ("Portable unit", "Outlet: 8 bar; inlet: 4 bar", "Record the result in the maintenance log."),
     "Portable unit", {"Specification": "Outlet: 8 bar; inlet: 4 bar"}),
    (("Metric", "2025", "2026"), ("Subscription revenue", "$2,500", "$3,000"),
     "Subscription revenue", {"2025": "$2,500", "2026": "$3,000"}),
    (("Region", "Response time", "Target"), ("West", "12 minutes", "20 minutes"),
     "West", {"Response time": "12 minutes", "Target": "20 minutes"}),
    (("Session", "Start", "Duration"), ("Orientation", "09:30", "45 min"),
     "Orientation", {"Start": "09:30", "Duration": "45 min"}),
    (("Check", "Limit", "Required response"), ("Outlet pressure", "≤ 8 bar", "Stop the test if the limit is exceeded."),
     "Outlet pressure", {"Limit": "≤ 8 bar"}),
])
def test_native_rows_preserve_cells_and_their_subjects(headers, row, subject, values):
    deck, slide = _slide("Quick guide")
    _table(slide, [headers, row])
    result = _preview(deck)
    table, = result.content_structure.tables
    assert table.headers == list(headers)
    assert [cell.text for cell in table.rows[1].cells] == list(row)
    evidence, = result.evidence
    assert table.rows[1].evidence_id == evidence.evidence_id
    assert result.content_structure.mandatory_fact_ids == [evidence.evidence_id]
    assert table.column_roles[0] == "row_label"
    assert all(value.subject == subject for value in result.content_structure.technical_values)
    assert {value.column: value.expression for value in result.content_structure.technical_values} == values
    assert subject.casefold() in result.script.casefold() and "Category is" not in result.script


def test_role_row_note_and_original_reference_stay_available():
    deck, slide = _slide("Escalation ownership")
    _table(slide, [("Role", "Responsibility", "Source"), ("Shift Lead", "Reviews unresolved alerts daily.", "p. 4")])
    slide.notes_slide.notes_text_frame.text = "If an alert persists, notify the duty manager."
    result = _preview(deck)
    assert result.script == "The Shift Lead reviews unresolved alerts daily. If an alert persists, notify the duty manager."
    table, = result.native_tables
    assert table.rows[1].cells[2].text == "p. 4" and table.rows[1].source_columns == [3]
    assert "Source: p. 4" in result.audit_references
    assert result.source_notes == "If an alert persists, notify the duty manager."
    assert result.content_structure.groups[-1].kind == "notes"


def test_display_summary_reuses_same_fact_without_merging_different_bounds_or_conditions():
    deck, slide = _slide("Pressure controls")
    statements = [
        "Feed pressure must not exceed 8 bar.",
        "Summary: Feed pressure: at most 8 bar.",
        "Summary: Feed pressure: at least 8 bar.",
        "Summary: Discharge pressure: at most 8 bar.",
        "Summary: Feed pressure: at most 8 psi.",
        "Summary: Feed pressure: at most 8 bar unless the test is paused.",
        "Summary: If the feed pressure exceeds 8 bar, notify the site lead.",
        "If the feed pressure exceeds 8 bar, notify the service lead.",
    ]
    _text(slide.shapes, "\n".join(statements), 1, 2, 8, 3)
    result = _preview(deck)
    primary, summary, *_ = result.evidence
    repeat, = result.content_structure.relationships
    assert repeat.kind == "display_repeat" and repeat.evidence_ids == (primary.evidence_id, summary.evidence_id)
    assert [item.text for item in result.evidence] == statements
    assert result.content_structure.mandatory_fact_ids == [item.evidence_id for item in result.evidence]
    assert "Summary: Feed pressure: at most 8 bar." not in result.script
    assert all(instruction in result.script for instruction in statements[2:])


def test_same_complete_table_row_may_repeat_but_other_rows_are_distinct():
    deck, slide = _slide("Inspection schedule")
    _table(slide, [("Item", "Required action"), ("Valve A", "Record the result weekly."),
                   ("Valve A", "Record the result weekly."), ("Valve B", "Record the result weekly.")])
    result = _preview(deck)
    repeat, = result.content_structure.relationships
    assert repeat.evidence_ids == tuple(item.evidence_id for item in result.evidence[:2])
    assert len(result.content_structure.mandatory_fact_ids) == 3
    assert result.script.casefold().count("valve a") == result.script.casefold().count("valve b") == 1


def test_repeated_tables_in_different_blocks_are_reported_without_merging():
    deck, slide = _slide("Limits by operating state")
    values = [("Item", "Limit"), ("Feed pressure", "8 bar")]
    for y, heading in ((1, "During setup"), (4, "During operation")):
        _text(slide.shapes, heading, 1, y)
        # Two native tables provide visibly separate scopes even though their cells match.
        table = slide.shapes.add_table(2, 2, Inches(1), Inches(y + .3), Inches(7), Inches(.6)).table
        for row, cells in enumerate(values):
            for column, value in enumerate(cells):
                table.cell(row, column).text = value
    result = _preview(deck)
    assert [relationship.kind for relationship in result.content_structure.relationships] == ["possible_table_repeat"]
    assert len(result.native_tables) == 2 and result.script.count("8 bar") == 2


def test_exact_bound_in_a_heading_can_share_the_body_fact():
    deck, slide = _slide("Feed pressure: at most 8 bar")
    _text(slide.shapes, "Feed pressure must not exceed 8 bar.", 1, 2, 8)
    result = _preview(deck)
    repeat, = result.content_structure.relationships
    assert repeat.evidence_ids == (result.evidence[0].evidence_id, "slide-001:title")
    assert result.script.count("8 bar") == 1
    assert result.title == "Feed pressure: at most 8 bar"


def test_bare_numeric_display_cue_reuses_only_its_own_matching_card_body():
    deck, slide = _slide("Trial limits")
    _text(slide.shapes, "15 minutes\nRun a 15-minute trial.\n≤ 8 bar\nMaintain the reading at ≤ 8 bar.", 1, 2, 4, 2)
    _text(slide.shapes, "≤ 8 bar\nEscalate if the reading is ≥ 8 bar.", 6, 2, 3, 1)
    result = _preview(deck)
    items = result.evidence
    assert [relation.evidence_ids for relation in result.content_structure.relationships if relation.kind == "display_repeat"] == [
        (items[1].evidence_id, items[0].evidence_id), (items[3].evidence_id, items[2].evidence_id),
    ]
    assert result.script.count("15") == 1
    assert "Escalate if the reading is at least 8 bar." in result.script
    assert "15 minutes" in result.source_shapes[1].paragraphs


def test_reading_order_assembles_separated_columns_without_moving_original_evidence():
    deck, slide = _slide("Comparing launch plans")
    for x, y, text in [(5.2, 3.1, "The second plan opens in June."), (1, 2, "The first plan covers retail."),
                       (5.2, 2.1, "The second plan covers wholesale."), (1, 3, "The first plan opens in April.")]:
        _text(slide.shapes, text, x, y)
    result = _preview(deck)
    first, third, second, fourth = [item.evidence_id for item in result.evidence]
    assert result.content_structure.reading_order == [first, second, third, fourth]
    assert [group.kind for group in result.content_structure.groups] == ["column", "column"]
    assert result.script.index("opens in April") < result.script.index("covers wholesale")


def test_grouped_labels_and_values_bind_only_when_visually_unambiguous():
    deck, slide = _slide("Regional results")
    group = slide.shapes.add_group_shape()
    _text(group.shapes, "24 units", 2.2, 2, 1)
    _text(group.shapes, "West shipments:", 1, 2, 1.1)
    _text(slide.shapes, "East shipments:", 4, 2, 1)
    _text(slide.shapes, "18 units", 5.1, 2, 1)
    _text(slide.shapes, "21 units", 5.1, 2.08, 1)
    result = _preview(deck)
    relation, = result.content_structure.relationships
    assert relation.kind == "label_value" and "West shipments: 24 units" in result.script
    assert any(group.kind == "grouped_shapes" and len(group.evidence_ids) == 2 for group in result.content_structure.groups)
    assert any(shape.anchor.group_path for shape in result.source_shapes)
    assert len(result.content_structure.technical_values) == 1
    assert result.content_structure.technical_values[0].subject == "West shipments"
    assert result.content_structure.unresolved_relationship_ids == [
        next(item.evidence_id for item in result.evidence if item.text == "East shipments:")
    ]
    assert result.content_structure.review_state == "review_required"


def test_numbered_procedure_keeps_order_and_condition():
    deck, slide = _slide("Start procedure")
    _text(slide.shapes, "1. Check the door latch.\n2. Start the test if the latch is closed.\n3. Record the result.", 1, 2, 8, 1)
    result = _preview(deck)
    assert list(result.content_structure.procedural_steps.values()) == [1, 2, 3]
    assert result.content_structure.facets[result.evidence[1].evidence_id] == ["procedure", "decision"]
    assert result.script.index("door latch") < result.script.index("latch is closed") < result.script.index("Record the result")


def test_powerpoint_indent_retains_a_subordinate_condition_link():
    deck, slide = _slide("Audit follow-up")
    box = _text(slide.shapes, "Record the finding in the log.", 1, 2, 7)
    child = box.text_frame.add_paragraph()
    child.level = 1
    child.text = "If the finding recurs, send it to the audit lead."
    result = _preview(deck)
    parent, child = result.evidence
    assert (parent.paragraph_level, child.paragraph_level) == (0, 1)
    nested, = result.content_structure.relationships
    assert nested.kind == "nested_under" and nested.evidence_ids == (parent.evidence_id, child.evidence_id)
    assert result.content_structure.mandatory_fact_ids == [parent.evidence_id, child.evidence_id]


def test_dense_paragraph_has_source_segments_with_one_stable_fact_id():
    deck, slide = _slide("Pilot handoff")
    sentences = ["Send the draft results to Dr. Rao.", "If the pilot closes early, update the handoff log right away."]
    _text(slide.shapes, " ".join(sentences), 1, 2, 8, 2)
    result = _preview(deck)
    evidence, = result.evidence
    assert result.content_structure.mandatory_fact_ids == [evidence.evidence_id]
    assert result.content_structure.prose_segments == {evidence.evidence_id: sentences}
    assert " ".join(result.content_structure.prose_segments[evidence.evidence_id]) == evidence.text


def test_missing_header_and_merged_subject_do_not_invent_relationships():
    deck, slide = _slide("Results")
    table = _table(slide, [("West", "5 units"), ("East", "8 units")])
    result = _preview(deck)
    native, = result.native_tables
    assert table.first_row and native.header_status == "unresolved"
    assert len(result.evidence) == 2 and all(value.subject is None for value in result.content_structure.technical_values)
    assert result.content_structure.review_state == "review_required"

    deck, slide = _slide("Storage conditions")
    table = _table(slide, [("Item", "Limit"), ("Spare unit", "12 hours"), ("", "20 hours")])
    table.cell(1, 0).merge(table.cell(2, 0))
    result = _preview(deck)
    native, = result.native_tables
    assert native.rows[1].cells[0].row_span == 2 and native.rows[2].cells[0].covered
    assert result.content_structure.unresolved_relationship_ids == [item.evidence_id for item in result.evidence]
    assert all(value.subject is None for value in result.content_structure.technical_values)
    assert {value.expression for value in result.content_structure.technical_values} == {"12 hours", "20 hours"}


def test_blank_and_image_only_slides_have_distinct_states():
    deck, slide = _slide()
    result = _preview(deck)
    assert result.content_structure.review_state == "empty" and not result.script
    image = BytesIO()
    Image.new("RGB", (10, 10), "white").save(image, format="PNG")
    image.seek(0)
    slide.shapes.add_picture(image, Inches(1), Inches(1))
    result = _preview(deck)
    assert result.content_structure.review_state == "review_required" and not result.script and result.needs_description
    assert result.content_structure.unresolved_visual_ids == [result.evidence[0].evidence_id]


def test_business_table_reaches_author_and_reviewer_with_native_row_bindings(monkeypatch):
    deck, slide = _slide("Budget options")
    _table(slide, [("Option", "Budget"), ("Basic plan", "$1500"), ("Expanded plan", "$2500")])
    requests = []

    def model(settings, instructions, payload, response_model):
        if response_model is presenter.PresenterQualityReview:
            assert "native_tables" not in payload and payload["purpose"] == "comparison"
            return response_model(findings=[])
        table, = (payload["content_structure"]["tables"] if response_model is presenter.PresenterDraft else payload["native_tables"])
        requests.append(table)
        assert table["headers"] == ["Option", "Budget"]
        basic, expanded = (fact["fact_id"] for fact in payload["evidence"])
        assert [(row["fact_id"], [cell["text"] for cell in row["cells"]]) for row in table["rows"]] == [
            (basic, ["Basic plan", "$1500"]), (expanded, ["Expanded plan", "$2500"]),
        ]
        if response_model is presenter.PresenterDraft:
            return response_model(spoken_explanation="The Basic plan has a budget of $1500. For the Expanded plan, the budget rises to $2500.",
                                  teaching_plan={"learning_objective": "Compare the plan budgets", "groups": [
                                      {"teaching_point": "Compare budgets", "evidence_ids": [basic, expanded]},
                                  ]})
        return SemanticReview(findings=[], coverage=[{"fact_id": basic, "excerpts": ["S1"]},
                                                     {"fact_id": expanded, "excerpts": ["S2"]}])

    monkeypatch.setattr(presenter, "request_narration_json", model)
    result = _preview(deck, use_ai=True)
    assert result.ai_status == "written" and len(requests) == 2 and len(result.plan.fact_coverage) == 2
