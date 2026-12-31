"""Standalone external SlideBlueprint validation and normalization (zero PPT Builder dependencies)."""

from __future__ import annotations

from typing import Any

from ..core.schemas import SourceCitation
from .contracts import (
    BlueprintElement,
    BlueprintSlide,
    ElementType,
    ExternalBlueprintElement,
    ExternalSlideBlueprint,
    SlideBlueprint,
    SlideDimensions,
    VoiceValidationIssue,
)

DRAFT_WATERMARK_BANNER = "NOT APPROVED / INTERNAL REVIEW"


class VoiceEligibilityError(ValueError):
    """Raised when fail-closed GxP approval gating blocks SOP voice generation."""

_VISUAL_TYPES = frozenset({"image", "diagram", "visual"})
_NON_OPERATIONAL_ROLES = frozenset({"title", "objectives", "recap"})

_ELEMENT_TYPE_MAP: dict[str, ElementType] = {
    "title": "title",
    "bullet": "requirement",
    "bullets": "requirement",
    "table": "table_row",
    "table_row": "table_row",
    "checklist": "requirement",
    "procedure_step": "flow_step",
    "flow_step": "flow_step",
    "flowchart": "flow_step",
    "safety_warning": "warning",
    "warning": "warning",
    "timeline_sla": "requirement",
    "image": "visual",
    "diagram": "visual",
    "visual": "visual",
    "annexure": "annexure",
    "recap": "recap",
    "requirement": "requirement",
    "text": "requirement",
}


def flatten_external_content(content: str | list[str] | dict[str, Any]) -> str:
    """Convert string, bullet list, or structured table/flowchart dict into readable text."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "; ".join(str(item).strip() for item in content if str(item).strip())
    if isinstance(content, dict):
        parts: list[str] = []
        for key, value in content.items():
            if isinstance(value, list):
                joined = ", ".join(str(v).strip() for v in value if str(v).strip())
                if joined:
                    parts.append(f"{key}: {joined}")
            elif value is not None and str(value).strip():
                parts.append(f"{key}: {str(value).strip()}")
        return "; ".join(parts)
    return str(content).strip()


def resolve_blueprint_watermark(ext: ExternalSlideBlueprint) -> str:
    """Enforce fail-closed GxP approval gating for SOP-bound external blueprints."""
    if not ext.is_training_sop and ext.approval_status is None:
        return ext.watermark_banner

    status = ext.approval_status or "UNKNOWN"
    if status == "APPROVED":
        return ext.watermark_banner if ext.watermark_banner == DRAFT_WATERMARK_BANNER else ""
    if ext.allow_unapproved_draft_review:
        return DRAFT_WATERMARK_BANNER
    raise VoiceEligibilityError(
        f"Training voice generation blocked (fail-closed): approval_status is '{status}' "
        "and allow_unapproved_draft_review is false."
    )


def _format_visual_text(element: ExternalBlueprintElement) -> tuple[str, bool]:
    supplied_desc = (element.visual_description or element.caption or "").strip()
    raw_text = flatten_external_content(element.content)
    if supplied_desc and raw_text and supplied_desc not in raw_text:
        return f"{supplied_desc}. {raw_text}", True
    if supplied_desc:
        return supplied_desc, True
    if raw_text:
        return raw_text, True
    return "", False


def normalize_external_blueprint(
    ext: ExternalSlideBlueprint,
) -> tuple[SlideBlueprint, list[VoiceValidationIssue], list[str]]:
    """Validate and normalize an external PPT Generator blueprint without inventing missing data."""
    watermark = resolve_blueprint_watermark(ext)
    issues: list[VoiceValidationIssue] = []
    limitations: list[str] = []
    slides: list[BlueprintSlide] = []

    ordered_slides = sorted(ext.slides, key=lambda s: (s.slide_number, s.slide_id))
    for slide in ordered_slides:
        ordered_elements = sorted(slide.elements, key=lambda e: (e.reading_order, e.element_id))
        normalized_elements: list[BlueprintElement] = []
        is_operational = (slide.slide_role or "").lower() not in _NON_OPERATIONAL_ROLES

        for idx, el in enumerate(ordered_elements, start=1):
            is_visual = el.element_type in _VISUAL_TYPES
            if is_visual:
                text, has_desc = _format_visual_text(el)
                if not has_desc:
                    msg = (
                        f"Slide '{slide.slide_id}' element '{el.element_id}' ({el.element_type}) "
                        "has no supplied visual_description, caption, or text content; "
                        "no visual details will be narrated."
                    )
                    issues.append(
                        VoiceValidationIssue(
                            code="UNSUPPORTED_OR_UNDESCRIBED_VISUAL",
                            severity="warning",
                            slide_id=slide.slide_id,
                            element_id=el.element_id,
                            message=msg,
                        )
                    )
                    limitations.append(msg)
            else:
                text = flatten_external_content(el.content)
                if not text:
                    msg = (
                        f"Slide '{slide.slide_id}' element '{el.element_id}' ({el.element_type}) "
                        "contains empty content."
                    )
                    issues.append(
                        VoiceValidationIssue(
                            code="EMPTY_ELEMENT_CONTENT",
                            severity="warning",
                            slide_id=slide.slide_id,
                            element_id=el.element_id,
                            message=msg,
                        )
                    )
                    limitations.append(msg)

            citations: list[SourceCitation] = [ref.to_source_citation() for ref in el.source_refs]
            if ext.is_training_sop and is_operational and not is_visual and not citations:
                msg = (
                    f"Slide '{slide.slide_id}' element '{el.element_id}' has no source_refs; "
                    "source traceability is incomplete for SOP training release."
                )
                issues.append(
                    VoiceValidationIssue(
                        code="MISSING_SOURCE_REFERENCE",
                        severity="warning",
                        slide_id=slide.slide_id,
                        element_id=el.element_id,
                        message=msg,
                    )
                )
                limitations.append(msg)

            normalized_elements.append(
                BlueprintElement(
                    element_id=el.element_id,
                    ppt_shape_name=el.ppt_shape_name or f"{el.element_type}_{idx:02d}",
                    element_type=_ELEMENT_TYPE_MAP[el.element_type],
                    reading_order=el.reading_order,
                    text=text,
                    req_ids=list(el.req_ids),
                    source_citations=citations,
                    coordinates=el.coordinates,
                )
            )

        slides.append(
            BlueprintSlide(
                slide_id=slide.slide_id,
                slide_number=slide.slide_number,
                slide_title=slide.slide_title,
                lesson_kind=slide.slide_role or "module",
                module_id=slide.module_id,
                part_indicator=slide.part_indicator,
                elements=normalized_elements,
            )
        )

    sop_id = ext.sop_id or ext.presentation_id
    version = ext.version or "1.0"
    sha_prefix = (ext.source_sha256 or "external")[:12]
    blueprint = SlideBlueprint(
        schema_version=ext.schema_version,
        blueprint_id=f"{ext.presentation_id}:{version}:{sha_prefix}",
        sop_id=sop_id,
        version=version,
        source_sha256=ext.source_sha256 or "",
        watermark_banner=watermark,
        slide_size_emu=ext.slide_size_emu or SlideDimensions(width_emu=12192000, height_emu=6858000),
        slides=slides,
    )
    return blueprint, issues, limitations
