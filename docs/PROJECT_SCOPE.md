# PROJECT_SCOPE.md — SOP-to-PPT Engine (Phase 1 POC)

## 1. Objective

The **SOP-to-PPT Engine** converts approved Pharmaceutical and Life Sciences Standard Operating Procedure (SOP) PDFs of any length (10 to 180+ pages) into:

1. A validated, source-traceable **Intermediate JSON Package** conforming to the `T05` 7-module contract.
2. A deterministically compiled, slide-by-slide PowerPoint generation prompt (`POWERPOINT_TRAINING_PROMPT.md`) ready for an external PPT generation API.
3. A Colossyan video prompt (`COLOSSYAN_VIDEO_PROMPT.md`) compiled in parallel from the same validated `IntermediateJSONPackage` and `SlidePlan`, with scene-by-scene narration, on-screen visual cues, exact limits, exceptions, and source citations.
4. When requested, a separate draft-only SOP assessment package generated from the same validated Intermediate JSON Package.
5. An editable PowerPoint deck rendered directly with `python-pptx` from a validated Intermediate JSON Package and its shared slide plan.

---

## 2. Phase 1 POC In-Scope

| Area | Phase 1 Deliverable |
| :--- | :--- |
| **Input Documents** | Approved Pharma/Life Sciences SOP PDFs (10 to 180+ pages), parsed with PyMuPDF (`pdf_reader`) by default; Docling remains a selectable alternative. |
| **Active Category** | `C05` / `T05` — **Manufacturing and Laboratory** |
| **Active Subcategories** | All eight `T05` subcategories: `T05-01` through `T05-08` |
| **Intermediate Representation** | Validated `T05` Intermediate JSON Package (`M01`–`M07` modules, `annexures[]`, `visual_asset_manifest[]`, `warnings[]`). |
| **Prompt Compilation** | Deterministic compilation of `POWERPOINT_TRAINING_PROMPT.md` with elastic pagination (max 5 requirements per slide) and full source traceability. |
| **Direct PPTX Export** | Editable title, requirement, procedure, technical table, warning, and annexure slides generated locally. Includes exact eligible SOP content, source citations, and a report for unavailable referenced visuals. |
| **Phase 8 Employee Training** | An optional direct-deck training plan classifies eligible content and uses source-verified teaching points. Essential actions, conditions, limits, and citations remain visible and complete. Background excerpts and supporting material retain their full source records in the review bundle. Concise, Balanced, and Comprehensive modes use elastic pagination. Optional structured AI advice remains subject to deterministic verification and SME/QA review. |
| **Professional Direct PPTX Layouts** | Corporate 16:9 theme, content-specific editable layouts, linear flowcharts from ordered procedure requirements, and automated layout and content checks. |
| **End-to-End PPTX Review** | Upload a PDF in the React workbench, generate direct PPTX, and download final-file validation and traceability reports. Optional LibreOffice previews support manual review. Automated validation does not approve training for release. |
| **Source Completeness** | Check binding source clauses against eligible extraction by section and page. Distinguish automated pass, review required, and confirmed failure before releasing training output. |
| **Video Prompt** | `COLOSSYAN_VIDEO_PROMPT.md` compiled from the same validated package and `SlidePlan`; optional constrained narration LLM, deterministic compilation, and fail-closed video-prompt validation. |
| **Output Target** | PowerPoint prompt generation (`POWERPOINT_TRAINING_PROMPT.md`) and external PPT API delivery via `httpx`, plus Colossyan-ready video prompt generation (`COLOSSYAN_VIDEO_PROMPT.md`). |
| **Separate Assessment** | Optional assessment blueprint, learner quiz, answer key, authoring prompt, and validation report generated independently from the validated package; draft-only pending SME/QA review. |
| **GxP Safety Controls** | Fail-closed eligibility gating (or explicit `NOT APPROVED / INTERNAL REVIEW` draft mode), zero data loss verification, and strict enforcement of the **No-Question Rule**. |

---

## 3. Explicitly Out of Scope / Deferred (Post-Phase 1)

The following capabilities MUST NOT be designed into or implemented during Phase 1:

- **Automated Video Rendering / Media API Submission:** Rendering video, creating media assets, or submitting video jobs to Colossyan or another media API. Phase 1 produces a text prompt only.
- **LMS Publishing:** SCORM/xAPI packaging or direct Learning Management System integration.
- **Employee / Role Mapping:** HRIS sync, curriculum assignment, or training matrix mapping.
- **Assessment in PPT:** Quizzes, knowledge checks, polls, reflection questions, and assessment slides remain prohibited in the PPT prompt, PPT API payload, and direct PPTX. A separate draft-only assessment feature is in scope; it does not track employee completion or release assessments automatically.
- **Advanced Direct PPTX Design:** Phase 1 defers animation. Phase 6 supports an optional local Windows desktop animation step for generated review decks. General-purpose automatic visual-region detection remains deferred.
- **Other SOP Categories:** Categories outside `T05-01` through `T05-08` (e.g., clinical, pharmacovigilance, or IT/CSV).

The requested Phase 2.1 voice workbench provides local narration and downloadable audio as a
separate workflow, using text, narration JSON, or a slide blueprint. Approved SOP packages can
enter through the existing eligibility gate and deterministic slide planner.

---

## 4. Active Subcategory Classification Boundaries (`C05` / `T05`)

Uploaded SOPs are automatically classified into exactly one of the following supported subcategories. Use the SOP's primary procedure scope, not incidental references, to choose the category. If the SOP is outside these categories or evidence is ambiguous, classification fails closed.

| Code | Subcategory | Representative SOP topics |
| :--- | :--- | :--- |
| `T05-01` | Equipment Operation | Centrifuge operation, incubator operation, autoclave operation |
| `T05-02` | Equipment Cleaning and Disinfection | Laboratory equipment cleaning, glassware cleaning, equipment sanitization |
| `T05-03` | Laboratory Testing and Analysis | Sample testing, analytical testing, reagent preparation |
| `T05-04` | Sample Collection and Handling | Sample collection, sample preparation, sample transportation |
| `T05-05` | Manufacturing and Production Operations | Batch manufacturing, material dispensing, mixing, granulation |
| `T05-06` | Production and Laboratory Area Cleaning | Cleanroom cleaning, production area cleaning, laboratory housekeeping |
| `T05-07` | Equipment Routine Maintenance | Equipment inspection, routine maintenance, equipment checks |
| `T05-08` | Material and Product Handling | Raw material handling, material transfer, product handling |

### 4.1 Classification Disambiguation

- `T05-01` covers routine operation of equipment; `T05-07` covers inspection and routine maintenance; `T05-02` covers dedicated equipment cleaning and disinfection.
- `T05-06` covers cleaning production/laboratory areas and cleanrooms; `T05-02` covers cleaning equipment and glassware.
- `T05-03` covers laboratory testing, analytical methods, and reagent preparation; `T05-04` covers collecting, preparing, and transporting samples as samples.
- `T05-05` covers manufacturing execution such as dispensing, mixing, and granulation; `T05-08` covers receiving, staging, storage, transfer, and handling of materials or products outside manufacturing execution.
- When an SOP contains multiple activities, classify by its primary controlled procedure. Do not classify from a secondary reference alone. If no single primary category can be supported confidently, reject as ambiguous rather than guessing.

---

## 5. Phase 1 Definition of Done (DoD)

Phase 1 is complete only when all criteria below are satisfied:

1. **Contract Compliance:** Pydantic v2 schemas in `src/core/schemas.py` strictly enforce `docs/T05_JSON_CONTRACTS.md` and validate one category template for each of `T05-01` through `T05-08`.
2. **Single Parsing Boundary:** `src/ingestion/` and `src/first_stage/` exclusively handle PDF parsing and LLM structured extraction using the selected provider (Docling or PyMuPDF); `src/prompt_engine/` operates purely on validated JSON.
3. **Zero Data Loss Across Long SOPs:** Tested against short (10–20p) and long (100–180+p) SOP structures with 100% of extracted `req_id` items, numeric limits/tolerances, exceptions, and `annexures[]` preserved.
4. **Elastic Pagination:** Any module with `> 5` requirements is deterministically split into `Part 1 of N`, `Part 2 of N`, ... slides without dropping or summarizing requirements.
5. **Classification, Traceability & No-Question Gates:** The classifier selects the correct supported category from evidence or fails closed for out-of-scope/ambiguous documents. `src/validation/traceability_gate.py` verifies every `req_id` and source citation in an internal PPT audit rendering, then confirms the external PPT prompt retains all SOP content and source section/page citations without generated requirement/module IDs. The video gate verifies scenes against the same validated `SlidePlan`, exact limits/exceptions, source citation coverage, watermark, character budget, zero internal IDs, and the strict no-question rule. Both output branches fail closed when approval or validation requirements are unmet.
6. **Tech Stack Hygiene:** Zero usage of `pandas` anywhere in the codebase; all external PPT API calls use `httpx`.
7. **Automated Verification:** Unit tests in `tests/test_schemas.py`, `tests/test_paginator.py`, and `tests/test_traceability_gate.py` pass without skipped or relaxed assertions.
8. **Assessment Separation & Review Gate:** Assessment generation consumes the validated Intermediate JSON Package, never parses a PDF itself, returns separate assessment artifacts, and remains blocked from release until SME/QA review. Assessment content is excluded from all PPT prompt and PPT API artifacts.
9. **Colossyan Video Prompt:** The video prompt reuses the validated `IntermediateJSONPackage` and exact `SlidePlan` used by PPT generation. Optional constrained narration receives only those validated structures; deterministic compilation and `enforce_video_prompt_gate()` preserve eligible limits, exceptions, and citations while validating scene count, narration character budget, watermark policy, internal-ID exclusion, and the no-question rule. Automated video rendering and media API submission remain out of scope.
10. **Direct PowerPoint:** The direct export consumes the validated package and existing paginator output. It applies the approval gate and No-Question Rule, carries requirement IDs in notes for audit, keeps requirement content and citations visible, and adds continuation slides for dense content. Unavailable referenced visuals are reported explicitly.
11. **Phase 8 Training Plan:** The direct-deck employee training option validates the actual teaching text and its main-slide coverage against eligible source records. Exact original requirement records remain available for audit. Source evidence, visual fidelity, and review status continue to gate download.
12. **Phase 9 Production PDF Export:** The saved PDF export derives a new requirement inventory from the uploaded PDF. It saves an editable, validated `ACTUAL_PPT.pptx` per SOP and keeps reports for each attempt. Publication requires source-grounding PASS and passing saved-deck checks. The artifact continues to require SME/QA review.
