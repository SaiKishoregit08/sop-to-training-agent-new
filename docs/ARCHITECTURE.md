# ARCHITECTURE.md — SOP-to-PPT Engine

## 1. Architectural Principles

1. **Single Parsing Boundary:** Raw PDFs enter ONLY through `src/ingestion/` and `src/first_stage/`. Once validated into the Intermediate JSON Package, raw PDFs and Docling structures are never accessed downstream.
2. **Validated Downstream Branches:** PDF parsing and structured extraction remain in `src/ingestion/` and `src/first_stage/`. PPT/video compilation and validation are deterministic. An optional constrained video narration call may consume only the validated `IntermediateJSONPackage` and shared `SlidePlan`, never raw PDFs or extracted raw text.
3. **Fail-Closed GxP Posture:** Any missing approval status, schema violation, traceability gap, or prohibited question pattern halts output generation before calling the external PPT API.
4. **Zero-`pandas` Stack:** Python 3.11+, FastAPI, Pydantic v2, Docling, Instructor/OpenAI-compatible structured extraction, and `httpx`.

---

## 2. Five-Stage Pipeline Overview

```
[SOP PDF (10–180+ pages)]
        │
        ▼
┌───────────────────────────────────────────────────────────┐
│ Stage 1: Ingestion (src/ingestion/)                       │
│  - quality_check.py: PDF readability, page count, integrity│
│  - parser.py: configured Docling/PyMuPDF parsing         │
│    (sections, tables, page numbers, extracted images)    │
└───────────────────────────────────────────────────────────┘
        │  Parsed Layout Document + Visual Asset Manifest
        ▼
┌───────────────────────────────────────────────────────────┐
│ Stage 2: First Stage Engine (src/first_stage/)            │
│  - classifier.py: Classify C05/T05 -> T05-01 through -08  │
│  - mapper.py: Instructor structured extraction into fixed │
│    7-module T05 JSON + annexures[] + source citations     │
└───────────────────────────────────────────────────────────┘
        │  Validated Intermediate JSON Package (Pydantic v2)
        ▼  ══════════════ SINGLE PARSING BOUNDARY ══════════════
┌───────────────────────────────────────────────────────────┐
│ Stage 3: Prompt Engine (src/prompt_engine/)               │
│  - eligibility.py: Approval & fail-closed gating          │
│  - paginator.py: Elastic slide splitting (<= 5 reqs/slide)│
│  - compiler.py: Render POWERPOINT_TRAINING_PROMPT.md      │
│  - video_narrator.py: Optional constrained narration from │
│    validated package + the shared SlidePlan               │
│  - video_compiler.py: Render COLOSSYAN_VIDEO_PROMPT.md    │
└───────────────────────────────────────────────────────────┘
        │  Compiled POWERPOINT_TRAINING_PROMPT.md + Slide Plan
        ▼
┌───────────────────────────────────────────────────────────┐
│ Stage 4: Validation Gate (src/validation/)                │
│  - traceability_gate.py: Verify PPT and video output      │
│    completeness, citations, watermark & No-Question Rule  │
└───────────────────────────────────────────────────────────┘
        │  Approved Prompt Payload
        ▼
┌───────────────────────────────────────────────────────────┐
│ Stage 5: External PPT API Adapter (src/adapters/)         │
│  - ppt_api_client.py: Async httpx client to external PPT  │
│    generation service                                     │
└───────────────────────────────────────────────────────────┘
```

---

## 3. Stage Responsibilities & Data Boundaries

### Stage 1 — Ingestion (`src/ingestion/`)
- **`quality_check.py`**: Verifies file format, non-empty text/renderable pages, page count bounds, and structural integrity before invoking heavy parsing, and computes `source_sha256` for auditability. Rejects corrupted or unreadable PDFs early.
- **`parser.py`**: Uses **PyMuPDF** (`pdf_reader`) by default, with **Docling** available as a selectable alternative, to extract a page-aware representation preserving:
  - Hierarchical section numbers and headings
  - Exact 1-based PDF page numbers for every block and table
  - Structured tables (converted directly to Python dicts/lists — never `pandas`)
  - Extracted diagrams/figures registered in `visual_asset_manifest[]`
- **PyMuPDF image output**: The `pdf_reader` provider saves embedded images under `samples/output/visual_assets/<source_sha256>/` and stores their file paths in `visual_asset_manifest[]`. Image-only pages emit a warning because this provider does not OCR image pixels.

### Stage 2 — First Stage Engine (`src/first_stage/`)
- **`classifier.py`**: Determines whether the parsed SOP falls under one of the eight enabled `C05`/`T05` subcategories (`T05-01` through `T05-08`) and emits a confidence score, matched topics, and rationale. It uses document evidence and fails closed for non-T05, ambiguous, or low-confidence documents.
- **`mapper.py`**: Uses **Instructor** (OpenAI-compatible structured outputs) to map every operational requirement, parameter, control, and blank form into the fixed 7-module `T05` Intermediate JSON Package (`M01`–`M07`) plus `annexures[]`.
  - The classifier's subcategory code selects its matching category JSON template. Each template retains the same seven module IDs/keys and supplies category-specific module titles and context.
  - Long SOPs (100–180+ pages) are processed section-by-section and merged deterministically into the unlimited `requirements[]` arrays with `group_label` sub-grouping so no content is truncated by LLM context limits.

### Stage 3 — Prompt Engine (`src/prompt_engine/`)
*Strict Boundary: Accepts ONLY a validated `IntermediateJSONPackage` Pydantic model.*

- **`eligibility.py`**:
  - Checks `review_status.approval_status` and `eligibility` flags on modules/requirements.
  - **Fail-Closed Default:** If `approval_status` is missing, draft, expired, or superseded, raises an eligibility block error unless `ALLOW_UNAPPROVED_DRAFT_REVIEW=true` is explicitly configured.
  - When explicit draft override is active, forces the banner `NOT APPROVED / INTERNAL REVIEW` onto the metadata slide and every content slide header.
- **`paginator.py`**:
  - Implements deterministic **Elastic Slide Splitting** (detailed in Section 4).
- **`compiler.py`**:
  - Builds an internal traceability rendering containing each `req_id`, source citation, limit, and exception for the Stage 4 audit.
  - Builds the external `POWERPOINT_TRAINING_PROMPT.md` without generated requirement/module IDs, source hashes, or empty watermark labels. It retains all requirement text, limits, exceptions, visual references, and source section/page citations.
- **Parallel Colossyan Video Prompt branch**:
  - Reuses the same eligibility decision and `SlidePlan` as the PPT branch; it does not reclassify, re-extract, or repaginate SOP content.
  - `video_narrator.py` offers deterministic narration or optional constrained structured LLM narration, using only the validated `IntermediateJSONPackage` and shared `SlidePlan`.
  - `video_compiler.py` deterministically renders `COLOSSYAN_VIDEO_PROMPT.md`, carrying exact limits, exceptions, visual cues, and section/page citations while excluding internal IDs.

### Stage 4 — Validation Gate (`src/validation/`)
- Source grounding independently checks the parsed SOP against eligible Intermediate JSON requirements. Local section and page coverage, quantitative expressions, and high-confidence source obligations are checked separately from saved-deck fidelity. PASS means the required automated checks passed. REVIEW REQUIRED identifies unresolved source evidence. FAIL blocks training output for confirmed missing or altered content and retains diagnostics in the direct export bundle.
- **`traceability_gate.py`**: Runs deterministic audits before any external API call:
  1. **Internal Completeness and Traceability:** Every eligible `req_id` and exact source citation appears in the audit rendering.
  2. **External Prompt Content:** Every requirement statement, limit, exception, annexure reference, and source section/page citation remains in the clean external prompt; generated requirement and module IDs are absent.
  3. **Numeric Limit Integrity:** Quantitative limits/tolerances present in `verbatim_limits` appear unaltered in both renderings.
  4. **No-Question Rule Check:** Scans compiled slides for prohibited quiz, poll, knowledge check, or assessment constructs and fails closed if detected.
  5. **Approval Banner Check:** Confirms `NOT APPROVED / INTERNAL REVIEW` watermark is present if and only if running in explicit draft-review mode.
  6. **Video Prompt Gate:** `enforce_video_prompt_gate()` checks scene count/order, complete limits and exceptions, source citation coverage, internal-ID exclusion, the no-question rule, watermark agreement, unresolved placeholders, and narration character budget. It raises a fail-closed gate error on any violation.

### Stage 5 — External PPT API Adapter (`src/adapters/`)
- **`ppt_api_client.py`**: Asynchronous `httpx` client responsible for authenticating, submitting the validated clean external prompt (and optional visual asset references), handling retries/timeouts, and returning job/artifact status to the FastAPI layer (`src/api/main.py`).

### Parallel Direct PowerPoint Export (`src/ppt_builder/`)

- `POST /api/v1/sops/generate-pptx-from-json` accepts the existing `IntermediateJSONPackage` as the JSON body and returns an editable `.pptx` attachment. The existing PDF-to-external-PPT route continues separately.
- The direct builder runs the same eligibility gate and `build_slide_plan()`. It renders the package and plan using local `python-pptx`. Raw PDF data, prompt compilation, and external PPT services are outside this path. The optional instructional designer runs before the deterministic renderer and uses the existing structured-output provider only when requested.
- The direct export groups eligible requirements into instructional sections using source headings, table structure, and module ownership. It keeps separate roles, procedures, safety, controls, records, and supporting definitions. Identical evidence at the same citation can share a visible row while every requirement ID retains its own audit entry. The prompt and video use their existing shared slide plan. Source SOP approval and generated deck review status are shown separately.
- Editable technical tables retain their criteria, conditional values, responses, and citations in the same row. The direct paginator places whole requirements before adding a continuation. An oversized indivisible block fails with a layout diagnostic. Supported long prose continues only at sentence boundaries.
- Visible citations and requirement IDs in speaker notes support audit. The same No-Question Rule gates the deck content, and the existing internal-review watermark is visible on every slide when draft override is enabled.
- Referenced local images within the server's visual asset directory can be embedded on separate reference slides. Missing or unusable references are listed in the deck, and the HTTP response reports their count in `X-PPTX-Visual-Warning-Count`. An empty visual manifest is identified on the title slide. This stage does not infer figures from the SOP.
- The professional renderer selects editorial, two-column, procedure, linear flowchart, technical table, safety, document control, or source layouts from the existing plan. It paginates by estimated rendered text height and keeps native controls editable. Explanatory flowcharts use ordered requirements and do not introduce decision branches. Separately, editable condition/response tables display explicit source controls. A failure response moves next to its prerequisite operation only when there is a unique source-text match to both that operation and a later dependent step.
- During direct PDF export, ingestion can copy explicit activity and acceptance cells from a uniquely indexed annexure. These request-local records carry the form, page, table, and row. Composition displays them as separate checklist evidence where the procedure matches, and keeps unresolved or compound criteria with the original form for review. This does not change the Intermediate JSON contract or add PDF access to the builder. An original form stays intact when an editable teaching excerpt is shown beside it.
- The layout report checks editable text and table cell mapping, estimated wrapping, minimum font size, margins, shape overlap and slide bounds, and image proportions. The source visual report continues to validate original assets separately. Font fit and legibility of source artwork still require rendered or manual review.
- `POST /api/v1/sops/generate-pptx-from-pdf` runs the same ingestion, classification, mapping and source-grounding stages for an uploaded SOP. PyMuPDF collects original visuals during that request's page pass. The configured Docling provider can use the existing PyMuPDF visual collector for artwork. The direct builder reopens the saved PPTX bytes and audits requirement content, ordered flow shapes, editable cell mapping, citations, visible draft marks, and original visual checksums against the plan.
- The PDF route returns an in-memory ZIP containing the validation and traceability reports. A confirmed grounding failure withholds the PPTX. In strict mode, unresolved source findings also withhold the PPTX and retain their REVIEW REQUIRED status. The JSON route retains its binary response by default and offers the same bundle with `?bundle=true`. JSON-only bundles report REVIEW REQUIRED because the source has not been checked. An optional local LibreOffice renderer compares output text and provides previews. SME/QA approval remains a separate release step.
- The saved PDF workflow uses `POST /api/v1/sops/generate-pptx-from-pdf?save_actual=true`. The First Stage builds its requirement inventory from page-bounded source clauses and native table rows. The structured provider classifies the SOP and can propose a storyboard after source clearance. The source gate checks clause coverage, step order, qualifiers, exact evidence, and unreadable pages before the builder receives requirements. The server saves the validated deck under `samples/output/actual_ppt/<SOP_ID>/ACTUAL_PPT.pptx`. Each attempt has its own reports under `runs/<run_id>/`. See [Phase 9 production PowerPoint](PHASE_9_PRODUCTION_PPTX.md) for the publication and download contract.
- Direct PDF uploads, extracted art, and renderer files live in per-request temporary directories and are removed before the response is sent. The workbench downloads the resulting review bundle from the PDF response.

#### Phase 8 instructional design

- The versioned [TrainingSlidePlan sidecar](T05_JSON_CONTRACTS.md#6-employee-training-slide-plan-sidecar) is a direct-PPTX input derived from eligible Intermediate JSON. The selector marks operational content essential by default. Only bounded nonbinding purpose/background language can use whole-sentence excerpts. Exact glossary and bibliography records are supporting material when their content has no operational controls or measured limits.
- An opt-in structured designer receives bounded validated topics. It can choose supplied titles and learning objectives, suggest compatible layouts, and propose cited wording. The gate independently verifies complete ordered actions, exact constraints, and source-grounded background. Phase 8.1 also accepts shorter procedure wording derived from explicitly approved mechanical rewrites. Rejected topics use verified deterministic content. The report records provider invocations, validated proposals, applied changes and fallback without publishing provider request or response bodies. The designer has no authority over eligibility, sequence, quantitative criteria, sources, original visuals, or release.
- The PPT renderer groups verified content using the existing lesson sequence and capacity limits. Concise mode integrates orientation into related content, Balanced mode prioritizes useful orientation without placeholder recap slides, and Comprehensive mode retains fuller background. Soft word targets discourage packing multiple intact rows into a dense slide while physical pagination stays elastic. The saved-file verifier checks each visible planned point and citation, checks critical placement in main training, and independently verifies that the original assets and authoritative requirement records remain available.
- Direct PDF training verifies extracted claims before requesting a storyboard or rendering a deck. It looks for a complete clause, bounded paragraph, or cohesive table row on the cited page and section. It checks attached limits and exceptions against that evidence. Confirmed unsupported document references or contradictory quantities and prohibitions fail the gate. Unproved paraphrases require review. Both outcomes retain diagnostic downloads and withhold the deck. Original PDF access stays at ingestion. JSON-only export keeps its existing source-unchecked review status.
- Source evidence preserves whole numbered instructions, split exceptions, and explicit scope exclusions. Page-local proof handles wrap punctuation and nested quantity excerpts while retaining the complete source qualifiers. Category metadata routes extraction but supplies no procedural text. Operational tables remain native source rows.
- A failure response with an explicit arrival checkpoint can follow a uniquely matched transport step when both the destination and a second source cue agree. Long response cells may break at existing action boundaries with their wording and punctuation retained.
- Training sidecar 1.2 adds typed teaching sections. The designer can select independently verified explanatory phrases and action wording. The renderer uses their existing procedure, condition-response, role, visual, and form layouts. The source and the actual learner-facing wording remain available in traceability.

### Phase 6 Desktop Animation

- Static generation uses editable layouts with section headings on the first content slide of each module, procedure rails, responsibility matrices, and technical controls. Authoritative source visuals remain separate and retain their original bytes and citations.
- An opt-in Windows desktop command uses PowerPoint COM to animate named editable elements in a copy of the static file. It reads a SHA-256-bound validation report, checks native effect order, and reopens the saved deck to compare editable content, citations, slide geometry, images, and speaker notes. Source findings and SME/QA review obligations carry forward from the static export.
- See [the desktop workflow and playback checks](PHASE_6_POWERPOINT.md).

### Source Visual Preservation

- The opt-in PyMuPDF ingestion pass saves embedded raster bytes and renders original tables, form areas, and reviewed visual regions at 300 DPI. Vector candidates with uncertain boundaries require review. The direct builder never opens the source PDF.
- A versioned visual inventory is bound to the Intermediate JSON package by SOP ID and source PDF SHA-256. It keeps extraction method, PDF coordinates, image dimensions and digest, review status, mandatory status, and related requirement IDs. See the [visual inventory contract](T05_JSON_CONTRACTS.md#5-source-visual-inventory-sidecar).
- With the default PyMuPDF provider, an image-only page requires source review. It cannot inherit a confirmed annexure label from the previous page. A reviewed region may explicitly identify a scanned form. Strict source-grounding mode retains the reports and withholds the deck while the page remains unread.
- The direct builder places original source tables, images and annexure forms on dedicated supporting slides. The visual report identifies actual PowerPoint slide numbers and blocks validation when a mandatory asset cannot be verified. PDF review bundles include the verified original-resolution form image bytes alongside the deck and reports.

Run from the repository root with an existing Intermediate JSON and its exact source PDF:

    python -m src.ppt_builder.source_visual_export source.pdf intermediate.json training.pptx

Use `--inventory-only` to inspect candidates before building. Pass `--review corrections.json` to confirm or correct regions. Each correction contains a one-based `page`, an optional `replace_asset_id`, a `bbox` of four unrotated PDF coordinates in points, a `kind`, a `caption`, and an optional `mandatory` flag. A replacement ID without a box dismisses the candidate. A box without a replacement ID adds a visual the detector missed. The command returns exit code 2 for an unresolved mandatory asset or an empty visual inventory and retains the report for review. It checks image integrity, proportions, slide bounds, and an effective resolution floor. This does not measure the apparent font size of the original artwork.

---

## Separate Assessment Path (`src/assessment/`)

- Accepts only the Pydantic-validated Intermediate JSON Package produced by Stages 1–2. It never receives PDF bytes or runs extraction.
- Uses the integrated assessment planner, generation engine, and semantic/grounding validators to produce a blueprint, learner quiz, answer key, authoring prompt, and validation report.
- Supports an offline demo baseline and configured OpenAI-compatible LLM mode. Live mode uses the application's existing `LLM_API_KEY`, `LLM_MODEL`, and `LLM_BASE_URL` settings and never silently falls back to demo.
- Enforces the assessment engine's approved-SOP eligibility gate. Every output is `DRAFT_REVIEW_ONLY`; SME/QA approval is required before use.
- Artifacts are returned and, when requested, stored under `samples/output/assessments/<safe_sop_id>/` separately from PPT artifacts.
- The assessment path is not called by PPT prompt compilation or PPT submission. The PowerPoint No-Question Rule remains in force for every PPT prompt and payload.

The Colossyan branch produces a text prompt only. Automated video rendering, media creation, and video/media API submission remain out of scope for Phase 1.

## Phase 2.1 Local Voice Generation

The React workbench mounts the bundled standalone voice service at `/api/v1/voice`. Inputs include
demonstration text, structured Narration JSON, Slide Blueprint JSON, and PowerPoint. The workbench can also
request a blueprint from an eligible Intermediate JSON Package through `POST /api/v1/sops/voice-blueprint`.
The adapter uses the existing eligibility decision and deterministic paginator, carrying requirement
IDs, exact limits, exceptions, annexures, and source citations into the voice contract.

The voice service authors or validates narration, synthesizes local Kokoro or Piper audio, and
produces a narration manifest and a timing manifest. Async jobs, per-segment regeneration, and
artifact downloads share the same mounted API. The extracted standalone app and its launchers remain
available under `src/voice_generator`.

The PowerPoint upload path reads native slide content and speaker notes with `python-pptx`. It keeps
deck order and records the deck hash and slide numbers with the voice artifacts. The workbench
previews each script alongside its slide evidence, and flags visuals that need a description.
Before audio synthesis, the API reopens the uploaded deck and verifies each reviewed script against
its source slide. The deck track starts with an internal-review notice and individual audio files
carry an internal-review label. Document versions, approval details, source citations, and generated
audit notes stay with the slide evidence. A version check that is part of the work stays in the lesson.
The offline writer groups procedure steps and condition-response pairs for spoken delivery.
Opt-in AI lessons use a drafting request and a separate source review request. Verified wording is
bound to the exact deck, slide, and any supplied visual description, so audio synthesis can reuse
the checked script without another external model call.

## 4. Elastic Slide-Splitting Strategy

SOPs vary from 10 pages to 180+ pages. A single `T05` module (especially `M04: Practical Sequence` or `M05: Parameters`) may contain 25+ requirements. To prevent dense unreadable slides or LLM summarization/data loss:

1. **Hard Requirement Cap per Slide:** `MAX_REQUIREMENTS_PER_SLIDE = 5` (configurable, default `5`).
2. **Grouping Preservation:** Within a module, requirements are ordered by `group_label` (preserving SOP workflow order) before splitting. When a slide split occurs, `group_label` context is carried into the continuation slide header or sub-heading.
3. **Continuation Numbering:**
   - If a module has `<= 5` eligible requirements: single slide titled `<Module ID>: <Module Title>`.
   - If a module has `> 5` eligible requirements (`N = ceil(count / 5)` slides): slides are titled:
     - `<Module ID>: <Module Title> (Part 1 of N)`
     - `<Module ID>: <Module Title> (Part 2 of N)`
     - ...
     - `<Module ID>: <Module Title> (Part N of N)`
4. **Presentation Hint Coherence:** Each slide carries the primary `presentation` hint(s) of its slice so the PPT generator renders appropriate visuals (`table`, `checklist`, `step_sequence`, `decision_flowchart`, `timeline_sla`, `warning_callout`, `labelled_diagram`).
5. **Annexures Index Slide(s):** `annexures[]` are paginated separately at the end of the operational modules (e.g., `Annexures & Reference Forms (Part 1 of K)`) so blank forms are clearly referenced by Form ID and SOP page without cluttering execution steps.
