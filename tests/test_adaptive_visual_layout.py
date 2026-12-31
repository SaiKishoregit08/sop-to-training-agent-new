from dataclasses import replace

import pytest

from samples.phase10c_visual_training import mutate_saved_deck
from samples.phase10d_adaptive_training import (
    SAVED_MUTATIONS, _hidden_prerequisite, load_adaptive_pilots, plan_mutations, verify_adaptive,
)
from src.ppt_builder.adaptive_visual_layout import ResolvedVisualPagePlan, _compact_fields
from src.ppt_builder.visual_deck_layout import build_render_plan

_PLAN_MUTATIONS = (
    "cross_unit_merge", "reversed_action_sequence", "condition_detached_from_response", "wrong_failure_trigger",
    "unsupported_branch_position", "connected_graph_split", "incorrect_artwork_placement", "missing_consolidated_card",
    "incorrect_requirement_mapping", "insufficient_label_size", "text_overflow", "excessive_crowding",
    "empty_continuation", "duplicate_component", "inconsistent_reading_order", "changed_source_citation",
    "changed_layer_order",
)


@pytest.fixture(scope="module")
def pilots():
    return load_adaptive_pilots()


def test_adaptive_resolves_trial_support_into_one_readable_page(pilots):
    eng = pilots["ENG"]
    source = eng.baseline.source
    earlier = build_render_plan(source.spec, source.original_visuals)
    assert len(earlier) == 12
    plan = ResolvedVisualPagePlan.model_validate_json(eng.resolved.model_dump_json())
    assert len(plan.pages) == 11 and sum(p.original_asset_id is not None for p in plan.pages) == 3
    combined = next(page for page in plan.pages if page.group.baseline_pages == (5, 6))
    assert len(combined.group.component_ids) == 4 and len(combined.group.teaching_unit_ids) == 1
    assert not combined.group.edge_ids and not combined.quality.diagnostics
    assert combined.quality.min_body_pt >= 16 and combined.quality.min_parameter_pt >= 22
    text = "\n".join(block.text for card in combined.geometry.cards for block in card.blocks)
    for value in ("Daily (before first shift)", "Post-PM 15-minute trial run", "calibrated IR thermometer",
                  "Original annexure · FORM-ENG-047-A", "no abnormal noise", "Engineering Technician"):
        assert value in text
    assert len([page for page in plan.pages if page.quality.sparse]) < 2
    assert any(d.outcome == "rejected" and d.baseline_pages == (5, 6) and d.strategy == "single evidence band"
               for d in plan.candidate_decisions)
    report = verify_adaptive(eng, resolved=plan)
    assert report.automated_checks_passed and report.validation_status == "REVIEW REQUIRED"
    assert len(report.components) == 33 and len(report.connectors) == 13
    assert {o.sha256 for o in report.originals} == {a.content_sha256 for a in source.spec.original_visual_references}
    assert len({facet for page in plan.pages for facet in page.group.facet_ids}) == 74


def test_handovers_and_one_slide_wh_stay_source_bound(pilots):
    handover = next(p for p in pilots["ENG"].resolved.pages if p.group.baseline_pages == (8,))
    assert len(handover.routing) == 5 and handover.quality.min_body_pt == 20
    assert any("supervisor verification" in block.text and block.size == 22
               for card in handover.geometry.cards for block in card.blocks)
    assert any(d.outcome == "rejected" and "Separate teaching-unit scopes" in d.reason
               for d in pilots["ENG"].resolved.candidate_decisions)
    wh = pilots["WH"]
    assert len(wh.resolved.pages) == 1
    assert wh.resolved.pages[0].geometry == build_render_plan(
        wh.baseline.source.spec, wh.baseline.source.original_visuals,
    )[0]
    assert len(wh.rendered.report.connectors) == 1


def test_compact_parameter_keeps_scope_outside_its_fields(pilots):
    page, = pilots["WH"].resolved.pages
    limit = page.geometry.cards[0]
    # A standalone value card can carry its scope in parameter metadata alone.
    card = replace(limit, component=limit.component.model_copy(update={"fields": ()}))
    compact = _compact_fields(card, card.box.x, card.box.y, card.box.width)
    scope = card.component.parameters[0].scope
    assert any(f"Applies to: {scope}" in block.text for block in compact.blocks)


@pytest.mark.parametrize("case", _PLAN_MUTATIONS)
def test_corrupt_resolved_page_plan_is_held(pilots, case):
    eng = pilots["ENG"]
    candidate = plan_mutations(eng.resolved)[case]
    report = verify_adaptive(eng, resolved=candidate)
    assert not report.automated_checks_passed
    assert "pptx_or_layout" in {issue.code for issue in report.diagnostics}


@pytest.mark.parametrize("case", SAVED_MUTATIONS)
def test_corrupt_serialized_adaptive_deck_is_held(pilots, case):
    key, mutation, expected = SAVED_MUTATIONS[case]
    pilot = pilots[key]
    report = verify_adaptive(pilot, mutate_saved_deck(pilot.rendered.content, mutation))
    assert not report.automated_checks_passed
    assert expected in {issue.code for issue in report.diagnostics}


def test_hidden_prerequisite_is_held_on_resized_graph(pilots):
    eng = pilots["ENG"]
    output = _hidden_prerequisite(eng.rendered.content)
    report = verify_adaptive(eng, output)
    assert not report.automated_checks_passed
    assert "hidden_or_locked" in {issue.code for issue in report.diagnostics}

