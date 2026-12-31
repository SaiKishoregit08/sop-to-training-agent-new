# Presenter narration review

## Root causes before the change

| Path | Behavior and consequence |
| --- | --- |
| PowerPoint extraction | `read_presentation()` sorts shapes by exact top then left coordinates. A two-column slide can interleave independent text boxes. Metadata filtering recognizes conventional document-control formats and generated shape names, but standalone section labels, decorated headers and generic document IDs can reach the writer as instructions. |
| Local PowerPoint narration | `_guided_script()` renders each surviving text item, formats each table row separately and concatenates the results. The generic table branch speaks labels literally. `_local_wording()` adds a transition based on slide parity and the next title, even when the titles have little relation. Empty, administrative and undescribed visual slides can feed system placeholders to TTS. |
| PowerPoint AI narration | The default is deterministic. AI starts only with provider configuration and explicit consent. It receives the full mechanical draft and compares the entire candidate's digits against that draft before independent review. This can reject removal of source metadata or display-only numbering. A rejected draft can produce the same long local reading. The reviewer receives facts but does not always have the structured relationships that make coverage easier to prove. |
| Blueprint narration | The external blueprint branch builds templated scripts per element by default. It adds document identifiers to the cover and speaks missing-content messages. Its separate rewrite and edit gate primarily checks numeric tokens. The synthesis call can regenerate wording after preview instead of rendering the exact reviewed script. |
| Review and synthesis | The PowerPoint API already separates preview from audio and binds AI-reviewed wording to the source. Streamlit exposes this but lacks a per-slide approval record. Blueprint approval and evidence traceability differ from verification against an original SOP. TTS and audio packaging are downstream from these issues. |

## Implementation

- PowerPoint and slide-level Blueprint narration use the same `PresenterScriptGenerator`. It receives the cleaned topic, adjacent objectives, evidence and citations, content types, visual descriptions, style, and a suggested word budget. The writer and reviewer receive structured evidence. The writer no longer receives the old mechanical script.
- Extracted captions, notes, text boxes, table rows, and supplied Blueprint elements stay linked to their evidence. Document metadata remains available for audit. Nearby shapes read left to right where they align, and a contiguous set of explicitly numbered steps follows its numbered order. Source columns and parenthetical section/page labels remain available as references.
- An independent review checks coverage with quotes from the generated script. Local checks enforce exact quantitative bounds and units, named deadline and actor preservation, meaningful conjunctions, stated roles and recipients, and explicit step order. Draft failures retry once. Unsafe wording falls back to the source-preserving script. Unreadable slides stay silent. Visual-only descriptions supplied by a reviewer or present in the evidence are used directly.
- The AI review permits supported changes in wording. For example, “inspect before recording” and “once you have examined it, enter the reading” can express the same sequence. Recipient order, record-name phrasing, and equivalent numeric forms such as “8 bar” and “eight bar” can also vary. The checker still rejects changed deadlines, comparisons, units, recipients, obligations, and named records.
- Streamlit exposes the script, core slide content, length, estimated duration, source review status, and model activity. It supports a separate review and approval for each PowerPoint slide. Blueprint previews can pass signed script receipts to synthesis so that approved wording goes to the provider without another model call.
- For PPTX, upload now loads the outline only. React and Streamlit generate and validate the selected slide, then wait for a review action before the next-slide button becomes available. A rejected draft is corrected on that slide, with a maximum of three drafting attempts. The AI workflow displays a script once it passes review. Existing bulk endpoints remain compatible for integrations.
- Ordinary PowerPoint decks remain `PPTX_GROUNDED_REVIEW_REQUIRED`. Blueprint references support traceability and produce `BLUEPRINT_GROUNDED_REVIEW_REQUIRED`. `SOURCE_VERIFIED` requires independently reviewed wording with all spoken facts backed by the linked, approved SOP. It is a source check for the script, not approval to release it. Empty or blocked narration has `VALIDATION_FAILED`.

## Before and after

| Synthetic slide | Before | After |
| --- | --- | --- |
| Technical cover | Read the learning-objective label and the section/page reference with the topic. | “In this training, you'll learn to verify the reference gauge before recording the inspection.” The document identifiers stay in the audit view. |
| Technical limits | “For Reference pressure, limit is ≤ 4 bar; If the pressure exceeds the limit, isolate the gauge.” | “For reference pressure, the limit is at most 4 bar. If the pressure exceeds the limit, isolate the gauge.” The related stabilization and record instructions follow with their original controls. |
| Customer handoff | Read definition and responsibility statements as separate source lines. | A single explanation introduces ownership and customer context, then identifies the account lead's handoff-log duty before the meeting closes. A missed owner in the Friday escalation condition triggered a fallback. |
| Undescribed visual | “Refer to the visual on this slide. Its details are pending review.” | The preview flags the missing description. The slide contributes no audio or spoken validation message. |

The review used three original synthetic decks with nine slides covering technical controls, procedural order, responsibility, safety, business handoffs, tables, metadata, visual descriptions, and unreadable content. Existing tests cover approved SOP evidence and receipt binding. The local Engineering regression used the existing 11-slide presentation and earlier script export without sending either to the model. Visual placeholders fell from 8 to 0, spoken section/page labels from 3 to 0, and 10 slides retained supported narration.

`output/presenter-review/synthetic-comparison.json` pairs each old script and extracted evidence with its new preview, AI wording when accepted, findings, duration, metrics, and model calls. The local Engineering output is `output/presenter-review/engineering-local-regression.json` and contains internal training content.

## Model activity and qualitative review

The final synthetic comparison used the configured `gpt-4o-mini` model. The retained attempts made 10 drafting calls and 9 independent source-review calls. Four slides used accepted AI narration. Three used local narration after rejection. One used the supplied visual description without calling the model, and one with no reliable instructional content was withheld.

The clearest rewritten slide was the gauge verification sequence. It uses “First, verify the gauge identifier. Next, confirm the reference connection” and then puts reading and sign-off in order. It takes about 18 seconds. The safety explanation preserved the floor supervisor's duty, the unsafe-move response, and the exception to returning a cart to service. It still repeated some of the supervisor point. The business introduction connected ownership to the handoff, with some duplicated wording. The accepted scripts ranged from about 10 to 30 seconds. The qualification-heavy gauge table stayed in the local path when the model did not retain the comparison. The local version couples each limit with its response or record requirement.

Earlier live attempts exposed invented rationales and generic introductions. Direct description-only narration and stronger actor, step-order, rationale, and brevity checks addressed the specific failures observed in those attempts. The latest samples are clearer on the procedure and in the comparison table. Consistent presenter quality across decks remains open, especially when the model falls back or repeats parts of the lesson. A trainer should review scripts in context before use.

## Audio compatibility

The voice model selection, Kokoro and Piper synthesis implementations, pronunciation normalization, segment assembly, file encoders, timing manifests, and ZIP builder retain their existing paths. The updated planner passes only supported script text to them. Tests exercised Kokoro ONNX with real WAV synthesis and Piper with real WAV, MP3, timing, and ZIP output. Browser coverage included PowerPoint, Blueprint, plain text, and Narration JSON audio, per-slide regeneration, and script downloads.

The full Python suite passed 608 tests during implementation. The focused presenter tests were rerun after the final grounding changes. All six React and Streamlit browser checks and all three standalone voice checks passed. The synthetic API checks reject comparator, unit, deadline, action, sequence, role, exception, and trigger changes.

## Limitations

- Slide geometry and native text cannot establish every chart, drawing, diagram, or reading order. The workflow does not infer unseen relationships. It exposes unsupported visuals for review.
- Local fallback uses bounded source-preserving wording. It can sound closer to the source than a successful AI rewrite, particularly for dense or irregular tables.
- The model can still repeat an introduction, use mechanical wording, or propose an unsupported link. Structured review and local checks reduce these errors but do not establish unrestricted semantic equivalence. Employee-facing material still needs trainer and, where applicable, SME/QA review.
- The slide-level Blueprint workflow defaults to one script per slide. The explicit element setting remains available for integrations that use element-based segments. Its legacy template and edit path do not provide the depth of the slide-level presenter workflow.
