# POWERPOINT_TRAINING_PROMPT — Deterministic Generation Specification

## 1. Document & GxP Governance Header

- **SOP ID:** `SOP-ENG-047`
- **SOP Title:** `Routine Preventive Maintenance and Periodic Equipment Inspection`
- **Version:** `3.0`
- **Effective Date:** `2026-10-15`
- **Department:** `Engineering & Maintenance`
- **SOP Category:** Equipment Routine Maintenance

- **Approval Status:** `APPROVED`

---

## 2. Mandatory Rendering & GxP Guardrails for External PPT Generator

You are generating a regulated Pharmaceutical/Life Sciences GxP SOP Training Deck from the exact slide plan below. Follow every rule without exception:

Generate exactly `19` slides matching Section 3 below. Each slide card in Section 3 is delimited by `---` and begins with `### Slide N — <Title>`. Preserve the exact slide count, exact slide sequence, and exact slide titles—do **NOT** merge, skip, condense, or rearrange slides. Do NOT print slide counts, prompt headers, or internal metadata as slide content.

1. **Zero Fabrication & Verbatim Fidelity:** Render ONLY the requirements, numeric limits, tolerances, time SLAs, and exceptions supplied in each slide block. Never invent, extrapolate, or paraphrase away quantitative limits.
2. **Visible Source Citation:** Every content slide MUST display only its source section and page (for example, `Section X.Y | p. N`) in a consistent footer. Do not add internal tracking codes to the slide.
3. **Strict No-Question Rule:** Do **NOT** generate any learner quizzes, knowledge checks, polls, reflection prompts, Q&A tests, or assessment slides anywhere in the presentation.
4. **Watermark Enforcement:** Document status is APPROVED; do NOT render any draft or internal-review watermark banner.
5. **Single Layout Adherence & Visual Assets:** Honor each slide's explicit `Layout` (or `Presentation Layout` / `Slide Archetype`) directive and attach any referenced `Visual Assets`. Vary slide compositions across topics as directed; do not force every slide into the same layout. Use asset references only to match supplied visuals; do not print their tracking codes on slides.
6. **Table & Sequence Fidelity:** Render supplied Markdown tables as real formatted tables with every column, row, cell value, and source citation intact; render numbered steps in exact order and preserve all requirement text, limits, exceptions, and citations.
7. **No Invented Visuals:** Never fetch generic stock photos or invent equipment, procedures, or facility scenes not present in the SOP. Use only referenced `Visual Assets` or clean conceptual schematics derived strictly from supplied facts.
8. **No Filler Slides:** Do not add slides that are not explicitly present in Section 3, including generic “What You Will Learn,” “Terms to Know / Key Vocabulary,” “In Numbers,” “Summary,” or “Next Steps” slides.

### Visual Design Direction

Create a polished, readable, presentation-ready pharmaceutical training deck with a consistent visual system from Slide 1 through the final slide:

- **Format & Grid:** Use a widescreen **16:9** layout with consistent outer margins, grid alignment, generous spacing, and balanced content distribution so no text or table cell overlaps or clips.
- **Typography & Contrast:** Use a clean sans-serif typeface with clear hierarchy—prominent slide titles, readable body text (avoid shrinking text below comfortable projection size), and smaller legible source footers (`Footer Citation`). Maintain strong text/background contrast.
- **Pharmaceutical Palette:** Use a restrained palette such as deep navy for slide titles, teal for structural accents/table headers, and crisp light neutral backgrounds. Reserve amber or red accents strictly for safety warnings, prohibitions, and critical escalations explicitly present in the SOP content.
- **Visual Variety & Readability:** Match each slide's layout to its topic—two-column comparisons for Purpose & Scope, structured role matrices/cards for Responsibilities, clean aligned tables for Equipment/Parameters/Records, high-contrast warning cards for Safety, read-only verification checklists for Pre-Checks, linear process flows or numbered cards for Procedures, and clear conditional `If -> Then -> Escalate` cards or flowcharts for Exceptions & Escalations.
- **Complete Visible Content:** Visuals must complement the complete, readable requirement text. Keep all required wording, numerical limits, conditions, exceptions, and source section/page citations visible on the slide; never replace them with an image, shorten them, or hide them in speaker notes or click-to-reveal controls.
- **No Unnecessary Clutter:** Use icons or simple process graphics sparingly and only when they clarify the supplied content. Do not add stock photography, decorative scenes, unsupported data, or unstated steps.
- **Consistent Recurring Chrome:** Keep title placement, continuation labels (`Part X of N` when a topic spans multiple slides), source footer placement, and watermark treatment uniform across all slides.

---

## 3. Slide-by-Slide Generation Plan

### Slide 1 — Title & Document Control
- **Slide Type:** Title & GxP Metadata Overview
- **Title:** `SOP-ENG-047: Routine Preventive Maintenance and Periodic Equipment Inspection`
- **Subtitle:** `Equipment Routine Maintenance | Version 3.0 | Effective: 2026-10-15`

- **Metadata Block:**
  - Department: `Engineering & Maintenance`
  - Approval Status: `APPROVED` (R. Subramanian (Head — Engineering), M. Anitha (Head — Quality Assurance))
  

---

### Slide 2 — Purpose & Scope

- **Layout:** Two-Column Scope & Applicability Layout
- **Visual Guidance:** Render a balanced two-column layout separating Purpose/Applicability on the left from Scope/Explicit Exclusions on the right.

**Left Column — Purpose & Objectives**
- **Purpose:** This Standard Operating Procedure (SOP) establishes standardized rules for performing routine preventive maintenance (PM), scheduled mechanical and sensor inspections, and periodic equipment readiness checks on GxP manufacturing and laboratory equipment. Adherence ensures equipment operates within validated tolerances, minimizes unplanned breakdowns, and prevents product contamination.
  - **Source citation:** 1.0 Purpose | p. 1

**Right Column — Scope & Exclusions**
- **Scope:** This SOP applies to all scheduled preventive maintenance, periodic visual and mechanical inspections, seal and gasket checks, lubrication, and routine equipment verification checks conducted across Oral Solid Dosage (OSD) Manufacturing Suites and Quality Control Laboratories.
  - **Explicit Exclusions:** This procedure does not govern initial capital equipment commissioning or qualification (IQ/OQ/PQ protocols), routine batch operation of manufacturing machinery, or standalone product-changeover equipment cleaning and disinfection procedures.
  - **Source citation:** 2.0 Scope | p. 1
- **Footer Citation:** 1.0 Purpose | p. 1; 2.0 Scope | p. 1

---

### Slide 3 — Roles & Responsibilities

- **Layout:** Responsibility Matrix / Role Cards
- **Visual Guidance:** Render each role and its exact responsibilities cleanly in a structured responsibility matrix or aligned role cards.

| Role | Responsibilities | Source |
| --- | --- | --- |
| Engineering Technician | Executes scheduled PM tasks, applies Lockout/Tagout (LOTO) controls, completes equipment-specific checklists, performs no-load trial runs, and updates the Equipment History Card. | 3.0 Responsibilities \| p. 1 |
| Engineering Supervisor | Maintains the Annual Preventive Maintenance Schedule, issues work orders, verifies completed checklists within 24 hours, and evaluates spare part equivalency. | 3.0 Responsibilities \| p. 1 |
| Production / Laboratory Supervisor | Releases equipment in clean, batch-free condition prior to maintenance, verifies post-maintenance cleanliness, and signs equipment handover records. | 3.0 Responsibilities \| p. 1 |
| Quality Assurance (QA) | Reviews overdue PM deviations, approves non-like-for-like spare part replacements through Change Control, determines requalification requirements, and audits maintenance records. | 3.0 Responsibilities \| p. 2 |

- **Verbatim Limits:** 24 hours
- **Footer Citation:** 3.0 Responsibilities | p. 1; 3.0 Responsibilities | p. 2

---

### Slide 4 — Definitions and Abbreviations

- **Layout:** Structured Term & Definition Table
- **Visual Guidance:** Render a clean two-column Term / Definition table so operators can scan terminology quickly.

| Term / Topic | Definition | Source |
| --- | --- | --- |
| Preventive Maintenance (PM) | Planned, periodic inspection, lubrication, adjustment, or wear-part replacement performed at defined intervals to keep equipment in a validated state. | 4.0 Definitions and Abbreviations \| p. 2 |
| LOTO (Lockout/Tagout) | Physical isolation and locking of electrical, pneumatic, steam, or hydraulic energy sources with a personal padlock and identification tag before servicing. | 4.0 Definitions and Abbreviations \| p. 2 |
| Grace Window | Maximum permitted calendar-day tolerance before or after a scheduled PM due date without initiating a formal QMS Deviation. | 4.0 Definitions and Abbreviations \| p. 2 |
| Like-for-Like Replacement | Replacement of a worn component with an identical OEM part number, material of construction, and technical specification that does not alter validated performance. | 4.0 Definitions and Abbreviations \| p. 2 |
| Equipment History Card | Controlled chronological log capturing all preventive maintenance, breakdowns, part replacements, and QA dispositions for a specific equipment asset ID. | 4.0 Definitions and Abbreviations \| p. 2 |

- **Footer Citation:** 4.0 Definitions and Abbreviations | p. 2

---

### Slide 5 — Covered Equipment, Tools, and Approved Spares (Part 1 of 2)

- **Layout:** Structured Equipment & Materials Table
- **Visual Guidance:** Render any governing mandate above the table and display all equipment, specifications, and control requirements in an aligned table.
- **Part:** Part 1 of 2
- **Governing Requirement (Covered Equipment, Tools, and Approved Spares):** Only calibrated inspection instruments, approved OEM replacement spares, and certified food/pharma-grade consumables listed below shall be used during routine maintenance activities.
  - **Source citation:** 5.0 Covered Equipment, Tools, and Approved Spares | p. 2

| Equipment / Tool Category | Covered Asset IDs / Approved Specification | Control Requirement | Source |
| --- | --- | --- | --- |
| Compression & Granulation Units | EQ-PRD-014 (Rotary Tablet Press), EQ-PRD-019 (Rapid Mixer Granulator), EQ-PRD-022 (Fluid Bed Dryer) | Included on Annual PM Master Schedule | 5.0 Covered Equipment, Tools, and Approved Spares \| p. 2 |
| Laboratory Utility & Thermal Units | EQ-QC-005 (Walk-in Stability Chamber), EQ-QC-011 (Autoclave), EQ-QC-018 (Laboratory Vacuum Pump) | Included on Annual PM Master Schedule | 5.0 Covered Equipment, Tools, and Approved Spares \| p. 2 |
| Calibrated Maintenance Instruments | Digital Torque Wrench (range 5–50 N·m), Infrared Thermometer, Differential Pressure Manometer | Must carry valid calibration label within due date | 5.0 Covered Equipment, Tools, and Approved Spares \| p. 2 |

- **Verbatim Limits:** 5–50 N·m
- **Footer Citation:** 5.0 Covered Equipment, Tools, and Approved Spares | p. 2

---

### Slide 6 — Covered Equipment, Tools, and Approved Spares (Part 2 of 2)

- **Layout:** Structured Equipment & Materials Table
- **Visual Guidance:** Render any governing mandate above the table and display all equipment, specifications, and control requirements in an aligned table.
- **Part:** Part 2 of 2
| Equipment / Tool Category | Covered Asset IDs / Approved Specification | Control Requirement | Source |
| --- | --- | --- | --- |
| Lubricants & Seals | NSF H1 certified food-grade synthetic oil/grease; USP Class VI silicone/EPDM gaskets and O-rings | Batch certificate of analysis (CoA) verified prior to issue | 5.0 Covered Equipment, Tools, and Approved Spares \| p. 2 |
| Dedicated GxP Tool Kit | Stainless-steel (SS 316) shadow-board maintenance tool kit | Tool count reconciled before and after every job | 5.0 Covered Equipment, Tools, and Approved Spares \| p. 2 |
- **Footer Citation:** 5.0 Covered Equipment, Tools, and Approved Spares | p. 2

---

### Slide 7 — Safety, Energy Isolation (LOTO), and Work Permits (Part 1 of 2)

- **Layout:** Safety Warning Cards
- **Visual Guidance:** Render safety mandates, LOTO controls, permits, and PPE requirements as high-contrast warning callout cards using amber/red accents.
- **Part:** Part 1 of 2
- **WARNING — CRITICAL SAFETY MANDATE:** Never remove mechanical guards, open electrical control cabinets, or reach into moving drive assemblies until zero-energy state is physically verified and personal Lockout/Tagout (LOTO) devices are affixed.
  - **Source citation:** 6.0 Safety, Energy Isolation (LOTO), and Work Permits | p. 3
- **WARNING — Energy Isolation & LOTO:** Switch off main electrical isolators, bleed compressed air lines to 0 bar, close steam/chilled-water isolation valves, affix a personal numbered padlock and danger tag, and test the start push-button to confirm zero-energy state before starting inspection.
  - **Verbatim Limits:** 0 bar
  - **Source citation:** 6.1 Energy Isolation & LOTO | p. 3
- **WARNING — Work Permit Authorization:** Obtain a signed General Maintenance Work Permit from Engineering and Area Production before commencing work. Any task involving grinding, welding, or open heat requires a separate Hot Work Permit approved by EHS and QA.
  - **Source citation:** 6.2 Work Permit Authorization | p. 3
- **Footer Citation:** 6.0 Safety, Energy Isolation (LOTO), and Work Permits | p. 3; 6.1 Energy Isolation & LOTO | p. 3; 6.2 Work Permit Authorization | p. 3

---

### Slide 8 — Safety, Energy Isolation (LOTO), and Work Permits (Part 2 of 2)

- **Layout:** Safety Warning Cards
- **Visual Guidance:** Render safety mandates, LOTO controls, permits, and PPE requirements as high-contrast warning callout cards using amber/red accents.
- **Part:** Part 2 of 2
- **WARNING — Personal Protective Equipment (PPE):** Wear safety shoes, impact-resistant safety goggles, cut-resistant gloves for sharp mechanical parts, insulated electrical gloves (Class 0) for panel checks, and area-mandated cleanroom gowning when entering Grade D/C manufacturing suites.
  - **Verbatim Limits:** Class 0
  - **Source citation:** 6.3 Personal Protective Equipment (PPE) | p. 3
- **WARNING — Chemical & Lubricant Hygiene:** Handle NSF H1 lubricants using clean, dedicated applicators and wipe excess oil immediately with lint-free isopropyl alcohol (70% v/v) wipes so no lubricant contacts product-facing surfaces.
  - **Verbatim Limits:** 70% v/v
  - **Source citation:** 6.4 Chemical & Lubricant Hygiene | p. 3
- **Footer Citation:** 6.3 Personal Protective Equipment (PPE) | p. 3; 6.4 Chemical & Lubricant Hygiene | p. 3

---

### Slide 9 — Pre-Maintenance Checks and Status Tagging

- **Layout:** Pre-Operation Verification Checklist
- **Visual Guidance:** Render pre-operation readiness items as a clean read-only verification checklist with clear check indicators.
- [ ] **Verify Schedule & Work Order:** Review the Annual PM Schedule and open the assigned PM work order at least 24 hours before the scheduled due date to confirm required OEM spares are available in Engineering Stores.
  - **Verbatim Limits:** at least 24 hours
  - **Source citation:** 7.1 Pre-Maintenance Checks and Status Tagging | p. 3
- [ ] **Confirm Batch-Free & Cleaned State:** Verify with the Production or Laboratory Supervisor that no active batch, raw material, or analytical sample is present and that the equipment carries a valid "CLEANED" status label.
  - **Source citation:** 7.1 Pre-Maintenance Checks and Status Tagging | p. 3
- [ ] **Check Instrument Calibration Status:** Inspect the calibration stickers on the digital torque wrench, infrared thermometer, and pressure manometer; reject any instrument whose calibration expires within the current day.
  - **Source citation:** 7.1 Pre-Maintenance Checks and Status Tagging | p. 3
- [ ] **Reconcile Shadow-Board Tools:** Count and record all SS 316 tools taken into the cleanroom or manufacturing suite on the PM Checklist prior to opening equipment panels.
  - **Source citation:** 7.1 Pre-Maintenance Checks and Status Tagging | p. 3
- [ ] **Affix Maintenance Status Tag:** Remove or cover the operational readiness tag and prominently affix a red "UNDER MAINTENANCE — DO NOT OPERATE" status tag displaying the equipment ID, date, time, and technician initials.
  - **Source citation:** 7.1 Pre-Maintenance Checks and Status Tagging | p. 3
- **Footer Citation:** 7.1 Pre-Maintenance Checks and Status Tagging | p. 3

---

### Slide 10 — Mechanical Inspection, Lubrication, and Wear-Part Servicing

- **Layout:** Numbered Step Sequence / Process Flow
- **Visual Guidance:** Render ordered execution steps sequentially as numbered step cards or a linear process flow preserving exact step order and sub-actions.
1. **Exterior & Guard Inspection:** Inspect safety interlock switches, acrylic guards, emergency-stop mushrooms, and stainless-steel housings for cracks, corrosion, loose fasteners, or damaged grounding straps.
   - **Source citation:** 7.2.1 Mechanical Inspection, Lubrication, and Wear-Part Servicing | p. 4
2. **Seal, Gasket, and Filter Inspection:** Inspect product-contact and utility gaskets, silicone door seals, and intake/exhaust HEPA or cartridge filters for tears, hardening, discoloration, or air bypass; replace any degraded seal using verified USP Class VI spares.
   - **Source citation:** 7.2.1 Mechanical Inspection, Lubrication, and Wear-Part Servicing | p. 4
3. **Drive Belt, Chain, and Bearing Check:** Inspect drive belts for fraying and verify belt deflection is within 8–12 mm under moderate thumb pressure; inspect bearings for abnormal play or grease leakage and lubricate designated grease nipples with NSF H1 grease only.
   - **Verbatim Limits:** 8–12 mm
   - **Source citation:** 7.2.1 Mechanical Inspection, Lubrication, and Wear-Part Servicing | p. 4
4. **Fastener Torque & Pneumatic Check:** Verify structural flange bolts and guard mounts using the calibrated torque wrench tightened to 18–22 N·m; inspect pneumatic tubing, filter-regulator-lubricator (FRL) bowls, and solenoid valves for air leaks and drain condensate traps.
   - **Verbatim Limits:** 18–22 N·m
   - **Source citation:** 7.2.1 Mechanical Inspection, Lubrication, and Wear-Part Servicing | p. 4
- **Footer Citation:** 7.2.1 Mechanical Inspection, Lubrication, and Wear-Part Servicing | p. 4

---

### Slide 11 — Trial Run, Line Clearance, and Operational Handover

- **Layout:** Numbered Step Sequence / Process Flow
- **Visual Guidance:** Render ordered execution steps sequentially as numbered step cards or a linear process flow preserving exact step order and sub-actions.
1. **Reassembly & Tool Reconciliation:** Reinstall all guards and panels securely, remove all spent rags and replaced wear parts from the room, and perform a 100% shadow-board tool count reconciliation before energizing equipment.
   - **Verbatim Limits:** 100%
   - **Source citation:** 7.2.2 Trial Run, Line Clearance, and Operational Handover | p. 4
2. **LOTO Removal & No-Load Trial Run:** Verify personnel are clear, remove personal LOTO padlocks, restore utilities, and execute a 15-minute continuous no-load trial run while monitoring motor vibration, bearing housing temperature (must remain ≤ 65 °C), and interlock stop response.
   - **Verbatim Limits:** 15-minute; ≤ 65 °C
   - **Source citation:** 7.2.2 Trial Run, Line Clearance, and Operational Handover | p. 4
3. **Post-Maintenance Cleaning Coordination:** Notify Production or Laboratory personnel to perform post-maintenance cleaning and sanitization in accordance with the applicable cleaning SOP whenever any product-contact surface or interior chamber was opened.
   - **Source citation:** 7.2.2 Trial Run, Line Clearance, and Operational Handover | p. 4
4. **Status Tag Update & Handover:** Upon satisfactory trial-run results and supervisor verification, remove the "UNDER MAINTENANCE" tag, affix the updated "NEXT PM DUE" calibration/maintenance status label, and complete joint handover sign-off with the User Department.
   - **Source citation:** 7.2.2 Trial Run, Line Clearance, and Operational Handover | p. 4
- **Footer Citation:** 7.2.2 Trial Run, Line Clearance, and Operational Handover | p. 4

---

### Slide 12 — Maintenance Frequencies, Operating Tolerances, and Grace Windows (Part 1 of 3)

- **Layout:** Technical Parameter & Frequency Table
- **Visual Guidance:** Render any governing rule above the table and present parameters, frequencies, tolerances, and escalation triggers in a full-width aligned table.
- **Part:** Part 1 of 3
- **Governing Requirement (Maintenance Frequencies, Operating Tolerances, and Grace Windows):** All scheduled inspections and preventive maintenance tasks shall adhere strictly to the intervals, grace windows, and quantitative acceptance limits defined below.
  - **Source citation:** 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows | p. 4

| Maintenance / Inspection Parameter | Required Frequency | Permitted Grace Window / Acceptance Limit | Escalation Trigger | Source |
| --- | --- | --- | --- | --- |
| Pre-Shift Visual & Safety Interlock Check | Daily (before first shift) | 0 days grace; interlock must stop drive within ≤ 2 seconds | Immediate hold; tag "OUT OF SERVICE" | 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows \| p. 4 |
| Monthly Routine PM & Filter/FRL Check | Every 30 calendar days | ±5 calendar days grace window | QMS Deviation if exceeded | 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows \| p. 4 |
| Quarterly Mechanical, Belt & Seal Inspection | Every 90 calendar days | ±10 calendar days grace window; belt deflection 8–12 mm | QMS Deviation if exceeded | 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows \| p. 4 |

- **Verbatim Limits:** 0 days; ≤ 2 seconds; 30 calendar days; ±5 calendar days; 90 calendar days; ±10 calendar days; 8–12 mm
- **Footer Citation:** 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows | p. 4

---

### Slide 13 — Maintenance Frequencies, Operating Tolerances, and Grace Windows (Part 2 of 3)

- **Layout:** Technical Parameter & Frequency Table
- **Visual Guidance:** Render any governing rule above the table and present parameters, frequencies, tolerances, and escalation triggers in a full-width aligned table.
- **Part:** Part 2 of 3
| Maintenance / Inspection Parameter | Required Frequency | Permitted Grace Window / Acceptance Limit | Escalation Trigger | Source |
| --- | --- | --- | --- | --- |
| Half-Yearly / Annual Comprehensive PM | Every 180 / 365 calendar days | ±15 calendar days grace window | QMS Deviation if exceeded | 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows \| p. 5 |
| Flange & Guard Fastener Torque | Each Quarterly / Annual PM | 18–22 N·m (calibrated torque wrench) | Replace stripped thread / fastener | 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows \| p. 5 |
| Compressed Air Utility Supply Pressure | Monthly & Post-PM Trial Run | 4.0–4.5 bar regulated pressure | Adjust/replace FRL regulator | 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows \| p. 5 |

- **Verbatim Limits:** 365 calendar days; ±15 calendar days; 18–22 N·m; 4.0–4.5 bar
- **Footer Citation:** 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows | p. 5

---

### Slide 14 — Maintenance Frequencies, Operating Tolerances, and Grace Windows (Part 3 of 3)

- **Layout:** Technical Parameter & Frequency Table
- **Visual Guidance:** Render any governing rule above the table and present parameters, frequencies, tolerances, and escalation triggers in a full-width aligned table.
- **Part:** Part 3 of 3
| Maintenance / Inspection Parameter | Required Frequency | Permitted Grace Window / Acceptance Limit | Escalation Trigger | Source |
| --- | --- | --- | --- | --- |
| HEPA Filter Differential Pressure (FBD / Dryer) | Monthly & Quarterly PM | 80–250 Pa across filter bank | Replace HEPA filter & perform integrity test | 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows \| p. 5 |
| Bearing Housing Temperature (No-Load Trial) | Post-PM 15-minute trial run | ≤ 65 °C measured by calibrated IR thermometer | Abort run; initiate breakdown repair | 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows \| p. 5 |

- **Verbatim Limits:** 80–250 Pa; 15-minute; ≤ 65 °C
- **Footer Citation:** 7.3 Maintenance Frequencies, Operating Tolerances, and Grace Windows | p. 5

---

### Slide 15 — Breakdowns, Overdue PM, and Requalification Escalation Controls (Part 1 of 2)

- **Layout:** Conditional Escalation Cards / Decision Flow
- **Visual Guidance:** Render conditional triggers, hold/tag actions, and escalation paths as clear If -> Then -> Escalate cards or a clean decision flow.
- **Part:** Part 1 of 2
- **Trigger / Action (Overdue PM Control):** If scheduled preventive maintenance cannot be completed within the permitted grace window (±5, ±10, or ±15 calendar days), immediately place the equipment on hold with an "OUT OF SERVICE" tag and initiate a formal QMS Deviation within 24 hours.
  - **Verbatim Limits:** ±15 calendar days; 24 hours
  - **Source citation:** 7.4 Breakdowns, Overdue PM, and Requalification Escalation Controls | p. 5
- **Trigger / Action (Exception for Idle / Mothballed Equipment):** Equipment formally placed under QA-approved "DECOMMISSIONED / IDLE STORAGE" status is exempt from monthly and quarterly PM intervals; however, a full Annual PM and QA clearance must be completed prior to returning the unit to GxP service.
  - **Source citation:** 7.4 Breakdowns, Overdue PM, and Requalification Escalation Controls | p. 5
- **Trigger / Action (Failed Inspection or Interlock Fault):** If any safety interlock fails to trip within 2 seconds, or if bearing temperature exceeds 65 °C during the 15-minute trial run, abort handover immediately, retain the "OUT OF SERVICE" tag, and notify Engineering Supervisor and QA.
  - **Verbatim Limits:** 2 seconds; 65 °C; 15-minute
  - **Source citation:** 7.4 Breakdowns, Overdue PM, and Requalification Escalation Controls | p. 5
- **Footer Citation:** 7.4 Breakdowns, Overdue PM, and Requalification Escalation Controls | p. 5

---

### Slide 16 — Breakdowns, Overdue PM, and Requalification Escalation Controls (Part 2 of 2)

- **Layout:** Conditional Escalation Cards / Decision Flow
- **Visual Guidance:** Render conditional triggers, hold/tag actions, and escalation paths as clear If -> Then -> Escalate cards or a clean decision flow.
- **Part:** Part 2 of 2
- **Trigger / Action (Like-for-Like vs. Non-Like-for-Like Spare Replacement):** Like-for-like OEM replacement of routine wear parts (belts, gaskets, filters) requires documentation in the Equipment History Card and Engineering Supervisor verification. If a non-like-for-like component, PLC module, sensor model, or product-contact metallurgy is replaced, halt maintenance and initiate a formal Change Control with QA to determine whether partial or full IQ/OQ/PQ requalification is required.
  - **Source citation:** 7.4 Breakdowns, Overdue PM, and Requalification Escalation Controls | p. 5
- **Trigger / Action (Repeated Breakdown Escalation):** If the same equipment experiences 3 or more unplanned breakdowns for a similar failure mode within any 90-day rolling period, Engineering must initiate a CAPA root-cause investigation with QA.
  - **Verbatim Limits:** 90-day
  - **Source citation:** 7.4 Breakdowns, Overdue PM, and Requalification Escalation Controls | p. 5
- **Footer Citation:** 7.4 Breakdowns, Overdue PM, and Requalification Escalation Controls | p. 5

---

### Slide 17 — Maintenance Documentation, Logs, and Archival

- **Layout:** Documentation & Records Table
- **Visual Guidance:** Render required forms, logbooks, review SLAs, and retention rules in a clean records table or structured compliance cards.

| Record / Control | Requirement | Source |
| --- | --- | --- |
| Contemporaneous Recording | Record all inspection readings, measured torque/pressure/temperature values, spare part lot numbers, and tool counts directly on the Equipment-Specific PM Checklist (FORM-ENG-047-A) in permanent blue or black ink at the time of execution. | 7.5 Maintenance Documentation, Logs, and Archival \| p. 5 |
| Equipment History Card Update | Enter a summary of every completed PM, replaced component, and work order number into the Equipment Maintenance History Card (FORM-ENG-047-B) on the same shift. | 7.5 Maintenance Documentation, Logs, and Archival \| p. 5 |
| Dual Verification & QA Review | The Engineering Supervisor must review and counter-sign completed checklists within 24 hours of task completion; QA performs monthly audits of the Annual PM Schedule compliance rate. | 7.5 Maintenance Documentation, Logs, and Archival \| p. 6 |
| Record Retention | Archive completed PM checklists, work permits, lubricant CoAs, and Equipment History Cards in the controlled Engineering/QA archive for a minimum of 7 years, or 1 year past equipment retirement, whichever is longer. | 7.5 Maintenance Documentation, Logs, and Archival \| p. 6 |

- **Verbatim Limits:** 24 hours; minimum of 7 years; 1 year
- **Footer Citation:** 7.5 Maintenance Documentation, Logs, and Archival | p. 5; 7.5 Maintenance Documentation, Logs, and Archival | p. 6

---

### Slide 18 — References & Related Documents

- **Layout:** Structured Reference List
- **Visual Guidance:** Render referenced regulations, guidelines, and related SOP documents as a clean structured reference list.
- **References:** ICH Q7 — Good Manufacturing Practice Guide for Active Pharmaceutical Ingredients (Section 5: Process Equipment). 21 CFR Part 211.67 — Equipment Cleaning and Maintenance. SOP-QA-012 — Deviation and Non-Conformance Management. SOP-QA-018 — Change Control Management and Requalification Impact Assessment. SOP-EHS-004 — Lockout/Tagout (LOTO) and Permit-to-Work Controls.
  - **Source citation:** 8.0 References | p. 6
- **Footer Citation:** 8.0 References | p. 6

---

### Slide 19 — Annexures & Reference Forms

- **Layout:** Structured Forms & Annexures Table
- **Visual Guidance:** Render referenced forms, annexures, and document IDs in a clean scannable reference layout without omitting form numbers or revision controls.
- **[FORM-ENG-047-A]** (blank_form) — Equipment Routine Preventive Maintenance
  - **Purpose:** Original source reference
  - **Source citation:** `Annexure 1 FORM-ENG-047-A: Equipment Routine Preventive Maintenance | p. 6`
- **[FORM-ENG-047-B]** (blank_form) — Equipment Maintenance History Card (Blank
  - **Purpose:** Original source reference
  - **Source citation:** `Annexure 2 FORM-ENG-047-B: Equipment Maintenance History Card (Blank | p. 7`
- **Footer Citation:** Annexure 1 FORM-ENG-047-A: Equipment Routine Preventive Maintenance | p. 6; Annexure 2 FORM-ENG-047-B: Equipment Maintenance History Card (Blank | p. 7
