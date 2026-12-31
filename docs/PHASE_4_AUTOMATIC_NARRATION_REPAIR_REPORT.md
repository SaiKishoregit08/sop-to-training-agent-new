# Phase 4 automatic narration repair and selection

PowerPoint narration now keeps each candidate's wording and supporting review separate. A verified first draft returns immediately. A specific source or delivery defect can trigger a local removal, a citation correction, or a targeted rewrite within the existing slide budget. The selected wording is independently checked and prepared for speech before the existing receipt and audio confirmation gates apply.

## Baseline and reproduced defects

The baseline was the actual final Phase 3 working tree, including the named-record chronology safeguard. It generated a fresh run on the original 12-slide synthetic presentation and on an eight-slide frozen non-SOP holdout. The historical captures remain intact. The baseline metadata records the Git revision, working-tree diff fingerprint, untracked source hashes, fixture hashes, model, style and draft budgets. The historical replay reused stored evidence and wording without issuing approvals. [Baseline provenance](../output/presenter-v2/phase4/BASELINE_METADATA.json) · [Baseline replay](../output/presenter-v2/phase4/BASELINE_REPLAY.json)

The captured Phase 3 writer payloads established the following defects.

- The inspection plan correctly grouped the shared wheel check, but the actual candidate could repeat the same organizing relationship in a different way at the end.
- The budget slide was classified as a comparison and supplied both amounts. Its plan gave the writer no explicit relationship to explain. The fresh baseline passed a draft that stated both amounts without saying which was higher.
- The mixed-controls plan treated the whole paragraph as a conditional outcome. The locked gate governs the call to the custodian. The attendance duty and youth-program scope stand on their own.
- The dense instrument plan stopped at “If the limit is exceeded,…” in its teaching point and relationship. The original evidence sent in the same request still contained both responses. The clipping weakened the plan and did not remove the facts from the evidence payload.
- Explicit connector endpoints and branch labels reached the writer as descriptions of connectors. The plan now identifies the decision and outcome that the narrator should teach.
- A reference draft from the Phase 3 archives changed a description of a register into a new duty and implied an order between records. The Phase 3 final check caught the named-record case. Phase 4 extends the checks to ordinary operational prose where the evidence and passages make the relationship identifiable.

## Repair and selection behavior

The plan preserves exact claim spans for conditional triggers, dependent actions, named recipients and separate duties. Comparable observations link their subject, period, unit, value and supported direction. A row comparison stays within the row. A generic source trigger such as “the limit” stays generic when the slide gives several technical limits without naming the applicable one. Connections retain the supplied labels and directed endpoints. The writer, source reviewer and delivery reviewer receive the complete relationships and the relevant source spans. The delivery reviewer also receives the canonical teaching points. [Release writer inputs](../output/presenter-v2/phase4/RELEASE_WRITER_INPUTS.json)

Each candidate has a digest-backed passage namespace. The reviewer can use short IDs within its own request, and the server binds those IDs to the exact candidate. A finding captures its stage, kind, severity, known claim and passage IDs, source offsets and repair objective. Unknown or foreign structured IDs invalidate that response. Legacy free-text findings remain blocking when substantive. A style-only preference adds no retry. Provider failures, malformed responses and unreadable source have distinct outcomes.

The engine can narrow an overbroad citation for a uniquely reproduced numbered step. The original candidate text stays unchanged and the local source gate verifies the revised proof. For a proposed redundant ending, the engine verifies that every mandatory fact still has an explicit retained passage before attempting a deletion. Reviewer-identified rewrites can replace only candidate-scoped passages and keep the other wording verbatim. Unlocalized findings can trigger an evidence-based rewrite. Identical rejected wording consumes an attempt without another source or delivery review.

Every changed candidate runs through local validation, independent source and delivery reviews on the full assembled script, and speech preparation. The engine selects the first fully verified result without an extra ranking call. When all candidates are held, a source-checked candidate takes precedence over a draft that only passed local checks. Equal-status drafts retain the earlier candidate. The draft keeps its true status and gets no new receipt. A successful slide and its downloads remain available when another slide fails.

Whole-deck and targeted deck generation use at most two candidate slots per slide. An individual rewrite can use three. A local edit consumes a slot. Application review retries and citation repairs are bounded for each slot. The PowerPoint request uses a 240-second per-slide dispatch budget with the same SDK retry ceiling of two per provider call. Diagnostics record wall time, reported tokens, application calls and observed transport attempts. If the user cancels, the stream stops issuing results and the engine stops dispatching model calls. A provider call already in flight may finish.

## Live and offline evidence

The same configured `gpt-5.6-luna` model, presenter style and consent setting were used on both synthetic decks. Company PowerPoints were excluded from live generation. The fresh final runs are reported separately from the first Phase 4 runs and from later replay-seeded repairs. A replay-seeded repair starts with actual recorded wording and uses live review and rewriting as needed. The replayed writer response is identified separately in call totals.

The first Phase 4 pilot retained an intake draft when a delivery-versus-dispatch distinction and then an overlapping step citation blocked its two attempts. That failure led to narrower proof for exactly reproduced steps. A subsequent full pilot verified all 12 slides. The intake script kept the 30-minute dispatch deadline and ordered actions. After a final chronology guard change, a fresh pilot rerun was attempted but the configured model provider was unreachable on all 12 slides; this failed run is retained separately and does not replace the verified 12-slide capture. A later live repair never replaces a held row in an earlier full-run result.

Real defects in the live evidence include a repeated ordering explanation, a flat budget comparison and the invented duty to use a register. The held wheel-table replay is also informative. On the first replay, the local deletion removed the repeated closing, but the fresh source review found that the opening implied an unsupported sequence. The slide stayed held within its two-candidate budget. A later targeted replay applied a source-restoring repair and passed its fresh source and delivery reviews. This demonstrates that approving an earlier candidate's evidence does not confer approval on an edited candidate.

The latest full frozen holdout run verified all 8 slides. On slide 6, the repair restored the condition to the specific transfer action; timing did not spread to the pressure and temperature checks. That run and the prior verified 12-slide pilot are the final paired decks. The additional provider-unavailable pilot attempt, the one-slide table repair replay, and earlier unrecovered runs remain separately listed in the totals.

The artifacts contain the original and selected scripts, the complete available candidate-specific citation mappings and the reasons for selection. For baseline attempts whose intermediate draft was not recorded, the evidence labels the available final wording. The blinded packet randomizes slide order and A/B assignment without showing pipeline status. Its key is stored separately. The desk assessment examines naturalness, clarity, factual completeness, logical relationships and repetition. It does not represent listener preference or classroom effectiveness. [Scripts and repairs](../output/presenter-v2/phase4/SIDE_BY_SIDE.md) · [Blinded comparison](../output/presenter-v2/phase4/BLINDED_COMPARISONS.md) · [Calls, tokens and elapsed time](../output/presenter-v2/phase4/CALL_TOKEN_AND_TIMING_TOTALS.json)

The synthetic structural benchmarks include the generic 20-slide deck, the frozen holdout and two additional offline non-SOP examples. The protected-fact tests cover chart associations, alternate sequences, scoped responses, currency and values, table conditions, named reference and ordinary action force, distinct timing, foreign patch references, malformed responses, transport retries and cancellation. [Offline benchmark](../output/presenter-v2/phase4/OFFLINE_BENCHMARK.json) · [Mutation and regression cases](../output/presenter-v2/phase4/NEGATIVE_AND_POSITIVE_TESTS.json)

## Audio and release controls

The simulated narration and reviewer test used the production repair and receipt paths. Actual local Kokoro and Piper both received the exact selected prepared narration, including `A L G` and `three P M`. Regenerated WAV clips used the same verified wording. Changing the time in the regeneration request or omitting deck confirmation was rejected. This verifies text handoff and audio generation. Listening quality was not measured. [Audio validation](../output/presenter-v2/phase4/AUDIO_VALIDATION.json)

PowerPoint fidelity remains separate from verified linkage to an approved SOP. Receipt binding still incorporates the actual deck, slide, and visual description. Phase 2 speech locale and normalization are checked during synthesis, and user edits still require their own review. Source readback remains a separately selected mode. It is not the recovery path for AI failures.

## Reproduce the evaluation

The final implementation passed the complete backend suite (871 tests), the focused narration and Phase 1–3 regression set (289 tests), the frontend production build, 12 voice browser tests and 8 full workbench browser tests. The final live paired pilot verified 12 of 12 slides; the latest full holdout verified 8 of 8. The recorded table repair replay verified its single selected slide. A separate pilot rerun after the final chronology guard could not reach the configured provider; its 12 failures are retained and labeled as provider failures. `git diff --check` passed.

Run these commands from the repository root with the project environment. The live harness requires the existing model configuration and explicit permission to send only the synthetic fixtures. An unused suffix gives each new live run its own file.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q tests/test_automatic_narration_repair.py tests/test_presenter_validation_phase4.py tests/test_semantic_teaching_plan_phase3.py tests/test_generic_presenter_narration_phase3.py tests/test_context_aware_pronunciation.py tests/test_automatic_deck_narration.py tests/test_powerpoint_voice.py tests/test_powerpoint_content_understanding.py tests/test_presenter_training.py tests/test_presenter_narration_phase3.py --junitxml=output/presenter-v2/phase4/FOCUSED_RUN.xml
npm --prefix frontend run build
npm --prefix frontend test -- voice.spec.js
npm --prefix frontend test -- workbench.spec.js
git diff --check
.\.venv\Scripts\python.exe output/presenter-v2/phase4/evaluate_offline.py
.\.venv\Scripts\python.exe output/presenter-v2/phase4/evaluate_audio.py
.\.venv\Scripts\python.exe output/presenter-v2/phase4/evaluate_live.py pilot REPEAT
.\.venv\Scripts\python.exe output/presenter-v2/phase4/evaluate_live.py holdout REPEAT
.\.venv\Scripts\python.exe output/presenter-v2/phase4/evaluate_live.py seed REPEAT
.\.venv\Scripts\python.exe output/presenter-v2/phase4/summarize_evidence.py
```

## Limitations

The pipeline can still hold an ambiguous or incomplete candidate when a rewrite would exceed the slide's budget. A valid but unusually phrased comparison can require another pass when its relationship cannot be bound locally. A material visual still needs readable evidence. A few verified scripts retain formal introductions or awkward phrases. The benchmarks measure synthetic coverage and wording quality under these checks, not performance across every type of PowerPoint or observed learner outcomes.
