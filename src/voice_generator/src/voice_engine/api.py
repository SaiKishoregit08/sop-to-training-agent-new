"""Standalone FastAPI backend for the Voice, Animation and Avatar Engine (Phase 1 / Phase 2.1)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import monotonic, perf_counter
from typing import AsyncIterator, Callable, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from ..core.config import Settings, get_settings
from ..core.schemas import SourceCitation, StrictContractModel
from .audio import ffmpeg_available
from .blueprint import DRAFT_WATERMARK_BANNER, VoiceEligibilityError, normalize_external_blueprint
from .contracts import (
    AudioTimingManifest,
    BlueprintVoiceRequest,
    NarrationInputRequest,
    NarrationManifest,
    NarrationRevalidateRequest,
    PlainTextVoiceRequest,
    PresenterNarrationPlan,
    PronunciationEntry,
    SlideBlueprint,
    VoiceErrorResponse,
    VoiceOption,
    VoiceValidationIssue,
    VoiceValidationReport,
)
from .narrator import (
    VoiceGateError,
    VoiceNarrationConfigurationError,
    VoiceNarrationProviderError,
    build_narration_for_external_blueprint,
    revalidate_edited_narration,
)
from .narrated_powerpoint import build_narrated_powerpoint
from .providers import TTSProvider, TTSProviderError, create_tts_provider, discover_voices
from .presentation import (
    MAX_UPLOAD,
    PresentationOutline,
    PresentationPreview,
    PresentationPreviewOptions,
    PresentationSynthesisOptions,
    attach_approved_sop,
    iter_presentation_preview,
    prepare_presentation_audio,
    preview_presentation,
    read_presentation,
    validate_presentation_preview,
)
from .service import (
    VoiceGenerationResult,
    _sanitize_stem,
    build_voice_bundle_zip,
    regenerate_job_segment,
    synthesize_narration_json,
    synthesize_plain_text,
    synthesize_slide_blueprint,
    synthesize_from_internal_blueprint,
)

voice_app = FastAPI(
    title="Voice, Animation and Avatar Engine",
    version="1.0.0",
    description="Standalone Phase 1 (Phase 2.1) Narration and Voice Generation Engine API.",
)
# Alias `app` so `uvicorn src.voice_engine.api:app --port 8001` also works seamlessly.
app = voice_app
voice_routes = APIRouter()
SAMPLE_DIR = Path(__file__).resolve().parents[2] / "samples" / "contracts"
SAMPLES = {
    "narration": "sample_narration_request.json",
    "blueprint": "sample_slide_blueprint_request.json",
    "visual-blueprint": "sample_slide_blueprint_multislide_visual.json",
}


class VoiceHealthResponse(StrictContractModel):
    """Standalone voice engine health and capability posture."""

    status: Literal["ok"]
    service: str
    version: str
    default_provider: str
    default_voice: str
    default_speed: float
    ffmpeg_available: bool
    llm_configured: bool


class NarrationPreviewSegment(StrictContractModel):
    """Single unsynthesized instructor narration preview segment."""

    segment_id: str
    slide_id: str
    slide_number: int
    target_element_id: str | None
    script_raw: str
    script_spoken: str
    req_ids: list[str]
    source_citations: list[SourceCitation]
    pronunciation_entries: list[PronunciationEntry]
    presenter_plan: PresenterNarrationPlan | None = None
    instructor_review: str | None = None


class NarrationPreviewResponse(StrictContractModel):
    """Preview narration output before audio synthesis."""

    presentation_id: str
    blueprint_id: str
    watermark_banner: str
    validation_report: VoiceValidationReport
    segments: list[NarrationPreviewSegment]


class NarrationRevalidateResponse(StrictContractModel):
    """Validation result for edited narration scripts."""

    valid: bool
    issues: list[VoiceValidationIssue]


class SegmentRegenerateRequest(StrictContractModel):
    """Request to regenerate one audio segment with optional updated text/voice/speed."""

    new_script: str | None = None
    voice_id: str | None = None
    speed: float | None = Field(default=None, ge=0.5, le=2.0)
    include_mp3: bool = True


class VoiceSynthesisResponse(StrictContractModel):
    """Complete synthesis response with job ID and generated contracts."""

    job_id: str
    status: Literal["completed"]
    slide_blueprint: SlideBlueprint
    narration_manifest: NarrationManifest
    audio_timing_manifest: AudioTimingManifest


class VoiceJobStatusResponse(StrictContractModel):
    """Non-blocking job status response for long-running voice synthesis."""

    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    error: str | None = None
    result: VoiceSynthesisResponse | None = None


@dataclass
class _JobRecord:
    job_id: str
    status: Literal["queued", "running", "completed", "failed"] = "queued"
    error: str | None = None
    result: VoiceGenerationResult | None = None


@dataclass
class _PreparedPowerPoint:
    job_id: str
    path: Path
    filename: str
    expires_at: float


class VoiceJobStore:
    """Thread-safe voice job history and temporary PowerPoint downloads."""

    _POWERPOINT_DOWNLOAD_TTL = 600

    def __init__(self, max_jobs: int = 32) -> None:
        self._max_jobs = max_jobs
        self._jobs: dict[str, _JobRecord] = {}
        self._order: list[str] = []
        self._lock = Lock()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="voice_job")
        self._download_lock = Lock()
        self._download_dir: TemporaryDirectory | None = None
        self._powerpoint_downloads: dict[str, _PreparedPowerPoint] = {}

    def prepare_powerpoint(self, job_id: str, filename: str, deck: bytes) -> str:
        """Store an attachment briefly so the browser can download it with GET and Range requests."""
        with self._download_lock:
            now = monotonic()
            for token, prepared in list(self._powerpoint_downloads.items()):
                if prepared.expires_at <= now:
                    try:
                        prepared.path.unlink(missing_ok=True)
                    except PermissionError:
                        continue  # Windows can keep a download open while it is being read.
                    del self._powerpoint_downloads[token]
            if len(self._powerpoint_downloads) >= self._max_jobs:
                raise HTTPException(503, "The PowerPoint download cache is full. Try again after an earlier download expires.")
            if self._download_dir is None:
                self._download_dir = TemporaryDirectory(prefix="sop_voice_download_", ignore_cleanup_errors=True)
            token = uuid4().hex
            path = Path(self._download_dir.name) / f"{token}.pptx"
            try:
                path.write_bytes(deck)
            except OSError:
                path.unlink(missing_ok=True)
                raise
            self._powerpoint_downloads[token] = _PreparedPowerPoint(job_id, path, filename, now + self._POWERPOINT_DOWNLOAD_TTL)
        return token

    def get_prepared_powerpoint(self, job_id: str, token: str) -> _PreparedPowerPoint:
        with self._download_lock:
            prepared = self._powerpoint_downloads.get(token)
            now = monotonic()
            if prepared is None or prepared.job_id != job_id or prepared.expires_at <= now or not prepared.path.is_file():
                raise HTTPException(404, "This PowerPoint download expired. Choose the download button again in the audio result.")
            prepared.expires_at = now + self._POWERPOINT_DOWNLOAD_TTL
            return prepared

    def save_completed(self, result: VoiceGenerationResult) -> str:
        job_id = uuid4().hex[:12]
        with self._lock:
            self._insert(job_id, _JobRecord(job_id=job_id, status="completed", result=result))
        return job_id

    def update_completed(
        self, job_id: str, previous: VoiceGenerationResult, result: VoiceGenerationResult,
    ) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise KeyError(f"Job '{job_id}' not found.")
            if record.result is not previous:
                raise HTTPException(409, "This job changed during regeneration. Reload its latest result and try again.")
            record.result = result

    def submit_async(self, fn: Callable[[], VoiceGenerationResult]) -> str:
        job_id = uuid4().hex[:12]
        with self._lock:
            self._insert(job_id, _JobRecord(job_id=job_id, status="queued"))

        def _runner() -> None:
            with self._lock:
                self._jobs[job_id].status = "running"
            try:
                res = fn()
            except Exception as exc:  # pragma: no cover - error recorded on job
                with self._lock:
                    self._jobs[job_id].status = "failed"
                    self._jobs[job_id].error = str(exc)
            else:
                with self._lock:
                    self._jobs[job_id].status = "completed"
                    self._jobs[job_id].result = res

        self._executor.submit(_runner)
        return job_id

    def get(self, job_id: str) -> _JobRecord:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise KeyError(f"Job '{job_id}' not found.")
            return _JobRecord(
                job_id=record.job_id,
                status=record.status,
                error=record.error,
                result=record.result,
            )

    def _insert(self, job_id: str, record: _JobRecord) -> None:
        if len(self._order) >= self._max_jobs:
            oldest = next(
                (key for key in self._order if self._jobs[key].status in {"completed", "failed"}), None,
            )
            if oldest is None:
                raise HTTPException(503, "The voice job queue is full. Try again after a job completes.")
            self._order.remove(oldest)
            self._jobs.pop(oldest)
        self._jobs[job_id] = record
        self._order.append(job_id)


_JOB_STORE = VoiceJobStore()


def get_job_store() -> VoiceJobStore:
    """Return the active VoiceJobStore (overridable in tests)."""
    return _JOB_STORE


def get_standalone_voice_provider(
    settings: Settings = Depends(get_settings),
) -> TTSProvider | None:
    """Return optional overridden TTSProvider in tests, or None for per-request provider selection."""
    return None


def get_voice_output_dir() -> Path | None:
    """Return optional artifact persistence directory (None by default)."""
    return None


def _to_synthesis_response(job_id: str, result: VoiceGenerationResult) -> VoiceSynthesisResponse:
    return VoiceSynthesisResponse(
        job_id=job_id,
        status="completed",
        slide_blueprint=result.blueprint,
        narration_manifest=result.narration_manifest,
        audio_timing_manifest=result.timing_manifest,
    )


def _register_error_handlers(application: FastAPI) -> None:
    mappings: tuple[tuple[type[Exception], int, str], ...] = (
        (VoiceEligibilityError, 403, "ELIGIBILITY_BLOCKED"),
        (VoiceGateError, 422, "TRACEABILITY_OR_NO_QUESTION_BLOCKED"),
        (VoiceNarrationProviderError, 503, "NARRATION_PROVIDER_UNAVAILABLE"),
        (VoiceNarrationConfigurationError, 503, "NARRATION_PROVIDER_CONFIGURATION"),
        (TTSProviderError, 503, "TTS_PROVIDER_UNAVAILABLE"),
        (ValueError, 422, "VALIDATION_ERROR"),
        (KeyError, 404, "JOB_OR_ASSET_NOT_FOUND"),
    )
    for exc_type, status_code, error_code in mappings:

        async def _handler(
            _request: Request,
            exc: Exception,
            code: int = status_code,
            err_id: str = error_code,
        ) -> JSONResponse:
            payload = VoiceErrorResponse(error_code=err_id, detail=str(exc))
            return JSONResponse(status_code=code, content=payload.model_dump())

        application.add_exception_handler(exc_type, _handler)


@voice_app.get("/health", response_model=VoiceHealthResponse)
@voice_routes.get("/health", response_model=VoiceHealthResponse)
def voice_health(settings: Settings = Depends(get_settings)) -> VoiceHealthResponse:
    """Health check for the standalone Voice Engine."""
    provider = create_tts_provider(settings)
    return VoiceHealthResponse(
        status="ok",
        service="standalone-voice-engine",
        version=voice_app.version,
        default_provider=settings.tts_provider,
        default_voice=settings.tts_voice or provider.default_voice,
        default_speed=settings.tts_speed,
        ffmpeg_available=ffmpeg_available(),
        llm_configured=bool(settings.llm_api_key.strip()),
    )


@voice_routes.get("/samples/{sample}")
def sample_request(sample: Literal["narration", "blueprint", "visual-blueprint"]) -> dict:
    """Return a bundled request the workbench can load or download."""
    return json.loads((SAMPLE_DIR / SAMPLES[sample]).read_text(encoding="utf-8"))


@voice_routes.get("/voices", response_model=list[VoiceOption])
def list_voices(
    provider_id: Literal["kokoro_onnx", "piper_tts"] | None = Query(default=None),
    settings: Settings = Depends(get_settings),
    provider_override: TTSProvider | None = Depends(get_standalone_voice_provider),
) -> list[VoiceOption]:
    """List available local voices with gender, accent, and license metadata."""
    if provider_override is not None:
        return discover_voices(settings, provider=provider_override)
    return discover_voices(settings, provider_id=provider_id)


@voice_routes.post("/narration/generate", response_model=NarrationPreviewResponse)
def preview_narration(
    request: BlueprintVoiceRequest,
    settings: Settings = Depends(get_settings),
) -> NarrationPreviewResponse:
    """Generate instructor-style narration preview from a Slide Blueprint without TTS synthesis."""
    normalized, bp_issues, limitations = normalize_external_blueprint(request.blueprint)
    drafts, edit_issues, revalidated_ok = build_narration_for_external_blueprint(
        request.blueprint,
        normalized,
        granularity=request.granularity,
        narration_mode=request.narration_mode,
        allow_external_llm=request.allow_external_llm,
        settings=settings,
        slide_id=request.slide_id,
        edited_scripts=request.edited_scripts,
        presenter_style=request.presenter_style, target_duration_seconds=request.target_duration_seconds,
        instructor_reviews=request.instructor_reviews,
    )
    issues = [*bp_issues, *edit_issues]
    unsupported_visuals = sum(1 for i in issues if i.code == "UNSUPPORTED_OR_UNDESCRIBED_VISUAL")
    missing_sources = any(i.code == "MISSING_SOURCE_REFERENCE" for i in issues)
    report = VoiceValidationReport(
        validation_status="BLOCKED" if not revalidated_ok else ("PASS_WITH_WARNINGS" if issues else "PASS"),
        is_sop_training_validated=bool(
            request.blueprint.is_training_sop
            and request.granularity == "element"
            and request.blueprint.approval_status == "APPROVED"
            and normalized.watermark_banner != DRAFT_WATERMARK_BANNER
            and not missing_sources
            and revalidated_ok
        ),
        no_question_rule_passed=True,
        eligibility_passed=(not request.blueprint.is_training_sop) or request.blueprint.approval_status == "APPROVED",
        source_traceability_complete=not missing_sources,
        edited_narration_revalidated=revalidated_ok,
        unsupported_visual_count=unsupported_visuals,
        issues=issues,
        limitations=limitations,
    )
    return NarrationPreviewResponse(
        presentation_id=request.blueprint.presentation_id,
        blueprint_id=normalized.blueprint_id,
        watermark_banner=normalized.watermark_banner,
        validation_report=report,
        segments=[
            NarrationPreviewSegment(
                segment_id=d.segment_id,
                slide_id=d.slide_id,
                slide_number=d.slide_number,
                target_element_id=d.target_element_id,
                script_raw=d.script_raw,
                script_spoken=d.script_spoken,
                req_ids=d.req_ids,
                source_citations=d.source_citations,
                pronunciation_entries=d.pronunciation_entries,
                presenter_plan=d.presenter_plan, instructor_review=d.instructor_review,
            )
            for d in drafts
        ],
    )


@voice_routes.post("/narration/revalidate", response_model=NarrationRevalidateResponse)
def revalidate_narration(request: NarrationRevalidateRequest) -> NarrationRevalidateResponse:
    """Revalidate edited narration scripts for No-Question Rule and numeric fidelity."""
    all_issues: list[VoiceValidationIssue] = []
    valid = True
    for seg_id, edited in request.edited_scripts.items():
        orig = request.original_scripts.get(seg_id, "")
        ok, issues = revalidate_edited_narration(
            orig, edited, is_sop_training=request.is_sop_training, segment_id=seg_id
        )
        if not ok:
            valid = False
        all_issues.extend(issues)
    return NarrationRevalidateResponse(valid=valid, issues=all_issues)


def _dispatch_synthesis(
    fn: Callable[[], VoiceGenerationResult],
    *,
    async_job: bool,
    store: VoiceJobStore,
) -> VoiceSynthesisResponse | VoiceJobStatusResponse:
    if async_job:
        job_id = store.submit_async(fn)
        return VoiceJobStatusResponse(job_id=job_id, status="queued")
    result = fn()
    job_id = store.save_completed(result)
    return _to_synthesis_response(job_id, result)


@voice_routes.post(
    "/synthesize/text",
    response_model=VoiceSynthesisResponse | VoiceJobStatusResponse,
)
def synthesize_text_endpoint(
    request: PlainTextVoiceRequest,
    async_job: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
    output_dir: Path | None = Depends(get_voice_output_dir),
    provider_override: TTSProvider | None = Depends(get_standalone_voice_provider),
    store: VoiceJobStore = Depends(get_job_store),
) -> VoiceSynthesisResponse | VoiceJobStatusResponse:
    """Mode A — Generate playable demonstration audio from plain text."""
    return _dispatch_synthesis(
        lambda: synthesize_plain_text(
            request, settings, output_dir=output_dir, provider=provider_override
        ),
        async_job=async_job,
        store=store,
    )


@voice_routes.post(
    "/synthesize/narration",
    response_model=VoiceSynthesisResponse | VoiceJobStatusResponse,
)
def synthesize_narration_endpoint(
    request: NarrationInputRequest,
    async_job: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
    output_dir: Path | None = Depends(get_voice_output_dir),
    provider_override: TTSProvider | None = Depends(get_standalone_voice_provider),
    store: VoiceJobStore = Depends(get_job_store),
) -> VoiceSynthesisResponse | VoiceJobStatusResponse:
    """Mode B — Generate segment & combined audio + timings from Narration JSON."""
    return _dispatch_synthesis(
        lambda: synthesize_narration_json(
            request, settings, output_dir=output_dir, provider=provider_override
        ),
        async_job=async_job,
        store=store,
    )


@voice_routes.post(
    "/synthesize/blueprint",
    response_model=VoiceSynthesisResponse | VoiceJobStatusResponse,
)
def synthesize_blueprint_endpoint(
    request: BlueprintVoiceRequest,
    async_job: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
    output_dir: Path | None = Depends(get_voice_output_dir),
    provider_override: TTSProvider | None = Depends(get_standalone_voice_provider),
    store: VoiceJobStore = Depends(get_job_store),
) -> VoiceSynthesisResponse | VoiceJobStatusResponse:
    """Mode C — Generate narration, audio, and timings from an external Slide Blueprint JSON."""
    return _dispatch_synthesis(
        lambda: synthesize_slide_blueprint(
            request, settings, output_dir=output_dir, provider=provider_override
        ),
        async_job=async_job,
        store=store,
    )


@voice_routes.post("/presentations/preview", response_model=PresentationPreview)
def preview_powerpoint(
    file: UploadFile = File(...),
    approved_sop: UploadFile | None = File(None),
    options: str = Form("{}"),
    settings: Settings = Depends(get_settings),
) -> PresentationPreview:
    """Read the deck and prepare reviewable scripts without synthesizing speech."""
    preview = _preview_options(options)
    return preview_presentation(_presentation_source(file, approved_sop), preview, settings)


@voice_routes.post("/presentations/outline", response_model=PresentationOutline)
def list_powerpoint_slides(file: UploadFile = File(...), approved_sop: UploadFile | None = File(None)) -> PresentationOutline:
    """Read the evidence used for slide selection without asking the narrator to write scripts."""
    source = _presentation_source(file, approved_sop)
    return PresentationOutline(filename=source.filename, source_sha256=source.source_sha256, slides=source.slides)


@voice_routes.post("/presentations/slide", response_model=PresentationPreview)
def preview_powerpoint_slide(
    file: UploadFile = File(...), approved_sop: UploadFile | None = File(None),
    options: str = Form("{}"), settings: Settings = Depends(get_settings),
) -> PresentationPreview:
    """Write or recheck one slide, separating unverified AI wording from the script eligible for review."""
    request = _preview_options(options).model_copy(update={"single_slide_review": True})
    return preview_presentation(_presentation_source(file, approved_sop), request, settings)


def _preview_options(options: str) -> PresentationPreviewOptions:
    try:
        return PresentationPreviewOptions.model_validate_json(options)
    except ValidationError as exc:
        raise HTTPException(422, "Invalid PowerPoint narration preview settings.") from exc


@voice_routes.post("/presentations/preview-stream", response_class=StreamingResponse)
def stream_powerpoint_preview(
    http_request: Request,
    file: UploadFile = File(...),
    approved_sop: UploadFile | None = File(None),
    options: str = Form("{}"),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Write a new deck preview in slide order with progress after each review."""
    started = perf_counter()
    request = _preview_options(options)
    source = _presentation_source(file, approved_sop)
    extraction_ms = round((perf_counter() - started) * 1000, 3)
    validate_presentation_preview(source, request, settings)
    if request.slide_number is not None:
        raise ValueError("Use the single-slide preview when rewriting or editing one slide.")

    selected = [slide.slide_number for slide in source.slides
                if request.slide_numbers is None or slide.slide_number in request.slide_numbers]

    async def events() -> AsyncIterator[str]:
        def event(kind: str, **payload) -> str:
            return json.dumps({"type": kind, **payload}, ensure_ascii=False) + "\n"

        metrics = {"total": len(source.slides), "requested": len(selected), "ready": 0, "skipped": 0, "unresolved": 0,
                   "processed": 0, "model_calls": 0, "draft_retries": 0, "total_tokens": None,
                   "extraction_ms": extraction_ms, "context_index_ms": 0, "planning_ms": 0,
                   "local_plans": 0, "model_assisted_plans": 0, "planning_calls": 0, "planning_tokens": None,
                   "writer_calls": 0, "source_review_calls": 0, "quality_review_calls": 0,
                   "repair_candidates": 0, "local_repair_attempts": 0, "provider_http_attempts": None}
        outcome = "interrupted"
        cancellation = Event()
        results = iter_presentation_preview(source, request, settings, cancellation=cancellation)
        worker = None
        try:
            yield event("start", filename=source.filename, source_sha256=source.source_sha256,
                        watermark_banner=DRAFT_WATERMARK_BANNER, total=metrics["total"], requested=metrics["requested"])
            for number in selected:
                if await http_request.is_disconnected():
                    return
                yield event("writing", slide_number=number)
                worker = asyncio.create_task(run_in_threadpool(next, results, None))
                while not worker.done():
                    await asyncio.wait({worker}, timeout=0.25)
                    if not worker.done() and await http_request.is_disconnected():
                        return
                slide = worker.result()
                if slide is None:
                    break
                diagnostics = slide.diagnostics
                metrics["processed"] += 1
                key = slide.narration_status if slide.narration_status in {"ready", "skipped"} else "unresolved"
                metrics[key] += 1
                plan = slide.plan.writing_plan
                if plan:
                    metrics["model_assisted_plans" if plan.planning_mode == "model_assisted" else "local_plans"] += 1
                metrics["planning_calls"] += diagnostics.planning_calls
                metrics["context_index_ms"] = max(metrics["context_index_ms"], diagnostics.context_index_ms)
                metrics["planning_ms"] += diagnostics.planning_ms
                metrics["writer_calls"] += diagnostics.generation_attempts
                metrics["source_review_calls"] += diagnostics.review_attempts
                metrics["quality_review_calls"] += diagnostics.quality_review_attempts
                metrics["repair_candidates"] += max(0, diagnostics.candidate_count - 1)
                metrics["local_repair_attempts"] += diagnostics.local_repair_attempts
                if diagnostics.provider_http_attempts is not None:
                    metrics["provider_http_attempts"] = (metrics["provider_http_attempts"] or 0) + diagnostics.provider_http_attempts
                metrics["model_calls"] += (diagnostics.generation_attempts + diagnostics.review_attempts
                                           + diagnostics.quality_review_attempts + diagnostics.planning_calls)
                metrics["draft_retries"] += max(0, diagnostics.generation_attempts - 1)
                if diagnostics.planning_tokens is not None:
                    metrics["planning_tokens"] = (metrics["planning_tokens"] or 0) + diagnostics.planning_tokens
                if diagnostics.total_tokens is not None:
                    metrics["total_tokens"] = (metrics["total_tokens"] or 0) + diagnostics.total_tokens
                yield event("slide", slide=slide.model_dump(mode="json"))
                if slide.configuration_error:
                    outcome = "configuration_error"
                    yield event("error", message=slide.configuration_error, code="PROVIDER_CONFIGURATION")
                    break
                if slide.provider_pause:
                    outcome = "provider_paused"
                    yield event("error", message=slide.provider_pause, code=diagnostics.rejections[-1].code)
                    break
            if metrics["processed"] == len(selected) and outcome == "interrupted":
                outcome = "complete"
            metrics["duration_seconds"] = round(perf_counter() - started, 3)
            yield event("complete", outcome=outcome, metrics=metrics)
        finally:
            cancellation.set()
            if worker is not None and not worker.done():
                def close_after_worker(task):
                    if not task.cancelled():
                        task.exception()
                        results.close()

                worker.add_done_callback(close_after_worker)
            elif worker is None or not worker.cancelled():
                results.close()
            metrics["duration_seconds"] = round(perf_counter() - started, 3)
            logging.getLogger(__name__).info("PowerPoint narration %s %s", outcome, metrics)

    return StreamingResponse(events(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def _presentation_source(file: UploadFile, approved_sop: UploadFile | None):
    source = read_presentation(file.file, file.filename or "")
    if approved_sop is None:
        return source
    max_bytes = 16 * 1024 * 1024
    data = approved_sop.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("Upload an approved Intermediate JSON package of 16 MB or less.")
    try:
        return attach_approved_sop(source, data)
    except ValidationError as exc:
        raise HTTPException(422, "The approved SOP file must be a valid Intermediate JSON package.") from exc


@voice_routes.post(
    "/presentations/synthesize", response_model=VoiceSynthesisResponse | VoiceJobStatusResponse,
)
def synthesize_powerpoint(
    file: UploadFile = File(...),
    approved_sop: UploadFile | None = File(None),
    options: str = Form(...),
    async_job: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
    provider: TTSProvider | None = Depends(get_standalone_voice_provider),
    store: VoiceJobStore = Depends(get_job_store),
) -> VoiceSynthesisResponse | VoiceJobStatusResponse:
    """Validate reviewed scripts against the original PowerPoint before queuing audio."""
    try:
        request = PresentationSynthesisOptions.model_validate_json(options)
    except ValidationError as exc:
        raise HTTPException(422, "Select a narration mode, supply the reviewed scripts, and confirm internal review before generating audio.") from exc
    source = _presentation_source(file, approved_sop)
    blueprint, scripts, issues, plans = prepare_presentation_audio(
        source, request, speech_locale=settings.tts_pronunciation_locale,
    )
    report = VoiceValidationReport(
        validation_status="PASS_WITH_WARNINGS", is_sop_training_validated=False,
        no_question_rule_passed=True, eligibility_passed=False,
        source_traceability_complete=False,
        edited_narration_revalidated=not request.draft_review_receipts,
        unsupported_visual_count=sum(issue.code == "UNDESCRIBED_VISUAL" for issue in issues),
        issues=issues,
        limitations=["Narration stays in internal review. Plans identify which slides also link to an approved SOP package."],
    )
    return _dispatch_synthesis(
        lambda: synthesize_from_internal_blueprint(
            blueprint=blueprint, drafts=scripts, settings=settings,
            presentation_id=source.source_sha256, input_mode="powerpoint",
            voice_id=request.voice_id, speed=request.speed, include_mp3=request.include_mp3,
            provider=provider, provider_id=request.provider_id, validation_report=report,
            presenter_plans=plans,
        ),
        async_job=async_job, store=store,
    )


@voice_routes.get("/jobs/{job_id}", response_model=VoiceJobStatusResponse)
def get_job_status(
    job_id: str,
    store: VoiceJobStore = Depends(get_job_store),
) -> VoiceJobStatusResponse:
    """Poll status and retrieve completed manifests for an async voice job."""
    record = store.get(job_id)
    return VoiceJobStatusResponse(
        job_id=record.job_id,
        status=record.status,
        error=record.error,
        result=_to_synthesis_response(job_id, record.result) if record.result else None,
    )


def _require_completed_job(job_id: str, store: VoiceJobStore) -> VoiceGenerationResult:
    record = store.get(job_id)
    if record.status != "completed" or record.result is None:
        raise HTTPException(
            status_code=409,
            detail=f"Job '{job_id}' is in status '{record.status}' and has no completed output.",
        )
    return record.result


@voice_routes.get("/jobs/{job_id}/narration-manifest", response_model=NarrationManifest)
def get_narration_manifest(
    job_id: str,
    store: VoiceJobStore = Depends(get_job_store),
) -> NarrationManifest:
    """Retrieve the NarrationManifest JSON for a completed job."""
    return _require_completed_job(job_id, store).narration_manifest


@voice_routes.get("/jobs/{job_id}/timing-manifest", response_model=AudioTimingManifest)
def get_timing_manifest(
    job_id: str,
    store: VoiceJobStore = Depends(get_job_store),
) -> AudioTimingManifest:
    """Retrieve the AudioTimingManifest JSON for a completed job."""
    return _require_completed_job(job_id, store).timing_manifest


@voice_routes.get("/jobs/{job_id}/audio/{asset_id}")
def get_job_audio(
    job_id: str,
    asset_id: str,
    fmt: Literal["wav", "mp3"] = Query(default="wav"),
    store: VoiceJobStore = Depends(get_job_store),
) -> Response:
    """Preview or download combined or per-segment WAV/MP3 audio for a completed job."""
    result = _require_completed_job(job_id, store)
    if asset_id == "combined":
        data = result.combined_wav_bytes if fmt == "wav" else result.combined_mp3_bytes
        filename = (
            result.narration_manifest.combined_wav_path
            if fmt == "wav"
            else result.narration_manifest.combined_mp3_path
        ) or f"combined.{fmt}"
    else:
        data = (
            result.segment_wav_bytes.get(asset_id)
            if fmt == "wav"
            else result.segment_mp3_bytes.get(asset_id)
        )
        segment = next((item for item in result.narration_manifest.segments if item.segment_id == asset_id), None)
        path = (segment.audio_wav_path if fmt == "wav" else segment.audio_mp3_path) if segment else None
        filename = Path(path).name if path else f"{asset_id}.{fmt}"

    if data is None:
        raise HTTPException(
            status_code=404,
            detail=f"Audio asset '{asset_id}' in format '{fmt}' was not found for job '{job_id}'.",
        )
    media_type = "audio/wav" if fmt == "wav" else "audio/mpeg"
    return Response(
        data,
        media_type=media_type,
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@voice_routes.get("/jobs/{job_id}/bundle")
def download_job_bundle(
    job_id: str,
    store: VoiceJobStore = Depends(get_job_store),
) -> Response:
    """Download complete ZIP bundle (blueprint, manifests, combined & segment WAV/MP3)."""
    result = _require_completed_job(job_id, store)
    zip_bytes = build_voice_bundle_zip(result)
    stem = _sanitize_stem(result.blueprint.sop_id or result.narration_manifest.presentation_id or job_id)
    return Response(
        zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{stem}_VOICE_BUNDLE.zip"',
            "Cache-Control": "no-store",
        },
    )


@voice_routes.post("/jobs/{job_id}/narrated-powerpoint")
def download_narrated_powerpoint(
    job_id: str,
    file: UploadFile = File(...),
    store: VoiceJobStore = Depends(get_job_store),
    back_controls: bool = Query(default=False),
    prepare: bool = Query(default=False),
) -> Response:
    """Embed the current job's audio into a copy of the exact original deck."""
    result = _require_completed_job(job_id, store)
    if result.narration_manifest.input_mode != "powerpoint":
        raise HTTPException(422, "Generate audio from a PowerPoint before exporting a narrated deck.")
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "Upload a PowerPoint file of 50 MB or less.")
    deck = build_narrated_powerpoint(data, result, back_controls=back_controls)
    stem = _sanitize_stem(result.blueprint.sop_id)[:160]
    suffix = "NARRATED_WITH_BACK_CONTROLS" if back_controls else "NARRATED"
    filename = f"{stem}_{suffix}_INTERNAL_REVIEW.pptx"
    if prepare:
        try:
            token = store.prepare_powerpoint(job_id, filename, deck)
        except OSError as exc:
            raise HTTPException(507, "The backend could not store the PowerPoint download. Check the available temporary disk space.") from exc
        return JSONResponse({"download_id": token, "filename": filename}, headers={"Cache-Control": "no-store"})
    chunk_size = 256 * 1024
    return StreamingResponse(
        (deck[offset:offset + chunk_size] for offset in range(0, len(deck), chunk_size)),
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(deck)),
            "Cache-Control": "no-store",
        },
    )


@voice_routes.get("/jobs/{job_id}/narrated-powerpoint/{download_id}")
def get_narrated_powerpoint_download(
    job_id: str, download_id: str, store: VoiceJobStore = Depends(get_job_store),
) -> FileResponse:
    prepared = store.get_prepared_powerpoint(job_id, download_id)
    return FileResponse(
        prepared.path,
        filename=prepared.filename,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={"Cache-Control": "no-store"},
    )


@voice_routes.post(
    "/jobs/{job_id}/segments/{segment_id}/regenerate",
    response_model=VoiceSynthesisResponse,
)
def regenerate_segment_endpoint(
    job_id: str,
    segment_id: str,
    request: SegmentRegenerateRequest,
    settings: Settings = Depends(get_settings),
    output_dir: Path | None = Depends(get_voice_output_dir),
    provider_override: TTSProvider | None = Depends(get_standalone_voice_provider),
    store: VoiceJobStore = Depends(get_job_store),
) -> VoiceSynthesisResponse:
    """Regenerate a single audio segment and update combined audio & timings."""
    previous = _require_completed_job(job_id, store)
    updated = regenerate_job_segment(
        previous,
        segment_id,
        settings,
        new_script=request.new_script,
        voice_id=request.voice_id,
        speed=request.speed,
        include_mp3=request.include_mp3,
        output_dir=output_dir,
        provider=provider_override,
    )
    store.update_completed(job_id, previous, updated)
    return _to_synthesis_response(job_id, updated)


# Both entry points serve the same contract, with domain errors scoped to voice routes.
voice_app.include_router(voice_routes, prefix="/api/v1/voice")
_register_error_handlers(voice_app)

workbench_voice_app = FastAPI(title="SOP Voice Generation", version=voice_app.version)
workbench_voice_app.include_router(voice_routes)
_register_error_handlers(workbench_voice_app)
