# SOP Training Workbench User Guide

This guide covers the complete workflow from an approved Standard Operating Procedure (SOP) PDF to an editable PowerPoint with slide-by-slide narration. It also covers the Workbench’s visual and refined decks, authoring prompts, draft assessments, review bundles, and other voice inputs.

## 1. End-to-end workflow

```mermaid
flowchart TD
    A[Upload SOP PDF] --> B[Extract and validate Intermediate JSON]
    J[Upload or paste existing Intermediate JSON] --> C[Choose a compatible output]
    B --> C
    C --> D[Build and review PowerPoint]
    C --> E[Generate an authoring prompt or submit an external PowerPoint job]
    C --> F[Generate a separate draft assessment from the validated package]
    D --> G[Download and upload the reviewed PPTX in Voice generation]
    E -->|Once a PPTX is available| G
    G --> H[Generate and review the deck scripts]
    H --> I[Confirm script review and generate audio]
    I --> K[Download and present the narrated PowerPoint]
```

### Quick start

1. In **Generate training**, select **SOP PDF**, upload the approved PDF, choose **Editable PowerPoint**, and click **Generate PowerPoint**.
2. Check **Validation findings**, source verification, and slide previews. Download the `.pptx` and **Download review ZIP** to retain the review evidence.
3. Open **Voice generation → Upload PowerPoint → Choose PowerPoint** and select the reviewed `.pptx`.
4. Choose **Source readback (offline)** or **AI presenter narration**, then click **Generate Narration**. Compare the scripts and findings with their slides, including any limits, conditions, and exceptions.
5. Tick **I reviewed the deck scripts for internal-review audio**, choose an available voice, and click **Generate audio**.
6. Choose **Download narrated PowerPoint** for forward autoplay with a manual replay control. Choose **Download PowerPoint with Back controls** to restart narration when you use the on-slide **Back** button.
7. In desktop PowerPoint, start **Slide Show → From Beginning**. Verify one forward step, one backward replay, and a silent slide if the deck contains one.

## 2. Open and configure the Workbench

Open the [local Workbench](http://127.0.0.1:5173/#generate) when the development frontend is running. The four navigation items are **Generate training**, **Voice generation**, **Assessments**, and **Review library**. Some installations serve both the UI and the API from [port 8000](http://127.0.0.1:8000/).

For a first run on Windows, use Python 3.11 or later and Node.js with npm. From the repository root, create the virtual environment and start the backend in one PowerShell terminal.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m uvicorn src.api.workbench:api_app --host 127.0.0.1 --port 8000
```

In a second terminal at the repository root, install the frontend dependencies and start the UI. For an existing installation, run the server commands with the installed dependencies.

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev
```

| Capability | What the installation needs |
| --- | --- |
| SOP PDF classification and structured extraction | A configured model provider for the PDF workflow. Keep provider credentials on the server. |
| AI presenter narration, AI assessments, storyboard, layout ranking, or AI Colossyan narration | A configured provider for the selected option. PowerPoint AI narration also asks for consent to send extracted slide content. |
| Local speech synthesis | A speech provider and its local model files. Kokoro ONNX and Piper TTS are supported. |
| MP3 copies | `ffmpeg` available to the backend. WAV is the standard output. |
| Rendered previews and full-SOP refinement | LibreOffice for rendering. Full-SOP refinement requires it. |
| PowerPoint Slide Show playback | Windows desktop PowerPoint is the tested environment for the narrated deck and its Back controls. |
| Optional native animation or Windows replay launcher | Windows desktop PowerPoint and the project’s `animation` dependency, which includes `pywin32`. |
| External PowerPoint submission | The external provider URL and credentials configured on the server. |

Use the [installation and voice model instructions](../README.md#voice-generation) for Kokoro and Piper setup. For PDF ingestion, `pdf_reader` uses PyMuPDF by default and `docling` is an alternative. Credentials belong in server configuration such as `.env`. Use `.env.example` for the available project settings. The PDF extraction model and AI narration options are separate from the speech provider and voice. Source readback needs neither external AI consent nor an external narration call during the PowerPoint voice stage. [Workbench setup](../README.md#react-training-workbench)

Server configuration uses `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, and the optional `LLM_BASE_URL` for structured extraction and supported AI options. AI presenter narration also honors `OPENAI_MODEL` for the OpenAI provider. Set `TTS_MODEL_DIR` for a custom local voice-model directory, `PPTX_RENDER_EXECUTABLE` for a custom LibreOffice executable, and `PPT_API_URL` and `PPT_API_KEY` for external PowerPoint submission. [Engine settings](../src/core/config.py) · [Voice settings](../src/voice_generator/src/core/config.py)

## 3. Generate training from an SOP

### Select the source

- **SOP PDF** is the original controlled document. Use a readable PDF with the intended revision and approval metadata. All six training output choices are available for PDF input.
- **Intermediate JSON** accepts an existing validated package as a file or pasted JSON. It supports **Editable PowerPoint**, **PowerPoint prompt**, and **Colossyan prompt**. The package provides the document and requirement records. Original PDF visual and source evidence needs its own review when the run uses JSON alone.

The engine routes Manufacturing and Laboratory SOPs to one of eight supported categories. Open the supported-category list for scope boundaries, particularly when a document covers several operations. [Project scope and classification](PROJECT_SCOPE.md#4-active-subcategory-classification-boundaries-c05--t05)

| Code | Category |
| --- | --- |
| `T05-01` | Equipment Operation |
| `T05-02` | Equipment Cleaning and Disinfection |
| `T05-03` | Laboratory Testing and Analysis |
| `T05-04` | Sample Collection and Handling |
| `T05-05` | Manufacturing and Production Operations |
| `T05-06` | Production and Laboratory Area Cleaning |
| `T05-07` | Equipment Routine Maintenance |
| `T05-08` | Material and Product Handling |

### Choose an output

| Workbench output | Input | What it produces |
| --- | --- | --- |
| **Editable PowerPoint** | PDF or Intermediate JSON | A local editable `.pptx` with source citations and a review bundle. From PDF, use this for the standard path to narrated PowerPoint. |
| **Visual training deck** | PDF | A source-verified visual deck and review evidence, with original forms and available slide previews. |
| **Refined training deck** | PDF | A deck with verified layout refinements, before-and-after comparisons, and a source-to-slide crosswalk. |
| **PowerPoint prompt** | PDF or Intermediate JSON | A `POWERPOINT_TRAINING_PROMPT.md` authoring brief, slide plan, and Intermediate JSON. Submit the prompt to your PowerPoint authoring tool, then review its resulting `.pptx` before narration. |
| **Colossyan prompt** | PDF or Intermediate JSON | A `COLOSSYAN_VIDEO_PROMPT.md` brief with scene-by-scene narration, visual cues, source citations, and a scene plan. Import or paste it into the authoring tool when you need a video workflow. The Workbench exports the brief and scene plan. |
| **External PowerPoint service** | PDF | A submission to the configured external PowerPoint provider. Review the returned job details and open the provider download when available. |

### Use Generation settings

- **Strict source verification** is enabled by default for PDF. Visual training, refinement, and saved verified PowerPoint runs require it. If a run stops on a citation, verify the relevant SOP section and page and review the diagnostic report before retrying.
- **Training detail** offers **Concise**, **Balanced** and **Comprehensive** for editable PowerPoint. Concise consolidates eligible supporting material. Comprehensive retains more source wording in teaching layouts. Required steps, limits, exceptions, and source traceability remain subject to the same checks.
- **Build LibreOffice preview** requests a local render for editable PowerPoint. Enable it when you want rendered slide previews as part of the review.
- **Visual-region review (optional)** accepts a review JSON for PDF deck workflows. Supply corrected regions where the source figure or form needs review. [Visual preservation and review format](ARCHITECTURE.md#source-visual-preservation)
- **Use AI storyboard** is optional for editable and visual PDF decks. **Use AI layout ranking** is optional for refined decks. These options send the relevant content or layout candidates to the configured provider. Source verification still governs eligible content and refinements.
- For **Refined training deck**, keep automatic classification unless the SOP category has already been verified. An optional previous verified `.pptx` must be supplied together with its exact 64-character SHA-256 digest. [Refinement workflow](PHASE_10G_GENERIC_REFINEMENT_REPORT.md#reusable-workflow)
- **Save verified PowerPoint on server** publishes the validated editable deck under `samples/output/actual_ppt/<SOP_ID>/ACTUAL_PPT.pptx` and saves per-run reports. You can request **Create animated PowerPoint copy** on this path. A blocked run leaves the currently published verified deck in place. [Saved PowerPoint and animation workflow](PHASE_9_PRODUCTION_PPTX.md#publication-and-download)
- Prompt and external job workflows can **Save prompt and JSON on server**. For Colossyan, choose **Deterministic** or **Configured AI model** and set **Characters per scene**. The Workbench default is 950.

## 4. Review the training deck and its evidence

1. Check **PowerPoint checks**, **Source verification**, and, when requested, **LibreOffice** status in the result. **Checks passed** describes the automated checks. A source approval and an automated pass still require review of the generated training material by a subject-matter expert (SME) or Quality Assurance (QA).
2. Open **Validation findings** and **Evidence, reports, and files**. A withheld result can still provide review reports. Identify any unavailable visuals, unsupported claims, missing source clauses, wrong slide order, or unreadable forms before release.
3. Use **Rendered previews** to inspect slides, contact sheets, or before-and-after comparisons when those files are available. Open the `.pptx` in PowerPoint as part of the playback and layout review.
4. Download the `.pptx` and **Download review ZIP**. Depending on the workflow, the bundle can include validation, grounding and traceability reports, `SOURCE_INVENTORY.json`, original visuals, a training slide plan, rendered images, and refinement comparisons.
5. Use **Review library → Open a review ZIP** to inspect a saved bundle later. The library also exposes configured review samples and comparison artifacts.

Use the review ZIP to retain the source and validation trail, and the `.pptx` for slide narration. The rendered preview is a review aid. Speaker notes and editable slide content are read from the `.pptx` upload. [Review and validation architecture](ARCHITECTURE.md#parallel-direct-powerpoint-export-srcppt_builder)

## 5. Generate PowerPoint narration and audio

### Upload the deck and choose how to write the scripts

1. Open **Voice generation → Upload PowerPoint → Choose PowerPoint**. Select a standard `.pptx` of up to 50 MB. The Workbench reads the slides in deck order and reports the slide count. Use **Replace PowerPoint** to switch to a revised file.
2. Optionally attach **Approved Intermediate JSON (optional)** for the corresponding SOP. The engine links matching source evidence when it can establish the relationship. This strengthens traceability and still produces internal-review narration.
3. Under **Narration settings**, choose **Source readback (offline)** for local source-based wording or **AI presenter narration** for a presenter-style draft checked against the available evidence. For AI, enable **Allow sending slide content to the configured AI model**. Click **Generate Narration** to process the deck.
4. Choose **Explanation depth** to control delivery detail. **Target seconds per slide** is optional and serves as a target. A slide can exceed it to preserve required content. **Audio segments** can be **One track per slide** or **Separate presenter sections**. The PowerPoint exporter combines section audio in its original order for the corresponding slide.

### Review the scripts and confirm once for the deck

| Status | What to do |
| --- | --- |
| **Ready** | Review the displayed script, including exact quantities, exclusions, and conditional actions. Use **Spoken text preview** to check pronunciations and the delivery of numbers or abbreviations. |
| **Needs attention** or **Failed** with a displayed draft available for review | Read the findings. Correct the script or source when necessary, or explicitly accept the displayed wording for internal-review audio using the deck checkbox. Those findings stay in the report. |
| **Needs attention**, **Failed**, or **Pending** with no reviewable script | Regenerate the slide, add needed evidence, or use **Use source readback for slide X** when appropriate. The slide stays silent if it has no script available for the audio run. |
| **Skipped** | Blank or metadata-only slides may be skipped. They remain in the deck and stay silent. |

Expand a slide to review **Diagnostics**, evidence, source links, and script text. If a visual carries instructional meaning, enter its description and regenerate that slide. To revise wording, use **Edit slide X script → Validate slide X edits**, or restore the saved script. **Retry Unfinished Slides** retries unresolved slides while keeping completed scripts. You can also download the full script list, or completed scripts during a partial run, when the corresponding export is available.

When the scripts are suitable for internal review, tick **I reviewed the deck scripts for internal-review audio**. One confirmation covers the available generated scripts, including eligible displayed drafts with findings, even when zero slides are marked **Ready**. Unsaved edits require validation. The engine checks that the script submitted for audio is the displayed version bound to the source deck, slide, and relevant visual description. Content blocked by the No-Question Rule remains outside narration. [PowerPoint narration implementation](PPTX_NARRATION_IMPLEMENTATION_REPORT.md)

### Synthesize and review the audio

1. Under **Voice settings**, choose **Kokoro ONNX** or **Piper TTS** and an installed voice. Set **Speaking speed** between `0.5` and `2.0`. Enable **Include MP3** if `ffmpeg` is available and you need MP3 copies.
2. Click **Generate audio**. The Workbench shows queued or generating status until the configured speech provider finishes. A longer deck can take several minutes.
3. Open **Generated narration** to play the combined track. Expand **Segments and timing** to play individual clips and use the available **Regenerate slide audio** or segment controls. Compare audio with the visible slide and address the report’s findings before any approved use.
4. Save **Download voice bundle** for the blueprint, narration and timing manifests, and generated audio assets. The Workbench also offers the blueprint and manifests separately. This preserves the evidence after the in-memory job expires or the backend restarts.

## 6. Download and present the narrated PowerPoint

| Download or control | How to use it |
| --- | --- |
| **Download narrated PowerPoint** | Open the `.pptx` and start Slide Show. Each narrated slide autoplays as you advance. After using PowerPoint’s built-in Previous command, click the speaker icon to replay that slide. |
| **Download PowerPoint with Back controls** | Open this `.pptx` in desktop PowerPoint and start Slide Show with **Use Timings** enabled. Click the on-slide **Back** button to return to the previous slide and automatically start its narration, if it has audio. Normal forward navigation still advances through the visible slides. |
| Built-in **Left Arrow** or **Previous** | PowerPoint restores the previous slide’s completed animation timeline. Use the speaker icon or the on-slide **Back** control when you want narration to replay. |

The Back-controls export keeps the visible deck in order and includes hidden navigation slides. Those slides may appear in PowerPoint’s editing pane. The on-slide button uses native PowerPoint links and slide timings. It works within the `.pptx` during Slide Show. The optional [Windows replay launcher](../src/voice_generator/present_narrated_powerpoint.cmd) is a separate desktop option for automatic replay when using the standard Previous control.

Both Workbench buttons prepare the export from the matching source deck and completed audio job, then hand the file to the browser’s native download manager. The prepared file link is temporary. Check the browser’s downloads if the Workbench reports that the download started. Open the saved file to verify forward autoplay and backward replay with the presentation control described above.

## 7. Other voice and review workflows

| Workflow | How to start and what to expect |
| --- | --- |
| **Use for voice generation** | On a training result that offers this button, open its validated package in the **Slide Blueprint JSON** voice workflow. This generates audio from the blueprint and its reading order. Upload the actual `.pptx` separately when you want a narrated PowerPoint file. |
| **Slide Blueprint JSON** | Upload or paste a blueprint, or load a sample. Choose one segment per element or per slide, preview narration, and validate edits. Slide-level synthesis requires review of the eligible slide scripts. |
| **Narration JSON** | Upload or paste prepared narration segments, or load a sample, then synthesize the supplied text with the selected provider and voice. |
| **Plain text demo** | Enter text to check the voice, pacing, and audio downloads. This creates demonstration audio. |
| **Assessments** | Select **Use for assessment** on an eligible training result or supply the approved Intermediate JSON. Choose **Offline demo** or **Configured AI model**, select automatic or custom question count, and click **Generate draft assessment**. Download the quiz, answer key, practical checklist, blueprint, validation report, authoring prompt, or complete quiz package. SME or QA reviews the assessment separately from the slide and narration outputs. |

The **No-Question Rule** governs PPT prompts, training slides, Colossyan prompts, and SOP narration. The separate draft assessment workflow is the place for quizzes, knowledge checks, and practical checklists. [Assessment contract](ASSESSMENT_INTEGRATION.md) · [Voice input contracts](../src/voice_generator/docs/VOICE_ENGINE_INTEGRATION_CONTRACT.md)

## 8. Troubleshoot common problems

| Symptom | What to check |
| --- | --- |
| Upload fails or the SOP is outside the supported categories | Start with the original readable PDF and confirm approval metadata and the primary controlled procedure. For a Word document, export the approved version to PDF first. |
| `UNGROUNDED_CITATION`, **PowerPoint withheld**, or strict verification stops generation | Open the grounding or validation report. Check the cited section and page in the source, confirm the requirement wording, and correct the source input or extraction issue before retrying. |
| The review checkbox stays disabled | Wait for script generation to finish and check that at least one script is available for review. A **Needs attention** badge alone can still allow internal-review audio when a reviewable draft is available. Validate unsaved edits or restore the saved script. |
| The checkbox works but **Generate audio** is disabled | Check **Voice settings** for an available voice and read the message beneath **Generate audio**. Select a speech provider with installed models. |
| The audio is silent on a slide | Check whether the slide was skipped or no reviewable script was included. Check **Segments and timing** and the validation report for the slide number. |
| A previous slide is silent during the show | In the Back-controls export, use the on-slide **Back** button and leave **Use Timings** enabled. In the standard export, use the speaker icon to replay the clip after returning. |
| The PowerPoint download fails | Check the browser’s downloads panel and try the same download button from the current audio result. A prepared link can expire. If the UI reports an older backend, export any existing work you can save before restarting. If your current job is still shown, **Copy link address** on **Download voice bundle** gives support the local job link needed to find it. |
| The audio job or script review expired after restarting | Job results and review receipts are tied to the running backend. Use saved exports when available, or reopen the original deck, regenerate and review the scripts, and generate audio again. |

## 9. Technical reference for maintainers

The PDF ingestion and First Stage layers own parsing, classification and extraction. The Intermediate JSON package carries document identity, approval state, source citations, the seven `T05` modules, indexed annexures, and visual references. The prompt and deck workflows consume validated data. The builder preserves approved operational content and the validation gates check output traceability, content, and source evidence. The PowerPoint voice workflow separately reads the uploaded deck, validates or records the user’s review of the displayed scripts, synthesizes local audio, and packages media into an editable copy. [Architecture](ARCHITECTURE.md) · [T05 JSON contract](T05_JSON_CONTRACTS.md)

| Area | Main routes |
| --- | --- |
| Training deck and prompts | `POST /api/v1/sops/generate-pptx-from-pdf`, `POST /api/v1/sops/generate-pptx-from-json`, `POST /api/v1/sops/generate-prompt`, `POST /api/v1/sops/compile-from-json` |
| Visual and refined training | `POST /api/v1/sops/generate-pptx-from-pdf?presentation_mode=visual_training`, `POST /workbench/refine` |
| Colossyan and external PPT service | `POST /api/v1/sops/generate-video-prompt`, `POST /api/v1/sops/compile-video-from-json`, `POST /api/v1/sops/generate-ppt` |
| Blueprint handoff, assessment, and review library | `POST /api/v1/sops/voice-blueprint`, `POST /api/v1/assessments/generate`, `GET /workbench/library` |
| Uploaded deck narration | Under `/api/v1/voice`, `POST /presentations/outline`, `POST /presentations/preview-stream`, and `POST /presentations/slide` |
| Synthesis and audio | Under `/api/v1/voice`, `POST /presentations/synthesize?async_job=true`, `GET /jobs/{job_id}`, `GET /jobs/{job_id}/audio/{asset_id}`, and `GET /jobs/{job_id}/bundle` |
| Native PowerPoint download | Under `/api/v1/voice`, `POST /jobs/{job_id}/narrated-powerpoint?prepare=true` prepares an attachment from the matching source upload. Pass `back_controls=true` for the optional Back controls. `GET /jobs/{job_id}/narrated-powerpoint/{download_id}` serves the prepared file and supports byte-range requests. |

For a local walkthrough, start with either of the sample PDFs and keep the review ZIP, approved script copy, voice bundle, and narrated `.pptx` together. Compare the last narrated slide with the original source before closing the review. [Sample SOP PDFs](../samples/input_sops/) · [Local voice API documentation](http://127.0.0.1:8000/api/v1/voice/docs)
