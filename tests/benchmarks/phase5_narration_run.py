"""Run the frozen narration comparison or separately authorized synthetic adviser evaluation."""
import argparse
from base64 import b64decode
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re
from unittest.mock import patch

from src.core.config import get_settings
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from src.prompt_engine.training_intelligence.presentation import plan_presentation
from src.prompt_engine.training_intelligence.presentation_wire import BoundRequest
from src.shadow.master import BUILD_FILES
from src.shadow.narration_inputs import from_plan
from src.voice_generator.src.voice_engine.contracts import NarrationInputRequest
from src.voice_generator.src.voice_engine.narrator import build_narration_for_input_segments
from src.voice_generator.src.voice_engine.shadow_adviser import NarrationAdviser
from src.voice_generator.src.voice_engine.shadow_audio import AudioOptions, synthesize_shadow, verify_audio
from src.voice_generator.src.voice_engine.shadow_narration import (
    Lesson, NarrationOptions, ReviewNarration, SlideEvidence, Teaching,
    fingerprint, narrate, verify_narration,
)
from tests.test_phase322_presentation import mock_settings, tool_reply, valid_arguments
from .phase321_run import BASE, local_cases, read, save


FIXTURE = Path(__file__).with_name("phase5_narration_cases.json")
PILOT = 3
BATCH = 3
REPAIRS = 3
OUTPUT = 420
INPUT = 40_000
RUBRIC = ["source fidelity","technical precision","safety context","instructional clarity","naturalness",
          "professional tone","flow","emphasis","pacing","usefulness"]


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def synthetic_cases():
    for item in read(FIXTURE)["cases"]:
        key = fingerprint(item["slides"])
        slides = []
        for i,points in enumerate(item["slides"],1):
            typed = tuple(Teaching(text=point,limits=(point,) if re.search(r"\d",point) else ())
                          for point in points)
            slides.append(SlideEvidence(id=f"case-{i}",number=i,title=f"Verified activity {i}",teaching=typed))
        yield item,Lesson(grounding="sop_plan",source_digest=key,presentation_digest=key,
                          approval="APPROVED",title=item["id"],slides=tuple(slides))


def prior_script(lesson):
    texts = [dict(segment_id=slide.id,slide_id=slide.id,reading_order=slide.number,
                  text=" ".join(point.text for point in slide.teaching)) for slide in lesson.slides]
    inputs = NarrationInputRequest(segments=texts)
    return [entry.script_raw for entry in build_narration_for_input_segments(inputs)]


def rendered(narration):
    return "\n\n".join(f"## Slide {s.number}\n\n{s.text}" for s in narration.segments)+"\n"


def score(case, narration):
    """Independently verify each frozen teaching clause or its original scoped phrases."""
    checks = []
    for expected, segment in zip(case["expected"],narration.segments,strict=True):
        for sentence in expected:
            if sentence.casefold() in segment.text.casefold():
                checks.append(True)
                continue
            # A moved clause remains verbatim and keeps the original scoped action.
            pair = re.split(r" (while|before|after|when) ",sentence,maxsplit=1)
            if len(pair)==3:
                action, operator, condition = pair
                line = segment.text.casefold()
                scoped = line.split(f"{operator} {condition}, ".casefold(),1)
                checks.append(len(scoped)==2 and action.casefold() in scoped[1].split(". ",1)[0])
            else:
                checks.append(False)
    return [sum(checks),len(checks)]


def mocked(request):
    body = json.loads(request.content)
    assert body["model"]=="gpt-5.6-luna" and body["reasoning_effort"]=="none"
    assert body["max_completion_tokens"]==OUTPUT and "temperature" not in body
    payload=json.loads(body["messages"][1]["content"])
    response=valid_arguments(body)
    assert set(payload["blocks"])==set(response["decisions"])
    assert "expected" not in payload and "labels" not in payload
    return tool_reply(request,json.dumps(response))


class MockInventory:
    def __init__(self):
        self.count=0

    def __call__(self,payload):
        self.count+=1
        request=BoundRequest(payload)
        items={key:next(iter(options)) for key,options in request.options.items()}
        return request.decode(json.dumps(dict(request_id=request.id,decisions=items)))


def contract_inventory(cases):
    counts={}
    for case,lesson in cases:
        inventory=MockInventory()
        result=narrate(lesson,adviser=inventory,batch_size=BATCH)
        counts[case["id"]]=dict(batches=inventory.count,scopes=[len(row["scopes"]) for row in result.requests])
    return counts


def review_packet(root, cases):
    packet=root/"NARRATION_REVIEW_PACKET"
    packet.mkdir(exist_ok=True)
    key,scorecards={},{}
    for case,lesson,original,enhanced in cases:
        name=case["id"]
        folder=packet/name
        folder.mkdir(exist_ok=True)
        outputs={"existing": "\n\n".join(f"## Slide {s.number}\n\n{text}"
                                         for s,text in zip(lesson.slides,original,strict=True))+"\n",
                 "enhanced":rendered(enhanced)}
        variants=sorted(outputs,key=lambda tag:sha256(f"{name}/{tag}".encode()).digest())
        key[name]=dict(zip("XY",variants,strict=True))
        for letter,tag in key[name].items():
            (folder/f"{letter}.md").write_text(outputs[tag],encoding="utf-8")
        save(folder/"SOURCE.json",{"title":lesson.title,"slides":[s.model_dump(mode="json") for s in lesson.slides]})
        scorecards[name]={letter:dict(scores=dict.fromkeys(RUBRIC),critical_findings=[]) for letter in "XY"}
    save(root/"REVIEW_UNBLINDING_KEY.json",key)
    save(packet/"SCORECARD_TEMPLATE.json",dict(reviewer=None,qualifications=None,cases=scorecards))
    save(packet/"RUBRIC.json",dict(scale=[1,2,3,4,5],minimum_mean=4,critical_failures=0,criteria=RUBRIC,
         listening=["intelligibility","pronunciation","pace","pauses","audible consistency"]))
    (packet/"README.md").write_text(
        "# Blinded narration review\n\nScore each X and Y against SOURCE.json and RUBRIC.json. "
        "Record qualifications and critical findings on the blank scorecard. Keep the separate comparison key closed "
        "until scoring is complete. A separately labeled local audio sample demonstrates file verification.\n",
        encoding="utf-8")


def fault_recovery(lesson):
    outcomes=[]
    baseline=narrate(lesson)
    for fault in ("missing","omitted_teaching","wrong_temperature","wrong_unit","wrong_comparator","missing_condition",
                  "wrong_role","unsupported_cause","unsupported_order","concurrency","wrong_modality",
                  "duplicate_intro","foreign","stale","invalid_repair","changed_exception","empty_script",
                  "unsafe_markup","wrong_numerical_speech","unrelated_edit"):
        initial=True
        def adviser(payload):
            nonlocal initial
            request=BoundRequest(payload)
            answer={key:next(iter(options)) for key,options in request.options.items()}
            first=next(iter(answer))
            if initial:
                initial=False
                if fault=="missing":
                    answer.pop(first)
                elif fault=="foreign":
                    answer["foreign"]="foreign:A"
                    answer.pop(first)
                else:
                    answer[first]=f"{first}:{fault}"
            elif payload["repair"] and fault=="invalid_repair":
                answer["foreign"]="foreign:A"
            return request.decode(json.dumps(dict(request_id="stale" if fault=="stale" and not payload["repair"]
                                                 else request.id,decisions=answer)))
        repaired=narrate(lesson,adviser=adviser,batch_size=BATCH,repair_slots=1)
        assert repaired.segments==baseline.segments
        assert repaired.findings and not repaired.requests[0]["complete"]
        outcomes.append(dict(fault=fault,scope="unauthorized_or_missing_structured_selection",
                             actual_prose_mutation=False,
                             final_verified=True,unrelated_changes=0,events=repaired.findings))
    return outcomes


def run(root, authorized=False):
    root.mkdir(parents=True,exist_ok=True)
    cases=list(synthetic_cases())
    counts=contract_inventory(cases)
    starts=sum(v["batches"] for v in counts.values())
    files={Path("src")/name for name in BUILD_FILES}
    files.update(Path(p) for p in ("src/voice_generator/src/voice_engine/shadow_adviser.py",
                                  "tests/test_phase5_narration.py","tests/benchmarks/phase5_narration_run.py"))
    sources={p.as_posix():sha(p) for p in sorted(files)}
    data={case["id"]:lesson.model_dump(mode="json") for case,lesson in cases}
    labels={case["id"]:case["expected"] for case,_ in cases}
    limits=dict(initial=starts,pilot=PILOT,repairs=REPAIRS,total_http=starts+REPAIRS,
                estimated_input=INPUT,reserved_output=OUTPUT*(starts+REPAIRS),per_call=OUTPUT,retries=0)
    plan=dict(source=sources,scenario_digest=fingerprint(data),labels_digest=fingerprint(labels),labels_file=sha(FIXTURE),
              inventory=counts,limits=limits,model="gpt-5.6-luna",
              dependencies={dep:version(dep) for dep in ("openai","httpx","pydantic","instructor")})
    freeze=root/"FROZEN_LIVE_PLAN.json"
    if authorized:
        approval=read(root/"USER_LIVE_AUTHORIZATION.json")
        if approval!=dict(plan_sha256=sha(freeze),limits=limits) or read(freeze)!=plan:
            raise PermissionError("No authorization for the exact frozen synthetic narration evaluation")
        settings=get_settings()
        if not settings.llm_api_key or settings.llm_model!=plan["model"]:
            raise ValueError("Luna deployment unavailable")
        with (root/"LIVE_ATTEMPT.json").open("x",encoding="utf-8") as marker:
            json.dump({"status":"started","plan":sha(freeze)},marker)
    else:
        save(freeze,plan)
        save(root/"FROZEN_SYNTHETIC_EVIDENCE.json",data)
        save(root/"FROZEN_NARRATION_LABELS.json",labels)
        save(root/"SOURCE_FINGERPRINTS.json",sources)
        settings=mock_settings()
    budget=DesignBudget(requests=limits["total_http"],repair_requests=REPAIRS,estimated_input=INPUT,
                        max_output=limits["reserved_output"],output_per_call=OUTPUT)
    adviser=NarrationAdviser(settings,budget,synthetic_scopes={(s.source_digest,s.presentation_digest)
                                                                for _,s in cases},consent=True,
                            pilot=PILOT if authorized else 0)
    adviser.ledger=root/("LIVE_TRANSPORT_LEDGER.json" if authorized else "MOCK_TRANSPORT_LEDGER.json")
    rows,reviews=[],[]
    examples=root/("LIVE_EXAMPLES" if authorized else "NARRATION_EXAMPLES")
    examples.mkdir(exist_ok=True)
    remaining_repairs=REPAIRS

    def evaluate():
        nonlocal remaining_repairs
        for case,lesson in cases:
            if adviser.stopped:
                break
            adviser.tag=case["id"]
            baseline=prior_script(lesson)
            hybrid=narrate(lesson,adviser=adviser,batch_size=BATCH,repair_slots=remaining_repairs)
            remaining_repairs-=sum(row["repair"] for row in hybrid.requests)
            raw={row["id"]:row["raw"] for row in hybrid.requests if not row["repair"]}
            def replay(payload):
                bound=BoundRequest(payload)
                response=raw.get(bound.id)
                return bound.decode(response) if response is not None else bound.failure("tool_response")
            deterministic=narrate(lesson,adviser=replay,batch_size=BATCH)
            verify_narration(hybrid,lesson,NarrationOptions())
            marks=score(case,hybrid)
            assert marks[0]==marks[1]
            name=case["id"]
            save(examples/f"{name}.json",dict(original=baseline,hybrid=hybrid.model_dump(mode="json"),
                 deterministic=deterministic.model_dump(mode="json"),source_score=marks))
            (examples/f"{name}.md").write_text(rendered(hybrid),encoding="utf-8")
            rows.append(dict(document=name,coverage=marks,slides=len(hybrid.segments),holdout=case["holdout"],
                             first_pass=[sum(row["complete"] and not row["repair"] for row in hybrid.requests),
                                         counts[name]["batches"]],
                             same_as_deterministic=hybrid.segments==deterministic.segments,
                             controlled="fresh" if authorized else "sdk_mock"))
            reviews.append((case,lesson,baseline,hybrid))

    if authorized:
        evaluate()
        status="complete" if len(rows)==len(cases) and not adviser.stopped else "stopped"
        save(root/"LIVE_EVALUATION_RESULTS.json",dict(status=status,cases=rows,usage=adviser.usage))
        save(root/"LIVE_ATTEMPT.json",dict(status=status,plan=sha(freeze)))
        if status=="complete":
            review_packet(root,reviews)
        return
    with patch.object(adviser.client.client._client,"_send_single_request",side_effect=mocked):
        evaluate()
    assert len(adviser.usage)==starts and all(row["structured_valid"] for row in adviser.usage)
    local=[]
    legacy=BASE/"phase3_2_1/run-01"
    for name,args,_,_,_ in local_cases(legacy):
        plan_local=plan_presentation(*args,version="1.4")
        evidence=from_plan(args[0],plan_local,args[3])
        try:
            narration=narrate(evidence)
        except (ReviewNarration,ValueError) as exc:
            local.append(dict(document=name,status="held_for_review",reason=type(exc).__name__))
            continue
        (examples/f"{name}.md").write_text(rendered(narration),encoding="utf-8")
        local.append(dict(document=name,status="verified_shadow",slides=len(narration.segments),
                          teaching_points=sum(len(s.teaching) for s in evidence.slides)))
    review_packet(root,reviews)
    faults=fault_recovery(cases[0][1])
    # Actual narrative mutations are tested by the independent edits gate in focused regression.
    save(root/"CORRECTION_EVENT_LOG.json",faults)
    save(root/"CONTROLLED_FAULT_RECOVERY_RESULTS.json",dict(scripted_option_faults=len(faults),
        recovered=sum(row["final_verified"] for row in faults),prose_mutations="focused regression, independently rejected"))
    example=Lesson(grounding="sop_plan",source_digest="synthetic-audio",presentation_digest="synthetic-audio",
                   approval="DRAFT",title="Fixture controls",slides=cases[0][1].slides[:2])
    speech=narrate(example)
    audio=synthesize_shadow(speech,AudioOptions())
    verify_audio(audio,speech,AudioOptions())
    folder=root/"SYNTHETIC_AUDIO_EXAMPLES"
    folder.mkdir(exist_ok=True)
    (folder/"FULL_INTERNAL_REVIEW.wav").write_bytes(b64decode(audio["combined"]["wav"]))
    for i,segment in enumerate(audio["segments"],1):
        (folder/f"SLIDE_{i:02d}_INTERNAL_REVIEW.wav").write_bytes(b64decode(segment["wav"]))
    save(folder/"MANIFEST.json",dict(audio,segments=[{k:v for k,v in entry.items() if k!="wav"}
                                                   for entry in audio["segments"]],
                                      combined={k:v for k,v in audio["combined"].items() if k!="wav"}))
    save(folder/"SCRIPTS.json",speech.model_dump(mode="json"))
    save(root/"BENCHMARK_RESULTS.json",dict(synthetic=rows,local=local,initial_calls=starts,
         finished_mock=len(adviser.usage),audio_ms=audio["combined"]["measured_ms"]))
    save(root/"PROVIDER_USAGE_REPORT.json",dict(fresh_paid_requests=0,sdk_mock_requests=len(adviser.usage),
         estimated_input=sum(row["estimated_input"] for row in adviser.usage),tokens_reported=None))
    print(f"{starts} mock SDK calls, {len(rows)} synthetic lessons and {len(faults)} controlled fallback cases.",
          f"Local Piper audio {audio['combined']['measured_ms']} ms. Plan {sha(freeze)}.")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--authorized-luna",action="store_true")
    args=parser.parse_args()
    run(args.root,args.authorized_luna)
