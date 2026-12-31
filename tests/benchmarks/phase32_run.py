"""Reproduce the four-way comparison and exercise the whole-lesson SDK offline."""
from collections import Counter
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import sys
from unittest.mock import patch

import httpx

from src.first_stage.source_obligations import QUANTITY_RE
from src.prompt_engine.compiler import compile_powerpoint_prompt
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan
from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget, InstructionalDesignPackage
from src.prompt_engine.training_intelligence.evidence_index import build
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.presentation import compile_presentation, plan_presentation, _literal
from src.prompt_engine.training_intelligence.presentation_provider import PresentationProvider
from tests.test_phase2_design import FixedSelection, fixture
from tests.test_phase2_5_semantic_and_benchmark import ENG_047_PATH, WH_082_PATH, _load
from tests.test_phase32_presentation import HOLDOUT, choose_first, holdout
from .phase0_run import offline
from .phase1_run import read, save
from .phase13b3_run import cases as archive_cases
from .phase21_live import documents
from .phase3_presentation_run import adviser
from .phase31_run import metrics

BASE=Path("output/intelligent-training-engine")
ADJ=HOLDOUT.with_name("phase32_adjudication.json")
CAP=DesignBudget(requests=52,estimated_input=350000,max_output=46800,repair_requests=12,items_per_call=4)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def http_mock(request):
    body=json.loads(request.content)
    assert body["model"]=="gpt-5.6-luna" and body["reasoning_effort"]=="none"
    assert "temperature" not in body and body["max_completion_tokens"]==900
    payload=json.loads(body["messages"][1]["content"])
    assert set(payload)=={"lesson","blocks","repair"}
    response=choose_first(payload,900)
    return httpx.Response(200,request=request,json={"id":"mock","object":"chat.completion","created":0,
        "model":"gpt-5.6-luna","choices":[{"index":0,"finish_reason":"tool_calls","message":{"role":"assistant",
        "tool_calls":[{"id":"mock","type":"function","function":{"name":body["tools"][0]["function"]["name"],
        "arguments":json.dumps(response)}}]}}],
        "usage":{"prompt_tokens":0,"completion_tokens":0,"total_tokens":0}})


def slide_groups(plan):
    return [tuple(int(p.requirement_id.rsplit("-",1)[1]) for p in s.points) for s in plan.slides]


def pair_set(groups):
    return {tuple(sorted(pair)) for group in groups for pair in combinations(group,2)}


def execute(root):
    root.mkdir(parents=True,exist_ok=True)
    baseline=BASE/"phase3_1/run-01"
    history={}
    for phase in ("phase1_3b_4","phase2","phase2_1","phase3","phase3_1"):
        folder=BASE/phase/"run-01"
        files=read(folder/"SHA256.json")["files"]
        assert all(digest(folder/name)==h for name,h in files.items())
        history[phase]=len(files)
    prior={r["document"]:r for r in read(baseline/"BENCHMARK_RESULTS.json")["cases"]}
    live={r["document"]:r for r in read(BASE/"phase2_1/run-01/LIVE_INSTRUCTIONAL_BENCHMARK_RESULTS.json")["cases"]}
    adj=read(ADJ)
    rows,traces,events,synthetic=[],[],[],[]
    review=root/"PRESENTATION_REVIEW_PACKET"
    review.mkdir(exist_ok=True)
    save(review/"RUBRIC.json",adj["rubric"])
    key={}

    def evaluate(name, args, labels):
        pkg,cfg,sel,design=args
        target=root/"cases"/name
        target.mkdir(parents=True,exist_ok=True)
        older=plan_presentation(*args,version="1.0",provider=adviser)
        previous=plan_presentation(*args,version="1.1",provider=adviser)
        result=plan_presentation(*args,version="1.2",provider=choose_first,budget=CAP)
        deterministic=plan_presentation(*args,version="1.2")
        assert deterministic.slides==result.slides
        old_text=compile_presentation(*args,older)
        prev_text=compile_presentation(*args,previous)
        prompt=compile_presentation(*args,result)
        save(target/"PLAN.json",result.model_dump(mode="json"))
        if name in prior:
            expected=baseline/"cases"/name
            assert prev_text==(expected/"C_PHASE_3_1.md").read_text(encoding="utf8")
            assert old_text==(expected/"B_PHASE_3.md").read_text(encoding="utf8")
        eligible=evaluate_eligibility(pkg,cfg)
        production=build_slide_plan(pkg,eligible)
        teaching={p.requirement_id for u in design.units for p in u.points}
        matching=eligible.model_copy(update={"eligible_requirements_by_module":
            {k:[r for r in rs if r.req_id in teaching] for k,rs in eligible.eligible_requirements_by_module.items()}})
        matched_package=pkg.model_copy(update={"annexures":[]})
        matched=build_slide_plan(matched_package,matching)
        prod_text=compile_powerpoint_prompt(pkg,production,include_internal_traceability=False)
        matched_text=compile_powerpoint_prompt(matched_package,matched,include_internal_traceability=False)
        for filename,value in (("A_PRODUCTION",prod_text),("A_MATCHED",matched_text),
                               ("B_PHASE_3",old_text),("C_PHASE_3_1",prev_text),("D_PHASE_3_2",prompt)):
            (target/(filename+".md")).write_text(value,encoding="utf8")
        delivered={e for s in result.slides for p in s.points for e in p.evidence_ids}
        expected={k for k,v in (labels or {}).items() if v=="teach"}
        assert expected <= delivered
        assert delivered=={e.evidence_id for e in design.evidence_coverage if e.disposition=="teaching"}
        assert all(_literal(line) in prompt for s in result.slides for p in s.points for line in (*p.lines,*p.limits,*p.exceptions))
        numeric=sum(bool(p.limits) or any(QUANTITY_RE.search(line) for line in p.lines)
                    for s in result.slides for p in s.points)
        warnings=sum(e.protected for e in result.evidence)
        gs0,gs1=slide_groups(previous),slide_groups(result)
        facts=read(HOLDOUT) if name=="rack-verification" else {}
        pairs={tuple(sorted(x)) for x in facts.get("required_pairs",adj["required_pairs"].get(name,[]))}
        allowed=pairs|{tuple(sorted(x)) for x in facts.get("allowed_extra_pairs",adj["allowed_extra_pairs"].get(name,[]))}
        got=pair_set(gs1)
        avoid={k for pair in pairs for k in pair}
        strict_solo=facts.get("isolated",adj["isolated"].get(name,[]))
        detail=None
        if pairs:
            detail=dict(precision=[len(got&allowed),len(got)],recall=[len(got&pairs),len(pairs)],
                        avoidable_singletons=[sum(len(g)==1 and g[0] in avoid for g in gs) for gs in (gs0,gs1)],
                        standalone=[sum((n,) in gs1 for n in strict_solo),len(strict_solo)],
                        explicitly_forbidden=len(got & {tuple(sorted(x)) for x in facts.get("forbidden_pairs",[])}),
                        additional_unadjudicated=sorted(got-allowed))
        witnessed={frozenset(int(k.rsplit("-",1)[1]) for k in (a.left,a.right)):a.witness
                   for a in result.knowledge.affinity}
        trace=[]
        for pair in sorted(pairs|allowed|got|pair_set(gs0)):
            witness=witnessed.get(frozenset(pair))
            trace.append(dict(pair=pair, prior=pair in pair_set(gs0), source_witness=witness,
                adjudication="required" if pair in pairs else "allowed" if pair in allowed else "unadjudicated",
                final="accepted" if pair in got else "not_selected" if witness else "no_direct_witness",
                proposal=result.requests[0].get("proposal"),compiled=pair in got))
        traces.append(dict(document=name, opportunities=trace, accepted_plan=result.blueprint.model_dump(mode="json")))
        rows.append(dict(document=name, source_digest=design.source_digest, design_digest=result.instructional_digest,
            production=production.total_slides, matched_production=matched.total_slides,
            phase3=metrics(older,old_text), phase31=metrics(previous,prev_text), phase32=metrics(result,prompt),
            protected=[warnings,warnings],teaching=[len(expected&delivered),len(expected)],numeric=numeric,
            groupings=detail, requests=result.requests, no_repair_identical=result.slides==deterministic.slides,
            redundant_purpose=[prev_text.count("**Purpose**"),prompt.count("**Purpose**")]))
        if labels is not None:
            synthetic.append((name,args))
        out=review/name
        out.mkdir(exist_ok=True)
        variants=[("production",prod_text),("phase31",prev_text),("phase32",prompt)]
        shift=len(rows)%len(variants)
        labels_to_version={}
        for mark,(mode,value) in zip("XYZ",variants[shift:]+variants[:shift],strict=True):
            (out/(mark+".md")).write_text(value,encoding="utf8")
            labels_to_version[mark]=mode
        key[name]=labels_to_version
        save(out/"SOURCE.json",[e.model_dump(mode="json") for e in design.evidence_coverage])

    for doc in list(documents())[:6]:
        pkg,cfg,sel,labels,_=fixture(doc)
        args=pkg,cfg,sel,InstructionalDesignPackage.model_validate(live[doc["document"]]["final"])
        evaluate(doc["document"],args,labels)
    for doc in (read(HOLDOUT.with_name("phase3_holdout.json"))[0],read(HOLDOUT.with_name("phase31_holdout.json"))):
        pkg,cfg,sel,labels,_=fixture(doc)
        evaluate(doc["document"],(pkg,cfg,sel,design_instruction(pkg,cfg,sel)),labels)
    args,labels=holdout()
    evaluate(read(HOLDOUT)["document"],args,labels)
    for path in (ENG_047_PATH,WH_082_PATH):
        pkg=_load(path)
        cfg=offline()
        labels={u.id:"reference" if u.module=="annex" else "teach" for u in build(pkg,cfg).units if u.eligible}
        sel=analyze(pkg,cfg,FixedSelection(labels),budget=Budget(repairs=0))
        evaluate(pkg.document_metadata.sop_id,(pkg,cfg,sel,design_instruction(pkg,cfg,sel)),None)
    archive=0
    for name,(pkg,labels) in archive_cases().items():
        cfg=offline(draft=True)
        sel=Result.model_validate(read(BASE/"phase1_3b_3/run-01/live"/(name+".json")))
        args=pkg,cfg,sel,design_instruction(pkg,cfg,sel)
        plan=plan_presentation(*args,version="1.2")
        compile_presentation(*args,plan)
        expected={k for k,v in labels.items() if v=="teach"}
        assert expected <= {e for s in plan.slides for pt in s.points for e in pt.evidence_ids}
        archive+=len(expected)

    args=synthetic[0][1]
    reference=plan_presentation(*args,version="1.2")
    for fault in ("unknown_blueprint","missing_blueprint","invalid_visual","duplicate_slide","foreign_slide"):
        def faulty(payload,limit):
            choice=choose_first(payload,limit)
            if payload["repair"]:
                return choice
            rows=choice["items"]
            if payload["lesson"]["phase"]=="global_blueprint":
                if fault=="unknown_blueprint": rows[0]["option_id"]="unknown"
                if fault=="missing_blueprint": rows.clear()
            else:
                if fault=="invalid_visual": rows[0]["option_id"]="invented"
                if fault=="duplicate_slide": rows.append(rows[0])
                if fault=="foreign_slide": rows[0]["block_id"]="foreign"
            return choice
        repaired=plan_presentation(*args,version="1.2",provider=faulty,budget=CAP)
        fallback=plan_presentation(*args,version="1.2",provider=faulty,budget=CAP.model_copy(update={"repair_requests":0}))
        assert repaired.corrections and repaired.slides==fallback.slides==reference.slides
        assert compile_presentation(*args,repaired)==compile_presentation(*args,fallback)
        events.append(dict(fault=fault,recovered=True,harmful_unrelated=0,attempts=repaired.requests,
                           corrections=repaired.corrections,without_repair=fallback.corrections))
    sdk=offline(llm_model="gpt-5.6-luna").model_copy(update={
        "llm_api_key":"offline","llm_base_url":"https://offline.invalid/v1","llm_request_interval_seconds":0})
    meter=PresentationProvider(sdk,CAP,consent=True)
    sdk_runs=[]
    with patch.object(meter.client.client._client,"_send_single_request",side_effect=http_mock):
        for name,args in synthetic:
            plan=plan_presentation(*args,version="1.2",provider=meter,budget=CAP)
            assert plan.requests and all(r.get("structured_complete") for r in plan.requests)
            sdk_runs.append(dict(document=name,initial=len(plan.requests),coverage=len(plan.knowledge.members)))
    assert len(meter.usage)==sum(r["initial"] for r in sdk_runs)
    files=[Path(__file__),HOLDOUT,ADJ,Path("tests/test_phase32_presentation.py"),
           *Path("src/prompt_engine/training_intelligence").glob("*.py")]
    save(root/"SOURCE_FINGERPRINTS.json",dict(archives=history,files={p.as_posix():digest(p) for p in files},
        data={r["document"]:[r["source_digest"],r["design_digest"]] for r in rows}))
    save(root/"BENCHMARK_RESULTS.json",dict(cases=rows,archived_teaching=archive,repairs=len(events),
        preflight=dict(initial=len(meter.usage),pilot=2,caps=CAP.model_dump(),cases=sdk_runs,
                       estimated_input=sum(r["estimated_input"] for r in meter.usage),ledger=meter.usage),paid=0))
    save(root/"BLIND_HOLDOUT_RESULTS.json",next(r for r in rows if r["document"]=="rack-verification"))
    save(root/"GROUPING_DECISION_TRACE.json",traces)
    save(root/"CORRECTION_EVENT_LOG.json",events)
    save(root/"REVIEW_UNBLINDING_KEY.json",key)
    save(review/"SCORECARD_TEMPLATE.json",{
        "reviewer_name":None,"qualifications":None,"review_date":None,"cases":{
            name:{
                "scores":{mark:{criterion:None for criterion in adj["rubric"]["criteria"]} for mark in "XYZ"},
                "critical_findings":[],"preferred_variant":None,"grouping_and_organization_findings":None,
                "readability_and_clarity_findings":None,
            } for name in key
        },
    })
    (review/"README.md").write_text(
        "# Blinded review\n\nCompare X, Y and Z against SOURCE.json. Copy SCORECARD_TEMPLATE.json and score "
        "each variant using RUBRIC.json. Cite source sections and pages in critical findings. "
        "Record your qualifications and explain grouping, organization, readability and clarity judgments. "
        "Keep the separate key closed until scores are recorded. Keep the two local SOP cases offline. "
        "No qualified scores have been received.\n",encoding="utf8")
    print([(r["document"],r["production"],r["phase3"]["slides"],r["phase31"]["slides"],r["phase32"]["slides"]) for r in rows])
    print("Holdout",next(r["groupings"] for r in rows if r["document"]=="rack-verification"),
          "archived",archive,"SDK",len(meter.usage),"recovery",len(events))


if __name__=="__main__":
    execute(Path(sys.argv[1]))
