# Phase 7 implementation report: seven-agent hybrid

Version 1.0, 31 December 2026. Covers architecture, the agent integration map, central correction, provider management,
the backend and workbench integration, and security. Measured results are in [EVALUATION_REPORT.md](EVALUATION_REPORT.md).

## 1. What Phase 7 added

Phase 7 connects the seven existing agents so that one request runs from an SOP file to checked outputs. No agent was
rebuilt and no other orchestration framework was added. The orchestrator in `src/shadow` was extended.

| New file | Purpose |
|---|---|
| `src/shadow/provider_ledger.py` | One shared ledger for all model traffic: budgets, reservations, usage, model identity, duplicate prevention, written authorization |
| `src/shadow/master_corrections.py` | Deterministic restoration and agent-specific repair for every agent's output |
| `src/api/hybrid.py` | Workbench routes under `/workbench/hybrid` (status, runs, cancel, resume, changes, delete, narration wording, downloads) |
| `frontend/src/hybrid.jsx` | The "Training package" page |
| `src/first_stage/scope.py`, `src/api/prompt_scope.py` | Optional page selection and chapter suggestion for the existing prompt flow (see [PROMPT_SCOPE.md](PROMPT_SCOPE.md)) |
| `tests/test_phase7_hybrid.py`, `tests/test_phase7_api.py`, `tests/test_prompt_scope.py` | Unit and API tests |
| `tests/benchmarks/phase7/`, `tests/benchmarks/phase7_run.py` | Frozen synthetic SOPs with independent labels, a scripted model, and the offline evaluation |
| `frontend/tests/hybrid.spec.js`, `frontend/tests/scope.spec.js` | Browser tests |

Extended files: `src/shadow/master.py`, `master_adapters.py`, `master_contracts.py`, `master_store.py` (request version
1.3, live PDF ingress, correction loop, candidate fingerprint), `src/core/config.py` (three settings), `src/api/workbench.py`
(route registration), `frontend/src/main.jsx`, `api.js`, `styles.css`.

Small root-cause fixes in shared code, each covered by a test:

| File | Fix |
|---|---|
| `src/ingestion/parser.py` | A one-page SOP's footer ("... Page 1 of 1") was read as a statement and then taught and quizzed |
| `src/first_stage/mapper.py` | A limit lost its minus sign ("20 °C" listed for "-20 °C"); provenance always named "docling" instead of the parser in use |
| `src/first_stage/source_obligations.py` | The units mbar, hPa, MPa, mmHg, ppm, ppb and Hz were not recognised as quantities |
| `src/first_stage/claim_evidence.py` | No sentence break after "°C." |
| `src/first_stage/classifier.py` | Optional `http_client=` so that first-stage requests go through the shared ledger |
| `src/prompt_engine/training_intelligence/evidence_index.py` | A form that an eligible requirement already cites no longer holds the whole SOP (this blocked the Engineering SOP) |
| `src/prompt_engine/training_intelligence/agents.py`, `design_provider.py`, `presentation_provider.py` | Optional `client=` so that all agents share the ledger |
| `src/shadow/master_store.py` | A Windows path prefix race when a run folder is created |
| `src/voice_generator/.../shadow_audio.py`, `shadow_adviser.py`, `speech_preparation.py` | Audio from SOP narration always failed on a citation type mismatch; `mbar` pronunciation |
| `src/api/main.py` | The upload extraction step became a function of its own (`extract_uploaded_pdf`) so that the optional scope routes reuse it. Behaviour is unchanged |

## 2. Seven-agent integration map

| # | Agent | Existing code it runs | Stage | What AI may propose | What code decides |
|---|---|---|---|---|---|
| 1 | Master Orchestrator | `src/shadow/master.py` | plans all stages | nothing | routing, reuse, budgets, correction, final status |
| 2 | SOP Understanding | `src/ingestion`, `src/first_stage` | `source` | category, grouping and wording of prose statements | SOP ID, revision, approval, numbers, limits, table rows, annexures, grounding |
| 3 | Training Selection | `training_intelligence/agents.py` | `selection` | teach, reference or leave out, per statement | duties and safety statements cannot be dropped |
| 4 | Instructional Design | `training_intelligence/design_provider.py` | `instruction` | objectives and teaching wording | source facts, order of dependent steps |
| 5 | Presentation Planning and Prompt Generation | `training_intelligence/presentation_provider.py` | `presentation`, `static`, `interactive` | slide grouping and titles from offered options | at most 5 requirements per slide, citations, No-Question Rule, draft marking |
| 6 | Intelligent Narration | `voice_engine/shadow_narration.py`, `shadow_adviser.py`, `shadow_audio.py` | `narration`, `audio` | choice among fact-preserving wordings | every number and limit in the script; audio only from a verified script and only when requested |
| 7 | Assessment Intelligence | `src/assessment/shadow.py` | `assessment` | choice among verified question drafts | answers come from the source; answer key is kept apart; output stays a draft |

Only the agents a request needs are run. A prompt needs stages 2 to 5. Narration from a plan needs 2 to 6. Narration from
an uploaded PowerPoint file needs only 6. An assessment needs 2 and 7, plus 3 or 3 and 4 when it is based on the selection
or the lesson. A verified handoff supplied with the request replaces the agent that would have produced it, and a
compatible earlier result is reused instead of being produced again.

## 3. Live PDF ingress

A PDF goes through the existing single parsing boundary (`ingest_sop_pdf`), then classification, extraction and mapping,
and produces the standard Intermediate JSON package with citations, tables, annexures and a grounding report. There is no
second parser and no path around validation. Without AI the category is chosen by the user and extraction is the
deterministic source inventory. With AI the first-stage agent proposes category and prose statements through the SDK, and
`complete_extraction` then applies the parser's authority: document control and approval come from the parsed cover,
dropped or altered statements return verbatim, and definitions and table rows are added from the source.

The source gate stops a run before any teaching agent when the SOP is not approved, when an APPROVED cover names no
approver or no approval date, when two statements give one rule different values, when the text holds instructions
addressed to an AI tool, or when statements cannot be matched to the PDF.

## 4. Central automatic correction

Every problem is handled in one place, the orchestrator: detect, find the owning stage, limit the scope, correct, validate
again, invalidate what depended on it, regenerate only that, verify. The order of mechanisms is fixed:

1. `deterministic_restoration`: put back the source fact from the parsed document
2. `agent_repair`: the agent's own repair rule
3. `scoped_ai`: one bounded model request for the faulty items only, charged to the repair budget
4. `verified_fallback`: the checked offline result for that stage
5. `human_review`: stop and name the reason

Each correction is recorded with its sequence, detecting stage, owner, code, scope, mechanism, before and after
fingerprints, and the stages invalidated, regenerated and preserved. The record is in the downloadable run report. A run
that was corrected successfully shows only a count on the page. Source conflicts, missing approval and missing evidence
are never corrected automatically.

## 5. Provider management

All agents share one ledger for each run (`ExecutionLedger`), reached through one HTTP transport (`LedgerTransport`).

- Only the model `gpt-5.6-luna` with a bounded output is accepted. Another model, or a reply that names another model, is refused.
- Every request is reserved before it is sent and settled afterwards with real usage. Reservations cannot exceed the request's budget (requests, repair requests, input, output).
- An identical request is never sent twice. After an interruption the stored reply is replayed.
- Two consecutive failed or unanswered requests stop all further model requests in that run. The remaining stages use their checked offline results.
- No retry and no model substitution happens outside the budgeted repair path.
- Network access needs a written `LiveAuthorization` that names the exact code fingerprint, the exact documents, a ceiling and an expiry date. The ceiling is shared between runs by `AuthorizationMeter`.
- Errors are recorded by type only, never with provider text, prompts or keys.

No paid request was made during Phase 7. The exact inventory for a live evaluation is in [LIVE_PREFLIGHT.md](LIVE_PREFLIGHT.md).

## 6. Backend and workbench integration

| Mode (`HYBRID_MODE`) | Effect |
|---|---|
| `legacy` (default) | The Training package page is hidden and every `/workbench/hybrid` route answers 404. All existing behaviour is unchanged |
| `shadow` | The page is available. Every run is offline. Outputs are stored apart under `output/hybrid` and marked as drafts |
| `staging` | As shadow. "Use AI assistance" becomes available only with a valid written authorization |
| `production_hybrid` | Refused with 403 until production use is separately authorized |

The page accepts an SOP PDF, an Intermediate JSON file or a PowerPoint file, offers the five outputs, shows progress by
step, and supports stop, continue, changing outputs, choosing another wording for single narration slides, voice
selection, branding, previews and separate downloads. Changing one thing reuses everything that stays compatible.
Existing API routes, branding, native PPTX generation, Colossyan prompts, voice generation and the Assessments page are
unchanged.

## 7. Security

- Each browser workspace has its own folder. Another workspace gets 404 for runs, files and actions. Cross-site requests are refused.
- Uploads are limited to 50 MB, checked by file signature, stored under their fingerprint, and never used as a path.
- Downloads are fixed names only, sent as attachments with `no-store` and `nosniff`.
- The learner quiz never contains answers or explanations. The answer key is a separate file.
- SOP text that addresses an AI tool stops the run. Model replies are parsed as data against a strict schema.
- Keys are never written to stored files or logs. At most 2 runs execute at once, 8 wait, and 3 per workspace.

## 8. Known limits

- The legacy routes still have no login and no upload size limit, and a JSON upload can state its own approval. These are reported, not changed.
- Audio was tested with a test voice only. No local voice model is installed in the test environment.
- Quality with a real model is not measured. See the readiness report.
