"""Reusable AI Avatar Profile and Presentation Catalog loader, validator, and compiler helpers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.core.config import Settings
from src.core.schemas import AvatarSelection, PresentationSettings

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AVATAR_PROFILE_PATH = REPO_ROOT / "config" / "ai_avatar_profile.json"
DEFAULT_PRESENTATION_CATALOG_PATH = REPO_ROOT / "config" / "presentation_catalog.json"


class AvatarProfileError(RuntimeError):
    """Raised when the avatar profile, presentation catalog, or presentation settings are invalid."""

    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category


class AvatarProfile(BaseModel):
    """Structured, reusable configuration for consistent AI trainer presentation."""

    model_config = ConfigDict(extra="allow")

    profile_version: str = "1.0.0"
    avatar_id: str = Field(min_length=1)
    avatar_name: str = Field(min_length=1)
    avatar_role: str = Field(min_length=1)
    appearance: dict[str, Any]
    clothing: dict[str, Any]
    environment: dict[str, Any]
    personality: dict[str, Any]
    voice_profile: dict[str, Any]
    speaking_style: dict[str, Any]
    facial_expressions: dict[str, Any]
    gestures: dict[str, Any]
    body_language: dict[str, Any]
    camera_presentation: dict[str, Any]
    avatar_consistency_rules: list[str] = Field(min_length=1)
    lip_sync_requirements: dict[str, Any]
    prohibited_behaviors: list[str] = Field(min_length=1)


def resolve_config_path(raw: str | Path | None, fallback: Path) -> Path:
    """Resolve configured relative config paths against CWD first, then repository root."""
    if raw is None:
        return fallback
    candidate = Path(raw)
    if candidate.is_absolute() or candidate.exists():
        return candidate
    repo_candidate = REPO_ROOT / candidate
    return repo_candidate if repo_candidate.exists() else candidate


def get_avatar_profile_path(settings: Settings | None = None) -> Path:
    """Return the active reusable AI Avatar Profile path."""
    if settings is None:
        return DEFAULT_AVATAR_PROFILE_PATH
    return resolve_config_path(settings.avatar_profile_path, DEFAULT_AVATAR_PROFILE_PATH)


def get_presentation_catalog_path(settings: Settings | None = None) -> Path:
    """Return the active Presentation Catalog JSON path."""
    if settings is None:
        return DEFAULT_PRESENTATION_CATALOG_PATH
    return resolve_config_path(settings.presentation_catalog_path, DEFAULT_PRESENTATION_CATALOG_PATH)


def load_presentation_catalog(path: Path | None = None) -> dict[str, Any]:
    """Dynamically load and validate the presentation customization catalog."""
    target = path or DEFAULT_PRESENTATION_CATALOG_PATH
    if not target.is_file():
        raise AvatarProfileError(
            "missing_catalog",
            f"Presentation catalog configuration was not found at '{target.as_posix()}'.",
        )
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AvatarProfileError(
            "invalid_catalog",
            f"Presentation catalog at '{target.as_posix()}' is not valid JSON.",
        ) from exc
    if not isinstance(raw, dict):
        raise AvatarProfileError("invalid_catalog", "Presentation catalog must be a JSON object.")
    for key in ("avatars", "text_themes", "typography", "layouts", "defaults"):
        if key not in raw:
            raise AvatarProfileError(
                "invalid_catalog", f"Presentation catalog is missing required key '{key}'."
            )
    return raw


def default_presentation_settings(catalog: dict[str, Any] | None = None) -> PresentationSettings:
    """Return validated default presentation settings from the catalog."""
    loaded = catalog or load_presentation_catalog()
    defaults = loaded.get("defaults") or {}
    return PresentationSettings.model_validate(defaults)


def presentation_settings_digest(settings: PresentationSettings) -> str:
    """Return a stable SHA-256 digest of a validated PresentationSettings object."""
    payload = settings.model_dump(mode="json")
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def validate_presentation_settings(
    payload: PresentationSettings | dict[str, Any],
    catalog: dict[str, Any] | None = None,
) -> PresentationSettings:
    """Validate presentation selections strictly against the configured catalog."""
    loaded = catalog or load_presentation_catalog()
    try:
        settings = (
            payload
            if isinstance(payload, PresentationSettings)
            else PresentationSettings.model_validate(payload)
        )
    except ValidationError as exc:
        first_err = exc.errors()[0]
        loc = ".".join(str(part) for part in first_err.get("loc", ()))
        msg = f"{loc}: {first_err['msg']}" if loc else first_err["msg"]
        raise AvatarProfileError(
            "invalid_presentation",
            f"Presentation settings validation failed: {msg}",
        ) from exc

    avatar_ids = {item["avatar_id"] for item in loaded.get("avatars", []) if item.get("avatar_id")}
    positions = {item["id"] for item in loaded.get("avatar_positions", []) if item.get("id")}
    sizes = {item["id"] for item in loaded.get("avatar_sizes", []) if item.get("id")}
    gestures = {item["id"] for item in loaded.get("gesture_styles", []) if item.get("id")}
    tones = {item["id"] for item in loaded.get("presenter_tones", []) if item.get("id")}
    speeds = {item["id"] for item in loaded.get("speaking_speeds", []) if item.get("id")}
    pause_styles = {item["id"] for item in loaded.get("pause_styles", []) if item.get("id")}
    theme_ids = {item["theme_id"] for item in loaded.get("text_themes", []) if item.get("theme_id")}
    typo = loaded.get("typography") or {}
    fonts = set(typo.get("font_families") or [])
    font_sizes = set(typo.get("font_sizes") or [])
    font_weights = set(typo.get("font_weights") or [])
    alignments = set(typo.get("alignments") or [])
    subtitle_styles = {item["id"] for item in typo.get("subtitle_styles", []) if item.get("id")}
    layouts_cfg = loaded.get("layouts") or {}
    layout_modes = set(layouts_cfg.get("modes") or ["automatic", "manual"])
    layout_ids = {
        item["layout_id"] for item in layouts_cfg.get("options", []) if item.get("layout_id")
    }

    if settings.avatar.avatar_id not in avatar_ids:
        raise AvatarProfileError(
            "invalid_presentation", f"Unknown avatar_id '{settings.avatar.avatar_id}'."
        )
    if settings.avatar.position not in positions:
        raise AvatarProfileError(
            "invalid_presentation", f"Invalid avatar position '{settings.avatar.position}'."
        )
    if settings.avatar.size not in sizes:
        raise AvatarProfileError(
            "invalid_presentation", f"Invalid avatar size '{settings.avatar.size}'."
        )
    if settings.avatar.gesture_style not in gestures:
        raise AvatarProfileError(
            "invalid_presentation", f"Invalid gesture style '{settings.avatar.gesture_style}'."
        )
    if settings.avatar.presenter_tone not in tones:
        raise AvatarProfileError(
            "invalid_presentation", f"Invalid presenter tone '{settings.avatar.presenter_tone}'."
        )
    if settings.avatar.speaking_speed is not None and speeds and settings.avatar.speaking_speed not in speeds:
        raise AvatarProfileError(
            "invalid_presentation", f"Invalid speaking_speed '{settings.avatar.speaking_speed}'."
        )
    if settings.avatar.pauses is not None and pause_styles and settings.avatar.pauses not in pause_styles:
        raise AvatarProfileError(
            "invalid_presentation", f"Invalid pauses style '{settings.avatar.pauses}'."
        )
    if settings.text_theme.theme_id not in theme_ids:
        raise AvatarProfileError(
            "invalid_presentation", f"Unknown text theme_id '{settings.text_theme.theme_id}'."
        )
    if settings.typography.heading_font and settings.typography.heading_font not in fonts:
        raise AvatarProfileError(
            "invalid_presentation", f"Unsupported heading_font '{settings.typography.heading_font}'."
        )
    if settings.typography.body_font and settings.typography.body_font not in fonts:
        raise AvatarProfileError(
            "invalid_presentation", f"Unsupported body_font '{settings.typography.body_font}'."
        )
    if settings.typography.font_size and settings.typography.font_size not in font_sizes:
        raise AvatarProfileError(
            "invalid_presentation", f"Unsupported font_size '{settings.typography.font_size}'."
        )
    if settings.typography.font_weight not in font_weights:
        raise AvatarProfileError(
            "invalid_presentation", f"Unsupported font_weight '{settings.typography.font_weight}'."
        )
    if settings.typography.alignment not in alignments:
        raise AvatarProfileError(
            "invalid_presentation", f"Unsupported alignment '{settings.typography.alignment}'."
        )
    if settings.typography.subtitle_style not in subtitle_styles:
        raise AvatarProfileError(
            "invalid_presentation", f"Unsupported subtitle_style '{settings.typography.subtitle_style}'."
        )
    if settings.scene_layout.mode not in layout_modes:
        raise AvatarProfileError(
            "invalid_presentation", f"Unsupported scene layout mode '{settings.scene_layout.mode}'."
        )
    if (
        settings.scene_layout.default_layout
        and settings.scene_layout.default_layout not in layout_ids
    ):
        raise AvatarProfileError(
            "invalid_presentation", f"Unknown default_layout '{settings.scene_layout.default_layout}'."
        )
    for target_scene, override_layout in (settings.scene_layout.scene_overrides or {}).items():
        if not str(target_scene).strip():
            raise AvatarProfileError("invalid_presentation", "Scene override key cannot be empty.")
        if override_layout not in layout_ids:
            raise AvatarProfileError(
                "invalid_presentation",
                f"Unknown override layout '{override_layout}' for scene '{target_scene}'.",
            )
    for target_scene, avatar_override in (settings.scene_layout.scene_avatar_overrides or {}).items():
        if not str(target_scene).strip():
            raise AvatarProfileError("invalid_presentation", "Scene avatar override key cannot be empty.")
        if avatar_override.position is not None and avatar_override.position not in positions:
            raise AvatarProfileError(
                "invalid_presentation",
                f"Invalid avatar position '{avatar_override.position}' for scene '{target_scene}'.",
            )
        if avatar_override.size is not None and avatar_override.size not in sizes:
            raise AvatarProfileError(
                "invalid_presentation",
                f"Invalid avatar size '{avatar_override.size}' for scene '{target_scene}'.",
            )
        if avatar_override.gesture_style is not None and avatar_override.gesture_style not in gestures:
            raise AvatarProfileError(
                "invalid_presentation",
                f"Invalid gesture style '{avatar_override.gesture_style}' for scene '{target_scene}'.",
            )
    return settings


def load_avatar_profile(path: Path | None = None) -> AvatarProfile:
    """Dynamically load and validate the reusable AI Avatar Profile from disk."""
    target = path or DEFAULT_AVATAR_PROFILE_PATH
    if not target.is_file():
        raise AvatarProfileError(
            "missing_profile",
            f"AI Avatar Profile configuration was not found at '{target.as_posix()}'.",
        )
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AvatarProfileError(
            "invalid_profile",
            f"AI Avatar Profile configuration at '{target.as_posix()}' is not valid JSON.",
        ) from exc
    if not isinstance(raw, dict):
        raise AvatarProfileError(
            "invalid_profile", "AI Avatar Profile configuration must be a JSON object."
        )
    try:
        return AvatarProfile.model_validate(raw)
    except ValidationError as exc:
        raise AvatarProfileError(
            "invalid_profile",
            f"AI Avatar Profile configuration failed schema validation: {exc.errors()[0]['msg']}",
        ) from exc


def save_avatar_profile(
    payload: AvatarProfile | dict[str, Any], path: Path | None = None
) -> AvatarProfile:
    """Validate and persist updates to the reusable AI Avatar Profile configuration."""
    try:
        profile = (
            payload if isinstance(payload, AvatarProfile) else AvatarProfile.model_validate(payload)
        )
    except ValidationError as exc:
        raise AvatarProfileError(
            "invalid_profile",
            f"AI Avatar Profile configuration failed schema validation: {exc.errors()[0]['msg']}",
        ) from exc
    target = path or DEFAULT_AVATAR_PROFILE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(profile.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return profile


def resolve_catalog_avatar_profile(
    avatar_id: str | None = None,
    catalog: dict[str, Any] | None = None,
    base_profile: AvatarProfile | None = None,
) -> AvatarProfile:
    """Resolve an AvatarProfile view for any configured catalog avatar."""
    base = base_profile or load_avatar_profile()
    if avatar_id is None:
        return base
    cat = catalog or load_presentation_catalog()
    target_id = str(avatar_id).strip()
    if not target_id or target_id == base.avatar_id:
        return base
    avatars = {a["avatar_id"]: a for a in cat.get("avatars", [])}
    entry = avatars.get(target_id)
    if entry is None:
        raise AvatarProfileError("invalid_profile", f"Unsupported avatar_id '{target_id}'.")
    if entry.get("linked_profile_id") == base.avatar_id:
        return base.model_copy(
            update={
                "avatar_id": entry["avatar_id"],
                "avatar_name": entry.get("name") or base.avatar_name,
                "avatar_role": entry.get("role") or base.avatar_role,
            }
        )
    settings = PresentationSettings(avatar=AvatarSelection(avatar_id=target_id))
    return resolve_effective_presentation(settings, base, cat)["effective_avatar_profile"]


def save_catalog_avatar_profile(
    payload: AvatarProfile | dict[str, Any],
    avatar_id: str | None = None,
    *,
    catalog_path: Path | None = None,
    profile_path: Path | None = None,
) -> AvatarProfile:
    """Persist edits to a selected catalog avatar profile (and base profile when linked)."""
    try:
        profile = (
            payload if isinstance(payload, AvatarProfile) else AvatarProfile.model_validate(payload)
        )
    except ValidationError as exc:
        raise AvatarProfileError(
            "invalid_profile",
            f"AI Avatar Profile configuration failed schema validation: {exc.errors()[0]['msg']}",
        ) from exc
    cat_target = catalog_path or DEFAULT_PRESENTATION_CATALOG_PATH
    cat = load_presentation_catalog(cat_target)
    base = load_avatar_profile(profile_path)
    target_id = str(avatar_id or profile.avatar_id or "").strip()
    avatars = cat.get("avatars") or []
    matched = next((a for a in avatars if a.get("avatar_id") == target_id), None)
    if matched is None and (target_id == base.avatar_id or not target_id):
        return save_avatar_profile(profile, profile_path)
    if matched is None:
        raise AvatarProfileError("invalid_profile", f"Unsupported avatar_id '{target_id}'.")
    matched["name"] = profile.avatar_name
    matched["role"] = profile.avatar_role
    if profile.appearance.get("overall_visual_identity"):
        matched["description"] = profile.appearance["overall_visual_identity"]
    if profile.appearance.get("presenter_persona"):
        matched["persona"] = profile.appearance["presenter_persona"]
    if profile.clothing.get("primary_attire"):
        matched["attire"] = profile.clothing["primary_attire"]
    if profile.voice_profile.get("voice_type"):
        matched["voice_description"] = profile.voice_profile["voice_type"]
    matched["voice_profile"] = dict(profile.voice_profile)
    matched["personality"] = dict(profile.personality)
    matched["facial_expressions"] = dict(profile.facial_expressions)
    matched["body_language"] = dict(profile.body_language)
    cat_target.write_text(json.dumps(cat, indent=2) + "\n", encoding="utf-8")
    if matched.get("linked_profile_id") == base.avatar_id:
        linked = profile.model_copy(update={"avatar_id": base.avatar_id})
        save_avatar_profile(linked, profile_path)
    return profile


def position_to_camera_token(position: str) -> str:
    return {"left": "center_left", "center": "center", "right": "center_right"}.get(
        position, position
    )


def size_to_framing_token(size: str) -> str:
    return {"small": "wide_inset_shot", "medium": "medium_shot", "large": "medium_close_shot"}.get(
        size, "medium_shot"
    )


def resolve_effective_presentation(
    settings: PresentationSettings | dict[str, Any] | None,
    base_avatar_profile: AvatarProfile | None = None,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve user presentation settings against the catalog and reusable base profile."""
    loaded = catalog or load_presentation_catalog()
    base = base_avatar_profile or load_avatar_profile()
    validated = (
        validate_presentation_settings(settings, loaded)
        if settings is not None
        else default_presentation_settings(loaded)
    )
    avatars_by_id = {item["avatar_id"]: item for item in loaded.get("avatars", [])}
    themes_by_id = {item["theme_id"]: item for item in loaded.get("text_themes", [])}
    gestures_by_id = {item["id"]: item for item in loaded.get("gesture_styles", [])}
    tones_by_id = {item["id"]: item for item in loaded.get("presenter_tones", [])}
    speeds_by_id = {item["id"]: item for item in loaded.get("speaking_speeds", [])}
    pauses_by_id = {item["id"]: item for item in loaded.get("pause_styles", [])}
    subtitles_by_id = {
        item["id"]: item for item in (loaded.get("typography") or {}).get("subtitle_styles", [])
    }
    layouts_by_id = {
        item["layout_id"]: item for item in (loaded.get("layouts") or {}).get("options", [])
    }

    avatar_entry = avatars_by_id[validated.avatar.avatar_id]
    avatar_enabled = bool(avatar_entry.get("avatar_enabled", True))
    theme = themes_by_id[validated.text_theme.theme_id]
    gesture_entry = gestures_by_id[validated.avatar.gesture_style]
    tone_entry = tones_by_id[validated.avatar.presenter_tone]
    subtitle_entry = subtitles_by_id[validated.typography.subtitle_style]

    position_token = position_to_camera_token(validated.avatar.position)
    size_framing = size_to_framing_token(validated.avatar.size)

    speed_override = (
        (speeds_by_id.get(validated.avatar.speaking_speed) or {}).get("instruction")
        if validated.avatar.speaking_speed
        else None
    )
    pauses_override = (
        (pauses_by_id.get(validated.avatar.pauses) or {}).get("instruction")
        if validated.avatar.pauses
        else None
    )

    if not avatar_enabled:
        entry_voice = dict(avatar_entry.get("voice_profile") or {})
        effective_profile = base.model_copy(
            update={
                "avatar_id": "no_avatar",
                "avatar_name": avatar_entry["name"],
                "avatar_role": avatar_entry.get("role")
                or "Voiceover narrator without an on-screen presenter.",
                "appearance": {"presenter_persona": "No on-screen presenter"},
                "clothing": {"primary_attire": "None"},
                "voice_profile": {
                    **base.voice_profile,
                    **entry_voice,
                    "voice_type": avatar_entry.get("voice_description")
                    or "Clear natural instructional voiceover",
                    "tone": f"{validated.avatar.presenter_tone.title()}: {tone_entry.get('instruction', '')}",
                    "speaking_speed": speed_override or entry_voice.get("speaking_speed") or base.voice_profile.get("speaking_speed", "Moderate instructional pace"),
                    "pauses": pauses_override or entry_voice.get("pauses") or base.voice_profile.get("pauses", "Natural pauses synchronized with visual transitions"),
                },
                "avatar_consistency_rules": [
                    "Do not show an on-screen AI avatar; render structured SOP visuals, text overlays, and voiceover narration only."
                ],
                "lip_sync_requirements": {
                    "enabled": False,
                    "instruction": "No on-screen avatar lip-sync required; synchronize captions cleanly with voiceover.",
                    "subtitle_alignment": base.lip_sync_requirements.get("subtitle_alignment", ""),
                },
            }
        )
    elif avatar_entry.get("linked_profile_id") == base.avatar_id:
        effective_profile = base.model_copy(
            update={
                "avatar_id": avatar_entry["avatar_id"],
                "avatar_name": avatar_entry.get("name") or base.avatar_name,
                "gestures": {
                    **base.gestures,
                    "style": gesture_entry.get("instruction") or base.gestures.get("style"),
                },
                "voice_profile": {
                    **base.voice_profile,
                    "tone": f"{validated.avatar.presenter_tone.title()}: {tone_entry.get('instruction', '')}",
                    "speaking_speed": speed_override or base.voice_profile.get("speaking_speed", "Moderate, steady instructional pace"),
                    "pauses": pauses_override or base.voice_profile.get("pauses", "Natural pauses between explanations"),
                },
                "camera_presentation": {
                    **base.camera_presentation,
                    "default_position": position_token,
                    "default_framing": size_framing,
                },
            }
        )
    else:
        entry_voice = dict(avatar_entry.get("voice_profile") or {})
        entry_personality = dict(avatar_entry.get("personality") or {})
        entry_expressions = dict(avatar_entry.get("facial_expressions") or {})
        entry_body = dict(avatar_entry.get("body_language") or {})
        effective_profile = base.model_copy(
            update={
                "avatar_id": avatar_entry["avatar_id"],
                "avatar_name": avatar_entry["name"],
                "avatar_role": avatar_entry.get("role") or base.avatar_role,
                "appearance": {
                    "presenter_persona": avatar_entry.get("persona") or avatar_entry["description"],
                    "hairstyle": avatar_entry.get("hairstyle") or "Neat, professional appearance",
                    "overall_visual_identity": avatar_entry["description"],
                },
                "clothing": {
                    "primary_attire": avatar_entry.get("attire")
                    or "Clean professional attire supported by the SOP",
                    "consistency_note": "Retain the exact same configured attire across every scene.",
                },
                "personality": {**base.personality, **entry_personality},
                "voice_profile": {
                    **base.voice_profile,
                    **entry_voice,
                    "voice_type": entry_voice.get("voice_type")
                    or avatar_entry.get("voice_description")
                    or base.voice_profile.get("voice_type"),
                    "tone": f"{validated.avatar.presenter_tone.title()}: {tone_entry.get('instruction', '')}",
                    "speaking_speed": speed_override
                    or entry_voice.get("speaking_speed")
                    or base.voice_profile.get("speaking_speed", "Moderate"),
                    "pauses": pauses_override
                    or entry_voice.get("pauses")
                    or base.voice_profile.get("pauses", "Natural pauses between explanations"),
                    "consistency_rule": "Maintain the exact same configured trainer voice, pitch, cadence, and accent across every scene",
                },
                "facial_expressions": {**base.facial_expressions, **entry_expressions},
                "body_language": {**base.body_language, **entry_body},
                "gestures": {
                    **base.gestures,
                    "style": gesture_entry.get("instruction") or base.gestures.get("style"),
                },
                "camera_presentation": {
                    **base.camera_presentation,
                    "default_position": position_token,
                    "default_framing": size_framing,
                },
                "avatar_consistency_rules": [
                    f"Use exactly one consistent '{avatar_entry['name']}' AI trainer throughout the entire training video.",
                    "Maintain the exact same face, hairstyle, clothing, age appearance, and overall visual identity in every scene.",
                    "Maintain the exact same trainer voice and accent across all scenes.",
                    "Do not switch presenters, change attire, or introduce a second narrator.",
                ],
            }
        )

    resolved_heading_font = validated.typography.heading_font or theme.get("heading_font") or "Arial"
    resolved_body_font = validated.typography.body_font or theme.get("body_font") or "Open Sans"
    resolved_font_size = validated.typography.font_size or theme.get("default_body_size") or "medium"
    default_layout_id = validated.scene_layout.default_layout
    if validated.scene_layout.mode == "manual" and not default_layout_id:
        default_layout_id = "bullet_points"

    return {
        "settings": validated.model_dump(mode="json"),
        "settings_sha256": presentation_settings_digest(validated),
        "avatar_enabled": avatar_enabled,
        "avatar_entry": avatar_entry,
        "avatar_position": validated.avatar.position,
        "avatar_position_token": position_token,
        "avatar_size": validated.avatar.size,
        "avatar_framing_token": size_framing,
        "gesture_style": validated.avatar.gesture_style,
        "gesture_instruction": gesture_entry.get("instruction", ""),
        "gestures_by_id": gestures_by_id,
        "presenter_tone": validated.avatar.presenter_tone,
        "tone_instruction": tone_entry.get("instruction", ""),
        "speaking_speed": str(effective_profile.voice_profile.get("speaking_speed") or "Moderate, steady instructional pace"),
        "pauses": str(effective_profile.voice_profile.get("pauses") or "Natural pauses between explanations"),
        "effective_avatar_profile": effective_profile,
        "theme": theme,
        "typography": {
            "heading_font": resolved_heading_font,
            "body_font": resolved_body_font,
            "font_size": resolved_font_size,
            "font_weight": validated.typography.font_weight,
            "alignment": validated.typography.alignment,
            "subtitle_style": validated.typography.subtitle_style,
            "subtitle_description": subtitle_entry.get("description", ""),
        },
        "scene_layout": {
            "mode": validated.scene_layout.mode,
            "default_layout": default_layout_id,
            "default_layout_name": (layouts_by_id.get(default_layout_id or "") or {}).get("name"),
            "scene_overrides": dict(validated.scene_layout.scene_overrides or {}),
            "scene_avatar_overrides": {
                key: override.model_dump(mode="json", exclude_none=True)
                for key, override in (validated.scene_layout.scene_avatar_overrides or {}).items()
            },
            "layouts_by_id": layouts_by_id,
        },
    }


def _join_dict_values(mapping: dict[str, Any]) -> str:
    parts: list[str] = []
    for value in mapping.values():
        if isinstance(value, list):
            parts.extend(str(item).strip() for item in value if str(item).strip())
        elif value is not None and str(value).strip():
            parts.append(str(value).strip())
    return "; ".join(parts)


def avatar_profile_summary(profile: AvatarProfile, *, avatar_enabled: bool = True) -> dict[str, Any]:
    """Return a clean summary dict of the resolved avatar profile without internal tracking IDs."""
    return {
        "avatar_id": profile.avatar_id,
        "avatar_name": profile.avatar_name,
        "avatar_role": profile.avatar_role,
        "avatar_enabled": avatar_enabled,
        "appearance": profile.appearance,
        "clothing": profile.clothing,
        "environment": profile.environment,
        "personality": profile.personality,
        "voice_profile": profile.voice_profile,
        "speaking_style": profile.speaking_style,
        "facial_expressions": profile.facial_expressions,
        "gestures": profile.gestures,
        "body_language": profile.body_language,
        "camera_presentation": profile.camera_presentation,
        "avatar_consistency_rules": profile.avatar_consistency_rules,
        "lip_sync_requirements": profile.lip_sync_requirements,
        "prohibited_behaviors": profile.prohibited_behaviors,
    }


def compile_global_avatar_instructions(
    profile: AvatarProfile,
    resolved_presentation: dict[str, Any],
) -> dict[str, str]:
    """Compile global presentation, avatar, voice, lip-sync, and consistency blocks from config."""
    avatar_enabled = bool(resolved_presentation.get("avatar_enabled", profile.avatar_id != "no_avatar"))
    voice = profile.voice_profile
    speaking = profile.speaking_style
    theme = resolved_presentation.get("theme") or {}
    typo = resolved_presentation.get("typography") or {}
    layout_cfg = resolved_presentation.get("scene_layout") or {}
    tone_note = resolved_presentation.get("tone_instruction") or voice.get("tone") or "Professional trainer tone."
    speed_note = resolved_presentation.get("speaking_speed") or voice.get("speaking_speed") or "Moderate pace."
    pause_note = resolved_presentation.get("pauses") or voice.get("pauses") or "Natural pauses."

    theme_line = (
        f"Text Theme: {theme.get('theme_name', 'Corporate Blue')} — "
        f"background {theme.get('background_color', '#F2F7FB')}, "
        f"heading {theme.get('heading_color', '#0F3D5E')}, "
        f"body text {theme.get('body_text_color', '#1E293B')}, "
        f"highlight {theme.get('highlight_color', '#1B7188')}."
    )
    typography_line = (
        f"Typography: heading font {typo.get('heading_font', 'Arial')}, "
        f"body font {typo.get('body_font', 'Open Sans')}, "
        f"font size {typo.get('font_size', 'medium')}, "
        f"font weight {typo.get('font_weight', 'regular')}, "
        f"text alignment {typo.get('alignment', 'left')}, "
        f"subtitle style {typo.get('subtitle_style', 'highlighted')} "
        f"({typo.get('subtitle_description', '')})."
    )
    default_layout = layout_cfg.get("default_layout_name") or layout_cfg.get("default_layout") or "Content-driven per scene"
    layout_line = (
        f"Scene Layout Mode: {layout_cfg.get('mode', 'automatic')} "
        f"(default: {default_layout}). Never duplicate information across multiple layouts or invent missing tables or steps."
    )

    if not avatar_enabled:
        return {
            "avatar_instructions": (
                "No On-Screen AI Avatar Mode (no_avatar): Do NOT display or generate an on-screen AI presenter or avatar in any scene. "
                "Render structured SOP headings, on-screen text, SOP-backed tables, diagrams, and clean voiceover narration only."
            ),
            "voice_instructions": (
                f"Voiceover narration only (no on-screen presenter). Presenter tone: {resolved_presentation.get('presenter_tone', 'professional')} ({tone_note}). "
                f"Voice type: {voice.get('voice_type', 'Clear natural instructional voiceover')}. "
                f"Speaking speed: {speed_note}. Pauses: {pause_note}. "
                f"Speaking style: {_join_dict_values(speaking)}. "
                "Maintain the exact same narrator voice across all scenes."
            ),
            "lip_sync_instructions": (
                "No on-screen AI avatar is enabled; omit presenter lip-sync cues. "
                "Display voiceover subtitles verbatim from the validated narration and synchronize timing in the external video platform."
            ),
            "theme_and_typography": f"{theme_line}\n{typography_line}\n{layout_line}",
            "final_consistency_instructions": (
                "Maintain voiceover-only mode with no on-screen presenter across every scene. "
                "Keep consistent narrator voice, selected text theme colors, typography, and scene sequence using only validated SOP content."
            ),
        }

    traits = ", ".join(str(item).strip() for item in (profile.personality.get("traits") or []) if str(item).strip())
    demeanor = str(profile.personality.get("teaching_demeanor") or "").strip()
    coat = str(profile.clothing.get("primary_attire") or "White laboratory coat").strip()
    pos = resolved_presentation.get("avatar_position", "right")
    sz = resolved_presentation.get("avatar_size", "medium")
    g_style = resolved_presentation.get("gesture_style", "natural")
    g_instr = resolved_presentation.get("gesture_instruction", "")
    p_tone = resolved_presentation.get("presenter_tone", "professional")
    non_overlap = {
        "left": "Place the avatar on the left and all SOP text/tables/diagrams on the right with clear margins so text and avatar never overlap.",
        "right": "Place the avatar on the right and all SOP text/tables/diagrams on the left with clear margins so text and avatar never overlap.",
        "center": "Center the avatar cleanly and frame SOP visuals/text in non-overlapping side or header inset panels with clear margins.",
    }.get(pos, "Keep text and avatar in distinct non-overlapping regions.")

    avatar_block = (
        f"Selected Avatar: {profile.avatar_name} ({profile.avatar_id}). Role: {profile.avatar_role} "
        f"Appearance: {_join_dict_values(profile.appearance)}. "
        f"Clothing: {_join_dict_values(profile.clothing)}. "
        f"Environment: {_join_dict_values(profile.environment)}. "
        + (f"Personality: {traits}. {demeanor} " if traits or demeanor else "")
        + f"Default Placement: position={pos}, size={sz}. {non_overlap} "
        f"Gesture Style: {g_style} ({g_instr}). "
        f"Facial Expressions: {_join_dict_values(profile.facial_expressions)}. "
        f"Body Language: {_join_dict_values(profile.body_language)}. "
        f"Consistency Rules: {' '.join(profile.avatar_consistency_rules)} "
        f"Prohibited Behaviors: {' '.join(profile.prohibited_behaviors)}"
    ).strip()

    voice_block = (
        f"Voice Type: {voice.get('voice_type', 'Natural human-sounding trainer voice')}. "
        f"Presenter Tone: {p_tone} ({tone_note}). "
        f"Speaking Speed: {speed_note}. Pauses: {pause_note}. "
        f"Pronunciation & Clarity: {voice.get('pronunciation', '')}. "
        f"Speaking Style: {_join_dict_values(speaking)}. "
        f"{voice.get('consistency_rule', 'Maintain the exact same voice, pitch, cadence, and accent across every scene.')}"
    ).strip()

    lip = profile.lip_sync_requirements
    lip_sync_block = (
        f"Lip-sync enabled: yes. {lip.get('instruction', '')} "
        f"{lip.get('facial_alignment', '')} "
        f"{lip.get('subtitle_alignment', '')} "
        f"{lip.get('external_platform_note', '')}"
    ).strip()

    consistency_block = (
        f"Maintain avatar '{profile.avatar_name}' consistently across every scene with identical face, hairstyle, {coat.lower()}, and voice. "
        "Keep gestures presentation-only, never invent physical SOP actions, maintain non-overlapping text/avatar placement, "
        "and synchronize subtitles and lip movement to the exact validated narration."
    )

    return {
        "avatar_instructions": avatar_block,
        "voice_instructions": voice_block,
        "lip_sync_instructions": lip_sync_block,
        "theme_and_typography": f"{theme_line}\n{typography_line}\n{layout_line}",
        "final_consistency_instructions": consistency_block,
    }
