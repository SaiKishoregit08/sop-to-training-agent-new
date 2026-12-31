"""Validate reviewed speech handoff through the installed local providers."""
from hashlib import sha256
from io import BytesIO
from unittest.mock import patch
import wave

from fastapi.testclient import TestClient
from pptx import Presentation

from src.api.workbench import app
from src.voice_generator.src.core.config import Settings, get_settings
from src.voice_generator.src.voice_engine import presentation as p
from src.voice_generator.src.voice_engine.api import get_standalone_voice_provider, workbench_voice_app
from src.voice_generator.src.voice_engine.cache import GLOBAL_AUDIO_CACHE
from src.voice_generator.src.voice_engine.providers import create_tts_provider
from tests.benchmarks.narration_readiness import ROOT, write
from tests.benchmarks.presenter_phase5 import text
from tests.test_automatic_deck_narration import AI, deck_stream
from tests.test_powerpoint_voice import _post, presenter_draft
from tests.test_semantic_teaching_plan_phase3 import deck_bytes


class RecordingProvider:
    def __init__(self, provider):
        self.provider = provider
        self.inputs = []

    def __getattr__(self, name):
        return getattr(self.provider, name)

    def synthesize(self, text, *, voice_id, speed):
        self.inputs.append({"text": text, "voice_id": voice_id, "speed": speed})
        return self.provider.synthesize(text, voice_id=voice_id, speed=speed)


def sample_provider(client, data, provider_id, out):
    settings = Settings(_env_file=None, llm_api_key="fixture", tts_provider=provider_id)
    recorder = RecordingProvider(create_tts_provider(settings))
    GLOBAL_AUDIO_CACHE.clear()
    good = "The field office provides the orange ALG badge. Arrive at 3 PM."

    def writer(settings, instructions, payload, schema):
        if schema is p.PresenterDraft:
            raw = good + " The orange ALG badge comes from the field office, and arrival is at 3 PM."
            return presenter_draft(payload, raw)
        if schema is p.PresenterQualityReview:
            return schema(findings=["S3 repeats the information already given in S1 and S2."]
                          if len(payload["script_passages"]) == 3 else [])
        return schema(findings=[], coverage=[
            {"fact_id": fact["fact_id"], "excerpts": [f"S{index}"]}
            for index, fact in enumerate(payload["evidence"], 1)
        ])

    with patch.dict(workbench_voice_app.dependency_overrides, {
        get_settings: lambda: settings, get_standalone_voice_provider: lambda: recorder,
    }):
        with patch.object(p, "request_narration_json", writer):
            slides, events = deck_stream(client, data, **AI)
        slide, = slides
        assert slide["narration_status"] == "ready" and slide["script"] == good
        assert slide["diagnostics"]["local_repair_attempts"] == 1
        request = {
            "source_sha256": events[0]["source_sha256"], "narration_mode": "llm",
            "review_confirmed": True, "include_mp3": False,
            "scripts": {1: good}, "instructor_reviews": {1: slide["instructor_review"]},
        }
        with patch.object(p, "request_narration_json", side_effect=AssertionError("Unexpected model request")):
            assert _post(client, "synthesize", data, {**request, "review_confirmed": False}).status_code == 422
            first = _post(client, "synthesize", data, request)
            first.raise_for_status()
            job = first.json()
            original, = job["narration_manifest"]["segments"]
            expected = p.REVIEW_NOTICE + " " + slide["plan"]["script_spoken"]
            assert "three P M" in expected and "A L G" in expected
            assert original["script_spoken"] == expected == recorder.inputs[0]["text"]
            cached = _post(client, "synthesize", data, request)
            cached.raise_for_status()
            assert len(recorder.inputs) == 1
            cached_segment, = cached.json()["narration_manifest"]["segments"]
            assert cached_segment["script_spoken"] == expected
            base = f"/api/v1/voice/jobs/{job['job_id']}"
            endpoint = f"{base}/segments/{original['segment_id']}/regenerate"
            assert client.post(endpoint, json={"new_script": good.replace("3 PM", "4 PM")}).status_code == 422
            replay = client.post(endpoint, json={"include_mp3": False})
            replay.raise_for_status()
            regenerated, = replay.json()["narration_manifest"]["segments"]
            assert len(recorder.inputs) == 2 and regenerated["script_spoken"] == expected == recorder.inputs[1]["text"]
            wav = client.get(f"{base}/audio/{original['segment_id']}?fmt=wav")
            wav.raise_for_status()
        with wave.open(BytesIO(wav.content)) as handle:
            seconds = handle.getnframes() / handle.getframerate()
            assert seconds > 0 and any(handle.readframes(handle.getnframes()))
        filename = f"{provider_id}.wav"
        (out / filename).write_bytes(wav.content)
        return {"provider": provider_id, "selected_script": good, "verified_speech": expected,
                "provider_inputs": recorder.inputs,
                "speech_preparation_version": slide["plan"]["speech_preparation_version"],
                "speech_locale": slide["plan"]["speech_locale"],
                "cached_repeat_provider_calls": 0, "regeneration_provider_calls": 1,
                "changed_time_rejected": True, "missing_deck_confirmation_rejected": True,
                "wav": filename, "sha256": sha256(wav.content).hexdigest(), "seconds": seconds}


def main():
    out = ROOT / "phase5a/audio"
    out.mkdir(parents=True, exist_ok=True)
    fixture = Presentation()
    text(fixture, "Badge and arrival", "The field office issues the orange ALG badge.", "Arrive at 3 PM.")
    source = deck_bytes(fixture)
    rows = []
    with TestClient(app) as client:
        for provider in ("kokoro_onnx", "piper_tts"):
            rows.append(sample_provider(client, source, provider, out))
            write(out / "validation.json", {"run_type": "Simulated model and actual local synthesis",
                                            "listener_assessed": False, "providers": rows})


if __name__ == "__main__":
    main()
