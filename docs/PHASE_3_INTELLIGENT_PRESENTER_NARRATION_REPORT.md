# Phase 3 intelligent presenter narration

The PowerPoint voice engine now indexes a deck once, identifies what each slide is teaching, and builds an evidence-linked plan before asking the configured model to write. On the same 12-slide synthetic deck with `gpt-5.6-luna`, 11 of 12 scripts passed both source and delivery checks on the first revised run, compared with 6 of 12 at baseline. A confirmation run reached 12 of 12 through both checks. Desk review caught an implied sequence in one confirmation script. The final safeguard rejects that wording, and the reference slide passed a separate retry after the fix. There was no listener assessment.

## What caused readback

The previous pipeline extracted shapes, grouped associated material, classified instructional evidence, and asked the writer to follow a broad teaching strategy. The plan commonly told the writer to explain each table row in relation to its columns. It could not identify which rows actually shared a control or which differences were worth explaining. A word-count heuristic could impose a 130-word floor on dense material, encouraging restatements. The deck outline mostly supplied neighboring titles. Native charts generally entered as visuals requiring a description, and a writer-returned plan could replace the previously derived plan in the reported result. The existing independent source and delivery reviews caught examples of added chronology, repeated summaries, and missing comparisons, but the writer still had to discover those relationships during generation.

In the live baseline, the intake narration repeated all three steps at the end. The inspection narration already combined the shared wheel check, but finished with a generic recap about how table rows work. The budget narration gave both values and left the ordering comparison implicit. The chart had no supported narration.

## Updated pipeline

1. **Extract and index.** Read native text and shape hierarchy, lists, grouped and column layouts, tables, notes, references, accessible descriptions, supported charts, and attached connectors. Build an immutable deck index with explicit audience and objective when declared, topic, structure, section membership, slide roles, references, repeated concepts, and Phase 2 terminology. Keep reading order and semantic relationship evidence distinct. Geometry helps group and order content for reading. Sequence and cause require explicit source evidence.
2. **Represent claims and priorities.** Split compound evidence where applicable into typed claims with original evidence IDs and spans. Preserve actors, actions, objects and recipients, timing, dependencies, conditions, exclusions, values and units. Record a disposition for instructional requirements, protected technical details, core and supporting content, verified repetition, visual references, metadata, and unresolved items. One passage can satisfy equivalent claims while distinct obligations retain their own evidence associations. Instructional document references and standalone audio controls remain mandatory.
3. **Plan and write.** Select a primary focus and build ordered points around actual relationships. The local planner handles clear slides, including shared and distinct table requirements, explicit process steps, conditional controls, definitions, responsibilities, and data comparisons. Dense or unresolved mixed slides can trigger one consented, structured request to choose an existing opening group. The selection must match the existing IDs in order. An invalid or unavailable proposal returns to the local plan. It cannot introduce facts or change required coverage, relationships, or dispositions. The writer receives the canonical plan, current slide evidence, compact relevant continuity and terminology, and the requested level of explanation.
4. **Verify and prepare speech.** The existing independent source review checks the writer's passages against mandatory evidence. Local checks also validate subject, period, series, values, and direction for applicable table and chart assertions. Values or periods in the wrong place fail even if a reviewer cites their evidence IDs. The delivery review checks whether the script actually explains the relationship without repeating itself. Preserve bounded repair, signed reviews, approved-source linkage, Phase 2 spoken-form verification, and explicit whole-deck audio confirmation.

Brief, standard presenter, and detailed trainer styles still control the depth of explanation. The plan uses the number of distinct teaching points, relationships, and protected details for pacing guidance. It has no mandatory minimum word count. Display and prepared spoken lengths are measured separately, and the Phase 2 prepared form determines the estimated duration. Draft length guidance does not remove required content.

### Continuity and visual evidence

Single-slide, targeted retry, and whole-deck generation construct the same context from the original deck. The index tracks recurring topic terms in headings and slide text. Requests carry relevant neighboring topics, current terminology and a limited set of terms already introduced. Earlier generated scripts never become source evidence. The writer can refer to a concept introduced earlier, while a repeated mandatory warning remains covered.

The native chart reader uses the PowerPoint package's cached data, series, categories, titles, axes, legend and formatting where available. It supports the tested column, bar, line, pie, and doughnut forms with exact decimals, negative values and missing points. The planner can describe a supported comparison, including adjacent increases and decreases within one comparable series. It does not derive percentage change or percentage-point differences from raw values. An explicitly directed connector carries its endpoints and available decision label. Unsupported charts, disconnected objects and inaccessible visuals retain their evidence status. Accessible descriptions remain available as the supported fallback. No image-only slides or company files were sent to external visual services. A local OCR executable was unavailable on `PATH` during the review, and this phase adds no pixel-based semantic inference.

### Actual teaching plans

| Synthetic slide | Teaching points and evidence |
| --- | --- |
| 5. Inspection activities | Hand cart and platform trolley share **Inspect wheels before use**, evidence `slide-005:item-01` and `slide-005:item-02`. Verify bench scale calibration each Monday and reconcile the storage bin count at shift end as separate subject-specific actions, evidence `slide-005:item-03` and `slide-005:item-04`. |
| 6. Temperature controls | Teach the 2–8 °C storage range for sealed specimens. Treat a rise above 8 °C as a separate trigger and preserve both responses, holding the specimens and informing the supervisor. Evidence `slide-006:item-01` and `slide-006:item-02`. |
| 11. Completion rate | Explain the rise from 84% in Q1 to 91% in Q2 and the fall to 88% in Q3. The point links all three native chart observations, `slide-011:item-01` through `slide-011:item-03`. Each period stays associated with its original value. |

## Live narration and source accuracy

All 12 before-and-after scripts and each targeted rerun appear in the [live comparison](../output/presenter-v2/phase3/BEFORE_AFTER_NARRATION.md). Baseline excerpts from held drafts remain labeled. The [comparison JSON](../output/presenter-v2/phase3/BEFORE_AFTER_NARRATION.json) records the application results and a separate assistant desk review using all ten criteria. The [coverage ledger](../output/presenter-v2/phase3/CLAIM_COVERAGE.json) includes the mandatory IDs and reviewed passages that were emitted by the pipeline.

| Slide | Baseline excerpt | Revised excerpt |
| --- | --- | --- |
| 2. Applicability | “It does not cover device returns; device returns are excluded.” Held. | “It excludes device returns. For urgent access requests, send them to the duty coordinator.” Verified. |
| 3. Queue ownership | “The coordinator owns assignment of incoming requests. After assignment, the reviewer confirms the category.” Held. | “The coordinator assigns incoming requests. Before the coordinator closes a request, the reviewer confirms its category.” Verified. |
| 4. Request intake | “Keep these actions in this sequence: confirm the name, record the category, and send the intake record within the stated time limit.” Held. | “Then send the intake record to the queue owner. That handoff must happen within 30 minutes.” Verified, with the preceding steps covered once. |
| 5. Inspection activities | “These rows therefore connect each item to one specific inspection activity and to the condition that determines when it must occur.” Held. | “The Hand cart and Platform trolley use the same control: inspect the wheels before use.” Verified, with scale and bin controls stated separately. |
| 10. Budget comparison | “The spring advertising budget was 4,100 dollars. The summer advertising budget was 5,200 dollars.” Held. | “The summer advertising budget was 5,200 dollars, so the summer budget was higher than the spring budget.” Verified, with the spring value stated in the preceding sentence. |
| 11. Completion rate | No script. | “The completion rate rose from 84% in Q1 to 91% in Q2. It then fell from 91% in Q2 to 88% in Q3.” Verified on the final targeted retry. |

Nine baseline slides passed source review, two failed it, and the chart had no reviewable text. All 12 slides passed source review on the first Phase 3 run, with one chart draft held by the delivery review because it ended with commentary about naming periods. A second chart attempt encountered an overly strict local boundary check when consecutive chart observations crossed sentences. The fix permits a preceding verified observation to anchor the next sentence and still rejects swapped values, wrong trends and omitted periods. A targeted retry passed after the fix. Both failed chart drafts remain in the evidence. The table also passed a separate regeneration with more natural plural phrasing.

The confirmation run's reference script used “Then use the Queue Register,” which can imply that one record follows the other. Both automated checks initially passed it. The final safeguard checks sequencing cues between named record instructions against source evidence and allows explicitly numbered or linked instructions. The targeted reference run rejected its first draft for turning a record description into a new instruction, then passed “When reviewing an access request, use the Access Checklist. The Queue Register records who owns each open request.” Replaying the retained review passages through the final source check passed all 12 scripts when using the corrected reference and rejected the earlier reference wording.

“Three ordered actions” is a formal opening for the intake script, and “review is still waiting” is awkward in the first revised status-definition script. The confirmation run simplified the definition, but its budget comparison again left the listener to infer which value was higher. The first revised budget script states the comparison directly. Corresponding estimated durations varied across attempts, including 36 seconds at baseline and 15–17 seconds in revised scripts for the inspection table. Script length alone does not measure teaching effectiveness.

## Generic, holdout and company validation

- All 20 generic synthetic slide types and all four unfamiliar telescope and lens-lending holdout slides produced traceable deterministic plans. The [generic benchmark](../output/presenter-v2/phase3/GENERIC_PRESENTATION_BENCHMARK.json) and [holdout](../output/presenter-v2/phase3/HOLDOUT_EVALUATION.json) report the content types, purposes, claim counts and verified structural relationships. These runs use offline plans and do not score model writing.
- The Phase 3 validator run includes 16 mutation and rejection cases. It covers removed requirements, shifted responsibilities, omitted exceptions, mutated thresholds and recipients, invented chronology and causation, changed exclusions, different table conditions, swapped subject or period assignments, false chart trends, omitted periods, and attempted instruction from metadata. [Mutation results](../output/presenter-v2/phase3/NEGATIVE_MUTATION_RESULTS.json) distinguish these cases and the positive controls.
- Engineering and Warehouse decks ran offline only. Engineering extracted 27 slides, with 25 ready and two held for undescribed visuals. Warehouse extracted 28 slides, with 26 ready and two held for the same reason. Their summary contains counts and issue codes. [Offline evidence](../output/presenter-v2/phase3/SLIDE_UNDERSTANDING.json)

## Model usage and performance

| Live run | Verified | Writer calls | Source review | Delivery review | Planner calls | Provider tokens | Approximate elapsed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Phase 2 baseline | 6/12 | 18 | 18 | 11 | 0 | 89,984 | 158.1 s |
| Phase 3 first full run | 11/12 | 16 | 16 | 14 | 0 | 84,525 | 137.9 s |
| Table and chart follow-up | 1/2 | 3 | 3 | 1 | 0 | 17,553 | 27.8 s |
| Final chart retry | 1/1 | 1 | 1 | 1 | 0 | 5,875 | 9.6 s |
| Phase 3 full confirmation | 12/12 through application gates | 12 | 12 | 12 | 0 | 63,132 | 100.4 s |
| Final reference retry | 1/1 | 2 | 2 | 1 | 0 | 9,458 | 18.9 s |

The first revised run used 6.1% fewer provider-reported tokens and was approximately 12.7% faster by output-file timestamps. The confirmation used 29.8% fewer tokens and was approximately 36.5% faster than baseline. Dollar cost was unavailable, and the follow-ups consumed additional tokens. The same configured model, source, style and consent setting were used. Four slides needed a revised draft in the first Phase 3 run versus seven at baseline. The pilot used the local planner throughout. Dedicated tests exercised model-assisted focus selection and rejection.

| Mocked slides | Parse | Deck index | Teaching plans | Wall time | Approximate mock tokens |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 89.6 ms | 1.3 ms | 3.2 ms | 494 ms | 39,362 |
| 30 | 451.2 ms | 1.2 ms | 5.3 ms | 818 ms | 118,102 |
| 100 | 801.0 ms | 45.2 ms | 69.9 ms | 1,560 ms | 393,693 |
| 160 | 1,169.9 ms | 6.1 ms | 29.8 ms | 2,027 ms | 629,973 |

Every mocked slide used one local plan, one writer call, one source review and one delivery review. A separate 160-slide run peaked at around 9.7 MiB of traced Python allocations. These single-run timings are sensitive to concurrent local work. Mock token estimates count characters divided by four and exclude provider overhead. [Performance data and measurement details](../output/presenter-v2/phase3/TOKEN_AND_PERFORMANCE_REPORT.json)

## Compatibility and code footprint

- `presentation_context.py` and `visual_evidence.py` add the immutable context and native Open XML chart and connector evidence.
- `contracts.py` and `presenter_planning.py` add the slide purposes, semantic claims, dispositions, relationships, and verified teaching points.
- `presentation.py` and `presenter.py` integrate these plans through whole-deck, single-slide, and retry paths and extend the independent reviewer checks. `api.py` exposes planning and inference metrics. `frontend/src/voice.jsx` shows a small subset of the diagnostics and labels structured charts and diagrams.
- `tests/test_semantic_teaching_plan_phase3.py` and `tests/test_generic_presenter_narration_phase3.py` cover the new behavior. Older assertions in the presenter planning and deck narration suites were updated for the changed chart and planning behavior.

The full release backend suite passed all 843 tests. The focused 261-test backend run includes Phase 1 streams, partial downloads, retries, regeneration, explicit source readback and approved source linkage. It also covers Phase 2 pronunciation, speech verification, consent, signed receipts and audio confirmation. [Full backend results](../output/presenter-v2/phase3/BACKEND_RELEASE_TEST_RESULTS.txt) · [Focused backend results](../output/presenter-v2/phase3/REGRESSION_TEST_RESULTS.txt)

The frontend build and `git diff --check` passed. All eight broader workbench browser tests passed. Two concurrent voice verification runs hit audio-completion assertion timeouts. The final browser rerun passed all 12 cases on their first attempt with the same assertions. [Voice browser results](../output/presenter-v2/phase3/VOICE_RELEASE_TEST_RESULTS.txt) · [Workbench browser results](../output/presenter-v2/phase3/WORKBENCH_BROWSER_TEST_RESULTS.txt)

Real local Kokoro and Piper each received the same prepared text recorded in the manifest and returned non-silent WAV audio. The synthetic clips ran 30.73 and 33.18 seconds respectively. The audio check verifies provider handoff and WAV output. [Audio compatibility evidence](../output/presenter-v2/phase3/AUDIO_COMPATIBILITY.json)

## Acceptance and Phase 4

The implementation and representative evaluation support advancing to Phase 4. The chart retry confirms that a targeted regeneration can recover a held slide while preserving the verified content on other slides. Results are limited to the tested layouts, content types and live synthetic pilot. Complex or ambiguous charts, image-only slides and diagrams without explicit supported connections may still need a description. Manually written alternatives, candidate ranking and higher-order repair remain Phase 4 work. Human preference, listening quality across domains, and classroom outcomes remain unmeasured.
