# Phase 1.2 · Training selection reliability

[Company review](../output/intelligent-training-engine/phase1_2/run-01/TRAINING_SELECTION_REPORT.html) · [Live synthetic review](../output/intelligent-training-engine/phase1_2/run-01/live/TRAINING_SELECTION_REPORT.html) · [Recorded replay](../output/intelligent-training-engine/phase1_2/run-01/replay/TRAINING_SELECTION_REPORT.html) · [Company commands](../output/intelligent-training-engine/phase1_2/run-01/COMPANY_SOP_EVALUATION_COMMANDS.md)

## Decision

Keep the experimental analyzer isolated. Combined execution remains the candidate under evaluation. Sequential remains available. No production prompt, slide, extraction, company model workflow or public API was changed. No additional agent or Phase 2 integration was introduced.

## Implementation

Each live proposal now supplies six dimensions for duty, learning, dependency, consultation, exclusive administration and uncertainty. Local checks require a cited source span, distinguish a lookup from an obligation to consult, and reject inconsistent removals. A quote establishes provenance. The model can still misinterpret its purpose. Source-based protection and verified dependencies take priority over removal. Bare compounds can be contested while their production safety gate stays active. A gerund object with a temporal condition can trigger protection. This does not establish full grammatical understanding.

A repair receives only pending targets, findings and previous proposals with source context. The transaction log keeps the validated choices, failures and original proposals separate. A foreign ID invalidates the attempted change. The final dependency pass records any affected units. Source-linked definitions and exceptions outrank optional context selected by scope and lexical overlap. The cache binds inputs to context, configuration, contract, model and source. Group size is bounded by output and input estimates. The new live run used a maximum of five items per request.

The original Phase 1.1 run was verified against its 494-file manifest. Offline reprocessing of recorded combined batches gave 22/24 historical, 20/40 development and 18/24 former holdout. Legacy responses lack the new dimensions. Scripted offline results were 23/24, 24/40, 14/24 and 34/64 respectively including the new holdout. They test accounting and gates only. Both company inventories match their PDFs. Their 62 and 70 units were all selected by the scripted provider. No live company relevance conclusion is possible.

## Evaluation design

Frozen labels cover the original 88 units plus eight new documents with 64 units. The latter contain 21 direct, eight concise, 16 consultation, 16 administrative and three intentionally unresolved labels. Scoring merges direct and concise teaching, as in Phase 1.1. Three-class macro F1 averages teaching, reference and exclusion. Overall accuracy gives credit for correctly detecting deliberately ambiguous or contradictory items. Other reviews count as misses. The independent repeat is separate. Item-level Wilson intervals in the JSON are descriptive because decisions within documents are correlated. Small samples and synthetic domains limit external validity.

## Actual combined results

**PHASE 1.2 FAILED — CORRECTIONS REQUIRED**

| Set | Teach / lookup / exclude / review labels | Raw correct | Final correct | Macro F1 | Lookup recall | Exclusion precision | Reviews |
|---|---|---|---|---|---|---|---|
| Historical | 16 / 4 / 4 / 0 | 16 | 18/24 | 0.720 | 1/4 | 3/3 | 5 |
| Development | 20 / 10 / 10 / 0 | 27 | 16/40 | 0.418 | 1/10 | 2/4 | 22 |
| Former holdout | 12 / 6 / 6 / 0 | 20 | 12/24 | 0.486 | 0/6 | 3/4 | 11 |
| Independent | 29 / 16 / 16 / 3 | 29 | 18/64 | 0.295 | 0/16 | 3/4 | 48 |

Historical performance regressed from 22/24 and former holdout performance from 18/24. Independent accuracy was 28.1% with a descriptive Wilson interval of 18.6–40.1%. Only 12/29 teaching labels were selected. Of the 48 reviews, 45 were avoidable relative to labels. No reviewed duty counts as taught. The independent repeat matched eight of eight dispositions but six were reviews. Definition, conflict and late exception links survived chunking. This does not demonstrate reliable cross-group selection.

Across 152 primary decisions, 48/77 teaching labels were taught. All 152 sources retained their protected fact identities. 49/78 guarded units were selected, the rest held for review. Four guards were contested. None of the 15 exclusions removed a required teaching label, but four removed useful references. On the known set, the previous two false positives remain guarded as contested and the previously missed conditional duty gained protection. Three new teaching labels lacked mandatory flags and were held for review.

## Failures and repairs

All 52 live requests returned HTTP 200. Initial schema parsing succeeded on 34/44 calls. Only 32/44 provided complete target IDs and seven groups initially passed every validation. All eight repair responses parsed. Eleven of 44 groups ended with accepted candidates for every target. Across all captures including the repeat, 32 items lacked a usable proposal. Ten parse failures involved forbidden metadata fields or invalid disposition or concept enums. None reported length termination. Instructor used TOOLS. Among initial findings were 40 unsupported learning-purpose mismatches, often an administrative flag paired with a lookup disposition. Invalid flags or unsupported quotes could veto a correct proposal.

Eight live repair calls covered 19 targets. Six incorrect or missing proposals became correct. Six initially correct but unvalidated dispositions ended incorrect, five in review and one as an incorrect exclusion. No unrelated accepted decision was rewritten. The remaining 29 attempted repair batches were blocked before transport. The shared allocation was consumed during historical and development cases. Later cases therefore had no chance of live repair. The independent quality target was missed under this policy.

The tested live engine snapshot is under baseline/live_engine. Subsequent offline fixes retain the original proposal, strip matching outer quotation marks only when the inner quote matches source, isolate annotation changes to pending IDs, and prevent a disputed teaching or lookup proposal from being removed on the identical citation. A historical replay recovered the seal instruction. The development directory example moved from incorrect exclusion to review. Partial-item recovery also accepts a complete single tool call with finish status stop, verified with a local stub. These changes were not retested with paid requests. No holdout labels or prompts were changed to improve scores.

## Budget and compatibility

The approved 56 request, 340,000 estimated input and 50,400 maximum output ceilings include a conservative reservation for four dummy-key preflight events during failed mock setup, with no provider response or reported usage. The live run used 52 requests, 214,332 estimated input and 46,800 reserved output. Including the reservation gives 229,262 estimated input and 50,400 reserved output. Live gpt-4o-mini-2024-07-18 reported 84,705 input and 10,511 output tokens, 95,216 total. Summed request time was 185.3 seconds. No configured price was available. On the original 88 units, combined usage rose from 37,524 to 60,856 tokens across 22 versus 34 requests. Smaller groups, the new response contract and repairs all contributed. No stronger training model was confirmed.

Engineering and Warehouse stayed at 21 and 24 deterministic slides. All 75 compatibility checks, 1,190 backend tests, three standalone voice tests, 26 frontend browser tests, build and diff checks passed. Final focused tests passed 180 cases after offline follow-up changes. Browser checks included the 160 live rows with repeats. See REGRESSION_TEST_RESULTS.txt for timing and collection differences.

## Evidence and reproduction

All evidence is under output/intelligent-training-engine/phase1_2/run-01. Use COMPANY_SOP_EVALUATION_COMMANDS.md for tested offline and separately gated company workflows. The recorded synthetic invocation below is historical. The budget is exhausted. The runner requires the frozen file in the sibling baseline folder and refuses existing output directories.

```powershell
.\.venv\Scripts\python.exe -B -m tests.benchmarks.phase12_run output/intelligent-training-engine/phase1_2/run-01/live synthetic --authorize synthetic --limits 52 324000 46800
```

Phase 2 remains blocked. No commit or push was performed.
