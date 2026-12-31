import pytest

from samples.phase10b_storyboards import mutation_cases
from samples.phase10c_visual_training import MUTATIONS, load_rendered_pilots, mutate_saved_deck
from src.ppt_builder.visual_deck_layout import VisualLayoutError
from src.ppt_builder.visual_rendering import render_visual_powerpoint
from src.validation.visual_pptx import validate_visual_powerpoint
from src.validation.visual_spec import VisualSpecRejected


@pytest.fixture(scope="module")
def prototypes():
    eng, wh = load_rendered_pilots()
    return {"ENG": eng, "WH": wh}


def _verify(pilot, content):
    source = pilot.source
    return validate_visual_powerpoint(content, source.spec, source.plan, source.baseline,
                                      inventory=source.original_visuals)


@pytest.mark.parametrize("prefix", ["ENG", "WH"])
def test_native_visual_objects_round_trip(prototypes, prefix):
    pilot = prototypes[prefix]
    report = _verify(pilot, pilot.result.content)
    spec = pilot.source.spec
    assert report.automated_checks_passed and report.validation_status == "REVIEW REQUIRED"
    assert len(report.components) == sum(len(s.components) for s in spec.slides)
    assert len(report.connectors) == sum(len(s.edges) for s in spec.slides)
    assert {row.edge_id for row in report.connectors} == {e.edge_id for s in spec.slides for e in s.edges}
    assert all(row.from_shape_id != row.to_shape_id and row.evidence for row in report.connectors)
    assert {row.asset_id for row in report.originals} == {a.asset_id for a in spec.original_visual_references}
    if prefix == "ENG":
        assert len(report.originals) == 3
        assert sum(row.kind == "triggers_response" for row in report.connectors) == 1
        assert sum(row.kind == "required_before_handover" for row in report.connectors) == 1
    else:
        assert len(report.connectors) == 1 and report.connectors[0].kind == "applies_when"
        assert report.slide_count == 1


@pytest.mark.parametrize("case", MUTATIONS)
def test_unsafe_serialized_powerpoint_mutations_are_held(prototypes, case):
    prefix, diagnostic = MUTATIONS[case]
    pilot = prototypes[prefix]
    forged = mutate_saved_deck(pilot.result.content, case)
    report = _verify(pilot, forged)
    assert not report.automated_checks_passed
    assert diagnostic in {d.code for d in report.diagnostics}


def test_renderer_requires_verified_and_untampered_spec(prototypes):
    eng, wh = prototypes["ENG"].source, prototypes["WH"].source
    tampered = mutation_cases(eng.spec, wh.spec)["trial_duration_changed"]
    with pytest.raises(VisualSpecRejected, match="spec_not_verified"):
        render_visual_powerpoint(eng.spec.model_copy(update={"validation_status": "pending"}), eng.plan,
                                 eng.baseline, inventory=eng.original_visuals)
    with pytest.raises(VisualSpecRejected, match="component_semantics"):
        render_visual_powerpoint(tampered, eng.plan, eng.baseline, inventory=eng.original_visuals)


def test_original_artwork_bytes_are_verified_before_embedding(prototypes):
    pilot = prototypes["ENG"]
    source = pilot.source
    bad = {**pilot.artwork, next(iter(pilot.artwork)): b"unverified image"}
    with pytest.raises(VisualSpecRejected, match="artwork_invalid"):
        render_visual_powerpoint(source.spec, source.plan, source.baseline,
                                 inventory=source.original_visuals, original_artwork=bad)


def test_readable_stacked_decision_keeps_native_source_edge(prototypes, monkeypatch):
    from src.ppt_builder import visual_deck_layout

    pilot = prototypes["ENG"]
    source = pilot.source
    original = visual_deck_layout._card

    def force_narrow_fallback(component, box, **kwargs):
        if component.kind == "decision_condition" and box.width < 6 and component.display_label.startswith("If any"):
            raise VisualLayoutError("Fixture models insufficient side-by-side width.")
        return original(component, box, **kwargs)

    monkeypatch.setattr(visual_deck_layout, "_card", force_narrow_fallback)
    result = render_visual_powerpoint(source.spec, source.plan, source.baseline,
                                      inventory=source.original_visuals, original_artwork=pilot.artwork)
    assert result.report.automated_checks_passed
    assert any("cited condition and response rows" in item for item in result.report.layout_review)
    failure = next(row for row in result.report.connectors if row.kind == "triggers_response")
    assert (failure.from_site, failure.to_site) == (2, 0)

