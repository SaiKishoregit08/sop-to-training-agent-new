# Phase 4 presenter validation

## Audit findings

PowerPoint narration starts with extracted slide text, note text, native table rows, and described visuals. Metadata and citations remain available for review. The approved-package attachment path links eligible requirements by the source digest, requirement ID, section, and page. Each teaching point may reuse a paragraph's evidence ID. The source gate requires complete coverage for that ID and can bind it to multiple spoken passages.

Previously, one model response returned source coverage and delivery findings. Delivery rejection could occur before the source result was established, and manual AI edits skipped the delivery review. The writer also rejected a draft identical to local wording before considering whether direct wording was appropriate. The local checks caught many numeric and control changes, but the presence of the same tokens could miss an incorrect binding, an implied instruction, or an unsupported claim outside the reviewed excerpts. Spoken reordering and broad coverage excerpts could also cause false rejections.

The browser, Streamlit, and synthesis endpoint distinguished reviewed scripts from local fallback, but audio-segment regeneration accepted bounded wording edits on verified scripts and stripped the old proof excerpts. The slide-level Blueprint path could also issue a review receipt for an AI fallback.

## Implementation

- The accuracy gate uses deterministic controls and a dedicated semantic review request. The reviewer receives the candidate, current evidence, and native table structure. It checks every factual passage for support, including statements that are unnecessary for required coverage. It checks action and control relationships, approvals, recipients, exceptions, timing, classification, and records. The server binds the returned evidence IDs and excerpts to the exact spoken wording and checks protected quantities, comparisons, conditions, and sequence.
- Local accuracy checks handle equivalent clock notation, detect reversed explicit triggers, and recognize passive notification phrasing. An explicit conditional permission can express a source prohibition with a prerequisite. The semantic reviewer still checks the prerequisite and its scope. Numbered steps cited to a shared or out-of-order passage can receive one evidence-specific repair, and the final citations still have to establish increasing step positions.
- The delivery gate has independent local checks and its own model request. It considers slide purpose, detail level, wording, and relevant neighboring topics. It checks structure, repetition, metadata and placeholders, spoken sentence length, table framing, and transitions. Brief technical controls can keep necessary wording. The author and manual editor use both gates.
- Approval uses the exact dual-validated text, the selected mode, and the bound deck, slide, source package, description, style, and duration. Explicit source readback can use its own approval path for internal review. Readback edits preserve clause boundaries. Presenter clip regeneration may change voice or speed using the already reviewed wording. Wording changes go through slide review and synthesis again.
- A source failure requests correction of the affected evidence or qualifier. A delivery failure requests a targeted wording revision that preserves validated facts. Each resulting draft goes through both required checks. Single-slide writing permits up to three drafts and batch writing permits two. The source review can retry a malformed response once and repair coverage once on the same draft. Manual edits receive a check without automatic rewriting.

## Status and eligibility

| Status | Meaning |
| --- | --- |
| `SOURCE_VERIFIED` | Accuracy passed and every required fact matches the linked approved Intermediate JSON package. The package is the approved evidence available to this workflow. Original PDF verification remains an ingestion-stage responsibility. |
| `PPTX_GROUNDED_REVIEW_REQUIRED` | Accuracy passed against the uploaded PowerPoint evidence. The script may proceed through explicit internal review when delivery also passes. |
| `BLUEPRINT_GROUNDED_REVIEW_REQUIRED` | Accuracy passed against the uploaded blueprint evidence. The script may proceed through explicit internal review when delivery also passes. |
| `REVIEW_REQUIRED` for accuracy | A complete accuracy decision is unavailable for this candidate. Explicit readback has its own review path. |
| `FAILED` | The candidate failed an accuracy control or source audit. |
| `PASS`, `REVIEW_REQUIRED`, `FAIL` for delivery | The separate presenter gate accepted the wording, lacked a completed decision, or found a delivery issue. |

Draft diagnostics show the failure stage, evidence reason, attempted rewrite, and result for each opt-in captured draft. The plan describes the final text. Preview diagnostics also identify the last attempted AI result, so a local fallback can show why the AI failed while staying visibly separate from a verified presenter script.

## Live verification

The configured OpenAI provider used `gpt-5.6-luna` for authoring, accuracy review, and delivery review. The test used synthetic content. The repeated eight-slide comparison used the same gallery deck as Phase 3.

| Live sample | Written | Independently covered facts | Draft calls | Source review calls | Delivery review calls |
| --- | ---: | ---: | ---: | ---: | ---: |
| First Phase 4 deck run | 7 of 8 | 19 of 21 | 11 | 12 | 9 |
| Second Phase 4 deck run | 8 of 8 | 21 of 21 | 10 | 11 | 9 |

In the first run, the access script passed accuracy once and failed delivery for restating the opening restriction. A subsequent retry added “Then open the case.” The independent accuracy review identified the new instruction and withheld a receipt. The internal preview displayed local fallback. The second run used a script that kept the supervisor's approval prerequisite and the requirement to log authorization before opening.

In the second run, the ordered procedure recovered from a coverage rejection and a delivery rejection. The delivery reviewer identified a redundant final recap. The accepted script used “First, check the case for visible damage. Then place the object inside the case. Finally, record the object name and setup date in the condition log.” Its three required facts passed coverage and its presentation passed delivery.

The separate live accuracy comparison used the manual-edit path. It rejected all 11 deliberately changed scripts, including incorrect units and limits, reversed comparisons, a changed deadline, a missing trigger, an incorrect recipient, a reversed exception, changed alternatives, an unsupported claim, a changed classification, and an omitted action. It accepted all three equivalent rewrites, including a paragraph split into multiple teaching points, a conditional permission expressing a prohibition, and a deadline written in equivalent 12-hour notation.

### False positives

- An early access draft used a positive permission with an explicit prerequisite. The local verifier initially required a negative wording marker even after semantic review. The revised verifier accepts carefully scoped exclusive permission when the independent source review supports the full prerequisite and action. The live equivalent-permission case passed.
- An apparently ordered procedure was rejected when the cited passage positions failed to prove the order. The accuracy gate now requests specific passages for the affected pair once before rejecting. Automated tests exercise recovery with corrected citations and continued rejection of an actually reordered sequence. A follow-up live procedure passed both gates on its first draft. That run had clear citations from the first review.

### False negatives and limits

- The live set of 11 deliberately inaccurate scripts produced zero false negatives. The earlier exploratory deck run nevertheless accepted a table introduction that generalized placement timing beyond the explicit rolling-case instruction. The second run preserved distinct case-to-action pairings with timing in the rolling-case clause. Semantic source review is fallible, and PPTX-only narration remains subject to internal review.
- The accepted table still had a case-by-case rhythm. The distinct capacity, placement, and required-action combinations all needed coverage. These local and model checks can identify obvious column-by-column readback and repetition, while naturalness remains partly subjective.

The local captures include the [first deck run](../output/presenter-phase3/phase4.json), [second deck run](../output/presenter-phase3/phase4-final.json), [procedure follow-up](../output/presenter-phase3/phase4-sequence.json), and [live accuracy and equivalent-rewrite cases](../output/presenter-phase4/accuracy.json).

## Regression verification

| Check | Passed |
| --- | ---: |
| Required `tests/test_powerpoint_voice.py` and `tests/test_presenter_training.py` | 78 |
| Phase 4 tests and additional content understanding, presenter planning, API, schema, pagination, traceability, and video prompt tests | 123 |
| Standalone voice tests | 3 |
| React and Streamlit Playwright checks | 8 |

Regression tests use controlled provider responses to isolate branch behavior. The browser confirmed that a source-accuracy pass combined with a presenter-quality failure blocks approval on an AI edit. API tests confirmed that a changed script cannot reuse a receipt for synthesis, that a verified presenter clip cannot take unchecked wording through segment regeneration, and that an AI Blueprint fallback cannot receive a synthesis receipt. Source-readback tests retain equivalent pacing transitions and reject punctuation changes that can alter clause scope.

`git diff --check` passed. Phase 4 changes cover review, receipts, and eligibility. Kokoro and Piper remain the speech providers.
