from pathlib import Path

import pytest

from src.branding.schemas import BrandingSettings
from src.prompt_engine.training_intelligence.contracts import Budget
from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.presentation import compile_presentation, plan_presentation, validate_external_prompt
from tests.benchmarks.phase1_run import read
from tests.test_phase2_design import FixedSelection, fixture


def sample():
    doc = read(Path(__file__).parent/"benchmarks/phase21_instructional_cases.json")
    items = [[s.format(**doc["variants"][0]), label, verb] for s,label,verb in doc["families"][0]["items"]]
    pkg,cfg,selection,_,_ = fixture({"items": items})
    return pkg,cfg,selection,design_instruction(pkg,cfg,selection)


def test_prompt_fidelity_and_branding():
    args = sample()
    brand = BrandingSettings.model_validate({"identity":{"company_name":"Example QA"}})
    plan = plan_presentation(*args, branding=brand)
    prompt = compile_presentation(*args, plan, branding=brand)
    interactive = compile_presentation(*args, plan, branding=brand, interactive=True)
    assert "Example QA" in prompt and "20 cm" not in prompt and "18 cm" in prompt
    assert "NOT APPROVED / INTERNAL REVIEW" in prompt and "p. 1" in prompt
    assert "Previous, Next and Home" in interactive and "M01-REQ" not in prompt
    for text in (prompt.replace("18 cm","19 cm"), prompt + "\nWhat did you learn?\n"):
        with pytest.raises(ValueError):
            validate_external_prompt(text,*args,plan,branding=brand)


@pytest.mark.parametrize("field,value", [
    ("layout","Use a made-up process diagram"),
    ("visual","source_figure"),
    ("title","Wrong title"),
    ("points",()),
    ("continuation",(1,9)),
    ("citations",()),
])
def test_reject_plan_mutations(field,value):
    args = sample()
    plan = plan_presentation(*args)
    tampered = plan.model_copy(update={"slides":(plan.slides[0].model_copy(update={field:value}),*plan.slides[1:])})
    with pytest.raises(ValueError):
        compile_presentation(*args,tampered)


@pytest.mark.parametrize("failure", ["unknown", "duplicate", "missing", "foreign", "malformed"])
def test_scoped_candidate_recovery(failure):
    args = sample()
    baseline = plan_presentation(*args)
    def provider(payload, _):
        rows = [dict(block_id=k,option_id=next(iter(v))) for k,v in payload["blocks"].items()]
        if not payload["repair"]:
            if failure=="unknown":
                rows[0]["option_id"]="invented"
            elif failure=="duplicate":
                rows.append(rows[0])
            elif failure=="missing":
                rows.pop(0)
            elif failure=="foreign":
                rows.append(dict(block_id="other",option_id="O1"))
            else:
                return {}
        return {"items":rows}
    result = plan_presentation(*args, provider=provider)
    assert result.slides == baseline.slides
    assert result.corrections and all(r["revalidated"] for r in result.corrections)
    assert compile_presentation(*args,result) == compile_presentation(*args,baseline)


def test_long_elastic_and_budget():
    pkg,cfg,_,_ = sample()
    for i,r in enumerate(pkg.modules[0].requirements):
        r.statement = f"Inspect fixture {i+1} before starting movement."
        r.group_label = "Fixture preparation"
        r.source.section = "3"
    labels = {r.req_id+"/1":"teach" for r in pkg.modules[0].requirements}
    selected = analyze(pkg,cfg,FixedSelection(labels),budget=Budget(repairs=0))
    args = pkg,cfg,selected,design_instruction(pkg,cfg,selected)
    result = plan_presentation(*args, provider=lambda *_: pytest.fail("budget exceeded"), budget=DesignBudget(requests=0))
    assert [len(s.points) for s in result.slides] == [5,3]
    assert [s.continuation for s in result.slides] == [(1,2),(2,2)]
    assert len({p.requirement_id for s in result.slides for p in s.points}) == 8
    assert "Part 2 of 2" in compile_presentation(*args,result)
