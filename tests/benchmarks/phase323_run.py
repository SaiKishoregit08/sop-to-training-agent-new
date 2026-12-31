"""Replay captured Phase 3.2.2 decisions and verify title-only prompt changes offline."""
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re
import sys

from src.prompt_engine.training_intelligence.presentation import (
    PresentationPlan, compile_presentation, plan_presentation, validate_external_prompt,
)
from src.prompt_engine.training_intelligence.presentation_titles import correct_slide_titles, title_counts
from src.prompt_engine.training_intelligence.presentation_wire import BoundRequest
from tests.test_phase323_titles import FIXTURE, title_fixture
from .phase321_run import BASE, Result, archive_cases, design_instruction, local_cases, offline, read, save
from .phase322_run import budget_for, cases_and_labels, fingerprint


PRIOR = BASE / "phase3_2_2/run-01"
LEGACY = BASE / "phase3_2_1/run-01"


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def without_titles(prompt):
    return re.sub(r"(?m)^(### Slide \d+ — ).*$", r"\1", prompt)


def corrected_case(root, name, args, original, before):
    outcome = correct_slide_titles(original)
    after = compile_presentation(*args,original,title_plan=outcome.plan)
    validate_external_prompt(before,*args,original)
    validate_external_prompt(after,*args,original,title_plan=outcome.plan)
    assert without_titles(after)==without_titles(before)
    assert outcome.before_digest==outcome.after_digest
    folder = root/"cases"/name
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"PHASE_3_2_2.md").write_text(before,encoding="utf-8")
    (folder/"PHASE_3_2_3.md").write_text(after,encoding="utf-8")
    save(folder/"TITLE_CORRECTED_PLAN.json",outcome.plan.model_dump(mode="json"))
    events = [dict(document=name,**event) for event in outcome.events]
    metrics = dict(document=name,before=title_counts(original),after=title_counts(outcome.plan),
                   corrected=sum(a.title!=b.title for a,b in zip(original.slides,outcome.plan.slides,strict=True)),
                   prior_prompt_words=len(before.split()),final_prompt_words=len(after.split()),
                   protected_before=outcome.before_digest,protected_after=outcome.after_digest,
                   actual_prompt_diff_titles_only=True,adviser_requests=outcome.adviser_requests)
    return metrics,events,after


def review_packet(root, entries):
    """Keep the frozen rubric intact and permute the two variants per case."""
    packet = root/"PRESENTATION_REVIEW_PACKET"
    packet.mkdir(exist_ok=True)
    rubric = (PRIOR/"PRESENTATION_REVIEW_PACKET"/"RUBRIC.json").read_bytes()
    (packet/"RUBRIC.json").write_bytes(rubric)
    key, cards = {}, {}
    criteria = json.loads(rubric)["criteria"]
    for name,args,before,after in entries:
        dest = packet/name
        dest.mkdir(exist_ok=True)
        choices = {"phase322":before,"phase323":after}
        shuffled = sorted(choices,key=lambda variant:sha256(f"navigation/{name}/{variant}".encode()).digest())
        key[name] = dict(zip("XY",shuffled,strict=True))
        cards[name] = {mark: dict(scores=dict.fromkeys(criteria),critical_findings=[]) for mark in "XY"}
        for mark,variant in key[name].items():
            (dest/f"{mark}.md").write_text(choices[variant],encoding="utf-8")
        save(dest/"SOURCE.json",[item.model_dump(mode="json") for item in args[3].evidence_coverage])
    save(root/"REVIEW_UNBLINDING_KEY.json",key)
    save(packet/"SCORECARD_TEMPLATE.json",dict(reviewer_name=None,qualifications=None,date=None,cases=cards,
                                             preferred_variants={},navigation_observations={}))
    (packet/"README.md").write_text(
        "# Blinded presentation review\n\nEvaluate both full prompts against the unchanged rubric and "
        "SOURCE.json. Record the original rubric scores, reviewer qualifications and critical findings. "
        "In the open observations, assess whether titles distinguish adjacent teaching topics without overstating "
        "conditions or roles. Keep the separate comparison key closed until scoring is complete. Local SOPs stay offline.\n",
        encoding="utf-8")


def execute(root):
    manifest = read(PRIOR/"SHA256.json")["files"]
    assert all(sha(PRIOR/name)==expected for name,expected in manifest.items())
    plan = read(PRIOR/"FROZEN_LIVE_PLAN.json")
    for path,digest in plan["source"].items():
        if path.endswith(("presentation_provider.py","presentation_wire.py","llm_options.py")):
            assert sha(Path(path))==digest
    cases = cases_and_labels()
    source = fingerprint()
    source.update({p.as_posix():sha(p) for p in (
        Path(__file__).relative_to(Path.cwd()),Path("tests/test_phase323_titles.py"),FIXTURE.relative_to(Path.cwd())
    )})
    save(root/"SOURCE_FINGERPRINTS.json",source)
    save(root/"CANDIDATE_FINGERPRINT.json",dict(
        source_fingerprints=sha(root/"SOURCE_FINGERPRINTS.json"),
        historical_manifest=sha(PRIOR/"SHA256.json"),labels=sha(FIXTURE),
        dependencies={dep:version(dep) for dep in ("pydantic","httpx","instructor","openai")}))
    rows, events, packet = [], [], []
    raw_replayed = 0
    for name,args,_,_,cohort in cases:
        folder = PRIOR/"live"/name
        saved = read(folder/"MATCHED_ARMS.json")
        calls = iter(saved["raw"])

        def replay(payload, limit):
            nonlocal raw_replayed
            row = next(calls)
            request = BoundRequest(payload)
            response = request.decode(row["raw_arguments"])
            assert row["request_id"]==request.id and response.complete and response.accepted==row["accepted"]
            assert not payload["repair"] and limit==plan["limits"]["per_call"]
            raw_replayed += 1
            return response

        original = plan_presentation(*args,version="1.4",provider=replay,budget=budget_for(plan["inventory"][name]))
        archived = PresentationPlan.model_validate(saved["hybrid"])
        assert original.slides==archived.slides and next(calls,None) is None
        before = (folder/"PHASE_3_2_2.md").read_text(encoding="utf-8")
        row,log,after = corrected_case(root,name,args,archived,before)
        row["cohort"] = cohort
        rows.append(row)
        events.extend(log)
        if cohort in {"long","blind","contract_pilot"}:
            packet.append((name,args,before,after))
    assert raw_replayed==26
    for name,args,_,_,cohort in local_cases(LEGACY):
        original = plan_presentation(*args,version="1.4")
        before = (PRIOR/"cases"/name/"PHASE_3_2_2.md").read_text(encoding="utf-8")
        row,log,after = corrected_case(root,name,args,original,before)
        row["cohort"] = cohort
        rows.append(row)
        events.extend(log)
        packet.append((name,args,before,after))

    count = 0
    for name,(pkg,labels) in archive_cases().items():
        cfg = offline(draft=True)
        selection = Result.model_validate(read(BASE/"phase1_3b_3/run-01/live"/f"{name}.json"))
        args = pkg,cfg,selection,design_instruction(pkg,cfg,selection)
        original = plan_presentation(*args,version="1.4")
        current = correct_slide_titles(original)
        prompt = compile_presentation(*args,original,title_plan=current.plan)
        assert without_titles(prompt)==without_titles(compile_presentation(*args,original))
        taught = {key for s in current.plan.slides for p in s.points for key in p.evidence_ids}
        expected = {key for key,value in labels.items() if value=="teach"}
        assert expected <= taught
        count += len(expected)
    reference = plan_presentation(*cases[0][1],version="1.4")
    controls = []
    for case in read(FIXTURE)["cases"]:
        original = title_fixture(reference,case["slides"])
        result = correct_slide_titles(original)
        checks = [label["anchor"] in slide.title.casefold()
                  for label,slide in zip(case["slides"],result.plan.slides,strict=True)]
        controls.append(dict(case=case["id"],holdout=case["holdout"],before=title_counts(original),
                             after=title_counts(result.plan),specific_anchors=[sum(checks),len(checks)],
                             titles=[slide.title for slide in result.plan.slides],events=result.events,
                             immutable=result.before_digest==result.after_digest))
    synthetic = [row for row in rows if row["cohort"]!="local"]
    assert sum(row["before"]["exact_duplicates"] for row in synthetic)==47
    save(root/"TITLE_QUALITY_BENCHMARK.json",
         dict(cases=rows,provisional_control_labels=controls,recorded_live_responses=raw_replayed,
              archived_verified_teaching=count))
    save(root/"TITLE_CORRECTION_EVENT_LOG.json",events)
    save(root/"PROVIDER_USAGE_REPORT.json",dict(paid_requests=0,fresh_tokens=0,captured_responses_replayed=raw_replayed,
         historical_source="phase3_2_2/run-01/PROVIDER_USAGE_REPORT.json",provider_request_contract="1.4"))
    review_packet(root,packet)
    print("Replayed",raw_replayed,"captured choices batches and verified",count,"archived teaching items.")
    print("Duplicates",sum(row["before"]["exact_duplicates"] for row in synthetic),
          "to",sum(row["after"]["exact_duplicates"] for row in synthetic))
    print("Controls",sum(x["specific_anchors"][0] for x in controls),"/",sum(x["specific_anchors"][1] for x in controls))


if __name__=="__main__":
    execute(Path(sys.argv[1]))
