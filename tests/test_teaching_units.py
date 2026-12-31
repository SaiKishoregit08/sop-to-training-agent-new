import json
from types import SimpleNamespace

import pytest

from samples.phase10a_eng047 import PILOT_SCOPE, load_pilot_source, mutate_line, mutation_cases
from src.core.config import Settings
from src.ppt_builder.teaching_units import (
    ActivityScope, TeachingProposal, TeachingProposalBatch, TeachingUnitError, TeachingUnitPlan,
    apply_teaching_proposals, prepare_teaching_units, suggest_teaching_units, validate_teaching_units,
)
from src.prompt_engine.eligibility import EligibilityError

_MUTATIONS = (
    "duration_15_to_10", "temperature_comparator_reversed", "interlock_threshold_removed",
    "out_of_service_removed", "qa_notification_removed", "supervisor_verification_bypassed",
    "maintenance_order_reversed", "personnel_clear_prerequisite_omitted", "conditional_cleaning_omitted",
    "annexure_reclassified_as_sop_body", "counts_combined", "unsupported_instruction",
    "unit_omitted", "required_record_omitted", "unsupported_paraphrase", "question_added",
    "source_reference_missing",
)


@pytest.fixture(scope="module")
def pilot():
    return load_pilot_source()


def _lines(unit, requirement_id):
    return [line.text for line in unit.wording if line.evidence_id == f"requirement:{requirement_id}"]


def test_pilot_keeps_exact_proof_and_accepts_shorter_workflow(pilot):
    original_package = pilot.package.model_dump_json()
    baseline = pilot.baseline
    replay = TeachingProposalBatch(proposals=tuple(
        TeachingProposal(unit_id=unit.unit_id, wording=unit.wording) for unit in baseline.units
    ))
    result = apply_teaching_proposals(baseline, replay)
    assert all(item.outcome == "accepted" for item in result.decisions)
    plan = TeachingUnitPlan.model_validate_json(result.plan.model_dump_json())
    validate_teaching_units(plan, baseline)
    assert pilot.package.model_dump_json() == original_package
    assert plan.review_status == "REVIEW REQUIRED"
    assert len(plan.units) == 5
    assert {req for unit in plan.units for req in unit.source_requirement_ids} == {
        req for activity in PILOT_SCOPE for req in (*activity.sequence, *activity.references)
    }
    assert len(plan.outside_scope_requirement_ids) == 42
    for unit in plan.units:
        covered = [facet_id for line in unit.wording for facet_id in line.facet_ids]
        assert set(covered) == {facet.facet_id for facet in unit.protected_facets}
        assert len(covered) == len(set(covered))
        records = {item.evidence_id: item for item in unit.evidence}
        for facet in unit.protected_facets:
            field = getattr(records[facet.evidence_id], facet.field)
            if facet.field_index is not None:
                field = field[facet.field_index]
            assert facet.source_text == field[facet.start:facet.end]
    trial = plan.units[2]
    lines = _lines(trial, "M04-REQ-006")
    assert lines[:3] == ["Verify personnel are clear.", "Remove personal LOTO padlocks.", "Restore utilities."]
    assert lines[3] == "Run a 15-minute continuous no-load trial."
    assert len(" ".join(lines).split()) < len(trial.evidence[0].original_statement.split())
    assert "must remain ≤ 65 °C" in lines[4]
    assert any(facet.comparator == "≤" and facet.values == ("65",) and facet.unit == "°C"
               for facet in trial.protected_facets)
    assert any(facet.source_text == "Engineering Supervisor and QA" and facet.kind == "role"
               for facet in trial.protected_facets)
    assert any(facet.kind == "monitoring" and facet.governed_by for facet in trial.protected_facets)
    assert trial.action_sequence == ("requirement:M04-REQ-006", "requirement:M06-REQ-003")
    noise = next(item for item in trial.evidence if "no abnormal noise" in item.original_statement)
    assert noise.requirement_id is None and noise.annexure_row.row == 7 and noise.citation.page == 6
    assert any(line.evidence_id == noise.evidence_id and "Original annexure checklist" in line.text
               for line in trial.wording)
    assert plan.units[0].evidence[-1].annexure_row.row == 2
    assert plan.units[1].evidence[-1].annexure_row.row == 8
    closeout = plan.units[3]
    cleaning = _lines(closeout, "M04-REQ-007")
    assert cleaning[0] == "Whenever any product-contact surface or interior chamber was opened"
    assert cleaning[1].startswith("Notify Production or Laboratory personnel")
    handover = [f for f in closeout.protected_facets if f.evidence_id == "requirement:M04-REQ-008"]
    gate = next(f for f in handover if f.kind == "prerequisite")
    assert "supervisor verification" in gate.source_text
    assert all(gate.facet_id in f.governed_by for f in handover if f.kind == "action")


@pytest.mark.parametrize("case", _MUTATIONS)
def test_unsafe_replays_use_exact_source_fallback(pilot, case):
    baseline = pilot.baseline
    proposal = mutation_cases(baseline)[case]
    result = apply_teaching_proposals(baseline, TeachingProposalBatch(proposals=(proposal,)))
    decision = next(item for item in result.decisions if item.unit_id == proposal.unit_id)
    expected = next(unit for unit in baseline.units if unit.unit_id == proposal.unit_id)
    unit = next(unit for unit in result.plan.units if unit.unit_id == proposal.unit_id)
    assert decision.outcome == "rejected"
    assert decision.reason in unit.review_findings
    assert unit.verification == "source_fallback" and unit.wording == expected.fallback_wording
    validate_teaching_units(result.plan, baseline)


@pytest.mark.parametrize("case", ["duplicate", "outside_scope", "incomplete"])
def test_invalid_or_incomplete_proposal_batch(pilot, case):
    unit = pilot.baseline.units[0]
    good = TeachingProposal(unit_id=unit.unit_id, wording=unit.wording)
    batches = {
        "duplicate": (good, good),
        "outside_scope": (good, good.model_copy(update={"unit_id": "different-sop"})),
        "incomplete": (good,),
    }
    result = apply_teaching_proposals(pilot.baseline, TeachingProposalBatch(proposals=batches[case]))
    assert {item.outcome for item in result.decisions} == (
        {"accepted", "missing"} if case == "incomplete" else {"rejected"}
    )
    assert result.plan.units[-1].verification == "source_fallback"
    validate_teaching_units(result.plan, pilot.baseline)


@pytest.mark.parametrize("case", ["missing", "duplicate", "reverse", "wrong_citation", "empty_facets"])
def test_saved_teaching_plan_rejects_altered_proof(pilot, case):
    baseline = pilot.baseline
    unit = baseline.units[0]
    evidence = unit.evidence[0]
    wrong_citation = evidence.model_copy(update={"citation": evidence.citation.model_copy(update={"page": 1})})
    altered = {
        "missing": baseline.units[1:],
        "duplicate": (unit, *baseline.units),
        "reverse": baseline.units[::-1],
        "wrong_citation": (unit.model_copy(update={"evidence": (wrong_citation, *unit.evidence[1:])}),
                           *baseline.units[1:]),
        "empty_facets": (unit.model_copy(update={"protected_facets": ()}), *baseline.units[1:]),
    }
    plan = baseline.model_copy(update={"units": altered[case]})
    with pytest.raises(TeachingUnitError):
        validate_teaching_units(plan, baseline)


def test_source_gate_eligibility_and_order_cannot_be_bypassed(pilot):
    settings = Settings(_env_file=None)
    with pytest.raises(TeachingUnitError, match="strict source PASS"):
        prepare_teaching_units(pilot.package, pilot.grounding.model_copy(update={"strict_mode": False}),
                               settings, scope=PILOT_SCOPE, annexure_criteria=pilot.criteria)
    with pytest.raises(TeachingUnitError, match="verified source claim"):
        claims = pilot.grounding.claim_evidence
        change = claims[0].model_copy(update={"source_spans": []})
        prepare_teaching_units(pilot.package, pilot.grounding.model_copy(update={"claim_evidence": [change, *claims[1:]]}),
                               settings, scope=PILOT_SCOPE, annexure_criteria=pilot.criteria)
    with pytest.raises(TeachingUnitError, match="lesson order"):
        prepare_teaching_units(pilot.package, pilot.grounding, settings,
                               scope=PILOT_SCOPE[::-1], annexure_criteria=pilot.criteria)
    with pytest.raises(TeachingUnitError, match="eligible requirement"):
        prepare_teaching_units(pilot.package, pilot.grounding, settings, scope=(ActivityScope(references=("FAKE",)),))
    with pytest.raises(TeachingUnitError, match="original checklist row"):
        prepare_teaching_units(pilot.package, pilot.grounding, settings, scope=PILOT_SCOPE, annexure_criteria=())
    with pytest.raises(EligibilityError):
        package = pilot.package.model_copy(update={"review_status": pilot.package.review_status.model_copy(update={
            "approval_status": "DRAFT", "is_training_eligible": False,
        })})
        prepare_teaching_units(package, pilot.grounding, settings, scope=PILOT_SCOPE, annexure_criteria=pilot.criteria)


@pytest.mark.parametrize(("key", "kind", "fragment", "replacement"), [
    ("M01-REQ-002", "exception", "This procedure does not govern", None),
    ("M02-REQ-001", "prohibition", "Never remove", "Remove"),
])
def test_explicit_exclusion_and_prohibition_are_protected(pilot, key, kind, fragment, replacement):
    baseline = prepare_teaching_units(pilot.package, pilot.grounding, Settings(_env_file=None),
                                      scope=(ActivityScope(references=(key,)),))
    proposal = mutate_line(baseline, key, fragment, replacement)
    result = apply_teaching_proposals(baseline, TeachingProposalBatch(proposals=(proposal,)))
    assert result.decisions[0].outcome == "rejected"
    assert any(facet.kind == kind for facet in result.plan.units[0].protected_facets)
    assert result.plan.units[0].wording == baseline.units[0].fallback_wording
    validate_teaching_units(result.plan, baseline)


def test_provider_replay_uses_configured_model_and_falls_back_on_missing_candidate(pilot):
    settings = Settings(_env_file=None, llm_model="fixture-model")
    calls = []

    def complete(*, model, response_model, messages):
        assert model == "fixture-model" and response_model is TeachingProposal
        payload = json.loads(messages[-1]["content"])
        calls.append(payload["unit_id"])
        if len(calls) == 1:
            raise RuntimeError("replayed provider failure")
        return response_model(unit_id=payload["unit_id"], wording=payload["wording"])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    result = suggest_teaching_units(pilot.baseline, settings, client=client)
    assert len(calls) == 5
    assert result.decisions[0].outcome == "missing"
    assert result.plan.units[0].verification == "source_fallback"
    assert all(decision.outcome == "accepted" for decision in result.decisions[1:])
    assert result.diagnostics
    validate_teaching_units(result.plan, pilot.baseline)

