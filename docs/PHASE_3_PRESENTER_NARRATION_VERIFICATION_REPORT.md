# Phase 3 presenter narration verification

## Diagnosis

PowerPoint preview builds a local lesson from extracted slide evidence. For AI narration, `PresenterScriptGenerator.write()` sends the required current-slide evidence to the configured model. The returned draft passes through local checks, presenter delivery checks, and a separate model request for source review. The source review links each required source item to actual script passages. If no draft passes, preview shows the local lesson with a fallback origin and requires review before approval.

The earlier writer had access to Phase 2 evidence, but it estimated the requested length from the extracted word count. Long passages therefore supplied both the wording and the pacing for the draft. The teaching plan did not exist as an evidence-bound brief before writing. Table rows arrived with their content and relationships, but the writer had too little guidance about explaining shared facts once or connecting column values into decisions. Intro, emphasis, and transition fields also gave the model places to repeat a topic it had already taught. Single-slide review cleared neighboring objectives before the model request. A failed AI attempt could show as local readback if the viewer missed the fallback status.

The live preview requests used the runtime `openai` provider and `gpt-5.6-luna` model for drafting and independent review. Luna is the configured `OPENAI_MODEL` override for this feature. Phase 3 uses that existing configuration.

## Implementation

- The writer builds a `PresenterWritingPlan` from Phase 2 evidence before calling the model. It identifies slide purpose, objective, key message, ordered groups, mandatory and emphasis IDs, uncertainty, and a suggested length. The model then supplies a more specific teaching plan and the spoken script in one response. The accepted plan retains its source IDs alongside the verified narration.
- The pacing estimate uses unique source concepts, prose segments, protected facts, table attributes, slide purpose, and the selected brief, standard presenter, or detailed trainer style. The target duration guides pacing. Independent review still requires every essential fact, and preview flags an exceeded target.
- The deck outline carries slide titles and title-derived objective hints. The single-slide writer includes immediate neighbors when their titles share specific terms with the current evidence. Those topics guide transitions, and the model receives operational evidence only from the selected slide. This lexical filter can miss related topics that use different words.
- The writer leads with the teaching point, links decisions and corresponding values, connects ordered actions with spoken timing cues, and ends after the final point. The delivery gate checks recognizably generic openings and closing restatements. The source gate separately checks coverage, order, actors, conditions, values, prohibitions, exceptions, and unsupported claims. Exact technical language is permitted where the source requires it.
- Single-slide preview can explicitly include original parsed draft wording, each retry's outcome, and the rejection stage and reason. Malformed responses retain a diagnostic without exposing raw response bodies. Final origin and approval eligibility remain visible in the usual diagnostics. A retry or selected-slide regeneration does not replace an approved script for another slide.
- The change is on the PowerPoint script path. Kokoro, Piper, WAV/MP3 synthesis, SOP ingestion, and the T05 schema are outside the implementation.

## Live comparison

The baseline and final comparison used the same eight-slide synthetic PowerPoint about setting up a gallery exhibit. Both used standard presenter style and the single-slide workflow. All values and procedures were created for this comparison. Each run used the configured Luna model and real independent review requests. Duration is the application's estimated speaking time. Coverage counts refer to independently checked required source items, including native table rows.

| Slide | Before | Drafts/reviews | Coverage | Words / time | Final | Drafts/reviews | Coverage | Words / time |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| Preparing the gallery | Written | 1/1 | 2/2 | 28 / 13 s | Written | 1/1 | 2/2 | 20 / 10 s |
| Condition records | Written | 2/2 | 2/2 | 35 / 17 s | Written | 1/1 | 2/2 | 36 / 17 s |
| Display case selection | Written | 2/2 | 4/4 | 88 / 41 s | Written | 2/2 | 4/4 | 83 / 39 s |
| Gallery roles | Written | 3/3 | 3/3 | 40 / 19 s | Written | 1/1 | 3/3 | 34 / 16 s |
| Case setup sequence | Written | 3/3 | 3/3 | 48 / 23 s | Written | 2/2 | 3/3 | 29 / 14 s |
| Humidity during display | Written | 1/1 | 2/2 | 20 / 11 s | Written | 1/1 | 2/2 | 19 / 11 s |
| Case access rules | Written | 2/4 | 2/2 | 21 / 10 s | Written | 1/1 | 2/2 | 23 / 11 s |
| Gallery opening recap | Written | 1/1 | 3/3 | 26 / 12 s | Written | 1/1 | 3/3 | 26 / 12 s |
| **Total** | **8 written** | **15/17** | **21/21** | **306 / 146 s** | **8 written** | **10/10** | **21/21** | **270 / 130 s** |

### Before and after excerpts

| Slide | Before | Final |
| --- | --- | --- |
| Introduction | “The workshop covers case placement, condition records, setup, and access rules, so these are the areas you will work through.” | “This workshop prepares display cases for the exhibit opening. We will cover case placement, condition records, setup, and access rules.” |
| Definition | “A condition log records each object's state on arrival and after setup.” | “A condition log records each object's state on arrival and again after setup.” |
| Dense table | “For 10 objects in the Central aisle, use the Wide case and use the marked floor outline.” | “The Wide case holds 10 objects in the Central aisle, where you must use the marked floor outline.” |
| Responsibility matrix | “Together, these assignments distinguish approval, installation and damage recording, and completion confirmation.” | “Gallery responsibilities are divided across approval, physical placement, and completion checks.” The individual duties followed once. |
| Ordered procedure | “After that, you must record the object name and setup date in the condition log. The sequence moves from checking, to placement, to documentation.” | “Step 3: Record the object name and setup date in the condition log.” |
| Conditional access | “Before you open the case, record the authorization in the case log.” | “After approval, record the authorization in the case log before you open the case.” |

All eight final scripts had AI origin and passed independent source review. Both runs had zero exact repeated sentences. Inspection found semantic repetition in the baseline role and procedure endings. The final scripts removed both restatements and shortened the orientation while keeping its scope. The final access narration connected authorization to the log entry. The humidity narration retained the occupied-case condition, the 40% to 55% range, the trigger above 55%, the immediate response, and the recipient.

The definition and recap changed little. The accepted table still narrated one clause per case, which preserved all required pairings but sounded list-like. The ordered procedure used explicit step labels in its accepted retry, which felt more formal than the natural timing cues in the first draft. Live results are limited to one synthetic deck and vary between calls. Tables with little shared content and formally numbered procedures remain the least conversational cases in this comparison.

Full local evidence is available in the [synthetic PowerPoint](../output/presenter-phase3/synthetic-gallery.pptx), [baseline capture](../output/presenter-phase3/before.json), and [final capture with draft history](../output/presenter-phase3/completed.json).

### Rejection and retry diagnostics

The baseline rejected an invented reason for the incoming team using a condition log, mechanical table and responsibility readback, a new timing condition on the Duty Supervisor, an ordered-step coverage failure, and loss of an access prohibition. Its access slide used four review calls for two drafts because the reviewer also had to repair coverage. The final run rejected the first table draft for mechanical row readback and the first procedure draft for step-order verification. Both passed on the second attempt. Each reattempt retained its own original text, outcome, and rejection details.

Intermediate runs showed two recurring issues. The review sometimes rejected apparently correct ordered drafts when the cited passage positions did not establish the sequence. The writer now gives ordered actions their own spoken sentences, and the reviewer is asked to cite the specific passage for each action. The order gate still requires increasing positions. The local prose-overlap check also rejected brief objective and control sentences with limited safe room for rewording. It now focuses on substantial prose. Independent review still evaluates wording, coverage, and technical meaning on those slides.

## Automated verification

| Check | Passed |
| --- | ---: |
| Required `tests/test_powerpoint_voice.py` and `tests/test_presenter_training.py` | 78 |
| Phase 3 planning, Phase 2 understanding, API, schemas, paginator, traceability gate, and video prompt suites | 92 |
| Standalone voice integration suite | 3 |
| Playwright voice and Streamlit presenter integrations | 8 |

The planning tests use independent fixtures from a printing workshop, a business scenario comparison, and other sample presentations. They cover purpose selection, mandatory evidence, dense and responsibility tables, detail levels, target duration, neighbor isolation, rejected draft history, and the active model name. Browser checks cover editing and reviewing scripts, approval state, audio playback and downloads, and selected-slide regeneration that preserves prior scripts.
