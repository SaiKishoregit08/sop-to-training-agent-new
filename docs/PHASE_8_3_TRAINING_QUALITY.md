# Phase 8.3 source audit and employee training quality

The [itemized claim audit](PHASE_8_3_CLAIM_AUDIT.md) covers all 39 findings against the original PDFs. It identifies **18 false positives, 11 source-supported claims, seven extraction or mapping errors, and three inaccurate historical claims**. The corrected historical inventories passed independent PDF grounding through Streamlit. Both decks remain **REVIEW REQUIRED**.

## Reusable changes

- The source gate now recognises original heading punctuation, hyphen-wrapped identifiers, nested limits inside intact criteria, and source-identified responsibilities. An explicitly labelled scope exclusion or exactly split condition can support the associated requirement. An unrelated section, ambiguous page, or detached term cannot supply proof.
- Extraction preserves complete, explicitly numbered commands, including actions without a numeric limit or the words “must” and “shall.” The mapper keeps native table rows and extracts governing prose separately. Category metadata still routes the SOP. The live seal-inspection test reproduced category-example text in an invented requirement, so the category example prose was removed from the extraction prompt.
- A source failure response that specifies arrival can follow the uniquely matching transport step. The destination and another source cue must agree. Longer decision responses use line breaks at existing action boundaries. The original text, order, triggers, and technical limits remain available in the trace.

## What the slide review changed

| Area | Finding | Outcome |
|---|---|---|
| ENG-047 permit and isolation | The duplicate safety claim used a paraphrased heading. Several slides have substantial safety prose. | The original mandate heading appears once for both IDs. The deck retains the separate permit, PPE, and zero-energy requirements. |
| ENG-047 trial and handover | Employees need the acceptance conditions and failed-trial response before release. | The trial, failed-trial decision, and conditional handover stay in order. The 15-minute duration, ≤65 °C value, interlock response, checklist noise criterion, and tag conditions remain visible. |
| WH-082 de-dusting and airlock entry | The old de-dusting summary omitted the initial pallet move. Gross-weight verification was shown before the de-dusting action it depends on. The waiting period lost “minimum.” | The audited inventory teaches pallet move and de-dusting, then weight verification, interlocked transfer, and clean-side receipt. The exact minimum recovery condition remains in the transfer step. The duplicate approved-status check shares one placement in readiness. |
| WH-082 environmental controls | Eight narrative blocks repeated editable table rows. A separate composite blended four equipment controls and changed “Cleared” to “cleaned.” | The eight records share their exact cited rows, retaining their IDs. The inaccurate composite ID is retired and linked to the four source-backed replacements in the reconciliation. |
| WH-082 cold-chain excursion | The excursion was separated from the transfer and receiving step. | The arrival-triggered decision now follows cold-chain transport. The original limits, alternative trigger, hold and notification remain in the editable condition and response row. |
| Tables and original forms | Technical rows remain useful for teaching methods and limits. Full blank forms still have small print when projected. | Both decks retain the 13 editable technical rows and five original-visual digests. Original forms in the supporting section and full-resolution files remain available. |

The approved-status wording on the title slide refers to the source SOP. The deck's separate review status remains visible. Technical tables, dense requirements, and original form labels still need a classroom-distance check.

| Deck | Slides, before → after | Avg / max visible words per main slide | Complete source prose blocks, before → after |
|---|---:|---:|---:|
| ENG-047 reconciled replay | 37 → 38 | 87.1 / 119 → 84.2 / 119 | 32 → 32 |
| WH-082 reconciled replay | 42 → 37 | 84.1 / 120 → 77.8 / 120 | 46 → 35 |
| ENG-047 reconciled inventory with live storyboard | 39 | 81.9 / 119 | 34 |

The ENG deck added a continuation to keep content readable. WH-082 removed duplicated narrative renderings of technical rows and corrected the original sequence. The live ENG run changed three teaching-text topics, but it retained more complete prose blocks than the replay. The storyboard evidence does not establish reliable broad summarization.

## Unfamiliar SOP acceptance

Four invented PDFs used the normal Streamlit upload and FastAPI direct-PDF route with typed provider replays. Three generated editable PowerPoints. The unreadable scan was withheld with its reports.

| Fixture | Source and content result | Slides / avg main words | Visual and instructional review |
|---|---|---:|---|
| Seal inspection, SOP-TEST-072 | Six claims verified. The failed seal check stays before release. | 8 / 40.0 | Clear action sequence and editable failure response. Original checklist preserved. |
| Camera inspection, SOP-TEST-701 | Fifteen claims verified, including ten editable technical rows. | 13 / 57.5 | Reviewed flowchart and vector diagram, embedded photo, technical table and both form pages retained. The table and both record pages remain accessible separately. |
| Camera inspection with scan, SOP-TEST-702 | The known claims verified. The unreadable page raised a source review finding and an unresolved mandatory visual blocked export. | Withheld | The scan requires a readable source or independently reviewed evidence before teaching it. |
| Inert fixture cleaning, SOP-TEST-833 | Seven claims verified, including the 15-minute minimum and residue response. | 7 / 30.7 | The safety prerequisite and the response are clear. At delivery, cue the minimum drying time before inspecting the dry surface. The current deck places the limit on a separate slide. |

[Unfamiliar-SOP validation summary](../samples/output/phase83_quality/UNFAMILIAR_ACCEPTANCE.json)

## Live provider checks

Fresh OpenAI extraction through Streamlit held ENG-047 with 13 unproved claims and the unfamiliar seal-inspection document with three. The seal-inspection response included language from the category examples. A fresh inert-equipment cleaning run after the prompt correction held one claim that added an unsupported documentation duty. In all three cases the route withheld the deck before any storyboard request. These failures are evidence that the release gate is working and that live extraction is still inconsistent.

The separate ENG-047 run used the **reconciled extraction and a live OpenAI storyboard** through the same Streamlit path. All four storyboard calls returned. Fifteen topics passed validation, four changed the delivered deck, and three changed teaching text. The saved-file and source gates passed with all 66 requirements and five visuals. [Live storyboard result](../samples/output/phase83_quality/LIVE_ENG_STORYBOARD/LIVE_RUN.json)

No controlled WH-082 text was sent to the provider.

## Remaining SME/QA review

- The ENG-047 source heading names a chain while the corresponding body specifies belt and bearing actions. The deck contains only the supplied actions. Confirm whether a chain instruction belongs in a future source revision.
- Resolve the unproved records in future live extractions against their cited clauses. The new gate intentionally withholds a PowerPoint until the claims are resolved.
- Review classroom readability of dense technical rows, blank forms, and the longer exception branches. Native animation readback establishes saved animation order and content preservation. SME/QA sign-off and full classroom playback remain separate.

All 142 slides from the six generated decks were rendered and visually checked. Both reconciled sample decks passed native PowerPoint animation readback. The complete test suite reports **248 passed, zero failed, and zero skipped**. The AST scan covered 53 source Python files and found zero `pandas` imports.

## Deliverables

- [39-claim audit](PHASE_8_3_CLAIM_AUDIT.md) · [ENG-047 evidence reconciliation](../samples/output/phase83_quality/SOP-ENG-047/CLAIM_RECONCILIATION.json) · [WH-082 evidence reconciliation](../samples/output/phase83_quality/SOP-WH-082/CLAIM_RECONCILIATION.json)
- ENG-047 — [Phase 8.2 PowerPoint](../samples/output/phase82_quality/SOP-ENG-047/SOP-ENG-047_TRAINING.pptx) · [Reconciled PowerPoint](../samples/output/phase83_quality/SOP-ENG-047/SOP-ENG-047_TRAINING.pptx) · [Animated copy](../samples/output/phase83_quality/SOP-ENG-047/SOP-ENG-047_RECONCILED_ANIMATED.pptx) · [Before-and-after PDF](../samples/output/phase83_quality/SOP-ENG-047/SOP-ENG-047_BEFORE_AFTER.pdf) · [Validation](../samples/output/phase83_quality/SOP-ENG-047/SOP-ENG-047_VALIDATION.json)
- WH-082 — [Phase 8.2 PowerPoint](../samples/output/phase82_quality/SOP-WH-082/SOP-WH-082_TRAINING.pptx) · [Reconciled PowerPoint](../samples/output/phase83_quality/SOP-WH-082/SOP-WH-082_TRAINING.pptx) · [Animated copy](../samples/output/phase83_quality/SOP-WH-082/SOP-WH-082_ANIMATED.pptx) · [Before-and-after PDF](../samples/output/phase83_quality/SOP-WH-082/SOP-WH-082_BEFORE_AFTER.pdf) · [Validation](../samples/output/phase83_quality/SOP-WH-082/SOP-WH-082_VALIDATION.json)
- [Slide measurements](../samples/output/phase83_quality/COMPARISON_METRICS.json) · [Regression output](../samples/output/phase83_quality/REGRESSION_TESTS.txt) · [Native animation readback](../samples/output/phase83_quality/ANIMATION_READBACK.json)
