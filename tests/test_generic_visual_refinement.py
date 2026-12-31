"""Source-agnostic cue, ranking and native reference checks."""

from dataclasses import replace
from io import BytesIO

import pymupdf
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.util import Inches, Pt
import pytest

from src.core.schemas import SourceCitation
from src.core.config import Settings
from src.ppt_builder.full_sop_refinement import (
    enlarge_original, exact_previous_page, refine_verified_deck, resize_table, slide_signature,
)
from src.ppt_builder.generic_visual_design import (
    LearningProfile, generic_offers, measure_design, rank_valid_offers, teaching_priority,
)
from src.ppt_builder.semantic_decomposition import CertifiedStatement, SemanticInput
from src.ppt_builder.teaching_units import ProtectedFacet
from src.ppt_builder.visual_design_director import RankedCandidate, VisualRanking


def source(text, witnesses, *, label="Bench verification"):
    facets = []
    for kind, witness in [("source_clause", text), *witnesses]:
        offset = text.index(witness)
        facets.append(ProtectedFacet(facet_id=f"w{len(facets)}", evidence_id="record", kind=kind,
                                     field="original_statement", start=offset, end=offset+len(witness),
                                     source_text=witness))
    statement = CertifiedStatement(source_id="s", requirement_id="witness", original_statement=text,
                                   citation=SourceCitation(section="4.2", page=1), source_spans=(text,),
                                   label=label, verbatim_limits=(), exceptions=(), protected_facets=tuple(facets),
                                   certificate="synthetic")
    return SemanticInput(case_id="synthetic", sop_id="SOP-DEMO", title=label, source_sha256="0"*64,
                         statements=(statement,))


def test_source_director_offers_generic_actions_and_keeps_certified_order():
    evidence = source("Inspect the carrier, verify the serial label, and record the check in the register.",
                      [("action", "Inspect the carrier"), ("action", "verify the serial label"),
                       ("action", "record the check in the register")])
    director, profile, choices = generic_offers(evidence)
    assert profile.objective == "action"
    assert "action_navigation" in {c.name for c in choices}
    assert "process_flow" not in {c.name for c in choices}
    offer = next(c for c in choices if c.name == "action_navigation")
    native = offer.render()
    assert offer.validate(native)["passed"]
    assert measure_design(profile, Presentation(BytesIO(native)).slides[0])["visible_action_cues"] >= 2
    assert not any(edge.relation.kind == "mandated_sequence" for edge in director.evidence.relationships)


def test_concurrent_instruction_is_not_emitted_as_a_connector_or_split_away():
    text = "Verify the rack is secure, and inspect the assembly while monitoring the alignment indicator."
    evidence = source(text, [("action", "Verify the rack is secure"), ("action", "inspect the assembly"),
                             ("monitoring", "while monitoring the alignment indicator")])
    _, profile, choices = generic_offers(evidence)
    assert profile.objective == "concurrency"
    offer = next(c for c in choices if c.name == "concurrent_bands")
    data = offer.render()
    assert offer.validate(data)["passed"]
    slide = Presentation(BytesIO(data)).slides[0]
    assert any("inspect the assembly" in s.text and "while monitoring the alignment indicator" in s.text
               for s in slide.shapes if s.has_text_frame and "/text/body" in s.name)
    assert not any(s.shape_type.name == "LINE" for s in slide.shapes)


def test_uncertified_or_tied_proposal_cannot_displace_verified_incumbent():
    director, _, choices = generic_offers(source("Inspect the tool.", [("action", "Inspect the tool")]))
    profile = LearningProfile("action", (), (), (), (), (), ())
    baseline = {"min_body_pt": 24, "visible_action_cues": 2, "long_blocks": 3, "concurrent_direction_risk": False}
    worse = {**baseline, "visible_action_cues": 1, "long_blocks": 0}
    better = {**baseline, "visible_action_cues": 3}
    forged = VisualRanking(case_id="wrong", ranking=(RankedCandidate(
        candidate_id=director.candidates[0].candidate_id, advantage="A", tradeoff="B"),))
    assert rank_valid_offers(profile, baseline, {"tied": baseline, "spacious": worse}) == []
    assert rank_valid_offers(profile, baseline, {"good": better}, director=director, advice=forged) == ["good"]
    assert teaching_priority(replace(profile, objective="reference"), better) == (0,)


def test_ranking_preserves_verified_trigger_and_does_not_mutate_native_markup():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    text = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(3), Inches(1))
    text.name, text.text = "x/text/body", "Inspect the shelf."
    before = slide_signature(slide)
    profile = LearningProfile("response", (), (), (), (), (), ())
    measure_design(profile, slide)
    assert slide_signature(slide) == before
    baseline = {"min_body_pt": 12, "visible_action_cues": 1, "visible_role_cues": 1, "separate_response_actions": 1,
                "long_blocks": 3, "concurrent_direction_risk": False, "native_connectors": 1}
    prose = {**baseline, "min_body_pt": 24, "native_connectors": 0}
    assert not rank_valid_offers(profile, baseline, {"prose": prose})


def test_role_matrix_preserves_independent_roles_and_instructions():
    left = source("The Bench Inspector checks the tool.", [("role", "Bench Inspector")], label="Bench Inspector")
    right = source("The Records Clerk files the signed entry.", [("role", "Records Clerk")], label="Records Clerk")
    second = right.statements[0].model_copy(update={"source_id": "s2", "requirement_id": "q2", "certificate": "second"})
    joined = left.model_copy(update={"statements": (left.statements[0], second)})
    _, profile, offers = generic_offers(joined)
    assert profile.objective == "roles"
    matrix = next(o for o in offers if o.name == "role_matrix")
    native = matrix.render()
    assert matrix.validate(native)["passed"]
    saved = Presentation(BytesIO(native))
    assert measure_design(profile, saved.slides[0])["visible_role_cues"] == 2
    wrong = replace(matrix.design, rows=(matrix.design.rows[1], matrix.design.rows[0]))
    with pytest.raises(ValueError, match="exact independent source role"):
        wrong.render()


def test_prior_page_with_fabricated_arrow_is_not_an_incumbent():
    inputs = source("Inspect the marker, and record the reading.",
                    [("action", "Inspect the marker"), ("action", "record the reading")])
    director, _, offers = generic_offers(inputs)
    one = next(o for o in offers if o.name == "prose")
    pptx = Presentation(BytesIO(one.render()))
    slide = pptx.slides[0]
    assert exact_previous_page(slide, director.evidence)
    slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(1), Inches(2), Inches(2), Inches(3))
    assert not exact_previous_page(slide, director.evidence)


def test_response_ranking_uses_individually_certified_actions_and_preserves_warning():
    clause = "If the marker slips, halt inspection, secure the carrier, and notify the bench lead."
    inputs = source(clause, [("condition", "If the marker slips"), ("response", clause.split(", ", 1)[1])])
    _, profile, offers = generic_offers(inputs)
    assert profile.objective == "response"
    assert profile.action_witnesses == ("halt inspection", "secure the carrier", "notify the bench lead")
    flow = next(o for o in offers if o.name == "response_flow")
    slide = Presentation(BytesIO(flow.render())).slides[0]
    baseline = measure_design(profile, slide)
    proposed = {**baseline, "visible_action_cues": baseline["visible_action_cues"] + 3, "safety_callout": False}
    assert baseline["safety_callout"] and not rank_valid_offers(profile, baseline, {"lost_warning": proposed})


def test_table_resize_preserves_exact_native_rows_and_source_cells():
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    shape = slide.shapes.add_table(3, 3, Inches(.6), Inches(1.6), Inches(11), Inches(2))
    data = (("Zone", "Threshold", "Source"), ("Rack A", "At least 5 cm", "p. 1"), ("Rack B", "At most 8 cm", "p. 2"))
    for i, row in enumerate(data):
        for j, text in enumerate(row):
            cell = shape.table.cell(i, j)
            cell.text = text
            cell.text_frame.paragraphs[0].font.size = Pt(13 if i == 0 else 16 if j < 2 else 11)
    witness = resize_table(shape)
    assert witness["to_pt"] > witness["from_pt"]
    assert tuple(tuple(cell.text for cell in row.cells) for row in shape.table.rows) == data
    assert shape.table.cell(1, 2).text_frame.paragraphs[0].font.size.pt == 11


def test_reference_asset_enlarges_without_changing_original_pixel_bytes():
    buffer = BytesIO()
    Image.new("RGB", (900, 700), "white").save(buffer, "PNG")
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    picture = slide.shapes.add_picture(BytesIO(buffer.getvalue()), Inches(3), Inches(2), width=Inches(2))
    picture.name = "Original: verified-page-region"
    before = picture.image.blob
    result = enlarge_original(slide, deck.slide_width)
    assert result["scale"] > 1
    assert picture.image.blob == before
    assert not any((picture.crop_left, picture.crop_right, picture.crop_top, picture.crop_bottom))


def test_generic_value_and_exception_use_complete_source_context():
    source_value = source("Maintain a minimum of 6 mm of clearance for the guide rail.",
                          [("criterion", "minimum of 6 mm of clearance for the guide rail")])
    _, profile, offers = generic_offers(source_value)
    assert profile.objective == "value"
    candidate = next(o for o in offers if o.name == "scoped_limits")
    assert candidate.validate(candidate.render())["passed"]
    assert "minimum of 6 mm of clearance for the guide rail" in profile.value_witnesses
    statement = "A transfer is permitted only for a sealed carrier, provided the label is present and readable."
    source_rule = source(statement, [("exception", statement)])
    _, profile, offers = generic_offers(source_rule)
    assert profile.objective == "exception"
    candidate = next(o for o in offers if o.name == "exception_bands")
    assert candidate.validate(candidate.render())["passed"]
    assert candidate.design.sections[0].breaks == ()  # The exception witness is indivisible.


def test_unseen_synthetic_pdf_can_use_the_complete_generic_workflow(tmp_path):
    from samples.refine_sop_training import _generate

    pdf = tmp_path / "inert-fixture.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        for i, line in enumerate((
            "SOP-TEST-971: Inspecting Inert Display Racks", "SYNTHETIC TEST FIXTURE",
            "Version: 1.0", "Department: Test Engineering", "Approval Status: APPROVED",
            "Approved By: Fixture Quality Assurance", "Approval Date: 2026-01-01", "Effective Date: 2026-01-02",
            "1.0 Purpose", "This procedure covers inspection of inert display racks.",
            "2.0 Procedure",
            "1. Rack readiness: Inspect the feet, verify the label, and record the result in the bench log.",
            "2. Clearance: Maintain a minimum clearance of 12 mm between the rail and the rack.",
            "3.0 Records", "Enter the inspection date in the bench log.",
        )):
            page.insert_text((42, 46 + i*20), line, fontsize=10)
        doc.save(pdf)
    settings = Settings(_env_file=None)
    meta, grounding, files, baseline = _generate(pdf, "T05-07", tmp_path, settings)
    outcome = refine_verified_deck(files, grounding, tmp_path, settings)
    assert meta.sop_id == "SOP-TEST-971" and grounding.passed
    assert outcome.pdf and len(outcome.pages) == baseline["slide_count"]
    assert all(row["verification"] == "verified" for row in outcome.crosswalk)
