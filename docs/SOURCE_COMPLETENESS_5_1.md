# Phase 5.1 source completeness audit

The findings below come from the original warehouse PDF, the saved `SOP-WH-082_intermediate.json`, and the grounding report in `SOP-WH-082_END_TO_END_PPTX_ARTIFACTS.zip`. Page numbers are one-based PDF pages.

| Original finding | Original SOP evidence | Saved extraction and root cause | Correction |
| --- | --- | --- | --- |
| Missing `300 kg` | §5.0, p. 2. The Verification Floor Check-Scale row specifies a calibrated digital platform scale with capacity **1–300 kg** and daily check-weight verification prior to shift. | `M01-REQ-006` summarized handling aids. `M04-REQ-001` retained the daily verification. The capacity range was absent from the saved extraction. The parsed table contains the range. | Recover the full equipment row, preserving **1–300 kg**, the row label, and the control. |
| Missing `0.05 kg` | §5.0, p. 2. The same row specifies **readability 0.05 kg**. | The saved equipment and verification requirements also omitted readability. This was the second missing value from the same table row. | Preserve the readability in the same row and record it as a verbatim limit. |
| Missing `> 10 kg` | §7.2.1, p. 4, step 2. “Place each de-dusted container on the calibrated verification check-scale and confirm the gross weight matches the warehouse receipt record within ±0.1 kg (for containers > 10 kg).” | `M03-REQ-006` stated “for containers over 10 kg” and stored only `±0.1 kg` as a verbatim limit. The old check matched the literal token and cited the subsection's starting page (p. 3). The step is on p. 4. | Preserve the exact condition and tolerance in the statement and limits. Cite p. 4. Recognize equivalent comparators during numeric matching. |
| Uncovered ergonomic lifting subsection | §6.3, p. 3. “Manual lifting is restricted to a maximum of 20 kg per single operator. Drums or bulk containers exceeding 20 kg must be moved using hydraulic drum lifters, pallet jacks, or two-person mechanical assists.” | `M02-REQ-004` retained the full wording and all three methods. The citation pointed to §6.0, so the §6.3 coverage check could not credit it. | Keep both sentences and cite §6.3, p. 3. The 20 kg limit applies to each single operator. The listed handling methods apply to drums or bulk containers **exceeding 20 kg**. |

## Verification stages

- The source gate compares parsed evidence with eligible Intermediate JSON requirements in the same source section and page range. It checks quantities, quantified operational table rows, bounded mandatory clauses, citations, and annexures. The saved-file gate separately verifies eligible requirements, citations, visuals, and PowerPoint content.
- **PASS** means the source checks found no outstanding issues. **REVIEW REQUIRED** indicates source evidence needs interpretation or the source PDF was unavailable for comparison. **FAIL** identifies a missing or altered mandatory requirement or another blocking grounding error. A direct PDF export retains the diagnostic bundle and withholds the PPTX on failure. Strict mode also withholds the PPTX for unresolved source findings.
- The sample rerun used the saved classifications and extractions, reconciled against the original PDFs. It exercised local parsing, PDF-to-JSON validation, original visual extraction and placement, editable PPTX generation, saved-file verification, and LibreOffice rendering. It required no external API calls.
- The regenerated files are under `samples/output/` with the `_PHASE_5_1_` filename marker. See the validation and traceability reports for each deck's source and visual results.

## Sample results and remaining review

| SOP | Source grounding | Verified requirements | Verified original visuals | Saved slides |
| --- | --- | ---: | ---: | ---: |
| SOP-ENG-047 | PASS | 61 | 5 | 46 |
| SOP-WH-082 | PASS | 58 | 5 | 39 |

The warehouse traceability report places the scale specifications on slide 9, the lifting requirement on slide 11, and the gross-weight verification on slide 15. Both decks passed the LibreOffice render check. The automated source checks returned no outstanding requirement findings. Both decks remain REVIEW REQUIRED for SME/QA to inspect original visual labels and form fields at presentation size and approve release.
