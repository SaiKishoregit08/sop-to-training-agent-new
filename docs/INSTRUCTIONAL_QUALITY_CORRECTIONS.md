# SOP-ENG-047 focused instructional corrections

**Release status · REVIEW REQUIRED**. The source is SOP-ENG-047 v3.0, a synthetic test document whose source approval field reads `APPROVED`. The generated deck is pending SME/QA review.

## Before and after

| Slides | Before | After |
| --- | --- | --- |
| 1 | The approval field appeared without a separate training-deck status. | Source approval, approvers and date are labeled as source metadata. The deck’s review status and the source’s synthetic identity are explicit. |
| 3 | Purpose, applicability and exclusions read as consecutive source paragraphs. | Purpose and applicability sit side by side. The complete source exclusion has its own visible block. |
| 7–9, 18–21 | Repeated full-size citations and long header labels competed with the technical values. | The editable tables reserve more space for criteria and responses, use 17-point body type and retain the complete page citation per row in a quieter source column. Both half-yearly and annual values are emphasized together. |
| 10–11 | Safety prerequisites and PPE appeared in similarly styled warnings. | Before-work permits, before-inspection isolation and the physical zero-energy stop gate are distinct. Task and area PPE are highlighted on slide 11, including Class 0 panel work and Grade D/C gowning. The chemical hygiene panel highlights immediate wiping and the full 70% v/v qualifier. |
| 13 | The procedure named the pre-PM count. The acceptance criterion was visible only on the form. | Step 4 explicitly shows **100% tools accounted** from Form A, row 2, p. 6. Step 5 shows the full maintenance tag and identifying fields. |
| 14–16, 23 | The handover flow preceded the failed-trial decision, which appeared only later. | The 15-minute continuous no-load trial and ≤65 °C limit remain in step 6. Form A row 7 supplies the separately labeled **no abnormal noise** criterion. The adjacent §7.4 branch shows the 2-second interlock condition and the high-bearing-temperature action before handover. Step 8 emphasizes satisfactory trial results and supervisor verification before the tag change and joint sign-off. Slide 23 repeats the trial fault response and separately identifies the CAPA trigger. |
| 22 | Three similarly styled paragraphs obscured separate conditions and outcomes. | Four editable condition/action rows show like-for-like replacement, non-like-for-like replacement, overdue PM and QA-approved idle storage. Each original clause was carried into ordered text fragments with a shared exact source citation. |
| 24–25 | Records timing and the retention comparison were buried in prose. | Action headings expose recording at execution, same-shift update, 24-hour countersign and monthly QA audit. Retention highlights the longer-of condition. The recap points to the applicable training and form slides. |
| 33–34 | The original pages were preserved, but the small form fields were difficult to teach from. | Beside each unchanged complete image, a clearly labeled editable field guide enlarges selected source text. The History Card citation now shows the complete form title. |

Slide 15 keeps the two source-backed responses distinct. Section 7.4, p. 5 calls for immediately aborting handover, retaining the `OUT OF SERVICE` tag and notifying the Engineering Supervisor and QA if the interlock fails to trip within 2 seconds or the bearing temperature exceeds 65 °C during the 15-minute trial. The §7.3 bearing row calls for aborting the run and initiating breakdown repair. The checklist’s abnormal-noise criterion is identified separately, with no added escalation action. Pre-PM count on slide 13 is distinct from 100% post-maintenance reconciliation before energizing on slide 15.

## Verification

- **34 slides**, comprising 25 main slides and 9 supporting slides. The 21 affected slides are available in the side-by-side rendered comparison.
- Strict source grounding passed on the original PDF and the existing Intermediate JSON. The saved-deck validator verified all **66 cited records**, including the **61 original requirement IDs** and five supporting records. The **12 alias** placements and existing section/page associations were preserved. The existing failed-trial requirement now also points to slide 15.
- The **13 source table rows** each matched one native editable row by source page, category, criteria and required response. Form A criteria were checked against the parsed cells of rows 2 and 7 on p. 6. All **five original images** passed byte-hash and placement verification, including both complete, uncropped forms.
- The all-slide render and editable-text verification passed. The visual review covered all 34 slides, with additional 1920 × 1080 desktop PowerPoint inspection of slides 15, 22, 33 and 34. Pixel comparison identified changes on exactly the planned 21 slides. The other 13 rendered identically to the baseline.
- Desktop PowerPoint saved and reopened the animated copy with **37 native effects**. Live playback verified **3, 2, 3, 4 and 2** click groups on slides 12–16. Slide 15 reveals torque, reassembly, the trial and the failed-trial decision in that order. Tested tables, the decision matrix and original image slides had zero click groups. The animated copy retained the static deck’s editable content, notes, original artwork and approval status. The sandboxed COM launch did not start PowerPoint. The signed-in desktop invocation succeeded, and playback counts were collected after each transition settled.
- Complete repository suite via `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` returned **209 passed in 96.37 seconds**. The sample is generated by `.venv\Scripts\python.exe -m samples.revise_eng047_training`. It uses the existing validators and retains the baseline source PDF, Intermediate JSON, previous PowerPoint and application pipeline.

## Remaining review

- The authoritative full-page forms still contain small labels when projected. Use the enlarged field guide for teaching and the full-size source forms for field-by-field use. Classroom viewing distance was not measured.
- The SOP's drive-check heading includes “Chain” without a distinct chain action in the body. The deck preserves that wording for document-owner review.
- SME/QA review remains open. Automated source, layout and traceability checks do not confer release approval.

## Deliverables

- [Static editable PowerPoint](../samples/output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS/SOP-ENG-047_STATIC.pptx) · [Rendered all-slide PDF](../samples/output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS/SOP-ENG-047_RENDERED.pdf) · [Preview image](../samples/output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS/SOP-ENG-047_PREVIEW.png)
- [Animated PowerPoint](../samples/output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS/SOP-ENG-047_ANIMATED.pptx) · [Animation validation](../samples/output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS/SOP-ENG-047_ANIMATED.validation.json) · [Live playback evidence](../samples/output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS/SOP-ENG-047_PLAYBACK.json)
- [Before-and-after slide comparison](../samples/output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS/SOP-ENG-047_BEFORE_AFTER.pdf)
- [Validation report](../samples/output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS/SOP-ENG-047_VALIDATION.json) · [Traceability report](../samples/output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS/SOP-ENG-047_TRACEABILITY.json)
- [Full-size source checklist](../samples/output/SOP-ENG-047_CONTENT_REVIEW_FORM_SRC-P006-ANNEXURE-01.png) · [Full-size source History Card](../samples/output/SOP-ENG-047_CONTENT_REVIEW_FORM_SRC-P007-ANNEXURE-01.png)
