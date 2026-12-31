"""Compile a validated video script plan into a Colossyan-ready Markdown prompt."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from src.core.schemas import IntermediateJSONPackage, PresentationSettings, SourceCitation
from src.prompt_engine.avatar_profile import (
    AvatarProfile,
    compile_global_avatar_instructions,
    load_avatar_profile,
    load_presentation_catalog,
    resolve_effective_presentation,
)
from src.prompt_engine.compiler import format_page_citation
from src.prompt_engine.video_narrator import VideoScene, VideoScriptPlan, build_subtitle_segments

DEFAULT_VIDEO_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2]
    / "templates"
    / "prompts"
    / "colossyan_video_prompt_template.md"
)

_VIDEO_SCENE_LOOP_RE = re.compile(
    r"<!--\s*BEGIN_VIDEO_SCENES_LOOP\s*-->(.*?)<!--\s*END_VIDEO_SCENES_LOOP\s*-->",
    flags=re.DOTALL,
)
_HTML_COMMENT_RE = re.compile(r"\s*<!--.*?-->", flags=re.DOTALL)
_UNREPLACED_TOKEN_RE = re.compile(r"\{\{[^{}]+\}\}")
_INTERNAL_ID_RE = re.compile(r"\b(?:M0[1-7](?:-REQ-\d{3,})?|VIS-\d{3,})\b")


def _replace_tokens(template_text: str, mapping: dict[str, str]) -> str:
    result = template_text
    for key, value in mapping.items():
        result = result.replace(f"{{{{{key}}}}}", value)
    return result


def _bullets(values: list[str]) -> str:
    return "\n".join(f"  - {value}" for value in values) if values else "  - None"


def _scene_watermark(banner: str) -> str:
    if banner:
        return banner
    return "APPROVED — no draft or internal-review watermark"


def _canonical_citation(citation: str) -> str:
    """Reformat a scene citation through the canonical page-citation helper."""
    try:
        section, page_text = citation.rsplit(" | p. ", maxsplit=1)
        if "-" in page_text:
            page_start, page_end = page_text.split("-", maxsplit=1)
            source = SourceCitation(
                section=section,
                page=int(page_start),
                page_end=int(page_end),
            )
        else:
            source = SourceCitation(section=section, page=int(page_text))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid source citation in video plan: {citation!r}") from exc
    return f"{source.section} | {format_page_citation(source)}"


def _resolve_plan_presentation(
    video_plan: VideoScriptPlan,
    presentation_settings: PresentationSettings | dict[str, Any] | None = None,
    avatar_profile: AvatarProfile | None = None,
    presentation_catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    catalog = presentation_catalog or load_presentation_catalog()
    base_profile = avatar_profile or load_avatar_profile()
    raw_settings = (
        presentation_settings
        if presentation_settings is not None
        else (video_plan.presentation_settings or None)
    )
    return resolve_effective_presentation(raw_settings, base_profile, catalog)


def _scene_avatar_block(scene: VideoScene) -> str:
    if not scene.avatar_enabled:
        return "- **Avatar Mode:** No On-Screen Avatar — Voiceover narration and SOP visuals only"
    actions_text = "; ".join(scene.avatar_actions) if scene.avatar_actions else "Maintain natural presenter posture"
    lines = [
        f"- **Selected Avatar:** {scene.avatar_name}",
        f"- **Avatar Position & Size:** position={scene.avatar_position}, size={scene.avatar_size}, camera={scene.camera_framing}",
        f"- **Gesture Style & Movements:** {scene.gesture_style} — {actions_text}",
        f"- **Facial Expression:** {scene.facial_expression or 'Attentive and professional'}",
        f"- **Body Language:** {scene.body_language or 'Upright presenter posture with steady eye contact'}",
    ]
    if scene.lip_sync_instruction:
        lines.append(f"- **Lip-Sync Instruction:** {scene.lip_sync_instruction}")
    return "\n".join(lines)


def _scene_layout_line(scene: VideoScene) -> str:
    base = f"{scene.layout_name} (mode: {scene.layout_mode})"
    if scene.layout_fallback_notice:
        return f"{base} — fallback to {scene.safe_effective_layout}: {scene.layout_fallback_notice}"
    if scene.layout_rationale:
        return f"{base} — {scene.layout_rationale}"
    return base


def _scene_theme_line(resolved_presentation: dict[str, Any]) -> str:
    theme = resolved_presentation.get("theme") or {}
    typo = resolved_presentation.get("typography") or {}
    return (
        f"{theme.get('theme_name', 'Corporate Blue')} "
        f"(background {theme.get('background_color', '#F2F7FB')}, "
        f"heading {theme.get('heading_color', '#0F3D5E')}, "
        f"body {theme.get('body_text_color', '#1E293B')}, "
        f"highlight {theme.get('highlight_color', '#1B7188')}); "
        f"heading font {typo.get('heading_font', 'Arial')}, "
        f"body font {typo.get('body_font', 'Open Sans')}, "
        f"size {typo.get('font_size', 'medium')}, "
        f"weight {typo.get('font_weight', 'regular')}, "
        f"alignment {typo.get('alignment', 'left')}, "
        f"subtitle style {typo.get('subtitle_style', 'highlighted')}"
    )


def _render_scenes(
    loop_template: str,
    plan: VideoScriptPlan,
    resolved_presentation: dict[str, Any],
) -> str:
    clean_block = _HTML_COMMENT_RE.sub("", loop_template).strip()
    theme_line = _scene_theme_line(resolved_presentation)
    rendered: list[str] = []
    for scene in plan.scenes:
        subtitles = scene.subtitle_segments or build_subtitle_segments(scene.spoken_narration)
        subtitle_timing_note = (
            f"External synchronization required (untimed text; style: {scene.subtitle_style})"
        )
        values = {
            "SCENE_NUMBER": str(scene.scene_number),
            "SCENE_TITLE": scene.scene_title,
            "SCENE_TYPE": scene.scene_type,
            "PART_INDICATOR": (
                "Single Scene"
                if re.fullmatch(r"\s*Single\s+Slide\s*", scene.part_indicator, re.IGNORECASE)
                else scene.part_indicator
            ),
            "SCENE_OBJECTIVE": scene.scene_objective or f"Present validated content for {scene.scene_title}.",
            "SCENE_LAYOUT": _scene_layout_line(scene),
            "SCENE_THEME_AND_TYPOGRAPHY": theme_line,
            "AVATAR_AND_LAYOUT": scene.avatar_and_layout,
            "SCENE_AVATAR_BLOCK": _scene_avatar_block(scene),
            "VISUAL_DESCRIPTION": scene.visual_description or scene.avatar_and_layout,
            "VISUAL_ASSET_REFS": _bullets(scene.visual_asset_refs),
            "ON_SCREEN_POINTS": _bullets(scene.on_screen_points),
            "VERBATIM_LIMITS": _bullets(scene.verbatim_limits),
            "EXCEPTIONS": _bullets(scene.exceptions),
            "VOICE_DIRECTION": scene.voice_direction or f"Tone: {scene.presenter_tone}",
            "SPOKEN_NARRATION": scene.spoken_narration,
            "SUBTITLE_TIMING_NOTE": subtitle_timing_note,
            "SUBTITLE_SEGMENTS": _bullets(subtitles),
            "SCENE_TRANSITION": scene.scene_transition or "Transition smoothly to the next scene in SOP order.",
            "SOURCE_CITATIONS": "; ".join(
                _canonical_citation(citation) for citation in scene.source_citations
            ) or "None",
            "SCENE_WATERMARK": _scene_watermark(plan.watermark_banner),
        }
        rendered.append(_replace_tokens(clean_block, values))
    return "\n\n".join(rendered)


def compile_colossyan_video_prompt(
    package: IntermediateJSONPackage,
    video_plan: VideoScriptPlan,
    template_path: Path | None = None,
    *,
    presentation_settings: PresentationSettings | dict[str, Any] | None = None,
    avatar_profile: AvatarProfile | None = None,
    presentation_catalog: dict[str, Any] | None = None,
) -> str:
    """Compile the validated package, scene plan, and presentation settings into Colossyan Markdown."""
    resolved_path = template_path or DEFAULT_VIDEO_TEMPLATE_PATH
    template_text = resolved_path.read_text(encoding="utf-8")
    loop_match = _VIDEO_SCENE_LOOP_RE.search(template_text)
    if loop_match is None:
        raise ValueError("Video prompt template is missing its scene loop markers.")

    if video_plan.total_scenes != len(video_plan.scenes):
        raise ValueError("VideoScriptPlan.total_scenes does not match its scenes array.")

    resolved_presentation = _resolve_plan_presentation(
        video_plan,
        presentation_settings=presentation_settings,
        avatar_profile=avatar_profile,
        presentation_catalog=presentation_catalog,
    )
    global_blocks = compile_global_avatar_instructions(
        resolved_presentation["effective_avatar_profile"],
        resolved_presentation,
    )

    watermark_rule = (
        f"Render `{video_plan.watermark_banner}` prominently on every scene."
        if video_plan.watermark_banner
        else "The SOP is APPROVED; do not show a draft or internal-review watermark."
    )
    pronunciation = _bullets(video_plan.pronunciation_guide)
    rendered_scenes = _render_scenes(loop_match.group(1), video_plan, resolved_presentation)
    compiled = _VIDEO_SCENE_LOOP_RE.sub(lambda _: rendered_scenes, template_text, count=1)
    compiled = _HTML_COMMENT_RE.sub("", compiled)
    compiled = _replace_tokens(
        compiled,
        {
            "SOP_ID": package.document_metadata.sop_id,
            "SOP_TITLE": package.document_metadata.title,
            "SOP_VERSION": package.document_metadata.version,
            "EFFECTIVE_DATE": package.document_metadata.effective_date or "Unassigned",
            "DEPARTMENT": package.document_metadata.department,
            "SUBCATEGORY_NAME": package.classification.subcategory_name,
            "APPROVAL_STATUS": package.review_status.approval_status,
            "WATERMARK_RULE": watermark_rule,
            "MAX_SCENE_CHARS": str(video_plan.max_scene_chars),
            "PRONUNCIATION_GUIDE": pronunciation,
            "AVATAR_INSTRUCTIONS": global_blocks["avatar_instructions"],
            "VOICE_INSTRUCTIONS": global_blocks["voice_instructions"],
            "THEME_AND_TYPOGRAPHY_INSTRUCTIONS": global_blocks["theme_and_typography"],
            "LIP_SYNC_AND_SUBTITLE_INSTRUCTIONS": global_blocks["lip_sync_instructions"],
            "FINAL_CONSISTENCY_INSTRUCTIONS": global_blocks["final_consistency_instructions"],
            "TOTAL_SCENES": str(video_plan.total_scenes),
        },
    )
    compiled = re.sub(r"\n{3,}", "\n\n", compiled).strip() + "\n"

    remaining = _UNREPLACED_TOKEN_RE.findall(compiled)
    if remaining:
        raise ValueError(f"Unreplaced video prompt placeholders detected: {sorted(set(remaining))}")
    leaked_ids = sorted(set(_INTERNAL_ID_RE.findall(compiled)))
    if leaked_ids:
        raise ValueError(f"Internal tracking IDs cannot appear in a video prompt: {leaked_ids}")
    return compiled
