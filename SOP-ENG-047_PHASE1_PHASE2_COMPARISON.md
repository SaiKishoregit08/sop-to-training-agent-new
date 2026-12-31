# SOP-ENG-047 — Phase 1 (Verbatim Arranged) vs. Phase 2 (Training Content & Summarized) Comparison

This report compares the **Phase 1 arrangement-fixed baseline** (`summarize_training_content=False`) against the **Phase 2 training-content pipeline** (`summarize_training_content=True`) executed deterministically against the same canonical [SOURCE_INVENTORY.json](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/samples/output/actual_ppt/SOP-ENG-047/runs/3a379e063d78468fbe7fb14637734c21/SOURCE_INVENTORY.json).

---

## 1. Quantitative & Disposition Summary

| Metric | Phase 1 (Verbatim Arranged) | Phase 2 (Instructional Training) | Notes / Impact |
| --- | --- | --- | --- |
| **Total Original Requirements** | 54 eligible | 54 eligible | Canonical `IntermediateJSONPackage` v1.2.0 unchanged |
| **Essential Content (`Priority A`)** | — (all reproduced verbatim) | **46** (`M01` 6 + `M02..M07` 40) | Mandatory actions, safety/LOTO, steps, limits, roles, records |
| **Supporting Content (`Priority B`)** | — | **7** (`1.0 Purpose`, `2.0 Scope`, `4.0 Definitions` 5) | Condensed cleanly while keeping applicability & exclusions |
| **Reference Content (`Priority C`)** | Inline on Slide 18 & Slide 19 | **1 requirement** (`M01-REQ-014` `8.0 References`) + **2 blank-form annexures** (`FORM-ENG-047-A`, `FORM-ENG-047-B`) | Relocated cleanly to [SOP-ENG-047_SUPPORTING_REFERENCES.md](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/SOP-ENG-047_SUPPORTING_REFERENCES.md) |
| **Consolidated Requirements** | 0 | **0** on `SOP-ENG-047` (conservative engine avoided merging M04/M05/M06 cross-context rules) | Duplicate consolidation verified on equivalent obligations in `tests/test_training_content.py` |
| **Verbatim Fallback Requirements** | 54 (verbatim mode) | **0** fallback failures (`verified_condensed`: 7, `verified_transformed`: 46) | All 53 visible `TeachingPoint` items transformed & passed semantic verification |
| **Original vs. Finalized Requirement Word Count** | **1,631 words** | **1,587 words** | Controlled lossless decomposition prioritizing action clarity over arbitrary word cutting |
| **Compiled Gamma Prompt Size** | 31,246 chars | **29,240 chars** (+ 9,577 chars in `SUPPORTING_REFERENCES.md`) | Concise action bullets & separated reference/audit artifact |
| **Slide Count** | **19 slides** (Title + 17 module + 1 annexure) | **16 slides** (Title + 15 training slides) | Eliminated non-operational Reference/Blank-Form slides & re-paginated condensed safety block into 1 balanced slide |
| **Protected Facts Verified** | String equality only | **197 / 197 passed (`100%`)** | Numerical values, units, comparators (`≤`, `±`), negations, roles, SLAs, retention phrases |
| **Essential Obligation Coverage** | 46 / 46 | **46 / 46 (`100%`)** | Zero omitted obligations; zero weakened validation gates |

---

## 2. Slide Count & Arrangement Changes

Phase 2 preserves the Phase 1 13-stage logical sequence, unified layout directives, content-grounded slide titles, and explicit `---` card delimiters:

| Slide # | Phase 1 Title | Phase 2 Title & Transformation Highlights |
| --- | --- | --- |
| **Slide 1** | Title & Document Control | Title & Document Control (unchanged metadata + updated `Verified Training Content Fidelity` guardrails) |
| **Slide 2** | Purpose & Scope | Purpose & Scope — condensed into `Purpose:`, `Ensures...`, `Applies to:`, and `Excludes:` while preserving explicit exclusions |
| **Slide 3** | Roles & Responsibilities | Roles & Responsibilities (`Role \| Key Responsibilities \| Source` table, 4 rows) |
| **Slide 4** | Definitions and Abbreviations | Definitions and Abbreviations (`Term / Topic \| Key Meaning \| Source` table, 5 rows) |
| **Slide 5–6** | Covered Equipment, Tools, and Approved Spares (Parts 1–2) | Covered Equipment, Tools, and Approved Spares (Parts 1–2) — governing mandate above aligned tables |
| **Slide 7–8** | Safety, Energy Isolation (LOTO), and Work Permits (Parts 1–2) | **Safety, Energy Isolation (LOTO), and Work Permits** (combined cleanly onto 1 balanced slide `153 words`, breaking LOTO & Permits into scannable action bullets) |
| **Slide 9 -> 8** | Pre-Maintenance Checks and Status Tagging | Pre-Maintenance Checks and Status Tagging — checklist with split actions (`Check Instrument Calibration Status` -> 2 crisp items) |
| **Slide 10 -> 9** | Mechanical Inspection, Lubrication, and Wear-Part Servicing | Mechanical Inspection, Lubrication, and Wear-Part Servicing — numbered steps decomposed into crisp sub-actions (`8–12 mm`, `18–22 N·m`, `USP Class VI`, `NSF H1`) |
| **Slide 11 -> 10** | Trial Run, Line Clearance, and Operational Handover | Trial Run, Line Clearance, and Operational Handover — decomposed into clear sequential bullets (`Maintain bearing housing temperature ≤ 65 °C.` separated clearly) |
| **Slide 12–14 -> 11–13** | Maintenance Frequencies, Operating Tolerances, and Grace Windows (Parts 1–3) | Maintenance Frequencies, Operating Tolerances, and Grace Windows (Parts 1–3) — full quantitative tables preserved verbatim |
| **Slide 15–16 -> 14–15** | Breakdowns, Overdue PM, and Requalification Escalation Controls (Parts 1–2) | Breakdowns, Overdue PM, and Requalification Escalation Controls (Parts 1–2) — decomposed into explicit `Trigger -> Action -> Escalation` lines |
| **Slide 17 -> 16** | Maintenance Documentation, Logs, and Archival | Maintenance Documentation, Logs, and Archival (`Record / Control \| Mandatory Action & Timing \| Source` table, `on the same shift`, `within 24 hours`, `minimum of 7 years ... whichever is longer`) |
| **Slide 18** | References & Related Documents | *(Relocated to [SOP-ENG-047_SUPPORTING_REFERENCES.md](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/SOP-ENG-047_SUPPORTING_REFERENCES.md))* |
| **Slide 19** | Annexures & Reference Forms | *(Relocated to [SOP-ENG-047_SUPPORTING_REFERENCES.md](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/SOP-ENG-047_SUPPORTING_REFERENCES.md))* |

---

## 3. Representative Before-and-After Examples

### Example A — Purpose & Scope (`Slide 2`, Priority B Condensation)

- **Phase 1 (Verbatim SOP Paragraphs):**
  - *"This Standard Operating Procedure (SOP) establishes standardized rules for performing routine preventive maintenance (PM), scheduled mechanical and sensor inspections, and periodic equipment readiness checks on GxP manufacturing and laboratory equipment. Adherence ensures equipment operates within validated tolerances, minimizes unplanned breakdowns, and prevents product contamination."*
- **Phase 2 (Condensed Supporting Bullets):**
  - `- Purpose: Performing routine preventive maintenance (PM), scheduled mechanical and sensor inspections, and periodic equipment readiness checks on GxP manufacturing and laboratory equipment.`
  - `- Ensures equipment operates within validated tolerances, minimizes unplanned breakdowns, and prevents product contamination.`

### Example B — No-Load Trial Run (`M04-REQ-006`, Phase 2 Slide 10 Step 2, Priority A Decomposition)

- **Phase 1 (Single Dense SOP Paragraph):**
  - *"Verify personnel are clear, remove personal LOTO padlocks, restore utilities, and execute a 15-minute continuous no-load trial run while monitoring motor vibration, bearing housing temperature (must remain ≤ 65 °C), and interlock stop response."*
- **Phase 2 (Action-Oriented Sequential Bullets):**
  - `- Verify personnel are clear.`
  - `- Remove personal LOTO padlocks.`
  - `- Restore utilities.`
  - `- Execute a 15-minute continuous no-load trial run.`
  - `- Monitor motor vibration and interlock stop response.`
  - `- Maintain bearing housing temperature ≤ 65 °C.`

### Example C — Failed Inspection / Interlock Escalation (`M06-REQ-003`, Phase 2 Slide 14, Priority A Decision Flow)

- **Phase 1:**
  - *"If any safety interlock fails to trip within 2 seconds, or if bearing temperature exceeds 65 °C during the 15-minute trial run, abort handover immediately, retain the \"OUT OF SERVICE\" tag, and notify Engineering Supervisor and QA."*
- **Phase 2:**
  - `- If any safety interlock fails to trip within 2 seconds, or if bearing temperature exceeds 65 °C during the 15-minute trial run:`
  - `- Abort handover immediately.`
  - `- Retain the "OUT OF SERVICE" tag.`
  - `- Notify Engineering Supervisor and QA.`

### Example D — Reference & Blank-Form Relocation (`M01-REQ-014`, `FORM-ENG-047-A`, `FORM-ENG-047-B`)

- **Phase 1:** Occupied Slides 18 & 19 of the training presentation.
- **Phase 2:** Relocated out of the active slide deck with full provenance and citations preserved in [SOP-ENG-047_SUPPORTING_REFERENCES.md](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/SOP-ENG-047_SUPPORTING_REFERENCES.md). Operational requirements on Documentation (`FORM-ENG-047-A`, `FORM-ENG-047-B` on Slide 16) continue referencing the form codes where technicians must complete them.
