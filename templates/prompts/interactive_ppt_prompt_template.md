# INTERACTIVE_POWERPOINT_TRAINING_PROMPT — Visual-First & Learner-Responsive Specification

<!--
  Vendor-aware interactive prompt compilation template for src/prompt_engine/interactive_compiler.py.
  All {{PLACEHOLDER}} tokens MUST be populated deterministically from the validated
  IntermediateJSONPackage, SlidePlan, and InteractiveStoryboard ONLY.
-->

## 1. Document, Vendor & GxP Governance Header

- **SOP ID:** `{{SOP_ID}}`
- **SOP Title:** `{{SOP_TITLE}}`
- **Version:** `{{SOP_VERSION}}`
- **Effective Date:** `{{EFFECTIVE_DATE}}`
- **Department:** `{{DEPARTMENT}}`
- **SOP Category:** {{SUBCATEGORY_NAME}}
- **Training Rigor:** `{{TRAINING_RIGOR}}`
- **Approval Status:** `{{APPROVAL_STATUS}}`
{{WATERMARK_HEADER_LINE}}
- **Target PPT Generator:** `{{VENDOR_DISPLAY_NAME}}` (`{{VENDOR_ID}}`)
- **Slide Scope:** {{SLIDE_SCOPE_LABEL}}

---

## 2. Design Principles, Interactivity & GxP Guardrails

Create an **interactive, visual-first, learner-responsive e-learning PowerPoint presentation** targeting **{{VENDOR_DISPLAY_NAME}}** using the slide storyboard in Section 3. Follow every rule below:

1. **Exact SOP Fidelity & Always-Visible Critical Facts:** Preserve every requirement, numerical limit, comparison operator, tolerance, frequency, grace window, exception, escalation trigger, responsible role, and source citation (`Section | p. N`) verbatim in sense and numbers. Never invent equipment specifications, facility layouts, or unstated numeric values, and never hide mandatory rules or safety warnings solely inside optional click overlays or speaker notes.
2. **Visual-First Slide Composition (~70 percent visual / 30 percent text preference):** On primary visual learning slides, prioritize ~70 percent conceptual illustrations, clickable diagrams, scene graphics, gauges, timelines, or process flows and ~30 percent scannable callouts and citations—treating this as a flexible layout preference rather than a rigid quota. Avoid turning non-tabular content into repetitive boxes or unnecessary tables; use structured Markdown tables only where multi-column technical comparisons genuinely aid accuracy.
3. **Genuine Interactive Mechanics & Honest Fallback:**
{{VENDOR_CAPABILITY_BLOCK}}
   - Implement real PowerPoint object-triggered actions (`Animations -> Trigger -> On Click of <shape>`, `Morph`, `Zoom`, Entrance/Emphasis/Exit effects, or `Action Settings -> Hyperlink to Slide`). Place non-overlapping transparent no-fill hitboxes directly over illustrated components for scene hotspots, include an explicit **Close (`CLS_*`)** Exit animation to restore neutral state, and set **Learner-Triggered Only (no auto-play)**. Where native multi-trigger overlays or macro-free live progress counters are **UNVERIFIED** or **UNSUPPORTED**, build the specified linked visual-state fallback slides with working **Return** links. Never add decorative controls that perform no action in Slide Show mode, and do not assume prompt instructions alone verify runtime Slide Show behavior.
4. **Standard Navigation & Reset Controls Across Every Slide:** Include working action buttons on every content slide for **Previous** (`Previous Slide`), **Next** (`Next Slide`), **Home** (`Slide 1`), and **Replay / Reset** (restores the slide's initial neutral/unchecked/Step-1 visual state and closes open callouts). Set slide transitions to manual click (**Auto-Advance: Off**).
5. **Interactive Checklists & Paired Illustration Hotspots:** For readiness/verification checklists, never pre-draw static green checkmarks. Render all items initially **UNCHECKED (`☐`)** alongside a Training Progress Indicator (`0 of N`). Clicking a card highlights it, animates `☐ → ☑`, displays the instructor explanation, and highlights the paired component inside the scene illustration.
6. **Procedure Sequence, Timing & Simulation-Only Rules:** Lock mandatory procedure order on sequential animations/simulations and clearly separate accelerated slide animation durations (`250-450 ms`) from SOP-mandated process durations. All interactions are **training simulations only**—never represent learner actions as live GMP execution, QA release, or electronic signatures, and **never** add scored quizzes, knowledge checks, polls, or assessment questions. Display only `Section | p. N` citations on slides (omit internal tracking IDs).
7. **Watermark Enforcement:** {{WATERMARK_RULE}}

---

## 3. Interactive Slide-by-Slide Storyboard Plan

{{INTERACTIVE_SLIDES_BLOCK}}
