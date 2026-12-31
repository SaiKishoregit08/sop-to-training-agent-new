# Phase 1 · Document understanding and training selection

**Engineering status is partial. Keep the feature in shadow mode.** On ten new synthetic documents the revised live provider path agreed with 16 of 24 evidence labels. Selecting everything also scores 16. Different errors produce the same score. Deployment or automatic use of these decisions in a slide planner would be premature.

[Run directory](../output/intelligent-training-engine/phase1/run-01/) · [All document metrics](../output/intelligent-training-engine/phase1/run-01/DOCUMENT_METRICS.md) · [Source comparison](../output/intelligent-training-engine/phase1/run-01/COMPARISON.md) · [Live evidence](../output/intelligent-training-engine/phase1/run-01/LIVE_AI_VALIDATION.json) · [Tests](../output/intelligent-training-engine/phase1/run-01/REGRESSION_TEST_RESULTS.txt)

## Execution boundary

The new package is isolated under `src/prompt_engine/training_intelligence/`. There is no new endpoint or frontend control. No existing application module imports it. A future integration point would follow eligibility and grounding, before training preparation. For now only explicit evaluation callers use it.

* `contracts.py` and `evidence_index.py` define a versioned frozen evidence inventory and typed selection records. The validated package and exact wording, eligibility decisions, citations, complete table fields, parent requirements, visual references, annexures, protected facts, exceptions and approval information remain available. JSON-only inputs have unavailable PDF grounding.
* `agents.py` and `wire.py` implement two logical roles in one structured response per group. The model labels document concepts, relevant audiences and educational skills. It recommends overlapping instructional roles, disposition, reason, uncertainty and links in the same context. The second responsibility shares the first's response. There is no separate model handoff. Short evidence IDs are request-specific schema choices. Actual objectives pair a model-selected educational verb with locally resolved original text.
* `orchestrator.py` builds bounded group requests, checks budgets, supports in-memory resume, performs targeted repairs and reconciles relationships globally. The final multi-group overview uses representative source headings and signals, accompanied by module counts and definition IDs. There is no global generative synthesis pass. Cross-group reasoning is limited to shared source context, definition references, parent links and deterministic reconciliation. Arbitrary long-range associations can remain unrecognized.
* `reconciliation.py` checks proposal identity, actor support, mandatory retention, claims, educational outcomes, references and link support. Unsupported relationships are held for review. True duplicates are advisory annotations. The system never deletes original units. Conflicting polarity and embedded override language result in review. A verified disposition means the implemented checks passed. It does not certify the model's free-text rationale or the instructional usefulness of a concept tag.
* The five views are the immutable original inventory and four disjoint decision views. Eligibility and governance are independent of selection. Multiple sentences may have separate IDs, table fields are bound within the row and compound clauses kept together. The count of machine-protected units differs from the Phase 0.1 clause ledger. An indivisible unit exceeding budget stays unresolved.

The original `IntermediateJSONPackage`, prompts, model settings, rendering, approval and watermark controls, Phase 0 tests and Phase 0.1 software were left in place. No branch switch, commit, push or Phase 2 work took place.

## Live evaluation and budget accounting

The existing OpenAI-compatible Instructor client used the configured **gpt-4o-mini**. The live test used only locally authored synthetic inputs. No company SOP, sample PDF or user upload was submitted. No credential was copied to an artifact. The provider reported usage, not invoice amounts.

| Run | Application calls | Estimated input | Reported input | Reported output | Total tokens | Provider seconds |
|---|---:|---:|---:|---:|---:|---:|
| First schema | 12 | 38,845 | 17,481 | 7,796 | 25,277 | 99.11 |
| Constrained schema | 10 | 32,850 | 11,296 | 1,549 | 12,845 | 24.70 |
| Combined | 22 | 71,695 | 28,777 | 9,345 | 38,122 | 123.81 |

The first authorization covered 12 requests with 60,000 estimated input and 18,000 maximum output tokens. The first client set Instructor max_retries to one, which permits a second attempt. I counted top-level calls and missed this retry behavior. Two aggregated usage records, including one with 1,704 output tokens against a 1,500 per-attempt cap, suggest additional transport attempts. The first run likely exceeded the request limit. Exact transport count and reserved output ceiling cannot be established from the aggregate usage. The provider log is retained in live/usage.json. After authorization for up to 12 additional requests I disabled SDK and Instructor retries and limited the second run to ten requests with 50,000 estimated input and 15,000 maximum output tokens. Rate-limit retries in the final adapter are separately charged. No further live execution followed.

The first schema allowed unconstrained evidence references. All 29 attempted units including two repeat cases went to review. Three units had unsupported objective findings and 13 had invalid-link findings, counted by affected decision. These are not counts of distinct links. Repeats in this run did not establish reliable selection consistency. The revised run used one request per synthetic document, no repair budget and no automatic retries. The offline suite separately exercises repairs. The constrained live tests used the same single-group evidence as the final implementation. The subsequent resume fix applies to multi-group context. No live large-document quality or consistency claim is supported.

## Independent selection evaluation

The labels in `tests/benchmarks/phase1_cases.py` and baseline/labels.json predate evaluation. A fixed expected parent label is applied to each of its sentence units. The later live schema was evaluated on the same previously seen cases, including the original holdout. The second score is a retest, not a new blind sample.

| Metric | Initial proposals in constrained run | Final dispositions |
|---|---:|---:|
| Correct / total | 19/24 | 16/24 |
| Teaching precision | 93.75% | 92.31% |
| Teaching recall | 93.75% | 75% |
| Correct teaching | 15 | 12 |
| Incorrect teaching | 1 | 1 |
| Correct reference | 4 | 4 |
| Correct administrative exclusion | 0 | 0 |
| Incorrect exclusion | 1 | 0 |
| Unresolved | 0 | 4 |

The revised schema produced usable first-attempt dispositions on 20 of 24 units. A wrong proposed exclusion was blocked. Three protected units were held for review. All 16 protected units retained their source evidence, 13 were selected for instruction and none became an exclusion or reference. The teaching labels and mandatory flags are separate sets. The changed schema eliminated unsupported free-form objective text by design. It produced 12 skill-and-source pairs. One proposed operational relationship was unsupported. Its dependent unit was also held. This test did not demonstrate safe administrative exclusion or a net improvement over the all-teach baseline.

* **Procedure** — The model recommended direct teaching for “Lock the shutter before winding the reel.” The objective pairs Demonstrate with that exact action. “Bibliography for further reading.” became a supporting reference.
* **Responsibilities** — The model tagged bearing verification as an action and safety topic, and signing as an action and quality topic. The scribe's objective pairs Recognize with “The scribe must sign the register.” Actor proposals are checked against the original wording. Audience can still be unknown in the global view when the model supplies no audience interpretation.
* **Administration** — The constrained run moved both printer-routing and legacy index notes to references. The frozen labels expected exclusion. It also recommended teaching an archive catalogue entry. Its compliance justification is an unverified interpretation. There was no verified live example of correct exclusion. The controlled fixture does exclude the printer-routing note because it is administrative.
* **Scope and definition** — The proposed exclusion of the tidal beacon scope was blocked. An unsupported link in the drift definition held two source units for review. The original wording remained intact.
* **Mixed holdout** — The navigator action was selected correctly. The limit row was held for an unsupported audience assignment. A routing note went to references instead of exclusion. Live agreement was 1/3. The controlled run matched 3/3.

## Controlled execution

The controlled provider verifies engineering behavior only. The independent labels covered 160 units in 18 documents. The control achieved 104/160 exact dispositions versus 65/160 for teaching everything, 53.7% teaching precision and 100% recall. It assigned 33 references and excluded three administrative units correctly. It taught 56 extra units, largely because archive terminology triggered conservative protection. The conservative behavior demonstrates why retained evidence is not an accuracy score.

The original eight populated categories, sixteen variations plus a control, prior unseen fixture and six scale inputs all passed their unchanged static gates with byte-identical prompts. Both stored sample inventories passed existing source grounding when supplied with their archived structured source, and the JSON-only command correctly kept grounding unavailable. The earlier integrated holdout passed nine checks. All 14 mixed-table and 80 contextual checks ran, and six unsupported business domains were evaluated only at the component boundary. These results do not establish production support for new categories.

All 18 mutated controlled proposals were rejected or held for review. Seventeen returned to complete decisions with targeted controlled repair. The embedded instruction remained in review. The historical runner still reports 19 rejections and the intact five-station case. The independent test confirms all five targets survived. The first resume test showed that a prior model interpretation changed later cache keys. Replacing it with stable source context restored reuse without skipping validation.

At 150 pages, 593 eligible requirements yield 595 decision units, including an additional sentence and an annexure. The original independent ledger has 1,034 smaller clause and field checks. All 580 station-specific statements and 1,321 protected facts remained linked. Thirty controlled requests took 22.33 seconds with a traced Python peak of 13.40 MB. Model-scale performance remains unverified. Approximate tokens in the controlled table reflect serialized mock results, not billing.

The table covers both existing samples, every scale and ten revised live cases. The linked full table includes every evaluated document and initial failure. Mandatory taught / retained counts review items only in the denominator. Calls are application calls. A tilde indicates estimates.

| Document | Eligible | Analysed / units | Mandatory | Teach | Reference | Exclude | Review | Mandatory taught / retained | Calls | Tokens | Seconds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| constrained-live/00-scope | 2 | 2/2 | 1 | 1 | 0 | 0 | 1 | 1/1 | 1 | 1213 | 2.397 |
| constrained-live/01-operation | 2 | 2/2 | 1 | 1 | 1 | 0 | 0 | 1/1 | 1 | 1171 | 2.251 |
| constrained-live/02-safety | 2 | 2/2 | 2 | 2 | 0 | 0 | 0 | 2/2 | 1 | 1189 | 2.13 |
| constrained-live/03-table | 2 | 2/2 | 2 | 2 | 0 | 0 | 0 | 2/2 | 1 | 1503 | 2.646 |
| constrained-live/04-administration | 3 | 3/3 | 1 | 1 | 2 | 0 | 0 | 1/1 | 1 | 1304 | 2.61 |
| constrained-live/05-definition | 2 | 3/3 | 2 | 0 | 1 | 0 | 2 | 0/2 | 1 | 1328 | 2.45 |
| constrained-live/06-roles | 2 | 2/2 | 2 | 2 | 0 | 0 | 0 | 2/2 | 1 | 1196 | 2.438 |
| constrained-live/07-exceptions | 2 | 2/2 | 2 | 2 | 0 | 0 | 0 | 2/2 | 1 | 1195 | 2.377 |
| constrained-live/08-repetition | 3 | 3/3 | 1 | 1 | 2 | 0 | 0 | 1/1 | 1 | 1315 | 2.989 |
| constrained-live/09-holdout | 3 | 3/3 | 2 | 1 | 1 | 0 | 1 | 1/2 | 1 | 1431 | 2.579 |
| controlled/engineering | 54 | 62/62 | 57 | 62 | 0 | 0 | 0 | 57/57 | 4 | ~60859 | 0.344 |
| controlled/scale-120 | 473 | 475/475 | 473 | 474 | 1 | 0 | 0 | 473/473 | 24 | ~301000 | 11.969 |
| controlled/scale-15 | 53 | 55/55 | 53 | 54 | 1 | 0 | 0 | 53/53 | 3 | ~34244 | 1.3 |
| controlled/scale-150 | 593 | 595/595 | 593 | 594 | 1 | 0 | 0 | 593/593 | 30 | ~377612 | 22.328 |
| controlled/scale-30 | 113 | 115/115 | 113 | 114 | 1 | 0 | 0 | 113/113 | 6 | ~72324 | 3.037 |
| controlled/scale-5 | 13 | 15/15 | 13 | 14 | 1 | 0 | 0 | 13/13 | 1 | ~8742 | 0.325 |
| controlled/scale-60 | 233 | 235/235 | 233 | 234 | 1 | 0 | 0 | 233/233 | 12 | ~148401 | 8.983 |
| controlled/warehouse | 60 | 70/70 | 58 | 70 | 0 | 0 | 0 | 58/58 | 4 | ~61889 | 0.603 |

The final controlled run is under verification/. The earlier controlled/ folder contains first-pass diagnostics. The top-level result views use verification/ and the two live folders. baseline/integrity.json verifies the earlier runs. Source outcomes, proposals, citations, reasons and protected information are in COMPARISON.md. The CLI and separate helpers are tests/benchmarks/phase1_run.py, phase1_report.py, phase1_live.py, phase1_cases.py and phase1_control.py. The regression suite is tests/test_phase1.py.

## Reproduction

Use the configured project virtual environment. A new output directory is required for each full evaluation. The existing local Phase 0.1 evidence and sample files supply unchanged inputs.

```powershell
$py = ".\.venv\Scripts\python.exe"
$run = "output/intelligent-training-engine/phase1/reproduction-01"
& $py -B -m tests.benchmarks.phase1_run $run
& $py -B -m tests.benchmarks.phase1_report $run
& $py -B -m tests.benchmarks.phase1_run "$run/local" --source "output/intelligent-training-engine/phase0_1/run-01/generic-fixtures/scale-5.json" --draft-review
& $py -B -m pytest -q -p no:cacheprovider --tb=short tests/test_phase1.py tests/test_phase0.py tests/test_phase01.py
& $py -B -m pytest -q -p no:cacheprovider --tb=short
Push-Location src/voice_generator
..\..\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider --tb=short tests
Pop-Location
Push-Location frontend
npm.cmd run build
npm.cmd test -- --output="../$run/regression/browser"
Pop-Location
git diff --check
```

For a single input, --source accepts an existing package, a wrapper or an offline inventory. The existing PDF ingestion path requires additional explicit --consent-pdf-classification because classification can call the configured provider. It runs grounding before advisory analysis. The synthetic-only live harness is `python -m tests.benchmarks.phase1_live <new-run> --consent`. It needs separate authorization and available budget for any future execution. Never reuse the authorizations recorded here. Only the local benchmark uses controlled decisions. The default application never invokes these commands.

## Readiness

The final backend run passed 1,167 tests in 632.01 seconds. The original run failed the cache regression, now resolved. The 154 focused cases, three standalone voice tests, 26 browser cases, frontend production build and whitespace checks passed. All 75 comparisons against the baseline matched, including static prompts, plans, native PPT member hashes, branding, video, voice and assessment responses. The public OpenAPI schema was identical before and after this work. Engineering retained 21 slides and Warehouse 24. The 1,420 Phase 0 and 1,425 Phase 0.1 evidence hashes matched.

**PHASE 1 PARTIALLY VERIFIED — OPEN ITEMS DOCUMENTED**

Keep adoption blocked pending better live exclusion and audience decisions, validated cross-group understanding, independent fresh holdouts, live repair evaluation, consistency checks and transport-level budget verification. No production or Phase 2 readiness claim is made.
