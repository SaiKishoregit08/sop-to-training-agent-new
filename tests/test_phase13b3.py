import pytest

from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.wire import request_v2
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase12_cases import package


class Downgrade:
    protocol = "2.1"

    def __init__(self, invalid=False, disposition="EXCLUDE_NON_INSTRUCTIONAL"):
        self.invalid = invalid
        self.disposition = disposition
        self.repairs = []

    def __call__(self, payload, limit):
        if payload["repair"]:
            self.repairs.append(payload["repair"])
        _, compact, expand = request_v2(payload, indexed=True)
        rows = [
            dict(id=t["id"], span_id="foreign" if self.invalid else t["span_id"],
                 disposition=self.disposition)
            for t in compact["targets"]
        ]
        return expand({"items": rows}, {})


@pytest.mark.parametrize("statement", [
    "The runner must consult the route chart before opening the hatch.",
    "Before opening the hatch, inspect the hinge.",
    "While moving the platform, monitor the clearance gauge.",
    "Do not open the hatch unless the bay is clear.",
    "If the chart is missing, notify the shift lead.",
    "Sign the release register.",
    "Record the temperature in the log to confirm the 20 °C limit.",
])
def test_recovers_bound_duty_in_instructional_handoff(statement):
    pkg = package("d0")
    req = pkg.modules[0].requirements[0]
    req.statement = statement
    cfg = offline(draft=True)
    provider = Downgrade(disposition="REVIEW_REQUIRED")
    result = analyze(pkg, cfg, provider, semantic_recovery=True, budget=Budget(repairs=0))
    decision = next(d for d in result.decisions if d.parent == req.req_id)
    assert decision.final == "TEACH_DIRECTLY"
    assert decision.resolution == "source_fallback"
    assert decision.reconciled.basis == statement
    row = next(u for u in build_handoff(pkg, cfg, result).units if u.requirement_id == req.req_id)
    assert row.wording == statement
    assert row.source == req.source
    assert row.evidence_ids == (decision.id,)
    assert row.limits == tuple(req.verbatim_limits)
    assert row.exceptions == tuple(req.exceptions)
    assert row.fact_ids == decision.protected


@pytest.mark.parametrize("statement", [
    "The reader may consult the glossary for examples.",
    "The route chart contains a list of destinations.",
    "Sign the release register if applicable.",
    "Signature panel from the prior edition.",
    "Record the temperature for the illustrative example.",
])
def test_does_not_promote_non_duties(statement):
    pkg = package("d0")
    req = pkg.modules[0].requirements[0]
    req.statement = statement
    result = analyze(pkg, offline(draft=True), Downgrade(), semantic_recovery=True, budget=Budget(repairs=0))
    assert next(d for d in result.decisions if d.parent == req.req_id).final != "TEACH_DIRECTLY"


@pytest.mark.parametrize("invalid", [True, False])
def test_foreign_binding_and_conflict_stay_in_review(invalid):
    pkg = package("d0")
    first, second = pkg.modules[0].requirements[:2]
    first.statement = "Open the intake flap."
    second.statement = "Do not open the intake flap." if not invalid else "Historical edition credits."
    result = analyze(pkg, offline(draft=True), Downgrade(invalid, "REVIEW_REQUIRED"),
                     semantic_recovery=True, budget=Budget(repairs=0))
    assert next(d for d in result.decisions if d.parent == first.req_id).final == "REVIEW_REQUIRED"


def test_semantic_feedback_uses_verified_definition_only():
    pkg = package("d0")
    first, second = pkg.modules[0].requirements[:2]
    first.statement = "Blue flag means the holding bay is clear."
    second.statement = "A blue flag is shown on the load board."
    provider = Downgrade(disposition="REVIEW_REQUIRED")
    analyze(pkg, offline(draft=True), provider, semantic_recovery=True)
    feedback = next(v for group in provider.repairs for k, v in group.items()
                    if k.startswith(second.req_id + "/"))
    assert feedback["fields"] == ("disposition",)
    assert feedback["previous"]["span_id"]
    assert feedback["verified_dependencies"][0]["text"] == first.statement
