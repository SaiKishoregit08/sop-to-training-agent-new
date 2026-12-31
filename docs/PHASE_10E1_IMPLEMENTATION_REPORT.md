# Phase 10E.1 source-faithful form and checklist readability

**Disposition** REVIEW REQUIRED · **Verification completed** 10 December 2026

The ENG-047 pilot retains all 11 Phase 10D slides and adds two source-form teaching views. Slide 11 retains the complete original FORM-ENG-047-A, and rows 2, 7 and 8 have enlarged excerpts with original column headings and exact editable labels. Both walkthrough pages passed independent source and saved-file validation and have no new HIGH or BLOCKER findings. The complete checklist still needs magnification when reading fine fields. Classroom projection, operator comprehension and SME/QA disposition remain open.

## Audit and root cause

The original worksheet comes from the verified source-art inventory and occupies `[0.000, 318.503, 594.960, 841.920]` points of the portrait SOP page. Phase 10C places preserved artwork proportionally in the visual body. Phase 10D retains this allocation and the exact image hash. The 374.4-point body-height cap scales the near-square region to about 425.6 points wide, so the image uses 44.3% of the slide. Its 300 DPI raster has about 419 DPI at that placement. The smallest relevant 9.5 pt PDF spans display at approximately 6.8 pt equivalent. Phase 10E correctly associated this with small displayed fields in a projected view.

## Implementation and validation

| New file | Responsibility |
| --- | --- |
| [form_regions.py contracts](../src/core/form_regions.py) | Separate typed request, region certificate and byte payload. Captures SOP and artwork digests, form ID, citation, PDF page and bounds, table/row keys, exact cell text, coordinate provenance and review status. |
| [form_regions.py ingestion](../src/ingestion/form_regions.py) | Reopens the hash-matched source PDF at ingestion, applies strict source grounding, verifies the complete original at its archived 300 DPI extraction, and renders independently certified rows and headers at 450 DPI. |
| [form_walkthrough.py renderer](../src/ppt_builder/form_walkthrough.py) | Reuses native editable text and slide geometry, preserves full references, overlays transparent source-coordinate locators and fits one or two fully sourced rows per view. The view includes exact editable activity and criterion labels adjacent to the excerpts. |
| [form_walkthrough.py validator](../src/validation/form_walkthrough.py) | Checks the submitted region crosswalk against a fresh source extraction and reopens the actual saved deck. Verifies original bytes, rendered ink match, uncropped aspect, labels, typography, visibility, notes, highlights and preserved base slide XML. |
| [phase10e1_forms.py](../samples/phase10e1_forms.py) | Loads the Phase 10D pilot and existing verified source certificates, writes the new ENG deck, runs fresh LibreOffice previews and independent validation, exercises representative mutations and checks prior-file hashes. |
| [test_form_walkthrough.py](../tests/test_form_walkthrough.py) | Tests the intact pilot, 17 unsafe mutations, tampered bytes, verified coordinate provenance and a held blank form. |

The extractor matches the full detected table to the existing indexed form and table cells, then verifies the selected row and column-heading clips directly in the PDF. It preserves complete cell boundaries, blank recording fields, comparison operators and the source form ID. The bounded automatic rule holds ambiguous tables, incomplete cell geometry, unsupported page rotation and evidence that requires separate or cross-row context. The reviewed-coordinate path requires agreement with independently verified bounds. Failure retains the original reference and reports why the zoom cannot be certified. Rendering and saved-slide validation consume typed records and image bytes. All raw SOP PDF work remains at ingestion.

The new pilot is an optional supplement to the verified source deck. It uses an outline on the full original, complete enlarged source excerpts, associated editable wording, and a shared view for two related rows when both fit. The existing title, slides, relationships and page numbers stay traceable to Phase 10D. The runner removes only validated locator overlays and the separately verified supplement in its in-memory baseline view and reuses Phase 10E and saved-PPTX validation on the resulting original-slide projection. The appended pages have a separate exact saved-object and rendered check. [Validation and original digests](../samples/output/phase10e1_pilot/ARTWORK_ENLARGEMENT_VALIDATION.json)

## Pilot results

| Teaching view | Verified source and result |
| --- | --- |
| Slide 11, complete source locator | FORM-ENG-047-A remains the byte-identical original on slide 11. Transparent outlines identify rows 2, 7 and 8. The checklist picture remains a full-source reference and can be read at zoom. |
| Slide 12, pre- and post-PM counts | Both full rows and original header cells remain visible at about 91% of slide width. Row 2 preserves “100% tools accounted”. Row 8 preserves “100% tools; tag updated” and the handover sign-off activity. |
| Slide 13, no-load trial checklist | Complete row 7 retains “≤ 65 °C; no abnormal noise”, the trial label, and blank record/sign-off fields. This criterion is visibly attributed to the form. |

The original PDF excerpts measure 16.85 pt equivalent at slide size, with 18 pt editable row headings and 20 pt editable criteria. Their row and original-header images match the saved crop checksums and the subsequent LibreOffice render. All three original image checksums, 33 native-backed components and 13 native relationships were preserved. A pixel comparison matched all ten unmodified rendered slides exactly. [Exact region locations](../samples/output/phase10e1_pilot/SOURCE_REGION_CROSSWALK.json) · [Slide-by-slide checklist review](../samples/output/phase10e1_pilot/CHECKLIST_READABILITY_REPORT.md) · [Phase 10E comparison](../samples/output/phase10e1_pilot/PHASE10E_VS_PHASE10E1_COMPARISON.md)

## Generalization, regression and review

The existing synthetic FORM-TEST-72A produced a verified automatic extraction for its numbered inspection row. Explicit coordinates supplied for that fixture reproduced the same row and header bytes when checked against the detected grid. These are software fixture results and carry the same REVIEW REQUIRED disposition. The approved FORM-WH-082-A presents a blank form with split column headings and no uniquely indexed activity/acceptance row. The extraction was held and no coordinates were inferred for it.

All 17 unsafe mutations were held, including wrong source page/row, changed crop, a cropped condition, hidden values, lost citation, false annotation, replaced image and missing original. All 417 offline regression tests passed in 299.61 seconds. The existing Phase 10D/10E artifact and production PowerPoint hashes were checked before and after the pilot. No external AI, POWERPNT.EXE or COM was used. [Mutation results](../samples/output/phase10e1_pilot/NEGATIVE_MUTATION_RESULTS.md) · [Full regression and hashes](../samples/output/phase10e1_pilot/REGRESSION_TEST_RESULTS.txt)

Phase 10F can begin **opt-in engineering integration** for the certified form path. Classroom rollout and default production use remain subject to actual viewing conditions, participant row-finding and comprehension, and SME/QA approval. Full-source projection legibility and native desktop animation remain open. Run `.venv/Scripts/python.exe -B -m samples.phase10e1_forms` from the repository root to regenerate the pilot and machine evidence.

## Pilot artifacts

- [Editable ENG PowerPoint](../samples/output/phase10e1_pilot/ENG_VISUAL_TRAINING_FORMS_IMPROVED.pptx) · [Review PDF](../samples/output/phase10e1_pilot/ENG_FORMS_REVIEW.pdf)
- [Full contact sheet](../samples/output/phase10e1_pilot/ENG_FORMS_CONTACT_SHEET.png) · [Before-and-after contact sheet](../samples/output/phase10e1_pilot/ENG_FORMS_BEFORE_AFTER_CONTACT_SHEET.png)
