# PowerPoint narration implementation report

## What changed

The PowerPoint voice workbench now asks the AI to determine the slide's learning objective from the content, group related teaching points, and write a spoken explanation in that order. The previous workflow compared the draft with the local script and reviewed it for source fidelity. A draft could pass both checks by changing the wording while keeping the same line-by-line reading pattern.

The React workbench applies these changes when **AI presenter narration** is selected and permission to send the slide content is enabled.

| Area | Implementation |
| --- | --- |
| Content understanding | The model returns a learning objective and ordered groups of teaching points in the same request as the narration. Each group cites source evidence by ID. The application checks that every supplied ID is covered. One paragraph can support several points, with the full paragraph covered by the separate source review. An explicit slide objective guides the writer when available. |
| Teaching flow | The prompt guides the writer to use the structure supported by each slide. Procedures follow their dependencies, decision slides pair triggers with responses, comparison slides organize facts around a common dimension, and explanatory slides connect concepts with their stated implications. The writer combines repeated facts and explains dense paragraphs in short spoken sentences. |
| Delivery review | Local checks flag repeated sentences. On slides with multiple prose items or one item of at least 18 words, the checker also flags explanations dominated by matching six-token source phrases. A separate model request checks whether the draft teaches its objective in a connected sequence and flags item-by-item readback, light paraphrasing, and mechanically spoken layout labels. Every retry writes and reviews a whole lesson, with exact source clauses retained where a control needs them. |
| Accuracy | The existing numerical, comparison, coverage, and No-Question checks still apply. The independent reviewer checks the spoken script against each evidence item and identifies the specific passages that preserve its actions, circumstances, limits, exceptions, and responsibilities. A failed draft uses the existing source-preserving fallback. |
| Audio handoff | The verified objective appears in the narration plan. The teaching groups support review internally. Kokoro receives the reviewed spoken script through the existing synthesis path. The same presenter generator serves slide-level Blueprint narration. |

## Example from the regression test

**Slide evidence**

> If the receiving team has no named owner by Friday, the account lead must notify the service manager.
>
> Before the meeting ends, the account lead records the current state of the project and the next agreed action in the handoff log. The next team uses the handoff log to pick up the agreed action.

**Script accepted by the test**

> Before the meeting ends, the account lead uses the handoff log to capture where the project stands and the agreed next step. The next team uses that entry to pick up the agreed action. If the receiving team has no named owner by Friday, the account lead must notify the service manager.

The objective is to complete the handoff and handle a missing owner. The lesson first explains what to put in the log, when to do it, and how the next team uses it. It then covers the Friday trigger and the mandatory notification. The test uses a controlled model response to verify retry, evidence binding, and passage coverage independently of provider availability.

## Presenter tone follow-up

The local writer also runs when AI is unavailable or a draft fails review. It now connects explicit triggers to their responses, reads roles with their duties, keeps table values with their scope and monitoring method, and speaks display step markers as a sequence. It skips identical duty text repeated in speaker notes and removes display labels from the spoken script while retaining the underlying slide evidence. Bounded wording changes put deadlines and records into conversational order and make simultaneous actions clear.

| Source pattern | Local spoken script |
| --- | --- |
| `CONDITION`, `If the reading exceeds 8 bar during the test`, `Abort the check immediately.` | “If the reading exceeds 8 bar during the test, abort the check immediately.” |
| `Run a 15-minute test cycle while monitoring the display and sound level.` | “Run a 15-minute test cycle. During that test cycle, monitor the display and sound level.” |
| Scope, parameter, limit, and monitoring cells | “For kit staging, the limit for hold time is no more than 4 hours unless the supervisor approves an extension. For monitoring, use Staging log.” |

The follow-up ran against two existing decks with 71 slides. All 65 slides with narration retained the substantive numeric values found in their extracted evidence. Six visual-only slides remained silent. The check distinguishes display step numbers from operational values. The fallback still uses exact technical clauses where a freer offline rewrite could change the meaning. A follow-up live request using a synthetic slide could not reach the configured AI provider and used the local presenter script.

## Verification and limits

- The follow-up passed 130 PowerPoint, presenter, API, schema, pagination, traceability, and video-prompt tests. These cover the provider-outage fallback, decision and role delivery, inclusive bounds, guarded instructions, and whole-lesson retries.
- A follow-up end-to-end smoke test rendered the revised local scripts from a synthetic customer-handoff deck with Kokoro and verified the resulting 24 kHz WAV.
- The initial implementation passed all 652 repository tests across two runs.
- All three standalone voice tests passed, including real Kokoro WAV synthesis.
- An end-to-end smoke test used controlled writer and reviewer responses for a native PowerPoint slide. The preview verified the script, the synthesis endpoint accepted its review receipt, and Kokoro produced a 24 kHz WAV from the reviewed wording. Audio generation made no additional language model requests.
- A live run used synthetic technical, safety, and customer-handoff decks. The configured provider was unreachable for all seven AI authoring attempts. The run exercised the existing fallback, direct narration of a supplied visual description, and withholding of narration for an undescribed visual. Live AI writing quality remains unverified.
- The workflow accepts `.pptx` files and can teach content extracted from native slide text, tables, notes, and supplied visual descriptions. A visual with no readable text or description still needs reviewer input. When the system uses the local fallback, the result can stay close to the slide wording to preserve exact meaning.
