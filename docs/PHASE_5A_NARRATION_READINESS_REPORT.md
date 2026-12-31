# Phase 5A PowerPoint narration readiness

Phase 5A strengthens the source gate for explicit actor and state changes, improves the writer’s guidance for spoken delivery, and pauses a deck request when the configured provider remains unavailable. An accepted slide still requires source review, delivery review, and speech preparation before it can receive a signed receipt.

## Phase 4 audit and current baseline

The Phase 4 pilot capture and holdout capture match their original source hashes, slide IDs, and titles. The pilot hash begins `02a89fd16fe9` and the holdout hash begins `7620953a6c20`. Receiver limits is holdout slide 4. It verified on the first candidate in `RELEASE_HOLDOUT_GUARD`, with the transfer timing applied to recording the identifier. Membership revenue comparison is holdout slide 6. Its first candidate paired the values correctly but used “early season” and “late season” where the source used hyphens. The local association check held the draft, and the hyphenated repair passed. Phase 5A accepts the two spellings while still checking each value against its period. The Phase 4 report attributed the transfer issue to the wrong slide.

The Phase 3 baseline metadata records head `61818bb4ea330b4f6e8751eac068184019411596` and dirty diff `e3967e6d47a5648a71d43b384506005159f4b5fa26a18726ea9de02058f2714d`. The later Phase 4 release metadata records the same head and diff `465151863265295a43318626f95d0662f7920af5f87fd4871f3cd7a9057d80c0`. Neither historical Phase 4 live capture embeds a run-specific working tree fingerprint. Their exact source revisions remain unresolved. Published rows and historical files were preserved. [Phase 4 audit](../output/presenter-v2/phase5a/phase4-audit.json)

Before the changes, the checkout matched the later Phase 4 source fingerprint. A replay supplied the actual selected scripts and stored source citations to the local pipeline and reproduced the false Ready status for pilot slide 9. A separate fresh attempt with the same baseline code reached no reviews because the provider could not be reached from that session. The baseline pilot dispatched 12 writer calls and 36 HTTP attempts. The separately started holdout dispatched 8 writer calls and 24 HTTP attempts. The manifests record the code at process start. [Run manifests](../output/presenter-v2/phase5a/run-manifest.json)

## Meaning and delivery

Pilot slide 9 defines Pending review as a request that has been assigned and is waiting for a reviewer. The Phase 4 plan retained the whole source clause. Its first draft said the same thing and passed source review, but the delivery copy check held it. The model’s second draft stated that a reviewer was waiting to review it. The stored review cited that sentence as proof, and the final local gate accepted it. The attempt record retains the checked excerpts and structured result. It contains no raw provider response.

The local check now compares explicit waiting and completion events in claim spans with cited candidate passages. It detects a reversal of the waiting subject and checks completed actions against known actors, objects, and prospective obligations. It recognizes bounded passive equivalents and a single clear antecedent for shared subjects or pronouns. Existing obligation, condition, and chronology checks remain in force. The chronology checker now recognizes additional explicit action pairs, including closing after a check, and accepts the equivalent wording in the regression suite. Independent source review remains necessary for open-ended paraphrases and ambiguously linked clauses.

The first writer request keeps actors and conditions attached to their source actions and encourages one spoken statement per relationship. Concise definitions can retain sound source wording. The quality check still evaluates listening effort and allows minor stylistic preferences without triggering a rewrite. The native table extractor recognizes a clear leading condition header with a response column, which keeps the condition and every row response together. Tests include the same condition in paragraph, text panel, and table layouts, plus a chart explanation that says its turning point once. [Actor, chronology, layout, and outage checks](../output/presenter-v2/phase5a/actor-layout-release.xml)

The application still uses one writer call, one source review, and one delivery review on a clean slide that uses the local teaching plan. It uses no ranking call. The writer and reviewers retain the evidence, scoped claims, canonical teaching points, and relevant structured relationships. The writer and delivery payloads omit a duplicate copy of already represented prose segments. Provider-reported input and output tokens are recorded by stage when available. [Costs, timing, and errors](../output/presenter-v2/phase5a/cost-timing-and-errors.json)

## Provider recovery

The earlier outage ran through the same iterator as the browser stream. It retried each slide at the SDK level and continued to the next slide after the retries ran out. Phase 5A stops after two consecutive exhausted service failures. The counter resets when a subsequent model attempt succeeds or produces a slide-specific outcome. Exhausted rate limits and provider configuration errors pause immediately. Request-specific rejections and the local slide time budget leave other slides eligible to proceed. Earlier results stay visible, and slides the request never reached stay pending. A targeted retry starts a new request. Simulated outage evidence records two attempted slides followed by ten pending slides on the pilot, and two attempted followed by six pending on the holdout.

## Local company decks and audio

| Deck | Slides | Local preview result |
| --- | ---: | --- |
| Engineering workbench, SHA-256 `af5e3e457c23e45b386b2218d24e2a97acee879a7810be58a9ce3d7510d1f27d` | 27 | 25 locally readable, slides 25 and 26 held for visuals |
| Warehouse workbench, SHA-256 `51ed954207a7784f5412b8620f53781a0dfd724a4ac8cb0a9431549c8faeafe7` | 28 | 26 locally readable, slides 27 and 28 held for visuals |
| Supplied Engineering, SHA-256 `0937987aa4aab652ce7e3f12166bc2401b2107830ccf4886243715e2ae6d1c95` | 11 | 2 locally readable, slide 7 blank, slides 1–6 and 10–11 held for visuals |

All three files went through the actual local upload endpoint and deterministic planning. Each previously held workbench slide has one unresolved picture alongside native text. The visual inventory records picture hashes, dimensions, anchors, explicit decorative flags, accessible descriptions, and native chart metadata. The local checker withheld these slides because the pictures lack sufficient supported instructional descriptions. The company files stayed local. Their AI narration quality and complete-deck readiness are unverified. [Local upload findings](../output/presenter-v2/phase5a/company-local-upload.json)

Actual local Kokoro and Piper generated audio from the same selected text after simulated narration repair. Both received the verified pronunciation of `ALG` and `3 PM`. A repeated synthesis used the cache. Regeneration called the provider again with identical speech text. A changed time and missing deck confirmation were rejected. These checks verify audio generation and script handoff. No human listener assessment was conducted. [Audio evidence](../output/presenter-v2/phase5a/audio/validation.json)

## Frozen run results and recommendation

All three fresh runs used head `61818bb4ea330b4f6e8751eac068184019411596`, dirty diff `db6836e77ac75207585b47bd78b0e6e8381bdee4795956bbee87ae6e04a6503c`, and identical source-code hashes, model settings, and presenter style. The manifest includes hashes for untracked source files. The existing 8-slide holdout is regression material. The 8-slide theatre deck is a new synthetic evaluation deck with table and prose conditions, limits, roles, timing, and an accessible image. Its source hash is `322bb1f18fc2084f567416fd5e56f41217e86a9b59ba0aaae52b321be4f65507`. [Frozen manifests](../output/presenter-v2/phase5a/run-manifest.json)

| Fresh live deck | First draft | After repair | Held | Calls and HTTP attempts | Reported tokens | Elapsed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Pilot | 12 | 0 | 0 | 36 | 83,372 | 102.1 s |
| Holdout regression | 7 | 0 | 1 | 25 | 64,594 | 93.3 s |
| Dense evaluation | 6 | 1 | 1 | 27 | 72,675 | 94.3 s |

The pilot finished without edits. It corrected the waiting state, stated the queue dependency once, and kept the chart’s turning point without restating its value. Its inspection opening still announces a timing distinction before giving the actual checks. The dense deck’s exception table preserved both responses in each row. Its limits slide was held because the model changed an unspecified trigger to “either limit” and the repair did not resolve the source check. The holdout’s enrollment diagram was held after an incorrect action object and an invented instruction to check the connector path.

Both targeted retries still needed attention. The holdout diagram used five calls, 17,832 reported tokens and 35.0 seconds. Its delivery reviewer wanted the relationship between the shared origin and each branch stated more clearly. The dense limits slide used three calls, 10,566 reported tokens and 15.7 seconds, and remained held on source accuracy. The table records the original full runs.

The older published Phase 4 pilot used 43 calls and 102,538 reported tokens over 149.9 seconds. Its published holdout used 26 calls and 62,877 tokens over 84.0 seconds and verified all eight slides. Phase 5A improved the pilot result and the holdout lost a verified slide in the fresh run. Variability in model output and the historical build uncertainty limit direct attribution. In matched replays of 19 unaffected drafts, both versions used the same three calls per slide. The combined prompt, schema, and payload character count rose from 496,404 to 513,990. The stronger source and delivery guidance outweighed removal of duplicate prose. A schema still accompanies every request. The evidence does not establish a general token or latency reduction.

The offline synthetic runs extracted and planned all 28 slides with zero model calls. The frozen replay applied the recorded Phase 4 wording and citations with simulated responses. It held the known corrupt pilot status script and verified the other 19 regression slides. Negative tests held the actor, waiting, approval, obligation, and order mutations with no Ready status or receipt, even when the simulated reviewer approved them. Positive tests accepted active and passive equivalents, pronouns, valid reorderings, and clear source definitions. [Paired scripts](../output/presenter-v2/phase5a/side-by-side.md) · [Candidate and claim coverage](../output/presenter-v2/phase5a/matched-scripts-and-coverage.json) · [Blinded review](../output/presenter-v2/phase5a/blinded.md) · [Separate blinding key](../output/presenter-v2/phase5a/blinded-key.json)

The wording assessments are engineering judgments against the synthetic source. A few scripts still use topic announcements, and the holdout diagram can draw out mechanical connector phrasing. The audio samples establish correct speech handoff. Listener intelligibility, company deck AI quality, and SME approval remain unverified.

## Verification transcripts

The frozen build passed all 895 backend tests, including 313 in the focused narration run. The production frontend build, 12 voice browser tests, 8 workbench browser tests, and `git diff --check` passed. The first browser launch was blocked by process spawning restrictions. The first workbench run with browser access passed seven tests and hit the suite timeout during the pinned-prior refinement request. The frozen rerun allowed a 240-second overall test timeout and passed all eight tests. [Full backend](../output/presenter-v2/phase5a/backend-frozen.txt) · [Focused tests](../output/presenter-v2/phase5a/focused-frozen.txt) · [Voice browser](../output/presenter-v2/phase5a/browser-voice-frozen.txt) · [Workbench browser](../output/presenter-v2/phase5a/browser-workbench-frozen.txt) · [Earlier timeout trace](../output/presenter-v2/phase5a/workbench-refinement-timeout-trace.zip)

Earlier focused runs captured the actor, table-layout, and delivery-payload regressions before their fixes. Two superseded full-suite attempts were stopped after the frozen suite started, and their partial transcripts are retained. The synthetic live output folders retain failed provider calls, source holds, and earlier build runs.

## Reproduce

Run from the repository root with the project virtual environment. The live harness uses the configured provider and its fixed synthetic fixture list. Use a fresh output directory name for each new capture.

```powershell
.\.venv\Scripts\python.exe -m tests.benchmarks.narration_readiness_evidence audit
.\.venv\Scripts\python.exe -m tests.benchmarks.narration_readiness_evidence local
.\.venv\Scripts\python.exe -m tests.benchmarks.narration_readiness repeat offline pilot holdout dense
.\.venv\Scripts\python.exe -m tests.benchmarks.narration_readiness repeat-live live pilot holdout dense
.\.venv\Scripts\python.exe -m tests.benchmarks.narration_readiness_audio
.\.venv\Scripts\python.exe -m tests.benchmarks.narration_readiness_evidence report
.\.venv\Scripts\python.exe -m pytest -q
npm --prefix frontend run build
npm --prefix frontend test -- voice.spec.js
npm --prefix frontend test -- workbench.spec.js
git diff --check
```

## Recommendation

Defer Phase 5B performance optimization until the diagram reliably expresses both branches as spoken actions, the dense limit trigger stays faithful, and the relevant company visuals have supported descriptions or a review decision. The frozen pilot completed without edits. The holdout and dense deck each still have a held slide after targeted retry.
