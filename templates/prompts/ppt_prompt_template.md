# POWERPOINT_TRAINING_PROMPT — Deterministic Generation Specification

<!--
  Reusable prompt compilation template for src/prompt_engine/compiler.py.
  All {{PLACEHOLDER}} tokens MUST be populated deterministically from the
  validated Intermediate JSON Package and paginated Slide Plan ONLY.
-->

## 1. Document & GxP Governance Header

- **SOP ID:** `{{SOP_ID}}`
- **SOP Title:** `{{SOP_TITLE}}`
- **Version:** `{{SOP_VERSION}}`
- **Effective Date:** `{{EFFECTIVE_DATE}}`
- **Department:** `{{DEPARTMENT}}`
{{CLASSIFICATION_HEADER_LINE}}
{{TRAINING_RIGOR_HEADER_LINE}}
- **Approval Status:** `{{APPROVAL_STATUS}}`
{{WATERMARK_HEADER_LINE}}
{{SOURCE_PDF_HEADER_LINE}}

---

## 2. Mandatory Rendering & GxP Guardrails for External PPT Generator

You are generating a regulated Pharmaceutical/Life Sciences GxP SOP Training Deck from the exact slide plan below. Follow every rule without exception:

Generate exactly `{{TOTAL_SLIDES}}` slides matching Section 3 below. Each slide card in Section 3 is delimited by `---` and begins with `### Slide N — <Title>`. Preserve the exact slide count, exact slide sequence, and exact slide titles—do **NOT** merge, skip, condense, or rearrange slides. Do NOT print slide counts, prompt headers, or internal metadata as slide content.

{{CONTENT_FIDELITY_RULE}}
2. **Visible Source Citation:** Every content slide MUST display only its source section and page (for example, `Section X.Y | p. N`) in a consistent footer. Do not add internal tracking codes to the slide.
3. **Strict No-Question Rule:** Do **NOT** generate any learner quizzes, knowledge checks, polls, reflection prompts, Q&A tests, or assessment slides anywhere in the presentation.
4. **Watermark Enforcement:** If `{{WATERMARK_BANNER}}` is non-empty (`NOT APPROVED / INTERNAL REVIEW`), render it prominently on the Title Slide and in the header of every subsequent slide.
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
- **Complete Visible Content:** {{VISIBLE_CONTENT_DESIGN_RULE}}
- **No Unnecessary Clutter:** Use icons or simple process graphics sparingly and only when they clarify the supplied content. Do not add stock photography, decorative scenes, unsupported data, or unstated steps.
- **Consistent Recurring Chrome:** Keep title placement, continuation labels (`Part X of N` when a topic spans multiple slides), source footer placement, and watermark treatment uniform across all slides.

{{OPTIONAL_BRANDING_SECTION}}

---

## 3. Slide-by-Slide Generation Plan

### Slide 1 — Title & Document Control
- **Slide Type:** Title & GxP Metadata Overview
- **Title:** `{{SOP_ID}}: {{SOP_TITLE}}`
{{TITLE_SUBTITLE}}
{{TITLE_WATERMARK_LINE}}
- **Metadata Block:**
  - Department: `{{DEPARTMENT}}`
  - Approval Status: `{{APPROVAL_STATUS}}` ({{APPROVED_BY}})
  {{DOCUMENT_REFERENCE_LINE}}

<!-- BEGIN_MODULE_SLIDES_LOOP -->
### Slide {{SLIDE_NUMBER}} — {{SLIDE_TITLE}}

{{SLIDE_METADATA_BLOCK}}
{{REQUIREMENTS_BULLET_BLOCK}}
- **Footer Citation:** {{FOOTER_CITATION}}
<!-- END_MODULE_SLIDES_LOOP -->

<!-- BEGIN_ANNEXURE_SLIDES_LOOP -->
### Slide {{SLIDE_NUMBER}} — {{SLIDE_TITLE}}

{{ANNEXURE_METADATA_BLOCK}}
{{ANNEXURES_BULLET_BLOCK}}
- **Footer Citation:** {{FOOTER_CITATION}}
<!-- END_ANNEXURE_SLIDES_LOOP -->
