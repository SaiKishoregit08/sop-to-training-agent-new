# Phase 8.1 instructional quality verification

**Decision.** The live designer contributed to the actual PowerPoint. Its main contribution was selecting titles and layouts. The reduction in words per slide came primarily from a reusable pagination change. Broader shortening of operational wording still needs independent source verification.

## Why the decks were dense

- Phase 8 combined more content on each slide. Fit and overflow checks kept text inside its shape but did not measure how much employees had to read. ENG-047 reached 153 visible words on one slide and WH-082 reached 185.
- The earlier training-plan contract required complete source wording for operational teaching. The designer could rearrange source text and propose a different layout. Long operational statements generally stayed intact.
- Replay testing demonstrated how the application handled a known storyboard response. The fresh upload exercised live extraction, live storyboard calls, topic validation, the saved deck, and the download through the Streamlit test harness and the production FastAPI route.

## Targeted pipeline changes

- The version 1.1 direct training-plan contract accepts a bounded shorter procedure only when the validator can reconstruct it from the authoritative statement. Complete wording stays in the Intermediate JSON and the traceability download. The verifier checks action order and protects values, units, conditions, exceptions, dependency phrases, and source citations. Existing version 1.0 artifacts remain valid. The established Intermediate JSON contract is unchanged.
- Direct presentation pagination uses soft word targets of 105 for Concise, 120 for Balanced, and 145 for Comprehensive. It splits related material across continuation slides without reducing fonts to meet the target. An indivisible item can exceed the target and receives a density review finding. Native action lists, editable technical tables, decision layouts, role matrices, and original visuals remain available.
- The API and Streamlit distinguish provider calls, responses, topic validation, changes to the delivered deck, and deterministic fallback. Provider failures are reported by category. Report entries include authoritative wording, actual teaching text, limits, exceptions, and the source location for each requirement.

## Live test result

The final ENG-047 upload used the authorized OpenAI endpoint with live classification, extraction, and storyboard calls. All four storyboard requests returned. Fifteen topics passed validation. Seven changed the saved deck, including three with teaching-text changes. Eight used deterministic content. Against the deterministic wording for the same extracted records, five teaching points changed and added one word in total. The strongest improvement came from layout and pagination. Forty-one complete source blocks still appear on main slides. There was no material AI-driven shortening in this run. [Provider audit](../samples/output/phase81_live_release_review/SOP-ENG-047/LIVE_RUN.json)

## Source coverage findings

| Source | What the live comparison found | Correction |
|---|---|---|
| ENG-047 §8, p. 6 | The first live export omitted the bibliography. The extractor skipped references and there was no separate export path for them. | Recover exact reference prose at the first-stage boundary and retain it in supporting slides. |
| ENG-047 §6.2, p. 3 | A later extraction retained general work authorization but missed the separate Hot Work Permit clause and its conditions. The automated check missed the word “requires.” | Recognize the bounded sentence as a binding clause and recover it with its original page and qualifiers. |
| ENG-047 §7.3, p. 4 | The technical rows survived, but the sentence making the intervals, grace windows, and acceptance limits binding was absent. | Verify binding prose alongside operational tables independently of table-cell coverage, including across continuation pages. |
| WH-082 §5.0 p. 2 and §7.3 p. 4 | The same independent table-prose check caught a missing wooden-pallet restriction and a missing mandate governing the environmental limits. | Restored both from their original pages. The local deck retains all 58 earlier IDs and adds the two clauses and the §8 bibliography, for 61 verified IDs. [WH-082 reconciliation](../samples/output/phase81_local_reconciled/SOP-WH-082/RECONCILIATION.json) |
| ENG-047 §5.0, p. 2, live slide 6 | The live extraction also created M01-REQ-005, which refers the employee to a separate equipment inventory. The source instead points to the table immediately below the paragraph. The intended equipment restriction and table are present on slides 6–8. The unsupported extra instruction passed automated grounding. | **High, release blocker for the live deck.** Remove this added instruction through a reviewed extraction correction before release. Keep the live deck as quality-review evidence. The separate reviewed-inventory ENG-047 deck does not contain this instruction. |

The reviewed ENG-047 inventory grew from 61 IDs to 66. Four added glossary records (M01-REQ-013 through M01-REQ-016, §4.0 p. 2) and one bibliography record (M01-REQ-017, §8.0 p. 6) account for the difference. The reviewed inventory has 54 distinct normalized statement and section pairs because 12 IDs track content represented elsewhere in the same deck. The final live run recorded 60 IDs, including 52 normalized statements matching the reviewed inventory. The other two reviewed statements are present as separate sentences in the live deck in §§1.0 and 6.2. All eight mechanical and trial-run procedure steps matched the source wording and all ten targeted witnesses were present. The §5.0 finding above demonstrates why a coverage crosswalk also needs to check added claims. [Requirement reconciliation](../samples/output/phase81_verified/REQUIREMENT_RECONCILIATION.json)

## Measured before and after

| Deck | Main slides | Average words | Max words | Training-oriented layouts | Complete / summarized text blocks | Editable technical rows |
|---|---:|---:|---:|---:|---:|---:|
| ENG-047 Phase 7.2 deterministic | 26 | 97.5 | 153 | 19 | Prior plan unavailable | — |
| ENG-047 Phase 8 replay | 22 | 109.6 | 153 | 18 | 34 / 1 background | 13 |
| ENG-047 Phase 8.1 reviewed inventory | 29 | 84.6 | 119 | 24 | 33 / 1 background and 1 verified shorter procedure | 13 |
| ENG-047 Phase 8.1 live | 27 | 89.3 | 120 | 21 | 41 / 0 | 13 |
| WH-082 Phase 7.2 deterministic | 27 | 108.1 | 185 | 18 | Prior plan unavailable | — |
| WH-082 Phase 8 replay | 25 | 112.6 | 185 | 17 | 45 / 0 | 13 |
| WH-082 Phase 8.1 reconciled inventory | 36 | 82.1 | 114 | 24 | 47 / 0 | 13 |

Words are counted in visible text boxes, titles, tables, and citations, excluding slide chrome and speaker notes. Complete text counts unique primary content blocks. Line breaks and action formatting preserve full wording and count as complete. The editable table rows are measured separately. More slides were needed when a topic could not fit into a readable presentation slide with all of its requirements.

## Artifacts

- [Slide-by-slide review](../samples/output/phase81_verified/SLIDE_REVIEW.md) and [comparison metrics](../samples/output/phase81_verified/COMPARISON_METRICS.json).
- ENG-047 live review evidence — [PowerPoint](../samples/output/phase81_live_release_review/SOP-ENG-047/SOP-ENG-047_TRAINING.pptx), [rendered preview](../samples/output/phase81_live_release_review/SOP-ENG-047/SOP-ENG-047_RENDERED.pdf), [source vs deterministic vs live](../samples/output/phase81_verified/SOP-ENG-047/SOP-ENG-047_SOURCE_DETERMINISTIC_LIVE.pdf), [automated validation](../samples/output/phase81_live_release_review/SOP-ENG-047/SOP-ENG-047_VALIDATION.json), and [traceability](../samples/output/phase81_live_release_review/SOP-ENG-047/SOP-ENG-047_TRACEABILITY.json).
- ENG-047 with the reviewed 66-record inventory — [static PowerPoint](../samples/output/phase81_verified/SOP-ENG-047/SOP-ENG-047_TRAINING.pptx), [animated PowerPoint](../samples/output/phase81_verified/SOP-ENG-047/SOP-ENG-047_ANIMATED.pptx), and [before-and-after PDF](../samples/output/phase81_verified/SOP-ENG-047/SOP-ENG-047_BEFORE_AFTER.pdf).
- WH-082 with the reconciled 61-record inventory — [static PowerPoint](../samples/output/phase81_local_reconciled/SOP-WH-082/SOP-WH-082_TRAINING.pptx), [animated PowerPoint](../samples/output/phase81_local_reconciled/SOP-WH-082/SOP-WH-082_ANIMATED.pptx), [rendered preview](../samples/output/phase81_local_reconciled/SOP-WH-082/SOP-WH-082_RENDERED.pdf), [before-and-after PDF](../samples/output/phase81_verified/SOP-WH-082/SOP-WH-082_BEFORE_AFTER.pdf), [automated validation](../samples/output/phase81_local_reconciled/SOP-WH-082/SOP-WH-082_VALIDATION.json), and [traceability](../samples/output/phase81_local_reconciled/SOP-WH-082/SOP-WH-082_TRACEABILITY.json).

The final visual review covered 36 live ENG-047 slides, 38 reviewed-inventory ENG-047 slides, and 43 reconciled WH-082 slides. Native PowerPoint animation readback verified 35 effects on the live ENG-047 candidate and 37 on refreshed WH-082, with text, images, and layout preserved. Full classroom playback remains a review item.

The complete regression suite passed in 143.18 seconds with 228 passed, zero failed, and zero skipped. The AST scan covered 52 source Python files and found zero `pandas` imports. The fixture integrations now run the same source reconciliation before generating their test decks. [Regression output](../samples/output/phase81_verified/REGRESSION_TESTS.txt)

## Remaining SME/QA checks

- Resolve the unsupported equipment-inventory reference on live ENG-047 slide 6. Verify annexure-only criteria against the preserved original forms and confirm where to teach each criterion.
- Confirm the trial-run branch, interlock behavior, supervisor verification, and tag-removal sequence in the delivered layout. Some runs used generic role labels while the accountable role appeared in the body. Repeated safety language and sparse single-step continuations remain presentation review items.
- Confirm legibility of technical tables, source captions, and the original form at the intended presentation distance. Each deck retains five original visuals. The complete original forms are also available as separate full-size downloads.
- Grounding PASS means the applicable automated checks passed. All submitted decks remain **REVIEW REQUIRED**. SME/QA must review the actual decks before release.

## Implementation files

Contract and architecture changes are in `docs/T05_JSON_CONTRACTS.md` and `docs/ARCHITECTURE.md`. First-stage changes are in `src/first_stage/classifier.py`, `src/first_stage/mapper.py`, and `src/first_stage/source_obligations.py`. Direct presentation changes are in `src/ppt_builder/operational_wording.py`, `src/ppt_builder/instructional_designer.py`, `src/ppt_builder/builder.py`, `src/ppt_builder/layouts.py`, `src/ppt_builder/rendering.py`, and `src/ppt_builder/styles.py`. Saved-file checks and reporting are in `src/validation/final_pptx.py`, `src/api/pptx_artifacts.py`, and `streamlit_app.py`. Tests were added or updated in `tests/test_first_stage.py`, `tests/test_source_completeness.py`, `tests/test_instructional_pptx.py`, and `tests/test_training_designer.py`.
