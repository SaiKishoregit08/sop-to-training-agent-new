# Phase 10E instructional quality and visual readability validation

**Disposition** REVIEW REQUIRED · **Rollout** HELD · **Review date** 9 December 2026

The opt-in review passed source fidelity on the exact Phase 10D ENG-047 and WH-082 PowerPoints and confirmed all 14 source-supported visual relationships in the saved decks. Every slide was rendered and inspected. ENG slide 11 has a HIGH projection-readability finding for the preserved original checklist. Phase 10E acceptance for rollout is incomplete while that finding remains open. WH-082 has no automated HIGH or BLOCKER findings. SME/QA, operator comprehension and classroom review remain open for both pilots.

## Audit and validation boundary

| Existing layer | Existing responsibility | Phase 10E use |
| --- | --- | --- |
| First Stage and `source_grounding_gate.py` | Strict, eligible inventory, verified source spans and citations, complete controlled claims and step ordering. Raw SOP parsing remains at ingestion. | Both pilot source plans were reconstructed from the evidence and checked against the stored Phase 10B storyboards. Synthetic fixtures went through the same strict grounding boundary. |
| `teaching_units.py`, `visual_storyboard.py`, `visual_spec.py` and `validation/visual_spec.py` | Verify authorized teaching transformations and derive source-bound components, facets, quantitative context, condition responses, nodes and edges. | Existing certificates define the questions to evaluate for each slide type. The assessment uses the visible portion of the slide's verified objective and requires only source-supported obligations. |
| `visual_deck_layout.py`, `adaptive_visual_layout.py` and `visual_rendering.py` | Choose physical pages and native objects, estimate fit, retain connected groups, and issue occupancy diagnostics. | Layout estimates inform the comparison. The new checks read actual PowerPoint objects and render output to assess the displayed arrangement. |
| `validation/visual_pptx.py` and existing `final_pptx.py` | Reopen native objects, verify notes, review flags, contents, original bytes and placement, and read native connector binding. The Phase 9 final validator verifies the production path separately. | The new sidecar reuses `validate_visual_powerpoint` for the opt-in pilot and keeps source-fidelity diagnostics separate. Production validation continues through its current entry point. |
| `pptx_render.py` | Use headless LibreOffice to export PDF, check editable text extraction and generate previews. | Renders an exact saved PPTX. Phase 10E additionally matches text within each label's region and measures actual font family, spans, and positions within the preview. Downstream PDF handling is limited to the rendered presentation. |

## New files

| File | Responsibility |
| --- | --- |
| [visual_quality.py](../src/validation/visual_quality.py) | Adds versioned sidecar assessment. Verifies visible roles, actions, thresholds, scopes and source witnesses per slide. Examines actual connector association, alert styling, direction, unsupported joins, reading order, and artwork scale. |
| [visual_readability.py](../src/validation/visual_readability.py) | Measures text bounds, available width, wrapping, font size, color contrast, covers and overlaps. Checks paths across visible text and signs of uneven placement or excess density. |
| [phase10e_validation.py](../samples/phase10e_validation.py) | Reads and hashes the prior pilot files, performs headless previews and the mutation run, runs two controlled fixtures, and writes the reports and labeled contact sheets. |
| [test_visual_quality.py](../tests/test_visual_quality.py) | Regressions for both valid pilots, the original-art review hold, invalid render evidence, and 20 saved-slide mutations. |

Run `.venv/Scripts/python.exe -B -m samples.phase10e_validation` from the repository root. This review path uses current dependencies. Existing application modules, public routes, default ACTUAL_PPT output, prompt and video paths, Streamlit, animation and source contracts received no edits. All 396 offline regression tests passed in 253.74 seconds. Every Phase 10D file was compared by SHA-256 before and after the run. The Phase 9 primary files matched the existing canonical values. [Regression and hashes](../samples/output/phase10e_validation/REGRESSION_TEST_RESULTS.txt)

## Automatic assessment and human judgment

The Pydantic sidecar records source-fidelity, visual-semantics, readability, instructional and artwork findings. It gives each finding a slide or object identity, severity, and a proposed correction. BLOCKER covers obscured, absent, misleading or unsupported mandatory content. HIGH marks a substantial readability or relationship defect. MEDIUM and LOW call for review of density, paragraph length, spacing or presentation details. The recorded automated disposition is held for BLOCKER or HIGH. Passing automated checks leaves the review disposition open.

Readability combines Open XML font sizes and contrast, fitted text estimates using available Arial or Liberation Sans, and actual localized font and text spans from the LibreOffice PDF. Contrast thresholds and minimum label sizes indicate potential legibility issues. Reviewers inspected the rendered views, including card alignment, balanced whitespace, label-to-diagram hierarchy and the separation of operating contexts. A soft density signal considers word count together with evidence scope or wrapped lines. It never drops content or shrinks it. Picture width and effective DPI inform the artwork review. Fine raster text requires actual zoom and visual inspection. None of these tests measures comprehension, viewing distance or Microsoft PowerPoint playback.

## Pilot results

| Measure | ENG-047 | WH-082 |
| --- | ---: | ---: |
| Rendered and reviewed slides | 11 | 1 |
| Native-backed components | 33 of 33 | 3 of 3 |
| Graph nodes and verified visual relationships | 17 and 13 | 2 and 1 |
| Protected facet occurrences and source references | 74 and 15 | 7 and 1 |
| Preserved original images | 3 of 3 | — |
| Baseline BLOCKER / HIGH findings | 0 / 1 | 0 / 0 |

ENG retains the trial duration, clearance and restoration sequence, monitoring criteria, failure trigger and escalation, OUT OF SERVICE tag, supervisor verification and conditional cleaning. It preserves pre- and post-maintenance tool counts in their different action contexts. WH retains the ≤ 20 kg single-operator manual lifting scope, the > 20 kg drum or bulk-container condition, and the three authorized handling alternatives. There were no unsupported branches or backwards arrows in the baseline previews. [Visual semantics validation](../samples/output/phase10e_validation/VISUAL_SEMANTICS_VALIDATION.json) · [Slide-by-slide assessment](../samples/output/phase10e_validation/SLIDE_BY_SLIDE_QUALITY_REVIEW.md)

ENG slide 5 contains 122 visible body words and four distinct evidence scopes. Its 16 pt details and 22 pt callouts fully render, with about 395 pt of usable text width and a measured minimum text-to-background ratio of 5.75:1. Estimated wrapping reaches six lines in one block. The 65 °C comparison appears three times across a callout, detailed row and original-form criterion. Distinct headings preserve pre-shift and trial scope. This review keeps the layout as supporting reference and focuses live instruction on slides 3 and 4. The reviewer can test whether trainees locate each scope quickly enough and request a source-preserving split if necessary. [Readability and geometry](../samples/output/phase10e_validation/READABILITY_AND_GEOMETRY_REPORT.json)

The original table rows on slides 9 and 10 are usable at full preview size. Slide 11 retains all checklist fields and its source region and image bytes. It occupies 44.3% of the slide width, leaving the small reference fields hard to read from a room display. The recommended handling is a verified zoom or handout and a later review of source-linked teaching enlargements. The original stays authoritative. Classroom readiness requires validation of the chosen treatment under the intended conditions. [Artwork review](../samples/output/phase10e_validation/ORIGINAL_ARTWORK_READABILITY.md)

## Mutations, generalization and release readiness

All 20 targeted saved-slide mutations were held. Cases include misleading visual proximity with correct native bindings, a line through a critical value, wrong scope and comparator, moved or covered text, changed responsibility, reduced contrast, unreadable artwork and an unsupported transition. Two additional existing synthetic SOPs reached strict source PASS. The equipment-cleaning fixture uses an intact source fallback for the residue condition, repeated wiping and out-of-use response because the controlled storyboard pattern cannot authorize a native edge for that clause. The cross-page fixture-positioning case retains the locking-pin condition and its two-page citation in editable instruction and record cards. Neither fixture emitted native transitions across separate requirements. These fixtures establish limited coverage of two different known structures. Additional real SOPs, unfamiliar native decision families and representative long-scope classroom decks remain untested. [Mutation results](../samples/output/phase10e_validation/NEGATIVE_MUTATION_RESULTS.md) · [Generalization results](../samples/output/phase10e_validation/GENERALIZATION_TEST_RESULTS.md)

Phase 10F production integration is held. An SME or employee trainer must resolve the high-severity checklist viewing issue, verify the supporting technical card in the proposed teaching sequence, and record employee comprehension in the separate review kit. QA must decide the release disposition, and native PowerPoint static and animation behavior require their deferred validation. Phase 10E used no external AI and invoked no PowerPoint COM or native PowerPoint process. [Reviewer prompts and results form](../samples/output/phase10e_validation/EMPLOYEE_COMPREHENSION_REVIEW.md) · [Separate answer key](../samples/output/phase10e_validation/EMPLOYEE_COMPREHENSION_ANSWER_KEY.md)

## Review artifacts

- [ENG PDF](../samples/output/phase10e_validation/ENG_REVIEW.pdf) · [ENG labeled contact sheet](../samples/output/phase10e_validation/ENG_REVIEW_CONTACT_SHEET.png)
- [WH PDF](../samples/output/phase10e_validation/WH_REVIEW.pdf) · [WH labeled contact sheet](../samples/output/phase10e_validation/WH_REVIEW_CONTACT_SHEET.png)
- [Instructional quality report](../samples/output/phase10e_validation/INSTRUCTIONAL_QUALITY_REPORT.json) · [Phase 10D and 10E comparison](../samples/output/phase10e_validation/PHASE10D_VS_PHASE10E_ASSESSMENT.md)
