"""Independent evidence ID and native saved-slide mutation coverage."""

from io import BytesIO
import json

from pptx import Presentation
import pytest

from samples.phase10g02_pilot import audit_earlier_rejections, inputs_for_pilot
from src.ppt_builder.evidence_candidates import build_catalog, messages_for_catalog, selection_for, validate_selection
from src.ppt_builder.evidence_visual_rendering import EvidenceComposition, render_evidence_deck, validate_evidence_deck


@pytest.fixture(scope="module")
def catalogs():
    return {c.case_id:build_catalog(c) for c in inputs_for_pilot()[0]}


def select(catalog, family, arrows=False):
    option = next(o for o in catalog.options if o.family==family)
    return selection_for(catalog,option,links=option.allowed_relationship_ids if arrows else ())


def test_holdouts_and_whole_source_coverage(catalogs):
    assert len(catalogs)==18
    prior = {(g.inputs.sop_id,s.requirement_id) for key,g in catalogs.items() if not key.endswith("-new")
             for s in g.inputs.statements}
    holdout = {(g.inputs.sop_id,s.requirement_id) for key,g in catalogs.items() if key.endswith("-new")
               for s in g.inputs.statements}
    assert len(holdout)==5 and not prior & holdout
    for catalog in catalogs.values():
        assert catalog==build_catalog(catalog.inputs)
        display_ids = {u.display_id for u in catalog.display_units}
        assert len(display_ids)==len(catalog.display_units)
        assert all(a.owner_id in display_ids and a.attribute_id not in display_ids for a in catalog.attributes)
        for statement in catalog.inputs.statements:
            owned=[u.atom for u in catalog.display_units if u.atom.source_id==statement.source_id]
            assert "".join(a.text for a in owned)==statement.original_statement
            assert {f for a in owned for f in a.protected_facet_ids}=={f.facet_id for f in statement.protected_facets}
        for option in catalog.options:
            assert tuple(key for g in option.groups for key in g.display_ids)==tuple(u.display_id for u in catalog.display_units)


def test_historical_audit_preserves_all_provider_completions(catalogs):
    records = audit_earlier_rejections(tuple(catalogs.values()))
    assert len(records)==len({r["completion_id"] for r in records})==29
    assert sum("structured_schema_error" in r["categories"] for r in records)==8
    assert any(r["potentially_usable_source_quotations_detected"] for r in records)


def test_provider_packet_contains_no_expected_design_and_attributes_are_owned(catalogs):
    catalog = catalogs["eng-interlock"]
    packet = json.loads(messages_for_catalog(catalog)[1]["content"])
    assert "expected_layout" not in packet and "prior_design" not in packet
    assert packet["required_display_ids"]==[u.display_id for u in catalog.display_units]
    assert any("Engineering Supervisor and QA" in a["witness"] for a in packet["embedded_attributes"])


@pytest.mark.parametrize("fault,why",[
    ("lost","missing_protected_content"),("duplicate","duplicate_display_ownership"),
    ("reorder","changed_source_order"),("invented","unknown_display_id"),("group","invalid_group_partition"),
    ("edge","unsupported_relationship"),("partial","partial_trigger_response_group"),("chart","unsupported_layout_id"),
    ("owner","unknown_display_id"),
])
def test_invalid_id_group_and_relationship_claims_fail_closed(catalogs,fault,why):
    catalog = catalogs["eng-interlock"]
    choice = select(catalog,"response_group",arrows=True)
    if fault=="lost":
        update={"display_ids":choice.display_ids[:-1]}
    elif fault=="duplicate":
        update={"display_ids":(*choice.display_ids,choice.display_ids[-1])}
    elif fault=="reorder":
        update={"display_ids":tuple(reversed(choice.display_ids))}
    elif fault=="invented":
        update={"display_ids":(*choice.display_ids,"invented")}
    elif fault=="group":
        update={"group_ids":(*choice.group_ids,choice.group_ids[-1])}
    elif fault=="edge":
        update={"relationship_ids":(*choice.relationship_ids,"invented")}
    elif fault=="partial":
        update={"relationship_ids":choice.relationship_ids[:1]}
    elif fault=="owner":
        update={"display_ids":(*choice.display_ids,catalog.attributes[0].attribute_id)}
    else:
        update={"layout_id":"pie"}
    assert why in validate_selection(catalog,choice.model_copy(update=update))


@pytest.mark.parametrize("case,witness,changed",[
    ("eng-interlock","within 2 seconds","within 3 seconds"),
    ("eng-interlock","exceeds","falls below"),
    ("eng-interlock","Engineering Supervisor and QA","QA"),
    ("wh-exception","provided each batch","even if each batch"),
    ("wh-excursion-unseen","15 cumulative minutes","30 cumulative minutes"),
    ("wh-lift","per single operator","per team"),
])
def test_valid_ids_cannot_authorize_mutated_source_meaning(catalogs,case,witness,changed):
    catalog = catalogs[case]
    units = list(catalog.display_units)
    i = next(idx for idx,u in enumerate(units) if witness in u.atom.text)
    u = units[i]
    units[i] = u.model_copy(update={"atom":u.atom.model_copy(update={"text":u.atom.text.replace(witness,changed)})})
    submitted = catalog.model_copy(update={"display_units":tuple(units)})
    assert "altered_evidence_catalog" in validate_selection(catalog,select(catalog,"exact_source"),catalog=submitted)


def test_nested_source_offsets_and_partial_ranges_fail_closed(catalogs):
    catalog = catalogs["wh-crt"]
    choice = select(catalog,"parameter_card")
    incomplete = next(a for a in catalog.attributes if a.source_text.strip()=="15 °C")
    assert "unsupported_emphasis" in validate_selection(catalog,choice.model_copy(
        update={"emphasis_ids":(incomplete.attribute_id,)}))
    forged = incomplete.model_copy(update={"start":incomplete.start+1})
    spoof = catalog.model_copy(update={"attributes":tuple(forged if a==incomplete else a for a in catalog.attributes)})
    assert "altered_evidence_catalog" in validate_selection(catalog,choice,catalog=spoof)


@pytest.mark.parametrize("fault",["hidden","wrong_arrow","missing_action","changed_name"])
def test_independent_saved_readback_holds_native_mutations(catalogs,fault):
    c = catalogs["eng-interlock"]
    composition = (EvidenceComposition(c,select(c,"response_group",arrows=True)),)
    deck = Presentation(BytesIO(render_evidence_deck(composition)))
    slide = deck.slides[0]
    body = next(s for s in slide.shapes if s.name.endswith("/text/body") and "Engineering Supervisor" in s.text)
    if fault=="hidden":
        body._element.xpath("./*/p:cNvPr")[0].set("hidden","1")
    elif fault=="wrong_arrow":
        arrow = next(s for s in slide.shapes if s.name=="VERIFIED-TRIGGER")
        arrow._element.xpath(".//a:endCxn")[0].set("id",str(body.shape_id))
    elif fault=="missing_action":
        body._element.getparent().remove(body._element)
    else:
        body.text_frame.text=body.text.replace("Engineering Supervisor and QA","QA only")
    changed=BytesIO()
    deck.save(changed)
    assert not validate_evidence_deck(changed.getvalue(),composition)["passed"]


def test_exact_scope_separate_from_threshold_response_is_editable(catalogs):
    c = catalogs["wh-lift"]
    composition = (EvidenceComposition(c,select(c,"threshold_and_response",arrows=True)),)
    checked=validate_evidence_deck(render_evidence_deck(composition),composition)
    assert checked["passed"] and checked["pages"][0]["verified_native_connectors"]==1
    assert len(checked["crosswalk"])==3
