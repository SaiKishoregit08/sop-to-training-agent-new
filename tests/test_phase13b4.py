from pathlib import Path

import pytest

from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.correction import operational_control
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.protection import protection_provenance
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase12_cases import package
from tests.benchmarks.phase1_run import read
from tests.test_phase13b3 import Downgrade


CONTRAST = Path(__file__).with_name("benchmarks") / "phase13b4_contrast_v1.json"
STATES = {"prohibition": "operational_instruction", "authorization": "operational_instruction",
          "reference": "optional_reference", "administration": "administrative",
          "consultation": "mandatory_consultation", "duty": "operational_instruction",
          "explanation": "essential_explanation"}


@pytest.mark.parametrize("wording,label", read(CONTRAST))
def test_frozen_contrast(wording, label):
    pkg = package("d0")
    req, dependent = pkg.modules[0].requirements[:2]
    req.statement = wording
    if label == "explanation":
        dependent.statement = "The dispatcher must inspect the guard clearance."
    cfg = offline(draft=True)
    result = analyze(pkg, cfg, Downgrade(disposition="REVIEW_REQUIRED"), semantic_recovery=True,
                     conditional_controls=True, budget=Budget(repairs=0))
    decision = next(d for d in result.decisions if d.parent == req.req_id)
    record = next(r for r in protection_provenance(pkg, result.inventory).records if r.evidence_id == decision.id)
    source = next(u for u in result.inventory.units if u.id == decision.id)
    assert record.retain
    assert bool(record.legacy_reasons) == source.mandatory
    assert (record.state == STATES[label]) if label in STATES else not record.mandatory_teaching
    handoff = build_handoff(pkg, cfg, result)
    taught = next((u for u in handoff.units if u.requirement_id == req.req_id), None)
    if label in {"prohibition", "authorization", "consultation", "duty"}:
        assert decision.resolution == "source_fallback"
        assert decision.reconciled.basis == wording
        if label in {"prohibition", "authorization"}:
            assert decision.reconciled.roles == (("MUST_AVOID",) if label == "prohibition" else ("DECISION",))
        assert taught.wording == wording and taught.source == req.source
        assert taught.evidence_ids == (decision.id,) and taught.fact_ids == decision.protected
        assert taught.limits == tuple(req.verbatim_limits) and taught.exceptions == tuple(req.exceptions)
    else:
        assert taught is None
        assert decision.final == "REVIEW_REQUIRED"


def test_control_scope_and_authorization():
    assert operational_control("Do not lift the crate until the guide is in position.") == {
        "actor": None, "action": "lift", "object": "the crate",
        "condition": "until the guide is in position.", "kind": "prohibition"}


@pytest.mark.parametrize("invalid,condition", [(False, ""), (False, " until the dock is clear"), (True, "")])
def test_prohibition_conflict_or_foreign_span(invalid, condition):
    pkg = package("d0")
    first, second = pkg.modules[0].requirements[:2]
    first.statement = "Do not raise the ramp" + condition + "."
    second.statement = "Raise the ramp." if not invalid else "Former typesetting credits."
    cfg = offline(draft=True)
    result = analyze(pkg, cfg, Downgrade(invalid=invalid, disposition="REVIEW_REQUIRED"),
                     semantic_recovery=True, conditional_controls=True, budget=Budget(repairs=0))
    assert not any(u.requirement_id == first.req_id for u in build_handoff(pkg, cfg, result).units)
    if not invalid:
        records = protection_provenance(pkg, result.inventory).records
        assert next(r for r in records if r.parent_id == first.req_id).state == "unresolved"
