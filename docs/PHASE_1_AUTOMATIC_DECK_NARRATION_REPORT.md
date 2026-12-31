# Phase 1 automatic PowerPoint deck narration

## Architecture and workflow

The React workbench previously loaded a PowerPoint outline and used the single-slide endpoint to write, check, and approve each slide in sequence. The FastAPI deck stream already parsed the PowerPoint once and emitted results in order. The workbench had no way to consume it. Silent slides required manual review, the deck export needed every slide to finish, and an exception outside the presenter gates could end the batch.

1. Open Voice generation and upload a PowerPoint. The outline shows the slide count. An optional approved Intermediate JSON file can link slide evidence to an approved SOP.
2. Keep AI presenter mode and allow external processing, or select Source readback (offline). Set explanation depth and optional target duration, then click **Generate Narration**.
3. The workbench streams progress and displays slide results in presentation order. Stop generation to keep the results that have arrived. **Retry Unfinished Slides** submits only pending or unresolved slide numbers in a single request.
4. Open or filter the slide cards to read scripts. Download a complete UTF-8 export when the deck is resolved, or a clearly marked partial export containing verified scripts only. Skipped slides retain their numbers and carry zero narration duration.
5. Edit and revalidate a script, add a factual visual description, or regenerate one slide as needed. When all required scripts pass, confirm internal review once for the deck and click **Generate audio**.

| Before | Phase 1 |
| --- | --- |
| A slide picker, write action, and approval for each slide | One generation action, optional slide editing, and one deck-level confirmation for audio |
| No deck progress in the browser | Progress from actual writing and slide events, with a Stop action |
| Any unfinished slide prevented the deck download | Verified scripts can be exported together as a clearly marked partial file |
| Blank and unsupported visuals could look like silent slides | Blank slides are skipped. Unsupported visuals and failed evidence extraction remain visible for follow-up. |
| Rewrites went through the single-slide endpoint | A targeted deck retry processes unresolved slide numbers. The single-slide route still handles edits and regeneration. |

## Implementation

- The React workbench handles upload, streaming progress, ordered results, filters, diagnostics, export, and deck review. The stream reader handles UTF-8 across chunk boundaries, multiple events in a chunk, and disconnection. Request cancellation and upload replacement prevent late responses from updating another deck. [React voice workbench](../frontend/src/voice.jsx), [workbench styles](../frontend/src/styles.css)
- The API adds targeted slide numbers, stable ordering, slide-local failure results, a deck configuration error event, and aggregate metrics to the existing stream. One PowerPoint parse serves each full or targeted stream. [Voice API](../src/voice_generator/src/voice_engine/api.py)
- The presentation workflow uses native text, tables, notes, provenance, and approved SOP facts. It recognizes explicitly decorative objects, accessible visual descriptions, and existing matching captions. Missing visual evidence, slide extraction failure, and verified blank slides have distinct outcomes. [Presentation workflow](../src/voice_generator/src/voice_engine/presentation.py)
- The provider adapter exposes configuration, timeout, provider, and invalid response findings. It records token usage when the provider reports it. The SDK keeps its transport retry behavior. The presenter still uses up to two draft attempts per slide in a deck request and up to three on an individual request. The workflow preserves the strongest available draft and uses the existing accuracy and delivery gates. [Narration provider adapter](../src/voice_generator/src/voice_engine/narrator.py)
- Automated tests cover generation, recovery, and review through the mounted voice workflow. [Backend tests](../tests/test_automatic_deck_narration.py), [browser tests](../frontend/tests/voice.spec.js), [browser fixture server](../frontend/tests/test_server.py)

Model counts refer to application calls for drafting, source review, and presenter review. Draft retries count extra drafting attempts. The SDK can retry an individual transport call internally. The application logs aggregate counts and elapsed time without scripts, source content, or credentials.

Ready AI scripts require passing source and presenter checks and a signed receipt. Audio checks the exact script, deck hash, slide, applicable SOP package, visual description, style, and duration before using the existing Kokoro or Piper path. Edited wording requires fresh validation. Automatic verification and approved SOP linkage are shown separately from human authorization. The deck confirmation authorizes internal-review audio. Organizational SME and QA release requirements still apply.

## Verification

| Check | Result |
| --- | --- |
| Required backend baseline | 149 passed before the change |
| Required backend files and new Phase 1 tests | 160 passed |
| Broader pytest suite | 742 passed in the project virtual environment |
| Frontend build | Passed |
| Playwright voice workflow | 12 passed, including three local deck uploads |
| Playwright workbench regression | 8 passed |
| Diff whitespace check | Passed |

The Playwright application uses the mounted FastAPI engine, a simulated narration provider, and synthetic PCM for audio assertions. It exercises the actual upload, generation, script review, and download controls. It also uses browser stream interruption simulations and checks stale events after replacing the upload. The engineering, warehouse, and synthetic business decks were uploaded through the same browser controls in explicit offline mode.

The system Python lacked Instructor and failed the First Stage retry test during the broader run. The same test and the entire suite passed with the project virtual environment.

### Offline sample decks and scaling

| Offline input | Slides | Ready | Skipped | Needs attention |
| --- | ---: | ---: | ---: | ---: |
| Engineering training | 27 | 25 | 0 | 2 |
| Warehouse training | 28 | 26 | 0 | 2 |
| Synthetic business deck with a table, two columns, blank slide, and three visual-only slides | 7 | 3 | 1 | 3 |

Simulated AI responses exercised the real server validators. Each uninterrupted synthetic scale run parsed one PowerPoint and verified every expected slide with no repairs.

| Slides | Verified | Application model calls | Elapsed seconds |
| ---: | ---: | ---: | ---: |
| 1 | 1 | 3 | 0.018 |
| 10 | 10 | 30 | 0.190 |
| 30 | 30 | 90 | 0.267 |
| 100 | 100 | 300 | 1.182 |
| 160 | 160 | 480 | 1.286 |

The timings use an in-process provider fixture and measure local workflow overhead. Separate tests exercise correction after an invalid response, exhausted timeouts, and global authorization failure.

### Live provider and actual audio

One synthetic meeting-agenda slide was sent to the configured OpenAI narration model, `gpt-5.6-luna`. The source and presenter checks passed after one repair. The service issued a signed receipt and recorded six model calls, 9,162 provider-reported tokens, and 18.375 seconds. Its result was PowerPoint-grounded and remained subject to human review. Project presentations stayed offline.

A separate synthetic script went through the actual local Kokoro ONNX and Piper TTS synthesis paths with internal-review confirmation and explicit source readback. The downloaded Kokoro WAV was 5,461 ms and 262,188 bytes. The Piper WAV was 5,445 ms and 240,172 bytes. Browser audio tests used the test provider.

## Limitations and Phase 2 readiness

- Slides with inaccessible visual content need a factual description or an updated PowerPoint. Explicit decoration and supported native captions or alt text are detected. Geometry, size, and placement alone cannot reliably establish the purpose of a logo or illustration. Title-only slides without sufficient supported content can also require attention.
- Stop aborts the browser request and prevents subsequent slide work when the server detects disconnect. An already-running synchronous provider call can finish. Scripts and receipts are held in the current workbench session. A full reload requires a new preview.
- The workbench requires every instructional slide to be ready, and AI audio enforces this at synthesis. Existing callers of the explicit deterministic synthesis API retain the ability to submit intentional silence unless they opt into complete-deck enforcement.
- Live performance on long decks and SME/QA release review were outside this run. Context-aware pronunciation and deck-wide teaching decisions remain later-phase work.

The whole-deck workflow and its verification boundaries meet the tested Phase 1 acceptance criteria. Phase 2 can build on the existing slide evidence, validation results, and signed receipts.

## Evidence

Artifacts are under `output/presenter-v2/phase1/`. The directory contains:

- `OFFLINE_AND_MOCKED_VALIDATION.json` with offline and scale metrics.
- `SYNTHETIC_REVIEW.pptx` and `SYNTHETIC_REVIEW_COMPLETED_NARRATION_SCRIPT.txt` for the synthetic mixed deck.
- `LIVE_PROVIDER_VALIDATION.json` with the synthetic live result and verification evidence.
- `LOCAL_KOKORO_VALIDATION.json` and `SYNTHETIC_KOKORO_NARRATION.wav` for actual local synthesis.
- `LOCAL_PIPER_VALIDATION.json` and `SYNTHETIC_PIPER_NARRATION.wav` for the Piper TTS run.
- `BROWSER_TEST_RESULTS.txt`, `WORKBENCH_REGRESSION_RESULTS.txt`, and `BACKEND_FULL_TEST_RESULTS.txt` for the test transcripts.
