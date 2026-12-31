# Phase 7 evidence package: seven-agent hybrid

Version 1.0, 31 December 2026.

| Document | Content |
|---|---|
| [READINESS_REPORT.md](READINESS_REPORT.md) | Final decision, open gates, status of the human reviews |
| [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md) | Architecture, seven-agent integration map, central correction, provider management, backend and workbench integration, security |
| [EVALUATION_REPORT.md](EVALUATION_REPORT.md) | Offline end-to-end results, acceptance gates, four-way comparison, regression, performance |
| [LIVE_PREFLIGHT.md](LIVE_PREFLIGHT.md) | Frozen candidate and dataset, exact request inventory, budget and stop conditions for the live evaluation. Authorized usage so far: none |
| [DEPLOYMENT_AND_ROLLBACK.md](DEPLOYMENT_AND_ROLLBACK.md) | Settings, how to turn the page on, staging with a real model, monitoring, recovery, rollback |
| [PROMPT_SCOPE.md](PROMPT_SCOPE.md) | Page selection and chapter suggestion for PowerPoint prompts |
| [PROGRESS_TRACKER.md](PROGRESS_TRACKER.md) | Status of stages 7.1 to 7.5 |
| `evidence/MANIFEST.json` | Code fingerprint and SHA-256 of every evidence file and source PDF |
| `evidence/evaluation/` | Result files and traces of the offline evaluation, `SUMMARY.json` |
| `evidence/first_run_before_fixes/` | Unchanged results of the first run on the second SOP set |
| `evidence/correction-event-ledger.json` | Corrections as recorded for three faulty model replies |
| `evidence/examples/centrifuge-operation/` | Outputs as the workbench delivers them: static and interactive prompt, narration script, learner quiz, answer key, run report |

No audio example is included. The test environment has no local voice model, so audio was exercised with a test voice only.

## Try it

1. Set `HYBRID_MODE=shadow` in `.env`.
2. Run `npm --prefix frontend run build`.
3. Restart the backend and open the workbench. "Training package" is in the menu. Runs are offline and cost nothing.

The pages and chapters card on "Generate training" needs steps 2 and 3 only.
