# Phase 2 context-aware pronunciation and speech preparation

## Baseline and root causes

Before the change, the focused Phase 1 and presenter suites passed 160 tests, and the voice browser suite passed 12. Running the original functions on 55 synthetic expressions reproduced pronunciation defects. The global acronym table treated every `PM` as preventive maintenance, including the suffix in a clock time. It could also repeat an expanded term inside parentheses or after “or.” A PowerPoint-specific number-range rewrite ran before the shared normalizer and changed an ISO date such as `2026-12-18` to `2026 to 12-18`. The shared pass recognized a small set of units and identifiers and dropped occurrence-level traceability. Regeneration ran its own normalization, including for clips whose PCM was reused.

The verified presenter wording was already used for receipt checks and display. The old speech substitutions also helped tokenize presenter coverage and readback edit checks, which tied changes in pronunciation to source validation. Audio cache entries already included the spoken text, provider, voice, and speed. They lacked the pronunciation rules version and locale.

## Updated architecture

- **Display script.** The verified presenter wording remains the text shown, edited, and exported in the workbench. The legacy plan field `full_spoken_script` continues to carry that wording, and audio manifests retain it as `script_raw` with the existing internal-review prefix on the first clip. The source and presenter gates continue to evaluate the display wording.
- **Speech preparation.** An ordered span parser prepares speech from the original text. It recognizes explicit identifier labels, dates, times, identifiers, versions, ratios, quantities, and acronyms. Replacements are rendered from original spans and are never fed through another substitution pass.
- **Terminology.** Title, native slide evidence, and linked source facts seed a deck index once per request. Visual descriptions contribute to their own slide. Plausible explicit definitions on the current slide outrank a unique deck definition. An introduction already written in the script keeps its long form and speaks the initials. Conflicting or unknown terms retain their initials. Clock suffixes and identifier components are resolved in their own spans.
- **Numbers and units.** Spoken forms preserve comparison direction and inclusivity, operand order, signs, significant decimal digits, fractional and tolerance relationships, original units, and leading identifier zeroes. Locale-free numeric dates retain written order. An administrator can explicitly set `TTS_PRONUNCIATION_LOCALE` to `en-US` or `en-GB` for numeric date order. The default has no assumed regional ordering.
- **Verification.** Before any provider call, the verifier scans the unchanged raw script under the same context and checks the ordered transformation records. Every record carries its original half-open character span, token, spoken form, category, reason, and verification status. Reconstruction checks unmodified passages as well as replacements. This catches missing, duplicated, and reordered expressions, even when the same values appear elsewhere in the script.
- **Receipts and continuity.** New presenter receipts sign the prepared slide wording, pronunciation version, and locale alongside the display script and the existing source binding. The service still reads older receipts and rechecks their exact raw wording before preparing speech. Full-deck generation, targeted retries, single slides, and edits draw from the same source context. Audio regeneration keeps the job’s segment context and reuses verified wording for an unchanged script. The cache includes exact spoken wording, pronunciation version, locale, provider, voice, and speed.
- **Workbench.** Expand **Spoken text preview** in a slide result to see its prepared narration body. The generated audio result shows the exact provider input for each clip, including the already-required spoken review notice where applicable. Slide estimates use prepared word counts at 130 words per minute. Rendered audio timings include the actual notice, speed, and inter-segment pauses.

## Representative before and after

| Display expression | Before | Phase 2 |
| --- | --- | --- |
| Meeting starts at 3 PM | Meeting starts at 3 preventive maintenance | Meeting starts at three P M |
| Preventive maintenance, or PM | Preventive maintenance, or preventive maintenance | Preventive maintenance, or P M |
| The Project Manager (PM) approved the schedule. | The Project Manager (preventive maintenance) approved the schedule. | The Project Manager (P M) approved the schedule. |
| 2026-12-18 | 2026 to 12-18 | December eighteenth, twenty twenty-six |
| 5–50 N·m | 5 to 50 Newton meters | five to fifty newton meters |
| 5 ± 0.50 kg | 5 plus or minus 0.50 kilograms | five plus or minus zero point five zero kilograms |
| $4,100 | $4,100 | four thousand one hundred dollars |
| EQ-PRD-014 | E Q, P R D, 0 1 4 | E Q, P R D, zero one four |

## Files modified

- Span parsing, speech preparation, and historical source-comparison compatibility. [speech_preparation.py](../src/voice_generator/src/voice_engine/speech_preparation.py), [pronunciation.py](../src/voice_generator/src/voice_engine/pronunciation.py)
- PowerPoint and blueprint context assembly, review checks, route wiring, and plain/structured narration. [presentation.py](../src/voice_generator/src/voice_engine/presentation.py), [blueprint_presenter.py](../src/voice_generator/src/voice_engine/blueprint_presenter.py), [api.py](../src/voice_generator/src/voice_engine/api.py), [narrator.py](../src/voice_generator/src/voice_engine/narrator.py)
- Voice contracts, locale setting, provider-input boundary, regeneration, and cache key. [contracts.py](../src/voice_generator/src/voice_engine/contracts.py), [config.py](../src/voice_generator/src/core/config.py), [service.py](../src/voice_generator/src/voice_engine/service.py), [cache.py](../src/voice_generator/src/voice_engine/cache.py)
- Workbench preview and test updates. [voice.jsx](../frontend/src/voice.jsx), [voice.spec.js](../frontend/tests/voice.spec.js), [test_context_aware_pronunciation.py](../tests/test_context_aware_pronunciation.py), [test_powerpoint_voice.py](../tests/test_powerpoint_voice.py)

## Verification and performance

| Check | Result |
| --- | --- |
| Focused backend baseline | 160 passed |
| Voice browser baseline | 12 passed |
| Phase 2 and focused Phase 1/presenter backend regressions | 228 passed |
| Full backend suite | 810 passed in the project virtual environment |
| Frontend build | Passed |
| Voice browser suite | 12 passed |
| Broader workbench browser suite | 8 passed |
| Diff whitespace | Passed |

The evidence records 55 before-and-after expressions, seven contextual cases, and 14 rejected mutations. In a local microbenchmark, indexing 160 short slide inputs took 1.94 ms. Preparing and verifying those expressions took 9.71 ms total, or about 0.061 ms per slide. These timings cover short text inputs and exclude extraction, model latency, and synthesis.

The controlled provider received the same text as each manifest segment. Regenerating a verified segment supplied identical prepared text and retained its transformation records. Tests checked provider-input and receipt tampering, locale invalidation, reuse of cache entries for identical settings, and continued support for source readback, AI presenter, and non-PowerPoint narration. No additional LLM calls were introduced. The automated AI path used a simulated presenter, and the actual local TTS samples used deterministic readback from synthetic slides.

One intermediate browser run timed out after five seconds while a plain-text audio job was still running. The final test waited for the same audio result and passed.

The final automated runs recorded zero failures and zero skips.

## Audio evidence and remaining limits

Kokoro ONNX and Piper TTS each rendered a seven-slide synthetic deck. The WAVs contained non-silent mono audio. The Kokoro result was 47.772 seconds at 24 kHz, and the Piper result was 48.787 seconds at 22.05 kHz. The actual text sent to each provider matched its narration manifest. The samples cover clocks, dates, role abbreviations, limits, technical IDs, and financial values.

The local Windows recognizer evaluated each actual audio segment. It recovered the 3 PM start time and the “at most 20.00” bound from both voices. It also recovered several dates and financial values. It misrecognized some technical units and identifiers, and some transcriptions stopped early. This was an exploratory machine check. Human listening approval remains open.

English speech rules cover the documented expressions. Unfamiliar terms use conservative initials or retain their original text. The phrase heuristic requires plausible explicit initials and cannot infer a meaning from arbitrary surrounding prose. Numeric dates without an explicit locale retain their order, and unusual unit notation may stay literal. Estimates are for planning and provider timings are authoritative. Existing external-processing consent, source checks, and deck-level confirmation continue to apply.

Phase 2 meets the acceptance criteria for speech preparation, verification, and workflow compatibility. Phase 3 development can proceed. Human listening and organizational release approval remain separate review steps.

## Artifacts

The evidence is stored under `output/presenter-v2/phase2/`. It includes `PRONUNCIATION_BEFORE_AFTER.json`, `SPEECH_NORMALIZATION_VALIDATION.json`, `CONTEXT_RESOLUTION_TESTS.json`, `NEGATIVE_MUTATION_RESULTS.json`, `TTS_PROVIDER_INPUT_VALIDATION.json`, `LOCAL_AUDIO_RECOGNITION.json`, `REGRESSION_TEST_RESULTS.txt`, browser and backend transcripts, and the synthetic PowerPoint and WAV files.
