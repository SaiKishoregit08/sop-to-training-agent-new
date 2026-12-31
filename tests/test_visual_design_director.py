"""Regression tests for ranked IDs and the final editable visual director pilot."""

import csv
from io import BytesIO
import json

from pptx import Presentation
from pydantic import ValidationError
import pytest

from samples.phase10g03_pilot import inputs, select_choices
from samples.phase10g03_review import FIELDS, evaluate_review
from src.ppt_builder.visual_design_director import (
    RankedCandidate, VisualRanking, build_director_catalog, check_candidate, messages_for_ranking, ranking_issues,
)
from src.ppt_builder.visual_director_rendering import DirectedSlide, _lead, render_directed_deck, validate_directed_deck


@pytest.fixture(scope="module")
def cases():
    source, _, holdouts = inputs()
    return {x.case_id: build_director_catalog(x) for x in source}, holdouts


def _design(catalog, treatment):
    return next(x for x in catalog.candidates if x.treatment == treatment)


def _ranking(catalog, ids=None):
    ids = ids if ids is not None else [x.candidate_id for x in catalog.candidates]
    return VisualRanking(case_id=catalog.evidence.inputs.case_id,
                         ranking=tuple(RankedCandidate(candidate_id=i, advantage="Clear grouping", tradeoff="Full wording")
                                       for i in ids))


def test_sources_holdouts_and_learning_objectives(cases):
    catalogs, held = cases
    assert len(catalogs) == 23 and len(held) == 5
    seen = {(c.evidence.inputs.sop_id, s.requirement_id) for key, c in catalogs.items() if key not in held
            for s in c.evidence.inputs.statements}
    assert all((catalogs[key].evidence.inputs.sop_id, s.requirement_id) not in seen
               for key in held for s in catalogs[key].evidence.inputs.statements)
    for key in ("eng-count", "wh-lift", "wh-exception", "wh-mal", "eng-batch-free"):
        assert len(catalogs[key].candidates) > 1
        packet = json.loads(messages_for_ranking(catalogs[key])[1]["content"])
        assert packet["learning_objective"] and len(packet["candidates"]) == len(catalogs[key].candidates)
        assert packet.keys() == {"case_id", "topic", "learning_objective", "required_units", "attributes",
                                 "certified_relationships", "candidates"}


def test_layout_specific_evidence_is_fixed(cases):
    catalogs, _ = cases
    lift = catalogs["wh-lift"]
    value = _design(lift, "scoped_value")
    assert [a.source_text for a in lift.evidence.attributes if a.attribute_id in value.emphasis_ids] == [
        "maximum of 20 kg per single operator"]
    for key in ("wh-mal", "eng-trial-new"):
        assert not _design(catalogs[key], "walkthrough").edge_ids
        assert "process_flow" not in {x.treatment for x in catalogs[key].candidates}
    response = _design(lift, "response_flow")
    assert response.edge_ids
    with pytest.raises(ValueError, match="differs"):
        check_candidate(lift, response.model_copy(update={"edge_ids": ()}))


@pytest.mark.parametrize("mutation,issue", [
    ("extra", "uncertified_candidate"), ("duplicate", "duplicate_candidate"), ("missing", "missing_candidate"),
    ("wrong_case", "case_mismatch"),
])
def test_ranking_rejects_untrusted_ids(cases, mutation, issue):
    catalog = cases[0]["eng-count"]
    ids = [c.candidate_id for c in catalog.candidates]
    edited = {"extra": [*ids, "V" + "0" * 16], "duplicate": [*ids, ids[0]], "missing": ids[:-1]}
    proposal = _ranking(catalog, edited.get(mutation, ids))
    if mutation == "wrong_case":
        proposal = proposal.model_copy(update={"case_id": "other"})
    assert issue in ranking_issues(catalog, proposal)


def test_proposal_has_no_operational_payload(cases):
    catalog = cases[0]["wh-lift"]
    proposal = _ranking(catalog).model_dump(mode="json")
    proposal["ranking"][0]["text"] = "New source wording"
    with pytest.raises(ValidationError):
        VisualRanking.model_validate(proposal)


def test_action_emphasis_keeps_the_complete_joined_object():
    assert _lead("roll the loaded HDPE pallet or SS 316 trolley inside,") == (
        "roll the loaded HDPE pallet or SS 316 trolley",)
    assert _lead("Transfer strictly one material code and one batch number per trolley or airlock cycle.") == (
        "Transfer strictly one material code and one batch number",)


def test_ranked_top_hold_uses_next_verified_choice(cases):
    catalog = cases[0]["eng-count"]
    ordered = [_design(catalog, "checklist").candidate_id, _design(catalog, "statement_bands").candidate_id,
               _design(catalog, "prose").candidate_id]
    proposal = _ranking(catalog, ordered)
    case = catalog.evidence.inputs.case_id
    call = {case: {"response_id": "fixture"}}
    picks, report = select_choices((catalog,), {case: proposal}, call, set(ordered[1:]))
    assert picks[0].candidate.candidate_id == ordered[1]
    assert report[case]["origin"] == "live_ranked_recovery"
    picks, report = select_choices((catalog,), {case: proposal}, {}, set(ordered))
    assert picks[0].candidate.treatment == "prose"
    assert report[case]["origin"] == "verified_fallback"


@pytest.mark.parametrize("mutation", ["changed_value", "hidden", "missing_condition", "extra_arrow", "wrong_notes"])
def test_native_saved_readback_detects_operations_mutations(cases, mutation):
    catalog = cases[0]["wh-lift"]
    item = DirectedSlide(catalog, _design(catalog, "scoped_value"))
    data = render_directed_deck((item,))
    assert validate_directed_deck(data, (item,))["passed"]
    deck = Presentation(BytesIO(data))
    slide = deck.slides[0]
    condition = next(x for x in slide.shapes if x.has_text_frame and "containers exceeding" in x.text)
    if mutation == "changed_value":
        condition.text = condition.text.replace("20 kg", "24 kg")
    elif mutation == "hidden":
        condition._element.xpath(".//p:cNvPr")[0].set("hidden", "1")
    elif mutation == "missing_condition":
        condition._element.getparent().remove(condition._element)
    elif mutation == "extra_arrow":
        from pptx.enum.shapes import MSO_CONNECTOR
        from pptx.util import Inches

        slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(1), Inches(1), Inches(2), Inches(2))
    else:
        slide.notes_slide.notes_text_frame.text = "Missing evidence"
    output = BytesIO()
    deck.save(output)
    assert not validate_directed_deck(output.getvalue(), (item,))["passed"]


def test_independent_review_requires_two_distinct_complete_ballots(tmp_path):
    (tmp_path / "REVIEW_COORDINATOR_KEY.json").write_text(
        json.dumps({"T01": {"case_id": "topic", "arms": {"X": "C", "Y": "A", "Z": "B"}}}), encoding="utf8")

    def ballot(person, scores):
        path = tmp_path / f"{person}.csv"
        with path.open("w", newline="", encoding="utf8") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            for letter, score in zip(("X", "Y", "Z"), scores, strict=True):
                writer.writerow({"reviewer_id": person, "topic": "T01", "option": letter, "teaching_clarity": score,
                                 "hierarchy": score, "reading_order": score})
        return path

    first = ballot("One", (5, 3, 4))
    second = ballot("Two", (5, 4, 4))
    with pytest.raises(ValueError, match="distinct"):
        evaluate_review(tmp_path, [first, first])
    assert evaluate_review(tmp_path, [first, second])["against_best_prior"] == {"win": 1}
    second = ballot("Two", (4, 4, 5))
    assert evaluate_review(tmp_path, [first, second])["against_best_prior"] == {"tie_or_disagreement": 1}
