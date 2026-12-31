"""Translate a validated SOP package into the public voice blueprint contract."""

from pathlib import Path

from src.core.config import Settings as SOPSettings
from src.core.schemas import IntermediateJSONPackage, SourceCitation
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan

from ...core.config import Settings
from ..contracts import (
    BlueprintVoiceRequest,
    ExternalBlueprintElement,
    ExternalBlueprintSlide,
    ExternalSlideBlueprint,
    ExternalSourceRef,
    NarrationGranularity,
)
from ..providers import TTSProvider
from ..service import VoiceGenerationResult, synthesize_slide_blueprint


def build_sop_voice_blueprint(
    package: IntermediateJSONPackage, settings: SOPSettings | Settings,
) -> ExternalSlideBlueprint:
    decision = evaluate_eligibility(package, settings)
    plan = build_slide_plan(package, decision, settings.max_requirements_per_slide)
    metadata = package.document_metadata
    slides = [ExternalBlueprintSlide(
        slide_id="slide-001",
        slide_number=1,
        slide_title=metadata.title,
        slide_role="title",
        elements=[ExternalBlueprintElement(
            element_id="slide-001:title", element_type="title",
            content=metadata.title, reading_order=1,
        )],
    )]
    element_types = {
        "table": "table_row", "checklist": "checklist", "step_sequence": "procedure_step",
        "decision_flowchart": "flowchart", "timeline_sla": "timeline_sla",
        "warning_callout": "safety_warning", "labelled_diagram": "requirement",
    }
    for slide in plan.module_slides:
        slide_id = f"slide-{slide.slide_number:03d}"
        slides.append(ExternalBlueprintSlide(
            slide_id=slide_id,
            slide_number=slide.slide_number,
            slide_title=slide.slide_title.removeprefix(f"{slide.module_id}: "),
            slide_role="module",
            module_id=slide.module_id,
            part_indicator=slide.part_indicator,
            elements=[
                ExternalBlueprintElement(
                    element_id=f"{slide_id}:el-{position:02d}",
                    element_type=element_types[req.presentation],
                    content=list(dict.fromkeys([req.statement, *req.verbatim_limits, *req.exceptions])),
                    reading_order=position,
                    req_ids=[req.req_id],
                    source_refs=[_source_ref(req.source)],
                )
                for position, req in enumerate(slide.requirements, start=1)
            ],
        ))
    for slide in plan.annexure_slides:
        slide_id = f"slide-{slide.slide_number:03d}"
        slides.append(ExternalBlueprintSlide(
            slide_id=slide_id,
            slide_number=slide.slide_number,
            slide_title=slide.slide_title,
            slide_role="annexure",
            part_indicator=slide.part_indicator,
            elements=[
                ExternalBlueprintElement(
                    element_id=f"{slide_id}:el-{position:02d}", element_type="annexure",
                    content=[item.annexure_id, item.title, item.purpose],
                    reading_order=position, source_refs=[_source_ref(item.source)],
                )
                for position, item in enumerate(slide.annexures, start=1)
            ],
        ))
    return ExternalSlideBlueprint(
        presentation_id=metadata.sop_id,
        sop_id=metadata.sop_id,
        title=metadata.title,
        version=metadata.version,
        source_sha256=metadata.source_sha256,
        approval_status=package.review_status.approval_status,
        allow_unapproved_draft_review=settings.allow_unapproved_draft_review,
        watermark_banner=decision.watermark_banner,
        slides=slides,
    )


def _source_ref(source: SourceCitation) -> ExternalSourceRef:
    return ExternalSourceRef(section=source.section, page=source.page, page_end=source.page_end)


def generate_sop_voice_package(
    package: IntermediateJSONPackage,
    settings: Settings,
    *,
    granularity: NarrationGranularity = "element",
    voice_id: str | None = None,
    speed: float | None = None,
    include_mp3: bool = True,
    output_dir: Path | None = None,
    provider: TTSProvider | None = None,
) -> VoiceGenerationResult:
    request = BlueprintVoiceRequest(
        blueprint=build_sop_voice_blueprint(package, settings),
        granularity=granularity, voice_id=voice_id, speed=settings.tts_speed if speed is None else speed,
        include_mp3=include_mp3,
    )
    return synthesize_slide_blueprint(request, settings, output_dir=output_dir, provider=provider)
