# Deployment and rollback plan: seven-agent hybrid

Version 1.0, 31 December 2026. Production use of the hybrid is not authorized. This plan covers controlled staging.

## 1. Settings

| Setting | Default | Meaning |
|---|---|---|
| `HYBRID_MODE` | `legacy` | `legacy` hides the hybrid completely. `shadow` runs it offline. `staging` allows authorized AI use. `production_hybrid` is refused |
| `HYBRID_WORKSPACE` | `output/hybrid` | Where hybrid runs are stored, apart from all other outputs |
| `HYBRID_AUTHORIZATION_PATH` | empty | Staging only. Path of the written approval for live model requests. Empty keeps every run offline |

The hybrid always reads PDFs with the built-in PDF reader, whatever `INGESTION_PROVIDER` says for the existing routes.

## 2. Turn on the Training package page (offline)

1. Set `HYBRID_MODE=shadow` in `.env`.
2. Build the page: `npm --prefix frontend run build`.
3. Restart the backend.
4. Open the workbench. "Training package" appears in the menu. Every run is offline and costs nothing.

The page-selection and chapter-suggestion card on "Generate training" needs no setting. It is available after steps 2 and 3.

## 3. Controlled staging with a real model

Do this only after the live evaluation has been authorized in writing. See [LIVE_PREFLIGHT.md](LIVE_PREFLIGHT.md).

1. Set `HYBRID_MODE=staging`.
2. Write the authorization file and point `HYBRID_AUTHORIZATION_PATH` to it:

```json
{
  "version": "1.0",
  "id": "pilot-2027-01",
  "model": "gpt-5.6-luna",
  "candidate": "<code fingerprint from the preflight>",
  "documents": ["<SHA-256 of each PDF that may be sent>"],
  "budget": {"requests": 0, "repair_requests": 0, "estimated_input": 0, "max_output": 0},
  "expires_at": "2027-01-31T18:00:00+05:30",
  "approved_by": "<name of the approver>"
}
```

3. Restart the backend. The page then offers "Use AI assistance" for the named documents only.

A request is refused, and nothing is sent, when the code changed after approval, the document is not named, the approval
expired or the ceiling is used up. Any code change needs a new fingerprint and a new approval.
The current fingerprint: `python -c "from src.shadow.master import candidate; print(candidate())"`.

The Engineering and Warehouse SOPs must not be named in an authorization unless their transmission is approved separately.

## 4. Monitoring

| What to watch | Where |
|---|---|
| Requests, repairs, refusals, tokens for each agent | `run-report.json` of each run (download on the page), field `provider` |
| Use of the approved ceiling across runs | `<HYBRID_WORKSPACE>/authorizations/` |
| Corrections and their scope | `run-report.json`, field `corrections` |
| Runs that stopped unexpectedly | Backend log lines "Hybrid run ... stopped: <error type>". SOP text is never logged |
| Storage | Size of `<HYBRID_WORKSPACE>`. Deleting a run on the page removes its files |

Stop conditions for a live pilot are listed in the preflight. Any of them ends the pilot.

## 5. Recovery

- A stopped or interrupted run continues with "Continue". Answers already received are replayed, not requested again.
- After a backend restart, unfinished runs show "Interrupted" and can be continued.
- If the model is unavailable, runs complete with the checked offline results. No other model is tried.

## 6. Rollback

| Level | Action | Effect |
|---|---|---|
| 1. Stop AI use | Empty `HYBRID_AUTHORIZATION_PATH`, restart | Runs stay offline |
| 2. Hide the hybrid | `HYBRID_MODE=legacy`, restart | Page hidden, `/workbench/hybrid` answers 404, existing features unaffected |
| 3. Remove data | Delete the `HYBRID_WORKSPACE` folder | Removes all hybrid runs and uploads |
| 4. Remove code | Revert the Phase 7 commit and rebuild the frontend | Returns to the previous application |

Level 2 was tested: in legacy mode the page is absent and the routes answer 404 (`test_legacy_is_the_default_and_keeps_the_hybrid_off`,
browser test "legacy mode does not show the training package page"). Level 4 also removes the small fixes in shared code
listed in the implementation report.

## 7. Before any production use

Production routing stays off. It needs, in this order: the authorized live evaluation with passing gates, the open human
reviews, and a separate final written approval. See [READINESS_REPORT.md](READINESS_REPORT.md).
