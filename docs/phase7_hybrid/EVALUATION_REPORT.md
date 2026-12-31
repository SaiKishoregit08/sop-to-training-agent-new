# Phase 7 evaluation report (offline)

Version 1.0, 31 December 2026. Code fingerprint (candidate): `7a6802dfff7dd74b1cc3f489a00d1ef4844cd68cb965ad5994759434fe356941`.

## 1. What was measured, and what was not

Everything ran on this computer. Model replies came from a scripted stand-in that is reached through the real OpenAI SDK
and Instructor, so request shapes, budgets, decoding, correction and reuse are exercised for real. **Nothing was sent to a
model and no paid request was made.** These results measure the integration. They say nothing about how well a real model
performs, and no claim about model quality is made from them.

The documents are 18 synthetic SOP PDFs with labels written from the authored text, independent of
pipeline output: 10 that must be delivered and 8
that must be stopped (draft, pending, superseded, approved without approver, contradictory limits, and instructions
addressed to an AI tool in prose and in a table). The Engineering and Warehouse SOPs were run offline only and were never
transmitted.

## 2. Acceptance gates

| Gate | Required | Measured offline | Status |
|---|---|---|---|
| Routing exact | 100 % | 100.0 % of 27 routes | met |
| Dependency execution | 100 % | every route delivered exactly the requested outputs (part of "routing exact") | met |
| Unnecessary agent runs | 0 | 0 | met |
| Documents handled as labelled | all | 100.0 % of 36 runs (each document without AI and with scripted AI) | met |
| Teaching delivery, no mandatory omission | at least 95 %, zero wrong omissions | 100.0 % of labelled duties and table rows | met |
| Protected evidence and critical numbers | 100 % | 100.0 %, and 100.0 % with injected faults (4278 checks) | met |
| Assessment answers | 100 % | 100.0 % of 2266 questions graded against the authored text | met |
| Repairable cross-agent faults recovered | at least 95 % | 100.0 % of 87 fault cases, 100.0 % of 30 recovery cases | met |
| Fresh structured first pass for each capability | at least 95 % | not measured | **open: needs the authorized live evaluation** |
| Unsupported critical claims | 0 | 0 quantities without support in the source | met |
| Assessment leakage | 0 | 0 learner files with answers, 0 questions inside slide prompts | met |
| Approval and watermark violations | 0 | 0 unmarked outputs, 16 of 16 problem documents stopped | met |
| Stale reuse | 0 | a code change retires stored results (`test_a_code_change_retires_stored_results`); reused runs gave identical content | met |
| Harmful unrelated changes | 0 | corrections regenerated only dependent outputs and preserved the rest in 10 of 10 cross-agent cases | met |
| Unauthorized provider usage or transmission | 0 | 0 paid requests; network access without exact written approval is refused (6 tested cases) | met |
| Full regression on the final candidate | passed | see section 6 | met: no new failure |
| Human reviews | before production release | not done | **open** |

## 3. Four ways of handling the same faulty model replies

87 cases, each with one injected fault in one agent's reply (wrong number, missing or foreign items,
invalid JSON, schema error, timeout, HTTP 500, stale or invalid option). Every way receives the same scripted faulty reply at
the same request. Replies to later requests can differ, because later agents then work on differently corrected input.
The stored reply fingerprints contain run-specific identifiers, so a byte-for-byte match of all first replies between the
ways is not demonstrated by this evaluation.

| Way of handling | Result |
|---|---|
| Raw AI proposals, used as they are | 6648 of 6895 proposed items correct (96.4 %) |
| Validation only, reject without correcting | 102 of 348 requested outputs delivered |
| Deterministic correction, no repair requests | 332 of 348 outputs delivered, 83 of 87 cases fully recovered, 0 unsupported quantities |
| Full hybrid correction | 348 of 348 outputs delivered, 87 of 87 cases fully recovered, 0 unsupported quantities, 65 repair requests |

## 4. Failure handling

| Kind of case | Passed |
|---|---|
| Budget | 5 of 5 |
| Cancel and resume | 6 of 6 |
| Process killed | 5 of 5 |
| One branch fails | 4 of 4 |
| Fault missed by its own gate | 10 of 10 |

Budget cases allow 1, 2, 4, 8 or 12 requests and must still deliver every output with every duty. Cancel and resume, and a
killed process, must end with the same content as an undisturbed run and must not send any request twice. One failing
branch must not stop the other outputs.

## 5. First run on new SOPs, before any fix

The second document set (13 SOPs, one for each category T05-01 to T05-08 plus five that must stop) was
written and labelled before the hybrid was run on it. On that first run 20 of 26 runs
behaved as labelled. The six defects it exposed are fixed and each has a regression test. The unchanged first-run result
files are kept in `evidence/first_run_before_fixes/`.

| Defect found by the first run | Fix |
|---|---|
| An SOP marked APPROVED with no approver and no approval date was taught | The hybrid stops it (`document_not_approved_for_training`) |
| An SOP with 2 to 8 °C in one section and 10 to 15 °C in another was taught | The hybrid stops it and names both places (`source_conflict`) |
| With AI, a definition holding a limit ("differ by not more than 0.5 mg") was lost while the run reported success | Definitions are restored from the source like table rows |
| With AI, "20 °C" was listed as a limit beside "-20 °C" | Limits keep their sign, in the hybrid and in the shared mapper |
| With AI, two assessments failed on duplicate question wording and one fell back | Question wording names the section and statement position |
| One-page SOPs taught and quizzed their page footer | The parser drops the footer line |

Because the labels of this set have now been used to fix the code, it is a regression set from here on and no longer an
unseen test.

## 6. Regression

| Suite | Original code | Final code |
|---|---|---|
| Existing backend tests | 1,260 passed, 10 failed, 260 errors, 7 skipped | 1,260 passed, 10 failed, 260 errors, 7 skipped. The same 270 tests fail or error, none new |
| New Phase 7 and scope tests | none | 212 passed: 164 engine, 31 API, 17 page and chapter scope |
| Browser tests | 19 passed, 4 failed, 3 skipped | 27 passed (the 19, plus 5 hybrid and 3 scope tests), the same 4 failed, 3 skipped |
| Standalone voice tests | 3 failed (no local voice model in the test environment) | 3 failed, the same (no local voice model in the test environment) |
| Real Engineering and Warehouse SOPs, offline, all four outputs | not possible (hybrid not reachable) | both verified: 45 and 43 slides, 33 and 22 questions, 0 corrections, 0 paid requests |

The 270 failing or erroring backend tests and the 4 failing browser tests need sample outputs that are not in version control, or a slide renderer (LibreOffice). They fail identically on the original code. The baseline named in the Phase 7 brief (1,530 passed and 7 skipped, 26 of 26 browser tests, 3 of 3 voice tests) could not be reproduced in this checkout.

## 7. Performance (scripted model, this computer)

| Document | Without AI | Reused | Scripted AI | Scripted AI reused | Requests | Requests when reused | Stored | Same content when reused |
|---|---|---|---|---|---|---|---|---|
| glovebox-operation | 4.76 s | 2.11 s | 9.45 s | 2.44 s | 19 | 0 | 288 kB / 369 kB | yes |
| needle-cleaning | 6.39 s | 3.3 s | 6.4 s | 3.02 s | 23 | 0 | 354 kB / 437 kB | yes |
| centrifuge-operation | 5.94 s | 2.9 s | 5.35 s | 2.19 s | 25 | 0 | 365 kB / 452 kB | yes |

Reuse served 8 of 8 stages from the earlier run. Three runs, two at
a time in separate workspaces, finished in 11.77 s with 3 of
3 correct. Peak memory of the process was 518 MB. Times with a real model will
be dominated by the model's response time, which is not measured here.

## 8. Files

Result files and traces: `evidence/evaluation/`. Example outputs: `evidence/examples/`. Correction ledger:
`evidence/correction-event-ledger.json`. Fingerprints: `evidence/MANIFEST.json`.
Reproduce: `python -m tests.benchmarks.phase7_run <part> <folder>` for the parts fidelity, routing, faults, recovery,
performance, preflight and report.
