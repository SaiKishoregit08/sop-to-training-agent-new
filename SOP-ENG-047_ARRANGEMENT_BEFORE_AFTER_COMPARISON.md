# SOP-ENG-047 — Before vs. After Slide Arrangement Comparison

This comparison documents the exact deterministic output generated from the same canonical Intermediate JSON ([SOURCE_INVENTORY.json](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/samples/output/actual_ppt/SOP-ENG-047/runs/3a379e063d78468fbe7fb14637734c21/SOURCE_INVENTORY.json)) before and after Phase 1 arrangement fixes:

- **Baseline Engine:** `build_slide_plan()` + legacy template rendering (preserved in `build_slide_plan()` for legacy Direct PPTX Builder and Colossyan video isolation).
- **Fixed Engine:** `build_training_slide_plan()` + layout-consistent compiler ([compiler.py](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/compiler.py)) + Gamma-ready template ([ppt_prompt_template.md](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/templates/prompts/ppt_prompt_template.md)).

---

## 1. High-Level Summary Metrics

| Metric | Baseline (`build_slide_plan`) | Fixed (`build_training_slide_plan`) | Delta / Impact |
| --- | --- | --- | --- |
| **Total Slides** | 20 | 19 | Eliminated sparse 1-item lead-in orphan slides (S4, S12) while separating mixed topics |
| **Title Slide (Slide 1)** | Included | Included | Separated from Slide 2 with explicit `---` card delimiter |
| **Requirements Preserved** | 54 / 54 (100%) | 54 / 54 (100%) | Zero summarization, zero omission, zero wording modification |
| **Annexures Preserved** | 2 / 2 (100%) | 2 / 2 (100%) | Complete verbatim retention (`FORM-ENG-047-A`, `FORM-ENG-047-B`) |
| **Internal & External Gates** | Passed (`True`) | Passed (`True`) | Full traceability, limit, exclusion, and No-Question compliance |
| **Sparse 1-Item Orphan Slides (in multi-item topics)** | 3 (`S4: [M01-REQ-008]`, `S6: [M01-REQ-013]`, `S12: [M05-REQ-001]`) | 0 (only single-req topic `8.0 References` sits on `S18`) | Lead-ins attached above first table; tables balanced (`3+2`, `3+3+2`) |
| **Misleading Module-Title Reuse** | Slides 2–6 all shared `Covered Equipment...`; Slide 18 put Roles under `Maintenance Records...` | 0 | Every slide title reflects its actual topic/subsection |
| **Conflicting Layout vs. Archetype Lines** | Present (`Slide Archetype: two_column_scope` + `Presentation Layout: checklist`, etc.) | 0 | Single `- **Layout:** ...` + matching `- **Visual Guidance:** ...` |
| **Gamma Card Separators (`---` in Section 3)** | 0 between slide cards | 18 explicit `---` dividers (1 between each consecutive slide card) | Explicit card boundaries between Slides 1–19 |
| **Prompt Markdown Size** | 33,429 chars | 31,246 chars | ~6.5% cleaner by removing `"None"` clutter and repetitive internal tokens while keeping 100% SOP text |

---

## 2. Slide-by-Slide Comparison (`SOP-ENG-047`)

| Fixed Slide | Fixed Title & Layout | Fixed Req IDs | Baseline Slide(s) & Title(s) | What Changed & Why |
| --- | --- | --- | --- | --- |
| **Slide 1** | **Title & Document Control** (`Title & GxP Metadata Overview`) | Metadata | **Slide 1:** `SOP-ENG-047` Title & Document Control | Added explicit `---` divider after Slide 1 so Gamma does not merge Slide 1 with Slide 2. |
| **Slide 2** | **Purpose & Scope** (`Two-Column Scope & Applicability Layout`) | `M01-REQ-001`, `M01-REQ-002` | **Slide 2:** `Covered Equipment, Tools & Approved Spares (Part 1 of 6)` | Fixed wrong Equipment title; structured cleanly into **Left Column — Purpose & Objectives** and **Right Column — Scope & Exclusions**. |
| **Slide 3** | **Roles & Responsibilities** (`Responsibility Matrix / Role Cards`) | `M07-REQ-001..004` | **Slide 18:** `Maintenance Records, Logs & Archival (Part 1 of 2)` | Moved Responsibilities from Slide 18 (end of deck under Maintenance Records) to Stage 3 after Purpose & Scope; rendered as a clean 4-row `Role \| Responsibilities \| Source` table. |
| **Slide 4** | **Definitions and Abbreviations** (`Structured Term & Definition Table`) | `M01-REQ-003..007` | **Slide 3:** `Covered Equipment, Tools & Approved Spares (Part 2 of 6)` | Fixed wrong Equipment title; moved Definitions to Stage 4 and rendered as a clean 5-row `Term / Topic \| Definition \| Source` table. |
| **Slide 5** | **Covered Equipment, Tools, and Approved Spares (Part 1 of 2)** (`Structured Equipment & Materials Table`) | `M01-REQ-008`, `M01-REQ-009..011` | **Slide 4:** `Covered Equipment... (Part 3 of 6)` `[M01-REQ-008]` + **Slide 5:** `Part 4 of 6` `[009..012]` | Eliminated standalone 1-bullet orphan Slide 4 by rendering the governing mandate (`M01-REQ-008`) cleanly above the first 3 equipment rows. |
| **Slide 6** | **Covered Equipment, Tools, and Approved Spares (Part 2 of 2)** (`Structured Equipment & Materials Table`) | `M01-REQ-012`, `M01-REQ-013` | **Slide 6:** `Covered Equipment... (Part 5 of 6)` `[M01-REQ-013]` | Balanced table pagination (`3 + 2` rows instead of `4 + 1`), removing the 1-row table orphan. |
| **Slide 7** | **Safety, Energy Isolation (LOTO), and Work Permits (Part 1 of 2)** (`Safety Warning Cards`) | `M02-REQ-001..003` | **Slide 8:** `Safety, Energy Isolation (LOTO) & Work Permits` `[M02-REQ-001..005]` | Split 5 dense safety mandates/PPE/hygiene requirements cleanly across 2 balanced slides (`3 + 2`) by word/character capacity instead of stuffing all 5 onto one dense card. |
| **Slide 8** | **Safety, Energy Isolation (LOTO), and Work Permits (Part 2 of 2)** (`Safety Warning Cards`) | `M02-REQ-004`, `M02-REQ-005` | *(Merged on Baseline Slide 8)* | Gives PPE (`Class 0` gloves, gowning) and Chemical Hygiene (`70% v/v` IPA) adequate visual space in warning card layout. |
| **Slide 9** | **Pre-Maintenance Checks and Status Tagging** (`Pre-Operation Verification Checklist`) | `M03-REQ-001..005` | **Slide 9:** `Pre-Maintenance Checks & Status Tagging` (`numbered_steps` / `checklist`) | Resolved layout contradiction (`numbered_steps` vs `checklist`); rendered explicitly as a read-only verification checklist (`- [ ]`). |
| **Slide 10** | **Mechanical Inspection, Lubrication, and Wear-Part Servicing** (`Numbered Step Sequence / Process Flow`) | `M04-REQ-001..004` | **Slide 10:** `Routine Inspection, Maintenance & Handover Sequence (Part 1 of 2)` `[M04-REQ-001..005]` | Preserved exact SOP Section `7.2.1` boundary (`4` steps) instead of letting step 1 of Section `7.2.2` (`M04-REQ-005`) spill onto Slide 10. |
| **Slide 11** | **Trial Run, Line Clearance, and Operational Handover** (`Numbered Step Sequence / Process Flow`) | `M04-REQ-005..008` | **Slide 11:** `Routine Inspection, Maintenance & Handover Sequence (Part 2 of 2)` `[M04-REQ-006..008]` | Kept all 4 steps of Section `7.2.2` (`Reassembly & Tool Reconciliation` -> `LOTO Removal & No-Load Trial Run` -> `Post-Maintenance Cleaning Coordination` -> `Status Tag Update & Handover`) together with an exact subsection title. |
| **Slide 12** | **Maintenance Frequencies, Operating Tolerances, and Grace Windows (Part 1 of 3)** (`Technical Parameter & Frequency Table`) | `M05-REQ-001`, `M05-REQ-002..004` | **Slide 12:** `Part 1 of 4` `[M05-REQ-001]` + **Slide 13:** `Part 2 of 4` `[M05-REQ-002..004]` | Attached governing requirement `M05-REQ-001` cleanly above the first 3 frequency rows, eliminating 1-item Slide 12 and reducing `Part X of 4` to `Part X of 3`. |
| **Slide 13** | **Maintenance Frequencies, Operating Tolerances, and Grace Windows (Part 2 of 3)** (`Technical Parameter & Frequency Table`) | `M05-REQ-005..007` | **Slide 14:** `Part 3 of 4` `[M05-REQ-005..007]` | Clean `Part 2 of 3` continuation with aligned 5-column technical parameter table. |
| **Slide 14** | **Maintenance Frequencies, Operating Tolerances, and Grace Windows (Part 3 of 3)** (`Technical Parameter & Frequency Table`) | `M05-REQ-008`, `M05-REQ-009` | **Slide 15:** `Part 4 of 4` `[M05-REQ-008..009]` | Clean `Part 3 of 3` continuation preserving `80–250 Pa` and `≤ 65 °C` (`15-minute` trial run) limits verbatim. |
| **Slide 15** | **Breakdowns, Overdue PM, and Requalification Escalation Controls (Part 1 of 2)** (`Conditional Escalation Cards / Decision Flow`) | `M06-REQ-001..003` | **Slide 16:** `Breakdowns, Overdue PM & Requalification Escalation (Part 1 of 2)` | Single consistent `Conditional Escalation Cards / Decision Flow` layout without conflicting metadata lines. |
| **Slide 16** | **Breakdowns, Overdue PM, and Requalification Escalation Controls (Part 2 of 2)** (`Conditional Escalation Cards / Decision Flow`) | `M06-REQ-004`, `M06-REQ-005` | **Slide 17:** `Breakdowns, Overdue PM & Requalification Escalation (Part 2 of 2)` | Preserves non-like-for-like Change Control and `3+ breakdowns in 90-day rolling period` CAPA rules verbatim. |
| **Slide 17** | **Maintenance Documentation, Logs, and Archival** (`Documentation & Records Table`) | `M07-REQ-005..008` | **Slide 19:** `Maintenance Records, Logs & Archival (Part 2 of 2)` | Separated records/retention content from Roles (`Slide 3`), removed misleading `(Part 2 of 2)`, and rendered as a clean 4-row `Record / Control \| Requirement \| Source` table. |
| **Slide 18** | **References & Related Documents** (`Structured Reference List`) | `M01-REQ-014` | **Slide 7:** `Covered Equipment, Tools & Approved Spares (Part 6 of 6)` | Moved `8.0 References` out of Equipment (`M01`) to Stage 12 (`References & Related Documents`) with an accurate title. |
| **Slide 19** | **Annexures & Reference Forms** (`Structured Forms & Annexures Table`) | `FORM-ENG-047-A`, `FORM-ENG-047-B` | **Slide 20:** `Annexures & Reference Forms` | Clean single annexure slide with explicit layout directive and `---` boundary. |
