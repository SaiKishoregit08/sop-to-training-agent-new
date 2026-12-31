# Presenter quality retry investigation

## Findings

`PresenterScriptGenerator.write()` builds the slide's source facts, content structure and writing plan. `_reviewed_instructor_script()` supplies those inputs on every attempt, alongside the last parsed draft and its teaching plan. `_check_source_accuracy()` runs again for each draft before `_check_spoken_quality()` invokes the separate presenter reviewer. A draft gets a receipt only after both checks pass.

The earlier quality retry requested the minimum wording change. That discouraged reorganizing a dense explanation. Each retry received only the latest failure, so a later accuracy rejection displaced the earlier delivery feedback. Quality findings were joined and truncated at 1,600 characters before reaching the writer and diagnostics. The original facts and structured plan were present, but the successful accuracy review's evidence-to-passage mappings were not passed to the next writer attempt.

The live reference slide reproduced the problem before the change. Three drafts passed accuracy and failed delivery. The reviewer successively objected to a redundant reference, an awkward appended phrase, and an awkward timestamp instruction. The retry made local changes and exhausted its attempts. The last result remained fallback with no AI approval receipt.

## Changes

- `presentation.py` passes complete quality findings, retains prior retry stages and feedback, and supplies the most recent source-verified fact coverage as context. It asks for a coherent full explanation and permits regrouping, splitting sentences and improving transitions while preserving all controls.
- Each rewritten script still undergoes the existing local checks, independent source review and independent delivery review. The coverage from an earlier accurate draft guides rewriting and does not approve a later draft.
- `tests/test_presenter_validation_phase4.py` checks retained feedback and coverage across a quality failure followed by an inaccurate rewrite. A separate test checks feedback beyond the former length limit. Existing tests exercise unsupported changes, approval and fallback.

## Live before and after

Both runs used `gpt-5.6-luna`, the same six synthetic slides and the single-slide workflow. Each is one live run, so differences can arise from model variability. All written outputs passed both gates and had complete required evidence-ID coverage.

| Content | Before | After | Observed result |
| --- | --- | --- | --- |
| Dense multi-column paragraph | Fallback, 3 drafts | Written, 1 draft, 7/7 facts | The new run grouped finance and service points. Its first draft passed, so this case does not demonstrate a successful retry. |
| Technical table | Written, 2 drafts | Written, 2 drafts, 3/3 facts | Both runs initially omitted explicit conditional markers and then restored them. |
| Ordered procedure | Written, 2 drafts | Written, 1 draft, 4/4 facts | The accepted new script retained all four ordered actions and the final timing dependency. |
| Definition | Written, 1 draft | Written, 1 draft, 2/2 facts | The new script connected the missed window to its exception-log entry. |
| Business KPI table | Written, 1 draft | Written, 2 drafts, 4/4 facts | The first new draft was rejected by the measurement check. The retry passed, though it remained list-like and omitted quarter labels from later pairs. |
| Reference and speaker notes | Fallback, 3 drafts | Fallback, 3 drafts | Accuracy passed for the final two new drafts. Delivery review still rejected the final draft for a mechanical opening and asked for a different structure. |

On the reference slide, the second new draft said “Use the Dispatch Register and its dispatch record fields as the reference. Make one entry containing the parcel identifier and the handoff timestamp.” The reviewer asked to combine the register and action. The third draft followed that suggestion, but the next review called the resulting opening mechanical and asked to lead with recording the fields. This live case shows conflicting or unstable quality feedback can still exhaust retries. It did not yield a verified AI script.

The dense slide changed from fallback readback beginning “Finance. Renewal revenue includes service renewals only” to a written script beginning “For finance, renewal revenue includes service renewals only. Customer credits are reported separately from that revenue.” The model wrote that version on its first attempt. The business retry changed a rejected comparison sentence about the percentage increasing between quarters into “On-time completion is 84% and 91%.” It passed both automated reviews, but the compressed quarter association limits its spoken clarity.

The captured original drafts, statuses and reasons are in `output/presenter-phase5/retry-before.json` and `output/presenter-phase5/retry-after.json`. Source-accuracy results for the after run are PPTX-grounded and require human review. These samples do not establish that the change reliably resolves quality retries across arbitrary decks.

## Verification

The focused narration and presenter suites passed 125 tests. React and Streamlit presenter browser checks passed 8 tests, including fallback approval blocking. Tests use simulated provider responses to verify feedback propagation, rejection of unsupported changes, fresh accuracy review and receipt behavior. Live model responses above are the evidence for observed delivery behavior.
