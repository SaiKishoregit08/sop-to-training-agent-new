from tests.benchmarks.phase11_cases import source
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase1_control import controlled, mutate
from src.prompt_engine.training_intelligence.orchestrator import analyze, Budget


def run(name, provider=controlled, **kwargs):
    return analyze(source(name), offline(draft=True), provider, **kwargs)


def test_row_and_relationship():
    for i, name in [(4, "holdout"), (11, "definition")]:
        r = run(name, mutate(i))
        assert r.decisions[0].findings
        assert all(d.final.startswith("TEACH") for d in r.decisions if d.mandatory)
        assert r.understanding.audience == ("unknown",)


def test_repair_preserves_initial():
    r = run("roles", lambda p, n: (controlled if p["repair"] else mutate(1))(p, n))
    assert r.decisions[0].proposed.disposition.startswith("EXCLUDE")
    assert r.decisions[0].final.startswith("TEACH")
    assert len(r.metrics["requests"][-1]["ids"]) == 1


def test_context():
    cache = {}
    opts = dict(strategy="sequential", cache=cache, budget=Budget(output_tokens=720))
    a = run("d0", **opts)
    assert {"definition", "exception"} <= {e.kind for e in a.understanding.relationships}
    assert run("d0", **opts).metrics["calls"] == 0
    assert run("d0", cache=cache).metrics["calls"]


def test_http_boundary():
    import httpx
    import pytest
    from src.prompt_engine.training_intelligence.agents import Provider
    p = Provider(offline().model_copy(update={"llm_api_key": "stub"}),
                 consent=True, max_requests=1, max_input=1000, max_output=100)
    p.phase = "combined"
    req = httpx.Request("POST", "https://example.invalid", json={"max_tokens": 100})
    p.preflight(req)
    with pytest.raises(PermissionError):
        p.preflight(req)
    assert len(p.usage) == 1 and p.usage[0]["unknown_usage"]


def test_essential_and_optional():
    def select(data, limit):
        b = controlled(data, limit)
        for d in b["decisions"]:
            d.update(disposition="EXCLUDE_NON_INSTRUCTIONAL", roles=["NON_INSTRUCTIONAL"],
                     reason="ADMINISTRATIVE_INFORMATION")
        return b
    r = run("d1", select)
    assert r.decisions[0].final == "EXCLUDE_NON_INSTRUCTIONAL"
    assert r.decisions[1].final == "REVIEW_REQUIRED"
    assert run("scope", select).decisions[0].final == "REVIEW_REQUIRED"
    assert run("administration", select).decisions[1].final == "EXCLUDE_NON_INSTRUCTIONAL"


def test_cache_identity_and_recovery():
    cache = {}
    opts = dict(cache=cache, budget=Budget(output_tokens=720, repairs=0))
    def fail(data, limit):
        if "001/" in data["targets"][0]["id"]:
            raise TimeoutError
        return controlled(data, limit)
    assert run("d0", fail, **opts).metrics["missing"]
    b = run("d0", **opts)
    assert b.metrics["cache_hits"] == 1 and not b.metrics["missing"]
    assert run("d1", **opts).metrics["cache_hits"] == 0
    assert analyze(source("d0"), offline(draft=True, llm_model="other"), controlled, **opts).metrics["calls"]


def test_missing_initial_not_replaced():
    r = run("roles", lambda p,n: (controlled if p["repair"] else mutate(0))(p,n))
    assert r.decisions[0].proposed is None
    assert r.decisions[0].reconciled is not None
    assert r.metrics["missing"] == 0


def test_live_cli_offline_transport(tmp_path, monkeypatch):
    import sys
    from tests.benchmarks import phase11_review as review

    class Local:
        def __init__(self, *args, **kwargs):
            assert kwargs["consent"]
        def __call__(self, data, limit):
            return controlled(data, limit)

    monkeypatch.setattr(review, "Provider", Local)
    monkeypatch.setattr(sys,"argv",["phase11_review",str(tmp_path/"local"),"--samples","--both",
                                   "--live","--consent","--limits","72","400000","108000"])
    review.cli()
    assert len(list((tmp_path/"local").glob("*.json"))) == 4


def test_order_and_conflicting_actor():
    from src.prompt_engine.training_intelligence.evidence_index import build
    from src.prompt_engine.training_intelligence.reconciliation import dependencies
    units = {u.id:u for u in build(source("d0"),offline(draft=True)).units}
    assert dependencies(units) == dependencies(dict(reversed(list(units.items()))))
    r = run("roles", mutate(4))
    assert r.decisions[0].reconciled.audience == "unknown"
    assert r.decisions[0].proposed.audience != "unknown"
    assert r.decisions[0].final == "TEACH_DIRECTLY"

