"""Offline Phase 3.1 comparisons, scoped faults, and SDK serialization preflight."""
from collections import Counter
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import sys
from unittest.mock import patch

import httpx

from src.prompt_engine.compiler import compile_powerpoint_prompt
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan
from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget, InstructionalDesignPackage
from src.prompt_engine.training_intelligence.evidence_index import build
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.presentation import compile_presentation, plan_presentation
from src.prompt_engine.training_intelligence.presentation_provider import PresentationProvider
from tests.test_phase2_design import FixedSelection, fixture
from tests.test_phase2_5_semantic_and_benchmark import ENG_047_PATH, WH_082_PATH, _load
from .phase0_run import offline
from .phase13b3_run import cases as archive_cases
from .phase21_live import documents
from .phase1_run import read, save
from .phase3_presentation_run import adviser

BASE = Path("output/intelligent-training-engine")
HOLDOUT = Path(__file__).with_name("phase31_holdout.json")
RUBRIC = HOLDOUT.with_name("phase31_rubric.json")
CAP = DesignBudget(requests=24, estimated_input=165000, max_output=21600, repair_requests=8)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def metrics(plan, text):
    words = [sum(len(x.split()) for p in s.points for x in (*p.lines,*p.limits,*p.exceptions)) for s in plan.slides]
    sizes = [len(s.points) for s in plan.slides]
    return dict(slides=len(sizes), singleton=sum(n==1 for n in sizes), requirements_per_slide=sum(sizes)/len(sizes),
                average_words=sum(words)/len(words), max_words=max(words), dense=sum(w>135 for w in words),
                word_count=len(text.split()), visual_families=Counter(s.visual for s in plan.slides),
                titles=[s.title for s in plan.slides], duplicate_titles=len(sizes)-len({s.title for s in plan.slides}),
                coverage=[{"slide":i,"requirements":[p.requirement_id for p in s.points],
                           "rationale":s.grouping_rationale,"standalone":s.standalone_reason}
                          for i,s in enumerate(plan.slides,1)])


def mock(request):
    body=json.loads(request.content)
    assert body["model"]=="gpt-5.6-luna" and body["reasoning_effort"]=="none"
    assert "temperature" not in body and body["max_completion_tokens"]==900
    payload=json.loads(body["messages"][1]["content"])
    assert set(payload)=={"blocks","repair"}
    response=adviser(payload,900)
    return httpx.Response(200,request=request,json={"id":"mock","object":"chat.completion","created":0,
        "model":"gpt-5.6-luna","choices":[{"index":0,"finish_reason":"tool_calls","message":{"role":"assistant",
        "tool_calls":[{"id":"mock","type":"function","function":{"name":body["tools"][0]["function"]["name"],
        "arguments":json.dumps(response)}}]}}],
        "usage":{"prompt_tokens":0,"completion_tokens":0,"total_tokens":0}})


def execute(root):
    prior = BASE/"phase3/run-01"
    archives = {}
    for name in ("phase1_3b_4","phase2","phase2_1","phase3"):
        folder=BASE/name/"run-01"
        manifest=read(folder/"SHA256.json")["files"]
        assert all(digest(folder/key)==value for key,value in manifest.items())
        archives[name]=len(manifest)
    benchmark = read(prior/"PRESENTATION_BENCHMARK_RESULTS.json")
    previous = {r["document"]:r for r in benchmark["comparisons"]}
    capture = {r["document"]:r for r in read(BASE/"phase2_1/run-01/LIVE_INSTRUCTIONAL_BENCHMARK_RESULTS.json")["cases"]}
    packet = root/"PRESENTATION_REVIEW_PACKET"
    packet.mkdir(parents=True,exist_ok=True)
    save(packet/"RUBRIC.json",read(RUBRIC))
    rows, synthetic, key, events = [],[],{},[]

    def evaluate(name,pkg,cfg,sel,design,labels,available=True):
        path=root/"cases"/name
        path.mkdir(parents=True,exist_ok=True)
        args=pkg,cfg,sel,design
        old=plan_presentation(*args,version="1.0",provider=adviser)
        new=plan_presentation(*args,provider=adviser)
        old_text=compile_presentation(*args,old)
        new_text=compile_presentation(*args,new)
        deterministic=plan_presentation(*args)
        eligible=evaluate_eligibility(pkg,cfg)
        production=build_slide_plan(pkg,eligible)
        teaching={p.requirement_id for u in design.units for p in u.points}
        matching=eligible.model_copy(update={"eligible_requirements_by_module":
              {k:[r for r in group if r.req_id in teaching] for k,group in eligible.eligible_requirements_by_module.items()}})
        matching_package=pkg.model_copy(update={"annexures":[]})
        matched=build_slide_plan(matching_package,matching)
        source={e.evidence_id:e.model_dump(mode="json") for e in design.evidence_coverage}
        for n,t in (("A_PRODUCTION",compile_powerpoint_prompt(pkg,production,include_internal_traceability=False)),
                    ("A_MATCHED",compile_powerpoint_prompt(matching_package,matched,include_internal_traceability=False)),
                    ("B_PHASE_3",old_text),("C_PHASE_3_1",new_text)):
            (path/(n+".md")).write_text(t,encoding="utf8")
        save(path/"PLAN.json",new.model_dump(mode="json"))
        if available:
            assert old_text==(prior/"cases"/name/"shadow_prompt.md").read_text(encoding="utf8")
            assert len(old.slides)==previous[name]["shadow_slides"]
        assigned={e for s in new.slides for p in s.points for e in p.evidence_ids}
        protected={e.evidence_id for e in new.evidence if e.protected}
        assert protected=={e.evidence_id for e in design.evidence_coverage if e.protected}
        assert not assigned & {e.evidence_id for e in new.evidence if e.disposition!="teaching"}
        expected={k for k,v in (labels or {}).items() if v=="teach"}
        rows.append(dict(document=name, source_digest=design.source_digest, design_digest=new.instructional_digest,
              production_slides=production.total_slides, production_matched_slides=matched.total_slides,
              production_matched_singletons=sum(len(s.requirements)==1 for s in matched.module_slides),
              original=metrics(old,old_text), enhanced=metrics(new,new_text),
              deterministic=metrics(deterministic,compile_presentation(*args,deterministic)),
              teaching=[len(expected&assigned),len(expected)], protected=[len(protected),len(protected)],
              requests=new.requests))
        if labels:
            synthetic.append((name,args))
            versions = (("X",old,old_text),("Y",new,new_text)) if len(synthetic)%2 else (
                         ("X",new,new_text),("Y",old,old_text))
            folder=packet/name
            folder.mkdir(exist_ok=True)
            save(folder/"SOURCE.json",source)
            for side,plan,prompt in versions:
                (folder/(side+".md")).write_text(prompt,encoding="utf8")
                save(folder/(side+".json"),{"slides": [s.model_dump(mode="json",exclude={
                    "grouping_rationale","standalone_reason","topic","visible_words","validation"}) for s in plan.slides]})
            key[name]=next(side for side,plan,_ in versions if plan.version=="1.1")
        return old,new

    for doc in list(documents())[:6]:
        pkg,cfg,sel,labels,_=fixture(doc)
        design=InstructionalDesignPackage.model_validate(capture[doc["document"]]["final"])
        evaluate(doc["document"],pkg,cfg,sel,design,labels)
    old_fixture=read(HOLDOUT.with_name("phase3_holdout.json"))[0]
    for doc,available in ((old_fixture,True),(read(HOLDOUT),False)):
        pkg,cfg,sel,labels,_=fixture(doc)
        old,new=evaluate(doc["document"],pkg,cfg,sel,design_instruction(pkg,cfg,sel),labels,available)
    holdout=read(HOLDOUT)
    pairs={tuple(sorted(pair)) for g in holdout["required_groups"] for pair in combinations(g,2)}
    def indices(plan):
        return [tuple(int(p.requirement_id[-3:]) for p in slide.points) for slide in plan.slides]
    groups=indices(new)
    observed={tuple(sorted(pair)) for g in groups for pair in combinations(g,2)}
    avoidable={k for pair in pairs for k in pair}
    before=sum(len(g)==1 and g[0] in avoidable for g in indices(old))
    after=sum(len(g)==1 and g[0] in avoidable for g in groups)
    layouts={str(int(p.requirement_id[-3:])):s.visual for s in new.slides for p in s.points}
    holdout_result=dict(groups=groups, pair_precision=[len(pairs&observed),len(observed)],
                        pair_recall=[len(pairs&observed),len(pairs)], avoidable_singletons=[before,after],
                        isolated=[k for k in holdout["isolated"] if (k,) in groups],
                        visual_matches=[sum(layouts.get(k)==v for k,v in holdout["visuals"].items()),len(holdout["visuals"])])
    for path in (ENG_047_PATH,WH_082_PATH):
        pkg=_load(path)
        cfg=offline()
        labels={u.id:"reference" if u.module=="annex" else "teach" for u in build(pkg,cfg).units if u.eligible}
        sel=analyze(pkg,cfg,FixedSelection(labels),budget=Budget(repairs=0))
        evaluate(pkg.document_metadata.sop_id,pkg,cfg,sel,design_instruction(pkg,cfg,sel),None)

    archive_delivery=0
    cfg=offline(draft=True)
    for name,(pkg,labels) in archive_cases().items():
        sel=Result.model_validate(read(BASE/"phase1_3b_3/run-01/live"/(name+".json")))
        args=pkg,cfg,sel,design_instruction(pkg,cfg,sel)
        plan=plan_presentation(*args)
        compile_presentation(*args,plan)
        expected={k for k,v in labels.items() if v=="teach"}
        assert expected <= {e for s in plan.slides for p in s.points for e in p.evidence_ids}
        archive_delivery+=len(expected)

    track=synthetic[0][1]
    faults=[]
    for fault in ("unknown","duplicate","missing","foreign","malformed"):
        def scripted(payload,limit):
            out=adviser(payload,limit)
            if payload["repair"]:
                return out
            proposals=out["items"]
            if fault=="unknown": proposals[0]["option_id"]="invented"
            if fault=="missing": proposals.pop(0)
            if fault=="duplicate": proposals.append(proposals[0])
            if fault=="foreign": proposals.append({"block_id":"foreign","option_id":"O1"})
            return {} if fault=="malformed" else out
        original=plan_presentation(*track,provider=adviser)
        final=plan_presentation(*track,provider=scripted)
        no_repair=plan_presentation(*track,provider=scripted,budget=CAP.model_copy(update={"repair_requests":0}))
        assert compile_presentation(*track,final)==compile_presentation(*track,original)
        assert compile_presentation(*track,no_repair)
        assert final.corrections
        faults.append(dict(fault=fault, recovered=True, unrelated_changes=0, without_repair=len(no_repair.slides),
                           no_repair_same_slides=no_repair.slides==final.slides))
        events.extend(dict(fault=fault,**e) for e in final.corrections)
    sdk = offline(llm_model="gpt-5.6-luna").model_copy(update={
        "llm_api_key":"offline","llm_base_url":"https://offline.invalid/v1","llm_request_interval_seconds":0})
    meter=PresentationProvider(sdk,CAP,consent=True)
    with patch.object(meter.client.client._client,"_send_single_request",side_effect=mock):
        preflight=[plan_presentation(*args,provider=meter,budget=CAP) for _,args in synthetic]
    complete=sum(r.get("structured_complete",False) for plan in preflight for r in plan.requests)
    assert len(meter.usage)==complete and all(r["returned_model"]=="gpt-5.6-luna" for r in meter.usage)
    files=[Path(__file__),HOLDOUT,RUBRIC,Path("tests/test_phase31_presentation.py"),
           *Path("src/prompt_engine/training_intelligence").glob("*.py")]
    save(root/"SOURCE_FINGERPRINTS.json",dict(archives=archives, files={p.as_posix():digest(p) for p in files},
         dataset={r["document"]:[r["source_digest"],r["design_digest"]] for r in rows}))
    save(root/"BENCHMARK_RESULTS.json",dict(cases=rows,archive_teaching=archive_delivery,holdout=holdout_result,
          repair=faults,preflight=dict(groups=complete,pilot=2,request_caps=CAP.model_dump(),
          estimated_input=sum(r["estimated_input"] for r in meter.usage),sdk_ledger=meter.usage),paid_requests=0))
    save(root/"CORRECTION_EVENT_LOG.json",events)
    save(root/"REVIEW_UNBLINDING_KEY.json",key)
    (packet/"README.md").write_text(
        "# Blinded review\n\nScore X and Y independently using RUBRIC.json and the shared source. "
        "Record a score from 1 to 5 for each criterion, critical errors, case preference and reasons. "
        "Provide reviewer name, qualification and date. Keep the separate key closed until scores are recorded. "
        "Report any readability or source clarity degradation. No qualified scores have been submitted.\n",
        encoding="utf8")
    print([(r["document"],r["production_slides"],r["original"]["slides"],r["enhanced"]["slides"]) for r in rows])
    print("Archive",archive_delivery,"holdout",holdout_result,"mock groups",complete)


if __name__=="__main__":
    execute(Path(sys.argv[1]))
