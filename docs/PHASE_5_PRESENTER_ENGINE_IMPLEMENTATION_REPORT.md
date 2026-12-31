# Phase 5 PowerPoint presenter implementation and validation

## Architecture

```mermaid
flowchart TD
    A[PPTX upload] --> B[Extract native text, notes, tables and visual descriptions]
    P[Optional approved Intermediate JSON package] --> B
    B --> C[Classify facts and interpret slide structure]
    C --> D[Build teaching groups, pacing and neighboring topic context]
    D --> E[Luna writes a teaching plan and spoken script]
    E --> F[Check source accuracy and bind required facts to script passages]
    F -->|Pass| G[Check presenter delivery separately]
    G -->|Pass| H[Issue receipt for the exact reviewed wording]
    F -->|Fail| R[Return evidence-based feedback]
    G -->|Fail| R
    R -->|Attempts remain| E
    R -->|Attempts exhausted| S[Show local fallback without an AI receipt]
    C --> T[Explicit source-readback mode]
    H --> U[Confirm internal review]
    T --> U
    U --> V[Validate script, source and mode before synthesis]
    V --> W[Kokoro or Piper]
    W --> X[WAV, MP3, timing manifest and download bundle]
```

The PowerPoint path operates on deck evidence. An approved Intermediate JSON attachment links requirements by the source digest, requirement ID and citation. PDF interpretation remains in ingestion. A PPTX-grounded script can be reviewed for internal audio, while source-based accuracy and release approval retain their separate meanings.

## Implemented changes across the five phases

| File | Functions and contracts | Behavior |
| --- | --- | --- |
| `src/voice_generator/src/core/config.py`, `src/voice_generator/src/voice_engine/narrator.py` | `Settings.narration_model`, `request_narration_json()` | Voice generation resolves the OpenAI model override and requests the separate structured responses. |
| `src/voice_generator/src/voice_engine/presentation.py` | `read_presentation()`, `_table_rows()`, `classify_presenter_sources()`, `attach_approved_sop()` | Preserve shape geometry, native row/cell associations, original evidence and matching approved source citations. |
| `src/voice_generator/src/voice_engine/slide_understanding.py` | `understand_slide()` | Relates headings, rows, repeated displays, steps, prose and unresolved visuals to their evidence IDs. |
| `src/voice_generator/src/voice_engine/presenter_planning.py` | `build_presenter_writing_plan()`, `relevant_neighbor()` | Builds an ordered teaching brief and estimates pacing from the concepts and critical controls. |
| `src/voice_generator/src/voice_engine/presentation.py` | `PresenterScriptGenerator.write()`, `_reviewed_instructor_script()`, `_check_source_accuracy()`, `_check_spoken_quality()`, `iter_presentation_preview()` | Drafts and checks the script, targets retries, exposes origins and rejected drafts, and issues a receipt after both gates pass. |
| `src/voice_generator/src/voice_engine/presenter.py` | `measurements()`, `fact_changes()`, `verify_fact_coverage()`, `SemanticReview`, `PresenterQualityReview` | Checks protected meaning and exact spoken coverage, with separate structured results for source accuracy and delivery. |
| `src/voice_generator/src/voice_engine/contracts.py` | `PresenterWritingPlan`, `PresenterNarrationPlan.presenter_verified` | Carries evidence, attempts and separate accuracy and delivery statuses into the review and audio manifests. |
| `src/voice_generator/src/voice_engine/presentation.py`, `blueprint_presenter.py`, `service.py` in the voice engine | `prepare_presentation_audio()`, `build_blueprint_presenter()`, `regenerate_job_segment()` | Require the appropriate receipt and exact text for presenter speech. Revalidate changes through the review path and keep explicit readback available. |
| `frontend/src/voice.jsx`, `src/voice_generator/presenter_workbench.py`, `src/voice_generator/voice_workbench.py` | `PowerPointSlideReview()`, `canApproveSlide()`, `eligible_in_current_mode()`, blueprint review controls | Display separate accuracy and delivery outcomes and gate download, approval and speech with the current script and profile. |
| `tests/test_powerpoint_voice.py`, `tests/test_presenter_training.py`, `tests/test_powerpoint_content_understanding.py`, `tests/test_presenter_narration_phase3.py`, `tests/test_presenter_validation_phase4.py`, `frontend/tests/` | Regression and browser fixtures | Verify origin and fallback, structural interpretation, preservation of controls, valid rewrites and approval consistency. |
| `tests/benchmarks/presenter_phase5.py` | `create_fixtures()`, `run_benchmark()`, `run_audio()`, `verify_audio()`, `audit_approved_source()` | Creates unseen decks, compares the two revisions with real usage capture, verifies production audio routes and ties a sampled controlled deck back to its source. |

Phase 5 adds the benchmark and this report. The earlier findings are documented in [Phase 1 diagnostics](PHASE_1_NARRATION_VERIFICATION_REPORT.md), [Phase 2 content understanding](PHASE_2_POWERPOINT_CONTENT_UNDERSTANDING_REPORT.md), [Phase 3 presenter writing](PHASE_3_PRESENTER_NARRATION_VERIFICATION_REPORT.md), and [Phase 4 independent review](PHASE_4_PRESENTER_VALIDATION_REPORT.md).

## Benchmark protocol

The committed `d565039` voice code was exported to a separate folder. The baseline and current runs used identical PPTX files, the standard presenter profile, the selected-slide workflow and the same configured Luna model. The baseline's `LLM_MODEL` was set to the same model for this run because that revision predates the override. The comparison uses one live pass per revision. It measures actual provider results and includes stochastic differences between attempts.

The synthetic decks are a calibration SOP, studio safety, new-colleague onboarding, business and financial KPIs, definitions and references, and visual evidence. They vary in slide count, aspect ratio, notes, table density, merged cells and multi-column layout. A visual-only slide without a description and a blank slide are reported separately when they supply no instructional evidence. The regulated-source audit uses an existing workspace package and PDF locally, outside the live requests.

## Live benchmark results

The entries below show AI written / fallback / no content, followed by verified / required fact IDs and the duration estimate for all displayed scripts. Fallback contributes words and estimated duration for its local readback. It contributes zero independently verified facts.

| Deck | Slides | Before status | Current status | Before facts → current facts | Words before → current | Seconds before → current |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Calibration SOP | 4 | 4 / 0 / 0 | 4 / 0 / 0 | 11/11 → 11/11 | 175 → 172 | 82 → 81 |
| Studio safety | 3 | 3 / 0 / 0 | 3 / 0 / 0 | 6/6 → 6/6 | 103 → 95 | 49 → 46 |
| Onboarding | 3 | 2 / 1 / 0 | 3 / 0 / 0 | 5/7 → 7/7 | 91 → 80 | 43 → 38 |
| Business KPIs and columns | 4 | 2 / 2 / 0 | 2 / 2 / 0 | 5/16 → 5/16 | 138 → 122 | 67 → 60 |
| Definitions and reference | 3 | 3 / 0 / 0 | 2 / 1 / 0 | 8/8 → 6/9 | 122 → 110 | 57 → 52 |
| Visual evidence | 4 | 2 / 0 / 2 | 2 / 0 / 2 | 2/2 → 2/2 | 21 → 19 | 11 → 10 |
| **Total** | **21** | **16 / 3 / 2** | **16 / 3 / 2** | **37/50 → 37/51** | **650 → 598** | **309 → 287** |

Both revisions wrote 84.2% of the 19 slides with supported content and used fallback for 15.8%. The current quality gate passed all 16 written slides. The baseline combines delivery and source review and exposes no standalone quality verdict. Each written slide in both revisions had complete evidence-ID coverage as judged by its own verifier. The current extraction includes an additional reference label as a fact, accounting for the different full-deck denominators. Written scripts totaled 535 words and 253 estimated seconds before, and 480 words and 230 seconds in the current run. The revisions wrote different slides, so these totals include that mix change.

The current run recorded 9 independent source rejections, 7 delivery rejections, and 1 local value rejection across draft attempts. Of its 19 separate model delivery requests, 16 passed and 3 returned findings. Four additional delivery failures came from local checks before the model delivery call. The baseline retained only each exhausted slide's final reason. Those were two delivery failures and one source rejection. There were no provider errors in the two completed comparisons.

## Script review

| Slide | Before excerpt | Current excerpt | Review finding |
| --- | --- | --- | --- |
| Calibration specifications | “If it is above the limit, notify the metrology lead.” | “If the reading is above that limit, notify the metrology lead.” | The current script kept all three component-bound-response pairings and made the triggering subject explicit. It still presented one component at a time. |
| Obstructed visitor route | “Keep the route closed until the floor marshal confirms it is clear. Do not reopen the route before that confirmation.” | “Do not reopen the route until the floor marshal confirms it is clear.” | The second script removed the duplicate prohibition while retaining the condition and recipient. |
| Onboarding roles | “Each person handles the task assigned to their role.” | “The office coordinator issues temporary access badges. The team manager schedules the welcome meeting.” | The current version retained the three role assignments and omitted the redundant closing sentence. |
| Quarterly performance | “Metric is Renewal revenue. Quarter one is $36,400. Quarter two is $41,700.” | “For renewal revenue, quarter one is $36,400. Quarter two is $41,700.” | Both excerpts are labeled fallback. The current fallback connects the metric to its values, though it still reads as a list. |
| Parcel categories | “Class Jade parcels require the Exception log; no shipment group is specified.” | “Local service includes Class Amber, which uses the Daily route sheet, and Class Jade, which requires the Exception log.” | The baseline incorrectly described the merged group as absent. The current version preserved the native row association. |
| Marked studio entry | “Identify the visitor entrance by locating the blue placard.” | “The blue placard marks the visitor entrance.” | The current script delivered the alt text as an observation. The baseline introduced an instruction that the source did not state. |

Manual comparison of the returned text and deck evidence found two clear unsupported statements in baseline accepted scripts, on parcel categories and the studio entry. The corresponding current scripts preserve the source relationships. Both revisions had zero literal repeated sentences. Visual inspection found redundant restatements in the baseline route and onboarding roles and one spoken 91% value in the current summary despite the repeated display. The readable instruction on the mixed-visual slide was narrated and the undescribed image stayed flagged. The source-only photo and genuinely blank slide produced no speech or model calls.

This review is an inspection by the coding agent of the exact scripts and evidence. A separate human or SME judgment of delivery and release is still pending.

## Remaining issues and reproducible cases

| Case | Reproduction and observed result | Responsible code and follow-up |
| --- | --- | --- |
| KPI change spoken as a range | Open `04-business-kpis.pptx`, slide 2. The draft “On-time completion rose from 84% to 91%” was rejected as an introduced measurement. Another draft with “quarter one to 91%” produced an unexpected numeric `1`. A more literal draft failed delivery review. All three attempts ended in fallback. | `presenter.py` `_RANGE` and `_WORD_RANGE_START`, plus `presentation.py` `_check_source_accuracy()`. Preserve comparative time-series pairs separately from operating intervals and recognize period labels without relaxing quantity, unit or bound validation. |
| Reordered exclusion phrasing | Open `04-business-kpis.pptx`, slide 4. “When counting resolved tickets, exclude only reopened duplicates” kept the original scope, but all three attempts failed the hard `keep exclusion` check. | `presenter.py` `_LOGIC` and `fact_changes()`. Handle an imperative exclusion and its scoped object without accepting changed exceptions or omitted items. |
| Reference label spoken as an instruction | Open `05-definitions-reference.pptx`, slide 3. The reader retains “Reference: dispatch record fields” as required text. Three drafts failed for filler, source copying or repeating the timestamp instruction. | `presentation.py` `classify_presenter_sources()` and the delivery checks. Add a narrowly tested classification for non-instructional reference labels while preserving actual reference and version-check duties. |
| Approved warehouse deck cannot attach its package | The PDF/package hash and original requirements verify, but the generated PPTX has no source hash in its XML or extracted audit references. The approved-package attachment fails closed. | The producer's note/audit rendering and `presentation.py` `attach_approved_sop()`. Carry the source digest through the trusted export, then exercise upload to synthesis with the original package. Preserve the attachment gate. |

The current feature can proceed to internal review for the tested written scripts. The KPI, column and reference fallbacks and the controlled-deck attachment gap prevent a consistent cross-deck or production-readiness sign-off.

## Runtime model and usage

Both runs requested and received `gpt-5.6-luna` from the configured OpenAI completion interface. The benchmark records usage from each SDK response without recording credentials. Reasoning tokens are already included in output tokens.

| Run | Requests (draft / accuracy / quality) | Input | Cached input | Output | Total | Estimated USD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 62 (30 / 32 / combined) | 97,735 | 40,266 | 17,887 | 115,622 | $0.03376 |
| Current | 91 (33 / 39 / 19) | 137,791 | 39,182 | 20,216 | 158,007 | $0.04476 |

The estimates use the published standard rates of $0.20 per million uncached input tokens, $0.02 per million cached input tokens, and $1.20 per million output tokens for GPT-5.6 Luna. They apply those rates to the recorded usage and are estimates of the benchmark calls. [OpenAI GPT-5.6 Luna pricing](https://developers.openai.com/api/docs/models/gpt-5.6-luna)

## Approved source audit

The existing warehouse source package records an approved, training-eligible SOP. A fresh local PDF parse and strict grounding check verified all 54 source claims. The PDF digest matched the package. The saved deck's digest matched its validation report, and its traceability report matched the source digest and marked 54 requirement traces verified. The saved deck itself retains `REVIEW REQUIRED` status.

The narration attachment rejected that deck because the source digest was absent from its PPTX content. An offline comparison matched citations for all 54 unique requirements across 30 slides. Thirty-five unique requirement statements appeared as contiguous normalized text in the local readback. The remaining 19 require semantic review, including checks for reordered wording and split clauses. These counts do not establish narration accuracy for the complete controlled SOP. No approved-source presenter receipt or source-verified synthesis was obtained for this deck.

## Audio and workflow verification

Real Kokoro synthesis completed for all six synthetic decks. Piper completed for the onboarding and visual-evidence decks. Four decks used reviewed AI scripts, while the two decks with fallback slides used explicitly selected source readback. Both fallback decks rejected an AI-mode synthesis request with HTTP 422. Each deck also rejected synthesis without review confirmation.

The eight downloaded bundles contained 32 WAV/MP3 pairs including combined tracks and slide segments. WAV headers and nonempty audio frames were checked, and `ffprobe` identified each MP3 stream with the expected sample rate. Timing entries had positive durations, ordered nonoverlapping segment windows and a final endpoint consistent with the combined duration. The tests verified that bundle and combined-audio download routes returned the expected artifacts. Kokoro used 24 kHz and Piper used 22.05 kHz in this run. These checks validate artifact structure and generation, with listening quality awaiting human review.

## Regression results

| Verification | Result |
| --- | --- |
| Required narration suites | 78 passed |
| Full repository `python -m pytest -q` | 725 passed |
| React and Streamlit presenter Playwright tests | 8 passed |
| Frontend production build | Passed |
| Standalone voice suite | 3 passed |
| `git diff --check` | Passed |

The automated suites use controlled model and audio fixtures where their tests specify them. The six-deck model comparison and the audio bundles reported above used the configured live model and installed local TTS engines. The full repository suite covers the existing PPTX, API and contract regressions. Human delivery review remains pending at the user's request.

The generated benchmark fixtures, captures and audio bundles are under `output/presenter-phase5/`. The reproducible benchmark driver is [presenter_phase5.py](../tests/benchmarks/presenter_phase5.py). The output directory is locally generated and excluded from version control.
