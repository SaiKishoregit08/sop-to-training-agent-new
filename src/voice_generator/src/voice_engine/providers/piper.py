"""Optional Piper ONNX local TTS provider adapter (not installed by default due to GPL-3.0-or-later package license)."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any
import wave

from ..providers.base import SynthesizedAudio, TTSProviderError


class PiperTTSProvider:
    """Optional local adapter for Piper ONNX voice models when explicitly installed."""

    provider_id = "piper_tts"
    default_voice = "en_US-joe-medium"
    license_spdx = "GPL-3.0-or-later (piper-tts); voice license depends on selected model (e.g., CC0 for en_US-joe-medium)"

    def __init__(self, model_dir: Path | str = Path("models/tts/piper")) -> None:
        self.model_dir = Path(model_dir)
        self._voices: dict[str, Any] = {}

    def available_voices(self) -> tuple[str, ...]:
        """Discover local .onnx Piper voice models in model_dir."""
        self._piper_api()
        if not self.model_dir.is_dir():
            return ()
        return tuple(sorted(
            path.stem for path in self.model_dir.glob("*.onnx")
            if path.with_suffix(".onnx.json").is_file()
        ))

    @staticmethod
    def _piper_api() -> tuple[Any, Any]:
        try:
            from piper_tts import PiperVoice, SynthesisConfig
        except ImportError as exc:
            try:
                from piper import PiperVoice, SynthesisConfig
            except ImportError:
                raise TTSProviderError("Install the voice-piper extra to use Piper TTS.") from exc
        return PiperVoice, SynthesisConfig

    def _load_voice(self, voice_id: str) -> Any:
        if voice_id in self._voices:
            return self._voices[voice_id]
        if voice_id not in self.available_voices():
            raise TTSProviderError(f"Piper voice '{voice_id}' needs local .onnx and .onnx.json files.")
        PiperVoice, _ = self._piper_api()
        model_path = self.model_dir / f"{voice_id}.onnx"
        voice = PiperVoice.load(str(model_path))
        self._voices[voice_id] = voice
        return voice

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str | None = None,
        speed: float = 1.0,
    ) -> SynthesizedAudio:
        """Synthesize text using a local Piper ONNX model."""
        cleaned = " ".join(text.split()).strip()
        if not cleaned:
            raise TTSProviderError("Cannot synthesize empty narration text.")
        selected_voice = voice_id or self.default_voice
        voice = self._load_voice(selected_voice)
        _, SynthesisConfig = self._piper_api()
        buffer = BytesIO()
        with wave.open(buffer, "wb") as wf:
            voice.synthesize_wav(cleaned, wf, SynthesisConfig(length_scale=1.0 / speed))
        buffer.seek(0)
        with wave.open(buffer, "rb") as wf:
            sample_rate = wf.getframerate()
            frames = wf.getnframes()
            pcm_int16 = wf.readframes(frames)
        duration_ms = max(1, round(frames * 1000 / sample_rate))
        return SynthesizedAudio(
            pcm_int16=pcm_int16,
            sample_rate_hz=sample_rate,
            duration_ms=duration_ms,
            voice_id=selected_voice,
        )
