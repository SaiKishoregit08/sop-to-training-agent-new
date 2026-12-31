"""Checks for the Phase 10G0.3 correction pass and saved source guarantees."""

from dataclasses import replace
from io import BytesIO

from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.util import Inches
import pytest

from samples.phase10g03_corrections import TOPICS, _rank_features
from samples.phase10g03_pilot import inputs
from src.ppt_builder.visual_design_corrections import correction_for, render_corrections, validate_corrections
from src.ppt_builder.visual_design_director import build_director_catalog
from src.ppt_builder.visual_director_rendering import DirectedSlide, render_directed_deck


@pytest.fixture(scope="module")
def corrections():
    cases, _, _ = inputs()
    return {topic: correction_for(topic, build_director_catalog(cases[int(topic[1:]) - 1]).evidence)
            for topic in TOPICS}


def test_all_correction_source_facets_have_native_placements(corrections):
    items = tuple(corrections.values())
    content = render_corrections(items)
    report = validate_corrections(content, items)
    assert report["passed"]
    assert len(report["crosswalk"]) == 30
    assert all(p["native_shape_ids"] for p in report["crosswalk"])
    assert all(s["body_floor_pt"] >= 24 for s in report["pages"])


@pytest.mark.parametrize(("topic", "before", "after"), [
    ("T04", "exceeding 20 kg", "at or above 20 kg"),
    ("T07", "tamper-evident, ", ""),
    ("T07", "verified via barcode scan", "already checked"),
    ("T15", "while monitoring", "then monitor"),
])
def test_saved_clause_changes_fail(corrections, topic, before, after):
    items = (corrections[topic],)
    deck = Presentation(BytesIO(render_corrections(items)))
    target = deck.slides[0].shapes
    body = next(s for s in target if s.has_text_frame and "/text/body" in s.name and before in s.text)
    body.text = body.text.replace(before, after)
    altered = BytesIO()
    deck.save(altered)
    assert not validate_corrections(altered.getvalue(), items)["passed"]


def test_loto_requires_monitoring_inside_the_trial_box_and_rejects_arrows(corrections):
    item = corrections["T15"]
    items = (item,)
    deck = Presentation(BytesIO(render_corrections(items)))
    body = next(s for s in deck.slides[0].shapes if s.name == "Section 2/text/body")
    assert "and execute a 15-minute" in body.text and "\nwhile monitoring" in body.text
    deck.slides[0].shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(1), Inches(2), Inches(2), Inches(4))
    altered = BytesIO()
    deck.save(altered)
    assert any("unsupported_connector" in x for x in validate_corrections(altered.getvalue(), items)["errors"])


def test_monitoring_boundary_must_retain_complete_facet(corrections):
    item = corrections["T15"]
    first, trial = item.sections
    source = item.evidence.inputs.statements[0].original_statement
    wrong = replace(item, sections=(first, replace(trial, breaks=(source.index("motor vibration"),))))
    with pytest.raises(ValueError, match="bisects a protected source detail"):
        render_corrections((wrong,))


def test_ranker_counts_scoped_callouts_and_not_large_continuous_prose(corrections):
    item = corrections["T04"]
    catalog = build_director_catalog(item.evidence.inputs)
    prose = next(c for c in catalog.candidates if c.treatment == "prose")
    old = Presentation(BytesIO(render_directed_deck((DirectedSlide(catalog, prose),))))
    new = Presentation(BytesIO(render_corrections((item,))))
    assert _rank_features(item, old.slides[0], {})[0]["prominent_scoped_limits"] == 0
    assert _rank_features(item, new.slides[0], {})[0]["prominent_scoped_limits"] == 2
