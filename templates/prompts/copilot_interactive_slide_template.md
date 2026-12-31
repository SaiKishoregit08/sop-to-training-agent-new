# COPILOT_CREATE_INTERACTIVE_SLIDE_PROMPT — Per-Slide Interactive Skill Specification

<!--
  Skill-specific prompt compilation template for Microsoft PowerPoint Copilot @Create Interactive Slide.
  Populated deterministically from validated IntermediateJSONPackage, SlidePlan, and InteractiveStoryboard ONLY.
-->

## 1. Document, Skill Target & GxP Governance Header

- **SOP ID:** `{{SOP_ID}}`
- **SOP Title:** `{{SOP_TITLE}}`
- **Version:** `{{SOP_VERSION}}`
- **Effective Date:** `{{EFFECTIVE_DATE}}`
- **Department:** `{{DEPARTMENT}}`
- **SOP Category:** {{SUBCATEGORY_NAME}}
- **Training Rigor:** `{{TRAINING_RIGOR}}`
- **Approval Status:** `{{APPROVAL_STATUS}}`
{{WATERMARK_HEADER_LINE}}
- **Target Copilot Skill:** `{{VENDOR_DISPLAY_NAME}}` (`{{VENDOR_ID}}`)
- **Slide Scope:** {{SLIDE_SCOPE_LABEL}}

---

## 2. Copilot @Create Interactive Slide Rules, Capability Posture & GxP Guardrails

Use each interactive slide section below directly as an independent **Microsoft PowerPoint Copilot `@Create Interactive Slide`** prompt (each begins with `Use @Create Interactive Slide to...`):

1. **Authoritative Source Grounding Over Deck-Wide Lookup:** Each prompt asks Copilot to scan existing presentation slides for helpful prerequisites and context, while treating the verified SOP rules, numerical limits, operators, safety warnings, and `Section | p. N` citations inside that slide prompt as authoritative. Report any discrepancy instead of inventing content.
2. **Visual-First Scene Priority (~70 percent illustration / ~30 percent dynamic details):** Prioritize conceptual equipment, facility, process, safety, or document illustrations paired with a click-to-highlight interaction and dynamic right-hand details panel that replaces prior details when another object is chosen.
3. **Copilot Skill Capability Posture & Honest Fallback:**
{{VENDOR_CAPABILITY_BLOCK}}
   - Treat `@Create Interactive Slide` runtime execution (HTML rendering, hover tooltips, dynamic overlays, deck-wide context lookup) as **UNVERIFIED** until tested directly inside the target Copilot environment.
   - Where native skill execution is unavailable, preserve the same interactive learning flow via native `On Click` highlight/reveal animations or linked detail visual-state slides (`S<N>-D01`...) with explicit `Return to Slide <N>` navigation.
4. **No Quizzes & Simulation-Only Boundary:** All checklists, dialogues, and simulations are strictly training-only (never live GMP authorization or e-signatures). Quizzes, polls, knowledge checks, and assessment questions are strictly prohibited.
5. **Watermark Enforcement:** {{WATERMARK_RULE}}

---

## 3. Interactive Slide-by-Slide Storyboard Plan

{{INTERACTIVE_SLIDES_BLOCK}}
