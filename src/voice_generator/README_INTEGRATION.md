# SOP Voice Generator — Standalone Integration Package (`v1.0.0`)

Standalone package for narration, a pronunciation lexicon, local Kokoro ONNX and Piper synthesis, audio timing, and a FastAPI backend.

---

## Quick Start

```bash
cd sop_voice_generator
pip install -r requirements.txt
```

*(Optional for `.mp3` alongside `.wav`: ensure `ffmpeg` is on PATH. `.wav` works with zero external binaries.)*

### 1. Run Standalone Backend API (`:8001`)
```bash
# Windows PowerShell
$env:PYTHONPATH = $PWD
python -m uvicorn src.voice_engine.api:voice_app --host 127.0.0.1 --port 8001
```
*(Or double-click `start_voice_api.bat` on Windows.)*

Interactive API Docs: `http://127.0.0.1:8001/docs`

For browser-based narration and audio, open **Voice generation** in the [React workbench](../../README.md#voice-generation).

### 2. Direct Python Library Integration
Drop `src/voice_engine` and `src/core` onto your Python path (`pip install -e .`) and call:

```python
from src.core.config import Settings
from src.voice_engine import (
    PlainTextVoiceRequest,
    NarrationInputRequest,
    BlueprintVoiceRequest,
    synthesize_plain_text,
    synthesize_narration_json,
    synthesize_slide_blueprint,
)

result = synthesize_plain_text(
    PlainTextVoiceRequest(text="Bleed compressed air lines to 0 bar.", voice_id="af_heart"),
    Settings(),
)
print(result.timing_manifest.model_dump_json(indent=2))
```

## Main REST Endpoints
- `GET  /health`
- `GET  /api/v1/voice/voices`
- `POST /api/v1/voice/narration/generate`
- `POST /api/v1/voice/synthesize/text` (Mode A — Plain Text Demo)
- `POST /api/v1/voice/synthesize/narration` (Mode B — Structured Narration JSON)
- `POST /api/v1/voice/synthesize/blueprint` (Mode C — External Slide Blueprint JSON)
- `GET  /api/v1/voice/jobs/{job_id}/audio/{asset_id}?fmt=wav|mp3`
- `GET  /api/v1/voice/jobs/{job_id}/narration-manifest`
- `GET  /api/v1/voice/jobs/{job_id}/timing-manifest`
- `GET  /api/v1/voice/jobs/{job_id}/bundle` (ZIP with WAV/MP3 + manifests)

See `docs/VOICE_ENGINE_INTEGRATION_CONTRACT.md` and `samples/contracts/` for full schemas and ready-to-send payloads.

## Verify Package Standalone
```bash
pytest -v
```
