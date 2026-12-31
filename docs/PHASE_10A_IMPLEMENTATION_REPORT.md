# Phase 10A implementation report

**Pilot** ENG-047 · **Disposition** REVIEW REQUIRED · **Audit date** 9 December 2026

Phase 10A adds an opt-in source-to-teaching sidecar. The ENG-047 pilot generated five teaching units covering all 12 requirements in the selected workflow, three original checklist rows and 74 protected-facet occurrences. An offline replay accepted three unit proposals, rejected one, and omitted one. The last two used exact source fallback. The existing production generation path continues to use its Phase 9 contracts and renderers.

## Implementation files

| File | Change |
| --- | --- |
| [src/ppt_builder/teaching_units.py](../src/ppt_builder/teaching_units.py) | New v1.0 Pydantic sidecar, scope and evidence mapping, deterministic candidate validation, exact fallback, saved-sidecar readback and explicit adapter for configured structured AI suggestions. |
| [src/ppt_builder/operational_wording.py](../src/ppt_builder/operational_wording.py) | Added full-clause patterns for separate actions, trial monitoring, conditional cleaning, failure response and gated handover. Phase 9 wording still calls its original function. |
| [samples/phase10a_eng047.py](../samples/phase10a_eng047.py) | Offline original-source pilot, archived Phase 9 comparison, replay and mutation evidence generation. ENG-specific requirement and form selections live here. |
| [tests/test_teaching_units.py](../tests/test_teaching_units.py) | Checks source-backed draft teaching, exact spans and offsets, protected fields and order, provider replay, eligibility and source gate, mutations, fallback and saved sidecar integrity. |

Reproduce from the repository root with `.venv/Scripts/python.exe -B -m samples.phase10a_eng047`. The pilot verifies the original PDF hash, reparses it at the existing ingestion boundary, reruns strict source grounding against the archived Intermediate JSON with sequence verification, and extracts original annexure rows using the existing trusted table collector. The saved PPTX files are read for hash verification. Artifacts go to [samples/output/phase10a_pilot](../samples/output/phase10a_pilot).

## Contract and verification

`TeachingUnitPlan` 1.0 binds SOP ID, source PDF SHA-256 and Intermediate JSON package SHA-256 to the selected activity scopes. It carries the review disposition, eligibility watermark where applicable, and IDs outside the selected scope. Intermediate JSON 1.2.0 and TrainingSlidePlan 1.0–1.2 keep their existing contracts. A teaching unit carries a revision-bound stable ID, teaching concept and objective, requirement IDs, action sequence, separate evidence records, protected facets, visible wording, fallback wording and review findings.

- **Evidence.** A requirement witness retains ID, exact statement, linked source spans and section/page/page range, exact limit and exception fields. A form row is a separate evidence type with annexure ID, page, table and row. The original cells and form attribution remain present even when attached to the same activity as SOP-body instructions.
- **Facets and relationships.** Each facet contains source field and character offsets, copied source text and a stable ID. Depending on source syntax, facets can represent an action, criterion, prerequisite, condition, monitoring, response, actor, record, exception, prohibition or measurement. Measurement facets carry recognized value, unit and source comparator. Dependencies such as the handover prerequisite and trial-monitoring relationship point to the governing facet. Ordered action IDs follow the existing verified composition order. Supporting references can be shared across activities without claiming procedure order.
- **Visibility.** Each learner-facing line identifies its evidence and the facets it displays. Every facet maps to a visible line in both the controlled and exact fallback versions. Technical rows, qualifiers without a proven split, and record prose retain complete wording. Verified structural changes retain the original clause as a source witness.
- **Validation.** The new path requires complete matching claims from strict source PASS and uses existing document eligibility and No-Question checks. The proposal must match an independently derived wording option and its complete ordered facet mapping. Exact source fallback is available per unit for absent or rejected wording. Readback compares a serialized plan against a regenerated source-derived baseline and rejects missing, changed, duplicated or reordered units, citations, facet mappings and unsupported wording. A text similarity score or an AI assertion supplies no verification.
- **Use.** Call `prepare_teaching_units` with a trusted package, same-pass strict grounding report and any parser-sourced form criteria. Use the deterministic plan directly, pass injected candidates to `apply_teaching_proposals`, or explicitly invoke `suggest_teaching_units` with the existing provider settings. Verify any loaded plan against a freshly derived baseline using `validate_teaching_units`. The normal PDF, Streamlit and PowerPoint entry points are outside this opt-in path.

## ENG-047 source coverage and outcomes

| Unit | SOP-body requirements and context | Original checklist evidence | Replay result |
| --- | --- | --- | --- |
| Pre-maintenance tool reconciliation | M03-REQ-004, §7.1 p. 3 | FORM-ENG-047-A, p. 6, TBL-006 row 2 | Missing candidate, exact source wording |
| Post-maintenance reassembly and tool reconciliation | M04-REQ-005, §7.2.2 p. 4 | Same form, row 8 | Accepted, three ordered action lines |
| LOTO removal, trial run and failed-trial response | M04-REQ-006 p. 4 and M06-REQ-003 p. 5, with the exact interlock and bearing table rows M05-REQ-002/009, and technician responsibility M07-REQ-001 | Same form, row 7 | Accepted, ordered steps, scoped monitoring and separate failure response |
| Cleaning and verified handover | M04-REQ-007/008, §7.2.2 p. 4, and supervisor responsibility M07-REQ-003 | — | Accepted, cleaning condition separated from its action and handover prerequisites attached to all three actions |
| Required documentation | M07-REQ-005/006, §7.5 p. 5 | Exact form references in the requirements | Rejected “any ink,” exact source wording restored |

The fresh gate verified all 54 source claims. The 42 requirements outside the pilot remain in the original inventory and are listed in the sidecar as outside the selected activity scope. In the trial unit, the 15-minute continuous no-load condition and the ≤ 65 °C bearing-housing requirement stay with the trial and monitoring lines. The failure trigger retains its separate 2-second interlock clause and the temperature exceedance during the trial. The response keeps immediate aborted handover, retention of the “OUT OF SERVICE” tag, and notification to both Engineering Supervisor and QA. The pre-shift hold rule and the bearing table’s abort-run and breakdown repair instruction remain separately cited with their original applicability. “No abnormal noise” is explicitly an original form criterion on row 7. The pre-maintenance and post-maintenance tool counts keep their distinct body requirements and form rows.

### Accepted wording examples

**Trial run, M04-REQ-006.** The original is one 34-word sentence beginning “Verify personnel are clear, remove personal LOTO padlocks, restore utilities, and execute a 15-minute continuous no-load trial run”. The 33-word rendering uses separate action lines and a distinct monitoring line.

> Verify personnel are clear.  
> Remove personal LOTO padlocks.  
> Restore utilities.  
> Run a 15-minute continuous no-load trial.  
> Monitor during trial: motor vibration, bearing housing temperature (must remain ≤ 65 °C), and interlock stop response.

**Cleaning coordination, M04-REQ-007.** The original 27 words place the condition at the end. The 25-word option separates “Whenever any product-contact surface or interior chamber was opened” from “Notify Production or Laboratory personnel to perform post-maintenance cleaning and sanitization per the applicable cleaning SOP.” Phase 9 already used the connector “per.” Phase 10A adds an explicit condition-to-action link and puts the condition first. Reassembly goes from 28 to 27 words with separate action lines; handover goes from 30 to 29 with a visible prerequisite governing three actions. The failure pair retains its full wording in distinct condition and response fields.

The [before/after comparison](../samples/output/phase10a_pilot/BEFORE_AFTER_TEACHING_CONTENT.md) supplies all original, archived Phase 9 and Phase 10A text. Rewording outcomes are at unit level. Some supporting rows in accepted units retain exact source wording by design. Word counts supplement the inspected improvements in distinct actions, visible gates and exact notification responsibilities. Employee comprehension was not measured.

## Tests and artifact protection

- **Focused suite** 30 passed in 8.88 seconds. It exercises all required unsafe wording mutations and adds missing unit and record evidence, scope/citation corruption, duplicate IDs, unsupported paraphrase, No-Question checks, exact fallback and configured-provider replay. It also checks separate attached scope exclusion and prohibition mutations.
- **Pilot mutation replay** 17 rejected and 17 exact fallbacks verified against the freshly built baseline. One good candidate was omitted and one recordkeeping candidate was rejected in the main replay. Both are explicit in the validation output.
- **Regression** 284 passed in 204.63 seconds, including all 256 existing tests and the first 28 Phase 10A tests. The two later exclusion and prohibition tests passed in the final focused run.
- **Hygiene** AST scan found zero `pandas` imports in 59 inspected source, app and changed pilot/test Python files. Existing dependencies handled the pilot. No live model request was used.
- **Original PowerPoint SHA-256** ENG-047 `270f5d36bb3eeca693cd8f8620fa9e2a4caeccd09eabc1af89aa1fe223fa26bd` and WH-082 `1de12581dcaade1d977ea025c170c9ba6edbe789e8bbb2d08628b3cabe7ddada`; both match the pre-audit records and the archived production validations.

## Limits and readiness

The controlled language patterns are intentionally narrow. Complex multi-sentence structures, unusual technical notation and ambiguous dependencies receive exact fallback unless source-proven rules are added and tested. The existing source gate establishes coverage against parsed evidence. The sidecar needs the package and trusted report from the same parse/validation pass because the Phase 9 grounding report alone does not carry a package digest. The pilot verifies its raw PDF hash and regenerates that report before deriving teaching content. An external review of applicable SOP wording and original form rows remains necessary. In particular SME/QA should confirm the display of linked interlock and bearing criteria without conflating their particular pre-shift, trial-run or form context, the handling of the failed trial, and the usefulness of the separated instructions to operators.

Phase 10B can start a controlled spec prototype from this sidecar. Use the exact evidence IDs, protected facet IDs, source kinds, governed-by links and ordered references. A future graph needs a new verification step for branches and endpoints and SME/QA review before release. This implementation supplies verified teaching content and evidence, with no visual renderer dependency.

## Pilot artifacts

- [TEACHING_UNITS.json](../samples/output/phase10a_pilot/TEACHING_UNITS.json)
- [SOURCE_TO_TEACHING_CROSSWALK.json](../samples/output/phase10a_pilot/SOURCE_TO_TEACHING_CROSSWALK.json)
- [TRANSFORMATION_VALIDATION.json](../samples/output/phase10a_pilot/TRANSFORMATION_VALIDATION.json)
- [BEFORE_AFTER_TEACHING_CONTENT.md](../samples/output/phase10a_pilot/BEFORE_AFTER_TEACHING_CONTENT.md)
- [MUTATION_TEST_RESULTS.md](../samples/output/phase10a_pilot/MUTATION_TEST_RESULTS.md)

