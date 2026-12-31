from dataclasses import replace

import pytest

from samples.phase10e1_forms import MUTATIONS, generalization, load_forms_pilot, mutate, synthetic_form
from src.ppt_builder.form_walkthrough import FormLayoutError, compose_form_pages
from src.validation.form_walkthrough import validate_form_walkthrough


@pytest.fixture(scope="module")
def pilot():
    return load_forms_pilot()


def test_verified_forms_keep_the_original_deck_and_append_two_readable_views(pilot):
    result = validate_form_walkthrough(pilot.content, pilot.baseline.content, pilot.trusted, pilot.crosswalk)
    assert result.report.passed, result.report.findings
    assert result.report.baseline_slides == 11 and result.report.supplement_slides == 2
    assert result.report.review_status == "REVIEW REQUIRED" and result.report.classroom_projection == "not_assessed"
    assert [record["rows"] for record in result.report.rows] == [[2, 8], [7]]
    assert all(picture["applicable_source_text_pt"] >= 16 for row in result.report.rows for picture in row["pictures"])
    assert pilot.crosswalk[-1].criterion == "≤ 65 °C; no abnormal noise"
    assert pilot.crosswalk[-1].row_cells[-2:] == ("", "")
    assert all(v.request.page == 6 and v.request.table_id == "TBL-006" for v in pilot.crosswalk)
    base = pilot.baseline.assess(result.baseline_view)
    assert base.fidelity.automated_checks_passed and len(base.fidelity.originals) == 3
    assert len(base.fidelity.components) == 33 and len(base.fidelity.connectors) == 13


@pytest.mark.parametrize("case", MUTATIONS)
def test_unsafe_saved_form_change_is_held(pilot, case):
    content, claimed = mutate(pilot, case)
    result = validate_form_walkthrough(content, pilot.baseline.content, pilot.trusted, claimed).report
    assert not result.passed
    assert any(i.code == MUTATIONS[case] and i.severity == "BLOCKER" and i.correction for i in result.findings)


def test_form_renderer_requires_the_source_certified_bytes(pilot):
    row = replace(pilot.trusted[0][0], row_png=b"different image")
    with pytest.raises(FormLayoutError, match="checksums"):
        compose_form_pages(((row,),))


def test_additional_fixture_validates_automatic_and_reviewed_coordinates():
    result = synthetic_form()
    assert result["source"]["coordinates"] == "automatic verified table"
    assert result["reviewed_coordinate_check"] == "reviewed coordinates matched to verified table"
    assert tuple(result["source"]["excerpt"]["bbox"]) == (42, 98, 537, 121)


def test_blank_warehouse_form_holds_unreliable_row_geometry():
    result = generalization()
    assert result["form"] == "FORM-WH-082-A" and result["coordinates"] == "none inferred"
    assert result["status"] == "held for complete-source fallback"
