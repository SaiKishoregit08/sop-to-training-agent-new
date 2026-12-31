# PowerPoint AI narration diagnosis

## Findings

The running workbench reached the configured OpenAI `gpt-4o-mini` model. The failure I reproduced came after the model returned a draft and before the source reviewer ran. The backend rejected the teaching plan and returned a local script. The request still returned HTTP 200, so a successful response did not establish that the displayed script was AI-authored.

### Live workbench comparison before the fix

I sent synthetic slides through the running frontend on port 5173 and its FastAPI backend on port 8000. No project deck was submitted during these probes.

| Input | Draft requests and responses | Review requests | Displayed result |
| --- | --- | --- | --- |
| One paragraph with a record instruction and a conditional escalation | 3 requests, 3 responses | 0 | `fallback`. The teaching-plan check rejected all three drafts. |
| The same words, split into two PowerPoint paragraphs | 3 requests, 3 responses | 1 | `written`. The AI script passed the source review. |
| Just the record instruction | 2 requests, 2 responses | 1 | `written`. |
| One paragraph with two short explanatory statements | 3 requests, 3 responses | 0 | `fallback`. The teaching-plan check rejected all three drafts. |
| The same record and escalation example in local mode | 0 | 0 | `not_requested`. The local script was shown. |
| AI mode with consent disabled | 0 | 0 | HTTP 422. The request stopped before authoring. |

PowerPoint extraction can store a paragraph with several claims under one evidence ID. The old planner required each evidence ID to appear in exactly one teaching group. That constraint conflicts with teaching two distinct points from the same paragraph. The backend's before-fix responses exposed the rejected narration and its issue code. A fresh-process trace after the fix confirmed that the live model puts the same evidence ID in both groups for this paragraph. [Evidence extraction and plan validation](../src/voice_generator/src/voice_engine/presentation.py)

The earlier connection failure had a separate cause. A direct HTTP request from the diagnostic shell inherited a proxy at `127.0.0.1:9` and received a connection refusal. Requests through the running workbench returned real model drafts. The workbench health endpoint reports whether a key is present. The draft and review counters show whether the configured model actually responded. [Voice health endpoint](../src/voice_generator/src/voice_engine/api.py)

### Other failures seen in saved slide results

The saved Engineering slide checks show three further paths. Slide 6 received three drafts and stopped before review because the proposed script changed or omitted a source value. Slide 10 reached the source reviewer on all three attempts and was rejected for an unsupported or missing instruction. Slide 7 had no readable instructional content and made zero model calls. Later manually edited versions of slides 6 and 10 passed a review request. The saved results are diagnostic examples and include multiple attempts for the same slide.

## How the integration works

```mermaid
flowchart TD
    A[Upload PPTX and load slide outline] --> B[Write or revise the selected slide]
    B --> C[FastAPI reads slide text, tables, notes and visual descriptions]
    C --> D{AI mode selected with consent?}
    D -->|Local mode| E[Build local presenter script]
    D -->|Consent given| F[Configured model drafts a teaching plan and script]
    F --> G[Check evidence IDs, values and delivery]
    G --> H[Separate model request reviews meaning against the slide]
    G -->|Failure after retries| E
    H -->|Failure after retries| E
    H -->|Pass| I[Show AI script and bind it to a review receipt]
    E --> J[Show local script and the reason for fallback when applicable]
    I --> K[Approve script for audio]
    J --> K
    K --> L[Kokoro speaks the reviewed script]
```

1. Upload builds the outline and reads native `.pptx` text, tables, speaker notes, and visual descriptions. Script writing starts when the user selects the write button for a slide. Images without readable evidence or a supplied description can leave a slide silent. [Workbench slide request](../frontend/src/voice.jsx) · [PowerPoint routes](../src/voice_generator/src/voice_engine/api.py)
2. The workbench sends the selected narration mode, consent, slide number, style, and any description to `/api/v1/voice/presentations/slide`. The voice service reads `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL` when supplied, and `LLM_API_KEY`. The backend submits the extracted evidence as JSON to the configured model. The uploaded `.pptx` is processed by the local backend. [Voice settings](../src/voice_generator/src/core/config.py) · [Model request](../src/voice_generator/src/voice_engine/narrator.py)
3. The authoring request returns a teaching plan and a script. Local checks examine the plan references, numeric values, prohibited content, and obvious readback. A second request asks the same configured model to review the script against the evidence and cite the spoken passages covering each source item. Local checks then verify those passages and their protected values, bounds, conditions, roles, and recipients. The single-slide path can make up to three drafting attempts when the draft is rejected. [Authoring and review](../src/voice_generator/src/voice_engine/presentation.py) · [Source coverage checks](../src/voice_generator/src/voice_engine/presenter.py)
4. The workbench shows the accepted script or the local fallback, together with the rejection reason. Some failed attempts also return a separate `ai_draft` for review. If a new attempt fails after a slide already has a verified AI script, the React workbench keeps that earlier verified script. Kokoro receives the reviewed wording at synthesis. [Workbench result handling](../frontend/src/voice.jsx) · [Audio handoff](../src/voice_generator/src/voice_engine/api.py)

## What was corrected

- The teaching plan can now reference the same paragraph from multiple groups. It still has to cover every real evidence ID and cannot introduce unknown IDs. Plan feedback identifies missing IDs and reports unknown references. The separate source review must account for the complete paragraph, using multiple spoken passages when necessary. [Teaching plan validation](../src/voice_generator/src/voice_engine/presentation.py)
- I also reproduced a false rejection when an equivalent sentence moved an `if` clause after the notification, as in “Notify the service lead if there is no owner by Friday.” The recipient check was reading the condition as part of the role name. The parser now distinguishes these clauses and still rejects a different recipient. [Recipient validation](../src/voice_generator/src/voice_engine/presenter.py)

## How to identify the failing stage

| Result | Interpretation |
| --- | --- |
| `not_requested`, zero draft requests | Local mode was selected. Select **AI presenter narration** and enable consent to request model authoring. |
| `AI_NARRATION_UNAVAILABLE`, zero draft responses | The backend obtained no draft. Use the displayed connection, timeout, credentials, model, or rate-limit message to identify the provider issue. |
| `AI_WORDING_NOT_VERIFIED`, draft responses greater than zero, zero review requests | Authoring worked. A local teaching-plan, protected-value, no-question, or delivery check rejected the draft before review. |
| `AI_WORDING_NOT_VERIFIED`, review requests greater than zero | The script reached review. Read the issue for the omitted or changed source meaning, missing proof passages, or delivery concern. |
| `AI_NEEDS_INSTRUCTIONAL_CONTENT`, zero model calls | The slide lacks usable evidence. Supply a visual description or add native text that expresses the teaching point. |
| `written` with a review receipt | The script passed the workflow. Read it for presenter tone and review substantive wording before generating audio. |

Even an accepted script can sound close to the slide. Technical limits and tightly qualified instructions may require exact wording, and the delivery check evaluates the script as text. Kokoro controls how that script is spoken. A flat written script needs a writing or delivery-review diagnosis. A natural written script with flat audio belongs to the synthesis path.

The affected PowerPoint, presenter, API, schema, pagination, traceability, and video-prompt suites passed all 133 tests after the two corrections.

### Live check after the fix

A fresh process using the configured model generated a verified script from the same single-paragraph slide. The model used the same evidence ID in both teaching groups. On the successful run the first two drafts added unsupported claims that the instruction ensured awareness or accountability. The source checks rejected those drafts. The third draft removed those claims and passed the independent review. A separate run on the same slide reached the unsupported-rationale check but used the local fallback. AI tone and acceptance can vary between attempts, even with the structural error corrected.

The current workbench backend started before the edits. Restart that backend from the repository root to load the fix, then generate a fresh preview for the affected slide. [Workbench launch instructions](../README.md)
