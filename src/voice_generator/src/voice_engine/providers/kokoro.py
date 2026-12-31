"""Kokoro ONNX local TTS provider (MIT wrapper + Apache-2.0 Kokoro-82M weights/voices)."""

from __future__ import annotations

from pathlib import Path
from threading import Lock
from typing import Any

from ..contracts import VoiceOption
from ..providers.base import SynthesizedAudio, TTSProviderError

KOKORO_SAMPLE_RATE = 24000
_ENGINE_CACHE: dict[tuple[str, str], Any] = {}
_ENGINE_LOCK = Lock()

_ACCENT_PREFIXES: dict[str, tuple[str, str]] = {
    "af_": ("female", "American English"),
    "am_": ("male", "American English"),
    "bf_": ("female", "British English"),
    "bm_": ("male", "British English"),
    "ef_": ("female", "Spanish"),
    "em_": ("male", "Spanish"),
    "ff_": ("female", "French"),
    "hf_": ("female", "Hindi"),
    "hm_": ("male", "Hindi"),
    "if_": ("female", "Italian"),
    "im_": ("male", "Italian"),
    "jf_": ("female", "Japanese"),
    "jm_": ("male", "Japanese"),
    "pf_": ("female", "Brazilian Portuguese"),
    "pm_": ("male", "Brazilian Portuguese"),
    "zf_": ("female", "Mandarin Chinese"),
    "zm_": ("male", "Mandarin Chinese"),
}


class KokoroONNXProvider:
    """Local neural TTS provider backed by kokoro-onnx and Kokoro-82M ONNX weights."""

    provider_id = "kokoro_onnx"
    default_voice = "af_heart"
    license_spdx = (
        "MIT (kokoro-onnx) / Apache-2.0 (Kokoro-82M weights & voices); "
        "GPL-3.0 runtime G2P (phonemizer/espeakng-loader)"
    )

    def __init__(
        self,
        model_dir: Path | str = Path("models/tts/kokoro"),
        *,
        model_filename: str = "kokoro-v1.0.onnx",
        voices_filename: str = "voices-v1.0.bin",
        lang: str = "en-us",
    ) -> None:
        self.model_dir = Path(model_dir)
        self.model_path = self.model_dir / model_filename
        self.voices_path = self.model_dir / voices_filename
        self.lang = lang
        self._engine: Any | None = None

    def _get_engine(self) -> Any:
        if self._engine is not None:
            return self._engine
        try:
            from kokoro_onnx import Kokoro
        except ImportError as exc:
            raise TTSProviderError(
                "kokoro-onnx is not installed in the active Python environment."
            ) from exc

        if not self.model_path.is_file() or not self.voices_path.is_file():
            raise TTSProviderError(
                f"Kokoro ONNX model files not found under '{self.model_dir}'. "
                f"Expected '{self.model_path.name}' and '{self.voices_path.name}'."
            )
        cache_key = (str(self.model_path.resolve()), str(self.voices_path.resolve()))
        with _ENGINE_LOCK:
            engine = _ENGINE_CACHE.get(cache_key)
            if engine is None:
                engine = Kokoro(str(self.model_path), str(self.voices_path))
                _ENGINE_CACHE[cache_key] = engine
        self._engine = engine
        return engine

    def available_voices(self) -> tuple[str, ...]:
        """Return voice IDs bundled in voices-v1.0.bin."""
        engine = self._get_engine()
        return tuple(sorted(engine.get_voices()))

    def voice_catalog(self) -> list[VoiceOption]:
        """Return structured voice metadata including gender and accent labels."""
        options: list[VoiceOption] = []
        for voice_id in self.available_voices():
            prefix = voice_id[:3]
            gender, accent = _ACCENT_PREFIXES.get(prefix, ("unknown", "Unknown"))
            display = f"{voice_id} ({accent} {gender.title()})"
            options.append(
                VoiceOption(
                    provider_id=self.provider_id,
                    voice_id=voice_id,
                    display_name=display,
                    gender=gender,  # type: ignore[arg-type]
                    accent=accent,
                    license_spdx=self.license_spdx,
                )
            )
        return options

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        speed: float = 1.0,
    ) -> SynthesizedAudio:
        """Synthesize text locally with Kokoro ONNX and convert float32 samples to int16 PCM."""
        cleaned = " ".join(text.split()).strip()
        if not cleaned:
            raise TTSProviderError("Cannot synthesize empty narration text.")
        selected_voice = voice_id or self.default_voice
        engine = self._get_engine()
        import numpy as np
        voices = engine.get_voices()
        if selected_voice not in voices:
            raise TTSProviderError(
                f"Unknown Kokoro voice '{selected_voice}'. Available sample: {sorted(voices)[:8]}"
            )
        samples, sample_rate = engine.create(
            cleaned,
            voice=selected_voice,
            speed=speed,
            lang=self.lang,
        )
        pcm = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
        pcm_int16 = (pcm * 32767.0).astype("<i2").tobytes()
        duration_ms = max(1, round(len(pcm) * 1000 / int(sample_rate)))
        return SynthesizedAudio(
            pcm_int16=pcm_int16,
            sample_rate_hz=int(sample_rate),
            duration_ms=duration_ms,
            voice_id=selected_voice,
        )
