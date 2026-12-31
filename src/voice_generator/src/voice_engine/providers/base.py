"""Provider-independent TTS interface and shared audio output primitives."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class TTSProviderError(RuntimeError):
    """Raised when a local TTS provider is unavailable, misconfigured, or fails synthesis."""


@dataclass(frozen=True)
class SynthesizedAudio:
    """Raw 16-bit mono PCM output produced by a TTSProvider."""

    pcm_int16: bytes
    sample_rate_hz: int
    duration_ms: int
    voice_id: str


class TTSProvider(Protocol):
    """Protocol implemented by all local or approved TTS synthesis providers."""

    provider_id: str
    default_voice: str
    license_spdx: str

    def available_voices(self) -> tuple[str, ...]:
        """Return supported voice IDs for this provider."""

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        speed: float = 1.0,
    ) -> SynthesizedAudio:
        """Synthesize spoken text into 16-bit mono PCM audio."""
