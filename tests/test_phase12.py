import pytest
from pydantic import ValidationError
from tests.benchmarks.phase12_cases import FROZEN, NAMES, package, expected
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase1_control import controlled, mutate
from src.prompt_engine.training_intelligence.orchestrator import analyze, Budget
from src.prompt_engine.training_intelligence.wire import request


def run(name, provider=controlled, **options):
    return analyze(package(name),offline(draft=True),provider,**options)


@pytest.mark.parametrize("name",NAMES)
def test_accounting(name):
    r = run(name)
    assert len(r.decisions)==8 and len({d.id for d in r.decisions})==8
    assert all(expected(name,d.parent) for d in r.decisions)
    assert all(d.final.startswith("TEACH") or d.final=="REVIEW_REQUIRED" for d in r.decisions if d.mandatory)


def test_wire():
    schema,data,expand = request(dict(targets=[dict(id="item",text="A map for comparison.")],
                                      phase="combined",repair=None))
    row = dict(id="E1",flags="NNNYNN",basis="for comparison",role="REFERENCE_INFORMATION",
               disposition="SUPPORTING_REFERENCE",reason="REFERENCE_LOOKUP")
    assert expand(schema(items=[row])).decisions[0].relevance.consultation=="Y"
    for change in [dict(id="E3"),dict(flags="YES"),dict(reason="Other"),dict(basis="")]:
        with pytest.raises(ValidationError):
            schema(items=[dict(row,**change)])


def test_repair_scope():
    def malicious(data,n):
        if not data["repair"]:
            return mutate(0)(data,n)
        b=controlled(data,n)
        assert len(b["decisions"])==1
        b["decisions"].append(dict(b["decisions"][0],id="M01-REQ-002/1",disposition="REVIEW_REQUIRED",audience="unrelated"))
        return b
    a,b=run("roles",malicious).decisions
    assert a.final=="REVIEW_REQUIRED" and a.reconciled is None
    assert not b.annotations and b.status=="verified"
    assert b.reconciled==b.proposed and b.final=="TEACH_DIRECTLY"


def test_repair_failure():
    def provider(data,n):
        return mutate(1)(data,n) if data["repair"] else mutate(0)(data,n)
    r=run("roles",provider)
    assert r.decisions[0].final=="REVIEW_REQUIRED"
    assert r.metrics["transactions"][0]["accepted"]==[r.decisions[1].id]
    assert not r.metrics["transactions"][1]["accepted"]


def test_distant():
    seen=[]
    def capture(data,n):
        seen.append(data)
        return controlled(data,n)
    cache={}
    opts=dict(cache=cache,budget=Budget(output_tokens=360))
    run("d0",capture,**opts)
    assert any("Pitch means" in str(p["context"]) for p in seen if "Record the pitch" in str(p["targets"]))
    assert any("Exception to" in str(p["context"]) for p in seen if "Lock the carriage" in str(p["targets"]))
    assert run("d0",capture,**opts).metrics["calls"]==0
    pkg=package("d0")
    pkg.modules[0].requirements[0].statement="Pitch means a different spacing."
    assert analyze(pkg,offline(draft=True),capture,**opts).metrics["calls"]


def test_contested():
    assert run("scope").inventory.units[1].protection=="contested"
    assert run("d2").inventory.units[2].protection=="contested"
    assert run("d3").inventory.units[4].mandatory


def test_consultation():
    def response(data,n):
        b=controlled(data,n)
        d=b["decisions"][1]
        d.update(relevance=dict(operational="N",learning="N",dependency="N",consultation="Y",
                                administrative="N",uncertain="N",basis="further reading"))
        if not data["repair"]:
            d.update(disposition="EXCLUDE_NON_INSTRUCTIONAL",roles=["NON_INSTRUCTIONAL"])
        return b
    r=run("operation",response,budget=Budget(repairs=0))
    assert "consultation_required" in r.decisions[1].findings
    assert r.decisions[1].final=="REVIEW_REQUIRED"


def test_partial_schema_and_foreign_keys():
    import json
    from src.prompt_engine.training_intelligence.wire import recover_items
    schema,_,expand=request(dict(targets=[dict(id=str(i),text="Source") for i in range(2)],
                                 phase="combined",repair=None))
    good=dict(id="E1",flags="YNNNNN",basis="Source",role="MUST_PERFORM",
              disposition="TEACH_DIRECTLY",reason="EXPLICIT_OPERATIONAL_DUTY")
    def try_second(**kw):
        return recover_items(schema,expand,json.dumps(dict(items=[good,dict(good,**kw)])),{})
    assert len(try_second(id="E2",role="other").decisions)==1
    assert try_second(id="E3") is None
    assert try_second(id="E1",role="other") is None
    assert recover_items(schema,expand,"{",{}) is None


def test_basis_delimiters():
    def submit(basis):
        def provider(data,n):
            b=controlled(data,n)
            b["decisions"][0].update(reason="EXPLICIT_OPERATIONAL_DUTY",
                relevance=dict(operational="Y",learning="N",dependency="N",consultation="N",
                               administrative="N",uncertain="N",basis=basis))
            return b
        return run("roles",provider,budget=Budget(repairs=0)).decisions[0]
    valid=submit('"The pilot must verify the bearing."')
    assert valid.final=="TEACH_DIRECTLY"
    assert valid.proposed.relevance.basis.startswith('"')
    assert valid.reconciled.relevance.basis=="The pilot must verify the bearing."
    assert submit('"The pilot must replace the bearing."').final=="REVIEW_REQUIRED"

def test_disputed_removal():
    def provider(data,n):
        b=controlled(data,n)
        t=data["targets"][-1]
        d=b["decisions"][-1]
        d.update(reason="REFERENCE_LOOKUP",relevance=dict(operational="N",learning="N",dependency="N",
                 consultation="N",administrative="Y",uncertain="N",basis=t["text"]))
        if data["repair"]:
            d.update(roles=["NON_INSTRUCTIONAL"],disposition="EXCLUDE_NON_INSTRUCTIONAL",
                     reason="ADMINISTRATIVE_INFORMATION")
        return b
    r=run("operation",provider)
    assert r.decisions[0].final=="TEACH_DIRECTLY"
    assert r.decisions[1].final=="REVIEW_REQUIRED"
    assert "disputed_removal_same_basis" in r.decisions[1].findings

