# Voice, Animation and Avatar Engine — External PPT Generator Integration Contract

**Contract Version:** `1.0.0`  
**Phase Scope:** Phase 1 of Standalone Engine (`Phase 2.1` in SOP Training Platform)  
**Standalone Service Base URL (Default Dev):** `http://127.0.0.1:8001`  
**Standalone API entry point** `src/voice_engine/api.py`. The [React workbench](../../../README.md#voice-generation) provides the browser workflow.

---

## 1. Integration Principle

The external PPT Generator integrates with the Voice Engine **exclusively via HTTP + JSON APIs**.  
The PPT Generator does **not** need to import `src/voice_engine` internals, and the Voice Engine core (`src/voice_engine/`) does **not** import `src/ppt_builder/`, `src/ingestion/`, or `src/first_stage/`.

For legacy/in-repo SOP Intermediate JSON compatibility, an optional integration adapter lives separately at `src/voice_engine/adapters/ppt_adapter.py`.

---

## 2. Contract Versioning Policy

- All request and response contracts carry `schema_version` (currently `"1.0.0"`).
- **Additive backward-compatible updates** (new optional fields with defaults) increment MINOR (`1.1.0`).
- **Breaking schema changes** increment MAJOR (`2.0.0`) and retain versioned endpoints.
- Standardized error payloads return `contract_version: "1.0.0"`.

---

## 3. Input Contracts

### 3.1 Mode C — `BlueprintVoiceRequest` (`POST /api/v1/voice/synthesize/blueprint` or `/api/v1/voice/narration/generate`)

Wraps an `ExternalSlideBlueprint` (`blueprint` field) plus synthesis options:

| Field | Type | Required | Default / Notes |
| :--- | :--- | :--- | :--- |
| `blueprint` | `ExternalSlideBlueprint` | Yes | Standardized presentation slide/element blueprint. |
| `granularity` | `"element" \| "slide"` | No | `"element"` (default) produces per-element segments + slide timings. |
| `narration_mode` | `"deterministic" \| "llm"` | No | `"deterministic"` (offline default). `"llm"` requires `allow_external_llm: true`. |
| `allow_external_llm` | `boolean` | No | `false` (must be explicitly `true` to transmit content to configured LLM). |
| `slide_id` | `string \| null` | No | Optional filter to synthesize a single slide only. |
| `edited_scripts` | `dict[string, string]` | No | Optional map `{ segment_id: edited_script_raw }` revalidated prior to TTS. |
| `provider_id` | `"kokoro_onnx" \| "piper_tts" \| null` | No | Optional TTS provider override. |
| `voice_id` | `string \| null` | No | Optional voice ID (e.g., `"af_heart"`, `"am_michael"`). |
| `speed` | `float` | No | `0.5` to `2.0` (default `1.0`). |
| `include_mp3` | `boolean` | No | `true` (generates MP3 via local `ffmpeg` when available). |

#### `ExternalSlideBlueprint` Fields

| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `schema_version` | `string` | No | `"1.0.0"`. |
| `presentation_id` | `string` | Yes | Unique presentation identifier from the PPT Generator. |
| `sop_id` | `string \| null` | No | Controlled SOP ID (e.g., `"SOP-ENG-047"`). |
| `title` | `string` | Yes | Presentation / SOP title. |
| `version` | `string \| null` | No | Document or deck version. |
| `source_sha256` | `string \| null` | No | Source PDF SHA-256 digest for auditability. |
| `approval_status` | `"APPROVED" \| "DRAFT" \| "PENDING_APPROVAL" \| "SUPERSEDED" \| "UNKNOWN" \| null` | Conditional | Required (`"APPROVED"`) for SOP training release; non-approved fails closed unless `allow_unapproved_draft_review: true`. |
| `allow_unapproved_draft_review` | `boolean` | No | `false`; when `true` forces `"NOT APPROVED / INTERNAL REVIEW"` banner. |
| `is_training_sop` | `boolean` | No | `true` (enforces SOP approval, traceability warnings, and numeric edit revalidation). |
| `watermark_banner` | `string` | No | Optional banner propagated into manifests. |
| `slide_size_emu` | `{width_emu, height_emu} \| null` | No | Defaults to 16:9 (`12192000 x 6858000` EMU). |
| `slides` | `list[ExternalBlueprintSlide]` | Yes | Minimum 1 slide. |

#### Slide, Element, Coordinate & Source Reference Rules

- **Slide IDs (`slide_id`):** Unique string per slide (e.g., `"slide-001"`), paired with 1-based `slide_number` and `slide_title`. Optional `slide_role`, `module_id` (`M01`–`M07`), `part_indicator`.
- **Element IDs (`element_id`):** Unique string per element (e.g., `"slide-002:el-01"`), paired with 1-based `reading_order`.
- **Supported `element_type` values:**
  `title`, `bullet`, `bullets`, `table`, `table_row`, `checklist`, `procedure_step`, `flow_step`, `flowchart`, `safety_warning`, `warning`, `timeline_sla`, `image`, `diagram`, `visual`, `annexure`, `recap`, `requirement`, `text`.
- **`content`:** `string | list[string] | dict[string, Any]`.
- **`coordinates` (Optional):** `{ "x": float, "y": float, "width": float (>0), "height": float (>0), "unit": "emu" | "pt" | "px" | "in" }`. Never fabricated if omitted.
- **`source_refs`:** List of `{ "section": str | null, "page": int | null (>=1), "page_end": int | null (>=page), "citation": str | null }`.
- **Visual Elements (`image`, `diagram`, `visual`):** Supply `visual_description` or `caption`. Undescribed visuals are never invented; the Voice Engine emits a `UNSUPPORTED_OR_UNDESCRIBED_VISUAL` warning and narrates an explicit fallback reference.

### 3.2 Mode B — `NarrationInputRequest` (`POST /api/v1/voice/synthesize/narration`)

Accepts `presentation_id`, `title`, optional `sop_id`/`approval_status`/`is_training_sop`, and `segments[]` (`segment_id`, optional `slide_id`, optional `element_id`, `text`, `reading_order`, optional `req_ids`, optional `source_refs`).

### 3.3 Mode A — `PlainTextVoiceRequest` (`POST /api/v1/voice/synthesize/text`)

Accepts `text`, optional `title`, `provider_id`, `voice_id`, `speed`, `include_mp3`. Returns `validation_status: "DEMO_AUDIO_ONLY"`.

### 3.4 Mode D — PowerPoint presenter

Both `POST /api/v1/voice/presentations/preview` and `POST /api/v1/voice/presentations/synthesize`
accept multipart `file` (.pptx), `options` (JSON string), and optional `approved_sop` (approved
Intermediate JSON package). The optional package must match the source hash in the deck. A slide
can use approved facts when its requirement IDs and source citations match the package exactly.
All PowerPoint audio is produced for internal review.

- Preview options include `style` (`brief`, `presenter`, `detailed`), `target_duration_seconds`,
  `narration_mode`, `allow_external_llm`, and `visual_descriptions` keyed by slide number.
  Pass `slide_number` to rewrite one slide and `edited_script` to verify an edit.
- Each preview slide contains a versioned `PresenterNarrationPlan`, instructional evidence,
  verification status, issues, an `ai_status`, and a review receipt for independently verified wording.
- `POST /api/v1/voice/presentations/preview-stream` uses the same multipart fields for a full-deck
  AI rewrite with `allow_external_llm: true`. It sends newline-delimited JSON in deck order with
  `start`, a `writing` and `slide` event for each slide, and `complete` when the deck is ready.
- Synthesis requires the previewed `source_sha256`, `scripts` keyed by slide number, an explicit
  `narration_mode`, and `review_confirmed: true`. In AI mode, submit a verified receipt in
  `instructor_reviews` for every spoken slide. Select `deterministic` for a separately reviewed
  source-readback deck. Use the
  same source files, style, target, and visual descriptions. `segment_granularity` can be
  `slide` (default) or `section` for separate presenter sections.
- The manifest includes `presenter_plans` and the ZIP includes
  `*_PRESENTER_NARRATION_PLANS.json`. The actual timing manifest measures generated audio.
  Duration conflicts carry a warning and preserve the complete lesson.

---

## 4. Output Contracts (`VoiceSynthesisResponse`)

Returned by `/synthesize/*` (or `GET /api/v1/voice/jobs/{job_id}` when `?async_job=true`):

- `job_id`: Unique synthesis job identifier for audio/manifest/bundle retrieval.
- `status`: `"completed"` (or `"queued" | "running" | "failed"` in `VoiceJobStatusResponse`).
- `slide_blueprint`: Normalized `SlideBlueprint` (`v1.0.0`).
- `narration_manifest`: `NarrationManifest` (`v1.0.0`) including:
  - `provider_id`, `voice_id`, `license_spdx`, `watermark_banner`, `content_notice`
  - `no_question_rule_passed`, `pronunciation_lexicon_applied`
  - `total_duration_ms`, `generation_time_ms`
  - `combined_wav_path`, `combined_mp3_path`
  - `validation_report` (`validation_status`: `"PASS" | "PASS_WITH_WARNINGS" | "DEMO_AUDIO_ONLY" | "BLOCKED"`, `issues[]`, `limitations[]`, `unsupported_visual_count`)
  - `segments[]`: each carrying `segment_id`, `slide_id`, `slide_number`, `target_element_id`, `script_raw`, `script_spoken`, `req_ids`, `source_citations`, `audio_asset_id`, `audio_wav_path`, `audio_mp3_path`, `audio_sha256`, `sample_rate_hz`, `duration_ms`, `start_ms`, `end_ms`, `slide_start_ms`, `slide_end_ms`, `voice_id`, `provider_id`, `generation_status`.
- `audio_timing_manifest`: `AudioTimingManifest` (`v1.0.0`) with `slide_timings[]`, `segment_timings[]` (presentation-relative `start_ms`/`end_ms` and slide-relative `slide_start_ms`/`slide_end_ms`), `word_timings: []` (Phase 2.2), and `sync_events: []` (Phase 2.2/2.3).

### Audio Retrieval & Regeneration Endpoints

- `GET /api/v1/voice/jobs/{job_id}/audio/{asset_id}?fmt=wav|mp3` (`asset_id="combined"` or `<segment_id>`)
- `GET /api/v1/voice/jobs/{job_id}/narration-manifest`
- `GET /api/v1/voice/jobs/{job_id}/timing-manifest`
- `GET /api/v1/voice/jobs/{job_id}/bundle` (complete ZIP)
- `POST /api/v1/voice/jobs/{job_id}/segments/{segment_id}/regenerate`

---

## 5. Error Response Structure (`VoiceErrorResponse`)

All domain errors return deterministic JSON without tracebacks:

```json
{
  "error_code": "ELIGIBILITY_BLOCKED",
  "detail": "Training voice generation blocked (fail-closed): approval_status is 'DRAFT' and allow_unapproved_draft_review is false.",
  "contract_version": "1.0.0"
}
```

| HTTP Status | `error_code` | Trigger |
| :--- | :--- | :--- |
| `403` | `ELIGIBILITY_BLOCKED` | Unapproved SOP input without explicit draft override |
| `422` | `TRACEABILITY_OR_NO_QUESTION_BLOCKED` | Quiz/question detected or edited SOP narration altered numeric limits |
| `422` | `VALIDATION_ERROR` | Invalid blueprint, missing slide ID, or unauthorized LLM call |
| `404` | `JOB_OR_ASSET_NOT_FOUND` | Unknown `job_id` or `asset_id` |
| `503` | `TTS_PROVIDER_UNAVAILABLE` | Missing local model weights or unconfigured TTS provider |

---

## 6. Future Extension Points (Phase 2.2 – Phase 2.6, Reserved Only)

- **`AudioTimingManifest.segment_timings[].word_timings`:** Reserved for Phase 2.2 forced-alignment word timestamps and VTT/SRT captions.
- **`AudioTimingManifest.sync_events`:** Reserved for Phase 2.2/2.3 animation trigger and element highlight schedules bound to `element_id` and `coordinates`.
- **Avatar & Lip Sync (Phase 2.5):** Will consume `NarrationSegment` audio assets + `AudioTimingManifest` viseme/phoneme timelines.
