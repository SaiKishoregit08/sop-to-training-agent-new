# Phase 10G0 live model evaluation

**Disposition** REVIEW REQUIRED · **Evaluation date** 10 December 2026

The configured OpenAI endpoint was authorized to receive the ten selected source-derived fact sets. Both passes used the configured `gpt-4o-mini` alias. OpenAI reported `gpt-4o-mini-2024-07-18` in the returned completion metadata. The original Phase 10G0 prompt and a blinded coverage follow-up ran as separate experiments. The original outcome and the follow-up are retained even where a proposal was rejected.

## What the model received

The driver reuses the existing approved-source OperationalFactGraph, Instructor client, Pydantic intent contract and native PowerPoint renderer. It binds the original ENG-047 and WH-082 PDF digests to the pinned Phase 10F teaching plan, strict grounding certificate, visible crosswalk and actual rendered slide images. The chosen topics span 12 distinct source requirements, 142 typed fact records and nine explicit source edges. Each accepted representation must preserve the complete selected witness set. The actual Phase 10F control continues to show whole slides, including any surrounding context.

The prompts carry exact source blocks, fact IDs, supported semantic relation IDs, the same visual-type catalog and the objective. Archived replay choices, actual Phase 10F designs and expected visual types are absent from the prompts. The follow-up adds the exact required ID arrays in a single field and clarifies universal eligibility constraints. It supplies neither a topic-specific visual target nor model feedback about a particular first-pass decision.

| Held-out topic | Exact source | Actual Phase 10F comparison |
| --- | --- | --- |
| Cleanroom receipt and pass-box handling | WH-082 §7.2.1 p. 4, `M04-REQ-004`. The exact paragraph retains clean-side scope, the alternative door, the second verification, the receiving trolley and the transfer window. | WH slide 14 |
| Cold-chain excursion escalation | WH-082 §7.4 p. 5, `M06-REQ-004`. The arrival logger review, scoped range and duration, alternative threshold, quarantine and QA review remain separate source witnesses. | WH slide 16 |
| Idle status and return to service | ENG-047 §7.4 p. 5, `M06-REQ-002`. The exact approved idle status and interval exemption stay with the Annual PM and QA clearance before return. | ENG slide 24 |

## Original prompt

Ten genuine responses returned ten completion IDs and reported **16,145 input tokens** and **1,145 output tokens**. Provider calls took **20.013 seconds** in total. All ten proposed designs were held. Eight omitted required fact IDs. Two selected document zoom without a certified image. Other holds included an emphasis request on a non-hero layout and hero requests incompatible with the scoped quantity or trigger. The exact-source fixed panel remains visible as the verified fallback for each topic. The renderer published zero live-selected decks from this pass. [Provider evidence](../samples/output/phase10g0_live_evaluation/runs/3148ea5aa8cd4352b56c1ded501ebc84/PROVIDER_INVOCATION_REPORT.json) · [Rejected intents](../samples/output/phase10g0_live_evaluation/runs/3148ea5aa8cd4352b56c1ded501ebc84/REJECTED_INTENTS.json) · [Original blinded prompts](../samples/output/phase10g0_live_evaluation/runs/3148ea5aa8cd4352b56c1ded501ebc84/BLINDED_PROMPTS.json)

Provider payload capture keeps recognized structured fields and source IDs. Free-form rationale, unexpected fields, unfamiliar identifiers and malformed content are redacted. Account credential values and raw provider exception messages are absent from the artifacts.

## Blinded follow-up

The two saved payload sets contain identical source blocks, facts, edges and visual-type catalogs. The follow-up adds the source ID arrays as literal fields to copy and clarifies general format eligibility. Complete coverage rose from **2/10 to 10/10** proposed ID sets. The first pass omitted 90 required fact references. The follow-up omitted zero.

| Metric | Original prompt | Explicit coverage follow-up |
| --- | ---: | ---: |
| Live responses with distinct completion IDs | 10 | 10 |
| Input tokens reported | 16,145 | 19,126 |
| Output tokens reported | 1,145 | 1,703 |
| Cumulative call latency | 20.013 s | 24.427 s |
| Median call latency | 1.574 s | 1.889 s |
| End-to-end elapsed time | 47.664 s | 188.492 s |
| Proposals accepted and rendered | 0 | 9 |
| Held-out cases accepted and rendered | 0 of 3 | 3 of 3 |

The numbers use the last completion reported for each case. The API did not return a billed amount. No chart was proposed live. The rejected chart and false-relationship cases were separately exercised in the offline regression tests. The archived offline replay is listed as its own origin and served only as a comparison. [Follow-up provider evidence and case latencies](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/PROVIDER_INVOCATION_REPORT.json) · [Redacted structured responses](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/RAW_STRUCTURED_PROPOSALS_REDACTED.json) · [Follow-up blinded prompts](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/BLINDED_PROMPTS.json)

The accepted results retain **130 of 130 required fact records for their 11 requirements** across nine native editable PPTX files. The remaining controlled-room-temperature requirement retains all 12 of its required fact records in the independently verified fixed fallback. The live temperature hero requested two separate emphasis facts. The scope gate requires a single certified expression for a hero, and the existing Phase 10F table preserves the entire range. The live arm contains nine native connectors and uses an 18 pt critical body-text minimum. Four accepted model selections use the same exact-source layout as the fixed control. The accepted review files were rendered and verified with LibreOffice. [Gate decisions](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/INTENT_DECISIONS.json) · [Source fidelity and native locations](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/SOURCE_FIDELITY_VALIDATION.json) · [Fixed-template PowerPoint](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/A_FIXED/A_FIXED.pptx)

## Comparison with actual Phase 10F slides

The engineering review treated a redesign as better when the same source instruction gained a clearer order, applicability grouping or response hierarchy. It compared actual whole Phase 10F slides and gave no credit for merely isolating a smaller slice. Six live slides changed organization relative to Phase 10F, and **three of the ten topics were both structurally different and better organized**. All three preserved verified source relationships and added an instructional reading path. Two were held-out cases. Human teaching ratings, comprehension and SME/QA approval remain unassessed.

| Topic | Phase 10F | Published live selection | Engineering observation | A/B/C contact sheet |
| --- | --- | --- | --- | --- |
| Failed trial handover | ENG 17 | Condition/response | Changed grouping, weaker hierarchy. Phase 10F isolates the immediate action, equipment tag and notification. The live slide folds those into one paragraph. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/eng-interlock.png) |
| Damaged container | WH 24 | Condition/response | Same teaching structure. Both use two prose boxes and one connector. Live response text still has a long-block finding. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/wh-damage.png) |
| Exterior material airlock | WH 13 | Connected process | **Better organized.** The original instruction becomes four editable steps. The locked-inner-door prerequisite and minimum wait stay with their respective actions. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/wh-mal.png) |
| Manual lifting and heavy containers | WH 9 | Exact prose | Changed organization, weaker value prominence. Phase 10F visually distinguishes the single-operator limit from the heavy-container alternatives and shows the applicable comparators. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/wh-lift.png) |
| Tool count and reconciliation | ENG 10, 14 | Exact prose | Changed organization, weaker procedure cues. The live panels keep both checkpoints visible, but the second compresses a verified three-step flow into one paragraph. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/eng-count.png) |
| Controlled room temperature | WH 19 | Held, exact-source fallback | The Phase 10F table keeps the full range, applicable materials and monitoring together. It suits lookup, but the single teaching target competes with adjacent rows. No valid live alternative was available. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/wh-crt.png) |
| Single-batch rule and dispatch exception | WH 23 | Exact prose | The original and live slides both separate the rule and exception into two prose bands. The exact exception remains dense and all qualifiers are retained. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/wh-exception.png) |
| Cleanroom receipt and pass-box handling | WH 14 | Connected process | **Better organized.** Four ordered steps replace one paragraph. The second verification and the clock starting at airlock entry remain explicit. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/wh-receipt-unseen.png) |
| Cold-chain excursion escalation | WH 16 | Condition/response with separate arrival review | **Better organized.** The arrival review remains independent, and only the verified temperature-and-duration condition connects to quarantine and QA review. Both alternatives remain visible. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/wh-excursion-unseen.png) |
| Idle status and return to service | ENG 24 | Exact prose | The selected rule remains a single paragraph. Removing neighboring content does not improve the hierarchy between the exemption and the two return requirements. | [Compare](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/COMPARISONS/eng-idle-unseen.png) |

Three of the seven familiar cases matched the archived replay's visual type in the follow-up. The live and replay both chose a condition/response for the two existing Phase 10F decisions and a process for exterior MAL transfer. The live model chose prose for lifting, tool count and dispatch instead of the replay's hero, checklist and matrix. The replay used a matrix for controlled room temperature. [Machine comparison of the three arms and archived replay](../samples/output/phase10g0_live_evaluation/runs/9cb22370c02940088306cf8298c62d7c/DESIGN_COMPARISON.json)

Both manifests verified all **1,194 protected Phase 9, Phase 10F and offline pilot files**. The new files are isolated under `samples/output/phase10g0_live_evaluation`. [Current run and deck hashes](../samples/output/phase10g0_live_evaluation/CURRENT_RUN.json) · [Editable deck index](../samples/output/phase10g0_live_evaluation/EDITABLE_DECKS.md)

All **462 offline regression tests passed**, including 37 focused Phase 10G0 tests. They cover the consent gate, redaction, blinded holdouts, unsupported charts, altered evidence, false relationships, rejected partial-range emphasis and native object validation. The live evaluation used the separate runner and produced completion IDs and measured provider usage. [Regression results](../samples/output/phase10g0_live_evaluation/REGRESSION_TEST_RESULTS.txt)

## Recommendation

Prioritize **option 1, improve semantic decomposition**. Separate complete coverage bookkeeping from visual selection and keep explicit source roles, distinct obligations, quantity scopes and verified edges addressable. The original prompt's failures and the follow-up's three improvements both support this. The tested held-out examples were pre-certified and segmented before transmission, so the result demonstrates format selection on unfamiliar, structured evidence. Autonomous decomposition of unfamiliar SOP paragraphs still needs its own evaluation.

Work on **option 3, improve layout and component design**, next. Improve response hierarchy, keep unit/condition prominence attached to the complete scope, and reserve technical tables for meaningful lookup or comparison. Retain the current visual grammar and use rendered-slide vision critique after the fidelity and layout issues are addressed. **Phase 10G1 integration should wait** for a larger blinded comparison, stronger performance against Phase 10F and independent trainer and SME review.
