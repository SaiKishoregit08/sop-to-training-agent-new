# Phase 1.2B · Controlled Luna evaluation

**Decision D. Luna improved selection. Model and validation limitations remain.**

[Interactive decisions](../output/intelligent-training-engine/phase1_2b/run-01/TRAINING_SELECTION_REPORT.html) · [Model comparison](../output/intelligent-training-engine/phase1_2b/run-01/MODEL_COMPARISON.json) · [Failure analysis](../output/intelligent-training-engine/phase1_2b/run-01/VALIDATION_FAILURE_ANALYSIS.md) · [Configuration and compatibility](../output/intelligent-training-engine/phase1_2b/run-01/MODEL_CONFIGURATION_REPORT.md)

The provider returned gpt-5.6-luna on every successful HTTP submission. Only combined synthetic evaluation was authorized. The first three calls returned HTTP 400. The working evaluation adapter omitted temperature, used max_completion_tokens=900 and set reasoning_effort to none. Production integration and voice were verified by configuration inspection only. Their request compatibility remains unverified.

## Frozen comparison

| Set | Mini raw | Luna raw | Mini final | Luna final | Mini / Luna final macro F1 |
|---|---|---|---|---|---|
| Historical | 16/24 | 20/24 | 18/24 | 19/24 | 0.720 / 0.905 |
| Development | 27/40 | 32/40 | 16/40 | 30/40 | 0.418 / 0.852 |
| Previous holdout | 20/24 | 18/24 | 12/24 | 20/24 | 0.486 / 0.859 |
| Independent | 29/64 | 49/64 | 18/64 | 49/64 | 0.295 / 0.863 |
| Primary total | 92/152 | 119/152 | 64/152 | 118/152 | 0.433 / 0.870 |

The three teaching, lookup and exclusion classes contribute equally to macro F1. Accuracy includes three intentionally unresolved labels. Missing proposals count as misses. Raw scores include salvageable partial responses. The 64-unit independent set has 29 teaching, 16 reference, 16 exclusion and three review labels. Its Luna teaching precision and recall were 20/21 and 20/29, reference precision and recall 12/12 and 12/16, and exclusion precision and recall 14/14 and 14/16. The independent macro F1 and exclusion precision targets passed. Reference recall and 19/24 historical accuracy fell short.

Across 152 units Luna improved teaching recall from 48/77 to 59/77, reference recall from 2/36 to 30/36 and exclusion precision from 11/15 to 26/26. Reviews dropped from 86 to 36. All 78 guarded units were retained, 57 taught and 21 held. No mandatory exclusion occurred. The two runs differ in repair allocation, model-specific parameters and the preexisting Phase 1.2 offline follow-up fixes. The comparison cannot isolate a pure model effect. No new prompts, schemas, eligibility or reconciliation changes were made.

## Reliability and cost

Initial structured parsing on the same 42 primary groups was 33/42 for mini and 30/42 for Luna. Including repeats, mini parsed 34/44 and Luna 31/43, below 95%. The final repeat group was blocked at the authorized ceiling. All 42 primary groups ran. The HTML and Markdown include 160 rows, of which eight belong to the partial repeat and are excluded from primary scores.

Mini used 52 calls, 84,705 input and 10,511 output tokens, with 185.3 seconds summed request duration. Luna used 60 calls including three compatibility errors, 43 initial calls and 14 repairs. The 57 successful HTTP responses reported 97,214 input and 11,879 output tokens. Rejected calls had unknown usage. Summed request duration was 149.3 seconds. The meter reserved 247,368 estimated input and 54,000 maximum output tokens within the approved limits. No verified monetary pricing was available.

The four cohorts received two, four, four and four Luna repair calls respectively. The prior mini run used six, two, zero and zero. See [usage](../output/intelligent-training-engine/phase1_2b/run-01/PROVIDER_USAGE_REPORT.json). Mini and Luna independently exposed 32 and 25 missing initial proposals. First-pass schema reliability regressed even as item-level selection improved.

## Verification

All prior manifest hashes and 27 synthetic package, inventory, label and group comparisons passed. 180 focused tests and git diff --check passed. A local Edge test verified 160 rows, disposition filters, source search and Markdown totals. No production files changed in this phase. The complete production suite was not rerun. No company documents were sent. No Phase 1.3 or Phase 2 work was started. No commit or push was made.
