# Presenter narration repair and verification

## Exclusion rejection

The report for the user's original Purpose & Scope slide identifies `slide-002:item-06` and the `keep exclusion` failure. The exact upload, rejected sentences and model responses were unavailable. The local Engineering variants have different slide numbers, titles or evidence IDs. The exact historical failure on that upload therefore remains unconfirmed.

The same failure was reproducible on the unchanged synthetic finance and service slide. Its original fact was “Only reopened duplicates are excluded from the resolved-ticket count.” The rejected draft said “From the resolved-ticket count, exclude only reopened duplicates.” The earlier verifier recognized `excluded from` but did not recognize the imperative `exclude` form. The excluded items, the restriction to reopened duplicates and the scope of the resolved-ticket count were identical. The historical attempt failed at the local fact check after source-review coverage was returned. Its raw historical reviewer response was unavailable.

The live replay reused the exact rejected sentence. The independent Luna review returned no findings, bound `slide-004:item-07` to `S6`, and covered all seven facts. The delivery review also passed. A deliberate negative control changed the draft to “From the resolved-ticket count, exclude all tickets.” The source reviewer returned a finding that `S6` changed the excluded subject from reopened duplicates to all tickets and returned empty coverage. No receipt was issued for that attempt. The live repair changed the passage to “Only reopened duplicates are excluded from the resolved-ticket count.” The whole repaired candidate passed accuracy and delivery on attempt two.

## Changes

| Code | Behavior |
| --- | --- |
| `presenter.py` and `fact_changes()` | Recognizes imperative and additional equivalent exclusion forms. An explicit reversal triggers a failure. The independent reviewer still checks objects, qualifications, scope and relationships. Coverage exceptions carry the cited excerpts and IDs into targeted repair. |
| `presenter.py` and `measurements()` | Distinguishes explicit historical changes with matching units from ranges. Numerical direction matters. The number normalization also keeps spelled period labels from becoming extra quantities. The independent reviewer still validates values, period associations and meaning. |
| `presentation.py`, `PresenterScriptGenerator.write()` and `_reviewed_instructor_script()` | Uses the existing fact roles and writing plan. Definitions and orientation facts without requirement IDs receive a supporting annotation for concise explanation, and every required fact still needs coverage. A repair receives the source fact, flagged or cited passage, discrepancy, other citations when supplied, and the original teaching context. Existing supported passages guide targeted repair, with full revalidation of the resulting script. |
| `presentation.py` and `_check_spoken_quality()` | The independent quality prompt focuses on material delivery problems and accepts clear equivalent phrasing. The existing checks for readback and other delivery defects still run. |
| `presentation.py`, `blueprint_presenter.py`, `frontend/src/voice.jsx` and `presenter_workbench.py` | When retries end, AI mode retains the most recent source-accurate draft when available, otherwise the latest candidate is shown as unverified. If there is no candidate, the script is empty and diagnostics remain available. AI approval and synthesis require the existing receipt. The explicit source-readback mode still has its own review path. |

The writer uses the full deck context and structured slide evidence supplied by `presenter_planning.py` and `slide_understanding.py`. Metadata remains outside instructional facts. Supporting facts can be expressed concisely under the same coverage checks, so operational facts cannot be dropped based on their apparent formatting or position. The attempt budget remains three for single-slide writing and two for batch writing.

## Live replay and retained drafts

| Replay | Before repair change | After repair change | Provider usage after change |
| --- | --- | --- | ---: |
| Exact historical synthetic exclusion sentence | Historical attempt rejected with `keep exclusion` | Written on attempt one with seven facts verified | 2,474 tokens |
| Deliberate corruption from reopened duplicates to all tickets | Controlled input | First draft rejected by source review. Second draft restored the original rule and passed both reviews | 7,331 tokens |

An intermediate live run also exercised exhausted attempts. The business KPI candidate remained in the editor as an unverified AI draft with no receipt after three rejections. The earlier run on that slide showed mechanical source readback. The final numeric parsing change was evaluated on the same deck. Human-review drafts whose source accuracy has passed remain editable and require both checks before synthesis. Tests covered retaining an accurate candidate after a later inaccurate rewrite.

## Unchanged-fixture benchmark

`gpt-5.6-luna` produced the following results. The baseline and current runs used the same six original slides. The onboarding roles slide was added as a current-only check. The final metered run verified 26 of 26 required facts across seven Written slides. Each first draft passed both reviews. Separate live runs below provide the evidence for successful repairs and exhausted attempts.

| Slide type | Baseline result | Final metered result | Required facts verified | Provider tokens |
| --- | --- | --- | ---: | ---: |
| Dense finance and service explanation | Written, 1 attempt | Written, 1 attempt | 7/7 | 5,659 |
| Technical table, limits and exceptions | Written, 2 attempts | Written, 1 attempt | 3/3 | 5,894 |
| Ordered procedure | Written, 1 attempt | Written, 1 attempt | 4/4 | 6,163 |
| Definitions | Written, 1 attempt | Written, 1 attempt | 2/2 | 4,142 |
| Business KPI comparisons | Fallback, 3 attempts | Written, 1 attempt | 4/4 | 6,503 |
| Reference and speaker notes | Fallback, 3 attempts | Written, 1 attempt | 3/3 | 6,157 |
| Onboarding roles | Not sampled | Written, 1 attempt | 3/3 | 5,021 |

The final run used 39,539 tokens for seven drafts and their independent reviews. The baseline capture recorded attempts and validator results without token counts. The six comparable slides had two mechanical fallbacks in the baseline and zero in the final metered run.

The baseline business fallback spoke the percentages separately by quarter. The metered Written script said “On-time completion increased from 84% to 91%. Customer credits moved in the opposite direction, decreasing from $4,100 to $3,600.” The source reviewer verified all four metric associations. The technical table retained the full numeric limits and the response for each component. The reference script passed both gates, although its opening repeated the phrase “dispatch record” and still sounded formal.

Across the captured runs the observed outcomes included the following.

- The baseline KPI drafts failed twice on measurement interpretation and once on a stock opening. Its reference drafts failed delivery for fragmentation or repetition. The historical exclusion replay shows a confirmed false positive on meaning-equivalent wording.
- The deliberate exclusion corruption was a genuine accuracy failure and the next draft repaired it. Automated checks also rejected changed amounts, recipients, ordering, conditions and exceptions. Guarding ordinary historical KPI comparisons did not convert an operating interval or an inconsistent numeric direction into the same type of fact.
- In a separate run of the final validators the dense slide failed delivery for repeating the exclusion, then failed accuracy for losing the exclusion and its restriction. Its third draft passed both gates. The technical table in that run exhausted retries after two missing condition markers and one measurement discrepancy. It stayed visible as an unverified AI draft without an approval receipt. Results vary across model attempts even on fixed slides.

The actual drafts, findings and metered responses are saved under `output/presenter-phase5/` in `retry-repair-baseline.json`, `retry-repair-after.json`, `retry-repair-final.json`, `repair-metered-final.json`, and the two `scope-repair-*.json` replay captures. Technical and business examples use synthetic PowerPoint evidence and retain its internal review requirement.

## Regression results and limits

The requested narration suites and additional presenter and content-understanding checks passed 146 tests after the changes. Eight React and Streamlit presenter checks passed, including draft display, editing, explicit source readback and blocked approval for an inaccurate AI draft. The frontend production build and `git diff --check` passed. The broader repository run passed 726 tests during implementation, before the last focused tests and numeric comparison refinement.

The original user's exact slide and historical reviewer responses remain unavailable. Live results verify the same exclusion failure mechanism, the handling of a deliberate scope change, and the behavior of the current pipeline on the named fixtures. An accurate script may still require human delivery review, and a candidate with unresolved source accuracy remains blocked from AI synthesis.
