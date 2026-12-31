# Phase 7 requirement-count reconciliation

The Phase 5 baselines are `samples/output/SOP-ENG-047_intermediate.json` and `SOP-WH-082_intermediate.json`. Phase 6 used the locally reconciled `*_PHASE_5_1_intermediate.json` packages. The count increased during Phase 5.1 source reconciliation. Phase 6 changed rendering and animation. The comparison below checks changed records against the original PDFs in `samples/input_sops`. Page numbers refer to the PDFs.

| SOP | Phase 5 | Phase 6 | Added IDs | Modified existing IDs | Removed IDs |
| --- | ---: | ---: | ---: | ---: | ---: |
| SOP-ENG-047 | 46 | 61 | 15 | 4 | 0 |
| SOP-WH-082 | 44 | 58 | 14 | 5 | 0 |

All 29 added IDs contain source-backed content. The items represent restored table rows, exact quotes, or narrower citations. Many overlap earlier requirements, so the count increase overstates how much operational instruction was added.

## SOP-ENG-047

### Added IDs

| New ID | Original source | Comparison with Phase 5 |
| --- | --- | --- |
| M01-REQ-008 | §5.0 p. 2 | Compression and granulation assets and Annual PM Master Schedule. Already present in combined M01-REQ-004. |
| M01-REQ-009 | §5.0 p. 2 | Laboratory utility and thermal assets and Annual PM Master Schedule. Already present in combined M01-REQ-004. |
| M01-REQ-010 | §5.0 p. 2 | Calibrated instruments, 5–50 N·m torque wrench and current calibration label. Overlaps M01-REQ-005. |
| M01-REQ-011 | §5.0 p. 2 | NSF H1 lubricant, USP Class VI seals and batch CoA prior to issue. Overlaps M01-REQ-006. |
| M01-REQ-012 | §5.0 p. 2 | SS 316 shadow-board tool kit and count before and after each job. Overlaps M01-REQ-007. |
| M02-REQ-005 | §6.0 p. 3 | Exact zero-energy/personal LOTO prohibition. Duplicates the first part of M02-REQ-001. |
| M02-REQ-006 | §6.1 p. 3 | Exact isolation steps, 0 bar and push-button verification. The second part of M02-REQ-001 contains the actions. The new item adds the precise §6.1 citation. |
| M05-REQ-010 | §7.3 p. 4 | Daily before first shift, 0 days grace, interlock ≤ 2 seconds, immediate hold and OUT OF SERVICE tag. Overlaps M05-REQ-002. |
| M05-REQ-011 | §7.3 p. 4 | 30 calendar days, ±5 calendar days, QMS deviation if exceeded. Overlaps M05-REQ-003. |
| M05-REQ-012 | §7.3 p. 4 | 90 calendar days, ±10 calendar days, 8–12 mm, QMS deviation if exceeded. Overlaps M05-REQ-004. |
| M05-REQ-013 | §7.3 p. 5 | 180 / 365 calendar days, ±15 calendar days, QMS deviation if exceeded. Overlaps M05-REQ-005. The 180-day value is visible in the statement and missing from this new item's `verbatim_limits` list. |
| M05-REQ-014 | §7.3 p. 5 | 18–22 N·m with calibrated wrench, quarterly/annual PM and fastener replacement response. Overlaps M05-REQ-006. |
| M05-REQ-015 | §7.3 p. 5 | 4.0–4.5 bar, monthly and post-PM trial run, FRL regulator response. Overlaps M05-REQ-007. |
| M05-REQ-016 | §7.3 p. 5 | 80–250 Pa, monthly and quarterly PM, HEPA replacement and integrity test. Overlaps M05-REQ-008. |
| M05-REQ-017 | §7.3 p. 5 | Post-PM 15-minute trial, ≤ 65 °C by calibrated IR thermometer, abort run and initiate breakdown repair. Overlaps M05-REQ-009. The corresponding escalation and procedure remain separate source references. |

### Modified IDs

| ID | Original source | Change |
| --- | --- | --- |
| M02-REQ-003 | §6.3 p. 3 | Replaced parent §6.0 citation with §6.3. The Class 0 panel-check qualifier and other PPE requirements stay intact. |
| M02-REQ-004 | §6.4 p. 3 | Replaced parent citation with §6.4. The 70% v/v requirement stays intact. |
| M03-REQ-002 | §7.1 p. 3 | Added the exact limit phrase “at least 24 hours” in the limit list. The existing bare “24 hours” duplicates the value. |
| M04-REQ-007 | §7.2.2 p. 4 | Reordered the two limit entries. The source discusses temperature monitoring here. The older added exception “stop the trial run and investigate before proceeding” needs correction or SME confirmation. The explicit §7.3 p. 5 response is “Abort run; initiate breakdown repair.” §7.4 p. 5 separately requires aborting handover, retaining the tag, and notifying Engineering Supervisor and QA. These responses appear in M05-REQ-017 and M06-REQ-004. |

### Remaining engineering source review

- M02-REQ-002 cites §6.0 instead of §6.2, p. 3. M04-REQ-002 through M04-REQ-005 cite pp. 3–4. The heading starts on p. 3 and the four working steps appear on p. 4. M07-REQ-004 spans pp. 5–6 while the counter-signature and monthly audit clause appears on p. 6.
- M04-REQ-006 repeats a handover prohibition inferred from the later status-tag step. M04-REQ-009 records the explicit requirement for satisfactory trial results and supervisor verification. Confirm whether to consolidate these presentations and retain the condition with the handover step.
- Annexure 1, p. 6 states “no abnormal noise” alongside the ≤ 65 °C bearing acceptance criterion. It remains visible in the intact original form. The separately editable trial-run requirement does not carry that criterion. SME/QA should decide whether it also belongs in authored training text.

## SOP-WH-082

### Added IDs

| New ID | Original source | Comparison with Phase 5 |
| --- | --- | --- |
| M01-REQ-010 | §5.0 p. 2 | SS 316 trolleys, castors, cleaning and tagging. Combines details recorded in M01-REQ-006 and M04-REQ-001. |
| M01-REQ-011 | §5.0 p. 2 | HDPE pallets, both color assignments and external-loading-docks restriction. Overlaps M01-REQ-006. |
| M01-REQ-012 | §5.0 p. 2 | MAL-01 and MAL-02 route assignments, PB-01 to PB-04 and interlock verification. Adds the exact equipment-to-zone mapping; earlier M01-REQ-006 and M04-REQ-001 covered IDs and checks. |
| M01-REQ-013 | §5.0 p. 2 | 2–8 °C gel packs, USB data logger and minimum 24-hour conditioning. Combines partial coverage from M01-REQ-006 and M04-REQ-001. The calibrated logger is explicit for this row. |
| M01-REQ-014 | §5.0 p. 2 | Adds check-scale 1–300 kg capacity and 0.05 kg readability. M04-REQ-001 already covered daily verification before shift. |
| M04-REQ-008 | §7.1 p. 3 | Signed green APPROVED label and yellow/red restrictions. Duplicates M03-REQ-002 when its exception is included. Its placement after §7.2.2 steps in M04 warrants review of the training sequence. |
| M05-REQ-009 | §7.3 p. 4 | CRT 15 °C to 25 °C, scope, BMS sensor and daily log. Overlaps M05-REQ-001. |
| M05-REQ-010 | §7.3 p. 4 | NMT 60% RH, NMT 45% RH for hygroscopic materials, BMS and alarm. Overlaps M05-REQ-002. |
| M05-REQ-011 | §7.3 p. 5 | Continuous 2 °C to 8 °C and calibrated logger per shipper. Overlaps M05-REQ-003 and corrects its p. 4 attribution for this row. |
| M05-REQ-012 | §7.3 p. 5 | Minimum 5 minutes with both doors closed, timed by airlock interlock. Overlaps M05-REQ-004 and corrects its p. 4 attribution. |
| M05-REQ-013 | §7.3 p. 5 | Transfer within 30 minutes and log entry/exit timestamps. Overlaps M05-REQ-005 and corrects its p. 4 attribution. |
| M05-REQ-014 | §7.3 p. 5 | NMT 4 hours unless specified in Master BMR and staging placard timestamp. Overlaps M05-REQ-006 and corrects its p. 4 attribution. |
| M05-REQ-015 | §7.3 p. 5 | Containers > 10 kg, ±0.1 kg from receipt weight and calibrated floor-scale printout. Overlaps M05-REQ-007 and corrects its p. 4 attribution. The separate procedural check is §7.2.1 p. 4. |
| M05-REQ-016 | §7.3 p. 5 | Minimum 10 cm, zero direct floor contact and visual bay inspection. Overlaps M05-REQ-008 and corrects its p. 4 attribution. |

### Modified IDs

| ID | Original source | Change |
| --- | --- | --- |
| M02-REQ-001 | §6.0 p. 3 | Restored the source's critical mandate label. The two prohibitions already existed. |
| M02-REQ-003 | §6.2 p. 3 | Added the precise subsection citation and “at least 110%” wording. The largest-single-container qualifier stays in the statement. |
| M02-REQ-004 | §6.3 p. 3 | Corrected the subsection citation. The 20 kg limit per single operator and all three handling methods already existed. |
| M03-REQ-006 | §7.2.1 p. 4 | Corrected the page and used source notation “±0.1 kg (for containers > 10 kg).” The threshold was previously phrased as “over 10 kg.” |
| M04-REQ-005 | §7.2.2 p. 4 | Expanded the subsection citation and added the short “at least 10 cm” limit. The original text already gives the clearance from walls and the other conditions. |

### Remaining warehouse source review

- M02-REQ-002 and M02-REQ-005 cite §6.0 for the SDS check (§6.1) and gowning (§6.4), both on p. 3. M05-REQ-003 through M05-REQ-008 are retained with their old p. 4 citations alongside the correctly cited p. 5 rows. Warehouse supervisor and QA responsibilities on p. 2 are cited broadly as pp. 1–2.
- M04-REQ-002 words the air-flush as “a 5-minute” cycle. §7.2.1 p. 4 says **minimum 5-minute** and §7.3 p. 5 explicitly adds **both doors closed**. The minimum and condition are captured in the parameter records. The wording on the procedure slide merits correction.
- §7.4 p. 5 retains the sealed finished-goods exception and its physical separation/barcode conditions in M01-REQ-009. M06-REQ-003 retains the more-than-15-cumulative-minute or below-0 °C-for-any-duration thresholds and their required actions. §7.5 p. 6 retains both retention alternatives in M07-REQ-004.

## Acceptance disposition

The optimized sample decks use the same requirements and citations as Phase 6. The presentation changes preserve every ID and corresponding traceability record. The source audit findings remain explicit release-review items. Automated grounding passed for both packages and its coverage is narrower than the item-by-item audit. Any extraction consolidation should preserve the governing lead-ins, exact row-to-condition associations, and each independent source citation.
