"""Provider registry and voice discovery for Phase 2.1 local TTS synthesis."""

from __future__ import annotations

from typing import Literal

from ...core.config import MODEL_ROOT, Settings
from ..contracts import VoiceOption
from ..providers.base import SynthesizedAudio, TTSProvider, TTSProviderError
from ..providers.kokoro import KokoroONNXProvider
from ..providers.piper import PiperTTSProvider


def create_tts_provider(
    settings: Settings,
    *,
    provider_id: Literal["kokoro_onnx", "piper_tts"] | None = None,
) -> TTSProvider:
    """Instantiate the requested or configured local TTS provider."""
    chosen = provider_id or settings.tts_provider
    if chosen == "kokoro_onnx":
        return KokoroONNXProvider(model_dir=settings.tts_model_dir or MODEL_ROOT / "kokoro")
    if chosen == "piper_tts":
        return PiperTTSProvider(model_dir=settings.tts_model_dir or MODEL_ROOT / "piper")
    raise TTSProviderError(f"Unsupported TTS provider: '{chosen}'.")


def discover_voices(
    settings: Settings,
    *,
    provider_id: Literal["kokoro_onnx", "piper_tts"] | None = None,
    provider: TTSProvider | None = None,
) -> list[VoiceOption]:
    """Return available voices with gender/accent/license metadata for a local provider."""
    active = provider or create_tts_provider(settings, provider_id=provider_id)
    if hasattr(active, "voice_catalog"):
        return list(active.voice_catalog())  # type: ignore[no-any-return]
    return [
        VoiceOption(
            provider_id=active.provider_id,
            voice_id=vid,
            display_name=vid,
            gender="unknown",
            accent="Unknown",
            license_spdx=active.license_spdx,
        )
        for vid in active.available_voices()
    ]


__all__ = [
    "KokoroONNXProvider",
    "PiperTTSProvider",
    "SynthesizedAudio",
    "TTSProvider",
    "TTSProviderError",
    "create_tts_provider",
    "discover_voices",
]
