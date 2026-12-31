"""Standalone verification tests for the packaged Voice Generator."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.core.config import Settings
from src.voice_engine.api import voice_app
from src.voice_engine.contracts import (
    BlueprintVoiceRequest,
    NarrationInputRequest,
    PlainTextVoiceRequest,
)
from src.voice_engine.pronunciation import normalize_for_tts
from src.voice_engine.service import (
    synthesize_narration_json,
    synthesize_plain_text,
    synthesize_slide_blueprint,
)

PKG_ROOT = Path(__file__).resolve().parents[1]


def test_pronunciation_and_mode_a_real_kokoro() -> None:
    spoken, applied = normalize_for_tts("Verify EQ-PRD-014 at 22±2°C.")
    assert "E Q" in spoken or "degrees Celsius" in spoken
    assert applied

    res = synthesize_plain_text(
        PlainTextVoiceRequest(
            text="Bleed compressed air lines to 0 bar.",
            voice_id="af_heart",
            include_mp3=False,
        ),
        Settings(tts_model_dir=str(PKG_ROOT / "models" / "tts" / "kokoro")),
    )
    assert res.combined_wav_bytes[:4] == b"RIFF"
    assert res.narration_manifest.total_duration_ms > 300


def test_mode_b_and_mode_c_sample_contracts() -> None:
    settings = Settings(tts_model_dir=str(PKG_ROOT / "models" / "tts" / "kokoro"))
    nar_json = json.loads(
        (PKG_ROOT / "samples" / "contracts" / "sample_narration_request.json").read_text(encoding="utf-8")
    )
    res_b = synthesize_narration_json(
        NarrationInputRequest.model_validate(nar_json),
        settings,
    )
    assert len(res_b.narration_manifest.segments) >= 1
    assert res_b.timing_manifest.total_duration_ms > 0

    bp_json = json.loads(
        (PKG_ROOT / "samples" / "contracts" / "sample_slide_blueprint_request.json").read_text(encoding="utf-8")
    )
    bp_req = BlueprintVoiceRequest.model_validate(bp_json)
    res_c = synthesize_slide_blueprint(
        BlueprintVoiceRequest(
            blueprint=bp_req.blueprint,
            granularity=bp_req.granularity,
            include_mp3=False,
        ),
        settings,
    )
    assert res_c.combined_wav_bytes[:4] == b"RIFF"
    assert len(res_c.timing_manifest.slide_timings) >= 1


def test_standalone_fastapi_routes() -> None:
    client = TestClient(voice_app)
    assert client.get("/health").status_code == 200
    assert client.get("/api/v1/voice/voices").status_code == 200
    resp = client.post(
        "/api/v1/voice/synthesize/text",
        json={"text": "Line clearance confirmed.", "voice_id": "af_heart", "include_mp3": False},
    )
    assert resp.status_code == 200
    job_id = resp.json()["job_id"]
    assert client.get(f"/api/v1/voice/jobs/{job_id}/timing-manifest").status_code == 200
    assert client.get(f"/api/v1/voice/jobs/{job_id}/bundle").status_code == 200
