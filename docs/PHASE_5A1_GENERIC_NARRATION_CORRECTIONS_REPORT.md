# Phase 5A.1 generic narration corrections

Phase 5A.1 separates the spoken meaning of supported PowerPoint decisions from connector metadata. It also restores an exact source trigger when the writer changes its scope, classifies certain author-declared decorative pictures locally, and keeps unresolved visuals visible in the affected slide’s findings.

## Baseline and changes

The checkout matched the Phase 5A frozen revision and dirty fingerprint before production edits. The initial focused suite passed 79 tests. Source and delivery review, signed receipts, bounded repairs, provider pause, speech preparation, approved-source linkage, and the local audio workflow were already implemented. The changes are concentrated in `visual_evidence.py`, `presentation.py`, `presenter_planning.py`, and `narration_repair.py`. The benchmark and regression files are under `tests/`. [Initial gap matrix](../output/presenter-v2/phase5a1/PHASE5A_GAP_MATRIX.json) · [Root cause analysis](../output/presenter-v2/phase5a1/ROOT_CAUSE_ANALYSIS.md)

Native connectors retain their shape IDs, endpoint IDs, original labels, and direction. Supported branches provide a source-linked condition and action directly to the writer and both reviewers. Shared origins and outcomes are represented by shared endpoint IDs. Explicit sequence and concurrency cues have separate representations. Loops retain their links without an inferred exit condition. An under-specified fan-out can still require a visual description. The system uses no coordinates to guess the direction or meaning of a branch.

If a draft swaps a known destination or invents navigation, a pure decision slide can rebuild its wording from supported branches. Mixed slides retain their other claims for scoped review and repair. Condition repair restores the source trigger while keeping the candidate response and untouched passages. It rechecks the complete candidate. A source finding remains visible when several measured controls could be the referent of an unspecified trigger. The signed narration receipt establishes fidelity to the deck. It does not resolve the source ambiguity or approve the procedure for use. [Decision attempts](../output/presenter-v2/phase5a1/DECISION_NARRATION_RESULTS.json) · [Condition attempts](../output/presenter-v2/phase5a1/CONDITION_SCOPE_RESULTS.json)

The writer starts with the substantive point, with openings and counts used when they teach something. Existing localized repetition repair still requires retained evidence coverage and full revalidation. The new guard preserves additional conditions and quantifiers before accepting a removal proposal. There is no extra routine model request for a clean slide. A local repair uses an existing candidate slot and independently rechecks the result.

## Visual evidence

The production path recognizes explicit decorative flags or accessibility labels. It can disregard an authored logo when the exact asset repeats in the same corner slot. It can also disregard a same-position duplicate of an accessible image when the asset, crop, transform, and placement agree. A generic placeholder or bare figure label does not certify an image. Size, repetition, and an empty OCR result do not by themselves establish decoration. Blank slides still skip, and unmarked image-only slides are held.

All three company decks were uploaded through the local application route, and their SHA-256 hashes and slide counts matched Phase 5A. The audit used native shapes, installed Tesseract OCR on embedded pictures, and local LibreOffice renders. It retained structural findings, OCR counts, alpha transparency, and asset reuse counts. The final upload rerun reused the audited render and OCR observations for byte-identical inputs. Production does not insert unverified OCR into spoken instructions. The company files and slide images stayed local. Vision support for the configured model remains unverified. [Company presentation validation](../output/presenter-v2/phase5a1/COMPANY_PRESENTATION_VALIDATION.json) · [Visual evidence before and after](../output/presenter-v2/phase5a1/VISUAL_EVIDENCE_BEFORE_AFTER.json)

| Local company deck | Slides | Readable | Blank | Held | Finding |
| --- | ---: | ---: | ---: | ---: | --- |
| Engineering workbench | 27 | 25 | 0 | 2 | Slides 25 and 26 each contain one document or form image with text outside the native layer. |
| Warehouse workbench | 28 | 26 | 0 | 2 | Slides 27 and 28 each contain a document image with text outside the native layer. |
| Supplied Engineering | 11 | 2 | 1 | 8 | Slides 1–6, 10, and 11 contain unclassified pictures. OCR returned no reliable words in those image regions. |

The four workbench holds have affirmative document evidence. The eight supplied Engineering holds lack evidence that would establish the pictures are decorative or fully explained by the native text. Across the 66 slides, 53 were locally readable, one was blank, and 12 remained held. Each company deck still has a visual hold. The local report records each held slide’s title, visual anchors, render counts, and remaining follow-up. Company-deck AI narration remains unverified.

## Generalization and protected facts

Fifteen distinct synthetic domains were saved and hashed before the production edits. The dataset covers onboarding, human resources, finance, marketing, maintenance, warehousing, education, software, product demonstrations, support, research, project management, safety, administration, and general business communication. All 17 slides produced locally readable plans. The tests exercise ten representations through extraction and narration preview, including notes, bullets, native tables, grouped shapes, and a supported diagram. A separate pair of fixtures confirms changed actors, values and units reach the current plan. [Domain results](../output/presenter-v2/phase5a1/GENERIC_PRESENTATION_RESULTS.json) · [Layout invariance](../output/presenter-v2/phase5a1/CONTENT_INVARIANCE_RESULTS.json)

The negative matrix links actor and state changes, obligations, exceptions, quantities, table and chart swaps, unsupported causes, identifiers, branch order, concurrency, image classification, and qualified repetition to the existing and added tests. Selected mutations were tested with a simulated reviewer that approved the corrupt script. The suite verifies these cases within the supported source patterns. Free-form language and inaccessible visuals still depend on the available evidence and independent review. [Mutation coverage](../output/presenter-v2/phase5a1/NEGATIVE_MUTATION_COVERAGE.json)

## Frozen live evaluation

The eight full live runs used head `61818bb4ea330b4f6e8751eac068184019411596`, dirty fingerprint `523c75f90eeb0f5715f4d085db502e6c69f911db3bfcbc4a5ecaadbd32287043`, the configured `gpt-5.6-luna` model, and the same presenter options. The manifest records source and configuration hashes. Every full run used the same production build. Seven of eight decks completed without edits, and 34 of 35 slides verified. [Frozen manifest](../output/presenter-v2/phase5a1/FINAL_RUN_MANIFEST.json) · [Deck readiness](../output/presenter-v2/phase5a1/COMPLETE_DECK_READINESS.json)

| Live deck | First draft | Repaired | Held | Model calls | Reported tokens | Elapsed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original pilot | 9 | 3 | 0 | 43 | 110,419 | 134.2 s |
| Original holdout | 8 | 0 | 0 | 24 | 58,984 | 74.6 s |
| Dense evaluation | 7 | 1 | 0 | 26 | 66,216 | 92.1 s |
| Reserved leave policy | 0 | 0 | 1 | 5 | 14,696 | 29.7 s |
| Reserved research | 2 | 0 | 0 | 6 | 13,961 | 18.9 s |
| Reserved warehouse | 1 | 0 | 0 | 3 | 9,523 | 10.9 s |
| Three-way decision analogue | 2 | 0 | 0 | 6 | 15,883 | 16.9 s |
| Decorative picture analogue | 1 | 0 | 0 | 3 | 6,114 | 7.2 s |

Both previously held slides verified on the first draft in the frozen runs and their same-build repeats. The enrollment script said, “If the form is complete, file the request. If the form is incomplete, return the request.” It retained a short status introduction. The dense script said, “If a limit is exceeded, mute the feed and notify the sound lead.” Its source ambiguity stayed visible. A replay of the two actual rejected Phase 5A drafts exercised automatic repair with simulated review, recovering both. Those replays and the live repeats are separate from the full-run results. The two live repeats used six calls and 16,437 reported tokens. [Before and after scripts](../output/presenter-v2/phase5a1/BEFORE_AFTER_NARRATION.md) · [Recorded failure replays](../output/presenter-v2/phase5a1/RECORDED_FAILURE_REPLAY.json)

The research chart exposed false rejections of static ranking and comma-attached values during development. The final live script kept 16 in Bed A, 23 in Bed B, and 19 in Bed C, and described Bed B as highest. Both research slides verified. The leave-policy deck stayed held. Its first candidate narrowed the pending-approval rule to the planned request. Its repaired wording kept the broader trigger, but the source reviewer held the phrase “planned requests must be submitted” as a stronger statement than the slide supports. No receipt was issued. Earlier passes and holds remain in their own run folders.

Across the three regression decks, Phase 5A verified 26 of 28 slides and completed one deck. Phase 5A.1 verified all 28 and completed all three. Calls rose from 88 to 93 and reported tokens rose from 220,641 to 235,619. The pilot needed more repair work, while the holdout used fewer calls and the dense deck used fewer tokens. The clean route still uses three model calls. No external visual calls were made. Run timing reflects both model variance and concurrent evaluation. This evidence does not establish a general speed or token improvement. [Calls, tokens, visual audit and timing](../output/presenter-v2/phase5a1/CALL_TOKEN_AND_TIMING_TOTALS.json)

## Verification

The frozen build passed all 938 backend tests, including 356 in the focused narration suite. The frozen browser suites passed all 12 Voice tests and all 8 Workbench tests. An earlier Voice run reached the five-second assertion timeout while JSON audio was still generating. The unchanged Voice tests passed on the frozen run, and the earlier trace is retained. The frontend build and `git diff --check` passed. Local audio evidence includes the text sent to Kokoro and Piper, cached reuse, regeneration, and rejection when deck confirmation or verified wording changes. Human intelligibility was not assessed. [Test transcripts](../output/presenter-v2/phase5a1/REGRESSION_TEST_RESULTS.txt) · [Audio validation](../output/presenter-v2/phase5a1/AUDIO_VALIDATION.json)

## Reproduction

```powershell
.\.venv\Scripts\python.exe -m tests.benchmarks.phase5a1_fixtures
.\.venv\Scripts\python.exe -m tests.benchmarks.phase5a1_evaluate offline --run repeat-offline
.\.venv\Scripts\python.exe -m tests.benchmarks.phase5a1_evaluate live --run repeat-decks
.\.venv\Scripts\python.exe -m tests.benchmarks.phase5a1_evaluate company
.\.venv\Scripts\python.exe -m tests.benchmarks.phase5a1_evaluate report
.\.venv\Scripts\python.exe -m pytest -q
npm --prefix frontend run build
npm --prefix frontend test -- voice.spec.js
npm --prefix frontend test -- workbench.spec.js --timeout=240000
git diff --check
```

## Recommendation

Proceed with Phase 5B profiling on the supported synthetic workflows. Preserve the existing verification gates while investigating the cost of repairs. Broader release evaluation still needs reliable handling of permission and submission wording, supported evidence for the 12 held company visuals, and listening assessment.
