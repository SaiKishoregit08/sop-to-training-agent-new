# Phase 8.2 source fidelity and instructional quality

## Root cause and disposition

The Phase 8.1 live ENG-047 deck added a requirement to use equipment from a separately provided inventory. Section 5.0 on PDF page 2 directs employees to the equipment table immediately below the instruction. The archived storyboard stores the unsupported instruction in the authoritative requirement field for M01-REQ-005. It therefore reached the storyboard through chunk extraction and mapping. The mapper accepted the provider's structured statement and copied it into the package. The raw provider response was not retained. The prior gate proved that the citation existed and that required table content was present. It did not prove the separate inventory claim. The renderer faithfully carried the already unsupported requirement onto slide 6.

On replay of the captured extraction, Phase 8.2 classifies M01-REQ-005 as an unsupported separate document. The direct PDF route returns **FAIL**, withholds the deck, and retains a validation report and per-claim evidence. The replay verifies that both the storyboard and rendering were bypassed. [Rejected replay validation](../samples/output/phase82_quality/REJECTED_PHASE81_LIVE/SOP-ENG-047_VALIDATION.json) · [Source span and traceability](../samples/output/phase82_quality/REJECTED_PHASE81_LIVE/SOP-ENG-047_TRACEABILITY.json)

## What changed

- Extraction asks for complete source clauses and distinguishes an inline table from a separately issued document. The direct PDF claim gate independently compares the candidate with normalised complete clauses or cohesive table rows on the cited page and section. It checks attached limits and exceptions and looks for role or label changes. Exact rows retain their cell relationships and units. A matching term, valid requirement ID, or provider response does not establish equivalence.
- A confirmed unsupported document pointer or a change in a directly matched numeric or prohibition clause fails before planning. An unmatched action, condition, actor, document, or display label is routed to human review when independent evidence cannot resolve it. Both outcomes retain report downloads. The proof is deliberately conservative and does not attempt general semantic inference across paraphrases, pages, or mismatched citations.
- The 1.2 training plan adds typed teaching sections to the separately versioned sidecar. It keeps each checked action and its source, can shorten explanatory framing and equivalent connective phrases, and separates explicit decision conditions from responses. Limits and source-linked actions stay in the same row or ordered step. An intact source paragraph is no longer appended after a verified shorter point. The authoritative wording, citations, and actual displayed wording remain available for audit.
- The renderer uses numbered step and checklist layouts, highlighted technical limits, editable condition-to-response rows with directional markers, role matrices, and original form examples. It keeps the existing source-backed failure branch before the dependent handover. No new presentation service or dependency was added.

## Evaluation method

ENG-047 and WH-082 use the historical Intermediate JSON inventories and clearly identified replayed storyboard responses. Their local PowerPoints are **review previews** of the composition and renderer. Separate source audits record which historical wording still needs independent proof. A new-file Streamlit test exercises the complete direct-PDF path on an unfamiliar synthetic inspection SOP, including the claim gate, replayed storyboard, original checklist, and saved-file checks. The regression suite also includes unfamiliar PDFs with technical tables, diagrams, photographs, reviewed regions, and a scanned-page case. No live provider call was made for Phase 8.2.

All output requires SME/QA review. The direct PDF route withholds a deck for unresolved source claims. The established JSON-only path retains its source-unchecked review status. The legacy PPT prompt, external API, video, and assessment routes retain their existing behavior.

## Measured results

| Deck | Main / total slides | Avg / max visible words | Total main-slide words | Meaningful shortened points | Complete prose blocks | Training layouts |
|---|---:|---:|---:|---:|---:|---:|
| ENG-047 Phase 8.1 | 29 / 38 | 84.6 / 119 | 2,453 | 2 | 33 | 24 |
| ENG-047 Phase 8.2 replay | 28 / 37 | 87.1 / 119 | 2,440 | 3 | 32 | 24 |
| WH-082 Phase 8.1 | 36 / 43 | 82.1 / 114 | 2,957 | 0 | 47 | 24 |
| WH-082 Phase 8.2 replay | 35 / 42 | 84.1 / 120 | 2,945 | 1 | 46 | 24 |
| Synthetic Streamlit replay | 6 / 8 | 40.0 / 69 | 240 | 1 | 5 | 4 |

The source inventories stayed fixed for the two comparisons. Both previews retain 13 editable technical rows and all five original-visual digests. The saved-file gate verified the 66 ENG-047 and 61 WH-082 requirement IDs and their displayed text relative to their historical inventories. That check is separate from proof against the PDFs.

The storyboard selected one shorter background point in each replay. ENG-047 also has an additional mechanically shortened procedure point. Word counting includes visible titles, citations, and tables. A complete paragraph arranged into display lines still counts as complete. Scope and orientation share one slide, which removed one main slide from each deck. Total visible words fell by 13 and 12, respectively. Average density increased slightly. WH-082's combined scope and orientation slide reached the 120-word Balanced target. The changes demonstrate bounded summarization with modest overall reduction.

The rendered inspection covered all 87 slides across the two previews and the synthetic deck. ENG-047 slides 17–19 retain the trial, failed-trial response, and conditional handover in order. WH-082 keeps the 20 kg per-operator limit and handling response together on slide 11. The synthetic deck separates the failed seal test from release and retains the original checklist. Native PowerPoint readback verified the effects and content preservation on all three decks. [Animation readback](../samples/output/phase82_quality/ANIMATION_READBACK.json)

The complete regression suite finished in 165.93 seconds with **241 passed, zero failed, and zero skipped**. The AST scan covered 53 source Python files and found zero `pandas` imports.

## Manual review remaining

- **High.** The independent claim audits flag 10 ENG-047 and 29 WH-082 historical claims for review. These include rewritten scope and safety clauses, role wording, and narrative versions of technical rows. They need exact source checking or a corrected extraction. The synthetic upload verified all six source claims and produced an editable deck for review.
- **Medium.** WH-082 retains some overlapping environmental prose and technical row content. Any future consolidation needs to compare applicability, monitoring method, limits, and exceptions before removing a repeated instruction. The scope slide and longest tables need a classroom-distance readability check.
- **Medium.** Original blank forms can be small when projected. Full-resolution form downloads remain available. Native effect readback verifies the saved sequencing metadata. Full end-user playback and SME/QA sign-off remain open.

## Artifacts

- [Acceptance results](../samples/output/phase82_quality/ACCEPTANCE_RESULTS.json) · [Metrics and per-slide measurements](../samples/output/phase82_quality/COMPARISON_METRICS.json) · [Complete regression output](../samples/output/phase82_quality/REGRESSION_TESTS.txt)
- ENG-047 review preview — [Phase 8.1 PowerPoint](../samples/output/phase81_verified/SOP-ENG-047/SOP-ENG-047_TRAINING.pptx) · [Phase 8.2 PowerPoint](../samples/output/phase82_quality/SOP-ENG-047/SOP-ENG-047_TRAINING.pptx) · [Animated copy](../samples/output/phase82_quality/SOP-ENG-047/SOP-ENG-047_ANIMATED.pptx) · [Side-by-side PDF](../samples/output/phase82_quality/SOP-ENG-047/SOP-ENG-047_BEFORE_AFTER.pdf) · [Claim audit](../samples/output/phase82_quality/SOP-ENG-047/SOURCE_AUDIT.json) · [Editable-content trace](../samples/output/phase82_quality/SOP-ENG-047/SOP-ENG-047_TRACEABILITY.json)
- WH-082 review preview — [Phase 8.1 PowerPoint](../samples/output/phase81_local_reconciled/SOP-WH-082/SOP-WH-082_TRAINING.pptx) · [Phase 8.2 PowerPoint](../samples/output/phase82_quality/SOP-WH-082/SOP-WH-082_TRAINING.pptx) · [Animated copy](../samples/output/phase82_quality/SOP-WH-082/SOP-WH-082_ANIMATED.pptx) · [Side-by-side PDF](../samples/output/phase82_quality/SOP-WH-082/SOP-WH-082_BEFORE_AFTER.pdf) · [Claim audit](../samples/output/phase82_quality/SOP-WH-082/SOURCE_AUDIT.json) · [Editable-content trace](../samples/output/phase82_quality/SOP-WH-082/SOP-WH-082_TRACEABILITY.json)
- Unfamiliar SOP — [Streamlit PowerPoint](../samples/output/phase82_quality/SOP-TEST-072/SOP-TEST-072_TRAINING.pptx) · [Source and final validation](../samples/output/phase82_quality/SOP-TEST-072/SOP-TEST-072_VALIDATION.json)

The extraction and evidence changes are in `src/first_stage/mapper.py`, `src/first_stage/claim_evidence.py`, and `src/validation/source_grounding_gate.py`. Direct export and reporting changes are in `src/api/main.py`, `src/api/pptx_artifacts.py`, and `streamlit_app.py`. Training and rendering changes are in `src/ppt_builder/instructional_designer.py`, `src/ppt_builder/operational_wording.py`, `src/ppt_builder/builder.py`, `src/ppt_builder/rendering.py`, and `src/validation/final_pptx.py`. The architecture and sidecar specification are in `docs/ARCHITECTURE.md` and `docs/T05_JSON_CONTRACTS.md`. Regression coverage was added or updated in `tests/test_source_completeness.py`, `tests/test_instructional_pptx.py`, `tests/test_final_pptx.py`, and `tests/test_training_designer.py`.
