from pathlib import Path

import pytest

from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.presentation import compile_presentation, plan_presentation, validate_external_prompt
from tests.benchmarks.phase1_run import read
from tests.test_phase2_design import FixedSelection, fixture
from tests.test_phase3_presentation import sample


HOLDOUT=Path(__file__).parent/"benchmarks/phase32_holdout.json"


def holdout():
    doc=read(HOLDOUT)
    pkg,cfg,_,_,_=fixture({"items":doc["items"][:8]})
    reqs=pkg.modules[0].requirements
    for i,(wording,_,_) in enumerate(doc["items"][8:],9):
        req=reqs[0].model_copy(deep=True)
        req.req_id=f"M01-REQ-{i:03}"
        req.statement=wording
        req.group_label=f"Section {i}"
        req.source.section=str(i)
        reqs.append(req)
    labels={r.req_id+"/1":label for r,(_,label,_) in zip(reqs,doc["items"],strict=True)}
    sel=analyze(pkg,cfg,FixedSelection(labels),budget=Budget(repairs=0))
    return (pkg,cfg,sel,design_instruction(pkg,cfg,sel)), labels


def choose_first(payload,_):
    return {"items":[dict(block_id=k,option_id=next(iter(v))) for k,v in payload["blocks"].items()]}


def test_whole_lesson_before_chunk_planning():
    args,labels=holdout()
    seen=[]
    def provider(payload,limit):
        seen.append(payload)
        return choose_first(payload,limit)
    plan=plan_presentation(*args,version="1.2",provider=provider,budget=DesignBudget(items_per_call=2))
    assert list(seen[0]["blocks"])==["LESSON"] and seen[0]["lesson"]["phase"]=="global_blueprint"
    assert len(seen)>3 and all(p["lesson"]["teaching_count"]==12 for p in seen)
    assert all(p["lesson"]["blueprint"]==plan.blueprint.option_id for p in seen[1:])
    assert sum(len(m) for m in plan.blueprint.membership)==12
    assert {e for s in plan.slides for t in s.points for e in t.evidence_ids}=={k for k,v in labels.items() if v=="teach"}
    assert [len(s.points) for s in plan.slides if any(p.requirement_id.endswith(("005","012")) for p in s.points)]==[1,1]
    for a,b in ((1,2),(2,3),(6,7),(8,9)):
        assert any({f"M01-REQ-{a:03}",f"M01-REQ-{b:03}"}<=set(g) for g in plan.blueprint.membership)
    prompt=compile_presentation(*args,plan)
    assert "12 mm" in prompt and "While loading the tray" in prompt and "Open the staging gate" not in prompt
    assert "**Purpose**" not in prompt and "M01-REQ" not in prompt
    with pytest.raises(ValueError):
        validate_external_prompt(prompt.replace("12 mm","18 mm"),*args,plan)


@pytest.mark.parametrize("fault",["foreign_blueprint","missing_blueprint","bad_layout","invalid_layout","duplicate_layout"])
def test_global_and_local_correction(fault):
    args=sample()
    expected=plan_presentation(*args,version="1.2")
    def provider(payload,limit):
        response=choose_first(payload,limit)
        if payload["repair"]:
            assert len(payload["blocks"])==1
            return response
        phase=payload["lesson"]["phase"]
        rows=response["items"]
        if phase=="global_blueprint":
            if fault=="foreign_blueprint": rows[0]["block_id"]="foreign"
            if fault=="missing_blueprint": rows.clear()
        else:
            if fault=="bad_layout": rows[0]["option_id"]="invalid"
            if fault=="invalid_layout": rows[0]["visual"]="invented"
            if fault=="duplicate_layout": rows.append(rows[0])
        return response
    # One layout per call gives an independently accepted scope to protect.
    plan=plan_presentation(*args,version="1.2",provider=provider,budget=DesignBudget(items_per_call=1))
    assert plan.slides==expected.slides and plan.blueprint==expected.blueprint
    assert plan.corrections and all(e["revalidated"] for e in plan.corrections)
    assert compile_presentation(*args,plan)==compile_presentation(*args,expected)


def test_candidate_change_or_budget_cannot_drop_members():
    args=sample()
    plan=plan_presentation(*args,version="1.2",provider=lambda *_: pytest.fail("budget exhausted"),
                           budget=DesignBudget(requests=0))
    assert compile_presentation(*args,plan)
    invalid=plan.model_copy(update={"blueprint":plan.blueprint.model_copy(update={"membership":()})})
    with pytest.raises(ValueError,match="blueprint"):
        compile_presentation(*args,invalid)
