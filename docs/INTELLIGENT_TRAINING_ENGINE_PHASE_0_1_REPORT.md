# SOP training prompt engine — Phase 0.1

This evaluation covers the static teaching path on feature/sop-training-code, working tree based on 7693d16. [Evidence](../output/intelligent-training-engine/phase0_1/run-01/) is kept separately from Phase 0. No interactive or Copilot compiler, new model, new AI call, frontend change or Phase 1 work was introduced.

## Result

The largest structured package now produces a validated prompt covering 593 eligible items, including one reference. Previously the rejected candidate had accounted for all IDs but displayed only 362 teaching points and indexed one reference. Independent reconciliation found 230 missing station-specific duties, even though the historical protected-fact counters reported success. Five long-document blocks have cleared and all originally populated categories still compile.

| Metric | Phase 0 | Phase 0.1 | Status |
| --- | ---: | ---: | --- |
| Original runner, rejected cases | 15/20 | 19/20 | One valid-input case uses a rejection-only oracle |
| Raw misses | 5 | 1 | All five defect classes covered independently |
| Incorrect consolidations at 150 pages | 9 | 0 | 144 record and 86 conditional omissions restored |
| Eligible items represented | 363/593 | 593/593 | Same input and eligibility |
| Audited clause/field units | 718/1,034 | 1,034/1,034 | Original context and citation required |
| Distinct station-specific duties | 350/580 | 580/580 | Four duties per added page |
| Protected facts checked at teaching stage | 1,150/1,150 | 1,321/1,321 | Counts changed with retained content and context |
| 5-page findings | 0 | 0 | Pass |
| 15-page findings | 20 | 0 | Pass |
| 30-page findings | 50 | 0 | Pass |
| 60-page findings | 110 | 0 | Pass |
| 120-page findings | 209 | 0 | Pass |
| 150-page findings | 239 | 0 | Pass |
| Engineering slides, deterministic B | 20 | 21 | Restored formal deviation wording |
| Warehouse slides, deterministic B | 24 | 24 | Same count |
| 150-page pipeline duration | 19.94 s | 16.74 s | Single observed runs under varying host load |
| Full backend tests | 1,047 | 1,124 | Passed |
| Standalone voice / browser | 3 / 26 | 3 / 26 | Passed |

## What changed

The unmodified negative runner reproduced all five misses. It now rejects the 19 genuinely corrupted cases. Its last case generates valid source material and credits only an exception or a failed traceability flag. The correct prompt preserves all five target sentences with no group. Its raw result is still MISSED. The independent test checks the exact input and all five outputs. A different original case injects a wrong consolidation and is rejected. No old expected outcome was edited.

| Previous blind spot | Source-backed control |
| --- | --- |
| Within-point reversals escaped the plan's ID check | Compare ordered procedure clauses in teaching and rendered text, then compare slide and procedure order. Listing alone does not imply a time dependency. |
| Chronology was checked only for inversion of an existing anchor | Compare condition, consequence, direction and explicit timing. Detect a newly invented prerequisite. |
| An extra action left every source verb present | Require support in both directions for learner assertions and reject unmatched additions in the body. |
| An empty record cell retained its ID and citation | Validate the actual record row, all duties, required qualifiers, approved disposition and original evidence. |
| A similarity threshold merged short identifiers | Use indexed ordered signatures to find candidates. Check context, source and displayed claims and protected facts for each original. Retain separate procedure and warning occurrences. |

The training validator recomputes source context from eligible inputs, accounts for multiple teaching points per requirement and checks plan membership. Unsupported hybrid proposals use the existing fail-closed deterministic fallback. Explicit unresolved findings block unknown learner claims. The renderer is used to locate the expected slide payload. The independent fixture reader separately checks the real rendered data to avoid relying on agreement with the generator alone. Existing traceability, source grounding, approval, watermark, no-question and eligibility gates remain in force.

### Files and evidence

* New `src/prompt_engine/claim_alignment.py` provides ordered assertion comparison, structural field binding and contextual predicates. `training_content.py` protects binding lead-ins, technical wording and repeated duties, constrains proposals and indexes candidates. `semantic_propositions.py` distinguishes predicate position and maps segments without whole-slide fallback. `src/validation/training_validator.py` reconciles authoritative evidence and the final learner payload.
* New `tests/test_phase01.py`, `tests/benchmarks/phase01_cases.py` and `tests/benchmarks/phase01_evidence.py` contain regression assertions, fixed independent examples and offline reconciliation. Original Phase 0 scripts and fixtures remain unchanged. The prior paginator edit was already present.
* [Root causes](../output/intelligent-training-engine/phase0_1/run-01/ROOT_CAUSE_ANALYSIS.md) trace the missed cases. [Change register](../output/intelligent-training-engine/phase0_1/run-01/CHANGED_ARTIFACT_EXPLANATIONS.md) links the affected paths to source deltas and tests. [Compatibility](../output/intelligent-training-engine/phase0_1/run-01/BACKWARD_COMPATIBILITY_REPORT.json) records normalized comparisons. The patch under comparisons/ is reversible against the original working tree.
* The 39 pre-change prompt files match prior Phase 0 bytes. The synthetic input digests and validation reports and the original mutation data also match. Of 39 directly comparable prompts, 32 remain identical and seven changed. Five rejected prompts are now published by the offline harness. The branded profile and supporting references were compared separately. All six deck member manifests and both sample video, voice and assessment response pairs match. The original 1,420 Phase 0 files retained their hashes. No commit or push was made.

## Structured results

The following counts are measured from the unchanged synthetic intermediate packages. Operational coverage is independently checked against the statement and ordered context in the learner body. The ledger counts separately listed actions, conjunctive signing and notification duties, and named table fields. Each dependent duty needs its full original condition. The separate nonoperational reference counts toward eligible coverage. Rejected artifacts did not include the supporting Markdown, so baseline reference verification there uses the relocation record. This is an audit of the controlled fixtures, not a universal natural-language measure.

| Pages | Eligible | Audited units before → after | Final protected facts passed | Points before → after | Slides before → after | Final characters | Seconds before → after |
| ---: | ---: | --- | ---: | --- | --- | ---: | --- |
| 5 | 13 | 19 → 19 | 16 | 12 → 12 | 9 → 9 | 9,810 | 0.29 → 0.53 |
| 15 | 53 | 76 → 89 | 106 | 41 → 52 | 15 → 18 | 20,652 | 0.84 → 1.88 |
| 30 | 113 | 136 → 194 | 241 | 71 → 112 | 22 → 33 | 37,342 | 2.08 → 4.34 |
| 60 | 233 | 256 → 404 | 511 | 131 → 232 | 36 → 63 | 70,731 | 7.68 → 6.03 |
| 120 | 473 | 538 → 824 | 1,051 | 272 → 472 | 70 → 122 | 137,689 | 18.16 → 12.73 |
| 150 | 593 | 718 → 1,034 | 1,321 | 362 → 592 | 93 → 151 | 171,521 | 19.94 → 16.74 |

The old 150-page output joined 145 record IDs under station 6. Eight more groups displaced 86 conditional targets. Separately, all 239 gate errors arose from 96 detached parameter interpretations and 143 field headings misclassified as escalation triggers. The actual associations were intact. The fix reconstructs field/value evidence from each specific row and distinguishes labels from commands. No size exception was added.

The 14 table checks passed, covering mixed labels, shared headers, repeated headings, identical numbers, moved fields and swapped values, measurements, units and subjects. All 80 contextual examples passed. The tested predicate recognizer uses a supplied cue for each term and separately records the actual configured escalation matches. No production list of benchmark words was added.

### Generic behavior and limitations

All 32 structured cases passed, including eight populated categories, 16 variations plus the control, the earlier unseen fixture and six scale packages. Six additional business domains exercised only component classification and propositions. All 33 paired cases passed at teaching and rendered levels. This includes 23 distinct paraphrases, ten unchanged controls and 33 unsafe edits. The new holdout contributed eight pairs plus a mixed document with nine checks. Only the genuine duplicate merged. Contradictory statements remained separately visible in the watermarked draft for human review. The holdout disclosed no failing case. See reports/integrated-holdout.json.

The matcher is deterministic. It handles selected inflections, active/passive constructions, field layouts, conditional placement, aliases and independent sentence reordering. New vocabulary, complex nested dependencies, ambiguous pronouns or radically restructured paraphrases can require review. Existing deterministic presentation transforms are trusted within the checked source templates. No claim of unrestricted entailment or detection of every possible contradiction is made. The shared upstream extraction deduplication heuristic remains independent of this work. Live vendor and live extraction behavior were not tested. Engineering's compact work-order sentence retains a less fluent ellipsis, detailed in the change register.

## Performance and PDF boundary

At 150 pages, preparation took 11.46 → 3.34 seconds. Actual pair-gate calls fell from 143,736 to zero because these 592 points had unique candidate signatures. An exhaustive check of all 174,936 pairs on the restored set found zero admissible matches, agreeing with the index. Standalone exhaustive and indexed checks took 1.72 and 0.25 seconds. On a separate 46-point mixed fixture the index recovered all three equivalent pairs from 1,035 possible pairs, producing one three-source merge. No sampling was used. End-to-end traced Python peak allocation grew from 53.80 to 74.21 MB with the restored content and additional validation. The older failed cases also ended before the normal final report. These single-run timings include tracing and varying concurrent backend load. No general throughput claim follows.

All 15 raw PDF profiles parsed. The same 415 pages produced 420 table searches and 835 dictionary reads per pass. Five conditional retries occurred across the two SOPs and the multicolumn fixture. Layout extraction and visual processing consume different data. There is no demonstrated equivalent replacement for conditional table discovery, repeated coordinate work, or dictionary access. The parser was left unchanged. Of 344.88 and 289.46 total measured seconds, 323.73 and 271.35 respectively were inside table discovery. Variability is environmental. Normalized parsed documents, headings, values, chunks, page references, inventories, visual evidence and available grounding results matched. Grounding was run for the two offline SOP inventories and passed both times. The other PDFs were extraction profiles only.

## Verification and next phase

The final backend run passed 1,124 tests, including 77 new Phase 0.1 cases and the original 34 Phase 0 tests. The focused selection passed 138 tests. These counts overlap. The three standalone voice cases, two production builds and both 26-case browser runs passed. The first failing runs and their specific fixes are retained separately. Git whitespace checks passed with the pre-existing paginator line-ending warning.

See [test outcomes](../output/intelligent-training-engine/phase0_1/run-01/REGRESSION_TEST_RESULTS.txt), [performance data](../output/intelligent-training-engine/phase0_1/run-01/PERFORMANCE_COMPARISON.json) and [readiness](../output/intelligent-training-engine/phase0_1/run-01/PHASE_1_READINESS.md). No Phase 1 feature was started.

## Reproduce without modifying the existing run

Use PowerShell at the repository root with the existing virtual environment, local model assets, browser, and frontend dependencies. The benchmark inputs are archived approved packages, local offline inventories, and synthetic drafts. Provider calls in hybrid tests are replayed or mocked. No API credential is needed.

Use a disposable working copy of this tree including the Phase 0 harness, the previous paginator cleanup, the new tests and the original local inputs. To reconstruct the original runtime there, reverse the evidence patch with `git apply -R <path-to-production.patch>`. The three pre-edit files match the Git blobs at 7693d16. The patch includes the new claim_alignment module. Never reverse it in the working project. The original red run contained the first 22 Phase 0.1 tests. The full baseline ran before collection of the new tests.

```powershell
$py = ".\.venv\Scripts\python.exe"
$run = "output/intelligent-training-engine/phase0_1/reproduction-01"
$patch = "output/intelligent-training-engine/phase0_1/run-01/comparisons/production.patch"
$env:PYTHONDONTWRITEBYTECODE = "1"
& $py -B -m tests.benchmarks.phase0_audit $run init
& $py -B -m tests.benchmarks.phase0_pdf $run baseline
& $py -B -m tests.benchmarks.phase0_run $run baseline samples
& $py -B -m tests.benchmarks.phase0_run $run baseline synthetic
& $py -B -m tests.benchmarks.phase0_mutations "$run/baseline"
& $py -m pytest -q -p no:cacheprovider --tb=short --ignore=tests/test_phase01.py
& $py -B -m pytest -q -p no:cacheprovider --tb=short tests/test_phase01.py -k "rendered_obligation or teaching_claim_cannot_borrow or distinctions_survive or all_targets_survive or heterogeneous_table"
git apply $patch
& $py -B -m tests.benchmarks.phase0_pdf $run after
& $py -B -m tests.benchmarks.phase0_run $run after samples
& $py -B -m tests.benchmarks.phase0_mutations "$run/after"
& $py -B -m tests.benchmarks.phase0_run $run after synthetic
& $py -B -m tests.benchmarks.phase01_evidence $run
& $py -B -m pytest -q -p no:cacheprovider --tb=short tests/test_phase01.py tests/test_training_content.py tests/test_phase2_5_semantic_and_benchmark.py tests/test_phase0.py
& $py -m pytest -q -p no:cacheprovider --tb=short
Push-Location src/voice_generator
..\..\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short tests
Pop-Location
Push-Location frontend
npm.cmd run build
npm.cmd test -- --output="../$run/regression/browser"
Pop-Location
git diff --check
```

The pre-fix negative run should fail. Use a new destination for each repetition. Keep the initial failures, log names and environment with the measurements. Run the browser after the scale cases. Save the narrative analysis and regression logs before sealing the directory with `& $py -B -m tests.benchmarks.phase01_evidence $run seal`. The manifest covers the run's contents except itself. It detects changes and the reporting tool refuses to write a sealed run. It does not enforce operating-system write protection.

**PHASE 0.1 VERIFIED — READY FOR PHASE 1**
