"""Build a constrained, scene-by-scene Colossyan script from the validated slide plan."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import Field

from src.core.config import Settings
from src.core.requirement_text import is_technical_limit, parse_table_fields
from src.core.schemas import (
    IntermediateJSONPackage,
    PresentationSettings,
    RequirementItem,
    StrictContractModel,
    VisualAsset,
)
from src.first_stage.classifier import call_structured_completion, create_instructor_client
from src.prompt_engine.avatar_profile import (
    AvatarProfile,
    avatar_profile_summary,
    get_avatar_profile_path,
    get_presentation_catalog_path,
    load_avatar_profile,
    load_presentation_catalog,
    position_to_camera_token,
    resolve_effective_presentation,
    size_to_framing_token,
)
from src.prompt_engine.compiler import format_page_citation
from src.prompt_engine.paginator import AnnexureSlide, ModuleSlide, SlidePlan


class VideoSceneBudgetError(ValueError):
    """A complete narration sentence cannot fit in the requested scene budget."""


class VideoNarrationConfigError(ValueError):
    """The selected video narration provider cannot be configured."""


class VideoScene(StrictContractModel):
    """One title, operational, or annexure scene in a generated video script."""

    scene_number: int = Field(ge=1)
    scene_id: str = ""
    scene_title: str
    scene_type: Literal["title", "module", "annexure"]
    part_indicator: str
    scene_objective: str = ""
    layout_id: str = "bullet_points"
    layout_name: str = "Bullet Points"
    safe_effective_layout: str = "bullet_points"
    layout_mode: str = "automatic"
    layout_rationale: str = ""
    layout_fallback_notice: str = ""
    avatar_enabled: bool = True
    avatar_id: str = "professional_female"
    avatar_name: str = "Professional Female"
    avatar_position: str = "right"
    avatar_size: str = "medium"
    camera_framing: str = "medium_shot"
    gesture_style: str = "natural"
    avatar_actions: list[str] = Field(default_factory=list)
    facial_expression: str = ""
    body_language: str = ""
    avatar_and_layout: str
    visual_description: str = ""
    visual_asset_refs: list[str]
    on_screen_points: list[str]
    spoken_narration: str
    voice_direction: str = ""
    presenter_tone: str = "professional"
    speaking_speed: str = ""
    pauses: str = ""
    lip_sync_instruction: str = ""
    subtitle_style: str = "highlighted"
    subtitle_segments: list[str] = Field(default_factory=list)
    subtitles_timing_status: str = "UNTIMED_EXTERNAL_SYNCHRONIZATION_REQUIRED"
    scene_transition: str = ""
    verbatim_limits: list[str]
    exceptions: list[str]
    source_citations: list[str]
    narration_char_count: int = Field(ge=0)


class VideoScriptPlan(StrictContractModel):
    """Validated scene plan compiled into a Colossyan-ready prompt."""

    total_scenes: int = Field(ge=1)
    watermark_banner: str
    max_scene_chars: int = Field(ge=1)
    pronunciation_guide: list[str]
    presentation_settings: dict[str, Any] = Field(default_factory=dict)
    presentation_settings_sha256: str = ""
    presentation_summary: dict[str, Any] = Field(default_factory=dict)
    avatar_profile_summary: dict[str, Any] = Field(default_factory=dict)
    subtitles_timing_status: str = "UNTIMED_EXTERNAL_SYNCHRONIZATION_REQUIRED"
    untimed_subtitles_text: str = ""
    scenes: list[VideoScene]


class _SceneNarrationDraft(StrictContractModel):
    """Structured LLM fields; all SOP-derived data remains owned by the caller."""

    avatar_and_layout: str
    on_screen_points: list[str]
    spoken_narration: str
    avatar_actions: list[str] = Field(default_factory=list)
    scene_transition: str = ""


_VIDEO_NARRATION_SYSTEM_PROMPT = """You are a careful GxP SOP trainer preparing one scene for an employee training video.
Use only the supplied validated slide content. Do not add facts, steps, equipment, roles,
logbooks, records, examples, or operational details that are not supplied. Preserve every
numeric limit, tolerance, range, duration, frequency, exception, and required condition
exactly as written. In narration, speak every distinct threshold and every associated
escalation action or notification in each requirement. When a requirement has multiple
thresholds or range endpoints, state all of them, not only the first, together with the
required disposition and time SLA. Do not omit or soften a control. Do not create learner questions,
quizzes, polls, reflection prompts, or assessment activities. Do not request or suggest
stock footage. Follow the supplied presenter tone, speaking speed, pauses, avatar positioning,
and gesture style as presentation-only guidance without changing any SOP facts. When avatar is
enabled, keep avatar_actions strictly presentation-only (e.g., posture, eye contact, indicating
on-screen text or visuals without inventing physical equipment actions) and describe a
non-overlapping layout placing the presenter opposite or clear of the SOP visual panel. When
avatar is disabled (no-avatar mode), describe voiceover and full-width visuals only with empty
avatar_actions. Do not echo slide terminology or invent decorative props. Write clear,
conversational trainer narration that is easy for an operator to understand and keep
spoken_narration at or below the supplied character budget.
Return only the requested structured fields. Do not include internal requirement or module IDs."""

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_ACRONYM_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,5}(?![A-Za-z0-9])")
_NON_ACRONYM_WORDS = frozenset(
    "DO NOT OF OR IN ON TO BY FOR OUT DUE NEXT UNDER IDLE FORM PART STEP ONLY MUST "
    "WITH FROM NONE STOP HOLD DATE TIME AREA UNIT TEST PASS FAIL OPEN DOOR WORK SAFE "
    "RISK ZERO USE ALL ANY ARE AND THE MIX UP NO AT AS IF IS IT BE AN SO DAY PER LOG "
    "TAG MAX MIN END NEW OLD RED LOW SET RUN OFF KEY BAG BOX BAY".split()
)
_PRONUNCIATION_TOKEN_RE = re.compile(
    r"(?:\u00b0\s?[CFK]|%|(?<!\w)(?:v/v|w/v|w/w|mg/mL|kg/h|m/s|L/min|CFU/mL)(?!\w))",
    flags=re.IGNORECASE,
)
_MODULE_PREFIX_RE = re.compile(r"^M0[1-7]:\s*")
_SINGLE_SLIDE_RE = re.compile(r"^\s*single\s+slide\s*$", re.IGNORECASE)
_CRITICAL_WARNING_RE = re.compile(
    r"\b(?:warning|caution|danger|hazard|ppe|loto|lockout|tagout|prohibited|must\s+not|"
    r"shall\s+not|never|quarantine|out\s+of\s+service|emergency|alarm|biosafety)\b",
    re.IGNORECASE,
)
_NUMBERED_STEP_RE = re.compile(r"(?:^|\s)\d+[.)]\s+[A-Za-z]")
_SUBTITLE_ABBREV_WORDS = {
    "p", "pp", "no", "nos", "fig", "figs", "sec", "secs", "ref", "refs",
    "rev", "vol", "dr", "mr", "mrs", "ms", "prof", "vs", "approx", "est",
    "dept", "inc", "ltd", "co", "corp", "etc", "e.g", "i.e", "et al", "u.s",
}


def _package_text(package: IntermediateJSONPackage) -> str:
    """Collect only validated package text for generic pronunciation scanning."""
    parts = [
        package.document_metadata.sop_id,
        package.document_metadata.title,
        package.document_metadata.version,
        package.document_metadata.department,
        package.classification.category_name,
        package.classification.subcategory_name,
    ]
    for module in package.modules:
        parts.append(module.module_title)
        for req in module.requirements:
            parts.extend([req.group_label, req.statement, *req.verbatim_limits, *req.exceptions])
    for annexure in package.annexures:
        parts.extend([annexure.title, annexure.purpose])
    return "\n".join(parts)


def _pronunciation_guide(package: IntermediateJSONPackage) -> list[str]:
    """Create generic pronunciations for uppercase tokens and common unit notation."""
    text = _package_text(package)
    tokens: list[str] = []
    seen: set[str] = set()
    for pattern in (_ACRONYM_RE, _PRONUNCIATION_TOKEN_RE):
        for match in pattern.finditer(text):
            token = re.sub(r"\s+", "", match.group(0))
            if pattern is _ACRONYM_RE and token in _NON_ACRONYM_WORDS:
                continue
            key = token.casefold()
            if key not in seen:
                seen.add(key)
                tokens.append(token)

    guide: list[str] = []
    for token in tokens:
        if token == "%":
            pronunciation = "say ‘percent’"
        elif token.startswith("°"):
            unit_name = {"C": "Celsius", "F": "Fahrenheit", "K": "kelvin"}.get(
                token[-1].upper(), token[-1]
            )
            pronunciation = f"say ‘degrees {unit_name}’"
        elif "/" in token:
            numerator, denominator = token.split("/", maxsplit=1)
            pronunciation = f"say ‘{numerator} per {denominator}’"
        else:
            pronunciation = "pronounce each letter separately"
        guide.append(f"{token}: {pronunciation}.")
    return guide


def _split_subtitle_sentences(text: str) -> list[str]:
    """Token-aware sentence segmentation protecting citations, ordinals, decimals, and abbreviations."""
    src = str(text or "")
    if not src:
        return []
    sentences: list[str] = []
    bracket_depth = 0
    paren_depth = 0
    start = 0
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch == "[":
            bracket_depth += 1
        elif ch == "]" and bracket_depth > 0:
            bracket_depth -= 1
        elif ch == "(":
            paren_depth += 1
        elif ch == ")" and paren_depth > 0:
            paren_depth -= 1
        elif ch in ".!?" and bracket_depth == 0:
            j = i + 1
            while j < n and src[j] in ".!?":
                j += 1
            if j < n and src[j].isspace():
                tok_start = i
                while tok_start > start and not src[tok_start - 1].isspace():
                    tok_start -= 1
                token_before = src[tok_start:j]
                word_core = token_before.rstrip(".!?").lstrip("([\"'").casefold()
                is_url_tok = bool(re.match(r"^(?:https?://|ftp://|www\.)", word_core))
                is_abbrev = word_core in _SUBTITLE_ABBREV_WORDS or bool(
                    re.search(r"(?:^|[.\s])(?:e\.g|i\.e|et\s+al)$", word_core)
                )
                is_ordinal_or_heading = bool(
                    ch == "."
                    and re.fullmatch(r"(?:[A-Z]|\d+(?:\.\d+)*)\.", token_before.lstrip("([\"'"))
                )
                is_preceded_by_label = bool(
                    ch == "."
                    and re.search(
                        r"(?i)\b(?:note|footnote|section|part|step|item|revision|rev|fig|figure|p)\s*:?\s*$",
                        src[start:tok_start],
                    )
                )
                if not (is_url_tok or is_abbrev or is_ordinal_or_heading or is_preceded_by_label):
                    seg = src[start:j].strip()
                    if seg:
                        sentences.append(seg)
                    while j < n and src[j].isspace():
                        j += 1
                    start = j
                    i = j
                    continue
            i = j
            continue
        i += 1
    tail = src[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences or ([src.strip()] if src.strip() else [])


def build_subtitle_segments(narration: str, limit: int = 110) -> list[str]:
    """Split validated narration into readable untimed subtitle segments matching exact text."""
    stripped = str(narration or "").strip()
    if not stripped:
        return []
    if "\n" in stripped:
        return [stripped]
    sentences = _split_subtitle_sentences(stripped)
    result: list[str] = []
    current = ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        candidate = f"{current} {sentence}".strip()
        if current and len(candidate) > limit:
            result.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        result.append(current)
    if " ".join(result) != stripped:
        return [stripped]
    return result


def compile_untimed_subtitles(plan: VideoScriptPlan) -> str:
    """Format faithful scene-wise subtitle text with explicit external-platform sync notice."""
    subtitle_style = str(
        (plan.presentation_summary.get("typography") or {}).get("subtitle_style") or "highlighted"
    )
    lines = [
        "UNTIMED SUBTITLE TEXT",
        "Timing status: Synchronization by the external video platform is required.",
        f"Subtitle style: {subtitle_style}",
        "",
    ]
    for scene in plan.scenes:
        label = scene.scene_id or f"SCENE_{scene.scene_number:03d}"
        segments = scene.subtitle_segments or build_subtitle_segments(scene.spoken_narration)
        for seg in segments:
            cleaned = str(seg or "").strip()
            if cleaned:
                lines.extend([f"[{label} | {scene.scene_title}]", cleaned, ""])
    return "\n".join(lines).rstrip() + "\n"


def _format_source(source: Any) -> str:
    return f"{source.section} | {format_page_citation(source)}"


def _asset_descriptions(
    requirements: list[RequirementItem], asset_lookup: dict[str, VisualAsset]
) -> list[str]:
    descriptions: list[str] = []
    seen: set[str] = set()
    for requirement in requirements:
        for asset_id in requirement.visual_asset_ids:
            if asset_id in seen:
                continue
            seen.add(asset_id)
            asset = asset_lookup[asset_id]
            descriptions.append(f"{asset.asset_type}: {asset.caption}")
    return descriptions


def _normalize_part_indicator(value: str) -> str:
    """Keep video scene labels independent of slide terminology."""
    return "Single Scene" if _SINGLE_SLIDE_RE.fullmatch(value or "") else value


def _clean_avatar_layout(value: str, fallback: str) -> str:
    """Reject slide terminology and unsupported decorative details in generated cues."""
    cue = " ".join(value.split())
    if not cue or len(cue) > 260 or re.search(
        r"\bslide\b|wall poster|stock footage|decorative prop", cue, re.I
    ):
        return fallback
    return cue


def _deterministic_module_narration(requirements: list[RequirementItem]) -> str:
    sentences: list[str] = []
    for req in requirements:
        statement = req.statement.strip()
        if statement:
            sentences.append(statement if statement[-1] in ".!?" else f"{statement}.")
        if req.verbatim_limits:
            sentences.append("The exact limits are: " + "; ".join(req.verbatim_limits) + ".")
        if req.exceptions:
            sentences.append("The stated exceptions are: " + "; ".join(req.exceptions) + ".")
    return " ".join(sentences)


def _scene_semantic_signals(
    scene_type: Literal["title", "module", "annexure"],
    slide: ModuleSlide | AnnexureSlide | None,
) -> dict[str, Any]:
    """Derive purely content-grounded semantic signals for automatic layout and fallback checks."""
    if scene_type == "title" or slide is None:
        return {
            "has_table_fields": False,
            "has_parameters": False,
            "has_steps": False,
            "has_warning": False,
            "has_cards": False,
            "supports_table": False,
            "supports_steps": False,
        }
    if scene_type == "annexure":
        annex_slide = slide  # type: ignore[assignment]
        count = len(getattr(annex_slide, "annexures", []))
        return {
            "has_table_fields": count >= 2,
            "has_parameters": False,
            "has_steps": False,
            "has_warning": False,
            "has_cards": count == 1,
            "supports_table": count >= 1,
            "supports_steps": False,
        }

    mod_slide: ModuleSlide = slide  # type: ignore[arg-type]
    reqs = mod_slide.requirements
    joined = " ".join(
        [
            mod_slide.slide_title,
            *mod_slide.group_labels,
            *(r.statement for r in reqs),
            *(lim for r in reqs for lim in r.verbatim_limits),
            *(exc for r in reqs for exc in r.exceptions),
        ]
    )
    has_table_fields = mod_slide.slide_archetype == "data_table" or any(
        bool(parse_table_fields(r.statement)) for r in reqs
    )
    has_tech_limits = any(
        is_technical_limit(lim) for r in reqs for lim in r.verbatim_limits
    ) or mod_slide.module_key == "parameters"
    has_warning = (
        mod_slide.module_key == "safety"
        or mod_slide.primary_presentation_hint == "warning_callout"
        or mod_slide.slide_archetype == "warning_plus_controls"
        or bool(_CRITICAL_WARNING_RE.search(joined))
    )
    has_steps = (
        mod_slide.primary_presentation_hint == "step_sequence"
        or mod_slide.slide_archetype == "numbered_steps"
        or bool(_NUMBERED_STEP_RE.search(joined))
        or (mod_slide.module_key == "practical_sequence" and len(reqs) >= 1)
    )
    has_cards = (
        mod_slide.slide_archetype in {"role_grid", "escalation_cards", "two_column_scope"}
        or mod_slide.primary_presentation_hint in {"labelled_diagram", "decision_flowchart"}
        or (len(set(r.group_label for r in reqs)) >= 2 and mod_slide.module_key in {"equipment", "controls", "records"})
    )
    supports_table = has_table_fields or has_tech_limits or (
        mod_slide.primary_presentation_hint == "table" and any(r.verbatim_limits for r in reqs)
    )
    supports_steps = has_steps or (mod_slide.module_key in {"practical_sequence", "pre_checks"} and len(reqs) >= 2)
    return {
        "has_table_fields": has_table_fields,
        "has_parameters": has_tech_limits,
        "has_steps": has_steps,
        "has_warning": has_warning,
        "has_cards": has_cards,
        "supports_table": supports_table,
        "supports_steps": supports_steps,
    }


def _resolve_scene_layout(
    *,
    scene_id: str,
    scene_number: int,
    scene_type: Literal["title", "module", "annexure"],
    signals: dict[str, Any],
    resolved_presentation: dict[str, Any],
) -> dict[str, Any]:
    """Select layout semantically from validated SOP content or user/scene overrides."""
    layout_cfg = resolved_presentation.get("scene_layout") or {}
    layouts_by_id = layout_cfg.get("layouts_by_id") or {}
    mode = str(layout_cfg.get("mode") or "automatic")
    overrides = layout_cfg.get("scene_overrides") or {}
    default_layout = layout_cfg.get("default_layout") or "bullet_points"

    override_layout = overrides.get(scene_id) or overrides.get(str(scene_number))

    def _layout_name(lid: str) -> str:
        return str((layouts_by_id.get(lid) or {}).get("name") or lid.replace("_", " ").title())

    if override_layout:
        selected = override_layout
        effective_mode = "override"
        rationale = f"Applied scene-specific layout override '{_layout_name(selected)}'."
    elif mode == "manual":
        selected = default_layout
        effective_mode = "manual"
        rationale = f"Applied user-selected manual default layout '{_layout_name(selected)}'."
    else:
        effective_mode = "automatic"
        if scene_type == "title":
            selected = "title"
            rationale = "Selected 'Title' layout for SOP identification and introduction."
        elif scene_type == "annexure":
            selected = "table" if signals.get("has_table_fields") else "info_cards"
            rationale = (
                "Selected 'Table' layout for structured controlled form index."
                if selected == "table"
                else "Selected 'Info Cards' layout for controlled reference form details."
            )
        elif signals.get("has_table_fields") or signals.get("has_parameters"):
            selected = "table"
            rationale = "Selected 'Table' layout for technical parameters, tolerances, or tabular SOP criteria."
        elif signals.get("has_steps") and not signals.get("has_warning"):
            selected = "step_by_step"
            rationale = "Selected 'Step-by-Step' layout for sequential procedural instructions."
        elif signals.get("has_warning"):
            selected = "highlight"
            rationale = "Selected 'Highlight' layout for safety precautions, hazards, or critical compliance controls."
        elif signals.get("has_steps"):
            selected = "step_by_step"
            rationale = "Selected 'Step-by-Step' layout for ordered procedural instructions."
        elif signals.get("has_cards"):
            selected = "info_cards"
            rationale = "Selected 'Info Cards' layout for grouped equipment, role, or control attributes."
        else:
            selected = "bullet_points"
            rationale = "Selected 'Bullet Points' layout for general structured SOP information."

    safe_effective = selected
    fallback_notice = ""
    if selected == "table" and not signals.get("supports_table"):
        safe_effective = "bullet_points"
        fallback_notice = (
            "Requested 'Table' layout, but mapped SOP content for this scene has no tabular rows or numeric limits; "
            "displaying as Bullet Points without inventing table rows or values."
        )
    elif selected == "step_by_step" and not signals.get("supports_steps"):
        safe_effective = "bullet_points"
        fallback_notice = (
            "Requested 'Step-by-Step' layout, but mapped SOP content for this scene has no ordered procedural steps; "
            "preserving statements as Bullet Points without inventing step breaks."
        )

    return {
        "layout_id": selected,
        "layout_name": _layout_name(selected),
        "safe_effective_layout": safe_effective,
        "layout_mode": effective_mode,
        "layout_rationale": rationale,
        "layout_fallback_notice": fallback_notice,
    }


def _presentation_only_actions(
    *,
    scene_type: Literal["title", "module", "annexure"],
    effective_layout: str,
    gesture_style: str,
    has_visual_assets: bool,
) -> list[str]:
    """Generate presentation-only presenter movements; never invent physical SOP actions."""
    if scene_type == "title":
        if gesture_style == "minimal":
            return [
                "Maintain composed upright posture facing the audience",
                "Offer a subtle welcoming nod while introducing the SOP title",
            ]
        if gesture_style == "expressive":
            return [
                "Face the audience with an open welcoming hand gesture",
                "Indicate the SOP title banner smoothly before returning focus to learners",
                "Maintain warm, steady eye contact",
            ]
        return [
            "Maintain upright presenter posture with steady eye contact",
            "Use a natural welcoming hand gesture while introducing the SOP title",
        ]

    if scene_type == "annexure":
        if gesture_style == "minimal":
            return [
                "Maintain composed posture beside the form index",
                "Glance briefly toward the referenced form entry and return eye contact",
            ]
        return [
            "Stand beside the controlled form index without overlapping text",
            "Point clearly toward the referenced form title and identifier",
            "Return steady eye contact to the audience",
        ]

    if effective_layout == "highlight":
        if gesture_style == "minimal":
            return [
                "Adopt a serious, composed posture while stating critical requirements",
                "Use restrained emphasis without exaggerated movement",
            ]
        return [
            "Adopt an attentive posture and controlled deliberate hand emphasis for key warnings",
            "Indicate the highlighted warning callout clearly without overlapping text",
            "Maintain steady eye contact with the audience",
        ]

    if effective_layout == "table" or has_visual_assets:
        if gesture_style == "minimal":
            return [
                "Maintain upright posture beside the displayed visual or table",
                "Glance briefly toward key parameters while keeping steady eye contact",
            ]
        return [
            "Turn slightly toward the displayed parameter table or SOP visual",
            "Indicate the relevant value or visual element cleanly without obstructing it",
            "Return eye contact to the audience",
        ]

    if effective_layout == "step_by_step":
        if gesture_style == "minimal":
            return [
                "Maintain composed upright posture beside the numbered sequence",
                "Use subtle nod cues aligned with each spoken step",
            ]
        return [
            "Stand beside the sequential step list and coordinate measured hand movements with each step",
            "Indicate each step cleanly on screen without inventing physical handling actions",
            "Maintain steady eye contact with the audience",
        ]

    if gesture_style == "minimal":
        return [
            "Maintain natural upright posture with relaxed shoulders",
            "Use restrained, minimal hand movement only for key emphasis",
        ]
    if gesture_style == "expressive":
        return [
            "Use clear, engaging presenter hand gestures coordinated with spoken narration",
            "Point smoothly toward key on-screen terms while maintaining steady eye contact",
        ]
    return [
        "Maintain upright professional posture with steady eye contact",
        "Use natural, measured explanatory hand movements synchronized with key points",
    ]


def _resolve_scene_presentation(
    *,
    scene_id: str,
    scene_number: int,
    scene_type: Literal["title", "module", "annexure"],
    signals: dict[str, Any],
    has_visual_assets: bool,
    resolved_presentation: dict[str, Any],
) -> dict[str, Any]:
    """Resolve layout, avatar positioning/size/gestures, voice direction, and non-overlap description."""
    layout_info = _resolve_scene_layout(
        scene_id=scene_id,
        scene_number=scene_number,
        scene_type=scene_type,
        signals=signals,
        resolved_presentation=resolved_presentation,
    )
    layout_cfg = resolved_presentation.get("scene_layout") or {}
    avatar_overrides = layout_cfg.get("scene_avatar_overrides") or {}
    scene_av_override = avatar_overrides.get(scene_id) or avatar_overrides.get(str(scene_number)) or {}

    avatar_enabled = bool(resolved_presentation.get("avatar_enabled", True))
    profile: AvatarProfile = resolved_presentation["effective_avatar_profile"]
    theme_name = str((resolved_presentation.get("theme") or {}).get("theme_name") or "Corporate Blue")
    subtitle_style = str((resolved_presentation.get("typography") or {}).get("subtitle_style") or "highlighted")
    tone = str(resolved_presentation.get("presenter_tone") or "professional")
    tone_instruction = str(resolved_presentation.get("tone_instruction") or "")
    speed = str(resolved_presentation.get("speaking_speed") or "Moderate, steady instructional pace")
    pauses = str(resolved_presentation.get("pauses") or "Natural pauses between explanations")
    voice_type = str(profile.voice_profile.get("voice_type") or "Natural trainer voice")
    voice_direction = (
        f"{voice_type}; tone: {tone} ({tone_instruction}); speaking speed: {speed}; pauses: {pauses}"
    )

    layout_display = layout_info["layout_name"]
    effective_layout = layout_info["safe_effective_layout"]

    if not avatar_enabled:
        visual_description = (
            f"Full-width {layout_display} layout on {theme_name} background with no on-screen AI presenter. "
            "Display only SOP-supported text, tables, and listed visual assets cleanly without stock footage."
        )
        avatar_and_layout = (
            f"No on-screen AI avatar (voiceover only); full-width {layout_display} layout on {theme_name} canvas, "
            "no stock footage."
        )
        return {
            **layout_info,
            "avatar_enabled": False,
            "avatar_id": "no_avatar",
            "avatar_name": profile.avatar_name,
            "avatar_position": "",
            "avatar_size": "",
            "camera_framing": "",
            "gesture_style": "",
            "avatar_actions": [],
            "facial_expression": "",
            "body_language": "",
            "avatar_and_layout": avatar_and_layout,
            "visual_description": visual_description,
            "voice_direction": voice_direction,
            "presenter_tone": tone,
            "speaking_speed": speed,
            "pauses": pauses,
            "lip_sync_instruction": "",
            "subtitle_style": subtitle_style,
        }

    pos = str(scene_av_override.get("position") or resolved_presentation.get("avatar_position") or "right")
    sz = str(scene_av_override.get("size") or resolved_presentation.get("avatar_size") or "medium")
    g_style = str(scene_av_override.get("gesture_style") or resolved_presentation.get("gesture_style") or "natural")
    camera = size_to_framing_token(sz)
    _ = position_to_camera_token(pos)

    if pos == "left":
        non_overlap_desc = (
            f"Presenter on left (position=left, size={sz}, camera={camera}); "
            f"SOP {layout_display} panel placed cleanly on right using {theme_name} theme so text and avatar never overlap."
        )
    elif pos == "center":
        non_overlap_desc = (
            f"Presenter centered (position=center, size={sz}, camera={camera}); "
            f"SOP {layout_display} panel framed in non-overlapping inset or header area using {theme_name} theme."
        )
    else:
        non_overlap_desc = (
            f"Presenter on right (position=right, size={sz}, camera={camera}); "
            f"SOP {layout_display} panel placed cleanly on left using {theme_name} theme so text and avatar never overlap."
        )

    actions = _presentation_only_actions(
        scene_type=scene_type,
        effective_layout=effective_layout,
        gesture_style=g_style,
        has_visual_assets=has_visual_assets,
    )
    if scene_type == "title":
        expression = str(profile.facial_expressions.get("opening") or profile.facial_expressions.get("default") or "Welcoming and attentive")
    elif effective_layout == "highlight":
        expression = str(profile.facial_expressions.get("safety_compliance") or "Serious, attentive, and composed")
    else:
        expression = str(profile.facial_expressions.get("explanation") or profile.facial_expressions.get("default") or "Focused and attentive")
    body_language = (
        f"{profile.body_language.get('posture', 'Natural upright presenter posture')}; "
        f"{profile.body_language.get('eye_contact', 'Steady natural eye contact')}."
    )
    lip_sync = str(
        profile.lip_sync_requirements.get("instruction")
        or "Synchronize avatar mouth movements accurately with the spoken narration."
    )
    avatar_and_layout = (
        f"{profile.avatar_name} at position={pos}, size={sz}, gesture_style={g_style}; "
        f"non-overlapping {layout_display} layout on {theme_name} background, no stock footage."
    )
    return {
        **layout_info,
        "avatar_enabled": True,
        "avatar_id": profile.avatar_id,
        "avatar_name": profile.avatar_name,
        "avatar_position": pos,
        "avatar_size": sz,
        "camera_framing": camera,
        "gesture_style": g_style,
        "avatar_actions": actions,
        "facial_expression": expression,
        "body_language": body_language,
        "avatar_and_layout": avatar_and_layout,
        "visual_description": f"{non_overlap_desc} Use only SOP-supported text and listed visual assets; no stock footage.",
        "voice_direction": voice_direction,
        "presenter_tone": tone,
        "speaking_speed": speed,
        "pauses": pauses,
        "lip_sync_instruction": lip_sync,
        "subtitle_style": subtitle_style,
    }


def _module_scene_data(
    slide: ModuleSlide,
    package: IntermediateJSONPackage,
) -> dict[str, Any]:
    asset_lookup = {asset.asset_id: asset for asset in package.visual_asset_manifest}
    limits = list(dict.fromkeys(limit for req in slide.requirements for limit in req.verbatim_limits))
    exceptions = list(dict.fromkeys(value for req in slide.requirements for value in req.exceptions))
    citations = list(dict.fromkeys(_format_source(req.source) for req in slide.requirements))
    points = list(dict.fromkeys(req.statement.strip() for req in slide.requirements if req.statement.strip()))
    clean_title = _MODULE_PREFIX_RE.sub("", slide.slide_title)
    signals = _scene_semantic_signals("module", slide)
    return {
        "scene_title": clean_title,
        "scene_type": "module",
        "part_indicator": _normalize_part_indicator(slide.part_indicator),
        "scene_objective": (
            f"Explain validated SOP requirements for {clean_title} with exact limits, "
            "exceptions, and source references."
        ),
        "signals": signals,
        "visual_asset_refs": _asset_descriptions(slide.requirements, asset_lookup),
        "on_screen_points": points,
        "spoken_narration": _deterministic_module_narration(slide.requirements),
        "verbatim_limits": limits,
        "exceptions": exceptions,
        "source_citations": citations,
        "scene_transition": "Continue smoothly to the next scene in validated SOP order.",
    }


def _annexure_scene_data(slide: AnnexureSlide) -> dict[str, Any]:
    points: list[str] = []
    narration: list[str] = []
    citations: list[str] = []
    for annexure in slide.annexures:
        points.extend([f"[{annexure.annexure_id}] {annexure.title}", f"Purpose: {annexure.purpose}"])
        narration.append(f"This scene identifies {annexure.title}. Purpose: {annexure.purpose}.")
        citations.append(f"[{annexure.annexure_id}] {_format_source(annexure.source)}")
    return {
        "scene_title": slide.slide_title,
        "scene_type": "annexure",
        "part_indicator": _normalize_part_indicator(slide.part_indicator),
        "scene_objective": "Identify controlled blank forms, templates, and reference annexures required by the SOP.",
        "signals": _scene_semantic_signals("annexure", slide),
        "visual_asset_refs": [],
        "on_screen_points": points,
        "spoken_narration": " ".join(narration),
        "verbatim_limits": [],
        "exceptions": [],
        "source_citations": list(dict.fromkeys(citations)),
        "scene_transition": "Conclude the SOP training session cleanly after reviewing controlled forms.",
    }


def _llm_narration(
    *,
    client: Any,
    settings: Settings,
    scene_data: dict[str, Any],
    max_scene_chars: int,
    presentation_context: dict[str, Any] | None = None,
    previous_scene_title: str | None = None,
) -> _SceneNarrationDraft:
    safe_input = {
        "scene_title": scene_data["scene_title"],
        "scene_type": scene_data["scene_type"],
        "part_indicator": scene_data["part_indicator"],
        "visual_asset_descriptions": scene_data["visual_asset_refs"],
        "on_screen_source_text": scene_data["on_screen_points"],
        "verbatim_limits": scene_data["verbatim_limits"],
        "exceptions": scene_data["exceptions"],
        "source_citations": scene_data["source_citations"],
        "character_budget": max_scene_chars,
        **({"previous_scene_title": previous_scene_title} if previous_scene_title else {}),
        **({"presentation_preferences": presentation_context} if presentation_context else {}),
    }
    return call_structured_completion(
        client,
        settings=settings,
        response_model=_SceneNarrationDraft,
        messages=[
            {"role": "system", "content": _VIDEO_NARRATION_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(safe_input, ensure_ascii=False)},
        ],
    )


def _sentence_chunks(text: str, max_scene_chars: int) -> list[str]:
    sentences = [part.strip() for part in _SENTENCE_SPLIT_RE.split(text.strip()) if part.strip()]
    if not sentences:
        return [""]
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > max_scene_chars:
            raise VideoSceneBudgetError(
                f"A narration sentence needs {len(sentence)} characters. Increase Characters per scene "
                f"from {max_scene_chars} to at least {len(sentence)} and retry."
            )
        candidate = f"{current} {sentence}".strip()
        if current and len(candidate) > max_scene_chars:
            chunks.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _split_and_number_scenes(
    scene_data: list[dict[str, Any]],
    max_scene_chars: int,
    resolved_presentation: dict[str, Any],
) -> list[VideoScene]:
    split_data: list[tuple[dict[str, Any], str, str]] = []
    for data in scene_data:
        narration_parts = _sentence_chunks(data["spoken_narration"], max_scene_chars)
        if len(narration_parts) == 1:
            part_labels = [data["part_indicator"]]
        else:
            part_labels = [
                f"Part {index} of {len(narration_parts)}"
                for index in range(1, len(narration_parts) + 1)
            ]
        split_data.extend(
            (data, label, narration) for label, narration in zip(part_labels, narration_parts)
        )

    total = len(split_data)
    scenes: list[VideoScene] = []
    for scene_number, (data, part_indicator, narration) in enumerate(split_data, start=1):
        scene_id = f"SCENE_{scene_number:03d}"
        pres = _resolve_scene_presentation(
            scene_id=scene_id,
            scene_number=scene_number,
            scene_type=data["scene_type"],
            signals=data.get("signals") or {},
            has_visual_assets=bool(data.get("visual_asset_refs")),
            resolved_presentation=resolved_presentation,
        )
        avatar_layout_cue = data.get("custom_avatar_layout")
        if avatar_layout_cue and pres["avatar_enabled"]:
            resolved_avatar_layout = _clean_avatar_layout(avatar_layout_cue, pres["avatar_and_layout"])
        else:
            resolved_avatar_layout = pres["avatar_and_layout"]

        custom_actions = data.get("custom_avatar_actions")
        actions = (
            [str(a).strip() for a in custom_actions if str(a).strip()]
            if pres["avatar_enabled"] and custom_actions
            else pres["avatar_actions"]
        )
        transition = (
            data.get("custom_transition")
            or ("Conclude the SOP training session cleanly." if scene_number == total else data.get("scene_transition", ""))
        )
        subtitle_segments = build_subtitle_segments(narration)
        scenes.append(
            VideoScene(
                scene_number=scene_number,
                scene_id=scene_id,
                scene_title=data["scene_title"],
                scene_type=data["scene_type"],
                part_indicator=part_indicator,
                scene_objective=data.get("scene_objective", ""),
                layout_id=pres["layout_id"],
                layout_name=pres["layout_name"],
                safe_effective_layout=pres["safe_effective_layout"],
                layout_mode=pres["layout_mode"],
                layout_rationale=pres["layout_rationale"],
                layout_fallback_notice=pres["layout_fallback_notice"],
                avatar_enabled=pres["avatar_enabled"],
                avatar_id=pres["avatar_id"],
                avatar_name=pres["avatar_name"],
                avatar_position=pres["avatar_position"],
                avatar_size=pres["avatar_size"],
                camera_framing=pres["camera_framing"],
                gesture_style=pres["gesture_style"],
                avatar_actions=actions,
                facial_expression=pres["facial_expression"],
                body_language=pres["body_language"],
                avatar_and_layout=resolved_avatar_layout,
                visual_description=pres["visual_description"],
                visual_asset_refs=data["visual_asset_refs"],
                on_screen_points=data["on_screen_points"],
                spoken_narration=narration,
                voice_direction=pres["voice_direction"],
                presenter_tone=pres["presenter_tone"],
                speaking_speed=pres["speaking_speed"],
                pauses=pres["pauses"],
                lip_sync_instruction=pres["lip_sync_instruction"],
                subtitle_style=pres["subtitle_style"],
                subtitle_segments=subtitle_segments,
                subtitles_timing_status="UNTIMED_EXTERNAL_SYNCHRONIZATION_REQUIRED",
                scene_transition=transition,
                verbatim_limits=data["verbatim_limits"],
                exceptions=data["exceptions"],
                source_citations=data["source_citations"],
                narration_char_count=len(narration),
            )
        )
    return scenes


def _presentation_summary_dict(resolved: dict[str, Any]) -> dict[str, Any]:
    profile: AvatarProfile = resolved["effective_avatar_profile"]
    return {
        "avatar_enabled": bool(resolved["avatar_enabled"]),
        "avatar_id": profile.avatar_id,
        "avatar_name": resolved["avatar_entry"].get("name", profile.avatar_name),
        "avatar_position": resolved["avatar_position"] if resolved["avatar_enabled"] else "",
        "avatar_size": resolved["avatar_size"] if resolved["avatar_enabled"] else "",
        "gesture_style": resolved["gesture_style"] if resolved["avatar_enabled"] else "",
        "presenter_tone": resolved["presenter_tone"],
        "speaking_speed": resolved["speaking_speed"],
        "pauses": resolved["pauses"],
        "text_theme": resolved["theme"],
        "typography": resolved["typography"],
        "layout_mode": resolved["scene_layout"]["mode"],
        "default_layout": resolved["scene_layout"]["default_layout"],
        "default_layout_name": resolved["scene_layout"]["default_layout_name"],
        "scene_overrides": resolved["scene_layout"]["scene_overrides"],
        "scene_avatar_overrides": resolved["scene_layout"]["scene_avatar_overrides"],
    }


def apply_presentation_settings_to_plan(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    base_plan: VideoScriptPlan,
    settings: Settings,
    *,
    presentation_settings: PresentationSettings | dict[str, Any] | None = None,
    avatar_profile: AvatarProfile | None = None,
    presentation_catalog: dict[str, Any] | None = None,
) -> VideoScriptPlan:
    """Re-apply validated presentation settings to an existing VideoScriptPlan without touching SOP facts."""
    catalog = presentation_catalog or load_presentation_catalog(get_presentation_catalog_path(settings))
    base_profile = avatar_profile or load_avatar_profile(get_avatar_profile_path(settings))
    resolved = resolve_effective_presentation(presentation_settings, base_profile, catalog)

    # Reconstruct semantic signals per SlidePlan item cleanly so layout & fallback remain accurate.
    signals_by_title: list[tuple[str, dict[str, Any]]] = [
        ("title", _scene_semantic_signals("title", None))
    ]
    for slide in slide_plan.module_slides:
        signals_by_title.append((_MODULE_PREFIX_RE.sub("", slide.slide_title), _scene_semantic_signals("module", slide)))
    for slide in slide_plan.annexure_slides:
        signals_by_title.append((slide.slide_title, _scene_semantic_signals("annexure", slide)))
    signal_lookup = {title: sig for title, sig in signals_by_title}

    updated_scenes: list[VideoScene] = []
    for scene in base_plan.scenes:
        scene_id = scene.scene_id or f"SCENE_{scene.scene_number:03d}"
        signals = signal_lookup.get(scene.scene_title)
        if signals is None:
            joined_pts = " ".join(scene.on_screen_points)
            has_tbl = any(parse_table_fields(pt) or ("|" in pt and "---" in pt) for pt in scene.on_screen_points)
            has_steps = scene.layout_id == "step_by_step" or bool(_NUMBERED_STEP_RE.search(joined_pts))
            has_warn = scene.layout_id == "highlight" or bool(_CRITICAL_WARNING_RE.search(joined_pts))
            signals = {
                "has_table_fields": has_tbl,
                "has_parameters": bool(scene.verbatim_limits),
                "has_steps": has_steps,
                "has_warning": has_warn,
                "has_cards": scene.layout_id == "info_cards",
                "supports_table": has_tbl or bool(scene.verbatim_limits),
                "supports_steps": has_steps,
            }
        pres = _resolve_scene_presentation(
            scene_id=scene_id,
            scene_number=scene.scene_number,
            scene_type=scene.scene_type,
            signals=signals,
            has_visual_assets=bool(scene.visual_asset_refs),
            resolved_presentation=resolved,
        )
        subtitles = build_subtitle_segments(scene.spoken_narration)
        updated_scenes.append(
            scene.model_copy(
                update={
                    "scene_id": scene_id,
                    "layout_id": pres["layout_id"],
                    "layout_name": pres["layout_name"],
                    "safe_effective_layout": pres["safe_effective_layout"],
                    "layout_mode": pres["layout_mode"],
                    "layout_rationale": pres["layout_rationale"],
                    "layout_fallback_notice": pres["layout_fallback_notice"],
                    "avatar_enabled": pres["avatar_enabled"],
                    "avatar_id": pres["avatar_id"],
                    "avatar_name": pres["avatar_name"],
                    "avatar_position": pres["avatar_position"],
                    "avatar_size": pres["avatar_size"],
                    "camera_framing": pres["camera_framing"],
                    "gesture_style": pres["gesture_style"],
                    "avatar_actions": pres["avatar_actions"],
                    "facial_expression": pres["facial_expression"],
                    "body_language": pres["body_language"],
                    "avatar_and_layout": pres["avatar_and_layout"],
                    "visual_description": pres["visual_description"],
                    "voice_direction": pres["voice_direction"],
                    "presenter_tone": pres["presenter_tone"],
                    "speaking_speed": pres["speaking_speed"],
                    "pauses": pres["pauses"],
                    "lip_sync_instruction": pres["lip_sync_instruction"],
                    "subtitle_style": pres["subtitle_style"],
                    "subtitle_segments": subtitles,
                    "subtitles_timing_status": "UNTIMED_EXTERNAL_SYNCHRONIZATION_REQUIRED",
                }
            )
        )

    plan = VideoScriptPlan(
        total_scenes=len(updated_scenes),
        watermark_banner=base_plan.watermark_banner,
        max_scene_chars=base_plan.max_scene_chars,
        pronunciation_guide=base_plan.pronunciation_guide,
        presentation_settings=resolved["settings"],
        presentation_settings_sha256=resolved["settings_sha256"],
        presentation_summary=_presentation_summary_dict(resolved),
        avatar_profile_summary=avatar_profile_summary(
            resolved["effective_avatar_profile"],
            avatar_enabled=bool(resolved["avatar_enabled"]),
        ),
        subtitles_timing_status="UNTIMED_EXTERNAL_SYNCHRONIZATION_REQUIRED",
        untimed_subtitles_text="",
        scenes=updated_scenes,
    )
    return plan.model_copy(update={"untimed_subtitles_text": compile_untimed_subtitles(plan)})


def generate_video_script_plan(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    settings: Settings,
    *,
    mode: Literal["llm", "deterministic"] = "llm",
    max_scene_chars: int = 950,
    client: Any | None = None,
    presentation_settings: PresentationSettings | dict[str, Any] | None = None,
    avatar_profile: AvatarProfile | None = None,
    presentation_catalog: dict[str, Any] | None = None,
) -> VideoScriptPlan:
    """Generate video scenes exclusively from the validated package, SlidePlan, and presentation config."""
    if max_scene_chars < 1:
        raise ValueError("max_scene_chars must be >= 1.")
    if mode not in ("llm", "deterministic"):
        raise ValueError("mode must be 'llm' or 'deterministic'.")

    catalog = presentation_catalog or load_presentation_catalog(get_presentation_catalog_path(settings))
    base_profile = avatar_profile or load_avatar_profile(get_avatar_profile_path(settings))
    resolved = resolve_effective_presentation(presentation_settings, base_profile, catalog)

    metadata = package.document_metadata
    title_narration = f"This training covers {metadata.title}, version {metadata.version}."
    if metadata.effective_date:
        title_narration += f" Its effective date is {metadata.effective_date}."

    scene_data: list[dict[str, Any]] = [
        {
            "scene_title": "Title and document control",
            "scene_type": "title",
            "part_indicator": "Single Scene",
            "scene_objective": (
                f"Introduce {metadata.title} (Version {metadata.version}) and confirm document approval posture."
            ),
            "signals": _scene_semantic_signals("title", None),
            "visual_asset_refs": [],
            "on_screen_points": [
                f"SOP ID: {metadata.sop_id}",
                f"Title: {metadata.title}",
                f"Version: {metadata.version}",
                f"Approval status: {package.review_status.approval_status}",
            ],
            "spoken_narration": title_narration,
            "verbatim_limits": [],
            "exceptions": [],
            "source_citations": [],
            "scene_transition": "Smoothly transition from the SOP title card into the first training section.",
        }
    ]

    base_scene_count = 1 + len(slide_plan.module_slides) + len(slide_plan.annexure_slides)
    llm_client = client
    if mode == "llm" and base_scene_count > 1 and llm_client is None:
        try:
            llm_client = create_instructor_client(settings)
        except ValueError as exc:
            raise VideoNarrationConfigError(
                "Configure a model provider for video narration or select Deterministic narration."
            ) from exc

    llm_presentation_context = {
        "avatar_enabled": resolved["avatar_enabled"],
        "avatar_name": resolved["avatar_entry"].get("name"),
        "avatar_position": resolved["avatar_position"] if resolved["avatar_enabled"] else None,
        "avatar_size": resolved["avatar_size"] if resolved["avatar_enabled"] else None,
        "gesture_style": resolved["gesture_style"] if resolved["avatar_enabled"] else None,
        "presenter_tone": resolved["presenter_tone"],
        "tone_instruction": resolved["tone_instruction"],
        "speaking_speed": resolved["speaking_speed"],
        "pauses": resolved["pauses"],
        "theme_name": resolved["theme"].get("theme_name"),
    }

    for slide in slide_plan.module_slides:
        data = _module_scene_data(slide, package)
        if mode == "llm":
            prev_title = scene_data[-1]["scene_title"] if scene_data else None
            draft = _llm_narration(
                client=llm_client,
                settings=settings,
                scene_data=data,
                max_scene_chars=max_scene_chars,
                presentation_context=llm_presentation_context,
                previous_scene_title=prev_title,
            )
            data.update(
                custom_avatar_layout=draft.avatar_and_layout,
                custom_avatar_actions=draft.avatar_actions,
                custom_transition=draft.scene_transition.strip() if draft.scene_transition else "",
                spoken_narration=draft.spoken_narration.strip(),
            )
        scene_data.append(data)

    for slide in slide_plan.annexure_slides:
        data = _annexure_scene_data(slide)
        if mode == "llm":
            prev_title = scene_data[-1]["scene_title"] if scene_data else None
            draft = _llm_narration(
                client=llm_client,
                settings=settings,
                scene_data=data,
                max_scene_chars=max_scene_chars,
                presentation_context=llm_presentation_context,
                previous_scene_title=prev_title,
            )
            data.update(
                custom_avatar_layout=draft.avatar_and_layout,
                custom_avatar_actions=draft.avatar_actions,
                custom_transition=draft.scene_transition.strip() if draft.scene_transition else "",
                on_screen_points=data["on_screen_points"],
                spoken_narration=draft.spoken_narration.strip(),
            )
        scene_data.append(data)

    scenes = _split_and_number_scenes(scene_data, max_scene_chars, resolved)
    plan = VideoScriptPlan(
        total_scenes=len(scenes),
        watermark_banner=slide_plan.watermark_banner,
        max_scene_chars=max_scene_chars,
        pronunciation_guide=_pronunciation_guide(package),
        presentation_settings=resolved["settings"],
        presentation_settings_sha256=resolved["settings_sha256"],
        presentation_summary=_presentation_summary_dict(resolved),
        avatar_profile_summary=avatar_profile_summary(
            resolved["effective_avatar_profile"],
            avatar_enabled=bool(resolved["avatar_enabled"]),
        ),
        subtitles_timing_status="UNTIMED_EXTERNAL_SYNCHRONIZATION_REQUIRED",
        untimed_subtitles_text="",
        scenes=scenes,
    )
    return plan.model_copy(update={"untimed_subtitles_text": compile_untimed_subtitles(plan)})
