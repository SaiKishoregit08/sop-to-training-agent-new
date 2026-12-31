"""Local shadow entry point. Production routes do not invoke this runner."""
from hashlib import sha256
from copy import deepcopy
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from .master_adapters import Adapters, Inputs, ReviewRequired
from .master_contracts import Artifact, Capability, Execution, ExecutionPlan, Finding, Request, StageResult, Usage
from .master_store import Store, digest, encoded
from src.prompt_engine.training_intelligence.presentation_wire import BoundRequest


CAPABILITIES = (
    Capability(stage="source", roles=(2,), contract="IntermediateJSONPackage + optional SourceGroundingReport",
               policy="T05 and eligibility; PDF grounding"),
    Capability(stage="selection", roles=(2, 3), contract="Training selection Result 1.0",
               dependencies=("source",), policy="Indexed selection and InstructionalHandoff"),
    Capability(stage="instruction", roles=(4,), contract="InstructionalDesignPackage",
               dependencies=("selection",), policy="Verified instructional handoff and delivery"),
    Capability(stage="presentation", roles=(5,), contract="PresentationPlan 1.4",
               dependencies=("instruction",), policy="Certified whole-lesson blueprint and slide plan"),
    Capability(stage="static", roles=(5,), contract="Verified static PPT prompt",
               dependencies=("presentation",), policy="Phase 3.2.3 title and final prompt gates"),
    Capability(stage="interactive", roles=(5,), contract="Verified interactive PPT prompt",
               dependencies=("presentation",), policy="Phase 3.2.3 title and final prompt gates"),
    Capability(stage="assessment", roles=(7,), contract="Legacy separate assessment draft",
               dependencies=("source",), policy="Independent assessment engine; SME/QA draft", legacy=True),
    Capability(stage="narration", roles=(6,), contract="Legacy narration script preview",
               dependencies=("source",), policy="Legacy PPTX or blueprint validation; draft", legacy=True),
)
OUTPUTS = {"static", "interactive", "assessment", "narration"}
SYNONYMS = {"ppt": "static", "ppt prompt": "static", "powerpoint prompt": "static",
            "interactive ppt": "interactive", "quiz": "assessment", "voice script": "narration"}
TRANSITIONS = {
    "pending": {"ready", "blocked", "cancelled"},
    "ready": {"running", "validating", "blocked", "cancelled"},
    "running": {"validating", "failed", "waiting_review", "cancelled"},
    "validating": {"verified", "verified_fallback", "correction_required", "failed", "waiting_review", "cancelled"},
    "correction_required": {"correcting", "failed", "cancelled"},
    "correcting": {"running", "failed", "cancelled"},
}
VERIFIED = {"verified", "verified_fallback"}
RECOVERABLE = {"selection", "instruction", "presentation", "static", "interactive", "assessment", "narration"}
BUILD_FILES = (
    "shadow/master.py", "shadow/master_contracts.py", "shadow/master_store.py", "shadow/master_adapters.py",
    "shadow/narration_inputs.py",
    *(f"prompt_engine/training_intelligence/{name}.py" for name in (
        "presentation", "presentation_titles", "presentation_wire", "orchestrator", "design", "handoff",
        "evidence_index", "reconciliation", "correction")),
    *(f"assessment/{name}.py" for name in (
        "service", "engine", "shadow", "planner", "semantic_validator", "rules", "classifier")),
    "assessment/config/base_rules.json", "assessment/config/category_profiles.json",
    "validation/source_grounding_gate.py",
    "first_stage/mapper.py", "first_stage/classifier.py", "ingestion/parser.py",
    *(f"voice_generator/src/voice_engine/{name}.py" for name in (
        "presentation", "narrator", "blueprint", "adapters/ppt_adapter", "shadow_narration", "shadow_audio",
        "service","audio","speech_preparation")),
)


class RoutingRequired(ValueError):
    """The client needs to clarify an unsupported or ambiguous output."""


def ordered_capabilities(registry, outputs):
    nodes, active, ordered = {c.stage: c for c in registry}, set(), {}
    if len(nodes) != len(registry):
        raise ValueError("Duplicate capability")

    def visit(stage):
        if stage in active or stage not in nodes:
            raise ValueError("Invalid capability dependency graph")
        if stage in ordered:
            return
        active.add(stage)
        for dep in nodes[stage].dependencies:
            visit(dep)
        active.remove(stage)
        ordered[stage] = nodes[stage]

    for stage in outputs:
        visit(stage)
    return tuple(ordered.values())


def _route(request, inputs, adviser):
    outputs = request.outputs
    rationale = "explicit_selection"
    usage = Usage()
    if not outputs:
        description = request.description.casefold().strip()
        direct = SYNONYMS.get(description, description)
        if direct in OUTPUTS:
            outputs, rationale = (direct,), "deterministic_alias"
        elif description in {"presentation", "powerpoint"} and (inputs.package is not None or inputs.pdf is not None):
            payload = {"lesson": {"protocol": "1.4", "phase": "routing", "mode": "shadow",
                                  "available_inputs": ["sop"], "description": description},
                       "blocks": {"ROUTE": {"STATIC": [{"output": "static"}],
                                            "INTERACTIVE": [{"output": "interactive"}]}},
                       "repair": {}}
            contract = BoundRequest(payload)
            reserve = len(encoded(payload)) + 3000
            limit = 300
            if (adviser is None or request.budget.advisory_requests < 1
                    or reserve > request.budget.estimated_input or limit > request.budget.reserved_output):
                raise RoutingRequired("Select static or interactive presentation")
            try:
                # Local scripted or SDK-mock advisory only. No provider is constructed here.
                model, arguments = adviser(payload, limit)
            except Exception as exc:
                raise RoutingRequired("Advisory execution unavailable; select an explicit presentation output") from exc
            response = contract.decode(arguments)
            if model != "gpt-5.6-luna" or not response.complete:
                raise RoutingRequired("Advisory response rejected; select an explicit presentation output")
            outputs, rationale = (response.accepted["ROUTE"].lower(),), "local_advisory_selection"
            usage = Usage(advisory_requests=1, estimated_input=reserve, reserved_output=limit)
        else:
            raise RoutingRequired("Select one or more supported outputs: static, interactive, assessment, narration")
    return outputs, rationale, usage


def make_plan(request, inputs, *, adviser=None, previous=None):
    independent_voice = sum(item is not None for item in (inputs.pptx,inputs.blueprint,inputs.narration_json))
    if independent_voice>1:
        raise RoutingRequired("Choose one narration source")
    if request.version=="1.0" and inputs.narration_json is not None:
        raise RoutingRequired("Structured narration requires shadow request version 1.1")
    if previous is None:
        outputs, rationale, usage = _route(request, inputs, adviser)
    else:
        outputs, rationale, usage = previous.plan.outputs, previous.plan.rationale, previous.usage
    registry = CAPABILITIES
    if request.version in {"1.1", "1.2"}:
        registry = (*CAPABILITIES[:-1], Capability(stage="narration",roles=(6,),version="1.1",
                    contract="Verified shadow narration 1.0",policy="Slide evidence, speech and draft gates",
                    dependencies=("presentation",)),
                    Capability(stage="audio",roles=(6,),version="1.1",contract="Verified shadow WAV manifest",
                               dependencies=("narration",),policy="Explicit local synthesis and audio lineage"))
    if request.version == "1.2":
        dependency = {"sop_knowledge": "source", "training_selection": "selection",
                      "instructional_design": "instruction"}[request.assessment_scope]
        assessment = Capability(stage="assessment", roles=(7,), version="1.2",
                                contract="Source-bound assessment draft and intelligence sidecar",
                                dependencies=(dependency,), policy="Verified shadow draft; SME/QA review")
        registry = tuple(assessment if cap.stage == "assessment" else cap for cap in registry)
    if independent_voice:
        registry = tuple(cap.model_copy(update={"dependencies": ()}) if cap.stage=="narration" else cap
                         for cap in registry)
    # Check even inactive graph branches at registry load time.
    ordered_capabilities(registry, tuple(c.stage for c in registry))
    stages = ordered_capabilities(registry, outputs)
    return ExecutionPlan(outputs=outputs, stages=stages,
                         skipped=tuple(c.stage for c in registry if c not in stages),
                         rationale=rationale), usage


def _fingerprint(inputs):
    return dict(package=digest(inputs.package.model_dump(mode="json")) if inputs.package else None,
                pdf=sha256(inputs.pdf).hexdigest() if inputs.pdf is not None else None,
                pptx=sha256(inputs.pptx).hexdigest() if inputs.pptx is not None else None,
                **{field: digest(data) if data is not None else None
                   for field in ("blueprint","selection","instruction","presentation","first_stage","narration_json")
                   if (data := getattr(inputs,field)) is not None})


def _transition(row, state, **updates):
    if state not in TRANSITIONS.get(row.state, set()):
        raise RuntimeError(f"Invalid shadow transition: {row.state} to {state}")
    return row.model_copy(update={"state": state, "history": (*row.history, state), **updates})


def _compatibility(cap, request, identity, parents, producer, independent):
    settings = {}
    if cap.stage=="source":
        settings = {k: identity.get(k) for k in ("package","pdf","first_stage")}
    elif cap.stage=="narration":
        settings = {k: identity.get(k) for k in ("pptx","blueprint","narration_json")} if independent else {}
        settings["narration"] = request.narration.model_dump(mode="json") if request.narration else None
    elif cap.stage=="audio":
        settings = request.audio.model_dump(mode="json")
    elif cap.stage in {"static","interactive"}:
        settings = request.branding.model_dump(mode="json") if request.branding else {}
    elif cap.stage=="assessment":
        settings = {"count": request.assessment_count}
        if request.version == "1.2":
            settings["scope"] = request.assessment_scope
    elif cap.stage in {"selection","instruction","presentation"}:
        settings = {"import": identity.get(cap.stage)}
    return digest([cap.model_dump(mode="json"), producer, request.allow_draft,
                   request.max_per_slide, settings, parents])


def _finding(stage, code, exc=None, scope=()):
    return Finding(stage=stage, validator=f"{stage}_gate", code=code,
                   exception=type(exc).__name__ if exc else None,
                   severity="review" if isinstance(exc, ReviewRequired) else "error",
                   correction_owner=stage if stage in RECOVERABLE else None, scope=scope,
                   evidence_ids=exc.evidence if isinstance(exc, ReviewRequired) else ())


class Master:
    """Dependency-aware local runner with independently checked artifacts."""
    def __init__(self, workspace: Path):
        self.store = Store(workspace)
        folder = Path(__file__).parents[1]
        self.producer = digest([sha256((folder / file).read_bytes()).hexdigest() for file in BUILD_FILES])

    def run(self, request, inputs, *, execution_id=None, cancelled=lambda: False, advisory=None):
        # Copy caller-owned mutable models and JSON before taking any identity.
        inputs = Inputs(package=inputs.package.model_copy(deep=True) if inputs.package else None,
                        pdf=inputs.pdf, pptx=inputs.pptx,
                        **{field: deepcopy(getattr(inputs,field))
                           for field in ("blueprint","selection","instruction","presentation","first_stage","narration_json")})
        request = request.model_copy(deep=True)
        run_id = execution_id or uuid4()
        with self.store.lock(run_id):
            return self._run(run_id, request, inputs, cancelled, advisory)

    def _run(self, run_id, request, inputs, cancelled, advisory):
        previous_data = self.store.read(run_id)
        previous = Execution.model_validate(previous_data) if previous_data else None
        input_ids = _fingerprint(inputs)
        identity = digest(input_ids)
        if previous and (previous.id != run_id or previous.request != request or previous.input_fingerprint != identity):
            raise ValueError("Resume does not match execution, request or input fingerprints")
        plan, usage = make_plan(request, inputs, adviser=advisory, previous=previous)
        if previous and previous.plan != plan:
            raise ValueError("Resume plan is incompatible")
        reusable = None
        if request.reuse and request.reuse != run_id:
            reusable_data = self.store.read(request.reuse)
            if reusable_data:
                reusable = Execution.model_validate(reusable_data)
                if reusable.id != request.reuse:
                    raise ValueError("Reuse execution identity differs")
        states = {c.stage: StageResult() for c in plan.stages}
        states.update({s: StageResult(state="skipped", history=("skipped",)) for s in plan.skipped})
        used, artifacts, settled = usage, {}, {}
        adapters = Adapters(inputs, request)

        def checkpoint():
            delivered = tuple(key for key in plan.outputs if key in settled)
            is_cancelled = any(row.state == "cancelled" for row in states.values())
            finished = all(row.state not in {"pending","ready","running","validating","correction_required","correcting"}
                           for row in states.values())
            status = ("cancelled" if is_cancelled else "running" if not finished else
                      "verified" if len(delivered)==len(plan.outputs) else "partial" if delivered else "blocked")
            approval = (settled["source"]["package"]["review_status"]["approval_status"]
                        if "source" in settled else "UNVERIFIED")
            report = Execution(id=run_id,request=request,plan=plan,input_fingerprint=identity,stages=states.copy(),
                               usage=used,delivered=delivered,status=status,approval=approval)
            self.store.save(run_id,report.model_dump(mode="json"))
            return report

        # Preserve unvisited accepted checkpoint records while the resumed prefix is revalidated.
        if previous:
            states.update(previous.stages)
        if not previous:
            checkpoint()
        for cap in plan.stages:
            stage = cap.stage
            states[stage] = row = StageResult()
            start = perf_counter()
            if cancelled():
                states[stage] = _transition(row,"cancelled")
                checkpoint()
                continue
            if any(dep not in settled for dep in cap.dependencies):
                states[stage] = _transition(row,"blocked",findings=(_finding(stage,"missing_verified_dependency"),))
                checkpoint()
                continue
            lineage = ordered_capabilities(plan.stages, cap.dependencies)
            values = {dep.stage: settled[dep.stage] for dep in lineage}
            parents = tuple(artifacts[key].digest for key in cap.dependencies)
            compatibility = _compatibility(cap, request, input_ids, parents, self.producer,
                                           any(v is not None for v in (inputs.pptx,inputs.blueprint,inputs.narration_json)))
            states[stage] = row = _transition(row,"ready")
            value = None
            selected = None
            for prior, mode in ((previous,"same_execution"),(reusable,"compatible_execution")):
                old = prior.stages.get(stage) if prior else None
                if not old or old.state not in VERIFIED or old.artifact is None:
                    continue
                original = old.artifact
                if (original.stage != stage or original.compatibility != compatibility or original.parents != parents):
                    row = row.model_copy(update={"reuse_denials": (*row.reuse_denials,"stage_or_lineage_changed")})
                    continue
                try:
                    candidate = self.store.artifact(prior.id,original.digest)
                    adapters.verify(stage,candidate,values)
                except (OSError, ValueError, KeyError, TypeError):
                    row = row.model_copy(update={"reuse_denials": (*row.reuse_denials,"integrity_or_validation_failed")})
                    continue
                value, selected = candidate, mode
                break
            provided = getattr(inputs,stage,None) if stage in {"selection","instruction","presentation"} else None
            if provided is not None and not selected:
                try:
                    adapters.verify(stage,provided,values)
                except (ValueError, KeyError, TypeError):
                    row = row.model_copy(update={"reuse_denials": (*row.reuse_denials,"import_validation_failed")})
                else:
                    value, selected = provided, "verified_import"
            if selected:
                row = _transition(row,"validating",reuse=selected)
            else:
                attempts = 0
                while used.stage_attempts < request.budget.stage_attempts:
                    attempts += 1
                    used = used.model_copy(update={"stage_attempts":used.stage_attempts+1})
                    states[stage] = row = _transition(row,"running",attempts=attempts)
                    checkpoint()
                    try:
                        candidate = adapters.invoke(stage,values)
                        if cancelled():
                            row = _transition(row,"cancelled")
                            break
                        row = _transition(row,"validating")
                        adapters.verify(stage,candidate,values)
                        value = candidate
                        break
                    except ReviewRequired as exc:
                        row = _transition(row,"waiting_review",findings=(*row.findings,_finding(stage,exc.code,exc)))
                        break
                    except (ValueError, KeyError, TypeError) as exc:
                        repair = (row.state=="validating" and stage in RECOVERABLE and attempts==1
                                  and used.correction_attempts < request.budget.correction_attempts
                                  and used.stage_attempts < request.budget.stage_attempts)
                        descendants = tuple(c.stage for c in plan.stages
                                            if stage in {n.stage for n in ordered_capabilities(plan.stages,c.dependencies)})
                        finding = _finding(stage,"stage_validation_rejected" if row.state=="validating" else "invalid_input",
                                           exc,(stage,*descendants))
                        row = _transition(row,"correction_required" if repair else "failed",
                                          findings=(*row.findings,finding))
                        if not repair:
                            break
                        used = used.model_copy(update={"correction_attempts":used.correction_attempts+1})
                        states[stage] = row = _transition(row,"correcting")
                        checkpoint()
                    except Exception as exc:
                        label = "audio_synthesis_failed" if stage=="audio" else "unexpected_stage_error"
                        row = _transition(row,"failed",findings=(*row.findings,_finding(stage,label,exc)))
                        break
                if row.state=="ready":
                    row = _transition(row,"blocked",findings=(_finding(stage,"stage_budget_denied"),))
            if value is not None:
                if cancelled():
                    row = _transition(row,"cancelled")
                else:
                    try:
                        ref = Artifact(stage=stage,compatibility=compatibility,parents=parents,
                                       digest=self.store.save_artifact(run_id,value))
                    except OSError as exc:
                        row = _transition(row,"failed",findings=(*row.findings,_finding(stage,"artifact_write_failed",exc)))
                    else:
                        row = _transition(row,"verified_fallback" if row.findings else "verified",artifact=ref)
                        # Re-read the persisted payload so downstream sees the same JSON after restart.
                        settled[stage] = self.store.artifact(run_id,ref.digest)
                        artifacts[stage] = ref
            states[stage] = row.model_copy(update={"seconds":perf_counter()-start})
            checkpoint()
        return checkpoint()
