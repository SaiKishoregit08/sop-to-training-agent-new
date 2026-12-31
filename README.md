# SOP-to-PPT Engine (Pharma & Life Sciences)

A GxP-compliant pipeline that converts approved Pharma & Life Sciences Standard Operating Procedure (SOP) PDFs of any length (10 to 180+ pages) into a validated, source-traceable **Intermediate JSON Package**, and deterministically compiles it into a slide-by-slide PowerPoint generation prompt (`POWERPOINT_TRAINING_PROMPT.md`) for an external PPT generation API.

---

## Phase 1 POC Scope

- **PPT Output:** Slide-by-slide PowerPoint prompt (`POWERPOINT_TRAINING_PROMPT.md`) and optional external PPT API payload.
- **Separate Assessment:** Optional learner quiz, answer key, blueprint, and validation artifacts generated from the same validated package. Assessment artifacts are draft-only and never included in PPT outputs.
- **Active Category:** `C05` / `T05` (Manufacturing and Laboratory)
  - Supports automatic classification across all eight subcategories, `T05-01` through `T05-08`.
- **Explicitly Out of Scope (Phase 1):** Video generation, LMS publishing, employee/role mapping, assessment release, and employee completion tracking. Assessment slides or questions inside the PPT remain prohibited.

---

## Core Pipeline Architecture

1. **Ingestion (`src/ingestion/`)** - PDF quality checks with PyMuPDF (`pdf_reader`) as the default extractor; Docling remains a selectable alternative. PyMuPDF extracts embedded images to `samples/output/visual_assets/<source_sha256>/` for downstream references.
2. **First Stage Engine (`src/first_stage/`)** — automatic `T05-01` through `T05-08` classification, category-template routing, and structured extraction into the 7-module Intermediate JSON Package (`M01`–`M07`) + `annexures[]`.
3. **Prompt Engine (`src/prompt_engine/`)** — Fail-closed eligibility gating, elastic pagination (max 5 requirements per slide with `Part X of N` continuation), and deterministic compilation using `templates/prompts/ppt_prompt_template.md`.
4. **Validation Gate (`src/validation/`)** — Audits every `req_id` internally, then verifies the clean external prompt preserves all requirement text, limits, exceptions, and source section/page citations without generated requirement/module IDs. It also enforces the No-Question Rule.
5. **External PPT API Adapter (`src/adapters/`)** — `httpx` client delivering the compiled prompt and metadata to the external PPT generation API.
6. **Separate Assessment Path (`src/assessment/`)** — Optional draft-only assessment generation from the validated Intermediate JSON Package. It does not invoke PDF parsing and remains separate from PPT generation.

---

## Tech Stack

- **Language:** Python 3.11+
- **API Framework:** FastAPI
- **Contracts & Validation:** Pydantic v2
- **PDF Parsing:** Docling (layout-aware extraction)
- **Structured Extraction:** Instructor / OpenAI-compatible structured output
- **HTTP Client:** `httpx`
- **Restricted Libraries:** `pandas` is strictly prohibited.

## React Training Workbench

Follow the [SOP Training Workbench User Guide](docs/SOP_TO_NARRATED_POWERPOINT_GUIDE.md) for the complete SOP upload, PowerPoint review, narration, audio download, and Slide Show workflow.

Open two terminals in the repository root. Start the backend in the first terminal.

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api.workbench:api_app --host 127.0.0.1 --port 8000
```

Start the frontend in the second terminal. Run `ci` the first time or after dependency changes.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev
```

Open [the workbench](http://127.0.0.1:5173/#voice). The frontend forwards API calls to port 8000.
If you choose a different backend port, set `WORKBENCH_API_PORT` in the frontend terminal before running `dev`.
Set `WORKBENCH_UI_PORT` to change the browser port. Install the Python project first if the virtual environment is missing.

To serve the built frontend and API together, use the combined entry point.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m uvicorn src.api.workbench:app --host 127.0.0.1 --port 8000
```

The combined workbench is available at [port 8000](http://127.0.0.1:8000).

- **Generate training** accepts an original SOP PDF or validated Intermediate JSON. Generate editable
  PowerPoint, full visual training, verified refinement, PowerPoint prompts, Colossyan prompts, or an
  external PowerPoint job. The source type determines which outputs apply. Open **Generation settings**
  for strict grounding, narration, reviewed visual regions, storyboard, and deck-saving options.
- **Assessments** accepts a validated package by upload, paste, or handoff from eligible training
  results. Download the draft learner quiz, answer key, practical checklist, blueprint, and evidence.
- **Review library** contains the existing sample decks, source crosswalks, side-by-side renders and
  blinded review packet. Open a downloaded review ZIP to inspect it again.

The existing approval and source validation gates control deck export. Refined decks carry
`REVIEW REQUIRED` and include the comparison previews, decisions, and source crosswalk. LibreOffice
renders previews. Optional desktop animation requires Microsoft PowerPoint and the Windows animation
dependency. AI modes and external submission use the server's existing provider configuration.

Run the browser checks with `npm --prefix frontend test` after building. They use synthetic or supplied
fixture data, local LibreOffice, and stubbed provider responses. On Windows, tests use installed
Microsoft Edge. Other platforms can install Playwright Chromium and use the same command. Set
`SOP_TEST_PYTHON` or `SOP_TEST_BROWSER` to select a different interpreter or browser channel.

### Pages, chapters and the Training package page

- **Pages and chapters (optional).** With an SOP PDF and the output "PowerPoint prompt", the Generate training page reads the SOP and suggests a split into chapters, one presentation for each, and lets you choose pages. Nothing extra is created until you choose it, and "Generate PowerPoint prompt" works as before. See [docs/phase7_hybrid/PROMPT_SCOPE.md](docs/phase7_hybrid/PROMPT_SCOPE.md).
- **Training package (seven-agent hybrid).** Off by default. Set `HYBRID_MODE=shadow` in `.env`, rebuild the frontend and restart the backend to get slide prompts, narration, audio and a draft assessment from one SOP, offline. See [docs/phase7_hybrid/README.md](docs/phase7_hybrid/README.md).

## Voice generation

Open **Voice generation** in the React workbench and choose a `.pptx` file. The workbench loads the
slide list, where you can write a script for each selected slide. For AI narration, choose **AI presenter
narration** and allow the configured model to receive the extracted slide evidence. The app checks the
draft for source accuracy and presenter quality. Drafts that need revision can be edited and validated.
Compare the scripts with the slide text, table rows, and speaker notes. Add a description for an unlabeled
instructional visual before rewriting its slide. Use **I reviewed the deck scripts for internal-review audio**
to confirm the displayed scripts in one step. Eligible drafts can be included in the audio with their
findings recorded in the internal-review report. Download the narrated PowerPoint for Slide Show.

You can also start with plain text, upload or paste Narration JSON or Slide Blueprint JSON, or click
**Use for voice generation** on an eligible training result. The
handoff builds a narrated slide plan from the validated Intermediate JSON, with requirement IDs,
limits, exceptions, and source citations. A Slide Blueprint can also supply the layout and reading
order from another presentation.

Preview and edit blueprint narration before synthesis. The workbench plays the combined track and
individual segments, supports segment regeneration, and downloads WAV, MP3 when ffmpeg is installed,
the slide blueprint, narration and timing manifests, or a ZIP containing all artifacts. Download the
bundle to keep it after restarting the server. The voice API is served on the same port under
[`/api/v1/voice/docs`](http://127.0.0.1:8000/api/v1/voice/docs).

For a fresh setup, install Kokoro in the existing virtual environment and place the two
[official Kokoro model files](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0)
in the bundled models directory. Run these commands from the repository root.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[voice]"
$kokoroDir = 'src/voice_generator/models/tts/kokoro'
New-Item -ItemType Directory -Path $kokoroDir -Force | Out-Null
$kokoroRelease = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0'
curl.exe -fL "$kokoroRelease/kokoro-v1.0.onnx" -o "$kokoroDir/kokoro-v1.0.onnx"
curl.exe -fL "$kokoroRelease/voices-v1.0.bin" -o "$kokoroDir/voices-v1.0.bin"
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m uvicorn src.api.workbench:app --host 127.0.0.1 --port 8000
```

Piper is available through `pip install -e ".[voice-piper]"`. To add its default English voice, run
`.\.venv\Scripts\python.exe -m piper_tts.download_voices --download-dir src/voice_generator/models/tts/piper en_US-joe-medium`.
Set `TTS_MODEL_DIR` in `.env` to use a custom model folder. Deterministic narration and speech synthesis
run locally. Selecting AI narration and allowing external calls uses the configured `LLM_API_KEY`,
`LLM_MODEL`, and `LLM_BASE_URL` when applicable.

The standalone voice API, example contracts, integration documentation, and tests are included in
[`src/voice_generator`](src/voice_generator).

## Direct PowerPoint API

In the React workbench, choose **Editable PowerPoint** and upload the SOP PDF. Use **Build
LibreOffice preview** to request a slide montage. Set `PPTX_RENDER_EXECUTABLE` to the path of
`soffice` to select a different LibreOffice install. If rendering is unavailable, the report calls
for manual visual review.

The direct PDF API is `POST /api/v1/sops/generate-pptx-from-pdf` with multipart `file` and optional
`visual_review` JSON. Original vector regions flagged for review can be corrected using the
[source visual review format](docs/ARCHITECTURE.md#source-visual-preservation). Upload the correction
under **Visual-region review (optional)**. For example, the [SOP-WH-082 review file](samples/output/SOP-WH-082_SOURCE_VISUALS.review.json)
supplies its original equipment-table bounds. OpenAPI clients can request previews with `?preview=true`.
For existing Intermediate JSON, `POST /api/v1/sops/generate-pptx-from-json` still returns a binary
PPTX by default. Use `?bundle=true` for the ZIP reports. JSON-only runs without a reviewed source
inventory require independent verification of original visuals.

When saved-file validation fails, the ZIP contains the reports so the cause can be reviewed.
A passing result still requires SME/QA release review. Direct uploads use private request directories.
Select **Save verified PowerPoint on server** or pass `save_actual=true` to publish a verified static deck.

`INGESTION_PROVIDER=pdf_reader` is the default and extracts embedded images with PyMuPDF.
`INGESTION_PROVIDER=docling` remains available as an alternative.
Install the project dependencies with `python -m pip install -e .`.

---

## Repository Layout

- [`AGENTS.md`](AGENTS.md) — Mandatory agent operating rules and GxP guardrails.
- [`docs/PROJECT_SCOPE.md`](docs/PROJECT_SCOPE.md) — Phase 1 scope, classification boundaries, and Definition of Done.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — 5-stage pipeline specification and elastic pagination rules.
- [`docs/T05_JSON_CONTRACTS.md`](docs/T05_JSON_CONTRACTS.md) — Intermediate JSON Package schema and T05 module mapping.
- [`docs/ASSESSMENT_INTEGRATION.md`](docs/ASSESSMENT_INTEGRATION.md) — Separate assessment API contract, eligibility gate, and output separation rules.
- [`templates/categories/`](templates/categories/) — Base JSON skeletons for all eight supported T05 subcategories.
- [`templates/prompts/ppt_prompt_template.md`](templates/prompts/ppt_prompt_template.md) — Deterministic PPT prompt compilation template.
- [`src/`](src/) — Pipeline modules (currently scaffolded as stubs pending Phase 1 implementation).
- [`tests/`](tests/) — Contract, pagination, and traceability gate test suites.
