"""Compare the shadow prompt with the existing compiler using frozen local inputs."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import sys

from src.prompt_engine.compiler import compile_powerpoint_prompt
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan
from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.design import design_instruction
from src.prompt_engine.training_intelligence.design_contracts import InstructionalDesignPackage
from src.prompt_engine.training_intelligence.evidence_index import build
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.presentation import compile_presentation, plan_presentation
from tests.test_phase2_design import FixedSelection, fixture
from tests.test_phase2_5_semantic_and_benchmark import ENG_047_PATH, WH_082_PATH, _load
from .phase0_run import offline
from .phase1_run import read, save
from .phase21_live import documents
from .phase13b3_run import cases as archive_cases
from .phase13b4_replay import verified_inputs


def adviser(payload, _limit):
    """Scripted visual preference, used to exercise the advisory contract offline."""
    rows = []
    for key, choices in payload["blocks"].items():
        def rank(choice):
            _, slides = choice
            return (sum(s["visual"] == "text" for s in slides),
                    len(slides), max(len(s["points"]) for s in slides))
        selected = min(choices.items(), key=rank)[0]
        rows.append(dict(block_id=key, option_id=selected))
    return {"items":rows}


def examine(root):
    root.mkdir(parents=True, exist_ok=True)
    parent = root.parent.parent
    prior = parent/"phase2_1/run-01"
    manifest = read(prior/"SHA256.json")["files"]
    assert all(sha256((prior/name).read_bytes()).hexdigest()==digest for name,digest in manifest.items())
    fingerprints = verified_inputs(archive_cases())
    captures = {r["document"]:r for r in read(prior/"LIVE_INSTRUCTIONAL_BENCHMARK_RESULTS.json")["cases"]}
    comparisons, events = [], []
    packet = root/"cases"
    packet.mkdir(exist_ok=True)

    def score(name, pkg, cfg, selection, design, gold, origin):
        p = plan_presentation(pkg,cfg,selection,design,provider=adviser)
        shadow = compile_presentation(pkg,cfg,selection,design,p)
        existing = build_slide_plan(pkg,evaluate_eligibility(pkg,cfg))
        baseline = compile_powerpoint_prompt(pkg,existing,include_internal_traceability=False)
        delivered = {eid for s in p.slides for point in s.points for eid in point.evidence_ids}
        protected = {e.evidence_id for e in design.evidence_coverage if e.protected}
        refs = {e.evidence_id for e in p.evidence if e.disposition=="reference"}
        conflicts = {e.evidence_id for e in design.evidence_coverage if e.disposition=="unresolved"}
        assert delivered.isdisjoint(conflicts) and delivered.isdisjoint(refs)
        assert protected <= {e.evidence_id for e in p.evidence}
        assert all(len(s.points)<=5 for s in p.slides)
        case = packet/name
        case.mkdir(exist_ok=True)
        (case/"production_prompt.md").write_text(baseline,encoding="utf8")
        (case/"shadow_prompt.md").write_text(shadow,encoding="utf8")
        save(case/"plan.json",p.model_dump(mode="json"))
        if not comparisons:
            save(root/"PRESENTATION_PLANNING_PACKAGE.json",p.model_dump(mode="json"))
            (root/"POWERPOINT_TRAINING_PROMPT.md").write_text(shadow,encoding="utf8")
            (root/"INTERACTIVE_PROMPT_EXAMPLE.md").write_text(
                compile_presentation(pkg,cfg,selection,design,p,interactive=True),encoding="utf8")
        reqs = sum(len(s.points) for s in p.slides)
        existing_req = sum(len(s.requirements) for s in existing.module_slides)
        comparisons.append(dict(document=name,origin=origin, source_digest=design.source_digest,
            delivery=[len(gold & delivered),len(gold)] if gold is not None else None,
            protected=[len(protected),len(protected)], held=len(conflicts), references=len(refs),
            shadow_slides=len(p.slides), production_slides=existing.total_slides,
            shadow_words=len(shadow.split()), production_words=len(baseline.split()),
            shadow_requirements_per_slide=reqs/len(p.slides),
            production_requirements_per_module_slide=existing_req/max(1,len(existing.module_slides)),
            shadow_singletons=sum(len(s.points)==1 for s in p.slides),
            production_singletons=sum(len(s.requirements)==1 for s in existing.module_slides),
            shadow_points_over_soft_word_target=sum(sum(len(line.split()) for pt in s.points
                                                          for line in (*pt.lines,*pt.limits,*pt.exceptions))>135
                                                    for s in p.slides),
            shadow_peak_requirements=max(len(s.points) for s in p.slides),
            visual_families=Counter(s.visual for s in p.slides), requests=p.requests))

    for index,doc in enumerate(documents()):
        if index >= 6:
            break
        pkg,cfg,selection,labels,_ = fixture(doc)
        design = InstructionalDesignPackage.model_validate(captures[doc["document"]]["final"])
        score(doc["document"],pkg,cfg,selection,design,{k for k,v in labels.items() if v=="teach"},
              "Phase 2.1 captured live instructional package, scripted Phase 3 advice")
    holdout = Path(__file__).with_name("phase3_holdout.json")
    for doc in read(holdout):
        pkg,cfg,sel,labels,_ = fixture(doc)
        score(doc["document"],pkg,cfg,sel,design_instruction(pkg,cfg,sel),
              {k for k,v in labels.items() if v=="teach"}, "Phase 3 synthetic holdout with frozen labels")
    cfg = offline(draft=True)
    archive_checked = 0
    for name,(pkg,labels) in archive_cases().items():
        sel = Result.model_validate(read(parent/"phase1_3b_3/run-01/live"/(name+".json")))
        des = design_instruction(pkg,cfg,sel)
        phase3 = plan_presentation(pkg,cfg,sel,des)
        compile_presentation(pkg,cfg,sel,des,phase3)
        assert {e for s in phase3.slides for pt in s.points for e in pt.evidence_ids} >= {
            key for key,value in labels.items() if value=="teach"}
        archive_checked+=sum(value=="teach" for value in labels.values())
    local_held = []
    for path in (ENG_047_PATH,WH_082_PATH):
        try:
            pkg = _load(path)
            cfg = offline()
            inv = build(pkg,cfg)
            sel = analyze(pkg,cfg,FixedSelection({u.id:"reference" if u.module=="annex" else "teach"
                                                   for u in inv.units if u.eligible}),budget=Budget(repairs=0))
            des = design_instruction(pkg,cfg,sel)
            score(pkg.document_metadata.sop_id,pkg,cfg,sel,des,None,"local approved source with scripted selection")
        except (ValueError,FileNotFoundError) as exc:
            local_held.append(dict(case=path.parent.name,reason=str(exc)))
    doc = next(documents())
    pkg,cfg,sel,_,_ = fixture(doc)
    args = pkg,cfg,sel,design_instruction(pkg,cfg,sel)
    baseline = plan_presentation(*args,provider=adviser)
    outcomes=[]
    for fault in ("invalid option","missing block","foreign block","duplicate block","malformed response"):
        def with_fault(payload, limit):
            proposal=adviser(payload,limit)
            if payload["repair"]:
                return proposal
            rows=proposal["items"]
            if fault=="invalid option": rows[0]["option_id"]="bad"
            if fault=="missing block": rows.pop(0)
            if fault=="foreign block": rows.append(dict(block_id="elsewhere",option_id="O1"))
            if fault=="duplicate block": rows.append(rows[0])
            return {} if fault=="malformed response" else proposal
        result=plan_presentation(*args,provider=with_fault)
        assert compile_presentation(*args,result)==compile_presentation(*args,baseline)
        assert result.corrections
        events.extend(dict(fault=fault,**event) for event in result.corrections)
        outcomes.append(dict(fault=fault,recovered=True,unrelated_changes=0))
    files = [Path(__file__),holdout,Path(__file__).with_name("phase3_rubric.json"),
             *Path("src/prompt_engine/training_intelligence").glob("presentation*.py"),
             Path("tests/test_phase3_presentation.py")]
    fingerprints["phase3"]={f.as_posix():sha256(f.read_bytes()).hexdigest() for f in files}
    save(root/"PRESENTATION_BENCHMARK_RESULTS.json",dict(comparisons=comparisons, local_held=local_held,
        controlled=outcomes, archive_teaching=archive_checked, fingerprints=fingerprints,
        rubric=read(Path(__file__).with_name("phase3_rubric.json")), provider_http_requests=0))
    save(root/"CORRECTION_EVENT_LOG.json",dict(origin="scripted fault injection",events=events))
    print([(r["document"],r["production_slides"],r["shadow_slides"],r["delivery"]) for r in comparisons])
    print("Archive teaching",archive_checked,"controlled recovery",len(outcomes),"local holds",local_held)


if __name__ == "__main__":
    examine(Path(sys.argv[1]))
