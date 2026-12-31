# Three-Mode Summarization Benchmark Comparison (Phase 2.5)

## 1. Execution Provenance & Verification Scope

This benchmark compares the three implemented summarization modes in [`src/prompt_engine/benchmark.py`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/benchmark.py) across identical validated `IntermediateJSONPackage` (`1.2.0`) inputs:

- **Mode A (`mode_a_baseline`) — Deterministic (Executed Live Offline):** Existing Phase 2 deterministic classification (`M02–M07` blanket Priority `A`) and decomposition (`_transform_priority_a` / `_transform_priority_b`). Zero LLM calls (`$0.000000`).
- **Mode B (`mode_b_deterministic`) — Enhanced Deterministic (Executed Live Offline):** Contextual `A1`/`A2`/`B`/`C` clause- and requirement-level classification, telegraphic clause distillation (`_distill_clause_telegraphic`), table-row cell compaction (`_condense_table_row_statement`), Scope exclusion deduplication, balanced safety card splitting (`<=3` warnings / `130w` soft cap), and proposition-level + per-segment validation. Zero LLM calls (`$0.000000`).
- **Mode C (`mode_c_hybrid_llm`) — Hybrid `gpt-4o-mini` + Equivalence Gate (Offline Mocked Simulation Only):** Uses `Settings(llm_api_key="mock-key", llm_model="gpt-4o-mini")` with monkeypatched `call_structured_completion` in `src/prompt_engine/training_content.py` simulating `_LLMBatchProposal` outputs alongside the independent `_EquivalenceBatchVerdict` semantic verification pass and proposition/protected-fact validation. **No live paid OpenAI API calls were executed** without explicit authorization; live `gpt-4o-mini` compression and acceptance metrics require an authorized live run.

Visible learner-facing word counts are measured uniformly by [`measure_visible_learner_words`](file:///c:/Users/Asus/OneDrive/Documents/sop%20training/sop%20training/src/prompt_engine/benchmark.py#L70) across Section 3 of each generated Gamma prompt, excluding only prompt chrome (`- **Layout:**`, `- **Visual Guidance:**`, `- **Footer Citation:**`, `- **Source citation:**`, metadata blocks, and table `Source` columns) while counting actual learner-facing text (`- **Explicit Exclusions:**`, `- **Exceptions:**`, `- **Verbatim Limits:**`, prose bullets, numbered steps, warning cards, and content table cells).

---

## 2. Aggregate Three-Mode Benchmark Results

| SOP / Template | Subcategory | Mode | Slides | Prompt Chars | Visible Learner Words | Δ Visible vs Mode A | Max Words/Slide | Avg Words/Slide | Original Req Words | Transformed Req Words | Priority Split (`A1` / `A2` / `B` / `C`) | Protected Facts | Propositions | LLM Invocations / Accepted / Fallback | Latency (ms) | Est. Tokens (In / Out) | Est. Cost (USD) | Execution Type |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | --- | ---: | --- | ---: | --- |
| `SOP-ENG-047` | `T05-07` | `mode_a_baseline` | 22 | 31,517 | 2,017 | Baseline | 163 | 96.0 | 1,631 | 1,587 | 19 / 27 / 7 / 1 | 197/197 | 106/106 | 0 / 0 / 0 | 197.65 | 0 / 0 | $0.000000 | Live Deterministic |
| `SOP-ENG-047` | `T05-07` | `mode_b_deterministic` | 20 | 29,629 | 1,894 | **-6.10%** | 155 | 99.7 | 1,631 | 1,471 | 31 / 14 / 8 / 1 | 197/197 | 106/106 | 0 / 0 / 0 | 253.82 | 0 / 0 | $0.000000 | Live Deterministic |
| `SOP-ENG-047` | `T05-07` | `mode_c_hybrid_llm` | 20 | 29,629 | 1,894 | **-6.10%** | 155 | 99.7 | 1,631 | 1,471 | 31 / 14 / 8 / 1 | 197/197 | 106/106 | 8 / 45 / 8 | 4,199.08 | 14,469 / 4,795 | $0.005047 | Offline Mocked LLM |
| `SOP-WH-082` | `T05-08` | `mode_a_baseline` | 24 | 33,266 | 2,146 | Baseline | 151 | 93.3 | 1,673 | 1,614 | 19 / 31 / 9 / 1 | 155/155 | 100/100 | 0 / 0 / 0 | 65.92 | 0 / 0 | $0.000000 | Live Deterministic |
| `SOP-WH-082` | `T05-08` | `mode_b_deterministic` | 24 | 33,127 | 2,120 | **-1.21%** | 151 | 92.2 | 1,673 | 1,624 | 31 / 18 / 10 / 1 | 155/155 | 100/100 | 0 / 0 / 0 | 93.90 | 0 / 0 | $0.000000 | Live Deterministic |
| `SOP-WH-082` | `T05-08` | `mode_c_hybrid_llm` | 24 | 33,127 | 2,120 | **-1.21%** | 151 | 92.2 | 1,673 | 1,624 | 31 / 18 / 10 / 1 | 155/155 | 100/100 | 8 / 58 / 1 | 381.16 | 15,086 / 5,343 | $0.005469 | Offline Mocked LLM |
| `SOP-ENG-T0507-TEMPLATE` | `T05-07` | `mode_a_baseline` | 8 | 10,371 | 314 | Baseline | 62 | 44.9 | 192 | 189 | 3 / 4 / 0 / 0 | 26/26 | 15/15 | 0 / 0 / 0 | 8.68 | 0 / 0 | $0.000000 | Live Deterministic |
| `SOP-ENG-T0507-TEMPLATE` | `T05-07` | `mode_b_deterministic` | 8 | 10,338 | 311 | **-0.96%** | 62 | 44.4 | 192 | 186 | 6 / 1 / 0 / 0 | 26/26 | 15/15 | 0 / 0 / 0 | 12.25 | 0 / 0 | $0.000000 | Live Deterministic |
| `SOP-ENG-T0507-TEMPLATE` | `T05-07` | `mode_c_hybrid_llm` | 8 | 10,338 | 311 | **-0.96%** | 62 | 44.4 | 192 | 186 | 6 / 1 / 0 / 0 | 26/26 | 15/15 | 2 / 7 / 0 | 228.13 | 2,055 / 612 | $0.000675 | Offline Mocked LLM |
| `SOP-MFG-T0508-TEMPLATE` | `T05-08` | `mode_a_baseline` | 8 | 9,759 | 237 | Baseline | 40 | 33.9 | 144 | 143 | 3 / 4 / 0 / 0 | 18/18 | 16/16 | 0 / 0 / 0 | 7.49 | 0 / 0 | $0.000000 | Live Deterministic |
| `SOP-MFG-T0508-TEMPLATE` | `T05-08` | `mode_b_deterministic` | 8 | 9,755 | 236 | **-0.42%** | 40 | 33.7 | 144 | 142 | 5 / 2 / 0 / 0 | 18/18 | 16/16 | 0 / 0 / 0 | 10.54 | 0 / 0 | $0.000000 | Live Deterministic |
| `SOP-MFG-T0508-TEMPLATE` | `T05-08` | `mode_c_hybrid_llm` | 8 | 9,755 | 236 | **-0.42%** | 40 | 33.7 | 144 | 142 | 5 / 2 / 0 / 0 | 18/18 | 16/16 | 2 / 7 / 0 | 223.91 | 1,724 / 551 | $0.000589 | Offline Mocked LLM |

*Note on additional category templates:* Approved `t05_01_equipment_operation.json` (`TEMPLATE-T05-01`) and `t05_02_equipment_cleaning.json` (`TEMPLATE-T05-02`) contain metadata/boilerplate scaffolds with `0` extracted requirements (`1` title slide each across Modes A/B/C, `5,374` and `5,438` prompt chars respectively, `validation_passed=true`). All 8 templates (`t05_01`–`t05_08`) also passed `mode_b_deterministic` end-to-end validation cleanly (`1` slide each for `t05_01`–`t05_06`; `8` slides each for `t05_07`–`t05_08`).

---

## 3. `SOP-ENG-047` Per-Slide Visible Learner Word Comparison (Mode A vs Mode B)

| Slide | Mode A Title & Visible Words | Mode B Title & Visible Words | Change & Quality Notes |
| --- | --- | --- | --- |
| Slide 1 | Title & Document Control (`0`) | Title & Document Control (`0`) | Document metadata slide |
| Slide 2 | Purpose & Scope (`106`) | Purpose & Scope (`92`) | **-13.2%**; Purpose tightened + duplicate `Explicit Exclusions:` removed |
| Slide 3 | Roles & Responsibilities (`108`) | Roles & Responsibilities (`96`) | **-11.1%**; concise role duties across matrix |
| Slide 4 | Definitions and Abbreviations (`142`) | Definitions and Abbreviations (`133`) | **-6.3%**; compact terminology phrasing |
| Slide 5 | Covered Equipment, Tools, and Approved Spares Part 1 (`136`) | Covered Equipment, Tools, and Approved Spares Part 1 (`121`) | **-11.0%**; telegraphic table cell compaction |
| Slide 6 | Covered Equipment, Tools, and Approved Spares Part 2 (`72`) | Covered Equipment, Tools, and Approved Spares Part 2 (`72`) | Equipment matrix Part 2 |
| Slide 7 | Safety, Energy Isolation (LOTO), and Work Permits Part 1 (`122`) | Safety, Energy Isolation (LOTO), and Work Permits Part 1 (`121`) | Balanced 3 warning cards (`CRITICAL SAFETY`, `LOTO`, `Work Permit`) |
| Slide 8 | Safety, Energy Isolation (LOTO), and Work Permits Part 2 (`70`) | Safety, Energy Isolation (LOTO), and Work Permits Part 2 (`62`) | **-11.4%**; `PPE` + `Chemical Hygiene` cards |
| Slide 9 | Pre-Maintenance Checks and Status Tagging Part 1 (`108`) | Pre-Maintenance Checks and Status Tagging Part 1 (`104`) | Lead-in framing shortened; checklist items clear |
| Slide 10 | Pre-Maintenance Checks and Status Tagging Part 2 (`65`) | Pre-Maintenance Checks and Status Tagging Part 2 (`61`) | Tagging & status checks |
| Slide 11 | Mechanical Inspection... Part 1 (`64`) | Mechanical Inspection... Part 1 (`61`) | Procedure lead-in condensed to `Perform systematic inspection, lubrication, and wear-part replacement:` |
| Slide 12 | Mechanical Inspection... Part 2 (`84`) | Mechanical Inspection... Part 2 (`80`) | Numerical limits (`8–12 mm`, `18–22 N·m`) intact |
| Slide 13 | Trial Run, Line Clearance, and Operational Handover Part 1 (`79`) | Trial Run, Line Clearance, and Operational Handover Part 1 (`78`) | 15-min no-load trial, vibration, interlock, `≤ 65 °C` structured bullets |
| Slide 14 | Trial Run, Line Clearance, and Operational Handover Part 2 (`70`) | Trial Run, Line Clearance, and Operational Handover Part 2 (`69`) | QA handover & line release |
| Slide 15 | Maintenance Frequencies... Part 1 (`163`) | Maintenance Frequencies... Part 1 (`151`) | Lead-in condensed to `Follow intervals, grace windows, and quantitative acceptance limits below:` |
| Slide 16 | Maintenance Frequencies... Part 2 (`111`) | Maintenance Frequencies... Part 2 (`111`) | Tolerances (`18–22 N·m`, `4.0–4.5 bar`) verbatim |
| Slide 17 | Maintenance Frequencies... Part 3 (`86`) | Maintenance Frequencies... Part 3 (`86`) | HEPA DP (`80–250 Pa`), bearing `≤ 65 °C` verbatim |
| Slide 18 | Breakdowns, Overdue PM, and Requalification... Part 1 (`98`) | Breakdowns, Overdue PM, and Requalification... Part 1 (`144`) | Paginator consolidated 3 escalation topics cleanly (`Part 1 of 2` instead of 3 slides w/ a 38w Part 3 tail) |
| Slide 19 | Breakdowns, Overdue PM, and Requalification... Part 2 (`115`) | Breakdowns, Overdue PM, and Requalification... Part 2 (`97`) | Cleanly holds 2 remaining escalation cards |
| Slide 20 | Breakdowns, Overdue PM... Part 3 (`38`) | *(Eliminated orphan Part 3)* | Eliminated sparse 38-word continuation slide |
| Slide 21 / 20 | Maintenance Documentation... Part 1 (`83`) + Part 2 (`97`) = `180` | Maintenance Documentation, Logs, and Archival (`155`) | Combined cleanly into **one** crisp 4-row table slide (**-13.9%** total words) |

---

## 4. Analytical Interpretation of Compression vs. Safety Trade-Offs

1. **Why Mode B Deterministic Achieved `-6.10%` (`SOP-ENG-047`) / `-1.21%` (`SOP-WH-082`) rather than `25–40%`:**
   - Deterministic rule-based rewrites can safely condense boilerplate preambles (`M05-REQ-001` from `24w` to `10w`), Purpose/Scope phrasing (`M01-REQ-001` from `50w` to `38w`), redundant phrases (`in accordance with` → `per`), and slide layout consolidation (Documentation `2 slides / 180w` → `1 slide / 155w`; Escalation `3 slides` → `2 slides`), reducing total `SOP-ENG-047` slide count from `22` to `20` and underlying transformed requirement words from `1,631` original → `1,471` Mode B (`-9.81%`).
   - However, deterministic substitution rules cannot safely paraphrase diverse domain prose sentences into `6–14` word bullets without risking omission of unpatterned GxP obligations or breaking proposition-level role/action/target verification. Preserving zero silent omissions takes precedence over hitting an arbitrary percentage quota.
2. **Role of Mode C (`gpt-4o-mini` + Equivalence Gate):**
   - `mode_c_hybrid_llm` removes the legacy `>= 28 words` and `is_table_row == False` blockers, sending all `A`/`B` items (`53` candidates in `SOP-ENG-047`; `59` in `SOP-WH-082`) through structured JSON generation paired with an independent `_EquivalenceBatchVerdict` audit call plus deterministic proposition & protected-fact checks.
   - At public `gpt-4o-mini` pricing (`$0.15 / 1M` input tokens, `$0.60 / 1M` output tokens), the estimated API cost per 20–24 slide SOP is **~\$0.0050–\$0.0055** (`14.5k–15.1k` input tokens, `4.8k–5.3k` output tokens across `8` total generation + verification calls).
   - Because live OpenAI API calls were intentionally blocked in this offline session, live `gpt-4o-mini` token reduction percentage (`~25–40%` target on prose-heavy slides while preserving all 197 protected facts and 106 propositions) remains to be measured after explicit user authorization for live API execution.
