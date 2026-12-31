# Phase 7 final readiness report

Version 1.0, 31 December 2026.

## Decision

**READY FOR CONTROLLED STAGING**, offline (shadow mode) and behind the mode switch that is off by default.

Not ready for a controlled production pilot and not ready for production. The gates below remain open.

## Basis of the decision

- All seven agents run from one request through the existing orchestrator, with live PDF ingress, central correction, one provider ledger and the workbench page. Details: implementation report.
- Every acceptance gate that can be measured without a real model is met on the frozen synthetic SOPs. Numbers: evaluation report, section 2.
- The existing test suite shows no new failure against the original code. Numbers: evaluation report, section 6.
- Legacy mode is the default. With it the hybrid is hidden and unreachable, and existing behaviour is unchanged. Rollback to legacy is tested.
- No paid request was made. No real SOP was transmitted. Production routing is off and is refused by the code.

## Open gates

| # | Gate | Needed to close it |
|---|---|---|
| 1 | Live evaluation with the real model (Stage 7.3) | Written authorization of the exact budget in the preflight, then the run |
| 2 | Fresh structured first-pass rate of at least 95 % for each capability | Result of gate 1 |
| 3 | Offline gates confirmed with real model replies | Result of gate 1 |
| 4 | Phase 2.1 qualified instructional review | A qualified reviewer |
| 5 | Phase 3 qualified presentation review | A qualified reviewer |
| 6 | Slide optimization direction, 36 versus 27 slides in the seven-case comparison | A decision by the reviewers. Not changed in Phase 7 |
| 7 | Live arrangement evidence, so far one multi-option case | More live cases, part of gate 1 or a later run |
| 8 | Phase 5 narration and listening reviews | Reviewers, and audio from a real local voice |
| 9 | Phase 6 SME and QA review of assessments, and more evidence for open-ended drafting | SME and QA |
| 10 | Final approval for production routing | Separate written approval after gates 1 to 9 |

No human review was performed or simulated in Phase 7, and no acceptance criterion was relaxed. Every hybrid output
carries the draft marking and the run report lists the release blockers.

## Observations for the reviewers

These were seen in the outputs and are left for the reviews above. They were not changed.

- The line "Learning focus: Respond the cited content." is not grammatical.
- Tables are read aloud as label and value pairs.
- A References section is taught and can be quizzed.
- The hybrid plans 43 to 45 slides for the two 7-page real SOPs, where the older path plans about 24.
- Many questions are simple recall questions.
- Numbered steps are shown with a note that the numbers do not imply order.
- A single page is cited as "p. 2-2".

## Limits of this evidence

- Results come from a scripted model. They prove the integration, not model quality.
- The labels were written by the implementing developer from the authored SOP text. They are engineering labels, not SME or QA review.
- The second SOP set has been used to fix defects, so it is no longer an unseen test. A fresh unseen set is advisable for the live evaluation.
- The baseline of 1,530 passed and 7 skipped backend tests, 26 of 26 browser tests and 3 of 3 voice tests could not be reproduced in this checkout, on the original code either. Sample outputs that are not in version control, a slide renderer (LibreOffice) and a local voice model are missing here. The comparison in the evaluation report is therefore original code against final code in the same environment.
- The Phase 4 to 6 reports, blinded review packets and archived live evidence named in the Phase 7 brief are not in this checkout.
- Audio was exercised with a test voice only.

## Findings outside the hybrid, reported and not changed

The legacy routes were left as they are. These points concern them:

1. No login, and no size limit for SOP PDF uploads on the legacy routes. `/docs` and `/openapi.json` are open.
2. An Intermediate JSON upload can state its own approval, and a PDF marked APPROVED without approver or date is accepted.
3. A PDF upload without a configured model key ends in a raw HTTP 500.
4. Two prompt routes block the server for about 3 seconds for each request while they work.
5. Version 2 of an SOP overwrites the saved files of version 1.
6. With "save on server" off, extracted images still remain under `samples/output/visual_assets/`.
7. With AI on, the legacy path can drop a duty unnoticed and takes the approval status from the model. The hybrid prevents both.
8. In Mode C a failed verifier still reports the content as verified, and the cost estimate assumes another model.
9. There is no lock file, no CI and no container build. The README links to a missing file.
