# Phase 6 PowerPoint design and desktop animation

## Design

The previous sample previews used nearly identical headers for technical, procedural, and source slides. Long statements competed with labels and controls. Technical tables reserved space for limits even when there were none, and responsibility text was hard to scan. The 16:9 design now uses module dividers, a stronger title hierarchy, procedure rails, editable linear flow diagrams, a responsibility matrix, and technical tables that reclaim unused space. Warnings keep their exact wording beside an amber accent, and limits and exceptions remain visibly distinct. Timing layouts use validated timing hints and retain the supplied intervals without inferring a schedule.

Original diagrams, table images, and annexure forms remain intact on cited source slides. The render and source reports still require visual readability review at the intended display size.

## Generate a static review deck

Use the React workbench’s **Editable PowerPoint** option or request a direct PPTX bundle from FastAPI. Keep the PPTX, validation report, and traceability report together. The validation report carries the SHA-256 of the exported PPTX. Regenerate earlier static decks to obtain Phase 6 semantic animation targets and the matching digest.

## Create an animated review copy

Use an interactive PowerShell terminal on a signed-in Windows desktop with Microsoft PowerPoint. Install the optional dependency from the repository root.

```powershell
.venv\Scripts\python.exe -m pip install -e ".[animation]"
```

```powershell
.venv\Scripts\python.exe -m src.ppt_builder.animation_com `
  samples/output/SOP-ENG-047_PHASE_6_STATIC_TRAINING.pptx `
  samples/output/SOP-ENG-047_PHASE_6_STATIC_VALIDATION.json `
  samples/output/SOP-ENG-047_PHASE_6_ANIMATED_TRAINING.pptx
```

Use a new output filename. The command writes a companion `.validation.json` only after the native effects and preserved content have been checked. The original report and static deck stay available. The animated report carries forward the source findings, validation status, eligibility watermark, and SME/QA obligations. A mismatched report, blocked validation, unavailable PowerPoint, or failed readback leaves the static file available.

| Option | Default | Effect |
| --- | --- | --- |
| `--fade-seconds` | 0.25 | Title, section, and step fades |
| `--emphasis-seconds` | 0.35 | Fade on warning accents. Warning text is visible throughout. |
| `--transition-seconds` | 0.30 | Consistent slide fade. Use `0` to disable. Slide advance remains manual. |
| `--animate-tables` | Off | One click reveals an entire editable technical table. Original SOP table images and forms remain static. |

PowerPoint's row-animation workarounds split or convert the original table. The optional preset keeps each native table editable as one object. [Microsoft guidance on animating table rows](https://support.microsoft.com/en-us/powerpoint/i-want-to-animate-individual-cells-rows-or-columns-in-my-table)

## PowerPoint desktop playback check

1. Open the animated copy in PowerPoint and start Slide Show from the beginning. Verify that the cover title and module headings fade once and stay visible.
2. On a procedure slide, advance one click at a time. Compare the sequence to the static deck. On a flow slide, check that each arrow appears with the node it leads to.
3. Check that warnings, citations, and any draft watermark stay visible. Verify that each original diagram, table image, and form shows as a single intact visual. Check labels and form fields at presentation size.
4. Leave a slide idle and confirm it stays in place. Open the Animation Pane to compare the saved effects with the companion validation report. Reapply the command with a new filename and check that effects do not duplicate.
5. Record the playback and visual checks as part of SME/QA review. The reopened COM timing sequence and LibreOffice still-image preview verify file properties. Live slideshow playback requires this desktop check.

## Sample verification

| SOP | Slides | Verified requirements | Original visuals | Native object effects |
| --- | ---: | ---: | ---: | ---: |
| SOP-ENG-047 | 54 | 61 | 5 | 36 |
| SOP-WH-082 | 46 | 58 | 5 | 32 |

The sample builds used the original PDFs and the locally reconciled Phase 5.1 extractions. Both passed source grounding and saved-file validation. The animated copies passed PowerPoint COM effect readback and comparison against the static decks. Reprocessing the engineering copy preserved the effect count and order. Sample artifacts retain **REVIEW REQUIRED** for visual readability and SME/QA approval.
