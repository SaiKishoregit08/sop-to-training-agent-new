# SOP-ENG-047 training composition review

The reviewed deck was regenerated locally from the original PDF and the saved extraction. Corrections in the sample Intermediate JSON came from the PDF's printed clauses, table cells and citations. Both grounding and saved-PPTX validation ran on that package. The engine uses the same composition rules for other input packages.

## Before and after

| Observed defect in the 46-slide deck | Root cause | Change in the revised deck |
| --- | --- | --- |
| The scope exclusion left “machinery” on slide 3 | The old paginator cut an overflowing text box by character offset and paginated its two columns independently. | Place the scope and its full exclusion together. Whole rows are the default unit of pagination. Oversized prose uses sentence boundaries and oversized indivisible steps are reported. |
| Equipment IDs broke across slides and an empty `Limit:` appeared | The same splitter could cut after a field label. Legacy extraction tagged document identifiers as limits. | Equipment IDs stay in native specification cells. Measures, comparisons, counts and explicit schedules can be highlighted. Identifiers and placeholders cannot create limit labels. |
| Acceptance material repeated on slides 24–36 | The prior package contained both model summaries and deterministic table rows. The renderer gave each its own instructional placement. | The 8 original §7.3 rows appear once in the editable teaching tables. Criteria, frequency and escalation remain associated with their original row. An alias in the traceability report connects each duplicate ID to the primary ID. |
| Roles appeared in pre-check and procedure slides | Rendering inherited procedural formatting from the module that received the requirement. | The four §3.0 roles are presented together in a responsibility matrix section. Readiness and procedure steps use separate numbering. |
| Equipment IDs, glossary terms and “7.3” were technical limits | Older extraction accepted arbitrary digit-containing fields. | Identifiers and references stay in their action, criterion, definition, or source context. The reviewed package includes the complete §4.0 glossary and §8.0 bibliography in the supporting section. |
| The handover prerequisite appeared on reassembly | A derived exception was associated with an earlier step. | M04-REQ-006 contains §7.2.2 step 5 reassembly. M04-REQ-009 retains §7.2.2 step 8 with satisfactory trial results and supervisor verification. The escalation actions use the specific text from §7.3 and §7.4. |
| Sparse continuations and a document-like sequence | Prompt-oriented archetype runs were rendered as separate physical slide groups, repeating labels and content. | Direct composition uses learning objectives, action headings, anchored procedure flows, warning cards, technical tables, a practical recap, and a supporting section. A final singleton can be rebalanced where the blocks fit together. |
| Annexure fields were too small for projection | A wide-screen slide constrained the fit of full-page authoritative images. | Both forms preserve original image bytes and proportions. The portrait-like layouts use the full body height with a side citation. The bundle includes the original-resolution forms for opening at full size. |

The revised deck has **25 main slides and 9 supporting slides**, down from 46 total. All **61 original IDs** retain a traceable placement. Four missing glossary entries and one bibliography record bring the reviewed package to **66** cited records. The editable equipment table contains five source rows. The supporting slides retain three original source tables and two original annexure forms.

The full scope and exclusion are on slide 3. Role duties previously shown on slides 15 and 18 are on slide 4. Reassembly is on slide 15 and the conditional handover is on slide 16. The §7.3 criteria are on slides 18–21. Both original forms, on slides 33 and 34, display at 5.32 inches high compared with 4.88 inches in the previous deck.

## Review boundaries

- Automated ground checks cover the exact copied clauses, structured definition rows, quantitative checks and cited operational rows. The saved-file gate checks every original ID, its visible content and citation, native table cell placement, the watermark, and source image integrity. A recorded alias shares the same verified slide and preserves its own ID and citation.
- The sample's source-derived changes include restoring exact procedure steps, correcting their pages, restoring precise subsection citations, and replacing paraphrased copies of the same table row with the original row wording. The production composer shares a placement when the evidence and citation agree. Uncertain paraphrases with distinct qualifiers remain available for review.
- The original maintenance checklist retains its “no abnormal noise” trial-run criterion on the source form. Verify its instructional use alongside the procedure during SME/QA review. Check the original form fields at presentation size or use the full-size files.
- The release status remains **REVIEW REQUIRED**. Section 8 references are a supporting bibliography. Their referenced SOPs and standards are separate controlled documents.

## Sample files

- [Revised PowerPoint](../samples/output/SOP-ENG-047_CONTENT_REVIEW_TRAINING.pptx)
- [Preview, validation, traceability and full-size forms](../samples/output/SOP-ENG-047_CONTENT_REVIEW_ARTIFACTS.zip)
- [Reconciled Intermediate JSON](../samples/output/SOP-ENG-047_CONTENT_REVIEW_intermediate.json)
- [Before preview](../samples/output/SOP-ENG-047_PHASE_7_STATIC_PREVIEW.png) and [after preview](../samples/output/SOP-ENG-047_CONTENT_REVIEW_PREVIEW.png)

## Verification results

- `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` returned **209 passed in 104.03s**, with zero failures or skips.
- Strict source grounding and saved-file validation verified all 66 cited records, 13 unique editable table rows, 12 shared placements, and 5 original visuals. Both full-size form checksums match their embedded originals. The LibreOffice still render passed.
- The revised package passed PowerPoint prompt and deterministic video prompt traceability. The native animation tests passed against the revised PowerPoint layout.
