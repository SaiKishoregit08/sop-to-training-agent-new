"""Run the frozen offline routing matrix and preserve verified artifacts."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.shadow.master import Adapters, Inputs, Master, Request
from tests.test_phase4_master import approved, deck, package, pdf_replay


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False)+"\n",encoding="utf-8")


def capture(root, model, run, label):
    save(root/"SAMPLE_EXECUTION_TRACES"/f"{label}.json",run.model_dump(mode="json"))
    for output in run.delivered:
        reference=run.stages[output].artifact.digest
        artifact=model.store.artifact(run.id,reference)
        target=root/"VERIFIED_OUTPUT_EXAMPLES"/f"{label}-{output}"
        if "prompt" in artifact:
            target.with_suffix(".md").write_text(artifact["prompt"],encoding="utf-8")
        else:
            save(target.with_suffix(".json"),artifact)


def run(root):
    for folder in ("SAMPLE_EXECUTION_TRACES","VERIFIED_OUTPUT_EXAMPLES"):
        (root/folder).mkdir(parents=True,exist_ok=True)
    matrix_file=Path(__file__).with_name("phase4_routes.json")
    matrix=json.loads(matrix_file.read_text(encoding="utf-8"))
    results, repairs, events = [], [], []
    with TemporaryDirectory(prefix="phase4-benchmark-") as folder:
        model=Master(Path(folder))
        pkg=approved()
        base=model.run(Request(outputs=("static",)),Inputs(package=pkg))
        archive={stage:model.store.artifact(base.id,base.stages[stage].artifact.digest)
                 for stage in ("selection","instruction","presentation")}
        modes={
            "pdf":pdf_replay(), "json":Inputs(package=pkg), "pptx":Inputs(pptx=deck()),
            "instruction":Inputs(package=pkg,selection=archive["selection"],instruction=archive["instruction"]),
            "presentation":Inputs(package=pkg,**archive),
            "draft":Inputs(package=package("d0")),"draft-denied":Inputs(package=package("d0")),
            "conflict":Inputs(package=package("new6")),"json-pptx":Inputs(package=pkg,pptx=deck()),
            "json-bad-pptx":Inputs(package=pkg,pptx=b"not a presentation"),
        }
        for cohort in ("cases","holdout"):
            for case in matrix[cohort]:
                request=Request(outputs=case["outputs"],allow_draft=case["input"] in {"draft","conflict"})
                outcome=model.run(request,modes[case["input"]])
                invoked=[stage.stage for stage in outcome.plan.stages if outcome.stages[stage.stage].attempts]
                matches=invoked==case["invoked"] and outcome.status==case["status"]
                assert matches,(case["name"],invoked,outcome.status)
                results.append(dict(case=case["name"],cohort=cohort,invoked=invoked,expected=case["invoked"],
                                    status=outcome.status,matched=matches,delivered=outcome.delivered,
                                    skipped=outcome.plan.skipped,actual_invocations=outcome.usage.stage_attempts,
                                    avoided_vs_eight_stage_baseline=8-outcome.usage.stage_attempts,
                                    stage_seconds=sum(row.seconds for row in outcome.stages.values()),
                                    paid=outcome.usage.paid_requests))
                capture(root,model,outcome,case["name"])
        invoke=Adapters.invoke
        reference=model.run(Request(outputs=("static","assessment")),Inputs(package=pkg))
        for stage,field in (("selection","decision"),("instruction","number"),("instruction","dependency"),
                            ("presentation","group"),("presentation","visual"),("static","watermark")):
            once=[]

            def propose(self,key,values):
                result=invoke(self,key,values)
                if key!=stage or once:
                    return result
                once.append(True)
                if field=="decision":
                    result["decisions"].pop()
                elif field=="number":
                    result["units"][0]["points"][0]["lines"]=["Set temperature to 70 C."]
                elif field=="dependency":
                    result["learning_sequence"].append("unverified")
                elif field=="group":
                    result["slides"][0]["points"].pop()
                elif field=="visual":
                    result["slides"][0]["layout"]="Use unsupported causal arrows."
                else:
                    result["prompt"]=result["prompt"].replace("INTERNAL REVIEW / SHADOW EVALUATION","")
                return result

            with patch.object(Adapters,"invoke",propose):
                result=model.run(Request(outputs=("static","assessment")),Inputs(package=pkg))
            owner=result.stages[stage]
            assert result.status=="verified" and owner.state=="verified_fallback" and owner.attempts==2
            for key in ("static","assessment"):
                assert result.stages[key].artifact.digest==reference.stages[key].artifact.digest
            assert all(row.attempts<=1 for key,row in result.stages.items() if key!=stage)
            case=f"repair-{field}"
            repairs.append(dict(case=case,owner=stage,baseline_fault="rejected_before_publication",
                                scope=owner.findings[0].scope,fallback_verified=True,
                                downstream_repeat_invocations=0,unrelated_changes=0,provider_requests=0))
            events.extend(dict(case=case,**finding.model_dump(mode="json")) for finding in owner.findings)
            capture(root,model,result,case)
    save(root/"END_TO_END_BENCHMARK_RESULTS.json",dict(matrix=sha256(matrix_file.read_bytes()).hexdigest(),cases=results))
    save(root/"CONTROLLED_FAULT_RECOVERY_RESULTS.json",dict(recovered=len(repairs),repairable=len(repairs),cases=repairs))
    save(root/"CORRECTION_EVENT_LOG.json",events)
    save(root/"PROVIDER_USAGE_REPORT.json",dict(paid_requests=0,provider_reported_tokens=None,automatic_retries=0,
         evidence="Deterministic adapters and separate local SDK mock test. Fresh routing performance unmeasured."))
    print(f"{len(results)} matrix routes matched and {len(repairs)} injected faults recovered.")


if __name__=="__main__":
    run(Path(sys.argv[1]))
