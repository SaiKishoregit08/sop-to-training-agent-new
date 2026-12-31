# Phase 7 progress tracker

Version 1.0, 31 December 2026. No earlier progress tracker exists in this checkout, so this file starts one for Phase 7.

| Stage | Item | Status | Evidence |
|---|---|---|---|
| 7.1 Core | Audit of AGENTS.md, scope, architecture, T05 contracts and earlier reports | Done. Phase 4 to 6 reports and archived live evidence are not in this checkout | Implementation report |
| 7.1 Core | All seven agents run from one request through `src/shadow` | Done | `tests/test_phase7_hybrid.py` |
| 7.1 Core | Live PDF ingress through the existing parser, classification, extraction and mapping | Done, with the SDK and a scripted model | Evaluation report, sections 2 and 5 |
| 7.1 Core | Central automatic correction with an event ledger | Done | `evidence/correction-event-ledger.json` |
| 7.1 Core | One provider ledger, budgets, reservations, model identity, duplicate prevention | Done | Implementation report, section 5 |
| 7.2 Staging | Workbench routes and the Training package page, modes legacy, shadow, staging | Done | `tests/test_phase7_api.py`, browser tests |
| 7.2 Staging | Offline end-to-end evaluation on frozen synthetic SOPs with independent labels | Done | Evaluation report |
| 7.2 Staging | Real Engineering and Warehouse SOPs, offline only | Done, both verified | Evaluation report, section 6 |
| 7.2 Staging | Page selection and chapter suggestion for PowerPoint prompts (added request) | Done | [PROMPT_SCOPE.md](PROMPT_SCOPE.md) |
| 7.3 Live evaluation | Candidate and dataset frozen, exact request inventory, budget, stop conditions | Done | [LIVE_PREFLIGHT.md](LIVE_PREFLIGHT.md) |
| 7.3 Live evaluation | Run with the real model | **Waiting for written authorization** | none |
| 7.4 Quality closure | Offline gates | Done | Evaluation report, section 2 |
| 7.4 Quality closure | Structured first-pass rate for each capability | **Open**, needs 7.3 | none |
| 7.4 Quality closure | Human reviews (see readiness report) | **Open**, not done and not simulated | Readiness report |
| 7.5 Production readiness | Settings, mode switch, monitoring, recovery, rollback plan | Done. Rollback to legacy tested | [DEPLOYMENT_AND_ROLLBACK.md](DEPLOYMENT_AND_ROLLBACK.md) |
| 7.5 Production readiness | Production routing | **Off.** Needs separate final approval | Readiness report |
