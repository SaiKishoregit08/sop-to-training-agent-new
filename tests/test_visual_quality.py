"""Saved slide meaning and classroom-readability signals for the opt-in visual path."""

import pytest

from samples.phase10e_validation import BASELINE, MUTATIONS, load_pilots, mutate_presentation


@pytest.fixture(scope="module")
def pilots():
    return load_pilots()


@pytest.mark.parametrize("prefix,slide_count,edge_count", [("ENG", 11, 13), ("WH", 1, 1)])
def test_grounded_rendered_pilot_quality(pilots, prefix, slide_count, edge_count):
    pdf = (BASELINE / f"{prefix}_VISUAL_TRAINING_ADAPTIVE.pdf").read_bytes()
    report = pilots[prefix].assess(pdf=pdf)
    assert report.fidelity.automated_checks_passed
    assert report.render_evidence == "libreoffice_pdf" and report.operator_comprehension == "not_assessed"
    assert report.disposition == "REVIEW REQUIRED"
    assert len(report.slides) == slide_count
    assert len(report.relationships) == edge_count
    assert all(e["visual_association_clear"] and e["native_binding_verified"] for e in report.relationships)
    assert all(s.teaching_objectives and s.title for s in report.slides)
    assert not any(f.severity == "BLOCKER" for f in report.findings)
    if prefix == "ENG":
        assert report.slides[4].intended_use == "supporting reference"
        assert report.slides[4].measurements["body_words"] == 122
        assert {f.code for f in report.findings if f.severity == "HIGH"} == {"original_artwork_small"}
        assert all(a["sha256_verified"] for s in report.slides for a in s.artwork)
        assert len(report.fidelity.originals) == 3
    else:
        assert report.automated_disposition == "review_required"
        text = "\n".join(report.slides[0].visible_component_text.values())
        assert all(label in text for label in ("≤ 20 kg", "> 20 kg", "per single operator",
                                              "hydraulic drum lifters", "pallet jacks", "two-person mechanical assists"))


@pytest.mark.parametrize("case", MUTATIONS)
def test_independent_quality_holds_unsafe_visual_change(pilots, case):
    prefix, code = MUTATIONS[case]
    pilot = pilots[prefix]
    result = pilot.assess(mutate_presentation(pilot.content, case))
    assert result.automated_disposition == "held"
    assert any(i.code == code and i.severity in {"BLOCKER", "HIGH"} and i.correction for i in result.findings)
    if case == "misleading_proximity_with_bound_xml":
        edge, = result.relationships
        assert edge["native_binding_verified"] and not edge["visual_association_clear"]


def test_reads_only_the_expected_slide_preview(pilots):
    other = (BASELINE / "WH_VISUAL_TRAINING_ADAPTIVE.pdf").read_bytes()
    report = pilots["ENG"].assess(pdf=other)
    assert report.render_evidence == "unavailable" and report.fidelity.automated_checks_passed
    assert any(f.code == "invalid_render_evidence" and f.severity == "BLOCKER" for f in report.findings)
