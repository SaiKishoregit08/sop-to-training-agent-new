# Phase 1.1 · Training relevance evaluation

**PHASE 1.1 PARTIALLY VERIFIED — OPEN ITEMS DOCUMENTED**

[Interactive report](../output/intelligent-training-engine/phase1_1/run-01/TRAINING_SELECTION_REPORT.html) · [Scores](../output/intelligent-training-engine/phase1_1/run-01/ORIGINAL_VS_IMPROVED_SELECTION.md) · [Readiness](../output/intelligent-training-engine/phase1_1/run-01/PHASE_2_READINESS.md)

## Decision

Keep combined analysis for further shadow evaluation. It used fewer provider requests and was more accurate on each split. Phase 2 remains on hold. Production SOP upload, parsing, eligibility, static prompts, branding, pagination, approval, narration, assessment, Colossyan and APIs retain their existing paths. No company content was submitted to a model.

## What changed

The frozen Phase 1 results showed five incorrect selections plus three losses from annotation validation. A noun label was treated as a binding action, a scope statement was proposed for removal, and three administrative entries were used as lookups. A rejected relationship invalidated both a definition and its record instruction. A proposed actor invalidated a technical row. See ROOT_CAUSE_ANALYSIS.md for the reconstruction and limits on available evidence.

The isolated analyzer retains original source, proposal batches and corrected choices separately. It flags possible noun compounds for grammatical review and protects additional imperative and scope structures. A suspected noun does not cancel a protected fact. This conservative choice leaves a false retention rule on the historical catalogue example. The selector now distinguishes actual optional consultation from document housekeeping. Reason codes replace unrestricted live prose. They constrain the form of the claim but cannot prove its meaning. For example the catalogue was still called an explicit duty. Rejected independent actor, objective and link annotations are logged separately. Unknown actors do not invalidate supported teaching. Conditions, dependency closure, source text and unresolved conflicts remain protected. The source-backed actor for an item need not be the document audience.

Sequential execution requests a profile per group first. Evidence IDs bind concepts, skills and actor quotes to source units. The selector receives local profile entries, bounded global excerpts and linked evidence. The overview uses at most six global entries of at most 240 bytes each. Failed profiles are logged and the original evidence remains available to selection. Client-side checks establish quote provenance, explicit modal roles and selected dependency patterns. They cannot independently validate all proposed concepts, implied duties, approval roles or scope. The global map does not establish complete semantic understanding. Cache identity includes source, grounding, agent instructions, contract, model, strategy and context. Oversized items remain visible in review.

## Actual paired provider results

The first ten historical documents retained their original labels. Five independently written development documents and three untouched mixed holdouts added 64 units. Labels never entered model requests. Direct and concise teaching form one class. Macro F1 averages teaching, lookup and exclusion. Review and missing predictions count as misses. The recorded original live run exists only for the historical split. Original code also ran offline with its controlled provider. Deterministic teaching point membership reproduced all-teach on these cases.

| Split | Teach / lookup / exclude | All teach | Combined correct · macro F1 | Sequential correct · macro F1 |
|---|---|---|---|---|
| Historical | 16 / 4 / 4 | 16/24 | 22/24 · 0.842 | 20/24 · 0.657 |
| Development | 20 / 10 / 10 | 20/40 | 20/40 · 0.544 | 15/40 · 0.344 |
| Fresh | 12 / 6 / 6 | 12/24 | 18/24 · 0.657 | 16/24 · 0.524 |

Phase 1 historical proposals scored 19/24 and reconciled decisions scored 16/24. Combined now clears the historical target. It excluded two historical administrative items correctly and kept all four useful historical references. It still taught the catalogue and used the short routing note as lookup. Sequential excluded one useful historical reference. On fresh documents both strategies taught all twelve required items and correctly excluded four administrative entries. Both also excluded four useful references. Combined selected two of six references correctly, sequential zero. Combined fell short of the 0.85 fresh macro F1 target. See GENERIC_EVALUATION_RESULTS.json for precision, recall, first proposals and final decisions. The small synthetic sets do not establish generalization.

Across 88 labelled units per method the combined run had ten correct and eight incorrect exclusions. Sequential had seven correct and eight incorrect exclusions. None were teaching labels. Each strategy taught 41 of 48 teaching labels and held seven for review. The engine separately flagged 49 items as mandatory including two administrative false positives and missing one teaching flag. Combined taught 41 flagged items including one conservative retention and held eight. Sequential taught 42 including two conservative retentions and held seven. No flagged source was lost or removed. No flagged teaching selection needed a successful repair. A review is not a teaching success. All 176 scored decisions retained their source and protected fact identities.

## Provider and repair evidence

The main OpenAI model resolved to gpt-4o-mini and returned gpt-4o-mini-2024-07-18. Narration has a separate OPENAI_MODEL override. See EFFECTIVE_MODEL_CONFIGURATION.md. Temperature was zero. The run paused after four validation failures at request 38 and resumed against the same ledger. Instructor normalized the requested strict setting to its regular tool mode. Both methods in each pair used the same adapter settings. The original failed multi-group pair remains in the development denominator. Its recheck and one role consistency repeat are separate. Both repeats matched final role-case dispositions.

| Including rechecks and repeats | HTTP | Input | Output | Total | Summed request time |
|---|---|---|---|---|---|
| Combined | 25 | 36,226 | 5,849 | 42,075 | 84.9 s |
| Sequential | 47 | 62,445 | 8,739 | 71,184 | 135.4 s |

72 requests consumed 249,125 estimated input and 102,120 reserved output tokens. Actual reported usage was 98,671 input and 14,588 output. Ten calls failed structured processing. Usage was available even on failures. No hidden retries were observed. The provider did not supply a dollar price. The budget is closed.

Of six transmitted repairs, two multi-group attempts failed parsing. Four targeted fresh requests covered 16 decisions across both methods. Six finished correct. Both methods recovered two missing administrative decisions but misclassified two missing lookups. A combined repair recovered two lookups while changing two correct administrative proposals to references. Sequential left that group in review. The original per-method first scores were 16/24 each on fresh data. The application attempted further repairs that the transport rejected locally. LIVE_REPAIR_RESULTS.json distinguishes submissions on the scored splits. The role and link regressions test independent false positives offline. Raw audit arrays are authoritative for first attempts. In the initial captures a missing proposal later filled by repair could appear as proposed. Final code and report derive first attempts separately. Offline replay reproduced all 196 final dispositions across 40 live captures.

The two-group case preserved the later exception and definition edges through source checks. The definition use shared a group with the definition on this live case. Earlier definition use across distant groups was verified in controlled tests. Model validation failures prevent a claim of reliable live multi-group understanding.

## Offline and compatibility evidence

The six unchanged scale fixtures passed production prompt byte checks and shadow accounting. The 150-page fixture preserved 593 eligible requirements, 580 station duties and 595 evidence units including annexures. All 594 protected units were selected in controlled mode. A 182-unit mixed case used 23 groups with 62 selections, 60 references and 60 exclusions scripted to test orchestration. Recovery reused 45 cached calls and repeated one failed group. No relevance conclusion follows from scripted labels.

The Engineering and Warehouse sample checks preserved 21 and 24 deterministic slides. All 75 API and artifact comparisons passed. The original Phase 1 manifest verified 392 files. The report browser check matched 460 rows across 44 captures, including repeats and controlled samples. Aggregate report counts therefore differ from the primary paired scores. See REGRESSION_TEST_RESULTS.txt.

## Local commands

Use PowerShell from the repository root. Choose new output directories. The report contains original text and should stay local. These controlled commands used the sample packages, an offline inventory and a PDF with a manually confirmed category. The PDF path uses existing first-stage ingestion and grounding with offline classification. Draft review is explicit. No production prompt is generated by the utility.

```powershell
$python = ".\.venv\Scripts\python.exe"
$run = "output/intelligent-training-engine/phase1_1/run-01"
& $python -B -m tests.benchmarks.phase11_review output/review-samples --samples --both
& $python -B -m tests.benchmarks.phase11_review output/review-json --source "$run/after/SOP_ENG_047(T05-07)/inventory.json" --draft-review
& $python -B -m tests.benchmarks.phase11_review output/review-pdf --source "samples/input_sops/SOP_ENG_047(T05-07).pdf" --category T05-07 --draft-review
& $python -B -m tests.benchmarks.phase11_review output/review-copy --report "$run/paired" "$run/samples"
& $python -B -m tests.benchmarks.phase11_replay $run
node tests/benchmarks/phase11_browser.cjs $run
```

The following records the paid synthetic workflow. It requires a fresh authorization and a new run folder. The resume form was used once after an interrupted run and charges previous requests against the same caps. Do not run against the sealed folder. The final adapter uses standard tools, so a fresh run may differ.

```powershell
& $python -B -m tests.benchmarks.phase11_live $newRun --consent
& $python -B -m tests.benchmarks.phase11_live $newRun --consent --resume
```

The following existing-sample live CLI syntax was tested with a substituted local provider only. Execution against a real model would transmit company evidence and requires separate permission and newly approved limits. The numbers illustrate the tested syntax and confer no permission.

```powershell
& $python -B -m tests.benchmarks.phase11_review output/review-live --samples --both --live --consent --limits 72 400000 108000
```

Offline scoring uses the frozen original package under baseline/phase1, recorded inputs and decisions. The scale runner expects original Phase 0.1 artifacts. The evidence run is local and preserved without a commit.
