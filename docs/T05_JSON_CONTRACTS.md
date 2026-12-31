# T05_JSON_CONTRACTS.md — Intermediate JSON Package Specification

**Contract Version:** `1.2.0`  
**Active Category:** `C05` / `T05` (Manufacturing and Laboratory)  
**Active Subcategories:** `T05-01` through `T05-08`

This document defines the canonical schema for the **Intermediate JSON Package** produced by `src/first_stage/` and consumed by `src/prompt_engine/`. All Pydantic v2 models in `src/core/schemas.py` MUST match this specification exactly.

---

## 1. Top-Level Object Structure

| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `schema_version` | `string` | Yes | Semantic version of this contract (currently `"1.2.0"`). |
| `document_metadata` | `DocumentMetadata` | Yes | Identifying SOP metadata (ID, title, version, effective date, page count, SHA-256). |
| `extraction_provenance` | `ExtractionProvenance` | Yes | Parser, timestamp, extractor version, and LLM model metadata from Stage 1–2. |
| `classification` | `Classification` | Yes | Active `C05`/`T05` subcategory (`T05-01` through `T05-08`), training rigor, confidence, and rationale. |
| `review_status` | `ReviewStatus` | Yes | GxP approval state, approvers, and fail-closed/draft watermark flags. |
| `modules` | `list[T05Module]` | Yes | Fixed ordered list of exactly 7 `T05` modules (`M01` through `M07`). |
| `annexures` | `list[AnnexureItem]` | Yes | Separate index of blank forms, logbooks, checklists, and reference templates (may be empty `[]`). |
| `visual_asset_manifest` | `list[VisualAsset]` | Yes | Extracted figures, flowcharts, and equipment diagrams indexed by `asset_id` (may be empty `[]`). |
| `warnings` | `list[ProcessingWarning]` | Yes | Non-fatal ingestion or mapping notices (e.g., OCR quality alerts, ambiguous cross-references). |

---

## 2. Sub-Object Definitions

### 2.1 `DocumentMetadata`
| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `sop_id` | `string` | Yes | Controlled SOP identifier (e.g., `"SOP-MFG-042"`). |
| `title` | `string` | Yes | Full official SOP title. |
| `version` | `string` | Yes | Document revision/version (e.g., `"4.0"`). |
| `effective_date` | `string \| null` | Yes | ISO-8601 date (`YYYY-MM-DD`) when effective, or `null` if unapproved/missing. |
| `department` | `string` | Yes | Owning department/site (e.g., `"Sterile Manufacturing"`). |
| `total_pages` | `integer` | Yes | Total PDF page count (`>= 1`). |
| `source_filename` | `string` | Yes | Original PDF filename. |
| `source_sha256` | `string` | Yes | SHA-256 hash of the ingested PDF for auditability. |

### 2.2 `Classification`
| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `category_code` | `string` | Yes | Fixed `"C05"`. |
| `structure_code` | `string` | Yes | Fixed `"T05"`. |
| `category_name` | `string` | Yes | `"Manufacturing and Laboratory"`. |
| `subcategory_code` | `enum` | Yes | One of `"T05-01"` through `"T05-08"`. |
| `subcategory_name` | `string` | Yes | Exact subcategory name corresponding to `subcategory_code` in Section 4. |
| `training_rigor` | `enum \| null` | Yes | `"TR1"`, `"TR2"`, `"TR3"`, `"TR4"`, `"TR5"`, or `null`. |
| `matched_topics` | `list[string]` | Yes | Specific topics matched (e.g., `["Routine Maintenance", "Equipment Checks"]`). |
| `confidence` | `float` | Yes | Classification confidence (`0.0` to `1.0`). |
| `rationale` | `string` | Yes | Brief evidence-based explanation referencing SOP scope/sections. |

### 2.3 `ReviewStatus`
| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `approval_status` | `enum` | Yes | `"APPROVED"`, `"DRAFT"`, `"PENDING_APPROVAL"`, `"SUPERSEDED"`, or `"UNKNOWN"`. |
| `approved_by` | `list[string]` | Yes | QA/Technical approver names or roles if explicitly stated on the SOP. |
| `approval_date` | `string \| null` | Yes | ISO-8601 date of final QA approval, or `null`. |
| `is_training_eligible` | `boolean` | Yes | `true` only when `approval_status == "APPROVED"` and no blocking defects exist. |
| `watermark_required` | `boolean` | Yes | `true` when `approval_status != "APPROVED"` (forces `"NOT APPROVED / INTERNAL REVIEW"` if draft mode is explicitly allowed). |
| `blocking_reasons` | `list[string]` | Yes | Explicit reasons if `is_training_eligible` is `false`. |

### 2.4 `T05Module`
The `modules` array MUST always contain all 7 fixed `T05` modules in order (`M01`–`M07`). If an SOP has no requirements for a module, `requirements` is `[]` (never omit the module).

| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `module_id` | `enum` | Yes | `"M01"`, `"M02"`, `"M03"`, `"M04"`, `"M05"`, `"M06"`, `"M07"`. |
| `module_key` | `enum` | Yes | `"equipment"`, `"safety"`, `"pre_checks"`, `"practical_sequence"`, `"parameters"`, `"controls"`, `"records"`. |
| `module_title` | `string` | Yes | Human-readable module title (e.g., `"Equipment & Tools"`, `"Safety & PPE"`). |
| `requirements` | `list[RequirementItem]` | Yes | Unlimited elastic array of extracted requirements. |

### 2.5 `RequirementItem`
Every extracted operational rule, step, limit, check, or control MUST be represented as a `RequirementItem`.

| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `req_id` | `string` | Yes | Deterministic unique ID (e.g., `"M04-REQ-001"`). |
| `group_label` | `string` | Yes | Sub-grouping label within the module (e.g., `"Daily Filter Inspection"`, `"Cold-Chain Transfer"`). |
| `statement` | `string` | Yes | Clear, complete requirement statement preserving GxP meaning without truncation. |
| `verbatim_limits` | `list[string]` | Yes | Exact numeric limits, tolerances, durations, temperatures, pressures, or conditions copied verbatim (e.g., `"2°C to 8°C"`, `"±0.5 mg"`, `"within 30 minutes"`). Empty `[]` if none. |
| `exceptions` | `list[string]` | Yes | Explicit conditional branches, deviations, or "if not" clauses. Empty `[]` if none. |
| `source` | `SourceCitation` | Yes | Mandatory source location `{ "section": "...", "page": <int>, "page_end": <int \| null> }`. |
| `presentation` | `PresentationHint` | Yes | Slide visual layout hint (see Section 3). |
| `visual_asset_ids` | `list[string]` | Yes | References to `asset_id`s in `visual_asset_manifest`. Empty `[]` if none. |
| `eligibility` | `RequirementEligibility` | Yes | Requirement-level training eligibility `{ "include_in_ppt": bool, "reason": str \| null }`. |

#### `SourceCitation`
| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `section` | `string` | Yes | Exact SOP section number/heading (e.g., `"Section 6.3.2"`). |
| `page` | `integer` | Yes | Exact 1-based starting PDF page number (`>= 1`). |
| `page_end` | `integer \| null` | No | Optional 1-based ending PDF page number for multi-page tables/annexures (`>= page` when not `null`). |

#### `RequirementEligibility`
| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `include_in_ppt` | `boolean` | Yes | Whether this requirement is eligible for slide compilation. |
| `reason` | `string \| null` | Yes | Justification if excluded (e.g., `"Superseded note"`), or `null` when included. |

### 2.6 `AnnexureItem`
Blank forms, templates, log sheets, and exhibits MUST be indexed here rather than flattened into operational steps.

| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `annexure_id` | `string` | Yes | Form/annexure identifier (e.g., `"FORM-QA-112"`, `"Annexure 2"`). |
| `title` | `string` | Yes | Official title of the form or annexure. |
| `annexure_type` | `enum` | Yes | `"blank_form"`, `"logbook_template"`, `"checklist_form"`, `"reference_table"`, `"diagram_exhibit"`. |
| `purpose` | `string` | Yes | Concise description of when/how operators use this annexure. |
| `source` | `SourceCitation` | Yes | Mandatory `{ "section": "...", "page": <int>, "page_end": <int \| null> }` where the annexure appears. |
| `related_module_ids` | `list[string]` | Yes | `M01`–`M07` module IDs that reference this form. |

### 2.7 `VisualAsset`
| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `asset_id` | `string` | Yes | Unique ID (e.g., `"VIS-001"`). |
| `asset_type` | `enum` | Yes | `"diagram"`, `"flowchart"`, `"photo"`, `"table_snapshot"`, `"schematic"`. |
| `caption` | `string` | Yes | Figure title or Docling-extracted caption. |
| `source` | `SourceCitation` | Yes | Mandatory `{ "section": "...", "page": <int>, "page_end": <int \| null> }`. |
| `file_ref` | `string \| null` | Yes | Local relative path or URI to extracted image artifact, or `null` if metadata-only. |

### 2.8 `ProcessingWarning`
| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `code` | `string` | Yes | Machine-readable warning code (e.g., `"LOW_OCR_CONFIDENCE"`). |
| `severity` | `enum` | Yes | `"info"`, `"warning"`, `"critical"`. |
| `message` | `string` | Yes | Human-readable explanation. |
| `source` | `SourceCitation \| null` | Yes | Optional `{ "section": "...", "page": <int>, "page_end": <int \| null> }` if localized. |

### 2.9 `ExtractionProvenance`
| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `parser` | `string` | Yes | Layout parser identifier (e.g., `"docling"`). |
| `extracted_at` | `string \| null` | Yes | ISO-8601 UTC timestamp of extraction, or `null` in static templates. |
| `extractor_version` | `string` | Yes | Version of the Stage 1–2 extraction pipeline (e.g., `"0.1.0"`). |
| `model_id` | `string \| null` | Yes | LLM model identifier used during Stage 2 structured mapping, or `null`. |

---

## 3. Allowed `presentation` Enum Values

Every `RequirementItem.presentation` MUST be one of the following 7 exact string values:

| Enum Value | Intended Slide Visual Representation | Typical Use Case |
| :--- | :--- | :--- |
| `table` | Structured multi-column comparison or parameter table | Numeric tolerances, equipment lists, acceptance criteria |
| `checklist` | Bullet checklist with verification checkboxes (read-only visual, NOT an interactive quiz) | Pre-checks, PPE items, line clearance inspections |
| `step_sequence` | Numbered sequential procedure cards/flow | Ordered operational or maintenance steps |
| `decision_flowchart` | Conditional branching diagram (`If / Then / Escalate`) | Alarm responses, out-of-spec handling, deviation paths |
| `timeline_sla` | Time-bound milestones, intervals, or hold-time bars | Maintenance frequencies, holding times, cleaning expiry |
| `warning_callout` | High-contrast caution/danger callout box | Safety hazards, contamination risks, critical prohibitions |
| `labelled_diagram` | Annotated equipment/process graphic paired with callouts | Valve/sensor locations, pass-through airlocks, assembly parts |

---

## 4. T05 Subcategory Registry and Template Routing

The classifier and template loader MUST support exactly these eight active subcategories. `subcategory_name` must match the selected code exactly. Each code resolves to its category-specific JSON template under `templates/categories/`:

| Code | Exact subcategory name | Template filename |
| :--- | :--- | :--- |
| `T05-01` | Equipment Operation | `t05_01_equipment_operation.json` |
| `T05-02` | Equipment Cleaning and Disinfection | `t05_02_equipment_cleaning.json` |
| `T05-03` | Laboratory Testing and Analysis | `t05_03_laboratory_testing.json` |
| `T05-04` | Sample Collection and Handling | `t05_04_sample_handling.json` |
| `T05-05` | Manufacturing and Production Operations | `t05_05_manufacturing_operations.json` |
| `T05-06` | Production and Laboratory Area Cleaning | `t05_06_area_cleaning.json` |
| `T05-07` | Equipment Routine Maintenance | `t05_07_maintenance.json` |
| `T05-08` | Material and Product Handling | `t05_08_material.json` |

All eight category templates share the fixed ordered `M01`-`M07` backbone and the same module keys. Category-specific module titles are loaded from the selected template; do not add, omit, reorder, or rename module IDs or keys.

| Module ID | Module Key | Required content assignment |
| :--- | :--- | :--- |
| `M01` | `equipment` | Scope/applicability and the equipment, instruments, materials, reagents, samples, cleaning agents, tools, or components relevant to the selected category. |
| `M02` | `safety` | Safety precautions, hazards, PPE/gowning, and required permits or isolation controls. |
| `M03` | `pre_checks` | Readiness checks required before starting the operation, test, collection, cleaning, maintenance, manufacturing, or handling activity. |
| `M04` | `practical_sequence` | Complete procedural sequence, including required actions and handover steps. |
| `M05` | `parameters` | Numeric limits, acceptance criteria, temperatures, times, frequencies, quantities, and other controlled parameters. |
| `M06` | `controls` | In-process checks, deviations, alarms, excursions, failed results, escalation, hold/quarantine, and corrective response. |
| `M07` | `records` | Forms, logs, results, sign-offs, reconciliation, review, retention, and archival requirements. |

Classification examples and disambiguation boundaries are defined in `docs/PROJECT_SCOPE.md`, Section 4. The shared module mapping must preserve every requirement regardless of which subcategory template is selected.

## 5. Source Visual Inventory Sidecar

The optional, separately versioned `SourceVisualInventory` does not change the Intermediate JSON 1.2.0 contract. It contains `schema_version` (currently `1.0`), `sop_id`, `source_sha256`, and `assets`. Each asset records its ID, one-based page, PDF bounding box and page box in points, type, caption, extraction method, file reference, pixel dimensions, SHA-256, preservation mode, related requirement and annexure IDs, and whether the asset is mandatory or requires review. A separate visual traceability report records final slide numbers and validation results.

## 6. Employee Training Slide Plan Sidecar

`TrainingSlidePlan` version **1.2** is a separate direct-PPTX contract. It binds `sop_id`, `source_sha256`, and `package_sha256` to eligible source records and specifies the generation `mode`, ordered `topics`, advisory `suggested_main_slides`, and `diagnostics`. Versions 1.0 and 1.1 remain readable with their original rules. Intermediate JSON stays version 1.2.0.

A topic records its ID, source lesson kind, title, learning objective, layout, main/supporting placement, cited teaching points, and optional ordered-animation recommendation. Each teaching point maps to a primary requirement and its exact co-renderable aliases. It carries category `A` (essential), `B` (nonbinding background), or `C` (supporting), the ordered visible text pieces, original requirement, citation, parameters, exceptions, and original visual references. The lesson kind identifies action steps, acceptance conditions, failure responses, and responsibilities. Original annexures and their reference slides continue to use the shared SlidePlan.

An essential teaching point covers every source action and qualifier in source order. The independent verifier permits a finite set of connective rewrites and can separate positively worded, independent imperative actions at a verified conjunction. Quantitative expressions, protected source fields, prohibitions, and technical rows retain their source wording. A dependency can keep its original clause while connective wording is shortened. For bounded nonbinding background, version 1.2 also accepts removal of recognized document framing with the complete substantive phrase retained. Comprehensive mode retains full wording. Free-form operational paraphrases require human review.

In version 1.2, a point contains an ordered `sections` array of `{kind, text}` objects. Kinds are `action`, `context`, `criterion`, `condition`, `response`, `role`, `record`, `warning`, and `reference`. The verified text, lesson kind, and explicit condition boundary determine the sections. An explicit decision separates its condition and response. The renderer keeps matched units in one auditable row and displays only the fields present. The saved-file verifier reconstructs the section types and checks the actual editable text. The authoritative wording and teaching points stay in the traceability bundle.

Direct PDF bundles include a source claim evidence report. Each entry maps an eligible requirement ID to its source citation and text, a matching normalized source span or candidate spans for review, a verification status and reason, and the final learner-facing wording when available. This request-local report is independent of the Intermediate JSON contract.

Phase 9 persists the source report as `SOURCE_GROUNDING_REPORT.json` in the specific export run. Verified cross-page requirements use the existing `source.page` and `source.page_end` fields. Exact source requirements, explanatory text, and supporting content continue to use Intermediate JSON 1.2.0 and TrainingSlidePlan 1.2. Export paths and publication status are returned in the separate `ACTUAL_PPT_RUN.json` file.
