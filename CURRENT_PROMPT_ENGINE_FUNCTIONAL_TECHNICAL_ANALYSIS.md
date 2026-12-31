# Current SOP Training Prompt Engine — Complete Functional and Technical Investigation

**Investigation Date:** 2026-12-14  
**Scope:** Read-only functional and technical investigation of the existing SOP-to-PPT Prompt Engine codebase (`sop training/`), Intermediate JSON contracts, slide planning, prompt compilation, validation gates, Gamma AI workflow, and `SOP-ENG-047` reference artifacts.  
**Evidence Standard:** Every finding below distinguishes **Confirmed Evidence** (directly observed in source files, JSON artifacts, PDFs, or command outputs in this session) from **Inferred / Unverified Items** (not present in the workspace or not directly observable without external artifacts).

---

## 1. Executive Summary

The codebase in [`sop training/`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training) is **not** a single linear prompt compiler—it has evolved into **two parallel PowerPoint generation tracks** plus two sibling outputs (Colossyan video prompt and standalone Assessments), all separated from raw PDFs by a **Single Parsing Boundary** (`IntermediateJSONPackage` v1.2.0):

1. **Prompt Engine Track (Stages 1 → 2 → 2.5 → 3 → 4 → 5):** Produces `POWERPOINT_TRAINING_PROMPT.md` via [`src/prompt_engine/`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine) (`eligibility.py`, `paginator.py`, `compiler.py`) and optionally submits it to a generic external PPT API (`ExternalPPTAPIClient` in [`src/adapters/ppt_api_client.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/adapters/ppt_api_client.py)). **There is no Gamma AI integration in the codebase**; Gamma usage is strictly manual copy-paste.
2. **Direct PowerPoint Export Track (`src/ppt_builder/`, Phases 6–10):** Generates local editable `.pptx` decks via `python-pptx` using newer instructional composition, A/B/C content classification, mechanical wording compaction, physical height-based pagination, and saved-deck readback validation. **Crucially, `src/prompt_engine/` uses none of `src/ppt_builder/`'s instructional composition or wording-transformation logic.**

### Key Investigation Conclusions

- **Why the prompt contains full SOP paragraphs instead of concise training points:**
  1. Stage 2 extraction (`mapper.py` / `pdf_inventory.py`) is explicitly instructed *not* to convert prose into training language, and `reconcile_source_requirements()` restores verbatim source clauses.
  2. `src/prompt_engine/` has **no** summarization, A/B/C importance filtering, or instructional transformation stage; `eligibility.py` only checks document approval status and the `include_in_ppt` boolean.
  3. `templates/prompts/ppt_prompt_template.md` explicitly instructs the external generator to preserve all wording, never summarize, never shorten, and never move details into speaker notes.
  4. `src/validation/traceability_gate.py` (`validate_external_prompt_content()`) fails closed if any `req.statement` substring is missing from the prompt.
- **Why Slides 2–6 (or 2–7) share `Covered Equipment, Tools & Approved Spares` and Slide 17 (or 18) is titled `Maintenance Records, Logs & Archival`:**
  1. The fixed 7-module `T05` contract (`M01`–`M07`) has no modules for Purpose/Scope, Definitions, References, or Responsibilities. Both Stage 2 extractors (`mapper.py` and `pdf_inventory.py`) route Purpose, Scope, Definitions, Equipment, and References into `M01`, and route Responsibilities (`3.0`) + Records (`7.5`) into `M07`.
  2. `paginator.py` (`build_slide_plan()`) hardcodes every slide title inside a module to `f"{module.module_id}: {module.module_title}"` (+ `(Part X of N)`), completely ignoring `group_label` and `source.section`.
- **Why duplicate requirements appear (e.g., Slide 12) and why continuation slides mix topics:**
  1. `mapper.py` combines LLM extraction with deterministic `_build_table_row_requirements()` and `reconcile_source_requirements()`; paraphrased LLM table rows that fail exact token-sequence deduplication survive alongside deterministic rows in `M05`. `paginator.py` performs **zero** duplicate detection.
  2. `paginator.py` paginates by `max_requirements_per_slide=5` and `max_chars_per_slide=1600` within contiguous `SlideArchetype` runs, merging distinct topics that share an archetype and frequently emitting contradictory `Slide Archetype` vs `Presentation Layout` directives.
- **Why 19 requested slides became an 11-page Gamma PDF (Codebase Evidence vs. Missing External Artifacts):**
  - Neither the 19-slide `SOP-ENG-047_POWERPOINT_TRAINING_PROMPT.md` nor the 11-page Gamma PDF is saved in the workspace. Running the current Prompt Engine in memory on the archived `SOP-ENG-047` `SOURCE_INVENTORY.json` produces **20 slides** (35,183 chars). Codebase inspection confirms four prompt-side drivers of Gamma consolidation/omission: (a) 35 KB prompt length with no size budget, (b) identical repeated slide titles across consecutive slides (`Part X of N`), (c) lack of explicit slide-break delimiters (`---` is only used between major sections, not between slides), and (d) sparse 1-item lead-in slides plus contradictory layout/anti-summarization directives.

---

## 2. Current Project Architecture

### 2.1 Overall Architecture & Data Boundaries

- **Confirmed Evidence:** [`README.md`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/README.md), [`AGENTS.md`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/AGENTS.md), [`docs/ARCHITECTURE.md`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/docs/ARCHITECTURE.md), [`docs/T05_JSON_CONTRACTS.md`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/docs/T05_JSON_CONTRACTS.md), [`src/api/main.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/api/main.py).
- **Single Parsing Boundary:** Raw SOP PDFs enter only through `src/ingestion/` and `src/first_stage/`. Once validated into `IntermediateJSONPackage` (`v1.2.0`), `src/prompt_engine/`, `src/ppt_builder/`, and `src/assessment/` consume only the Pydantic JSON contract (and optional sidecars in `src/ppt_builder/`).
- **Two Separate SOP-to-PPT Branches:**
  - **Prompt Engine Branch:** `src/ingestion/` → `src/first_stage/classifier.py` + `mapper.py` → `src/validation/source_grounding_gate.py` → `src/prompt_engine/` → `src/validation/traceability_gate.py` → `src/adapters/ppt_api_client.py`.
  - **Direct PPTX Branch:** `src/ingestion/` → `src/first_stage/pdf_inventory.py` (when `save_actual=true` or `presentation_mode="visual_training"`) or `mapper.py` → `src/validation/source_grounding_gate.py` → `src/ppt_builder/` → `src/validation/final_pptx.py` + `pptx_render.py`.
  - **Colossyan Video Prompt Branch:** Shares the exact `SlidePlan` from `src/prompt_engine/paginator.py`, adds `video_narrator.py` + `video_compiler.py`, and validates via `enforce_video_prompt_gate()`.
  - **Separate Assessment Branch (`src/assessment/`):** Consumes `IntermediateJSONPackage` independently via `POST /api/v1/assessments/generate`. Never touches PDFs or PPT output.

### 2.2 Technology Stack, Libraries, AI Models & External Services

| Component | Technology / Library / Model | Source Reference |
| :--- | :--- | :--- |
| Language & Runtime | Python 3.11+ (tested locally on Python 3.13.4; `.venv` configured for Python 3.11) | [`pyproject.toml:10`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/pyproject.toml#L10) |
| Backend API | FastAPI `1.2.0`, Uvicorn, `python-multipart` | [`pyproject.toml:12-14`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/pyproject.toml#L12-L14), [`src/api/main.py:64`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/api/main.py#L64) |
| Contracts & Settings | Pydantic v2 (`ConfigDict(extra="forbid")`), `pydantic-settings` | [`src/core/schemas.py:5-85`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/schemas.py#L5-L85), [`src/core/config.py:7-36`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/config.py#L7-L36) |
| PDF Parsing | `pymupdf` (`pdf_reader`, default), `docling` (optional), `pypdfium2` (page count) | [`src/core/config.py:28`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/config.py#L28), [`src/ingestion/quality_check.py:43`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/ingestion/quality_check.py#L43), [`src/ingestion/parser.py:406-904`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/ingestion/parser.py#L406-L904) |
| Structured LLM Extraction | `instructor`, `openai` (`OpenAI` & `AzureOpenAI`); default `LLM_MODEL="gpt-4o"` (`gpt-4o-mini` in `SOP-ENG-047` `SOURCE_INVENTORY.json`) | [`src/core/config.py:20-26`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/config.py#L20-L26), [`src/first_stage/classifier.py:252-273`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/classifier.py#L252-L273) |
| HTTP Client | `httpx` for external PPT API requests | [PPT API adapter](src/adapters/ppt_api_client.py) |
| Direct PPTX & Preview | `python-pptx`, `Pillow`, `lxml`, optional `pywin32` (COM), LibreOffice `soffice` | [`pyproject.toml:20,28`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/pyproject.toml#L20), [`src/ppt_builder/layouts.py:12`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/ppt_builder/layouts.py#L12), [`src/validation/pptx_render.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/validation/pptx_render.py) |
| Frontend | React and `lucide-react` | [Frontend package](frontend/package.json) ? [Workbench server](src/api/workbench.py) |
| Restricted Libraries | `pandas` is strictly prohibited across `src/` | [`AGENTS.md:56`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/AGENTS.md#L56) |

### 2.3 Entry Points & API Endpoints

- **FastAPI Engine (`src/api/main.py`):**
  - `GET /health` — service status and `allow_unapproved_draft_review` flag.
  - `POST /api/v1/sops/compile-from-json` — runs Stages 3→4 on an uploaded `IntermediateJSONPackage`.
  - `POST /api/v1/sops/generate-prompt` — runs Stages 1→2 (`mapper.py`)→2.5→3→4 on uploaded PDF, returns JSON response with `compiled_prompt_markdown`, `slide_plan`, `intermediate_package`, `grounding_report`.
  - `POST /api/v1/sops/generate-prompt/markdown` — same pipeline, returns raw `text/markdown` (`<SOP_ID>_POWERPOINT_TRAINING_PROMPT.md`).
  - `POST /api/v1/sops/generate-ppt` — runs Stages 1→4, blocks if `grounding_report.status == "FAIL"`, and submits `PPTGenerationRequest` to `ExternalPPTAPIClient` (Stage 5).
  - `POST /api/v1/sops/generate-video-prompt`, `/generate-video-prompt/markdown`, `/compile-video-from-json` — Colossyan prompt endpoints.
  - `POST /api/v1/sops/generate-pptx-from-json`, `POST /api/v1/sops/generate-pptx-from-pdf` — Direct `python-pptx` export endpoints (`production` or `visual_training` mode).
  - `POST /api/v1/assessments/generate` — standalone draft assessment generation.
- **Workbench Server (`src/api/workbench.py`):** Serves React SPA (`/`), `/workbench/status`, `/workbench/refine`, `/workbench/library`, and mounts `src.api.main:app`.

### 2.4 Module Inventory

| Domain | Modules | Role in Prompt Engine vs. Other Branches |
| :--- | :--- | :--- |
| Core Contracts | `src/core/config.py`, `schemas.py`, `requirement_text.py`, `source_visuals.py`, `instructional_evidence.py`, `form_regions.py` | Shared settings, `IntermediateJSONPackage` v1.2.0, table-field parser |
| Stage 1 Ingestion | `src/ingestion/quality_check.py`, `parser.py`, `source_visuals.py`, `form_regions.py` | PDF validation, PyMuPDF/Docling block & table extraction, section chunking |
| Stage 2 First Stage | `src/first_stage/classifier.py`, `mapper.py`, `source_obligations.py`, `claim_evidence.py`, `pdf_inventory.py`, `training_heading_evidence.py` | `T05-01`..`T05-08` classification; `mapper.py` used by Prompt Engine; `pdf_inventory.py` used by Direct PPTX `save_actual`/`visual_training` |
| Stage 3 Prompt Engine | `src/prompt_engine/eligibility.py`, `paginator.py`, `compiler.py`, `video_narrator.py`, `video_compiler.py` | Eligibility gate, `build_slide_plan()`, `compile_powerpoint_prompt()`, Colossyan video compiler |
| Stage 4 Validation | `src/validation/source_grounding_gate.py`, `traceability_gate.py` (+ `final_pptx.py`, `pptx_render.py`, `visual_*.py`, etc. for Direct PPTX) | Grounding check (Stage 2.5), internal/external prompt traceability & No-Question gate (Stage 4) |
| Stage 5 Adapter | `src/adapters/ppt_api_client.py` | Generic `httpx` POST client to `PPT_API_URL` (no Gamma integration) |
| Direct PPTX Builder | `src/ppt_builder/*.py` (35+ modules: `composition.py`, `instructional_designer.py`, `teaching_units.py`, `operational_wording.py`, `layouts.py`, `builder.py`, `rendering.py`, `full_visual_training.py`, etc.) | **Not invoked by Prompt Engine.** Builds local `.pptx` decks with `python-pptx` |
| Separate Assessment | `src/assessment/*.py`, `src/assessment/config/*.json` | **Not invoked by Prompt Engine.** Generates separate draft quizzes/blueprints |
| Templates | `templates/categories/t05_01..t05_08.json`, `templates/prompts/ppt_prompt_template.md`, `colossyan_video_prompt_template.md` | 7-module category skeletons and deterministic prompt templates |
| Tests | `tests/test_*.py` (36 test files) + `frontend/tests/` | Unit, contract, pagination, traceability, grounding, PPTX readback, and UI tests |

---

## 3. Complete Functional Flow

```mermaid
flowchart LR
    A["1. Upload SOP PDF"] --> B["2. PDF Quality & SHA-256"]
    B --> C["3. Parse Text, Tables, Images & Sections"]
    C --> D["4. Classify SOP (T05-01..T05-08)"]
    D --> E["5. Extract Requirements & Annexures into 7 Modules (M01..M07)"]
    E --> F["6. Source Grounding Gate (Pass / Review / Fail)"]
    F --> G["7. Approval & Requirement Eligibility Gate"]
    G --> H["8. Module Slide Planning & Pagination (Max 5 / 1600 chars)"]
    H --> I["9. Compile Internal Audit & Clean External Prompts"]
    I --> J["10. Traceability & No-Question Gate"]
    J --> K["11a. Download / Manual Paste (e.g., Gamma)"]
    J --> K2["11b. Optional Generic External PPT API POST"]
```

### Stage-by-Stage Functional & Technical Breakdown (Prompt Engine Path)

| Stage | Status | Functional Purpose | Actual Technical Implementation | Input → Output | File & Function | Libs / Models | Rules & Config |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1. SOP upload & validation** | **Implemented** | Accept PDF upload, sanitize name, verify non-empty valid PDF & page count, compute SHA-256 | Writes `UploadFile` to temp dir; validates `.pdf` suffix, `>0` bytes, `%PDF-` header, page count | `UploadFile` → temp `Path` + `PDFQualityReport` | [`src/api/main.py:319-353`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/api/main.py#L319-L353) (`_process_uploaded_pdf`), [`src/ingestion/quality_check.py:68-111`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/ingestion/quality_check.py#L68-L111) (`check_pdf_quality`) | FastAPI, `pypdfium2`, `hashlib` | Soft warning if `total_pages > 500` (`LARGE_SOP_PAGE_COUNT`) |
| **2. Document parsing & extraction** | **Implemented** | Extract page-aware text blocks, tables, and embedded images | Default `pdf_reader` uses `pymupdf` (`find_tables()`, `get_text("dict")`, raster image blocks); `docling` uses `DocumentConverter` | `Path` → `list[ParsedBlock]`, `list[VisualAsset]`, `warnings` | [`src/api/main.py:277-300`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/api/main.py#L277-L300) (`ingest_sop_pdf`), [`src/ingestion/parser.py:522-904,1227-1278`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/ingestion/parser.py#L522-L904) (`extract_blocks_with_pdf_reader`, `extract_blocks_with_docling`) | `pymupdf` or `docling` | `Settings.ingestion_provider` (`pdf_reader` default); no OCR on image-only pages |
| **3. Section & heading identification** | **Implemented** | Segment parsed blocks into section chunks with 1-based page bounds and annexure flags | Regex detection (`_SECTION_PREFIX_RE`, `_NUMBERED_HEADING_RE`, `_ANNEXURE_HEADING_RE`), font-size/bold heuristic (`>=14pt` or bold `<=100` chars), chunk cap 12,000 chars | `list[ParsedBlock]` → `ParsedSOPDocument` (`chunks`, `front_matter_markdown`) | [`src/ingestion/parser.py:246-342,939-1224`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/ingestion/parser.py#L246-L342) (`_detect_heading_parts`, `chunk_parsed_blocks`) | Python `re` | `max_chunk_chars=12000`; wrapped annexure lines only joined if trailing `-` |
| **4. Requirement extraction** | **Implemented** | Extract cover metadata, operational rules, limits, exceptions, table rows, and annexures | 1) LLM front-matter extraction (`HeaderExtractionResponse`); 2) per-chunk LLM extraction (`ChunkRequirementsResponse` / `ChunkAnnexuresResponse`); 3) deterministic `_build_table_row_requirements()`; 4) `reconcile_source_requirements()` restoring §4.0 definitions, §8.0 references, and `source_obligations` | `ParsedSOPDocument` → `raw_by_module`, `annexure_registry` | [`src/first_stage/mapper.py:1318-1667`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/mapper.py#L1318-L1667) (`map_parsed_sop_to_package`, `reconcile_source_requirements`) | `instructor`, `openai` (`gpt-4o` default), `difflib`, `re` | `_CHUNK_REQUIREMENTS_SYSTEM_PROMPT` rules 1–28; skips heading-only (`<20` chars) & non-operational chunks except reconciliation adds §4.0 & §8.0 to `M01` |
| **5. Important point identification** | **Missing (Prompt Engine)** | Select key training-relevant points rather than copying entire SOP | Not implemented in Prompt Engine (`evaluate_eligibility()` only filters `include_in_ppt == True`, which defaults `True` in `RawExtractedRequirement`). (Direct PPTX uses `classify_content()` A/B/C in `instructional_designer.py`.) | N/A in Prompt Engine | [`src/prompt_engine/eligibility.py:27-68`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/eligibility.py#L27-L68) | None | No importance scoring or pruning |
| **6. SOP categorization** | **Implemented** | Classify SOP into `T05-01`..`T05-08` and load category skeleton | Samples up to 8 chunks (max 9,000 chars) + headings + front matter; Instructor call returns `subcategory_code`, `confidence`, `training_rigor` | `ParsedSOPDocument` → `Classification` + template | [`src/first_stage/classifier.py:276-379`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/classifier.py#L276-L379) (`classify_sop`, `load_category_template`) | `instructor`, `openai` | `min_confidence=0.6`; fail-closed `ClassificationError` if out of scope or `<0.6` |
| **7. Criticality & complexity assessment** | **Missing (Prompt Engine)** | Assess requirement/SOP criticality (K1–K4) and complexity (X1–X4) | Not present in `IntermediateJSONPackage` v1.2.0 or `src/prompt_engine/`. Only `classification.training_rigor` (`TR1`–`TR5` or `null`) exists in schema; K/X heuristics exist only in `src/assessment/` | N/A in Prompt Engine | [`src/core/schemas.py:110-122,169-181`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/schemas.py#L110-L122) | None | `StrictContractModel` forbids extra fields |
| **8. Content bucketing** | **Partially Implemented** | Group content into coherent training topics | Buckets into fixed 7 modules (`M01`–`M07`) during Stage 2; `paginator.py` groups by `group_label` order and splits into `SlideArchetype` runs | `list[RequirementItem]` → per-module `archetype_runs` | [`src/prompt_engine/paginator.py:77-97,146-151,209-215`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/paginator.py#L77-L97) (`_group_preserving_order`, `_classify_requirement_archetype`) | Python stdlib | 7 `ModuleID`s, 7 `SlideArchetype`s; mixes heterogeneous topics inside `M01` and `M07` |
| **9. Training strategy selection** | **Missing (Prompt Engine)** | Adapt slide depth/detail to `training_rigor` or audience needs | `training_rigor` is only printed in internal header (`compiler.py:349-353`) and never alters pagination or prompt text | N/A in Prompt Engine | [`src/prompt_engine/compiler.py:349-353`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/compiler.py#L349-L353) | None | Direct PPTX has `TrainingMode` (`concise`/`balanced`/`comprehensive`), unused here |
| **10. Intermediate JSON generation** | **Implemented** | Assemble and validate canonical GxP Intermediate JSON v1.2.0 | Validates module order (`M01`–`M07`), unique `req_id`s, visual asset refs, annexure module refs, fail-closed `review_status` | Extracted modules & annexures → `IntermediateJSONPackage` | [`src/first_stage/mapper.py:1533-1544`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/mapper.py#L1533-L1544), [`src/core/schemas.py:222-294`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/schemas.py#L222-L294) | Pydantic v2 | `schema_version="1.2.0"` |
| **11. Training content selection** | **Missing (Prompt Engine)** | Filter operational vs administrative content, remove duplicates, condense prose | Only checks `review_status.approval_status == "APPROVED"` (or `allow_unapproved_draft_review=True`) and `req.eligibility.include_in_ppt` | `IntermediateJSONPackage` → `EligibilityDecision` | [`src/prompt_engine/eligibility.py:27-68`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/eligibility.py#L27-L68) (`evaluate_eligibility`) | Pydantic v2 | `ALLOW_UNAPPROVED_DRAFT_REVIEW=false` default |
| **12. Module preparation** | **Implemented** | Provide ordered 7-module backbone and category-specific module titles | `load_category_template()` loads `templates/categories/t05_0X_*.json`; `paginator.py` iterates `M01`..`M07` skipping empty modules | `template.modules` → module loop | [`templates/categories/t05_07_maintenance.json`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/templates/categories/t05_07_maintenance.json), [`src/prompt_engine/paginator.py:204-208`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/paginator.py#L204-L208) | JSON + Pydantic | Fixed `M01`–`M07` IDs/titles |
| **13. Slide planning** | **Implemented (Basic)** | Build deterministic slide sequence (`Slide 1` title + module slides + annexure slides) | Iterates `M01`–`M07`, groups by `group_label`, splits by archetype change, paginates chunks, appends annexures | `IntermediateJSONPackage` + `EligibilityDecision` → `SlidePlan` | [`src/prompt_engine/paginator.py:182-284`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/paginator.py#L182-L284) (`build_slide_plan`) | Deterministic Python | `next_slide_number = 2` (Slide 1 is Title) |
| **14. Slide title generation** | **Partially Implemented / Defective** | Assign accurate slide-specific titles reflecting slide contents | Hardcodes `f"{module.module_id}: {module.module_title}"` or `f"{module.module_id}: {module.module_title} (Part {part_index} of {total_parts})"`; `compiler.py` strips `M0X: ` | `module.module_title` → `slide_title` | [`src/prompt_engine/paginator.py:227-232`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/paginator.py#L227-L232), [`src/prompt_engine/compiler.py:202-204`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/compiler.py#L202-L204) | Python f-strings & `re` | Never inspects `group_labels` or `source.section` |
| **15. Layout selection** | **Partially Implemented / Contradictory** | Choose coherent visual layout & archetype per slide | `_classify_requirement_archetype` assigns 1 of 7 `SlideArchetype`s; `_select_primary_presentation_hint` picks mode `req.presentation` | `chunk` → `slide_archetype` + `primary_presentation_hint` | [`src/prompt_engine/paginator.py:77-97,154-161`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/paginator.py#L77-L97) | `collections.Counter`, `re` | Both rendered in prompt; can contradict |
| **16. Slide pagination** | **Partially Implemented / Naive** | Split slides cleanly based on visual capacity and topic boundaries | Greedy split at `len(current) >= 5` or `current_chars + req_chars > 1600`; annexures split at 5 | `archetype_runs` → `ModuleSlide` slices | [`src/prompt_engine/paginator.py:100-136,216-224`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/paginator.py#L100-L136) (`_paginate_requirements`) | Python stdlib | `MAX_REQUIREMENTS_PER_SLIDE=5`, `max_chars_per_slide=1600` (not in `Settings`) |
| **17. Prompt generation** | **Implemented** | Compile deterministic `POWERPOINT_TRAINING_PROMPT.md` | Populates `templates/prompts/ppt_prompt_template.md` tokens; builds Markdown tables for `data_table` when uniform `header: value` fields parse | `IntermediateJSONPackage` + `SlidePlan` → Markdown string | [`src/prompt_engine/compiler.py:275-386`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/compiler.py#L275-L386) (`compile_powerpoint_prompt`) | `re`, `Path` | Two passes: internal audit (`True`), external clean (`False`) |
| **18. Gamma AI / external PPT submission** | **Missing (Gamma)** / **Implemented (Generic API)** | Submit prompt to PPT generator | **No Gamma integration.** `ExternalPPTAPIClient` sends JSON payload to `PPT_API_URL` via `httpx`. Gamma is manual copy-paste | `PPTGenerationRequest` → `PPTGenerationResponse` (or manual `.md` download) | [`src/adapters/ppt_api_client.py:53-169`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/adapters/ppt_api_client.py#L53-L169) | `httpx` | `fetch_images=False`; fails closed if `PPT_API_URL`/`PPT_API_KEY` unset |
| **19. Final output validation** | **Implemented (Prompt)** / **Missing (Gamma Output)** | Verify completeness, traceability, No-Question Rule, and final slide quality | Stage 2.5 checks JSON vs PDF; Stage 4 checks internal audit prompt & external clean prompt (`validate_external_prompt_content`). **No validation exists for Gamma-generated PDF/PPTX** | Compiled Markdown → `TraceabilityGateResult` | [`src/validation/source_grounding_gate.py:200-635`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/validation/source_grounding_gate.py#L200-L635), [`src/validation/traceability_gate.py:189-388`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/validation/traceability_gate.py#L189-L388) | `re`, Pydantic v2 | Enforces exact `req.statement`, limits, exceptions, footer citations, No-Question Rule |

---

## 4. Complete Technical Execution Flow

```mermaid
flowchart TD
    U["UploadFile (PDF) / POST /api/v1/sops/generate-prompt"] --> P1["check_pdf_quality() (pypdfium2 + sha256)"]
    P1 --> P2["ingest_sop_pdf() -> extract_blocks_with_pdf_reader() (PyMuPDF) or Docling"]
    P2 --> P3["chunk_parsed_blocks() -> ParsedSOPDocument (12k char chunks)"]
    P3 --> P4["classify_sop() -> Instructor/OpenAI -> Classification (T05-01..08)"]
    P4 --> P5["map_parsed_sop_to_package(): Header LLM + Per-Chunk LLM + _build_table_row_requirements()"]
    P5 --> P6["_filter_fabricated_m06_requirements() & _deduplicate_extracted_requirements()"]
    P6 --> P7["reconcile_source_requirements() -> Restores §4.0, §8.0 to M01 & source_obligations"]
    P7 --> J["IntermediateJSONPackage (v1.2.0)"]
    J --> G1["Stage 2.5: validate_source_grounding(parsed_doc, package, strict=...)"]
    G1 --> E1["Stage 3: evaluate_eligibility(package, settings)"]
    E1 --> S1["build_slide_plan(package, eligibility, max_reqs=5, max_chars=1600)"]
    S1 --> C1["compile_powerpoint_prompt(..., include_internal_traceability=True)"]
    C1 --> G2["Stage 4a: enforce_traceability_gate() (checks req_id, citations, limits, watermark, No-Question)"]
    G2 --> C2["compile_powerpoint_prompt(..., include_internal_traceability=False)"]
    C2 --> G3["Stage 4b: enforce_external_prompt_gate() (checks req.statement, tables, zero internal IDs)"]
    G3 --> OUT["POWERPOINT_TRAINING_PROMPT.md + _intermediate.json + _grounding_report.json"]
    OUT --> API["Optional Stage 5: ExternalPPTAPIClient.generate_presentation() -> PPT_API_URL"]
    OUT --> MAN["Manual Copy/Paste into External Tool (e.g., Gamma UI)"]
```

*Note on alternate PDF endpoint:* `POST /api/v1/sops/generate-pptx-from-pdf?save_actual=true` (used by the saved Editable PowerPoint workflow) replaces `map_parsed_sop_to_package()` with deterministic `extract_pdf_inventory()` ([`src/first_stage/pdf_inventory.py:142-250`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/pdf_inventory.py#L142-L250)) and bypasses `compile_powerpoint_prompt()` entirely, rendering directly via `src/ppt_builder/builder.py`.

---

## 5. File-Level and Function-Level Implementation Mapping

| Layer | File Path | Key Functions / Classes | Line Range |
| :--- | :--- | :--- | :--- |
| Config | [`src/core/config.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/config.py) | `Settings`, `get_settings` | `10–41` |
| Contracts | [`src/core/schemas.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/schemas.py) | `IntermediateJSONPackage`, `T05Module`, `RequirementItem`, `AnnexureItem`, `SourceCitation`, `Classification`, `ReviewStatus` | `82–294` |
| Table Field Parser | [`src/core/requirement_text.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/requirement_text.py) | `has_instruction`, `is_technical_limit`, `parse_table_fields` | `22–46` |
| Quality Check | [`src/ingestion/quality_check.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/ingestion/quality_check.py) | `check_pdf_quality`, `compute_sha256`, `_count_pdf_pages` | `31–111` |
| PDF Parser | [`src/ingestion/parser.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/ingestion/parser.py) | `_detect_heading_parts`, `extract_blocks_with_docling`, `extract_blocks_with_pdf_reader`, `chunk_parsed_blocks`, `parse_sop_pdf`, `parse_sop_pdf_with_pdf_reader` | `246–342`, `406–904`, `1054–1278` |
| Classifier & Client | [`src/first_stage/classifier.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/classifier.py) | `call_structured_completion`, `create_instructor_client`, `load_category_template`, `classify_sop` | `183–379` |
| LLM Mapper | [`src/first_stage/mapper.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/mapper.py) | `_build_table_row_requirements`, `_llm_requirement_duplicates_table_row`, `_filter_fabricated_m06_requirements`, `_deduplicate_extracted_requirements`, `map_parsed_sop_to_package`, `reconcile_source_requirements` | `443–497`, `610–675`, `1048–1146`, `1318–1667` |
| Deterministic Inventory | [`src/first_stage/pdf_inventory.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/pdf_inventory.py) | `_header`, `_section_owner`, `_local_blocks`, `extract_pdf_inventory` | `42–250` |
| Source Obligations | [`src/first_stage/source_obligations.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/source_obligations.py) | `page_texts`, `continuous_page_texts`, `definition_entries`, `source_obligations`, `obligation_similarity` | `75–177` |
| Eligibility Gate | [`src/prompt_engine/eligibility.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/eligibility.py) | `EligibilityDecision`, `evaluate_eligibility` | `17–68` |
| Slide Paginator | [`src/prompt_engine/paginator.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/paginator.py) | `SlidePlan`, `_classify_requirement_archetype`, `_requirement_char_count`, `_paginate_requirements`, `_group_preserving_order`, `_select_primary_presentation_hint`, `build_slide_plan` | `22–284` |
| Prompt Compiler | [`src/prompt_engine/compiler.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/compiler.py) | `_format_requirement_block`, `format_markdown_requirement_table`, `_format_external_archetype_block`, `_render_module_slides`, `_render_annexure_slides`, `compile_powerpoint_prompt` | `51–386` |
| Source Grounding | [`src/validation/source_grounding_gate.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/validation/source_grounding_gate.py) | `validate_source_grounding`, `SourceGroundingReport` | `79–635` |
| Traceability Gate | [`src/validation/traceability_gate.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/validation/traceability_gate.py) | `validate_compiled_prompt`, `validate_external_prompt_content`, `enforce_traceability_gate`, `enforce_external_prompt_gate` | `189–388` |
| External PPT Client | [`src/adapters/ppt_api_client.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/adapters/ppt_api_client.py) | `build_ppt_request`, `ExternalPPTAPIClient.generate_presentation` | `53–169` |
| FastAPI Routes | [`src/api/main.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/api/main.py) | `run_deterministic_prompt_stages`, `_process_uploaded_pdf`, `compile_from_json`, `generate_prompt`, `generate_prompt_markdown`, `generate_ppt` | `203–354`, `425–503`, `758–778` |
| Templates | [`templates/prompts/ppt_prompt_template.md`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/templates/prompts/ppt_prompt_template.md), [`templates/categories/t05_07_maintenance.json`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/templates/categories/t05_07_maintenance.json) | Prompt template + T05-07 module skeleton | Full files |

---

## 6. Actual Models, Libraries, and Techniques Used

- **PDF Extraction (`src/ingestion/`):** PyMuPDF (`pymupdf`) `find_tables()`, `page.get_text("dict")`, embedded raster image extraction (`block["type"] == 1`), and geometric positioned-line table reconstruction (`_reconstruct_table_rows_from_positioned_lines`); optional Docling `DocumentConverter`. Page count verification uses `pypdfium2` (regex fallback if missing).
- **LLM Structured Calls (`src/first_stage/classifier.py`, `mapper.py`):** OpenAI / Azure OpenAI via `instructor.from_openai()`. Configured default model in `Settings` is `gpt-4o` (`src/core/config.py:23`); archived `SOP-ENG-047` `SOURCE_INVENTORY.json` records `model_id: "gpt-4o-mini"` (`SOURCE_INVENTORY.json:17`).
- **Deterministic Rules & Regex (`src/first_stage/`, `src/prompt_engine/`, `src/validation/`):**
  - No NLP libraries (`spacy`, `nltk`, `transformers`), no vector embeddings, and no semantic similarity models are used anywhere in the Prompt Engine.
  - `difflib.SequenceMatcher` is used in `mapper.py` (`_filter_fabricated_m06_requirements`, `_shares_core_limit_or_action`, `_deduplicate_extracted_requirements`) for lexical string similarity (`>= 0.82` same-module, `>= 0.55` control vs primary).
  - `src/assessment/classifier.py` uses weighted rule scoring + Jaccard token similarity (unused by Prompt Engine).
- **Prompt Compilation (`src/prompt_engine/compiler.py`):** Pure deterministic Python string replacement (`{{TOKEN}}`) against `templates/prompts/ppt_prompt_template.md`, `collections.Counter` for `primary_presentation_hint`, and `str.replace` / `re.sub`.

---

## 7. Intermediate JSON Schema and Examples

### 7.1 Location of `SOP-ENG-047` Intermediate JSON

- **Confirmed Evidence:** An archived `SOP-ENG-047` Intermediate JSON conforming to `IntermediateJSONPackage` v1.2.0 exists at [`samples/output/actual_ppt/SOP-ENG-047/runs/3a379e063d78468fbe7fb14637734c21/SOURCE_INVENTORY.json`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/samples/output/actual_ppt/SOP-ENG-047/runs/3a379e063d78468fbe7fb14637734c21/SOURCE_INVENTORY.json) (and 8 identical copies under `samples/output/phase10f_pilot/SOP-ENG-047/runs/*/SOURCE_INVENTORY.json`).
- **Limitation:** No separate `SOP-ENG-047_intermediate.json` emitted by `mapper.py` (the `/generate-prompt` path) is checked into the workspace; `SOURCE_INVENTORY.json` was generated by `extract_pdf_inventory()` (`pdf_inventory.py`, `extractor_version: "1.3.0"`). Both produce the exact same `IntermediateJSONPackage` v1.2.0 Pydantic schema.

### 7.2 Complete Canonical JSON Schema (`v1.2.0`)

Defined in [`src/core/schemas.py:82-294`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/core/schemas.py#L82-L294) and [`docs/T05_JSON_CONTRACTS.md:11-185`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/docs/T05_JSON_CONTRACTS.md#L11-L185):

- **Top-Level (`IntermediateJSONPackage`, `extra="forbid"`):** `schema_version`, `document_metadata`, `extraction_provenance`, `classification`, `review_status`, `modules` (exact ordered 7-tuple `M01`..`M07`), `annexures[]`, `visual_asset_manifest[]`, `warnings[]`.
- **`DocumentMetadata`:** `sop_id`, `title`, `version`, `effective_date`, `department`, `total_pages`, `source_filename`, `source_sha256`.
- **`ExtractionProvenance`:** `parser`, `extracted_at`, `extractor_version`, `model_id`.
- **`Classification`:** `category_code` (`"C05"`), `structure_code` (`"T05"`), `category_name`, `subcategory_code` (`"T05-01"`..`"T05-08"`), `subcategory_name`, `matched_topics`, `confidence` (`0.0–1.0`), `rationale`, `training_rigor` (`"TR1"`..`"TR5"` or `null`). *(No `criticality` or `complexity` fields exist.)*
- **`ReviewStatus`:** `approval_status` (`"APPROVED"`, `"DRAFT"`, `"PENDING_APPROVAL"`, `"SUPERSEDED"`, `"UNKNOWN"`), `approved_by`, `approval_date`, `is_training_eligible`, `watermark_required`, `blocking_reasons`.
- **`T05Module`:** `module_id` (`M01`..`M07`), `module_key` (`equipment`, `safety`, `pre_checks`, `practical_sequence`, `parameters`, `controls`, `records`), `module_title`, `requirements: list[RequirementItem]`.
- **`RequirementItem`:** `req_id`, `group_label`, `statement`, `verbatim_limits: list[str]`, `exceptions: list[str]`, `source: {section, page, page_end}`, `presentation` (`table`, `checklist`, `step_sequence`, `decision_flowchart`, `timeline_sla`, `warning_callout`, `labelled_diagram`), `visual_asset_ids`, `eligibility: {include_in_ppt, reason}`. *(No `criticality`, `complexity`, `content_bucket`, or `summary` fields exist.)*
- **`AnnexureItem`:** `annexure_id`, `title`, `annexure_type`, `purpose`, `source`, `related_module_ids`.
- **`VisualAsset`:** `asset_id`, `asset_type`, `caption`, `source`, `file_ref`.
- **`ProcessingWarning`:** `code`, `severity`, `message`, `source`.

In `SOP-ENG-047` `SOURCE_INVENTORY.json`: **54 total requirements** (`M01`: 14, `M02`: 5, `M03`: 5, `M04`: 8, `M05`: 9, `M06`: 5, `M07`: 8), **2 annexures** (`FORM-ENG-047-A`, `FORM-ENG-047-B`), **0 visual assets**, **0 warnings**.

### 7.3 Representative JSON Examples from `SOP-ENG-047` (`SOURCE_INVENTORY.json`)

**Purpose & Scope (`M01-REQ-001`, `M01-REQ-002`):**
```json
{
  "req_id": "M01-REQ-002",
  "group_label": "Scope",
  "statement": "This SOP applies to all scheduled preventive maintenance, periodic visual and mechanical inspections, seal and gasket checks, lubrication, and routine equipment verification checks conducted across Oral Solid Dosage (OSD) Manufacturing Suites and Quality Control Laboratories.",
  "verbatim_limits": [],
  "exceptions": [
    "This procedure does not govern initial capital equipment commissioning or qualification (IQ/OQ/PQ protocols), routine batch operation of manufacturing machinery, or standalone product-changeover equipment cleaning and disinfection procedures."
  ],
  "source": { "section": "2.0 Scope", "page": 1, "page_end": null },
  "presentation": "checklist",
  "visual_asset_ids": [],
  "eligibility": { "include_in_ppt": true, "reason": null }
}
```

**Safety Instructions (`M02-REQ-002`):**
```json
{
  "req_id": "M02-REQ-002",
  "group_label": "Energy Isolation & LOTO",
  "statement": "Switch off main electrical isolators, bleed compressed air lines to 0 bar, close steam/chilled-water isolation valves, affix a personal numbered padlock and danger tag, and test the start push-button to confirm zero-energy state before starting inspection.",
  "verbatim_limits": ["0 bar"],
  "exceptions": [],
  "source": { "section": "6.1 Energy Isolation & LOTO", "page": 3, "page_end": null },
  "presentation": "warning_callout",
  "visual_asset_ids": [],
  "eligibility": { "include_in_ppt": true, "reason": null }
}
```

**Equipment & Materials (`M01-REQ-011`):**
```json
{
  "req_id": "M01-REQ-011",
  "group_label": "Covered Equipment, Tools, and Approved Spares",
  "statement": "Equipment / Tool Category: Calibrated Maintenance Instruments; Covered Asset IDs / Approved Specification: Digital Torque Wrench (range 5–50 N·m), Infrared Thermometer, Differential Pressure Manometer; Control Requirement: Must carry valid calibration label within due date",
  "verbatim_limits": ["5–50 N·m"],
  "exceptions": [],
  "source": { "section": "5.0 Covered Equipment, Tools, and Approved Spares", "page": 2, "page_end": null },
  "presentation": "table",
  "visual_asset_ids": [],
  "eligibility": { "include_in_ppt": true, "reason": null }
}
```

**Procedure Steps (`M04-REQ-006`):**
```json
{
  "req_id": "M04-REQ-006",
  "group_label": "LOTO Removal & No-Load Trial Run",
  "statement": "Verify personnel are clear, remove personal LOTO padlocks, restore utilities, and execute a 15-minute continuous no-load trial run while monitoring motor vibration, bearing housing temperature (must remain ≤ 65 °C), and interlock stop response.",
  "verbatim_limits": ["15-minute", "≤ 65 °C"],
  "exceptions": [],
  "source": { "section": "7.2.2 Trial Run, Line Clearance, and Operational Handover", "page": 4, "page_end": null },
  "presentation": "step_sequence",
  "visual_asset_ids": [],
  "eligibility": { "include_in_ppt": true, "reason": null }
}
```

**Critical Parameters (`M05-REQ-009`):**
```json
{
  "req_id": "M05-REQ-009",
  "group_label": "Maintenance Frequencies, Operating Tolerances, and Grace Windows",
  "statement": "Maintenance / Inspection Parameter: Bearing Housing Temperature (No-Load Trial); Required Frequency: Post-PM 15-minute trial run; Permitted Grace Window / Acceptance Limit: ≤ 65 °C measured by calibrated IR thermometer; Escalation Trigger: Abort run; initiate breakdown repair",
  "verbatim_limits": ["15-minute", "≤ 65 °C"],
  "exceptions": [],
  "source": { "section": "7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows", "page": 5, "page_end": null },
  "presentation": "table",
  "visual_asset_ids": [],
  "eligibility": { "include_in_ppt": true, "reason": null }
}
```

**Exceptions & Escalation (`M06-REQ-003`):**
```json
{
  "req_id": "M06-REQ-003",
  "group_label": "Failed Inspection or Interlock Fault",
  "statement": "If any safety interlock fails to trip within 2 seconds, or if bearing temperature exceeds 65 °C during the 15-minute trial run, abort handover immediately, retain the \"OUT OF SERVICE\" tag, and notify Engineering Supervisor and QA.",
  "verbatim_limits": ["2 seconds", "65 °C", "15-minute"],
  "exceptions": [],
  "source": { "section": "7.4 Breakdowns, Overdue PM, and Requalification Escalation Controls", "page": 5, "page_end": null },
  "presentation": "decision_flowchart",
  "visual_asset_ids": [],
  "eligibility": { "include_in_ppt": true, "reason": null }
}
```

**Documentation Requirements (`M07-REQ-006`):**
```json
{
  "req_id": "M07-REQ-006",
  "group_label": "Equipment History Card Update",
  "statement": "Enter a summary of every completed PM, replaced component, and work order number into the Equipment Maintenance History Card (FORM-ENG-047-B) on the same shift.",
  "verbatim_limits": [],
  "exceptions": [],
  "source": { "section": "7.5 Maintenance Documentation, Logs, and Archival", "page": 5, "page_end": null },
  "presentation": "checklist",
  "visual_asset_ids": [],
  "eligibility": { "include_in_ppt": true, "reason": null }
}
```

### 7.4 JSON Fields Consumed vs. Ignored by `src/prompt_engine/`

| JSON Field | Consumed in External Prompt? | Notes |
| :--- | :--- | :--- |
| `document_metadata.*` (`sop_id`, `title`, `version`, `effective_date`, `department`) | **Yes** | Header & Slide 1 (`source_filename`, `total_pages`, `source_sha256` rendered only in internal audit mode) |
| `extraction_provenance.*` | **Ignored** | Not rendered or checked by Prompt Engine |
| `classification.subcategory_name` | **Yes** | Header & Slide 1 subtitle (`category_code`, `subcategory_code`, `training_rigor` audit-only; `matched_topics`, `confidence`, `rationale` ignored) |
| `review_status` (`approval_status`, `approved_by`, `is_training_eligible`, `blocking_reasons`) | **Yes** (gating) | `watermark_required` is ignored by `evaluate_eligibility()` (derived instead from `approval_status == "APPROVED" and is_training_eligible`); `approval_date` ignored |
| `modules[*]` (`module_id`, `module_key`, `module_title`, `requirements`) | **Yes** | `module_title` used as every slide title in that module |
| `RequirementItem.*` (`req_id`, `group_label`, `statement`, `verbatim_limits`, `exceptions`, `source`, `presentation`, `visual_asset_ids`, `eligibility.include_in_ppt`) | **Yes** | `req_id` hidden from external prompt; `eligibility.reason` ignored |
| `annexures[*]` | **Yes** | `related_module_ids` hidden from external prompt |
| `visual_asset_manifest[*]` | **Yes** (when referenced) | Resolved via `req.visual_asset_ids` |
| `warnings[*]` | **Ignored** | Never surfaced in `SlidePlan` or `POWERPOINT_TRAINING_PROMPT.md` |

### 7.5 Origin of Incorrect Content Grouping

**Confirmed Evidence:** Incorrect content grouping originates in **both** the Intermediate JSON extraction (`mapper.py` / `pdf_inventory.py`) **and** subsequent Prompt Engine planning (`paginator.py`):
1. **Originates in Intermediate JSON:** `M01` contains Purpose (`1.0`), Scope (`2.0`), Definitions (`4.0`), Equipment (`5.0`), AND References (`8.0`) because [`src/first_stage/mapper.py:54,88,1566-1601`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/mapper.py#L1566-L1601) and [`src/first_stage/pdf_inventory.py:109-110`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/first_stage/pdf_inventory.py#L109-L110) deliberately assign all of those sections to `M01`. Similarly, `3.0 Responsibilities` and `7.5 Documentation` are both assigned to `M07` (`mapper.py:88,375`, `pdf_inventory.py:107-108`).
2. **Compounded in Slide Planning:** `paginator.py` groups strictly inside each `M01`–`M07` module and stamps every resulting slide with `module.module_title` rather than inspecting `group_label` or `source.section`.

---

## 8. Existing Important Point Identification Logic

- **Does the engine extract all SOP requirements or select only training-relevant requirements?**
  - **All SOP requirements.** Both `mapper.py` (rules 5, 25: *"Extract every numbered operational sub-clause... Do not skip any"*) and `pdf_inventory.py` extract every clause, table row, definition, and reference.
- **How are important points identified in Prompt Engine?**
  - **They are not.** `evaluate_eligibility()` ([`src/prompt_engine/eligibility.py:27-68`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/eligibility.py#L27-L68)) only filters `req.eligibility.include_in_ppt`, which defaults to `True` on every extracted item (`RawExtractedRequirement.include_in_ppt: bool = True` in `mapper.py:217`; hardcoded `True` in `pdf_inventory.py:168`). In `SOP-ENG-047`, **54 of 54** requirements have `include_in_ppt: true`.
- **Do criticality and complexity influence content selection?**
  - **No.** Neither `IntermediateJSONPackage` v1.2.0 nor `src/prompt_engine/` computes or uses `criticality` or `complexity`. (`classification.training_rigor` is ignored by `paginator.py` and `eligibility.py`.)
- **Are mandatory, safety-critical, and supporting content differentiated?**
  - **No content filtering differentiation** in `src/prompt_engine/`. All 54 items become slides. Only visual archetype tagging differs (`M02` → `warning_plus_controls`, `M06` → `escalation_cards`, `M01` Scope → `two_column_scope`). *(Contrast: `src/ppt_builder/instructional_designer.py:146-158` `classify_content()` separates `M01` into `A` essential, `B` background, and `C` supporting definitions/references for Direct PPTX only.)*
- **LLM, NLP, keyword matching, semantic similarity, or deterministic rules?**
  - Stage 2 uses Instructor/OpenAI LLM + deterministic regex (`mapper.py`) or pure deterministic regex (`pdf_inventory.py`). Stage 3 (`src/prompt_engine/`) is **100% deterministic Python + regex**, with zero LLM, NLP, or semantic similarity calls.

---

## 9. Existing Training Content Transformation Logic

- **Are extracted requirements copied directly into the PPT prompt?**
  - **Yes.** `compiler.py` (`_format_external_archetype_block` lines 115–158 and `format_markdown_requirement_table` lines 86–112) copies `req.statement`, `req.verbatim_limits`, and `req.exceptions` verbatim.
- **Does any summarization or instructional transformation exist?**
  - **None in `src/prompt_engine/`.** *(Note: `src/ppt_builder/operational_wording.py` `compact_operational_points()` and `instructional_designer.py` perform conservative mechanical shortening for Direct PPTX only, not for the Prompt Engine.)*
- **Are repeated and semantically duplicate requirements removed?**
  - **Only partially in `mapper.py`; NOT at all in `pdf_inventory.py` or `src/prompt_engine/`.**
  - `mapper.py` has `_llm_requirement_duplicates_table_row()` (exact ordered token match) and `_deduplicate_extracted_requirements()` (`SequenceMatcher >= 0.82` same-module/same-citation or `_cross_module_duplicate` `>= 0.72` non-stopword overlap + identical obligation actions). Paraphrases or cross-section/table-vs-prose overlaps (e.g., §7.2.2 vs §7.3 vs §7.4) are retained, and `paginator.py` performs no deduplication.
- **Are long paragraphs converted into concise learning points?**
  - **No.** Full SOP sentences/paragraphs are emitted verbatim.
- **Is administrative information separated from operational training content?**
  - **No.** Purpose (`1.0`), Scope (`2.0`), Definitions (`4.0`), and References (`8.0`) are placed inside `M01` alongside Equipment (`5.0`); Responsibilities (`3.0`) is placed inside `M07` alongside Documentation/Archival (`7.5`).
- **Can detailed content be retained separately from visible slide content?**
  - **No in Prompt Engine.** `ppt_prompt_template.md:45` explicitly forbids moving detailed content into speaker notes or hidden content. *(Contrast: Direct PPTX puts `req_id`s in speaker notes and generates `*_TRAINING_REFERENCES.md`.)*
- **Does every selected learning point retain its original SOP reference?**
  - **Yes.** Every requirement prints `Source citation: <section> | p. <page>` (or table `Source` column) and every slide prints `Footer Citation`, strictly verified by `validate_external_prompt_content()`.

---

## 10. Slide Planning and Arrangement Logic

### 10.1 How `src/prompt_engine/paginator.py` Works

1. **Module ordering:** Iterates `package.modules` in fixed order `M01` → `M07` (`paginator.py:204-207`).
2. **Requirement grouping:** `_group_preserving_order(eligible_reqs)` (`paginator.py:146-151`) buckets requirements by `req.group_label` in first-appearance order.
3. **Archetype splitting:** `_classify_requirement_archetype(module.module_id, req)` (`paginator.py:77-97`) classifies each requirement into one of 7 `SlideArchetype`s (`data_table`, `two_column_scope`, `warning_plus_controls`, `numbered_steps`, `role_grid`, `escalation_cards`, `compliance_checklist`) and splits contiguous runs (`archetype_runs`, lines 210–215).
4. **Pagination:** `_paginate_requirements()` (`paginator.py:114-136`) greedily packs each archetype run until `len(current) >= max_requirements_per_slide` (default `5`) **or** `current_chars + req_chars > max_chars_per_slide` (default `1600`, computed by `_requirement_char_count()`).
5. **Slide title assignment:** Lines 227–232 assign `slide_title = f"{module.module_id}: {module.module_title}"` (or with ` (Part {part_index} of {total_parts})`). `compiler.py:202-204` strips `M0X: ` in external prompts.
6. **Layout hint assignment:** `_select_primary_presentation_hint()` (`paginator.py:154-161`) picks the mode of `req.presentation` in that slide chunk (ties broken by first occurrence).
7. **Annexures:** Appended after `M07` in chunks of `max_annexures_per_slide=5`, titled `Annexures & Reference Forms` (+ `(Part X of N)`).

### 10.2 Slide Plan Generated on Archived `SOP-ENG-047` `SOURCE_INVENTORY.json` (Current Codebase)

Running `run_deterministic_prompt_stages(pkg, Settings(_env_file=None))` in memory on `SOURCE_INVENTORY.json` yields **20 slides** (35,183 chars, `traceability_passed=True`):

- **Slide 1:** Title & Document Control
- **Slide 2 (`M01` Part 1/6):** `Covered Equipment, Tools & Approved Spares` | `two_column_scope` / `checklist` | `M01-REQ-001..002` (Purpose, Scope)
- **Slide 3 (`M01` Part 2/6):** `Covered Equipment, Tools & Approved Spares` | `compliance_checklist` / `checklist` | `M01-REQ-003..007` (5 Definitions)
- **Slide 4 (`M01` Part 3/6):** `Covered Equipment, Tools & Approved Spares` | `compliance_checklist` / `checklist` | `M01-REQ-008` (Section 5.0 lead-in — 1 item)
- **Slide 5 (`M01` Part 4/6):** `Covered Equipment, Tools & Approved Spares` | `data_table` / `table` | `M01-REQ-009..012` (4 table rows; 5th row overflows 1,600 chars)
- **Slide 6 (`M01` Part 5/6):** `Covered Equipment, Tools & Approved Spares` | `data_table` / `table` | `M01-REQ-013` (1 orphan table row)
- **Slide 7 (`M01` Part 6/6):** `Covered Equipment, Tools & Approved Spares` | `compliance_checklist` / `checklist` | `M01-REQ-014` (References — 1 item)
- **Slide 8 (`M02` Single):** `Safety, Energy Isolation (LOTO) & Work Permits` | `warning_plus_controls` / `warning_callout` | `M02-REQ-001..005`
- **Slide 9 (`M03` Single):** `Pre-Maintenance Checks & Status Tagging` | `numbered_steps` / `checklist` | `M03-REQ-001..005`
- **Slide 10 (`M04` Part 1/2):** `Routine Inspection, Maintenance & Handover Sequence` | `numbered_steps` / `step_sequence` | `M04-REQ-001..005` (mixes §7.2.1 steps 1–4 + §7.2.2 step 5)
- **Slide 11 (`M04` Part 2/2):** `Routine Inspection, Maintenance & Handover Sequence` | `numbered_steps` / `step_sequence` | `M04-REQ-006..008`
- **Slide 12 (`M05` Part 1/4):** `PM Frequencies, Tolerances & Grace Windows` | `compliance_checklist` / `checklist` | `M05-REQ-001` (Section 7.3 lead-in — 1 item)
- **Slides 13–15 (`M05` Parts 2–4/4):** `PM Frequencies, Tolerances & Grace Windows` | `data_table` / `table` | `M05-REQ-002..004`, `005..007`, `008..009`
- **Slides 16–17 (`M06` Parts 1–2/2):** `Breakdowns, Overdue PM & Requalification Escalation` | `escalation_cards` / `decision_flowchart` | `M06-REQ-001..003`, `004..005`
- **Slide 18 (`M07` Part 1/2):** `Maintenance Records, Logs & Archival` | `role_grid` / `checklist` | `M07-REQ-001..004` (Section 3.0 Responsibilities!)
- **Slide 19 (`M07` Part 2/2):** `Maintenance Records, Logs & Archival` | `compliance_checklist` / `checklist` | `M07-REQ-005..008` (Section 7.5 Documentation/Archival)
- **Slide 20:** `Annexures & Reference Forms` | `FORM-ENG-047-A`, `FORM-ENG-047-B`

*(Explanation of 19-slide vs. 20-slide difference: When `M01`'s 5-row equipment table fits on 1 slide instead of spilling `M01-REQ-013` over the 1,600-char cap—e.g. under `mapper.py` extraction or before `max_chars_per_slide`—`M01` spans Slides 2–6 (5 slides), Slide 12 falls inside `M05`, Slide 17 is `M07 Part 1 of 2` Responsibilities, Slide 18 is `M07 Part 2 of 2`, and Slide 19 is Annexures = **19 slides**.)*

### 10.3 Exact Root Causes of All 5 Observed Slide Planning Issues

1. **Slides 2–6 titled `Covered Equipment, Tools & Approved Spares`:**
   - `t05_07_maintenance.json:48` defines `M01.module_title = "Covered Equipment, Tools & Approved Spares"`.
   - `mapper.py` & `pdf_inventory.py` place Purpose, Scope, Definitions, Equipment, and References into `M01`.
   - `paginator.py:227-232` unconditionally sets `slide_title` from `module.module_title` (ignoring `group_labels` and `source.section`).
2. **Slide 17 (Responsibilities) titled `Maintenance Records, Logs & Archival`:**
   - `t05_07_maintenance.json:218` defines `M07.module_title = "Maintenance Records, Logs & Archival"`.
   - `mapper.py:88,375,558` and `pdf_inventory.py:107-108` route `3.0 Responsibilities` into `M07`.
   - `paginator.py:93-94` explicitly detects `M07` + `responsibilit*|roles?` to set `slide_archetype = "role_grid"`, **proving the paginator knows the slide contains roles**, yet lines 227–232 still overwrite the title with `M07.module_title`.
3. **Duplicate requirements on Slide 12:**
   - `paginator.py` has **zero** duplicate detection.
   - When the `/generate-prompt` path runs `mapper.py`, lines 1413–1433 append both `llm_requirements` and deterministic `_build_table_row_requirements()`, and line 1544 runs `reconcile_source_requirements()`. Any LLM-paraphrased §7.3 table row that fails `_llm_requirement_duplicates_table_row()` (exact ordered token match) or `SequenceMatcher >= 0.82` survives alongside the deterministic table row in `M05` (confirmed historically in [`docs/PHASE_7_REQUIREMENT_RECONCILIATION.md:25-32`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/docs/PHASE_7_REQUIREMENT_RECONCILIATION.md#L25-L32) and [`docs/CONTENT_COMPOSITION_REVIEW.md:11`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/docs/CONTENT_COMPOSITION_REVIEW.md#L11)).
4. **Max 5 requirements per slide regardless of content length:**
   - Hardcoded in `Settings.max_requirements_per_slide = 5` (`src/core/config.py:34`) and `build_slide_plan(..., max_requirements_per_slide=5)` (`paginator.py:126,185`). Even with `max_chars_per_slide=1600`, there is no physical layout/font/table-dimension/whitespace calculation (`paginator.py` never imports `line_count` or `row_height` from `src/ppt_builder/layouts.py`).
5. **Contradictory Archetype vs. Layout Directives & Missing Title Validation:**
   - In `SOP-ENG-047`, Slide 2 has `two_column_scope` vs `checklist`; Slide 9 has `numbered_steps` vs `checklist`; Slides 16–17 have `escalation_cards` vs `decision_flowchart`; Slide 18 has `role_grid` vs `checklist`. Guardrails #5 and #6 in `ppt_prompt_template.md:34-35` command the generator to honor *both*.
   - No validator checks whether `slide_title` matches `group_labels` or requirement contents.

---

## 11. Complete Prompt Generation Logic

- **Entry Point:** `run_deterministic_prompt_stages()` ([`src/api/main.py:203-234`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/api/main.py#L203-L234)) → `compile_powerpoint_prompt()` ([`src/prompt_engine/compiler.py:275-386`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/compiler.py#L275-L386)).
- **Template:** [`templates/prompts/ppt_prompt_template.md`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/templates/prompts/ppt_prompt_template.md) (106 lines; no separate system/user prompt split—single Markdown prompt document).
- **Dynamic Placeholders:**
  - Header/Title: `{{SOP_ID}}`, `{{SOP_TITLE}}`, `{{SOP_VERSION}}`, `{{EFFECTIVE_DATE}}`, `{{DEPARTMENT}}`, `{{CLASSIFICATION_HEADER_LINE}}`, `{{TRAINING_RIGOR_HEADER_LINE}}`, `{{APPROVAL_STATUS}}`, `{{WATERMARK_HEADER_LINE}}`, `{{SOURCE_PDF_HEADER_LINE}}`, `{{TOTAL_SLIDES}}`, `{{TITLE_SUBTITLE}}`, `{{TITLE_WATERMARK_LINE}}`, `{{APPROVED_BY}}`, `{{DOCUMENT_REFERENCE_LINE}}`.
  - Module Loop: `{{SLIDE_NUMBER}}`, `{{SLIDE_TITLE}}`, `{{MODULE_METADATA_LINE}}`, `{{SLIDE_ARCHETYPE}}`, `{{PART_INDICATOR}}`, `{{GROUP_LABELS}}`, `{{PRIMARY_PRESENTATION_HINT}}`, `{{SLIDE_WATERMARK_LINE}}`, `{{VISUAL_ASSET_REFS}}`, `{{REQUIREMENTS_BULLET_BLOCK}}`, `{{FOOTER_CITATION}}`.
  - Annexure Loop: `{{SLIDE_NUMBER}}`, `{{SLIDE_TITLE}}`, `{{PART_INDICATOR}}`, `{{ANNEXURE_WATERMARK_LINE}}`, `{{ANNEXURES_BULLET_BLOCK}}`, `{{FOOTER_CITATION}}`.
- **Two Compilation Modes:**
  1. `include_internal_traceability=True`: retains `req_id`, `Module: M0X`, `source_sha256`, `training_rigor`, `[REQ_ID | section | page]` for Stage 4 audit.
  2. `include_internal_traceability=False`: strips `M0X: ` title prefix, hides `req_id`s, renders `data_table` slides as Markdown pipe tables (`format_markdown_requirement_table()`), renders `two_column_scope` as `Purpose & Applicability`, `numbered_steps` as `1. **Requirement:** ...`, `role_grid` as `- **{req.group_label}:** ...`.
- **Hardcoded Anti-Summarization & Visibility Directives:**
  - All directives in `ppt_prompt_template.md:26-55` are **hardcoded** static template text (except Guardrail #4 watermark text, swapped dynamically at `compiler.py:311-322`):
    - Line 30: *"Never invent, extrapolate, or paraphrase away quantitative limits."*
    - Line 45: *"Keep all required wording, limits, conditions, exceptions, and source section/page citations visible; never replace them with an image, shorten them, or move them into hidden content or speaker notes."*
    - Line 46: *"Keep all required content visible in the deck; do not omit details to make a slide look simpler."*
    - Line 54: *"Preserve the supplied wording and source section/page traceability without summarizing, omitting, or changing meaning."*
  - **Impact on Training Decks:** Combined with verbatim `req.statement` injection, these rules force external generators (like Gamma) to fit entire regulatory paragraphs visibly onto each slide without synthesizing operator-friendly bullets or offloading reference details into notes.

---

## 12. Gamma Integration or Manual Generation Workflow

- **Confirmed Evidence — No Gamma Integration Exists:** Searching all `.py`, `.md`, and `.json` files in `src/`, `templates/`, `docs/`, and `tests/` found **zero** references to Gamma, Gamma API endpoints, Gamma themes, or Gamma export settings.
- **Actual External Submission Mechanism:** `ExternalPPTAPIClient` ([`src/adapters/ppt_api_client.py:71-169`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/adapters/ppt_api_client.py#L71-L169)) sends an HTTP POST to `Settings.ppt_api_url` with Bearer `Settings.ppt_api_key` and JSON `PPTGenerationRequest` (`sop_id`, `sop_title`, `subcategory_code`, `total_slides`, `watermark_banner`, `prompt_markdown`, `fetch_images=False`, `visual_assets`). No prompt size check is performed.
- **Manual Gamma Workflow:** Users download `*_POWERPOINT_TRAINING_PROMPT.md` from the React workbench or `/api/v1/sops/generate-prompt/markdown`, and manually paste it into Gamma AI. No recommended Gamma UI settings are documented in the repository.
- **Investigation of 19 Requested Slides vs. 11-Page Gamma PDF:**
  - **Limitation:** Neither the 19-slide `SOP-ENG-047_POWERPOINT_TRAINING_PROMPT.md` nor the 11-page Gamma PDF is present in the workspace.
  - **Confirmed Prompt-Side Causes Contributing to Card Consolidation/Omission:**
    1. **Prompt size:** The compiled `SOP-ENG-047` prompt is **35,183 characters** (excluding any inline tables/markdown formatting overhead), easily triggering generative card-count compression or token condensation in external tools.
    2. **Repeated identical slide titles:** Slides 2–6 (or 2–7) share `Covered Equipment, Tools & Approved Spares (Part X of N)`, and M05 slides share `PM Frequencies, Tolerances & Grace Windows (Part X of N)`, encouraging Gamma to merge identically titled consecutive slides.
    3. **Sparse 1-item slides:** Slide 4 (`M01-REQ-008`, 1 sentence) and Slide 12 (`M05-REQ-001`, 1 sentence) are standalone 1-requirement lead-in slides that Gamma frequently merges into adjacent tables/lists.
    4. **No slide-level `---` card delimiters:** `ppt_prompt_template.md` uses `---` only around Section 2, not between `### Slide N` blocks, so Gamma's parser treats Section 3 as continuous Markdown rather than hard card boundaries.
    5. **Conflicting directives:** Prompt simultaneously forbids shortening/omitting (`ppt_prompt_template.md:45`), requires 16:9 uncluttered visuals (`43,49`), forbids filler slides (`37`), and mixes `Slide Archetype` vs `Presentation Layout`.
  - **Unverified (Requires Gamma PDF & UI Settings):** Which specific slides Gamma merged, omitted, or truncated, and whether Gamma was run in *Condense* vs *Preserve this exact text* mode or with an explicit card-count cap.

---

## 13. Comparison of Original SOP, JSON, Prompt, and Final Presentation

Comparison performed across [`samples/input_sops/SOP_ENG_047(T05-07).pdf`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/samples/input_sops/SOP_ENG_047(T05-07).pdf) (7 pages), archived [`SOURCE_INVENTORY.json`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/samples/output/actual_ppt/SOP-ENG-047/runs/3a379e063d78468fbe7fb14637734c21/SOURCE_INVENTORY.json), and the compiled 20-slide `POWERPOINT_TRAINING_PROMPT.md` generated in memory. *(The 11-page Gamma PDF and any exported Gamma PPTX are unavailable in this workspace.)*

| SOP Item | Original PDF | Intermediate JSON (`SOURCE_INVENTORY.json`) | Compiled Prompt (In-Memory 20-Slide Run) | First Discrepancy Stage & Finding |
| :--- | :--- | :--- | :--- | :--- |
| **15-min no-load trial run** | §7.2.2 step 6 (p. 4), §7.3 (p. 5), §7.4 (p. 5) | `M04-REQ-006`, `M05-REQ-009`, `M06-REQ-003` (`15-minute`) | Present 6× across Slides 11, 15, 16 | **No loss** in JSON/Prompt (though duplicated conceptually across M04/M05/M06) |
| **Bearing temp ≤ 65 °C** | §7.2.2 (p. 4), §7.3 (p. 5), §7.4 (`exceeds 65 °C`, p. 5) | `M04-REQ-006`, `M05-REQ-009` (`≤ 65 °C`), `M06-REQ-003` (`65 °C`) | Present 8× across Slides 11, 15, 16 | **No loss** in JSON/Prompt |
| **PM frequencies & grace windows** | §7.3 table (p. 4–5): Daily 0d, 30d ±5d, 90d ±10d, 180/365d ±15d | `M05-REQ-002..005` (`180` in `statement`, omitted from `verbatim_limits`); `M06-REQ-001` (`±5`, `±10` omitted from `verbatim_limits`) | Full wording in table/text on Slides 13, 14, 16 | **Stage 2 (`QUANTITY_RE`):** `180`, `±5`, `±10` missing from `verbatim_limits[]` (only `365 calendar days` & `±15 calendar days` captured because intermediate numbers lacked adjacent units) |
| **Interlock ≤ 2 seconds** | §7.3 (p. 4), §7.4 (p. 5) | `M05-REQ-002` (`≤ 2 seconds`), `M06-REQ-003` (`2 seconds`) | Present 4× on Slides 13, 16 | **No loss** in JSON/Prompt |
| **CAPA escalation (3+ breakdowns / 90d)** | §7.4 (p. 5) | `M06-REQ-005` (`verbatim_limits: ["90-day"]`, `3` not in `verbatim_limits`) | Present on Slide 17 | **Stage 2:** count `3` remains in `statement`, omitted from `verbatim_limits[]` |
| **History Card: same shift vs. 24h verification** | §7.5 (p. 5): History Card `on the same shift`; §3.0 (p. 1) & §7.5 (p. 6): Supervisor review `within 24 hours` | `M07-REQ-006` (`same shift`), `M07-REQ-002` & `M07-REQ-007` (`within 24 hours`) | Distinct on Slide 18 (`24h`) and Slide 19 (`same shift` + `24h`) | **No loss** in JSON/Prompt (`same shift` omitted from `verbatim_limits[]` because `_SCHEDULE` in `requirement_text.py` wasn't matched by `QUANTITY_RE`) |
| **Record retention** | §7.5 (p. 6): `minimum of 7 years, or 1 year past equipment retirement` | `M07-REQ-008` (`["minimum of 7 years", "1 year"]`) | Present on Slide 19 | **No loss** in JSON/Prompt |
| **Annexures & `"no abnormal noise"`** | p. 6 `Annexure 1 — FORM-ENG-047-A: Equipment Routine Preventive Maintenance Checklist (Blank Form)` (Step 7: `≤ 65 °C; no abnormal noise`); p. 7 `Annexure 2 — FORM-ENG-047-B: Equipment Maintenance History Card (Blank Log Template)` | `FORM-ENG-047-A` title truncated to `"Equipment Routine Preventive Maintenance"`; `FORM-ENG-047-B` title truncated to `"Equipment Maintenance History Card (Blank"`; `"no abnormal noise"` absent from JSON | Slide 20 shows truncated annexure titles & generic `"Original source reference"` purpose; `"no abnormal noise"` absent | **Stage 1 (`parser.py:839,1092`):** wrapped annexure headings only joined when line 1 ends with `-`, truncating both titles. **Stage 2:** blank form rows intentionally excluded from `modules` (`collect_annexure_criteria()` exists only for Direct PPTX) |

---

## 14. Confirmed Root Causes for Both Reported Issues

### Issue 1: Full SOP Paragraphs / Non-Training-Oriented Prompt Content
1. **No Content Selection or Condensing in `src/prompt_engine/`:** `evaluate_eligibility()` only checks approval & `include_in_ppt` (default `True` for all 54 requirements). `src/prompt_engine/` ignores `src/ppt_builder/instructional_designer.py` (`classify_content` A/B/C) and `operational_wording.py`.
2. **Verbatim Extraction & Reconciliation:** `mapper.py:63` forbids rewriting prose into training language; `reconcile_source_requirements()` (`mapper.py:1645`) overwrites shortened statements with full `obligation.text` and injects full §4.0 Definitions and §8.0 References into `M01`.
3. **Hardcoded Anti-Summarization Guardrails:** `templates/prompts/ppt_prompt_template.md:30,45,54` forbids summarizing, shortening, or moving details to speaker notes.
4. **Gate Enforces Verbatim Substring Presence:** `validate_external_prompt_content()` (`traceability_gate.py:285`) raises `EXTERNAL_REQUIREMENT_MISSING` if `req.statement not in section_3`.

### Issue 2: Broken Slide Planning, Titles, Grouping, Duplicates & Density
1. **Identical Module Titles on Slides 2–6 and Misnamed Slide 17:** `paginator.py:227-232` hardcodes `slide_title` from `module.module_title` (`t05_07_maintenance.json:48,218`), while Stage 2 routes Purpose, Scope, Definitions, Equipment, and References to `M01` and Responsibilities + Records to `M07`. Even though `_classify_requirement_archetype()` detects `M07` responsibilities (`role_grid`), `slide_title` ignores it.
2. **Duplicate Requirements on Slide 12:** `mapper.py:1413-1433` retains both LLM-extracted requirements and `_build_table_row_requirements()` whenever LLM phrasing differs slightly from exact ordered tokens; `paginator.py` has no duplicate detector.
3. **Rigid 5-Requirement / 1,600-Char Pagination:** `Settings.max_requirements_per_slide=5` + hardcoded `max_chars_per_slide=1600` ignores rendered height, font size, table dimensions, and topic/section boundaries, creating 1-item sparse slides (Slides 4, 6, 12) and mixed-section slides (Slide 10).
4. **Archetype vs. Layout Contradictions:** `slide_archetype` and `primary_presentation_hint` are computed independently (`paginator.py:77-97` vs `154-161`) and both are mandated in `ppt_prompt_template.md:34-35`.

---

## 15. Existing Validation and Test Results

### 15.1 Automated Validation Coverage Matrix

| Validation Target | Prompt Engine Path | Direct PPTX Path (`src/ppt_builder/`) |
| :--- | :--- | :--- |
| SOP Extraction Accuracy / Coverage / Numerical Limits | **Implemented:** `validate_source_grounding()` (`source_grounding_gate.py`) | **Implemented:** `validate_source_grounding()` (strict mode + sequence check) |
| Important Point Selection / Training Quality | **Missing** | **Implemented:** `verify_point()`, `validate_teaching_units()` |
| Duplicate Detection | **Missing** (partial in `mapper.py` only) | **Implemented:** exact alias deduplication (`composition.py:254-257`) |
| Slide Title & Content Consistency | **Missing** | **Partial:** topic titles from fixed `_LESSON_TITLES` |
| Module Grouping & Slide Count | **Partial:** `SLIDE_COUNT_MISMATCH` checks `len(slide_blocks) == slide_plan.total_slides` only | **Implemented:** `validate_saved_deck()` (`final_pptx.py`) |
| Source Traceability & No-Question Rule | **Implemented:** `enforce_traceability_gate()`, `enforce_external_prompt_gate()` | **Implemented:** `enforce_no_question_rule()`, `validate_saved_deck()` |
| Layout / Visual Readability / Gamma Output | **Missing** (natural-language prompt only; zero Gamma output checks) | **Implemented:** `validate_layout()` (`validation.py`), `inspect_rendered_deck()` (`pptx_render.py`, LibreOffice) |

### 15.2 Local `pytest` Runs Executed During This Investigation

- **Environment Note:** The checked-in `.venv` points to a non-existent author Python path (`C:\Users\Sai Kishore\AppData\Local\Programs\Python\Python311\python.exe`), so local tests were run using system **Python 3.13.4** (`pydantic 2.13.4`, `pytest`, `pymupdf`) with `-p no:cacheprovider`, making zero paid API calls.
- **Core Prompt Engine, Schemas, Grounding, API, Video & Assessment Suites — ALL PASSED:**
  - `python -m pytest -q -p no:cacheprovider tests/test_schemas.py tests/test_paginator.py tests/test_prompt_engine.py tests/test_traceability_gate.py tests/test_source_completeness.py tests/test_api.py tests/test_video_prompt.py` → **91 passed in 1.36s** (0 failed, 0 skipped).
  - `python -m pytest -q --tb=short -p no:cacheprovider tests/test_assessment.py` → **6 passed in 0.63s** (0 failed, 0 skipped).
- **Environment-Sensitive Ingestion / First-Stage / Direct-Builder Suites (Python 3.13.4 mismatches):**
  - `tests/test_ingestion.py` + `tests/test_first_stage.py` (within the 9-file run): **167 passed, 2 failed** (`test_real_sop_wh_082_pdf_sections_tables_and_annexure_titles` failed with `equipment.tables == []` under Python 3.13's PyMuPDF version; `test_call_structured_completion_retries_on_429_and_recovers` failed with `ModuleNotFoundError: No module named 'instructor.v2'`).
  - `tests/test_training_designer.py`: failed on `SourceInventoryError` in `pdf_inventory._header()` because Python 3.13's PyMuPDF `find_tables()` did not extract the cover Document Control table as expected.

---

## 16. Missing Functionality (Prompt Engine Path)

1. **Topic-Level / Slide-Level Title Generation** (derived from `group_label` / `source.section`, not `module.module_title`).
2. **Operational vs. Administrative Content Separation** (isolating Purpose/Scope, Definitions, References, and Roles from Equipment & Records).
3. **Important Point Identification & Content Prioritization** (A/B/C classification or `training_rigor` / criticality / complexity weighting).
4. **Concise Instructional Transformation** (rewriting dense SOP prose into scannable learning points while preserving exact limits/exceptions and keeping full SOP text in traceability/notes or reference annex).
5. **Cross-Extractor / Slide-Level Duplicate Detection** (eliminating overlapping LLM + deterministic table rows and cross-section repeats).
6. **Cohesive Topic-Boundary & Density-Aware Pagination** (respecting topic boundaries, table dimensions, word density, and eliminating 1-item sparse orphan slides).
7. **Unified Archetype & Layout Directives** (eliminating contradictions between `Slide Archetype` and `Presentation Layout`).
8. **Gamma AI Integration or Gamma-Compatible Card Delimiters / Post-Generation Validation** (currently no API integration, no card-delimiter standard, and no output check).

---

## 17. Recommended Correction Points (Without Implementation)

1. **Stage 2 / Intermediate JSON Ownership (`src/first_stage/mapper.py`, `pdf_inventory.py`, `src/core/schemas.py`):**
   - Separate Responsibilities (`3.0`), Purpose/Scope (`1.0`/`2.0`), Definitions (`4.0`), and References (`8.0`) via metadata/lesson tags or sidecar fields without breaking `T05` `M01`–`M07` backward compatibility, and tighten LLM-vs-table-row deduplication in `mapper.py:651-674,1048-1146`.
   - Fix wrapped annexure heading continuation in `src/ingestion/parser.py:839,1092`.
2. **Slide Planning & Title Generation (`src/prompt_engine/paginator.py`):**
   - Replace module-title stamping (`paginator.py:227-232`) with topic/section-derived slide titles (e.g., using `group_labels` / `source.section`, separating Roles from Records and Definitions/References from Equipment).
   - Break pagination cleanly on topic/section boundaries rather than merging unrelated `group_label`s up to 5 items; replace pure `5-item / 1600-char` greediness with archetype-aware density/table sizing and deduplication.
   - Reconcile `_classify_requirement_archetype()` with `_select_primary_presentation_hint()` so slides never receive contradictory layout directives.
3. **Instructional Content Transformation & Prompt Compilation (`src/prompt_engine/compiler.py`, `templates/prompts/ppt_prompt_template.md`, `src/validation/traceability_gate.py`):**
   - Bridge the verified instructional classification/compaction capabilities already built in `src/ppt_builder/composition.py` + `instructional_designer.py` into `src/prompt_engine/` (or a shared layer) so visible slide bullets are concise while full verbatim SOP text and `req_id`s remain preserved in speaker notes or a separate traceability block.
   - Update `ppt_prompt_template.md` and `validate_external_prompt_content()` (`traceability_gate.py:285`) together so the gate validates preserved limits, exceptions, citations, and verified concise teaching points rather than requiring every raw SOP paragraph substring verbatim on the slide face.
   - Add explicit Gamma-friendly slide break markers (e.g., `---` between slides) if manual Gamma pasting remains the target workflow.

---

## 18. Relevant Code Snippets with File Paths and Line Numbers

### 18.1 Module Title Overwriting & Contradictory Archetype/Hint (`src/prompt_engine/paginator.py:77-97, 209-251`)
```python
def _classify_requirement_archetype(
    module_id: ModuleID,
    req: RequirementItem,
) -> SlideArchetype:
    fields = _parse_table_fields(req.statement) if req.presentation == "table" else []
    if fields:
        return "data_table"
    scope_context = f"{req.group_label} {req.source.section}"
    if module_id == "M01" and re.search(r"\b(?:purpose|scope|applicability)\b", scope_context, re.I):
        return "two_column_scope"
    if module_id == "M02":
        return "warning_plus_controls"
    if module_id in {"M03", "M04"}:
        return "numbered_steps"
    if module_id == "M07" and re.search(r"\b(?:responsibilit\w*|roles?)\b", scope_context, re.I):
        return "role_grid"
    ...
```
```python
        for part_index, (archetype, chunk) in enumerate(chunks_with_archetypes, start=1):
            if total_parts == 1:
                slide_title = f"{module.module_id}: {module.module_title}"
                part_indicator = "Single Slide"
            else:
                slide_title = f"{module.module_id}: {module.module_title} (Part {part_index} of {total_parts})"
                part_indicator = f"Part {part_index} of {total_parts}"
```

### 18.2 Injecting References & Definitions into `M01` (`src/first_stage/mapper.py:1566-1601`)
```python
        if (_is_reference_section(chunk.section_number, chunk.section_title)
                and _is_non_operational_reference_chunk(chunk) and not chunk.tables):
            ...
                add("M01", RequirementItem(
                    req_id="pending", group_label="Source references", statement=text, ...
        for page, term, definition in definition_entries(chunk):
            ...
            add("M01", RequirementItem(
                req_id="pending", group_label=term, statement=definition, ...
```

### 18.3 Anti-Summarization Rules & External Verbatim Gate (`templates/prompts/ppt_prompt_template.md:45` & `src/validation/traceability_gate.py:285-291`)
```markdown
- Visuals must complement the complete, readable requirement text. Keep all required wording, limits, conditions, exceptions, and source section/page citations visible; never replace them with an image, shorten them, or move them into hidden content or speaker notes. Arrange visuals beside or around the full text using clear layouts.
```
```python
        if req.req_id not in table_req_ids and req.statement not in section_3:
            violations.append(
                GateViolation(
                    code="EXTERNAL_REQUIREMENT_MISSING",
                    message=f"Requirement content for '{req.req_id}' is missing from the external prompt.",
                )
            )
```

---

## 19. Unknowns, Blockers, and Information Requiring Further Verification

1. **Missing 19-Slide Prompt & 11-Page Gamma PDF:** Neither the exact 19-slide `SOP-ENG-047_POWERPOINT_TRAINING_PROMPT.md` nor the 11-page Gamma-generated PDF exists in this workspace. Exact slide-by-slide mapping of which slides Gamma merged, omitted, or altered (including whether `"on the same shift"` vs `"within 24 hours"` was conflated inside Gamma) cannot be verified without those two files.
2. **Gamma UI Settings Used:** Because Gamma is not integrated in code, the generation mode (*Generate* vs *Condense* vs *Preserve*), card-split option (*Freeform* vs *Card-by-card*), theme, and requested card count used during the manual Gamma run are unknown.
3. **External PPT API Provider (`PPT_API_URL`):** No target URL, API contract, or provider documentation exists in the workspace (`.env.example` leaves `PPT_API_URL=` and `PPT_API_KEY=` blank); only the outbound `PPTGenerationRequest` schema in `src/adapters/ppt_api_client.py` is confirmed.
4. **Live `mapper.py` Output on `SOP-ENG-047`:** Because no live LLM calls were run (per investigation constraints) and no `mapper.py`-produced `SOP-ENG-047_intermediate.json` is stored locally, the exact count of duplicate §7.3 requirements produced by `mapper.py` on `SOP-ENG-047` is inferred from `docs/PHASE_7_REQUIREMENT_RECONCILIATION.md` and `mapper.py` code inspection rather than observed directly from a saved JSON.
5. **`.venv` Python 3.11 Environment:** The local `.venv` references `C:\Users\Sai Kishore\...` and could not execute; PyMuPDF table detection and `instructor.v2` tests need verification inside a working Python 3.11 environment matching the original `pyproject.toml` lock environment.
