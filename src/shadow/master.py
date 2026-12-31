"""Master Orchestrator for shadow and staging executions. Legacy production routes do not invoke it."""
from hashlib import sha256
from copy import deepcopy
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from .master_adapters import Adapters, Inputs, ReviewRequired
from .master_contracts import (
    Artifact, Capability, Correction, Execution, ExecutionPlan, Finding, ProviderReport, Request, StageResult, Usage,
)
from .master_corrections import inspect
from .master_store import Store, digest, encoded
from .provider_ledger import AuthorizationMeter, ExecutionLedger, Gateway, ProviderDenied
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
    # Hybrid executions can reopen an accepted artifact and regenerate only its dependents.
    "verified": {"correction_required", "invalidated"},
    "verified_fallback": {"correction_required", "invalidated"},
    "failed": {"invalidated"},
    "blocked": {"invalidated"},
    "waiting_review": {"invalidated"},
    "invalidated": {"ready", "blocked", "cancelled"},
}
VERIFIED = {"verified", "verified_fallback"}
RECOVERABLE = {"selection", "instruction", "presentation", "static", "interactive", "assessment", "narration"}
# An agent left these gaps. Source conflicts, injection and missing evidence stay with a human reviewer.
REPAIRABLE_REVIEW = {"unresolved_selection", "mandatory_teaching_omitted", "no_verified_teaching"}
CONTENT_PACKAGES = ("assessment", "core", "first_stage", "ingestion", "prompt_engine", "shadow", "validation",
                    "voice_generator/src/core", "voice_generator/src/voice_engine")


def _content_files():
    """Every file that can change what an agent produces, relative to `src`. Whole folders, so none is forgotten."""
    root = Path(__file__).parents[1]
    found = {file.relative_to(root).as_posix() for package in CONTENT_PACKAGES
             for file in (root / package).rglob("*") if file.suffix in {".py", ".json"}}
    found.update(("api/main.py", *(f"ppt_builder/{name}.py" for name in ("__init__", "composition", "operational_wording"))))
    found.update(f"../templates/categories/{file.name}" for file in (root.parent / "templates/categories").glob("*.json"))
    return tuple(sorted(found))


BUILD_FILES = _content_files()


def candidate():
    """Fingerprint of the code that decides content. Stored results and a live authorization belong to exactly one.

    Line endings are ignored, so the same commit has the same fingerprint on Windows and Linux.
    """
    folder = Path(__file__).parents[1]
    return digest([[file, sha256((folder / file).read_bytes().replace(b"\r\n", b"\n")).hexdigest()] for file in BUILD_FILES])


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
    if request.version in {"1.1", "1.2", "1.3"}:
        registry = (*CAPABILITIES[:-1], Capability(stage="narration",roles=(6,),version="1.1",
                    contract="Verified shadow narration 1.0",policy="Slide evidence, speech and draft gates",
                    dependencies=("presentation",)),
                    Capability(stage="audio",roles=(6,),version="1.1",contract="Verified shadow WAV manifest",
                               dependencies=("narration",),policy="Explicit local synthesis and audio lineage"))
    if request.version in {"1.2", "1.3"}:
        dependency = {"sop_knowledge": "source", "training_selection": "selection",
                      "instructional_design": "instruction"}[request.assessment_scope]
        assessment = Capability(stage="assessment", roles=(7,), version=request.version,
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
        if request.version in {"1.2", "1.3"}:
            settings["scope"] = request.assessment_scope
    elif cap.stage in {"selection","instruction","presentation"}:
        settings = {"import": identity.get(cap.stage)}
    if request.hybrid:
        agent = "first_stage" if cap.stage == "source" else cap.stage
        settings = dict(settings, ai=agent in request.ai, **({"category": request.category} if agent == "first_stage" else {}))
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
        self.producer = candidate()

    def run(self, request, inputs, *, execution_id=None, cancelled=lambda: False, advisory=None, access=None):
        # Copy caller-owned mutable models and JSON before taking any identity.
        inputs = Inputs(package=inputs.package.model_copy(deep=True) if inputs.package else None,
                        pdf=inputs.pdf, pptx=inputs.pptx,
                        **{field: deepcopy(getattr(inputs,field))
                           for field in ("blueprint","selection","instruction","presentation","first_stage","narration_json")})
        request = request.model_copy(deep=True)
        run_id = execution_id or uuid4()
        with self.store.lock(run_id):
            return self._run(run_id, request, inputs, cancelled, advisory, access)

    def _gateway(self, run_id, request, inputs, cancelled, access):
        """Open the shared ledger. Live transport needs a matching written authorization first."""
        if not request.ai:
            return None
        if access is None:
            raise ProviderDenied("provider_access_required")
        meter = None
        if access.kind == "live":
            if request.mode != "staging" or access.authorization is None or access.meter is None:
                raise ProviderDenied("live_authorization_required")
            access.authorization.check(candidate=self.producer, documents=[
                value for key, value in _fingerprint(inputs).items() if value and key != "first_stage"])
            limits = access.authorization.budget
            if any(getattr(request.provider_budget, key) > getattr(limits, key) for key in type(limits).model_fields):
                raise ProviderDenied("request_exceeds_live_authorization")
            meter = AuthorizationMeter(access.meter, access.authorization)
        path = self.store.contained(self.store.run(run_id) / "provider-ledger.json")
        return Gateway(access, ExecutionLedger(path, request.provider_budget, access.kind, meter, cancelled))

    def _run(self, run_id, request, inputs, cancelled, advisory, access=None):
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
        gateway = self._gateway(run_id, request, inputs, cancelled, access)
        corrections = list(previous.corrections) if previous else []
        retained = {}
        if request.hybrid and reusable and (old := reusable.stages.get("narration")) and old.artifact:
            try:
                retained["narration"] = self.store.artifact(reusable.id, old.artifact.digest)
            except (OSError, ValueError):
                pass
        adapters = Adapters(inputs, request, gateway, retained)
        independent = any(v is not None for v in (inputs.pptx, inputs.blueprint, inputs.narration_json))

        def values_for(cap):
            return {dep.stage: settled[dep.stage] for dep in ordered_capabilities(plan.stages, cap.dependencies)}

        def dependents(stage):
            return tuple(c.stage for c in plan.stages
                         if stage in {n.stage for n in ordered_capabilities(plan.stages, c.dependencies)})

        def record(owner, detected_by, code, mechanism, **details):
            corrections.append(Correction(sequence=len(corrections) + 1, owner=owner, detected_by=detected_by,
                                          code=code, mechanism=mechanism, **details))

        def checkpoint():
            delivered = tuple(key for key in plan.outputs if key in settled)
            is_cancelled = any(row.state == "cancelled" for row in states.values())
            finished = all(row.state not in {"pending","ready","running","validating","correction_required","correcting","invalidated"}
                           for row in states.values())
            status = ("cancelled" if is_cancelled else "running" if not finished else
                      "verified" if len(delivered)==len(plan.outputs) else "partial" if delivered else "blocked")
            approval = (settled["source"]["package"]["review_status"]["approval_status"]
                        if "source" in settled else "UNVERIFIED")
            provider = gateway.ledger.report() if gateway else ProviderReport()
            spent = used.model_copy(update={"paid_requests": provider.requests if provider.transport == "live" else 0})
            report = Execution(id=run_id,request=request,plan=plan,input_fingerprint=identity,stages=states.copy(),
                               usage=spent,delivered=delivered,status=status,approval=approval,mode=request.mode,
                               version="1.1" if request.hybrid else "1.0",corrections=tuple(corrections),provider=provider)
            self.store.save(run_id,report.model_dump(mode="json"))
            return report

        # Preserve unvisited accepted checkpoint records while the resumed prefix is revalidated.
        if previous:
            states.update(previous.stages)
        if not previous:
            checkpoint()

        def execute(cap):
            nonlocal used
            stage = cap.stage
            row = states[stage] if states[stage].state == "invalidated" else StageResult()
            states[stage] = row
            start = perf_counter()
            if cancelled():
                states[stage] = _transition(row,"cancelled")
                checkpoint()
                return
            if any(dep not in settled for dep in cap.dependencies):
                states[stage] = _transition(row,"blocked",findings=(_finding(stage,"missing_verified_dependency"),))
                checkpoint()
                return
            values = values_for(cap)
            parents = tuple(artifacts[key].digest for key in cap.dependencies)
            compatibility = _compatibility(cap, request, input_ids, parents, self.producer, independent)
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
                    if request.hybrid and (repaired := attempt_restore(stage, provided, values)):
                        value, selected = repaired[0], "verified_import"
                        record(stage, stage, "import_validation_failed", "deterministic_restoration",
                               scope=repaired[1], after=digest(value), revalidated=True)
                else:
                    value, selected = provided, "verified_import"
            if selected:
                row = _transition(row,"validating",reuse=selected)
            else:
                attempts = 0
                local = False
                while used.stage_attempts < request.budget.stage_attempts:
                    attempts += 1
                    used = used.model_copy(update={"stage_attempts":used.stage_attempts+1})
                    states[stage] = row = _transition(row,"running",attempts=attempts)
                    checkpoint()
                    try:
                        candidate = adapters.invoke(stage,values,local=True) if local else adapters.invoke(stage,values)
                        if cancelled():
                            row = _transition(row,"cancelled")
                            break
                        row = _transition(row,"validating")
                        try:
                            adapters.verify(stage,candidate,values)
                        except (ValueError, KeyError, TypeError) as exc:
                            code = exc.code if isinstance(exc, ReviewRequired) else "stage_validation_rejected"
                            repaired = (attempt_restore(stage, candidate, values)
                                        if request.hybrid and stage in RECOVERABLE
                                        and used.correction_attempts < request.budget.correction_attempts
                                        and (not isinstance(exc, ReviewRequired) or code in REPAIRABLE_REVIEW) else None)
                            if repaired is None:
                                raise
                            used = used.model_copy(update={"correction_attempts":used.correction_attempts+1})
                            before = self.store.save_artifact(run_id, candidate)
                            candidate = repaired[0]
                            record(stage, stage, code, "deterministic_restoration", scope=repaired[1], before=before,
                                   after=digest(candidate), revalidated=True)
                            row = row.model_copy(update={"findings": (*row.findings, _finding(stage, code, exc, (stage,)))})
                        for note in adapters.notes:
                            record(stage, stage, note.code, note.mechanism, scope=note.scope, revalidated=True)
                        value = candidate
                        break
                    except ReviewRequired as exc:
                        row = _transition(row,"waiting_review",findings=(*row.findings,_finding(stage,exc.code,exc)))
                        break
                    except (ValueError, KeyError, TypeError) as exc:
                        repair = (row.state=="validating" and stage in RECOVERABLE and attempts==1
                                  and used.correction_attempts < request.budget.correction_attempts
                                  and used.stage_attempts < request.budget.stage_attempts)
                        descendants = dependents(stage)
                        local = request.hybrid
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

        def attempt_restore(stage, candidate, values):
            """Rebuild the faulty scope and accept it only after the owner's own gate passes."""
            try:
                repaired, scope = adapters.restore(stage, candidate, values)
                adapters.verify(stage, repaired, values)
            except Exception:
                return None
            return (repaired, scope) if digest(repaired) != digest(candidate) else None

        def reconcile(problem):
            """Correct the owning agent, then regenerate only the artifacts that depended on it."""
            nonlocal used
            owner, cap = problem.owner, next(c for c in plan.stages if c.stage == problem.owner)
            before = states[owner].artifact.digest
            affected = tuple(stage for stage in dependents(owner) if stage in settled)
            # These stages stopped because of the faulty input. They run again once it is corrected.
            stopped = tuple(stage for stage in dependents(owner)
                            if stage not in settled and states[stage].state in {"failed", "blocked", "waiting_review"})
            finding = Finding(stage=owner, validator="integrated_output_gate", code=problem.code,
                              correction_owner=owner if owner in RECOVERABLE | {"audio"} else None, scope=(owner, *affected))
            row = _transition(states[owner], "correction_required", findings=(*states[owner].findings, finding))
            repaired = None
            if finding.correction_owner and used.correction_attempts < request.budget.correction_attempts:
                used = used.model_copy(update={"correction_attempts": used.correction_attempts + 1})
                states[owner] = row = _transition(row, "correcting")
                checkpoint()
                repaired = attempt_restore(owner, settled[owner], values_for(cap))
            settled.pop(owner)
            previous_ref = artifacts.pop(owner)
            if repaired is None:
                states[owner] = _transition(row, "failed")
                stopped = ()
            else:
                ref = previous_ref.model_copy(update={"digest": self.store.save_artifact(run_id, repaired[0])})
                row = _transition(_transition(row, "running"), "validating")
                states[owner] = _transition(row, "verified_fallback", artifact=ref)
                settled[owner], artifacts[owner] = self.store.artifact(run_id, ref.digest), ref
            affected = tuple(c.stage for c in plan.stages if c.stage in affected or c.stage in stopped)
            for stage in affected:
                settled.pop(stage, None)
                artifacts.pop(stage, None)
                states[stage] = _transition(states[stage], "invalidated", artifact=None, reuse=None)
            checkpoint()
            for dependent in plan.stages:
                if dependent.stage in affected:
                    execute(dependent)
            record(owner, problem.detected_by, problem.code,
                   "deterministic_restoration" if repaired else "human_review",
                   scope=repaired[1] if repaired else problem.scope, before=before,
                   after=states[owner].artifact.digest if repaired else None, invalidated=affected,
                   regenerated=tuple(stage for stage in affected if stage in settled),
                   preserved=tuple(c.stage for c in plan.stages
                                   if c.stage in settled and c.stage != owner and c.stage not in affected),
                   revalidated=repaired is not None)

        for cap in plan.stages:
            execute(cap)
        if request.hybrid:
            # Each pass corrects or withdraws one owner, so the number of capabilities bounds the loop.
            for _ in plan.stages:
                if cancelled() or not settled:
                    break
                nodes = {c.stage: c for c in plan.stages}
                problem = inspect(settled, plan, lambda stage: adapters.verify(stage, settled[stage], values_for(nodes[stage])))
                if problem is None:
                    break
                reconcile(problem)
        return checkpoint()
