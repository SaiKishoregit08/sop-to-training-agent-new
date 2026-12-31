# Phase 7 acceptance report

## Slide quality and optimization

The Phase 6 LibreOffice preview sheets and editable decks were inspected for hierarchy, density, reading order, visual clearance, and repetition. Word counts below include editable requirement, limit, exception and citation text. They exclude the header, footer and artwork.

| Observation | Examples from Phase 6 | Decision |
| --- | --- | --- |
| Standalone dividers interrupt the flow | Seven dividers in each deck. The immediately following slide already carries the module title. | Keep the title and native section fade on the first content slide. This saves seven slides per deck. |
| Closing recap repeats selectable requirements | ENG 54 and WH 46 repeat excerpts already covered in their modules. | Remove the recap slide. This saves one slide per deck. |
| Dense safety and operational blocks | ENG 14 has roughly 168 words. WH 7 has roughly 145. Inline conditions, limits, exceptions and citations add reading load. | Retain pagination and font sizes. Condense overlap only after the source audit findings are resolved. |
| Repetitive technical continuations | ENG has 14 technical specification slides and WH has 13. Repeated table topics arise from older summaries beside restored rows. | Retain both sets for review. The count reconciliation identifies candidates for evidence-backed consolidation. |
| Uneven use of space | ENG 5 has one short definitions item. Single-row controls and wide source strings leave blank columns or wrap the citation. | Keep archetype boundaries for this release. Test a sparse-content layout separately after consolidation of extracted duplicates. |
| Small type in source artwork | The original ruled tables and annexure forms remain intact. Some fields and labels are difficult to read from the preview sheet. | Review in PowerPoint at display size. Keep original source slides and citations alongside their editable operational tables. |

| SOP | Phase 6 slides | Phase 7 slides | Verified requirement IDs | Verified original visuals |
| --- | ---: | ---: | ---: | ---: |
| SOP-ENG-047 | 54 | 46 | 61 | 5 |
| SOP-WH-082 | 46 | 38 | 58 | 5 |

Both samples passed automated source grounding, saved-PPTX readback, and LibreOffice still rendering. This rerun used the same source-bound Phase 6 packages and original PDFs. The [itemized requirement reconciliation](PHASE_7_REQUIREMENT_RECONCILIATION.md) documents additional source issues requiring review.

## PowerPoint playback review

The desktop checks used native PowerPoint timing and a windowed slideshow. The original visuals are excluded from object animations. Animation readback checks effect order, trigger type, transitions, absence of exit effects, and unchanged text, notes, citations, geometry, and image bytes against the static deck.

- SOP-ENG-047 played three procedure click groups on slide 15 and two flowchart groups on slide 20. The source artwork on slide 6 had zero object click groups. Reprocessing preserved the native sequence.
- SOP-WH-082 played three procedure click groups on slide 13. The source artwork on slide 5 had zero object click groups. Both decks stayed on the selected slide after the final group. The warehouse check succeeded after separating it from the earlier PowerPoint session. Reprocessing the verified warehouse deck with the same settings rechecked the sequence in PowerPoint and produced a byte-identical copy.

Manual visual review checklist

1. On the first operational slide in each module, let the section title fade and verify that it stays visible.
2. Step through a procedure and an editable flowchart. Check the final text in each step. Check that each connector arrives with the node it leads to and that the next click advances the intended sequence.
3. At normal presentation size, inspect warnings, units, exception text, footer citations, and the smallest text in technical tables. Check any draft watermark on all slides.
4. Inspect both original annexure form pages and the original diagrams/table artwork. Verify that their full boundaries and labels remain readable.
5. Keep the artifacts in **REVIEW REQUIRED** pending visual inspection, resolution of the source audit findings, and SME/QA release.

## Unfamiliar-SOP acceptance fixtures

`tests/test_phase7_acceptance.py` generates an original electronic camera-inspection SOP and a mixed electronic/scanned edition. They exercise a branching vector flowchart, an embedded photograph, a separate labeled vector diagram, ten quantitative technical rows, and a two-page blank form with a shared form ID. The mixed edition appends a raster-only page with a printed obligation. The public fixture photo is from OpenCV. [Image source](https://github.com/opencv/opencv/blob/4.10.0/samples/data/left01.jpg)

The default tests execute the PDF-to-PPTX API with typed provider replies and no previously saved Intermediate JSON. The optional live run sends only the parsed text from these synthetic fixtures to the configured provider.

```powershell
$env:SOP_PHASE7_LIVE = '1'
.venv\Scripts\python.exe -m pytest -q -s -p no:cacheprovider tests/test_phase7_acceptance.py
Remove-Item Env:SOP_PHASE7_LIVE
```

Report bundles for the live cases are under `samples/output/SOP-TEST-*_PHASE_7_LIVE_*.zip`. Unreviewed vector bounds remain a release blocker. The known regions in the reviewed fixture cover the labels outside the automatically proposed diagram crop. A scanned page remains unverified with the default provider. Strict mode retains diagnostics and withholds the PPTX. The tests use generated camera-inspection fixtures. Broader acceptance across production SOPs and OCR providers remains open.

| Live scenario | Grounding | Export result |
| --- | --- | --- |
| SOP-TEST-701, automatic vector candidates | PASS | Withheld. Two mandatory visual boundaries require review. |
| SOP-TEST-701, manually defined fixture bounds | PASS | Editable review deck delivered with 15 verified requirements and six verified source visuals. All ten fixture checks and their exact 21–30 mm values appeared in editable table cells. |
| SOP-TEST-702, manually defined fixture bounds and an unreadable p. 7 scan | REVIEW REQUIRED | Withheld. The scan remains unread. This live extraction also extended the form's citation through p. 7, which the required-visual check rejected. Pages 5 and 6 are the two verified form pages. |

The acceptance tests exposed two targeted issues. The default parser now flags image-only pages for source grounding and preserves them without declaring them form continuations from the prior page alone. The mapper now rejects parser-generated visual IDs as annexure identifiers. The live provider returned one more requirement in some runs. The fixture checks verify the known content and output states while allowing variation in provider-generated counts.

## Regression results

- Default suite: 202 passed in 92.49 seconds.
- Opt-in live acceptance: 3 passed in 70.77 seconds, including the intended withheld-output scenarios.
- Python AST scan: 47 source files, zero `pandas` imports.
