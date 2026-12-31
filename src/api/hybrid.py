"""Workbench access to the seven-agent hybrid. Legacy mode, the default, leaves every route here switched off."""
from base64 import b64decode
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
from shutil import rmtree
from threading import Event, Lock
from time import sleep
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.api.branding_settings import branding_for_prompt, get_branding_owner
from src.api.main import _sanitize_upload_filename
from src.branding.schemas import BrandingSnapshot
from src.core.config import Settings, get_settings
from src.core.schemas import SUBCATEGORY_NAMES, IntermediateJSONPackage, SubcategoryCode
from src.shadow.master import Inputs, Master, Request, RoutingRequired, candidate
from src.shadow.master_contracts import Execution, Output
from src.shadow.provider_ledger import LiveAuthorization, ProviderAccess, ProviderDenied
from src.assessment.shadow import Scope
from src.voice_generator.src.voice_engine.shadow_audio import AudioOptions
from src.voice_generator.src.voice_engine.shadow_narration import Lesson, NarrationOptions, certified_options

logger = logging.getLogger(__name__)
MAX_UPLOAD = 50 * 1024 * 1024
MAX_ACTIVE, MAX_WAITING = 2, 8
AGENTS = ("first_stage", "selection", "instruction", "presentation", "narration", "assessment")
VERIFIED = {"verified", "verified_fallback"}
PRIVATE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
SIGNATURES = {"pdf": b"%PDF-", "pptx": b"PK\x03\x04"}
STEPS = {"source": "Read and check the SOP", "selection": "Choose what to teach", "instruction": "Design the lesson",
         "presentation": "Plan the slides", "static": "Write the static prompt", "interactive": "Write the interactive prompt",
         "narration": "Write the narration", "assessment": "Draft the assessment", "audio": "Create the audio"}
OUTPUTS = {"static": "Static PowerPoint prompt", "interactive": "Interactive PowerPoint prompt",
           "narration": "Narration script", "audio": "Narration audio", "assessment": "Draft assessment"}
REASONS = {
    "pdf_unreadable": "This PDF could not be read. Check that it opens and has no password.",
    "pdf_has_no_readable_text": "This PDF has no selectable text. Upload a text version of the SOP.",
    "document_category_required": "Choose the SOP category, then start again.",
    "classification_unavailable_choose_category": "The category could not be identified. Choose it, then start again.",
    "document_outside_verified_categories": "This document does not match a supported SOP category.",
    "document_control_metadata_requires_review": "The SOP ID, title, revision or department could not be confirmed from the cover page.",
    "document_not_approved_for_training": "This SOP is not approved for training, or its cover page names no approver or approval date. Upload the approved revision.",
    "source_grounding_requires_review": "Some statements could not be matched to the PDF. A reviewer needs to check the source.",
    "source_conflict": "The SOP contains statements that contradict each other. The SOP owner needs to resolve them.",
    "untrusted_source_instruction": "The SOP contains text written as instructions to an AI tool. A reviewer needs to check it.",
    "incompatible_instructional_design": "Questions based on the lesson need the original PDF. Upload the PDF, or base the questions on the SOP.",
    "audio_synthesis_failed": "The local voice could not create audio. The narration script is still available.",
    "missing_verified_dependency": "Not created because an earlier step needs attention.",
    "stage_budget_denied": "The run reached its processing limit before this step.",
    "live_authorization_required": "AI processing has not been authorized for this run.",
    "live_authorization_candidate_changed": "The application changed after AI processing was authorized. A new authorization is needed.",
    "live_authorization_expired": "The authorization for AI processing has expired.",
    "document_not_authorized_for_transmission": "This document is not authorized to be sent to the AI model.",
    "routing_required": "These outputs cannot be created from this file.",
    "invalid_input": "This file does not match the required format.",
}
WITHHELD = "This output did not pass its checks, so it was withheld. A reviewer needs to look at the run report."


class StartOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outputs: tuple[Output, ...] = Field(min_length=1)
    category: SubcategoryCode | None = None
    assessment_scope: Scope | None = None
    assessment_count: int | None = Field(None, ge=1, le=100)
    voice: str | None = Field(None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$")
    use_ai: bool = False


class Changes(BaseModel):
    """What to change in a finished run. Everything that stays compatible is reused."""
    model_config = ConfigDict(extra="forbid")
    outputs: tuple[Output, ...] | None = Field(None, min_length=1)
    narration_edits: dict[str, str] = Field(default_factory=dict, max_length=200)
    assessment_count: int | None = Field(None, ge=1, le=100)
    voice: str | None = Field(None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$")


class Record(BaseModel):
    """What a run needs to resume after a restart. Client filenames are labels, never paths."""
    id: UUID
    created_at: datetime
    filename: str
    kind: Literal["pdf", "json", "pptx"]
    upload: str = Field(pattern=r"^[a-f0-9]{64}$")
    request: Request
    parent: UUID | None = None
    error: str | None = None


@dataclass
class Job:
    cancel: Event = field(default_factory=Event)
    future: Future | None = None


_pool = ThreadPoolExecutor(max_workers=MAX_ACTIVE, thread_name_prefix="hybrid")
_jobs: dict[tuple[Path, UUID], Job] = {}
_lock = Lock()


def _stop_all():
    with _lock:
        for job in _jobs.values():
            job.cancel.set()


hybrid_routes = APIRouter(prefix="/workbench/hybrid", tags=["Hybrid training"], on_shutdown=[_stop_all])


def _enabled(settings: Settings = Depends(get_settings)) -> Settings:
    if settings.hybrid_mode == "production_hybrid":
        raise HTTPException(403, "Hybrid production use has not been authorized.")
    if settings.hybrid_mode == "legacy":
        raise HTTPException(404, "Hybrid training is switched off.")
    return settings


def _workspace(owner: str = Depends(get_branding_owner), settings: Settings = Depends(_enabled)) -> Path:
    root = Path(settings.hybrid_workspace).resolve() / owner[:40]
    (root / "uploads").mkdir(parents=True, exist_ok=True)
    (root / "requests").mkdir(exist_ok=True)
    return root


def _authorization(settings):
    """Return live access and an empty reason, or no access and why. Reading this makes no request."""
    if settings.hybrid_mode != "staging":
        return None, "AI processing is available only in staging."
    if not settings.hybrid_authorization_path:
        return None, "AI processing has not been authorized. Runs use the verified offline process."
    try:
        approval = LiveAuthorization.model_validate_json(Path(settings.hybrid_authorization_path).read_bytes())
    except (OSError, ValidationError):
        return None, "The AI authorization file is missing or invalid."
    if not settings.llm_api_key.strip():
        return None, "AI processing needs a configured model key."
    meter = Path(settings.hybrid_workspace).resolve() / "authorizations"
    meter.mkdir(parents=True, exist_ok=True)
    return ProviderAccess(settings, authorization=approval, meter=meter), ""


def _write(path, record):
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    temporary.write_text(record.model_dump_json(), "utf-8")
    for attempt in range(20):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            # Windows refuses to replace a file while another request reads it.
            if attempt == 19:
                raise
            sleep(0.05)


def _record(root, run_id):
    try:
        return Record.model_validate_json((root / "requests" / f"{run_id.hex}.json").read_bytes())
    except FileNotFoundError as exc:
        raise HTTPException(404, "This run is not in your workspace.") from exc


def _inputs(root, record):
    data = (root / "uploads" / record.upload).read_bytes()
    if sha256(data).hexdigest() != record.upload:
        raise ValueError("The stored upload changed")
    if record.kind != "json":
        return Inputs(**{record.kind: data})
    value = json.loads(data.decode("utf-8-sig"))
    package = value.get("intermediate_package", value)
    imports = {key: value[key] for key in ("selection", "instruction", "presentation")
               if "intermediate_package" in value and isinstance(value.get(key), dict)}
    return Inputs(package=IntermediateJSONPackage.model_validate(package), **imports)


def _work(root, record, settings, job):
    problem = None
    try:
        access = _authorization(settings)[0] if record.request.ai else None
        Master(root).run(record.request, _inputs(root, record), execution_id=record.id,
                         cancelled=job.cancel.is_set, access=access)
    except RoutingRequired:
        problem = "routing_required"
    except ProviderDenied as exc:
        problem = str(exc)
    except (ValueError, KeyError, TypeError):
        problem = "invalid_input"
    except Exception as exc:
        # Log the kind of failure only. Messages can quote SOP text.
        logger.error("Hybrid run %s stopped: %s", record.id, type(exc).__name__)
        problem = "unexpected"
    path = root / "requests" / f"{record.id.hex}.json"
    if path.exists():
        _write(path, record.model_copy(update={"error": problem}))


def _start(root, record, settings):
    key = (root, record.id)
    with _lock:
        for old in [item for item, job in _jobs.items() if job.future.done()]:
            del _jobs[old]
        if key in _jobs:
            raise HTTPException(409, "This run is already in progress.")
        if len(_jobs) >= MAX_ACTIVE + MAX_WAITING or sum(item[0] == root for item in _jobs) >= 3:
            raise HTTPException(429, "Other runs are still in progress. Try again when one finishes.", {"Retry-After": "30"})
        _write(root / "requests" / f"{record.id.hex}.json", record)
        job = _jobs[key] = Job()
        job.future = _pool.submit(_work, root, record, settings, job)


def _job(root, run_id):
    with _lock:
        job = _jobs.get((root, run_id))
    return job if job and not job.future.done() else None


def _execution(root, run_id):
    if not (root / ".training-shadow-v4").is_dir():
        return None
    data = Master(root).store.read(run_id)
    return Execution.model_validate(data) if data else None


def _reason(findings):
    found = next((row for row in reversed(findings) if row.code in REASONS), None)
    places = [text for text in found.evidence_ids if text.startswith("section ")] if found else []
    return (REASONS[found.code] if found else WITHHELD) + (f" See {'; '.join(places)}." if places else "")


FILES = {
    "static": (("static-prompt.md", "Static prompt"),), "interactive": (("interactive-prompt.md", "Interactive prompt"),),
    "narration": (("narration-script.md", "Narration script"),),
    "assessment": (("learner-quiz.json", "Learner quiz"), ("answer-key.json", "Answer key for reviewers")),
    "audio": (("narration.wav", "Narration audio"), ("audio-manifest.json", "Slide timing")),
}


def _view(root, record):
    """Describe a run in plain terms. Corrected problems are counted, and only open ones ask for attention."""
    job, run = _job(root, record.id), _execution(root, record.id)
    base = f"/workbench/hybrid/runs/{record.id}"
    states = {stage: row.state for stage, row in run.stages.items()} if run else {}
    if job:
        status = "stopping" if job.cancel.is_set() else "running" if run else "waiting"
    elif record.error:
        status = "stopped"
    else:
        status = {"verified": "complete", "running": "interrupted", None: "interrupted"}.get(
            run.status if run else None, run.status if run else "interrupted")
    steps = []
    for stage in (cap.stage for cap in run.plan.stages) if run else ():
        row = run.stages[stage]
        state = ("done" if row.state in VERIFIED else "stopped" if row.state == "cancelled" else
                 "attention" if row.state in {"waiting_review", "failed", "blocked"} else
                 "waiting" if row.state in {"pending", "invalidated"} or not job else "running")
        steps.append(dict(id=stage, label=STEPS[stage], state=state, reused=bool(row.reuse) and row.reuse != "verified_import"))
    outputs = []
    for output in record.request.outputs:
        ready = bool(run and output in run.delivered)
        findings = list(run.stages[output].findings) if run and output in run.stages else []
        if findings and findings[-1].code == "missing_verified_dependency":
            findings = [finding for cap in run.plan.stages for finding in run.stages[cap.stage].findings
                        if cap.stage != output and run.stages[cap.stage].state not in VERIFIED
                        and finding.code != "missing_verified_dependency"] or findings
        waiting = not ready and (job is not None or states.get(output) in {None, "pending", "cancelled", "invalidated"})
        outputs.append(dict(
            id=output, label=OUTPUTS[output], state="ready" if ready else "waiting" if waiting else "attention",
            reason=None if ready or waiting else _reason(findings),
            files=[dict(name=name, label=label, url=f"{base}/files/{name}") for name, label in FILES[output]] if ready else []))
    provider = run.provider if run else None
    return dict(
        id=str(record.id), filename=record.filename, created_at=record.created_at, status=status, parent=record.parent,
        problem=REASONS.get(record.error, "The run stopped unexpectedly. Try again.") if record.error else None,
        steps=steps, outputs=outputs, corrections=sum(row.revalidated for row in run.corrections) if run else 0,
        branding=dict(logo=logo.model_dump(mode="json") if (logo := record.request.branding and record.request.branding.logo) else None,
                      warnings=[]),
        approval=run.approval if run else None, used_ai=bool(record.request.ai),
        requests=provider.requests if provider and provider.transport == "live" else 0,
        can_resume=not job and status in {"interrupted", "cancelled"},
        report_url=f"{base}/files/run-report.json" if run and not job else None)


@hybrid_routes.get("/status")
def hybrid_status(settings: Settings = Depends(get_settings)) -> dict:
    enabled = settings.hybrid_mode in {"shadow", "staging"}
    access, reason = _authorization(settings) if enabled else (None, "")
    if access is not None:
        try:
            access.authorization.check(candidate=candidate(), documents=access.authorization.documents)
        except ProviderDenied as exc:
            access, reason = None, REASONS.get(str(exc), "AI processing is not available.")
    return dict(mode=settings.hybrid_mode, enabled=enabled, ai_available=access is not None, ai_reason=reason,
                categories=SUBCATEGORY_NAMES, outputs=OUTPUTS, max_upload_bytes=MAX_UPLOAD)


@hybrid_routes.post("/runs", status_code=202)
def start_run(
    file: UploadFile = File(...), options: str = Form(..., max_length=4000),
    branding: BrandingSnapshot | None = Depends(branding_for_prompt),
    root: Path = Depends(_workspace), settings: Settings = Depends(_enabled),
) -> dict:
    try:
        chosen = StartOptions.model_validate_json(options)
    except ValidationError as exc:
        raise HTTPException(422, "Choose valid output settings.") from exc
    filename = _sanitize_upload_filename(file.filename)[:180]
    kind = filename.rsplit(".", 1)[-1].lower()
    if kind not in {"pdf", "json", "pptx"}:
        raise HTTPException(422, "Upload an SOP PDF, an Intermediate JSON file or a PowerPoint file.")
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "This file is larger than 50 MB.")
    if kind in SIGNATURES and not data.startswith(SIGNATURES[kind]):
        raise HTTPException(422, f"This file is not a readable {kind.upper()}.")
    if kind == "pptx" and set(chosen.outputs) - {"narration", "audio"}:
        raise HTTPException(422, "A PowerPoint file can be used for narration and audio only.")
    if chosen.use_ai:
        access, reason = _authorization(settings)
        if access is None:
            raise HTTPException(403, reason)
    scope = chosen.assessment_scope or ("instructional_design" if kind == "pdf" else "sop_knowledge")
    try:
        request = Request(
            version="1.3", mode=settings.hybrid_mode, outputs=chosen.outputs, category=chosen.category,
            assessment_scope=scope, assessment_count=chosen.assessment_count, branding=branding,
            allow_draft=settings.allow_unapproved_draft_review, max_per_slide=min(5, settings.max_requirements_per_slide),
            audio=_audio(chosen.voice) if "audio" in chosen.outputs else None,
            ai=(AGENTS if kind == "pdf" else AGENTS[1:] if kind == "json" else ("narration",)) if chosen.use_ai else (),
            provider_budget=access.authorization.budget if chosen.use_ai else None)
    except ValidationError as exc:
        raise HTTPException(422, "Choose each output once.") from exc
    digest = sha256(data).hexdigest()
    record = Record(id=uuid4(), created_at=datetime.now(timezone.utc), filename=filename, kind=kind, upload=digest,
                    request=request)
    target = root / "uploads" / digest
    if not target.exists():
        temporary = target.with_suffix(f".{uuid4().hex}.tmp")
        temporary.write_bytes(data)
        temporary.replace(target)
    if kind == "json":
        try:
            _inputs(root, record)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            _discard_upload(root, digest)
            raise HTTPException(422, "Choose a validated Intermediate JSON file.") from exc
    _start(root, record, settings)
    return _view(root, record)


def _audio(voice):
    return AudioOptions(voice=voice, max_segments=60, max_characters=30000)


def _records(root):
    found = []
    for path in (root / "requests").glob("*.json"):
        try:
            found.append(Record.model_validate_json(path.read_bytes()))
        except (OSError, ValidationError):
            continue
    return sorted(found, key=lambda item: item.created_at, reverse=True)


def _discard_upload(root, digest):
    if not any(item.upload == digest for item in _records(root)):
        (root / "uploads" / digest).unlink(missing_ok=True)


@hybrid_routes.get("/runs")
def list_runs(root: Path = Depends(_workspace)) -> JSONResponse:
    rows = [dict(id=str(item.id), filename=item.filename, created_at=item.created_at.isoformat(),
                 status=_view(root, item)["status"]) for item in _records(root)[:20]]
    return JSONResponse(rows, headers=PRIVATE)


@hybrid_routes.get("/runs/{run_id}")
def get_run(run_id: UUID, response: Response, root: Path = Depends(_workspace)) -> dict:
    response.headers.update(PRIVATE)
    return _view(root, _record(root, run_id))


@hybrid_routes.post("/runs/{run_id}/cancel", status_code=202)
def cancel_run(run_id: UUID, root: Path = Depends(_workspace)) -> dict:
    record, job = _record(root, run_id), _job(root, run_id)
    if job is None:
        raise HTTPException(409, "This run is not in progress.")
    job.cancel.set()
    return _view(root, record)


@hybrid_routes.post("/runs/{run_id}/resume", status_code=202)
def resume_run(run_id: UUID, root: Path = Depends(_workspace), settings: Settings = Depends(_enabled)) -> dict:
    record = _record(root, run_id)
    if not _view(root, record)["can_resume"]:
        raise HTTPException(409, "This run has nothing to resume.")
    _start(root, record.model_copy(update={"error": None}), settings)
    return _view(root, record)


@hybrid_routes.post("/runs/{run_id}/changes", status_code=202)
def change_run(run_id: UUID, changes: Changes, root: Path = Depends(_workspace),
               settings: Settings = Depends(_enabled)) -> dict:
    """Start a new run that reuses every compatible verified artifact of this one."""
    old = _record(root, run_id)
    if _job(root, run_id):
        raise HTTPException(409, "Wait for this run to finish first.")
    outputs = changes.outputs or old.request.outputs
    narration = old.request.narration or NarrationOptions()
    if changes.narration_edits:
        narration = narration.model_copy(update={"edits": {**narration.edits, **changes.narration_edits}})
    values = dict(old.request.model_dump(), reuse=run_id, outputs=outputs,
                  narration=narration if narration != NarrationOptions() else None,
                  audio=_audio(changes.voice or (old.request.audio.voice if old.request.audio else None))
                  if "audio" in outputs else None,
                  assessment_count=changes.assessment_count or old.request.assessment_count)
    try:
        request = Request.model_validate(values)
    except ValidationError as exc:
        raise HTTPException(422, "These changes are not valid for this run.") from exc
    record = old.model_copy(update=dict(id=uuid4(), created_at=datetime.now(timezone.utc), request=request,
                                        parent=run_id, error=None))
    _start(root, record, settings)
    return _view(root, record)


@hybrid_routes.delete("/runs/{run_id}", status_code=204)
def delete_run(run_id: UUID, root: Path = Depends(_workspace)) -> Response:
    record = _record(root, run_id)
    if _job(root, run_id):
        raise HTTPException(409, "Stop this run before deleting it.")
    folder = Master(root).store.run(run_id)
    (root / "requests" / f"{run_id.hex}.json").unlink()
    if folder.is_dir():
        rmtree(folder)
    _discard_upload(root, record.upload)
    return Response(status_code=204)


def _artifact(root, run_id, stage):
    run = _execution(root, _record(root, run_id).id)
    if run is None or stage not in run.delivered or _job(root, run_id):
        raise HTTPException(404, "This output is not available.")
    try:
        return Master(root).store.artifact(run_id, run.stages[stage].artifact.digest)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "This output failed its integrity check. Run it again.") from exc


@hybrid_routes.get("/runs/{run_id}/narration")
def narration_options(run_id: UUID, root: Path = Depends(_workspace)) -> JSONResponse:
    """Each slide's script with the alternatives that keep every source fact."""
    script = _artifact(root, run_id, "narration")
    lesson = Lesson.model_validate(script["lesson"])
    rows = [dict(slide_id=slide.id, number=slide.number, title=slide.title, text=row["text"],
                 seconds=round(row["estimated_seconds"]),
                 options=list(dict.fromkeys([row["text"], *certified_options(
                     slide, include_notice=slide.number == lesson.slides[0].number).values()])))
            for slide, row in zip(lesson.slides, script["segments"], strict=True)]
    return JSONResponse(rows, headers=PRIVATE)


def _text(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode()


@hybrid_routes.get("/runs/{run_id}/files/{name}")
def download_file(run_id: UUID, name: str, root: Path = Depends(_workspace)) -> Response:
    if name == "run-report.json":
        run = _execution(root, _record(root, run_id).id)
        if run is None or _job(root, run_id):
            raise HTTPException(404, "This output is not available.")
        content, media = _text(run.model_dump(mode="json")), "application/json"
    else:
        stage = next((stage for stage, files in FILES.items() if name in {item for item, _ in files}), None)
        if stage is None:
            raise HTTPException(404, "This output is not available.")
        value = _artifact(root, run_id, stage)
        if stage in {"static", "interactive"}:
            content, media = value["prompt"].encode(), "text/markdown; charset=utf-8"
        elif stage == "narration":
            titles = {slide["id"]: slide["title"] for slide in value["lesson"]["slides"]}
            content = "\n\n".join(["# Narration script (draft for review)", *(
                f"## Slide {row['number']}: {titles[row['slide_id']]}\n\n{row['text']}" for row in value["segments"])]).encode()
            media = "text/markdown; charset=utf-8"
        elif name == "learner-quiz.json":
            content, media = _text({"status": value["status"], **value["learner_quiz"]}), "application/json"
        elif name == "answer-key.json":
            content, media = _text({"status": value["status"], **value["answer_key"]}), "application/json"
        elif name == "narration.wav":
            content, media = b64decode(value["combined"]["wav"]), "audio/wav"
        else:
            manifest = {**value, "combined": {k: v for k, v in value["combined"].items() if k != "wav"},
                        "segments": [{k: v for k, v in row.items() if k != "wav"} for row in value["segments"]]}
            content, media = _text(manifest), "application/json"
    stem = re.sub(r"[^A-Za-z0-9-]+", "_", _record(root, run_id).filename.rsplit(".", 1)[0])[:80].strip("_") or "SOP"
    return Response(content, media_type=media, headers={
        **PRIVATE, "Content-Disposition": f'attachment; filename="{stem}_{name}"'})
