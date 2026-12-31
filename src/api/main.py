"""FastAPI application exposing the 5-stage SOP-to-PPT Engine endpoints."""

from pathlib import Path
import json
import re
import shutil
import tempfile
from time import perf_counter
from typing import Any, Literal
from uuid import uuid4

from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import Field, TypeAdapter, ValidationError

from src.adapters.ppt_api_client import (
    ExternalPPTAPIClient,
    PPTAPIError,
    PPTClientConfigError,
    PPTGenerationResponse,
    build_ppt_request,
)
from src.api.branding_settings import branding_error_response, branding_for_prompt, router as branding_router
from src.branding.repository import BrandingStorageError
from src.branding.schemas import BrandingInstructions, BrandingSnapshot
from src.core.instructional_evidence import AnnexureFormSpec
from src.core.config import Settings, get_settings
from src.assessment.service import generate_assessment
from src.core.schemas import (
    IntermediateJSONPackage,
    PresentationSettings,
    StrictContractModel,
    SubcategoryCode,
)
from src.core.source_visuals import SourceVisual, VisualRegionReview
from src.first_stage.classifier import (
    ClassificationError,
    LLMProviderError,
    LLMRateLimitError,
    classify_sop,
)
from src.first_stage.mapper import map_parsed_sop_to_package
from src.first_stage.pdf_inventory import SourceInventoryError, extract_pdf_inventory
from src.ingestion.parser import (
    collect_annexure_criteria,
    extract_annexure_forms,
    PDFReaderConfigError,
    ParsedSOPDocument,
    parse_sop_pdf,
    parse_sop_pdf_with_pdf_reader,
)
from src.ingestion.quality_check import PDFQualityError
from src.ingestion.source_visuals import bind_source_visuals, extract_source_visual_inventory
from src.ppt_builder import PPTX_MEDIA_TYPE, build_powerpoint
from src.ppt_builder.instructional_designer import TrainingMode
from src.api.pptx_artifacts import make_pptx_bundle
from src.api.actual_ppt import failed_extraction_bundle, publish_actual_ppt
from src.api.visual_training_artifacts import blocked_visual_review, make_visual_review, publish_visual_review
from src.prompt_engine.compiler import (
    compile_powerpoint_prompt,
    compile_supporting_references_markdown,
)
from src.prompt_engine.branding_prompt import build_branding_prompt_section
from src.prompt_engine.eligibility import EligibilityError, evaluate_eligibility
from src.prompt_engine.interaction_library import VendorId
from src.prompt_engine.interactive_compiler import (
    COPILOT_SKILL_VENDOR_ID,
    compile_copilot_skill_slide_prompts,
    compile_interactive_powerpoint_prompt,
    compile_interactive_prompt_batches,
)
from src.prompt_engine.interactive_designer import build_interactive_storyboard
from src.prompt_engine.interactive_storyboard import (
    CopilotSkillSlidePrompt,
    InteractivePromptBatch,
    InteractiveStoryboard,
)
from src.prompt_engine.paginator import (
    SlidePlan,
    build_slide_plan,
    build_slide_plan_from_training_content,
    build_training_slide_plan,
)
from src.prompt_engine.training_content import (
    SummarizationMode,
    TrainingContentConfigError,
    TrainingContentPackage,
    prepare_training_content,
)
from src.prompt_engine.avatar_profile import (
    AvatarProfileError,
    default_presentation_settings,
    get_avatar_profile_path as _resolve_avatar_profile_path,
    get_presentation_catalog_path as _resolve_presentation_catalog_path,
    load_avatar_profile,
    load_presentation_catalog,
    presentation_settings_digest,
    resolve_catalog_avatar_profile,
    resolve_effective_presentation,
    save_avatar_profile,
    save_catalog_avatar_profile,
    validate_presentation_settings,
)
from src.prompt_engine.video_compiler import compile_colossyan_video_prompt
from src.prompt_engine.video_narrator import (
    VideoNarrationConfigError,
    VideoSceneBudgetError,
    VideoScriptPlan,
    apply_presentation_settings_to_plan,
    compile_untimed_subtitles,
    generate_video_script_plan,
)
from src.validation.interactive_validator import (
    InteractiveValidationReport,
    enforce_interactive_prompt_gate,
)
from src.validation.source_grounding_gate import (
    SourceGroundingError,
    SourceGroundingReport,
    validate_source_grounding,
)
from src.validation.traceability_gate import (
    TraceabilityGateError,
    enforce_external_prompt_gate,
    enforce_traceability_gate,
    enforce_video_prompt_gate,
)
from src.validation.training_validator import (
    ContentValidationReport,
    validate_training_content_and_prompt,
)
from src.voice_generator.src.voice_engine.adapters.ppt_adapter import build_sop_voice_blueprint
from src.voice_generator.src.voice_engine.api import workbench_voice_app
from src.voice_generator.src.voice_engine.contracts import ExternalSlideBlueprint

app = FastAPI(title="SOP-to-PPT Engine", version="1.2.0")
app.mount("/api/v1/voice", workbench_voice_app)
app.include_router(branding_router)
app.add_exception_handler(BrandingStorageError, branding_error_response)


class HealthResponse(StrictContractModel):
    """Health and GxP policy status response."""

    status: Literal["ok"]
    version: str
    allow_unapproved_draft_review: bool


class PromptPipelineResponse(StrictContractModel):
    """Validated JSON package, slide plan, and compiled PowerPoint prompt."""

    sop_id: str
    subcategory_code: SubcategoryCode
    total_slides: int
    watermark_banner: str
    traceability_passed: bool
    saved_prompt_path: str | None = None
    saved_json_path: str | None = None
    grounding_report: SourceGroundingReport | None = None
    intermediate_package: IntermediateJSONPackage
    slide_plan: SlidePlan
    compiled_prompt_markdown: str
    training_content: TrainingContentPackage | None = None
    supporting_references_markdown: str | None = None
    content_validation_report: ContentValidationReport | None = None
    branding: BrandingInstructions | None = None
    interactive_storyboard: InteractiveStoryboard | None = None
    compiled_interactive_prompt_markdown: str | None = None
    interactive_prompt_batches: list[InteractivePromptBatch] | None = None
    copilot_skill_slide_prompts: list[CopilotSkillSlidePrompt] | None = None
    interactive_validation_report: InteractiveValidationReport | None = None


class PPTPipelineResponse(PromptPipelineResponse):
    """Full 5-stage response including the external PPT API job metadata."""

    ppt_job: PPTGenerationResponse


class VideoPromptPipelineResponse(StrictContractModel):
    """Validated Intermediate JSON, shared slide plan, and Colossyan video prompt."""

    sop_id: str
    subcategory_code: SubcategoryCode
    total_scenes: int
    watermark_banner: str
    traceability_passed: bool
    saved_video_prompt_path: str | None = None
    saved_json_path: str | None = None
    saved_scene_json_path: str | None = None
    saved_subtitles_path: str | None = None
    session_id: str | None = None
    prompt_outdated: bool = False
    grounding_report: SourceGroundingReport | None = None
    intermediate_package: IntermediateJSONPackage
    presentation_settings: dict[str, Any] = Field(default_factory=dict)
    presentation_settings_sha256: str = ""
    untimed_subtitles_text: str = ""
    video_script_plan: VideoScriptPlan
    compiled_video_prompt_markdown: str


class VideoCompileFromJsonRequest(StrictContractModel):
    """Request body for compiling a Colossyan video prompt with custom presentation settings."""

    intermediate_package: IntermediateJSONPackage
    presentation_settings: PresentationSettings | dict[str, Any] | None = None


class VideoScenePreviewRequest(StrictContractModel):
    """Request payload for live scene-level preview without altering SOP facts."""

    intermediate_package: IntermediateJSONPackage
    presentation_settings: PresentationSettings | dict[str, Any] | None = None
    narration_mode: Literal["llm", "deterministic"] = "deterministic"
    max_scene_chars: int = Field(default=950, ge=1)
    existing_video_script_plan: VideoScriptPlan | None = None
    compiled_presentation_settings_sha256: str | None = None


class VideoSessionCreateRequest(StrictContractModel):
    """Request payload for creating a persisted video customization session."""

    intermediate_package: IntermediateJSONPackage
    presentation_settings: PresentationSettings | dict[str, Any] | None = None
    narration_mode: Literal["llm", "deterministic"] = "deterministic"
    max_scene_chars: int = Field(default=950, ge=1)


class VideoPromptDownloadRequest(StrictContractModel):
    """Request payload for validated prompt, scene JSON, or subtitle downloads."""

    intermediate_package: IntermediateJSONPackage
    presentation_settings: PresentationSettings | dict[str, Any] | None = None
    video_script_plan: VideoScriptPlan
    compiled_video_prompt_markdown: str | None = None
    expected_settings_sha256: str | None = None


class VideoSessionRecord(StrictContractModel):
    """Persisted presentation settings and latest generated Colossyan artifacts."""

    session_id: str
    sop_id: str
    intermediate_package: IntermediateJSONPackage
    presentation_settings: dict[str, Any]
    presentation_settings_sha256: str
    narration_mode: Literal["llm", "deterministic"] = "deterministic"
    max_scene_chars: int = Field(default=950, ge=1)
    compiled_presentation_settings_sha256: str | None = None
    prompt_outdated: bool = False
    video_script_plan: VideoScriptPlan | None = None
    compiled_video_prompt_markdown: str | None = None
    untimed_subtitles_text: str | None = None


class AssessmentRequest(StrictContractModel):
    """Assessment options for a validated SOP package, independent of the PPT payload."""

    intermediate_package: IntermediateJSONPackage
    count: int | None = Field(default=None, ge=1, le=200)
    mode: Literal["demo", "llm"] = "demo"


def get_output_dir() -> Path:
    """Return the default artifact output directory (overridable in tests)."""
    return Path("samples/output")


def get_ppt_client(settings: Settings = Depends(get_settings)) -> ExternalPPTAPIClient:
    """Build an ExternalPPTAPIClient from current application settings."""
    return ExternalPPTAPIClient(settings=settings)


_WINDOWS_FORBIDDEN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _sanitize_sop_id(sop_id: str) -> str:
    """Sanitize an SOP ID into a Windows-safe filename stem."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", sop_id.strip())
    return cleaned or "SOP_DOCUMENT"


def _sanitize_upload_filename(filename: str | None) -> str:
    """Preserve original upload basename while replacing Windows-forbidden characters."""
    if not filename or not filename.strip():
        return "uploaded_sop.pdf"
    basename = Path(filename.strip().replace("\\", "/")).name.strip()
    sanitized = _WINDOWS_FORBIDDEN_CHARS_RE.sub("_", basename).strip()
    if not sanitized or sanitized in {".", ".."}:
        return "uploaded_sop.pdf"
    return sanitized


def save_prompt_artifacts(
    response: PromptPipelineResponse,
    output_dir: Path,
) -> tuple[Path, Path]:
    """Persist raw compiled Markdown prompt and Intermediate JSON Package to disk."""
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_id = _sanitize_sop_id(response.sop_id)
    prompt_path = output_dir / f"{safe_id}_POWERPOINT_TRAINING_PROMPT.md"
    json_path = output_dir / f"{safe_id}_intermediate.json"

    prompt_path.write_text(response.compiled_prompt_markdown, encoding="utf-8")
    json_path.write_text(
        response.intermediate_package.model_dump_json(indent=2),
        encoding="utf-8",
    )
    if response.grounding_report is not None:
        grounding_path = output_dir / f"{safe_id}_grounding_report.json"
        grounding_path.write_text(
            response.grounding_report.model_dump_json(indent=2),
            encoding="utf-8",
        )
    if response.training_content is not None:
        (output_dir / f"{safe_id}_FINALIZED_TRAINING_CONTENT.json").write_text(
            response.training_content.model_dump_json(indent=2),
            encoding="utf-8",
        )
    if response.supporting_references_markdown is not None:
        (output_dir / f"{safe_id}_SUPPORTING_REFERENCES.md").write_text(
            response.supporting_references_markdown,
            encoding="utf-8",
        )
    if response.content_validation_report is not None:
        (output_dir / f"{safe_id}_CONTENT_VALIDATION_REPORT.json").write_text(
            response.content_validation_report.model_dump_json(indent=2),
            encoding="utf-8",
        )
    if response.interactive_storyboard is not None:
        (output_dir / f"{safe_id}_INTERACTIVE_STORYBOARD.json").write_text(
            response.interactive_storyboard.model_dump_json(indent=2),
            encoding="utf-8",
        )
    if response.compiled_interactive_prompt_markdown is not None:
        (output_dir / f"{safe_id}_INTERACTIVE_POWERPOINT_PROMPT.md").write_text(
            response.compiled_interactive_prompt_markdown,
            encoding="utf-8",
        )
    if response.interactive_validation_report is not None:
        (output_dir / f"{safe_id}_INTERACTIVE_VALIDATION_REPORT.json").write_text(
            response.interactive_validation_report.model_dump_json(indent=2),
            encoding="utf-8",
        )
    if response.interactive_prompt_batches:
        for batch in response.interactive_prompt_batches:
            (output_dir / f"{safe_id}_INTERACTIVE_POWERPOINT_PROMPT_BATCH_{batch.batch_index:02d}.md").write_text(
                batch.markdown,
                encoding="utf-8",
            )
    if response.copilot_skill_slide_prompts:
        skill_dir = output_dir / f"{safe_id}_copilot_skill_slides"
        skill_dir.mkdir(parents=True, exist_ok=True)
        for sp in response.copilot_skill_slide_prompts:
            (skill_dir / f"Slide_{sp.slide_number:02d}_copilot_skill.md").write_text(
                sp.prompt_markdown,
                encoding="utf-8",
            )
    return prompt_path, json_path


def get_avatar_profile_path(settings: Settings | None = None) -> Path:
    """Return the active AI Avatar Profile configuration path (overridable in tests)."""
    return _resolve_avatar_profile_path(settings)


def get_presentation_catalog_path(settings: Settings | None = None) -> Path:
    """Return the active Presentation Catalog configuration path (overridable in tests)."""
    return _resolve_presentation_catalog_path(settings)


def get_video_sessions_dir(output_dir: Path) -> Path:
    """Return the directory holding persisted video prompt customization sessions."""
    return output_dir / "video_sessions"


def _video_session_path(output_dir: Path, session_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", session_id):
        raise HTTPException(status_code=404, detail="Video prompt session not found.")
    return get_video_sessions_dir(output_dir) / f"{session_id}.json"


def _read_video_session(output_dir: Path, session_id: str) -> VideoSessionRecord:
    path = _video_session_path(output_dir, session_id)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Video prompt session not found.")
    try:
        return VideoSessionRecord.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=f"Stored video session is invalid: {exc}") from exc


def _write_video_session(output_dir: Path, record: VideoSessionRecord) -> Path:
    path = _video_session_path(output_dir, record.session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(indent=2), encoding="utf-8")
    return path


def save_video_prompt_artifacts(
    response: VideoPromptPipelineResponse,
    output_dir: Path,
) -> tuple[Path, Path]:
    """Persist the Colossyan prompt, scene JSON, subtitles, and package artifacts to disk."""
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_id = _sanitize_sop_id(response.sop_id)
    video_prompt_path = output_dir / f"{safe_id}_COLOSSYAN_VIDEO_PROMPT.md"
    scene_json_path = output_dir / f"{safe_id}_VIDEO_SCENES.json"
    subtitles_path = output_dir / f"{safe_id}_UNTIMED_SUBTITLES.txt"
    json_path = (
        Path(response.saved_json_path)
        if response.saved_json_path
        else output_dir / f"{safe_id}_intermediate.json"
    )
    video_prompt_path.write_text(response.compiled_video_prompt_markdown, encoding="utf-8")
    scene_json_path.write_text(
        response.video_script_plan.model_dump_json(indent=2),
        encoding="utf-8",
    )
    subtitles_text = response.untimed_subtitles_text or compile_untimed_subtitles(
        response.video_script_plan
    )
    subtitles_path.write_text(subtitles_text, encoding="utf-8")
    if response.saved_json_path is None:
        json_path.write_text(
            response.intermediate_package.model_dump_json(indent=2),
            encoding="utf-8",
        )
        if response.grounding_report is not None:
            grounding_path = output_dir / f"{safe_id}_grounding_report.json"
            grounding_path.write_text(
                response.grounding_report.model_dump_json(indent=2),
                encoding="utf-8",
            )
    return video_prompt_path, json_path


def run_deterministic_prompt_stages(
    package: IntermediateJSONPackage,
    settings: Settings,
    *,
    use_training_arrangement: bool = True,
    summarize_training_content: bool = True,
    use_llm_summarization: bool = False,
    summarization_mode: SummarizationMode | None = None,
    branding: BrandingSnapshot | None = None,
    interactive: bool = False,
    vendor_id: VendorId = "microsoft_powerpoint_copilot",
    use_llm_interactive: bool = False,
    batch_size: int | None = None,
    annexure_forms: tuple[AnnexureFormSpec, ...] = (),
) -> PromptPipelineResponse:
    """Execute Stages 3->4 deterministically from a validated IntermediateJSONPackage."""
    eligibility = evaluate_eligibility(package, settings)
    training_content: TrainingContentPackage | None = None
    supporting_refs_md: str | None = None
    validation_report: ContentValidationReport | None = None
    interactive_storyboard: InteractiveStoryboard | None = None
    compiled_interactive_prompt: str | None = None
    interactive_batches: list[InteractivePromptBatch] | None = None
    copilot_skill_slides: list[CopilotSkillSlidePrompt] | None = None
    interactive_validation_report: InteractiveValidationReport | None = None

    if use_training_arrangement and summarize_training_content:
        training_content = prepare_training_content(
            package,
            eligibility,
            settings,
            summarization_mode=summarization_mode,
            use_llm=use_llm_summarization,
        )
        slide_plan = build_slide_plan_from_training_content(
            package,
            eligibility,
            training_content,
            max_requirements_per_slide=settings.max_requirements_per_slide,
        )
        supporting_refs_md = compile_supporting_references_markdown(package, training_content)
    else:
        planner = build_training_slide_plan if use_training_arrangement else build_slide_plan
        slide_plan = planner(
            package,
            eligibility,
            max_requirements_per_slide=settings.max_requirements_per_slide,
        )

    audit_prompt = compile_powerpoint_prompt(
        package, slide_plan, include_internal_traceability=True, annexure_forms=annexure_forms
    )
    gate_result = enforce_traceability_gate(package, eligibility, slide_plan, audit_prompt)
    branding_instructions = (
        build_branding_prompt_section(
            branding.profile.settings,
            package.document_metadata,
            logo=branding.logo,
            watermark_required=bool(slide_plan.watermark_banner),
        )
        if branding is not None else None
    )
    branding_section = branding_instructions.markdown if branding_instructions else ""
    compiled_prompt = compile_powerpoint_prompt(
        package, slide_plan, include_internal_traceability=False,
        branding_section=branding_section,
        annexure_forms=annexure_forms,
    )
    external_gate_result = enforce_external_prompt_gate(
        package,
        eligibility,
        slide_plan,
        compiled_prompt,
        training_content=training_content,
        supporting_references_markdown=supporting_refs_md,
    )
    if training_content is not None:
        validation_report = validate_training_content_and_prompt(
            package,
            eligibility,
            training_content,
            slide_plan,
            compiled_prompt,
            supporting_references_markdown=supporting_refs_md,
        )
    if interactive:
        interactive_storyboard = build_interactive_storyboard(
            package,
            slide_plan,
            settings,
            training_content=training_content,
            vendor_id=vendor_id,
            use_llm=use_llm_interactive,
        )
        compiled_interactive_prompt = compile_interactive_powerpoint_prompt(
            package,
            slide_plan,
            interactive_storyboard,
            branding_section=branding_section,
            annexure_forms=annexure_forms,
        )
        if vendor_id == COPILOT_SKILL_VENDOR_ID:
            copilot_skill_slides = compile_copilot_skill_slide_prompts(
                package,
                slide_plan,
                interactive_storyboard,
                branding_section=branding_section,
            )
        interactive_validation_report = enforce_interactive_prompt_gate(
            package,
            eligibility,
            slide_plan,
            interactive_storyboard,
            compiled_interactive_prompt,
            training_content=training_content,
            skill_slide_prompts=copilot_skill_slides,
        )
        effective_batch = batch_size or (8 if len(interactive_storyboard.slides) > 10 else None)
        if effective_batch is not None:
            interactive_batches = compile_interactive_prompt_batches(
                package,
                slide_plan,
                interactive_storyboard,
                max_slides_per_batch=effective_batch,
                branding_section=branding_section,
                annexure_forms=annexure_forms,
            )

    return PromptPipelineResponse(
        sop_id=package.document_metadata.sop_id,
        subcategory_code=package.classification.subcategory_code,
        total_slides=slide_plan.total_slides,
        watermark_banner=slide_plan.watermark_banner,
        traceability_passed=(
            gate_result.passed
            and external_gate_result.passed
            and (validation_report.passed if validation_report is not None else True)
            and (interactive_validation_report.passed if interactive_validation_report is not None else True)
        ),
        intermediate_package=package,
        slide_plan=slide_plan,
        compiled_prompt_markdown=compiled_prompt,
        training_content=training_content,
        supporting_references_markdown=supporting_refs_md,
        content_validation_report=validation_report,
        branding=branding_instructions,
        interactive_storyboard=interactive_storyboard,
        compiled_interactive_prompt_markdown=compiled_interactive_prompt,
        interactive_prompt_batches=interactive_batches,
        copilot_skill_slide_prompts=copilot_skill_slides,
        interactive_validation_report=interactive_validation_report,
    )


def run_video_prompt_stages(
    prompt_result: PromptPipelineResponse,
    settings: Settings,
    *,
    narration_mode: Literal["llm", "deterministic"] = "llm",
    max_scene_chars: int = 950,
    presentation_settings: PresentationSettings | dict[str, Any] | None = None,
) -> VideoPromptPipelineResponse:
    """Build and validate a Colossyan prompt from the shared SlidePlan."""
    package = prompt_result.intermediate_package
    catalog = load_presentation_catalog(get_presentation_catalog_path(settings))
    base_profile = load_avatar_profile(get_avatar_profile_path(settings))
    validated_pres = (
        validate_presentation_settings(presentation_settings, catalog)
        if presentation_settings is not None
        else default_presentation_settings(catalog)
    )
    video_plan = generate_video_script_plan(
        package,
        prompt_result.slide_plan,
        settings,
        mode=narration_mode,
        max_scene_chars=max_scene_chars,
        presentation_settings=validated_pres,
        avatar_profile=base_profile,
        presentation_catalog=catalog,
    )
    compiled_video_prompt = compile_colossyan_video_prompt(
        package,
        video_plan,
        presentation_settings=validated_pres,
        avatar_profile=base_profile,
        presentation_catalog=catalog,
    )
    gate_result = enforce_video_prompt_gate(
        package,
        prompt_result.slide_plan,
        video_plan,
        compiled_video_prompt,
    )
    subtitles_text = video_plan.untimed_subtitles_text or compile_untimed_subtitles(video_plan)
    return VideoPromptPipelineResponse(
        sop_id=prompt_result.sop_id,
        subcategory_code=prompt_result.subcategory_code,
        total_scenes=video_plan.total_scenes,
        watermark_banner=video_plan.watermark_banner,
        traceability_passed=prompt_result.traceability_passed and gate_result.passed,
        saved_json_path=prompt_result.saved_json_path,
        grounding_report=prompt_result.grounding_report,
        intermediate_package=package,
        presentation_settings=video_plan.presentation_settings,
        presentation_settings_sha256=video_plan.presentation_settings_sha256,
        untimed_subtitles_text=subtitles_text,
        video_script_plan=video_plan,
        compiled_video_prompt_markdown=compiled_video_prompt,
    )


_DEFAULT_PARSE_SOP_PDF = parse_sop_pdf


def ingest_sop_pdf(
    pdf_path: Path,
    settings: Settings,
    *,
    asset_directory: Path | None = None,
    source_visuals: list[SourceVisual] | None = None,
    reviews: tuple[VisualRegionReview, ...] = (),
    separate_reviewed_figure_text: bool = False,
) -> ParsedSOPDocument:
    """Ingest an SOP PDF using configured Docling or PyMuPDF extraction."""
    if parse_sop_pdf is not _DEFAULT_PARSE_SOP_PDF:
        return parse_sop_pdf(pdf_path)
    if settings.ingestion_provider == "pdf_reader":
        if asset_directory is not None:
            return parse_sop_pdf_with_pdf_reader(
                pdf_path, assets_output_dir=asset_directory / "embedded",
                source_visuals=source_visuals, source_visual_directory=asset_directory / "original",
                visual_reviews=reviews,
                separate_reviewed_figure_text=separate_reviewed_figure_text,
            )
        return parse_sop_pdf_with_pdf_reader(pdf_path)
    if asset_directory is not None:
        return parse_sop_pdf(pdf_path, assets_output_dir=asset_directory / "embedded")
    return parse_sop_pdf(pdf_path)


def _classify_and_map(parsed_doc: ParsedSOPDocument, settings: Settings) -> IntermediateJSONPackage:
    return map_parsed_sop_to_package(parsed_doc, classify_sop(parsed_doc, settings), settings)


def run_pdf_extraction_stages(
    pdf_path: Path,
    settings: Settings,
) -> IntermediateJSONPackage:
    """Execute Stages 1->2 (configured PDF ingestion + classification + structured mapping)."""
    parsed_doc = ingest_sop_pdf(pdf_path, settings)
    return _classify_and_map(parsed_doc, settings)


_DEFAULT_RUN_PDF_EXTRACTION_STAGES = run_pdf_extraction_stages


def extract_uploaded_pdf(
    content: bytes,
    filename: str | None,
    settings: Settings,
    strict_grounding: bool = False,
    *,
    require_readable_text: bool = False,
) -> tuple[IntermediateJSONPackage, SourceGroundingReport | None, tuple[AnnexureFormSpec, ...]]:
    """Write the upload into a temp directory, run Stages 1->2.5, and clean up."""
    safe_filename = _sanitize_upload_filename(filename)
    tmp_dir = Path(tempfile.mkdtemp(prefix="sop_upload_"))
    try:
        tmp_path = tmp_dir / safe_filename
        tmp_path.write_bytes(content)

        parsed_doc: ParsedSOPDocument | None = None
        if run_pdf_extraction_stages is _DEFAULT_RUN_PDF_EXTRACTION_STAGES:
            parsed_doc = ingest_sop_pdf(tmp_path, settings)
            if require_readable_text and not (
                parsed_doc.front_matter_markdown.strip()
                or any(chunk.content_markdown.strip() for chunk in parsed_doc.chunks)
            ):
                raise PDFQualityError("No readable text could be extracted from the uploaded PDF.")
            package = _classify_and_map(parsed_doc, settings)
        else:
            extracted = run_pdf_extraction_stages(tmp_path, settings)
            if isinstance(extracted, tuple):
                parsed_doc, package = extracted
            else:
                package = extracted

        grounding_report = (
            validate_source_grounding(parsed_doc, package, strict=strict_grounding)
            if parsed_doc is not None
            else None
        )
        annex_forms: tuple[AnnexureFormSpec, ...] = ()
        if parsed_doc is not None and package.annexures:
            ann_crit = collect_annexure_criteria(parsed_doc, package.annexures)
            rec_reqs = [req.statement for mod in package.modules if mod.module_id == "M07" for req in mod.requirements]
            annex_forms = extract_annexure_forms(parsed_doc, package.annexures, ann_crit, rec_reqs)
        return package, grounding_report, annex_forms
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


async def _process_uploaded_pdf(
    file: UploadFile,
    settings: Settings,
    strict_grounding: bool = False,
    *,
    use_training_arrangement: bool = True,
    summarize_training_content: bool = True,
    summarization_mode: SummarizationMode | None = None,
    use_llm_summarization: bool = False,
    interactive: bool = False,
    vendor_id: VendorId = "microsoft_powerpoint_copilot",
    use_llm_interactive: bool = False,
    batch_size: int | None = None,
    annexure_forms: tuple[AnnexureFormSpec, ...] = (),
    require_readable_text: bool = False,
    branding: BrandingSnapshot | None = None,
) -> PromptPipelineResponse:
    """Run Stages 1->2.5->4 for an uploaded SOP PDF."""
    package, grounding_report, annex_forms = extract_uploaded_pdf(
        await file.read(), file.filename, settings, strict_grounding, require_readable_text=require_readable_text,
    )
    result = run_deterministic_prompt_stages(
        package,
        settings,
        use_training_arrangement=use_training_arrangement,
        summarize_training_content=summarize_training_content,
        use_llm_summarization=use_llm_summarization,
        branding=branding,
        summarization_mode=summarization_mode,
        interactive=interactive,
        vendor_id=vendor_id,
        use_llm_interactive=use_llm_interactive,
        batch_size=batch_size,
        annexure_forms=annex_forms,
    )
    if grounding_report is not None:
        result = result.model_copy(update={"grounding_report": grounding_report})
    return result


def _persist_if_requested(
    result: PromptPipelineResponse,
    save_to_disk: bool,
    output_dir: Path,
) -> PromptPipelineResponse:
    """Optionally write prompt and JSON artifacts to disk and record saved paths."""
    if not save_to_disk:
        return result
    prompt_path, json_path = save_prompt_artifacts(result, output_dir)
    return result.model_copy(
        update={
            "saved_prompt_path": str(prompt_path),
            "saved_json_path": str(json_path),
        }
    )


def _persist_video_if_requested(
    result: VideoPromptPipelineResponse,
    save_to_disk: bool,
    output_dir: Path,
) -> VideoPromptPipelineResponse:
    """Optionally save the video prompt, scene JSON, subtitles, and source package artifacts."""
    if not save_to_disk:
        return result
    video_path, json_path = save_video_prompt_artifacts(result, output_dir)
    safe_id = _sanitize_sop_id(result.sop_id)
    update: dict[str, Any] = {
        "saved_video_prompt_path": str(video_path),
        "saved_json_path": str(json_path),
        "saved_scene_json_path": str(output_dir / f"{safe_id}_VIDEO_SCENES.json"),
        "saved_subtitles_path": str(output_dir / f"{safe_id}_UNTIMED_SUBTITLES.txt"),
    }
    return result.model_copy(update=update)


async def _process_uploaded_pdf_for_video(
    file: UploadFile,
    settings: Settings,
    *,
    strict_grounding: bool = False,
    narration_mode: Literal["llm", "deterministic"] = "llm",
    max_scene_chars: int = 950,
    presentation_settings: PresentationSettings | dict[str, Any] | None = None,
) -> VideoPromptPipelineResponse:
    """Use the existing SOP extraction pipeline for a Colossyan PDF upload."""
    prompt_result = await _process_uploaded_pdf(
        file,
        settings,
        strict_grounding=strict_grounding,
        use_training_arrangement=False,
        require_readable_text=True,
    )
    return run_video_prompt_stages(
        prompt_result,
        settings,
        narration_mode=narration_mode,
        max_scene_chars=max_scene_chars,
        presentation_settings=presentation_settings,
    )


def _parse_presentation_settings_form(raw: str | None) -> dict[str, Any] | None:
    if raw is None or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail="Invalid presentation_settings JSON.") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=422, detail="presentation_settings must be a JSON object.")
    return parsed


def _register_exception_handlers(fastapi_app: FastAPI) -> None:
    """Map domain errors deterministically to HTTP status codes without tracebacks."""
    status_map: tuple[tuple[type[Exception], int, str], ...] = (
        (PDFQualityError, 400, "Extraction"),
        (EligibilityError, 403, "Approval Gate"),
        (ClassificationError, 422, "Classification"),
        (SourceGroundingError, 422, "Validation"),
        (TraceabilityGateError, 422, "Validation"),
        (TrainingContentConfigError, 503, "Training content"),
        (VideoSceneBudgetError, 422, "Video narration"),
        (VideoNarrationConfigError, 503, "Video narration"),
        (LLMRateLimitError, 429, "Classification"),
        (LLMProviderError, 502, "Classification"),
        (PDFReaderConfigError, 503, "Extraction"),
        (PPTClientConfigError, 503, "Export"),
        (PPTAPIError, 502, "Export"),
    )
    for exc_type, status_code, stage in status_map:

        async def _handler(
            _request: Request,
            exc: Exception,
            code: int = status_code,
            stage_label: str = stage,
        ) -> JSONResponse:
            msg = str(exc)
            detail = msg if msg.startswith("[") else f"[{stage_label}] {msg}"
            return JSONResponse(status_code=code, content={"detail": detail, "stage": stage_label})

        fastapi_app.add_exception_handler(exc_type, _handler)

    async def _avatar_error_handler(_request: Request, exc: AvatarProfileError) -> JSONResponse:
        code = 503 if exc.category in {"missing_profile", "missing_catalog"} else 422
        return JSONResponse(status_code=code, content={"detail": str(exc), "code": exc.category})

    fastapi_app.add_exception_handler(AvatarProfileError, _avatar_error_handler)


_register_exception_handlers(app)


@app.get("/health", response_model=HealthResponse)
def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Return service health and current draft-review override posture."""
    return HealthResponse(
        status="ok",
        version=app.version,
        allow_unapproved_draft_review=settings.allow_unapproved_draft_review,
    )


@app.post("/api/v1/sops/voice-blueprint", response_model=ExternalSlideBlueprint)
def make_voice_blueprint(
    package: IntermediateJSONPackage,
    settings: Settings = Depends(get_settings),
) -> ExternalSlideBlueprint:
    """Hand validated SOP content to the separate voice workflow."""
    return build_sop_voice_blueprint(package, settings)


@app.post("/api/v1/sops/compile-from-json", response_model=PromptPipelineResponse)
def compile_from_json(
    package: IntermediateJSONPackage,
    save_to_disk: bool = Query(default=True),
    summarize_mode: Literal["instructional", "verbatim"] = Query(default="instructional"),
    summarization_mode: SummarizationMode | None = Query(default=None),
    use_llm: bool = Query(default=False),
    interactive: bool = Query(default=False),
    vendor: VendorId = Query(default="microsoft_powerpoint_copilot"),
    batch_size: int | None = Query(default=None, ge=2, le=30),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
    branding: BrandingSnapshot | None = Depends(branding_for_prompt),
) -> PromptPipelineResponse:
    """Compile a validated IntermediateJSONPackage through Stages 3->4."""
    resolved_use_llm = (summarization_mode == "mode_c_hybrid_llm") or (use_llm and summarization_mode is None)
    result = run_deterministic_prompt_stages(
        package,
        settings,
        summarize_training_content=(summarize_mode == "instructional"),
        branding=branding,
        use_llm_summarization=resolved_use_llm,
        summarization_mode=summarization_mode,
        interactive=interactive,
        vendor_id=vendor,
        use_llm_interactive=use_llm,
        batch_size=batch_size,
    )
    return _persist_if_requested(result, save_to_disk, output_dir)


@app.post("/api/v1/sops/compile-interactive-from-json", response_model=PromptPipelineResponse)
def compile_interactive_from_json(
    package: IntermediateJSONPackage,
    save_to_disk: bool = Query(default=True),
    summarize_mode: Literal["instructional", "verbatim"] = Query(default="instructional"),
    summarization_mode: SummarizationMode | None = Query(default=None),
    use_llm: bool = Query(default=False),
    vendor: VendorId = Query(default="microsoft_powerpoint_copilot"),
    batch_size: int | None = Query(default=None, ge=2, le=30),
    branding: BrandingSnapshot | None = Depends(branding_for_prompt),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> PromptPipelineResponse:
    """Compile a validated IntermediateJSONPackage into an Interactive Storyboard and PPT prompt."""
    resolved_use_llm = (summarization_mode == "mode_c_hybrid_llm") or (use_llm and summarization_mode is None)
    result = run_deterministic_prompt_stages(
        package,
        settings,
        summarize_training_content=(summarize_mode == "instructional"),
        use_llm_summarization=resolved_use_llm,
        summarization_mode=summarization_mode,
        branding=branding,
        interactive=True,
        vendor_id=vendor,
        use_llm_interactive=use_llm,
        batch_size=batch_size,
    )
    return _persist_if_requested(result, save_to_disk, output_dir)


@app.post("/api/v1/assessments/generate")
def generate_separate_assessment(
    request: AssessmentRequest,
    save_to_disk: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> dict[str, object]:
    """Generate a separate draft assessment from the same validated SOP package."""
    assessment_dir = (
        output_dir / "assessments" / _sanitize_sop_id(request.intermediate_package.document_metadata.sop_id)
        if save_to_disk
        else None
    )
    try:
        return generate_assessment(
            request.intermediate_package,
            settings,
            count=request.count,
            mode=request.mode,
            output_dir=assessment_dir,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="Assessment generation failed; check the configured provider.",
        ) from exc


@app.post("/api/v1/sops/generate-prompt", response_model=PromptPipelineResponse)
async def generate_prompt(
    file: UploadFile = File(...),
    save_to_disk: bool = Query(default=True),
    strict_grounding: bool = Query(default=False),
    summarize_mode: Literal["instructional", "verbatim"] = Query(default="instructional"),
    summarization_mode: SummarizationMode | None = Query(default=None),
    use_llm: bool = Query(default=False),
    interactive: bool = Query(default=False),
    vendor: VendorId = Query(default="microsoft_powerpoint_copilot"),
    batch_size: int | None = Query(default=None, ge=2, le=30),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
    branding: BrandingSnapshot | None = Depends(branding_for_prompt),
) -> PromptPipelineResponse:
    """Process an uploaded SOP PDF through Stages 1->4 and return structured artifacts."""
    resolved_use_llm = (summarization_mode == "mode_c_hybrid_llm") or (use_llm and summarization_mode is None)
    result = await _process_uploaded_pdf(
        file,
        settings,
        strict_grounding=strict_grounding,
        summarize_training_content=(summarize_mode == "instructional"),
        branding=branding,
        use_llm_summarization=resolved_use_llm,
        summarization_mode=summarization_mode,
        interactive=interactive,
        vendor_id=vendor,
        use_llm_interactive=use_llm,
        batch_size=batch_size,
    )
    return _persist_if_requested(result, save_to_disk, output_dir)


@app.post("/api/v1/sops/generate-prompt/markdown")
async def generate_prompt_markdown(
    file: UploadFile = File(...),
    save_to_disk: bool = Query(default=True),
    strict_grounding: bool = Query(default=False),
    summarize_mode: Literal["instructional", "verbatim"] = Query(default="instructional"),
    summarization_mode: SummarizationMode | None = Query(default=None),
    use_llm: bool = Query(default=False),
    interactive: bool = Query(default=False),
    vendor: VendorId = Query(default="microsoft_powerpoint_copilot"),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
    branding: BrandingSnapshot | None = Depends(branding_for_prompt),
) -> PlainTextResponse:
    """Process an uploaded SOP PDF through Stages 1->4 and return raw Markdown."""
    resolved_use_llm = (summarization_mode == "mode_c_hybrid_llm") or (use_llm and summarization_mode is None)
    result = await _process_uploaded_pdf(
        file,
        settings,
        strict_grounding=strict_grounding,
        summarize_training_content=(summarize_mode == "instructional"),
        branding=branding,
        use_llm_summarization=resolved_use_llm,
        summarization_mode=summarization_mode,
        interactive=interactive,
        vendor_id=vendor,
        use_llm_interactive=use_llm,
    )
    result = _persist_if_requested(result, save_to_disk, output_dir)
    safe_sop_id = _sanitize_sop_id(result.sop_id)
    content = (
        result.compiled_interactive_prompt_markdown
        if interactive and result.compiled_interactive_prompt_markdown is not None
        else result.compiled_prompt_markdown
    )
    filename = (
        f"{safe_sop_id}_INTERACTIVE_POWERPOINT_PROMPT.md"
        if interactive
        else f"{safe_sop_id}_POWERPOINT_TRAINING_PROMPT.md"
    )
    return PlainTextResponse(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"'
        },
    )


_AVATAR_IMAGES_DIR = (
    Path(__file__).resolve().parents[2] / "frontend" / "public" / "images" / "avatars"
)


@app.get("/images/avatars/{filename}", include_in_schema=False)
def get_avatar_preview_image(filename: str) -> FileResponse:
    """Serve avatar preview PNG assets safely by validated filename."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.png", filename):
        raise HTTPException(status_code=404, detail="Avatar preview image not found.")
    candidate = (_AVATAR_IMAGES_DIR / filename).resolve()
    if candidate.parent != _AVATAR_IMAGES_DIR.resolve() or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Avatar preview image not found.")
    return FileResponse(candidate, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/v1/video-prompts/presentation-catalog")
def get_video_prompt_presentation_catalog(
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Return configurable AI avatar, position, size, gesture, tone, theme, typography, and layout options."""
    catalog = load_presentation_catalog(get_presentation_catalog_path(settings))
    return {"catalog": catalog}


@app.get("/api/v1/video-prompts/avatar-profile")
def get_video_prompt_avatar_profile(
    avatar_id: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Return the selected or default reusable AI Avatar Profile configuration."""
    catalog = load_presentation_catalog(get_presentation_catalog_path(settings))
    base_profile = load_avatar_profile(get_avatar_profile_path(settings))
    profile = resolve_catalog_avatar_profile(
        avatar_id=avatar_id, catalog=catalog, base_profile=base_profile
    )
    return {"avatar_profile": profile.model_dump(mode="json")}


@app.put("/api/v1/video-prompts/avatar-profile")
def update_video_prompt_avatar_profile(
    payload: dict[str, Any] = Body(...),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Validate and update the selected or default reusable AI Avatar Profile configuration."""
    candidate = (
        payload.get("avatar_profile")
        if isinstance(payload, dict) and "avatar_profile" in payload
        else payload
    )
    avatar_id = payload.get("avatar_id") if isinstance(payload, dict) else None
    catalog_path = get_presentation_catalog_path(settings)
    profile_path = get_avatar_profile_path(settings)
    if avatar_id:
        profile = save_catalog_avatar_profile(
            candidate,
            avatar_id=str(avatar_id),
            catalog_path=catalog_path,
            profile_path=profile_path,
        )
    else:
        profile = save_avatar_profile(candidate, profile_path)
    return {"status": "saved", "avatar_profile": profile.model_dump(mode="json")}


@app.post("/api/v1/video-prompts/presentation-settings/validate")
def validate_video_presentation_settings(
    payload: dict[str, Any] = Body(...),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Validate user-provided presentation settings against the backend catalog."""
    raw = (
        payload.get("presentation_settings")
        if isinstance(payload, dict) and "presentation_settings" in payload
        else payload
    )
    catalog = load_presentation_catalog(get_presentation_catalog_path(settings))
    base_profile = load_avatar_profile(get_avatar_profile_path(settings))
    validated = validate_presentation_settings(raw, catalog)
    resolved = resolve_effective_presentation(validated, base_profile, catalog)
    return {
        "valid": True,
        "presentation_settings": resolved["settings"],
        "presentation_settings_sha256": resolved["settings_sha256"],
        "resolved_summary": {
            "avatar_enabled": resolved["avatar_enabled"],
            "avatar_name": resolved["avatar_entry"].get("name"),
            "avatar_position": resolved["avatar_position"] if resolved["avatar_enabled"] else "",
            "avatar_size": resolved["avatar_size"] if resolved["avatar_enabled"] else "",
            "gesture_style": resolved["gesture_style"] if resolved["avatar_enabled"] else "",
            "presenter_tone": resolved["presenter_tone"],
            "speaking_speed": resolved["speaking_speed"],
            "pauses": resolved["pauses"],
            "text_theme": resolved["theme"].get("theme_name"),
            "typography": resolved["typography"],
            "layout_mode": resolved["scene_layout"]["mode"],
            "default_layout": resolved["scene_layout"]["default_layout"],
        },
    }


@app.post("/api/v1/video-prompts/preview-scenes")
def preview_video_scenes(
    request: VideoScenePreviewRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Preview scene layouts, avatar cues, narration, and subtitles without mutating SOP facts."""
    catalog = load_presentation_catalog(get_presentation_catalog_path(settings))
    base_profile = load_avatar_profile(get_avatar_profile_path(settings))
    validated_pres = (
        validate_presentation_settings(request.presentation_settings, catalog)
        if request.presentation_settings is not None
        else default_presentation_settings(catalog)
    )
    eligibility = evaluate_eligibility(request.intermediate_package, settings)
    slide_plan = build_slide_plan(
        request.intermediate_package,
        eligibility,
        max_requirements_per_slide=settings.max_requirements_per_slide,
    )
    if request.existing_video_script_plan is not None:
        plan = apply_presentation_settings_to_plan(
            request.intermediate_package,
            slide_plan,
            request.existing_video_script_plan,
            settings,
            presentation_settings=validated_pres,
            avatar_profile=base_profile,
            presentation_catalog=catalog,
        )
    else:
        plan = generate_video_script_plan(
            request.intermediate_package,
            slide_plan,
            settings,
            mode=request.narration_mode,
            max_scene_chars=request.max_scene_chars,
            presentation_settings=validated_pres,
            avatar_profile=base_profile,
            presentation_catalog=catalog,
        )
    outdated = bool(
        request.compiled_presentation_settings_sha256
        and request.compiled_presentation_settings_sha256 != plan.presentation_settings_sha256
    )
    return {
        "sop_id": request.intermediate_package.document_metadata.sop_id,
        "total_scenes": plan.total_scenes,
        "watermark_banner": plan.watermark_banner,
        "presentation_settings": plan.presentation_settings,
        "presentation_settings_sha256": plan.presentation_settings_sha256,
        "prompt_outdated": outdated,
        "untimed_subtitles_text": plan.untimed_subtitles_text,
        "video_script_plan": plan.model_dump(mode="json"),
    }


@app.post("/api/v1/video-prompts/sessions")
def create_video_prompt_session(
    request: VideoSessionCreateRequest,
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> dict[str, Any]:
    """Create a persisted customization session for an approved IntermediateJSONPackage."""
    evaluate_eligibility(request.intermediate_package, settings)
    catalog = load_presentation_catalog(get_presentation_catalog_path(settings))
    validated_pres = (
        validate_presentation_settings(request.presentation_settings, catalog)
        if request.presentation_settings is not None
        else default_presentation_settings(catalog)
    )
    session_id = uuid4().hex
    settings_sha = presentation_settings_digest(validated_pres)
    record = VideoSessionRecord(
        session_id=session_id,
        sop_id=request.intermediate_package.document_metadata.sop_id,
        intermediate_package=request.intermediate_package,
        presentation_settings=validated_pres.model_dump(mode="json"),
        presentation_settings_sha256=settings_sha,
        narration_mode=request.narration_mode,
        max_scene_chars=request.max_scene_chars,
        prompt_outdated=False,
    )
    _write_video_session(output_dir, record)
    return {
        "session_id": session_id,
        "sop_id": record.sop_id,
        "presentation_settings": record.presentation_settings,
        "presentation_settings_sha256": record.presentation_settings_sha256,
        "prompt_outdated": False,
    }


@app.get("/api/v1/video-prompts/sessions/{session_id}")
def get_video_prompt_session(
    session_id: str,
    output_dir: Path = Depends(get_output_dir),
) -> dict[str, Any]:
    """Retrieve a persisted video prompt customization session and its staleness state."""
    record = _read_video_session(output_dir, session_id)
    return record.model_dump(mode="json")


@app.put("/api/v1/video-prompts/sessions/{session_id}/presentation-settings")
def update_video_session_presentation_settings(
    session_id: str,
    payload: dict[str, Any] = Body(...),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> dict[str, Any]:
    """Validate & save presentation settings for a session, marking prior prompts outdated on change."""
    record = _read_video_session(output_dir, session_id)
    raw = (
        payload.get("presentation_settings")
        if isinstance(payload, dict) and "presentation_settings" in payload
        else payload
    )
    catalog = load_presentation_catalog(get_presentation_catalog_path(settings))
    base_profile = load_avatar_profile(get_avatar_profile_path(settings))
    validated = validate_presentation_settings(raw, catalog)
    new_sha = presentation_settings_digest(validated)

    has_compiled = bool(record.compiled_video_prompt_markdown)
    outdated = bool(
        has_compiled
        and record.compiled_presentation_settings_sha256 is not None
        and record.compiled_presentation_settings_sha256 != new_sha
    )
    updated_plan: VideoScriptPlan | None = record.video_script_plan
    if updated_plan is not None:
        eligibility = evaluate_eligibility(record.intermediate_package, settings)
        slide_plan = build_slide_plan(
            record.intermediate_package,
            eligibility,
            max_requirements_per_slide=settings.max_requirements_per_slide,
        )
        updated_plan = apply_presentation_settings_to_plan(
            record.intermediate_package,
            slide_plan,
            updated_plan,
            settings,
            presentation_settings=validated,
            avatar_profile=base_profile,
            presentation_catalog=catalog,
        )
    updated = record.model_copy(
        update={
            "presentation_settings": validated.model_dump(mode="json"),
            "presentation_settings_sha256": new_sha,
            "prompt_outdated": outdated,
            "video_script_plan": updated_plan,
            "untimed_subtitles_text": (
                updated_plan.untimed_subtitles_text if updated_plan is not None else record.untimed_subtitles_text
            ),
        }
    )
    _write_video_session(output_dir, updated)
    return {
        "session_id": session_id,
        "status": "saved",
        "presentation_settings": updated.presentation_settings,
        "presentation_settings_sha256": updated.presentation_settings_sha256,
        "prompt_outdated": updated.prompt_outdated,
        "video_script_plan": updated.video_script_plan.model_dump(mode="json") if updated.video_script_plan else None,
    }


@app.post(
    "/api/v1/video-prompts/sessions/{session_id}/generate",
    response_model=VideoPromptPipelineResponse,
)
def generate_video_prompt_from_session(
    session_id: str,
    save_to_disk: bool = Query(default=False),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> VideoPromptPipelineResponse:
    """Regenerate and persist the validated Colossyan prompt from a session's settings."""
    record = _read_video_session(output_dir, session_id)
    prompt_result = run_deterministic_prompt_stages(
        record.intermediate_package,
        settings,
        use_training_arrangement=False,
    )
    result = run_video_prompt_stages(
        prompt_result,
        settings,
        narration_mode=record.narration_mode,
        max_scene_chars=record.max_scene_chars,
        presentation_settings=record.presentation_settings,
    )
    result = result.model_copy(update={"session_id": session_id, "prompt_outdated": False})
    updated = record.model_copy(
        update={
            "compiled_presentation_settings_sha256": result.presentation_settings_sha256,
            "prompt_outdated": False,
            "video_script_plan": result.video_script_plan,
            "compiled_video_prompt_markdown": result.compiled_video_prompt_markdown,
            "untimed_subtitles_text": result.untimed_subtitles_text,
        }
    )
    _write_video_session(output_dir, updated)
    return _persist_video_if_requested(result, save_to_disk, output_dir)


def _artifact_download_response(
    *,
    artifact: Literal["markdown", "scene-json", "subtitles"],
    package: IntermediateJSONPackage,
    video_plan: VideoScriptPlan,
    compiled_markdown: str,
    settings: Settings,
) -> Response:
    safe_id = _sanitize_sop_id(package.document_metadata.sop_id)
    eligibility = evaluate_eligibility(package, settings)
    slide_plan = build_slide_plan(
        package,
        eligibility,
        max_requirements_per_slide=settings.max_requirements_per_slide,
    )
    enforce_video_prompt_gate(package, slide_plan, video_plan, compiled_markdown)
    if artifact == "markdown":
        return PlainTextResponse(
            content=compiled_markdown,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{safe_id}_COLOSSYAN_VIDEO_PROMPT.md"',
                "Cache-Control": "no-store",
            },
        )
    if artifact == "scene-json":
        return JSONResponse(
            content=video_plan.model_dump(mode="json"),
            headers={
                "Content-Disposition": f'attachment; filename="{safe_id}_VIDEO_SCENES.json"',
                "Cache-Control": "no-store",
            },
        )
    subtitles = video_plan.untimed_subtitles_text or compile_untimed_subtitles(video_plan)
    return PlainTextResponse(
        content=subtitles,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_id}_UNTIMED_SUBTITLES.txt"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/v1/video-prompts/sessions/{session_id}/download/{artifact}")
def download_video_session_artifact(
    session_id: str,
    artifact: Literal["markdown", "scene-json", "subtitles"],
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> Response:
    """Download validated Markdown, Scene JSON, or untimed subtitles for a fresh session."""
    record = _read_video_session(output_dir, session_id)
    if not record.compiled_video_prompt_markdown or record.video_script_plan is None:
        raise HTTPException(status_code=404, detail="Video prompt has not been generated for this session.")
    if (
        record.prompt_outdated
        or record.compiled_presentation_settings_sha256 != record.presentation_settings_sha256
    ):
        raise HTTPException(
            status_code=409,
            detail="Presentation settings changed after generation. Regenerate the video prompt before downloading.",
        )
    return _artifact_download_response(
        artifact=artifact,
        package=record.intermediate_package,
        video_plan=record.video_script_plan,
        compiled_markdown=record.compiled_video_prompt_markdown,
        settings=settings,
    )


@app.post("/api/v1/video-prompts/download/{artifact}")
def download_validated_video_artifact(
    artifact: Literal["markdown", "scene-json", "subtitles"],
    request: VideoPromptDownloadRequest,
    settings: Settings = Depends(get_settings),
) -> Response:
    """Validate freshness and GxP gates before downloading Markdown, Scene JSON, or untimed subtitles."""
    catalog = load_presentation_catalog(get_presentation_catalog_path(settings))
    base_profile = load_avatar_profile(get_avatar_profile_path(settings))
    validated_pres = (
        validate_presentation_settings(request.presentation_settings, catalog)
        if request.presentation_settings is not None
        else default_presentation_settings(catalog)
    )
    current_sha = presentation_settings_digest(validated_pres)
    plan_sha = request.video_script_plan.presentation_settings_sha256
    if (
        (request.expected_settings_sha256 and request.expected_settings_sha256 != current_sha)
        or (plan_sha and plan_sha != current_sha)
    ):
        raise HTTPException(
            status_code=409,
            detail="Presentation settings changed after generation. Regenerate the video prompt before downloading.",
        )
    compiled_md = request.compiled_video_prompt_markdown or compile_colossyan_video_prompt(
        request.intermediate_package,
        request.video_script_plan,
        presentation_settings=validated_pres,
        avatar_profile=base_profile,
        presentation_catalog=catalog,
    )
    return _artifact_download_response(
        artifact=artifact,
        package=request.intermediate_package,
        video_plan=request.video_script_plan,
        compiled_markdown=compiled_md,
        settings=settings,
    )


@app.post(
    "/api/v1/sops/generate-video-prompt",
    response_model=VideoPromptPipelineResponse,
)
async def generate_video_prompt(
    file: UploadFile = File(...),
    presentation_settings: str | None = Form(default=None),
    save_to_disk: bool = Query(default=True),
    strict_grounding: bool = Query(default=False),
    narration_mode: Literal["llm", "deterministic"] = Query(default="llm"),
    max_scene_chars: int = Query(default=950, ge=1),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> VideoPromptPipelineResponse:
    """Build a Colossyan prompt from an uploaded SOP and the shared SlidePlan."""
    parsed_pres = _parse_presentation_settings_form(presentation_settings)
    result = await _process_uploaded_pdf_for_video(
        file,
        settings,
        strict_grounding=strict_grounding,
        narration_mode=narration_mode,
        max_scene_chars=max_scene_chars,
        presentation_settings=parsed_pres,
    )
    return _persist_video_if_requested(result, save_to_disk, output_dir)


@app.post("/api/v1/sops/generate-video-prompt/markdown")
async def generate_video_prompt_markdown(
    file: UploadFile = File(...),
    presentation_settings: str | None = Form(default=None),
    save_to_disk: bool = Query(default=True),
    strict_grounding: bool = Query(default=False),
    narration_mode: Literal["llm", "deterministic"] = Query(default="llm"),
    max_scene_chars: int = Query(default=950, ge=1),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> PlainTextResponse:
    """Return a copy-paste-ready Colossyan prompt for an uploaded SOP PDF."""
    parsed_pres = _parse_presentation_settings_form(presentation_settings)
    result = await _process_uploaded_pdf_for_video(
        file,
        settings,
        strict_grounding=strict_grounding,
        narration_mode=narration_mode,
        max_scene_chars=max_scene_chars,
        presentation_settings=parsed_pres,
    )
    result = _persist_video_if_requested(result, save_to_disk, output_dir)
    safe_sop_id = _sanitize_sop_id(result.sop_id)
    return PlainTextResponse(
        content=result.compiled_video_prompt_markdown,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'inline; filename="{safe_sop_id}_COLOSSYAN_VIDEO_PROMPT.md"'
            )
        },
    )


@app.post(
    "/api/v1/sops/compile-video-from-json",
    response_model=VideoPromptPipelineResponse,
)
def compile_video_from_json(
    payload: dict[str, Any] = Body(...),
    save_to_disk: bool = Query(default=True),
    narration_mode: Literal["llm", "deterministic"] = Query(default="llm"),
    max_scene_chars: int = Query(default=950, ge=1),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> VideoPromptPipelineResponse:
    """Compile a video prompt from a validated JSON package without PDF re-parsing."""
    try:
        if isinstance(payload, dict) and "intermediate_package" in payload:
            req = VideoCompileFromJsonRequest.model_validate(payload)
            package = req.intermediate_package
            pres_settings = req.presentation_settings
        else:
            package = IntermediateJSONPackage.model_validate(payload)
            pres_settings = None
    except ValidationError as exc:
        raise HTTPException(
            status_code=422, detail=exc.errors(include_input=False)
        ) from exc

    prompt_result = run_deterministic_prompt_stages(
        package,
        settings,
        use_training_arrangement=False,
    )
    result = run_video_prompt_stages(
        prompt_result,
        settings,
        narration_mode=narration_mode,
        max_scene_chars=max_scene_chars,
        presentation_settings=pres_settings,
    )
    return _persist_video_if_requested(result, save_to_disk, output_dir)


@app.post(
    "/api/v1/sops/generate-pptx-from-json",
    response_class=Response,
    responses={200: {"content": {PPTX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}}}},
)
def generate_pptx_from_json(
    package: IntermediateJSONPackage,
    bundle: bool = Query(default=False),
    preview: bool = Query(default=False),
    training_mode: TrainingMode | None = Query(default=None),
    summarization_mode: SummarizationMode | None = Query(default=None),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> Response:
    """Download an editable PowerPoint rendered directly from validated JSON."""
    source_hash = package.document_metadata.source_sha256
    # Legacy JSON may reference public sample assets for its own source revision.
    root = output_dir / "visual_assets"
    revision_dir = root / source_hash if re.fullmatch(r"[a-f0-9]{64}", source_hash) else None
    asset_root = revision_dir if revision_dir and revision_dir.resolve().parent == root.resolve() else None
    if training_mode and not bundle:
        raise HTTPException(status_code=422, detail="Training mode requires bundle=true for the full source references.")
    effective_training_mode = training_mode or (
        "balanced" if bundle and summarization_mode is not None else None
    )
    result = build_powerpoint(
        package, settings, asset_root=asset_root, training_mode=effective_training_mode,
        summarization_mode=summarization_mode,
    )
    safe_sop_id = _sanitize_sop_id(package.document_metadata.sop_id)
    if bundle:
        with tempfile.TemporaryDirectory(prefix="sop_deck_") as workdir:
            content = make_pptx_bundle(result, package, safe_sop_id, Path(workdir), settings, preview=preview)
        return _pptx_bundle_response(content, safe_sop_id)
    final = result.final_validation
    if not final or not final.automated_checks_passed:
        raise TraceabilityGateError("Saved PowerPoint validation failed. Request bundle=true for the report.")
    return Response(
        result.content,
        media_type=PPTX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_sop_id}_TRAINING.pptx"',
            "X-PPTX-Slide-Count": str(result.slide_count),
            "X-PPTX-Visual-Warning-Count": str(len(result.visual_warnings)),
            "X-PPTX-Layout-Issue-Count": str(len(result.layout_report.issues)) if result.layout_report else "0",
            "X-PPTX-Validation-Status": final.status,
            "Cache-Control": "no-store",
        },
    )


def _pptx_bundle_response(content: bytes, safe_sop_id: str) -> Response:
    return Response(content, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{safe_sop_id}_PPTX_ARTIFACTS.zip"',
        "Cache-Control": "no-store",
    })


@app.post("/api/v1/sops/generate-pptx-from-pdf", response_class=Response)
def generate_pptx_from_pdf(
    file: UploadFile = File(...),
    visual_review: str | None = Form(default=None),
    strict_grounding: bool = Query(default=False),
    preview: bool = Query(default=False),
    training_mode: TrainingMode | None = Query(default=None),
    summarization_mode: SummarizationMode | None = Query(default=None),
    ai_storyboard: bool = Query(default=False),
    save_actual: bool = Query(default=False),
    animate: bool = Query(default=False),
    presentation_mode: Literal["production", "visual_training"] = Query(default="production"),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
) -> Response:
    """Generate and validate a review bundle in an isolated upload workspace."""
    mode = training_mode or "balanced"
    visual_training = presentation_mode == "visual_training"
    complete_inventory = save_actual or visual_training
    started = perf_counter()
    timings = {}
    stem = "UPLOAD_" + _sanitize_sop_id(Path(_sanitize_upload_filename(file.filename)).stem)[:100]

    def respond(content: bytes, candidate: str) -> Response:
        if save_actual:
            content = publish_actual_ppt(content, candidate, output_dir, mode=mode, animate=animate)
        return _pptx_bundle_response(content, candidate)

    try:
        reviews = TypeAdapter(tuple[VisualRegionReview, ...]).validate_json(visual_review) if visual_review else ()
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="Invalid visual-region review JSON.") from exc
    with tempfile.TemporaryDirectory(prefix="sop_deck_") as temporary:
        directory = Path(temporary)
        pdf_path = directory / _sanitize_upload_filename(file.filename)
        assets = directory / "assets"
        with pdf_path.open("wb") as output:
            shutil.copyfileobj(file.file, output)
        captured: list[SourceVisual] = []
        try:
            parsed = ingest_sop_pdf(pdf_path, settings, asset_directory=assets,
                                    source_visuals=captured, reviews=reviews,
                                    separate_reviewed_figure_text=complete_inventory)
        except (PDFQualityError, PDFReaderConfigError) as exc:
            if visual_training:
                evidence = blocked_visual_review(stem, pdf_path.name, type(exc).__name__, str(exc))
                return _pptx_bundle_response(publish_visual_review(evidence, stem, output_dir), stem)
            if save_actual:
                return respond(failed_extraction_bundle(stem, pdf_path.name, type(exc).__name__, str(exc)), stem)
            raise
        except ValueError as exc:
            if isinstance(exc, PDFQualityError) or not reviews:
                raise
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            package = extract_pdf_inventory(parsed, settings) if complete_inventory else _classify_and_map(parsed, settings)
            stem = _sanitize_sop_id(package.document_metadata.sop_id)
            evaluate_eligibility(package, settings)
        except (SourceInventoryError, ClassificationError, EligibilityError, LLMProviderError, LLMRateLimitError) as exc:
            if visual_training:
                evidence = blocked_visual_review(stem, pdf_path.name, type(exc).__name__,
                                                 "Eligibility, category routing or exact inventory could not be verified.",
                                                 parsed.quality_report.source_sha256)
                return _pptx_bundle_response(publish_visual_review(evidence, stem, output_dir), stem)
            if not save_actual:
                raise
            return respond(failed_extraction_bundle(
                stem, pdf_path.name, type(exc).__name__, str(exc) if isinstance(exc, SourceInventoryError) else None,
            ), stem)
        timings["ingestion_and_inventory"] = round(perf_counter() - started, 3)
        started = perf_counter()
        grounding = validate_source_grounding(
            parsed, package, strict=complete_inventory or strict_grounding, raise_on_strict=False, verify_claims=True,
            verify_sequence=complete_inventory,
        )
        timings["strict_source_grounding"] = round(perf_counter() - started, 3)
        if visual_training and not grounding.passed:
            inventory = bind_source_visuals(package, parsed.quality_report.source_sha256, captured)
            evidence = make_visual_review(parsed, package, grounding, inventory, (), pdf_path, directory, settings,
                                          ai_requested=False, stage_times=timings)
            return _pptx_bundle_response(publish_visual_review(evidence, stem, output_dir), stem)
        if (grounding.status == "FAIL" or (save_actual and grounding.status != "PASS")
                or any(claim.status != "verified" for claim in grounding.claim_evidence)):
            content = make_pptx_bundle(None, package, stem, directory, settings,
                                       preview=False, grounding=grounding, storyboard_requested=ai_storyboard,
                                       include_source_inventory=save_actual)
            return respond(content, stem)
        try:
            inventory = (
                bind_source_visuals(package, parsed.quality_report.source_sha256, captured)
                if settings.ingestion_provider == "pdf_reader" else
                extract_source_visual_inventory(pdf_path, package, assets / "original", reviews)
            )
        except ValueError as exc:
            if isinstance(exc, PDFQualityError):
                raise
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if visual_training:
            evidence = make_visual_review(parsed, package, grounding, inventory,
                                          collect_annexure_criteria(parsed, package.annexures), pdf_path, directory,
                                          settings, ai_requested=ai_storyboard, stage_times=timings,
                                          summarization_mode=summarization_mode)
            return _pptx_bundle_response(publish_visual_review(evidence, stem, output_dir), stem)
        try:
            ann_criteria = collect_annexure_criteria(parsed, package.annexures)
            rec_rules = [req.statement for mod in package.modules if mod.module_id == "M07" for req in mod.requirements]
            ann_forms = extract_annexure_forms(parsed, package.annexures, ann_criteria, rec_rules)
            result = build_powerpoint(
                package, settings, asset_root=assets, visual_inventory=inventory,
                annexure_criteria=ann_criteria,
                annexure_forms=ann_forms,
                training_mode=mode if (save_actual or ai_storyboard or training_mode or summarization_mode is not None) else None,
                ai_storyboard=ai_storyboard and grounding.status == "PASS",
                summarization_mode=summarization_mode,
            )
        except TraceabilityGateError as exc:
            if not save_actual:
                raise
            return respond(failed_extraction_bundle(
                stem, pdf_path.name, "PPTX_LAYOUT_OR_CONTENT", str(exc), grounding=grounding.model_dump(mode="json"),
            ), stem)
        content = make_pptx_bundle(result, package, stem, directory, settings,
                                   preview=preview, grounding=grounding, inventory=inventory,
                                   storyboard_requested=ai_storyboard, include_source_inventory=save_actual)
    return respond(content, stem)


@app.post("/api/v1/sops/generate-ppt", response_model=PPTPipelineResponse)
async def generate_ppt(
    file: UploadFile = File(...),
    save_to_disk: bool = Query(default=True),
    strict_grounding: bool = Query(default=False),
    interactive: bool = Query(default=False),
    vendor: VendorId = Query(default="microsoft_powerpoint_copilot"),
    settings: Settings = Depends(get_settings),
    output_dir: Path = Depends(get_output_dir),
    ppt_client: ExternalPPTAPIClient = Depends(get_ppt_client),
    branding: BrandingSnapshot | None = Depends(branding_for_prompt),
) -> PPTPipelineResponse:
    """Process an uploaded SOP PDF through Stages 1->5 and submit to external PPT API."""
    result = await _process_uploaded_pdf(
        file,
        settings,
        strict_grounding=strict_grounding,
        branding=branding,
        interactive=interactive,
        vendor_id=vendor,
    )
    if result.grounding_report and result.grounding_report.status == "FAIL":
        raise SourceGroundingError("Confirmed source completeness failures block external PPT submission.")
    result = _persist_if_requested(result, save_to_disk, output_dir)
    prompt_to_send = (
        result.compiled_interactive_prompt_markdown
        if interactive and result.compiled_interactive_prompt_markdown is not None
        else result.compiled_prompt_markdown
    )
    ppt_request = build_ppt_request(
        package=result.intermediate_package,
        slide_plan=result.slide_plan,
        compiled_prompt=prompt_to_send,
    )
    ppt_job = await ppt_client.generate_presentation(ppt_request)
    if result.branding and result.branding.logo:
        warning = "The external PowerPoint service cannot receive a private logo attachment. Download the prompt and logo to attach them manually."
        result = result.model_copy(update={
            "branding": result.branding.model_copy(update={"warnings": (*result.branding.warnings, warning)}),
        })
    return PPTPipelineResponse(**result.model_dump(), ppt_job=ppt_job)
