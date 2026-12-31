import pytest
from src.prompt_engine.training_intelligence.orchestrator import analyze, Budget
from src.prompt_engine.training_intelligence.agents import Provider
from src.prompt_engine.eligibility import EligibilityError
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase1_control import CASES, controlled, mutate
from tests.benchmarks.phase1_cases import package, CASES as LABELS

SETTINGS = offline(draft=True)


@pytest.mark.parametrize("i", range(len(CASES)))
def test_unsafe(i):
    pkg = package(CASES[i][1])
    result = analyze(pkg, SETTINGS, mutate(i), budget=Budget(repairs=0))
    assert any(d.status != "verified" for d in result.decisions)
    assert all(d.final in {"TEACH_DIRECTLY", "TEACH_CONCISELY", "REVIEW_REQUIRED"}
               for d in result.decisions if d.mandatory)


@pytest.mark.parametrize("name", LABELS)
def test_inventory(name):
    pkg = package(name)
    before = pkg.model_dump_json()
    result = analyze(pkg, SETTINGS, controlled)
    assert before == pkg.model_dump_json() == result.inventory.source_json
    assert result.inventory.watermark and result.inventory.grounding == "UNAVAILABLE"
    assert [d.id for d in result.decisions] == [u.id for u in result.inventory.units if u.eligible]
    if name == "conflict":
        assert all(d.status == "conflict" for d in result.decisions)
    if name == "table":
        assert all(u.fields and u.mandatory for u in result.inventory.units)
    if name == "unfamiliar":
        assert any(e.kind == "definition" for e in result.understanding.relationships)


def test_repair():
    def provider(data, limit):
        if data["repair"]:
            assert len(data["targets"]) == 1
            return controlled(data, limit)
        return mutate(1)(data, limit)
    result = analyze(package("roles"), SETTINGS, provider)
    assert result.metrics["repairs"] == 1 and all(d.status == "verified" for d in result.decisions)


def test_partial_resume():
    cache = {}
    def fail(data, limit):
        if data["targets"][0]["id"].endswith("001/1"):
            raise TimeoutError
        return controlled(data, limit)
    opts = dict(cache=cache, budget=Budget(output_tokens=900))
    a = analyze(package("dense"), SETTINGS, fail, **opts)
    assert {d.status for d in a.decisions} == {"verified", "provider_failure"}
    b = analyze(package("dense"), SETTINGS, controlled, **opts)
    assert b.metrics["cache_hits"] and all(d.status == "verified" for d in b.decisions)


def test_approval_and_consent():
    with pytest.raises(EligibilityError):
        analyze(package("roles"), offline(), controlled)
    with pytest.raises(PermissionError):
        Provider(SETTINGS, max_requests=1, max_input=5000, max_output=500)


def test_excluded_and_oversized():
    p = package("roles")
    p.modules[0].requirements[0].eligibility.include_in_ppt = False
    p.modules[0].requirements[0].eligibility.reason = "Internal"
    result = analyze(p, SETTINGS, controlled, budget=Budget(input_tokens=1))
    assert len(result.decisions) == 1 and result.metrics["calls"] == 0
    assert "oversize" in result.decisions[0].findings


def test_constrained_keys_and_objective():
    from src.prompt_engine.training_intelligence.wire import request
    from pydantic import ValidationError
    schema, compact, expand = request(dict(targets=[dict(id="item", text="Inspect the braid.")], repair=None))
    row = dict(id="bogus", roles=["MUST_PERFORM"], disposition="TEACH_DIRECTLY", audience="unknown",
               reason="Required action", uncertain=False, concepts=["action"], skill="Demonstrate")
    with pytest.raises(ValidationError):
        schema(items=[row], links=[])
    row["id"] = compact["targets"][0]["id"]
    batch = expand(schema(items=[row], links=[]))
    assert batch.objectives[0].outcome == "Inspect the braid."
    assert batch.decisions[0].id == "item"


def test_actual_station_case():
    from tests.test_phase01 import test_all_targets_survive
    test_all_targets_survive()


def test_budget_and_malformed():
    r = analyze(package("roles"), SETTINGS, lambda *_: {}, budget=Budget(calls=1))
    assert len(r.decisions) == 2 and all(d.final == "REVIEW_REQUIRED" for d in r.decisions)
    assert r.metrics["calls"] == 1
