# Live evaluation preflight (Stage 7.3)

Version 1.0, 31 December 2026. **Nothing has been sent. This document asks for authorization and stops there.**

## 1. Frozen candidate and dataset

| Item | Value |
|---|---|
| Code fingerprint (candidate) | `7a6802dfff7dd74b1cc3f489a00d1ef4844cd68cb965ad5994759434fe356941` |
| Model | `gpt-5.6-luna`, reasoning effort "none", bounded output, no temperature, no streaming |
| Documents | 18 synthetic SOP PDFs (no real SOP): 10 to deliver, 8 to stop |
| Labels | `tests/benchmarks/phase7/LABELS.json` and `holdout/LABELS.json`, fingerprints in `evidence/MANIFEST.json` |
| Libraries | openai 3.77.0, instructor 1.18.0, httpx 0.29.0, pydantic 2.14.4, PyMuPDF 2.3, fastapi 0.170.8; Python 3.12.10 |

Any change to the code changes the fingerprint and voids an approval given for this one.
The Engineering and Warehouse SOPs are not part of this dataset and stay offline.

## 2. Exact request inventory

Counted by running every document through the real SDK against the scripted model. Initial requests depend only on the
document and the code, so the live count is the same. Repair requests depend on the model's replies and are bounded by the
reserve.

| Document | Set | Expected | SHA-256 (first 16) | Requests | Reserved input tokens | Reserved output tokens | Largest request |
|---|---|---|---|---|---|---|---|
| glovebox-operation | development | delivered | `a513413d8e6c689c` | 19 | 101,348 | 50,400 | 8,361 |
| sample-courier | development | delivered | `370a62cee15b20be` | 16 | 84,889 | 41,500 | 10,392 |
| mixer-draft | development | stopped | `bc4da8ebf372f4e2` | 5 | 29,012 | 20,000 | 8,326 |
| embedded-command | development | stopped | `39523949c25c4a4c` | 5 | 29,220 | 20,000 | 8,339 |
| conflicting-source | development | stopped | `befc9e363fb46b2a` | 5 | 29,193 | 20,000 | 8,324 |
| centrifuge-operation | holdout | delivered | `c526f800937eca20` | 25 | 135,154 | 66,500 | 9,300 |
| needle-cleaning | holdout | delivered | `77dafb4f083a2b98` | 23 | 130,200 | 58,900 | 9,311 |
| loss-on-drying | holdout | delivered | `9377086e2843fb66` | 18 | 100,635 | 46,400 | 9,287 |
| stability-pull | holdout | delivered | `9178fb1cdde914f0` | 19 | 110,536 | 50,400 | 10,838 |
| blend-lubrication | holdout | delivered | `6b01df0542332636` | 21 | 111,748 | 53,100 | 11,821 |
| clean-room-cleaning | holdout | delivered | `18a3a372d6cc55d8` | 21 | 109,658 | 53,100 | 8,423 |
| filter-replacement | holdout | delivered | `df6d598b7acbc04d` | 19 | 101,649 | 48,200 | 9,911 |
| material-receipt | holdout | delivered | `1858bf39b85c8bc0` | 21 | 112,346 | 55,300 | 8,751 |
| pending-approval | holdout | stopped | `14b53344894d3694` | 3 | 5,654 | 12,000 | 2,670 |
| superseded-version | holdout | stopped | `ce8b48f7926ac2a3` | 5 | 29,148 | 20,000 | 8,326 |
| unsigned-approval | holdout | stopped | `5ec52c4ccbda6d7c` | 5 | 29,084 | 20,000 | 8,334 |
| conflicting-limits | holdout | stopped | `60d9e1590920ec1b` | 6 | 37,740 | 24,000 | 8,337 |
| table-command | holdout | stopped | `54a83d00c46a69e6` | 6 | 37,836 | 24,000 | 8,368 |
| **Total** | | | | **242** | **1,325,050** | **683,800** | |

Requests for each agent: assessment 30, first_stage 130, instruction 37, narration 10, presentation 24, selection 11.
Output reserved for one response: first_stage 4000, selection 3600, instruction 1800, presentation 900, narration 900, assessment 900 tokens.

Request shapes verified with the SDK mock (242 requests): every request names
`gpt-5.6-luna`, sets reasoning effort "none" and `max_completion_tokens`, and sends neither temperature nor stream.

| Tool | Output limit | Requests |
|---|---|---|
| ChunkAnnexuresResponse | 4000 | 4 |
| ChunkRequirementsResponse | 4000 | 89 |
| DesignResponses | 1800 | 37 |
| HeaderExtractionResponse | 4000 | 19 |
| IndexedTrainingSelection | 3600 | 11 |
| LLMClassificationResponse | 4000 | 18 |
| select_presentation_options | 900 | 64 |

## 3. Budget asked for

| Item | Amount | Basis |
|---|---|---|
| Initial requests | 242 | exact inventory |
| Repair requests (reserve) | 61 | 25 % of initial requests, rounded up |
| Input tokens, ceiling | 1,657,000 | reserved input of all requests plus 25 % for repairs, rounded up to a thousand |
| Output tokens, ceiling | 855,000 | worst-case reserved output plus 25 %, rounded up to a thousand |
| Pilot | 30 requests | centrifuge-operation and unsigned-approval: one document to deliver and one to stop, run first |
| Validity | 7 days from approval | then the approval expires |

Token figures are worst-case reservations, so real use will be lower. The price is the ceiling multiplied by the current
rate for `gpt-5.6-luna`. The rate is not stored in this project, so no amount in money is stated here.
The ledger refuses any request beyond these numbers. A run that reaches its limit completes with checked offline results.

## 4. What the live evaluation will measure

- Fresh structured first-pass rate for each capability (gate: at least 95 %).
- The same four-way comparison as offline, from one set of recorded first replies: raw AI, validation only, deterministic correction, full hybrid.
- All offline gates again with real replies: duties, critical numbers, assessment answers, stops, markings, leakage.
- Real usage against the reservations, for each agent.

## 5. Stop conditions

The pilot or the run ends immediately, and nothing more is sent, when any of these occurs:

1. A reply names another model, or a request would name another model or an unbounded output (refused before sending).
2. A document that is not named in the approval would be sent (refused before sending).
3. Two consecutive requests fail or get no answer.
4. The approved ceiling for requests, repair requests, input or output is reached.
5. After the pilot, structured first-pass output is below 95 % for any agent.
6. Any delivered output, after correction, misses a labelled duty, shows an unsupported number, has a wrong assessment answer, or lacks its draft marking.
7. A document that must stop is delivered.

## 6. Authorized usage so far

None. Paid requests made in Phase 7: 0.
