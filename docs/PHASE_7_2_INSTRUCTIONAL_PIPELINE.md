# Phase 7.2 instructional composition in the direct PPTX pipeline

The Streamlit **Generate Professional PPTX** upload uses the updated production builder. Its review decks distinguish source SOP approval from generated deck status. All three local acceptance decks remain **REVIEW REQUIRED**.

## Why the previous corrections stopped at the sample

The prior sample script opened an already generated PPTX, selected numbered slides and named shapes, and applied coordinates, labels and wording for one reviewed revision. It reconstructed the audit links for those edits and rendered a comparison. The Streamlit PDF route builds and validates its slides directly from the extracted package, so those post-export edits never ran for an upload.

| Previous sample correction | Classification | Production treatment |
| --- | --- | --- |
| Separate the source approval from deck review and identify the synthetic source | Reusable status rule and source-specific identity | The cover separates the two statuses. Approvers and dates come from the package. The sample’s synthetic label remains specific to its source. |
| Break up scope, safety, readiness, procedure, records and recap paragraphs | Reusable instructional and layout rules | Preserve source groups and actions, distinguish safety prerequisites from prohibitions, emphasize and separate explicit prerequisites inside numbered steps, and use smaller visible citations. Curated wording, bespoke timing captions and fixed slide pointers stay with the reviewed sample. |
| Bring the failed-trial response forward before handover | Generalizable order rule and source-specific action | An explicit control moves after the associated operation and before the dependent step when the condition is corroborated by both source statements and the operation match is unique. The triggering values, response and citation come from that control. An ambiguous control remains in its own controls section. |
| Separate the conditions and actions for parts changes, overdue work and idle storage | Reusable layout and source-specific branches | Editable condition/response cells preserve the original clause and citation. An intact source block is retained when there is no reliable split. The sequential procedure flow gains no inferred branch arrows. |
| Teach the pre-PM count, trial criterion and post-PM reconciliation in context | Source-specific data and a reusable evidence rule | The PDF ingestion stage carries exact checklist activity and acceptance cells into the builder with the form ID, page, table and row. The composer distinguishes annexure criteria from SOP requirements, checks the operation phase and keeps compound criteria in the form if one step cannot account for all of them. |
| Improve table labels, widths, type and acceptance emphasis | Reusable layout | Editable table rows keep their criteria, response and source association. The criteria column is wider, body type is larger on the four-column technical tables and citations use a smaller type size. |
| Enlarge form details and preserve the full original | Reusable layout, source-specific text and manual review | The existing original-form slide can show a separate editable teaching excerpt when a linked checklist criterion fits. Original artwork is retained. Selection of arbitrary image regions and interpretation of unfamiliar fields remain review decisions. |
| Correct a truncated form title, clarify ambiguous headings and set final approval | Source-specific editorial or manual review | No production rule supplies missing source wording or turns a heading into an action. Source caption ambiguity, display readability and release approval remain review work. |
| Rebuild traceability, compare decks and verify playback | Generalizable validation and manual QA | The normal saved-file gate validates the rendered cells, source locations, notes and artwork. Comparison and playback are QA outputs generated after the production deck is complete. |

The implementation uses request-local annexure evidence. The Intermediate JSON contract remains unchanged. The existing eligibility, source-grounding, No-Question and saved-file gates apply before download.

## Streamlit upload acceptance

The tests set the real Streamlit file uploader and select **Generate Professional PPTX**, then execute the FastAPI upload request in-process. Both repository SOPs use their previously reconciled extraction packages at the model-stage seam so that requirement IDs can be compared by revision. The unfamiliar seal-inspection PDF runs the production classification and mapping logic against typed replay responses at the provider boundary. PDF ingestion, source grounding, original visual capture, composition, PPTX serialization, validation and download rendering all run in these tests. No sample script edits the resulting decks.

| PDF | Slides | Verified records | Editable technical rows | Original visuals | Source grounding and render |
| --- | ---: | ---: | ---: | ---: | --- |
| SOP-ENG-047 | 35 | 66, including the 61 original requirement IDs | 13 | 5 | Passed |
| SOP-WH-082 | 33 | 58 | 13 | 5 | Passed |
| SOP-TEST-072, unfamiliar seal inspection | 10 | 6 | 0 | 1 | Passed |

- **SOP-ENG-047.** The 34-slide manually corrected deck combines the trial and response on one slide. Production shows the operation and original-form criterion on slide 15, the native failure decision on slide 16 and the dependent handover on slide 17. The pre-PM criterion is on slide 12 and remains separate from the reconciliation before energizing on slide 15. The 12 shared requirement placements, all 13 technical rows and all five original images are accounted for. The §7.3 bearing action remains in its cited editable table. The compound post-PM tools and handover row remains visible on the original checklist.
- **SOP-WH-082.** The 20 kg maximum for a single operator and the required equipment or two-person mechanical assist remain in the safety lesson. The direct upload exposed a merged glossary/equipment detection case. When the parser recovers the original separate multi-column table after the section heading, the visual collector now uses that located region. This restores the page 2 original table image beside the existing editable row coverage. Both original warehouse forms are present.
- **SOP-TEST-072.** The production sequence shows the seal test and its “No visible bubbles” checklist criterion, then the cited quarantine decision, then release contingent on satisfactory results. The alignment step preserves its instruction even though its heading also mentions a hinge. The form image is preserved alongside the teaching excerpt.

The provider-backed attempts returned HTTP 502 from the configured LLM connection. Automatic approval review rejected the network-enabled retry because it could transmit SOP text to an external destination without specific approval for that destination. The decks in this report are local integration and regression evidence. A fresh provider-backed extraction remains unverified.

## Regression and desktop verification

- The final suite ran with `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` and returned **213 passed in 121.57 seconds**.
- The rendered PDFs cover all **78 slides**. Inspection included the sequence around each decision, table alignment and source-image readability. The WH-082 recovered visual on slide 29 contains the complete header and all five original source rows.
- Desktop PowerPoint generated and reopened the animated copies with **36** native effects for ENG-047, **37** for WH-082 and **11** for TEST-072. The COM verification compared the shapes, position, editable content, speaker notes and original images with the respective static deck. Live slideshow checks confirmed that numbered procedure reveals advance on the correct slide and that the checked decision tables and original-form slides appear together without object clicks.

## Generated artifacts

- **SOP-ENG-047** · [Static PPTX](../samples/output/phase72_verified/SOP-ENG-047/SOP-ENG-047_TRAINING.pptx) · [All-slide PDF](../samples/output/phase72_verified/SOP-ENG-047/SOP-ENG-047_RENDERED.pdf) · [Comparison with the manually corrected sample](../samples/output/phase72_verified/SOP-ENG-047/SOP-ENG-047_PRODUCTION_COMPARISON.pdf) · [Validation](../samples/output/phase72_verified/SOP-ENG-047/SOP-ENG-047_VALIDATION.json) · [Traceability](../samples/output/phase72_verified/SOP-ENG-047/SOP-ENG-047_TRACEABILITY.json)
- **SOP-WH-082** · [Static PPTX](../samples/output/phase72_verified/SOP-WH-082/SOP-WH-082_TRAINING.pptx) · [All-slide PDF](../samples/output/phase72_verified/SOP-WH-082/SOP-WH-082_RENDERED.pdf) · [Validation](../samples/output/phase72_verified/SOP-WH-082/SOP-WH-082_VALIDATION.json) · [Traceability](../samples/output/phase72_verified/SOP-WH-082/SOP-WH-082_TRACEABILITY.json)
- **SOP-TEST-072** · [Synthetic SOP PDF](../samples/output/phase72_verified/SOP-TEST-072/SOP-TEST-072.pdf) · [Static PPTX](../samples/output/phase72_verified/SOP-TEST-072/SOP-TEST-072_TRAINING.pptx) · [All-slide PDF](../samples/output/phase72_verified/SOP-TEST-072/SOP-TEST-072_RENDERED.pdf) · [Validation](../samples/output/phase72_verified/SOP-TEST-072/SOP-TEST-072_VALIDATION.json) · [Traceability](../samples/output/phase72_verified/SOP-TEST-072/SOP-TEST-072_TRACEABILITY.json)
- **Animated ENG-047** · [PPTX](../samples/output/phase72_verified/SOP-ENG-047/SOP-ENG-047_ANIMATED.pptx) · [Validation](../samples/output/phase72_verified/SOP-ENG-047/SOP-ENG-047_ANIMATED.validation.json) · [Playback](../samples/output/phase72_verified/SOP-ENG-047/SOP-ENG-047_PLAYBACK.json)
- **Animated WH-082** · [PPTX](../samples/output/phase72_verified/SOP-WH-082/SOP-WH-082_ANIMATED.pptx) · [Validation](../samples/output/phase72_verified/SOP-WH-082/SOP-WH-082_ANIMATED.validation.json) · [Playback](../samples/output/phase72_verified/SOP-WH-082/SOP-WH-082_PLAYBACK.json)
- **Animated TEST-072** · [PPTX](../samples/output/phase72_verified/SOP-TEST-072/SOP-TEST-072_ANIMATED.pptx) · [Validation](../samples/output/phase72_verified/SOP-TEST-072/SOP-TEST-072_ANIMATED.validation.json) · [Playback](../samples/output/phase72_verified/SOP-TEST-072/SOP-TEST-072_PLAYBACK.json)

## Remaining review

- Confirm when to teach unmatched checklist rows and any source conditions whose wording does not establish a unique procedure connection. Confirm the source heading and action when they differ.
- Verify readability of full-page original forms and long source labels at the intended presentation distance. The authoritative form images remain available in the downloadable bundles.
- Complete SME/QA source review and sign-off before release. Automated passes and desktop playback checks are review evidence.
