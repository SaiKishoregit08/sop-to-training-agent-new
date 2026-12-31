# Phase 1 PowerPoint narration verification

## Root cause

The PowerPoint preview built a local script first and selected it whenever AI authoring or source review failed. The single-slide endpoint then signed that fallback with the same receipt mechanism used for verified AI scripts. React and Streamlit treated both `written` and `fallback` as approvable. The synthesis endpoint checked the receipt and the wording but had no way to enforce the requested narration mode. A source-preserving script could therefore travel through the AI workflow to audio after a failed model attempt.

## Before and after

| Event | Before | After |
| --- | --- | --- |
| AI draft passes checks | Workbench shows the script and binds it to a review receipt. | Workbench labels the script as AI presenter narration. The verified script is eligible for human review and has a signed receipt. |
| User edit passes source review | The compatibility status is `written`. | The compatibility status remains `written`. Diagnostics and the UI identify the script as an independently verified edit. |
| AI attempt fails | The local script can acquire a receipt and be approved in the AI workflow. | The local script is labeled fallback, carries the reason, and has no AI approval receipt. AI-mode synthesis rejects it. |
| Retry fails after an approved AI script exists | The workbenches may retain the earlier script. | They retain the verified script and show the retry reason separately. The failed draft becomes inspectable when the user opts in. |
| User chooses local narration | The workbench offers an offline option. | The workbench identifies the option as source readback. The user writes and reviews the slide in that mode to use local wording. |
| A slide has no usable spoken content | The slide can be reviewed as silent. | The user can still review a genuinely silent slide. A blocked slide remains unavailable for approval. |

## Implementation

- `iter_presentation_preview()` returns per-slide diagnostics with the presentation hash, slide ID, effective provider and model selected at runtime, invocation and response counts, validation and review outcomes, rejection history, final origin, and review eligibility. `_reviewed_instructor_script()` and `_check_instructor_wording()` record the failing stage without logging request bodies or provider credentials. Rejected text is returned only through explicit inspection on the single-slide review endpoint. [Presentation pipeline](../src/voice_generator/src/voice_engine/presentation.py)
- `prepare_presentation_audio()` enforces the selected mode before preparing speech. AI mode requires an independently reviewed receipt bound to the exact deck, slide, description, profile, and verified script. A legacy fallback receipt carrying recorded AI attempts is rejected. The existing confirmation flag still records the user’s decision to proceed. [PowerPoint synthesis gate](../src/voice_generator/src/voice_engine/presentation.py)
- `PowerPointSlideReview()` displays the effective model, attempts, verification result, origin, and eligibility. `canApproveSlide()` uses that result together with the active mode and whether edits or settings have changed. [React workbench](../frontend/src/voice.jsx)
- The voice configuration’s effective OpenAI model comes from `OPENAI_MODEL`. The current workspace resolved to `openai / gpt-5.6-luna`. The browser fixture sets `OPENAI_MODEL` to Luna and `LLM_MODEL` to `gpt-4o-mini` to verify that the workbench displays the effective selection. The teaching-plan evidence-ID reuse and conditional-recipient validation continue to run. [Voice settings](../src/voice_generator/src/core/config.py) · [Model request](../src/voice_generator/src/voice_engine/narrator.py)

## Local failure reproduction

The fixture changed a 30-minute instruction to 90 minutes. All three drafts parsed. The local value check rejected all three and no draft reached the independent reviewer. The preview returned HTTP 200 with `fallback`, a local script, and no review receipt. The rejected text was absent by default. Audio submission with `narration_mode: "llm"` returned HTTP 422. Submitting the independently selected source-readback scripts with `narration_mode: "deterministic"` returned HTTP 200.

The response excerpt below uses a shortened presentation hash.

```json
{
  "presentation_id": "46cba460b09c...",
  "slide_id": "slide-001",
  "llm_provider": "openai",
  "llm_model": "gpt-5.6-luna",
  "ai_invoked": true,
  "generation_attempts": 3,
  "structured_draft_responses": 3,
  "review_attempts": 0,
  "local_validation": "failed",
  "source_review": "not_run",
  "presenter_quality": "not_run",
  "ai_outcome": "rejected",
  "script_origin": "local_fallback",
  "review_eligibility": "review_required",
  "reason_code": "LOCAL_VALIDATION_FAILED",
  "reason_stage": "local_validation"
}
```

## Verification

- Required PowerPoint and presenter tests — 78 passed. These include verified AI output, provider failure during drafting and review, invalid structured output, local rejection, reviewer rejection, origin and receipt checks, explicit source readback, and compatibility with previously verified scripts. [PowerPoint tests](../tests/test_powerpoint_voice.py) · [Presenter tests](../tests/test_presenter_training.py)
- API, schema, pagination, traceability, and video-prompt checks — 58 passed.
- Standalone voice checks — 3 passed, including Kokoro WAV output on the existing synthesis path.
- React production build — passed.
- The historical React and Streamlit browser run passed eight tests. Both interfaces displayed the failed attempt as a local fallback and disabled approval or audio generation in AI mode. React also preserved the earlier verified script and required a fresh local preview when switching to source readback. [React tests](../frontend/tests/voice.spec.js)

## Remaining limits

Diagnostics describe a preview attempt. They remain in the response and workbench session. The effective model field reports the identifier sent to the provider, which can be an alias. A script that passes review still requires the user’s explicit internal-review confirmation before synthesis. The existing signed receipts are tied to the running backend process.

Clients that omit `narration_mode` retain the legacy source-preserving baseline and verified-receipt behavior. The current workbenches always declare a mode. These changes apply to the PowerPoint workbenches and synthesis entry point. Kokoro receives the selected script through the existing audio pipeline.
