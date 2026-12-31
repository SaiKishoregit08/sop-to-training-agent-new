# AGENTS.md — Operating Rules for SOP-to-PPT Engine

This file defines mandatory operating rules for all coding agents and human contributors working in the **SOP-to-PPT Engine** (Pharma & Life Sciences) repository.

---

## 1. Mandatory Pre-Coding Reading Order

Before writing, modifying, or refactoring any code, templates, or tests, you MUST read the following specification files in full:

1. `docs/PROJECT_SCOPE.md` — Phase 1 boundaries, active T05 subcategories, and Definition of Done.
2. `docs/ARCHITECTURE.md` — 5-stage pipeline, parsing boundaries, and elastic slide-splitting strategy.
3. `docs/T05_JSON_CONTRACTS.md` — Exact Intermediate JSON Package schema, enums, and T05 module mappings.

If a requested change conflicts with any specification in `docs/`, STOP and ask for explicit clarification before proceeding.

---

## 2. Surgical Edit Discipline

- Make **surgical edits only** to files explicitly requested for the current task.
- **Never** alter unrelated modules, schemas, endpoints, field names, or variable names.
- **Never** invent or silently rename JSON contract keys, module IDs (`M01`–`M07`), or subcategory codes (`T05-07`, `T05-08`).
- Do **not** add speculative features, deferred Phase 2 capabilities, or unrequested dependencies.

---

## 3. Core Architectural & GxP Guardrails (Non-Negotiable)

All six guardrails below MUST be enforced across every module and prompt:

1. **Single Parsing Boundary:**
   - Raw SOP PDFs are parsed **ONLY** in the First Stage (`src/ingestion/` + `src/first_stage/`).
   - The Prompt Engine (`src/prompt_engine/`) consumes **ONLY** the validated Intermediate JSON Package. It must never touch PDF bytes, Docling objects, or raw text files.

2. **Zero Data Loss on Any Page Count:**
   - Support SOPs of any length (10 to 180+ pages) using the fixed 7-module `T05` backbone (`Equipment`, `Safety`, `Pre-Checks`, `Practical Sequence`, `Parameters`, `Controls`, `Records`).
   - Each module uses unlimited elastic `requirements[]` arrays with `group_label` sub-grouping.
   - Blank forms, templates, and exhibits must be indexed in a separate `annexures[]` array rather than discarded or conflated with operational steps.

3. **Elastic Pagination:**
   - The Prompt Engine (`src/prompt_engine/paginator.py`) MUST split any module exceeding **5 requirements** across numbered continuation slides (`Part 1 of N`, `Part 2 of N`, ...).
   - Never summarize away, truncate, or drop rules, numeric limits, tolerances, or exceptions to fit a slide.

4. **Mandatory Traceability:**
   - Every requirement object MUST retain `req_id`, verbatim limits/conditions, `source: {section, page}`, `presentation` hint, `visual_asset_ids`, and `eligibility`.
   - Never drop source section numbers or source page numbers at any stage of extraction, pagination, or prompt compilation.

5. **Fail-Closed & No-Question Rule:**
   - Missing approval metadata or failing eligibility MUST fail closed by default (blocking production PPT generation).
   - Only when explicitly configured for internal draft review may an unapproved document proceed, and it MUST be watermarked/labeled `NOT APPROVED / INTERNAL REVIEW`.
   - **No-Question Rule:** Generated PPT prompts (`POWERPOINT_TRAINING_PROMPT.md`) and Colossyan video prompts (`COLOSSYAN_VIDEO_PROMPT.md`) MUST strictly exclude learner quizzes, polls, knowledge checks, reflection questions, interrogative learner prompts, or assessment content.

6. **Tech Stack Constraints:**
   - Required stack: Python 3.11+, FastAPI, Pydantic v2, Docling (layout-aware PDF parsing), Instructor / OpenAI-compatible structured extraction, `httpx`.
   - **NEVER** import or introduce `pandas` anywhere in the codebase or dependencies.
