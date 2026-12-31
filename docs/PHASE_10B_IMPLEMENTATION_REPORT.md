# Phase 10B implementation report

**Disposition** REVIEW REQUIRED · **Pilot date** 9 December 2026

Phase 10B implements a versioned source-grounded visual storyboard. The ENG-047 process and decision storyboard and the WH-082 manual-lifting card both passed the verifier. The existing Phase 9 publication path continues to use its current source extraction, plan, slide renderer, animation, and download contracts. The pilot generated Markdown and Mermaid review artifacts.

## Files and entry points

| New file | Role |
| --- | --- |
| [src/ppt_builder/visual_spec.py](../src/ppt_builder/visual_spec.py) | Defines VisualSlideSpec 1.0 and typed components, graph nodes/edges, parameters, conditions, original visual references and validation diagnostics. |
| [src/ppt_builder/visual_storyboard.py](../src/ppt_builder/visual_storyboard.py) | Derives source-backed visual components, typed parameters, original asset bindings, explicit condition edges and clause-local action sequences. `build_visual_slide_spec` emits a pending storyboard. |
| [src/validation/visual_spec.py](../src/validation/visual_spec.py) | `validate_visual_slide_spec` checks candidates independently against the verified teaching plan and source-derived semantic certificates. Holds candidates with diagnostics when validation fails. |
| [src/ppt_builder/visual_preview.py](../src/ppt_builder/visual_preview.py) | Validates the submitted storyboard and renders its Mermaid diagrams, component and edge tables, quantity displays and source evidence register. |
| [samples/phase10b_storyboards.py](../samples/phase10b_storyboards.py) | Regenerates both pilots and the comparison, crosswalk, validation and mutation artifacts with archived Phase 9 inputs and offline source checks. |
| [tests/test_visual_slide_spec.py](../tests/test_visual_slide_spec.py) | Covers accepted storyboards, mutation holds, revision and image binding, exact fallback, and verification at the preview entry point. |

All implementation files are new. The existing Phase 9 code, Intermediate JSON 1.2.0, TrainingSlidePlan 1.0–1.2 and Phase 10A sidecar are unchanged. Reproduce from the root with `.venv/Scripts/python.exe -B -m samples.phase10b_storyboards`. The runner uses the saved ENG-047 teaching-unit sidecar after rebuilding its trusted baseline. For WH-082 it reparses the exact original PDF at the existing ingestion boundary, checks its hash against the archived reviewed inventory, reruns strict source grounding and derives a separate Phase 10A baseline for M02-REQ-004.

## VisualSlideSpec 1.0

The root binds SOP ID, source and package hashes, teaching-plan hash, teaching unit IDs, validation state, review disposition and eligibility watermark. Each slide carries stable identity, its teaching unit, title, learning objective, central message with a component reference, layout category, main/supporting placement and suggested reading and reveal order. Component, node, edge and parameter IDs are deterministic. The v1.0 planner uses one semantic storyboard slide per selected unit. Layout categories express intent for the future renderer.

| Contract element | Semantics and source proof |
| --- | --- |
| Visual component | One of `action_step`, `process_sequence`, `decision_condition`, `condition_response`, `technical_parameter`, `safety_warning`, `responsibility`, `checklist_criterion`, `documentation_action` or `source_reference`. Operational labels and fields map to teaching evidence and protected facets. |
| Visual parameter | Exact source expression, typed values, unit, recognized comparator, derived display value and full applicability scope. A supported lexical comparator can be normalized to a symbol. Source wording stays available. |
| Visual condition | Prerequisite, applicability condition, decision or monitoring statement with protected facet links. |
| Graph | Nodes refer to components. Edges carry relationship kind, exact endpoints and teaching evidence for both ends. Edge types cover `next_step`, `prerequisite_for`, `applies_when`, `triggers_response`, `requires_verification` and `required_before_handover`. |
| Source references | Evidence ID, exact section/page or page range, original requirement ID or annexure locator, source spans and protected facets. Original asset references retain ID, bounds, source page and checksum from verified original-art metadata where applicable. |
| Release boundary | `verified` means the semantic storyboard passed deterministic checks. Review status remains **REVIEW REQUIRED**. Unverified candidates have no usable verified output. |

The planner derives exact accepted wording, bounded source-based displays and the permitted typed relationship certificates. The independent gate rechecks the submitted spec against those certificates obtained from a verified teaching plan. It checks full protected-facet coverage, source locators, original image attribution, operational fields, reading and reveal order, node identity, endpoint direction, the exact set of documented relationships, cycles and No-Question. A failed check holds the proposed spec with diagnostics. If Phase 10A uses source fallback for a composite clause, the visual planner can show that exact clause as a source-reference component without suggesting a graph for it. A serialized verification flag alone does not grant access to the preview.

## ENG-047 process and decision storyboard

The five storyboard sections correspond to pre-maintenance tool reconciliation, post-maintenance reassembly, no-load trial and failure response, conditional cleaning and verified handover, and required records.

- Reassembly presents guard and panel restoration, removal of spent rags and replaced wear parts, and 100% tool reconciliation before energizing equipment. The pre-maintenance count and post-maintenance reconciliation carry distinct requirements and original form rows.
- The trial shows personnel clearance, personal LOTO padlock removal, utility restoration and the 15-minute continuous no-load run in documented order. Monitoring attaches to the trial. The temperature card carries **≤ 65 °C** with the bearing-housing context. The original checklist’s **no abnormal noise** criterion has its own annexure attribution.
- The failure graph shows the exact trigger, including the 2-second interlock criterion and the temperature exceedance during the trial. The documented edge leads to aborting handover immediately, retaining **OUT OF SERVICE**, and notifying the **Engineering Supervisor and QA**. The daily pre-shift interlock requirement is a separately cited supporting card and supplies no trial edge. The bearing table’s calibrated measurement method, abort-run wording and breakdown repair also retain their own scope.
- Cleaning applies when a product-contact surface or interior chamber was opened, with the original notification and applicable cleaning SOP. The handover gate attaches satisfactory results and supervisor verification to status-tag removal, the label update and joint handover sign-off. The documented failure route has no invented success branch or transition into handover.
- Required record actions retain their complete fields, form IDs, timing and ink requirement. The visual plan does not infer a new sign-off, notification or release condition from their proximity on the storyboard.

The pre- and post-maintenance activities are presented in source order. Sequence arrows represent the ordered actions supported inside their verified teaching requirements. Cross-requirement proximity adds no edge. There are three bound source assets, including the original annexure and two relevant technical table regions.

## WH-082 technical card

The independent input contains verified **M02-REQ-004, §6.3 p. 3**. The card shows **≤ 20 kg** for **manual lifting per single operator**. A separate applicability node states **drums or bulk containers exceeding 20 kg**, with one evidence-backed edge to the required use of **hydraulic drum lifters, pallet jacks, or two-person mechanical assists**. The source “or” is retained. The compound rule is split only when the complete source sentence form, both quantified scopes and the Phase 10A facets match. Neither a new lifting limit nor an alternate equipment choice is represented.

## Measurements and comparison

| Pilot | Storyboard slides | Components | Graph nodes | Graph edges | Source references | Protected facets | Original visual references |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ENG-047 | 5 | 33 | 17 | 13 | 15 | 74 | 3 |
| WH-082 | 1 | 3 | 2 | 1 | 1 | 7 | 0 |

Phase 9 relies on editable text rows and tables. Phase 10A turns selected source clauses into independently checked teaching lines. Phase 10B adds action and decision roles, value and scope fields for parameter cards, explicit condition-to-response edges, and separately cited warning and original-checklist components. The comparison uses archived Phase 9 teaching sections and the actual verified Phase 10A and Phase 10B outputs. The previews are generated from the validated specifications, and the tables accompany each Mermaid graph with its evidence. Classroom presentation performance remains subject to review.

## Verification

- **Focused tests:** 28 passed in the final run, including the review-disposition check. The pilot and tests held all 23 unsafe visual mutation cases, including duration, comparator, interlock-condition, notified actor, tag retention, omitted edges, reversed order, cyclic graph, unsupported outcome, wrong WH scope and equipment, and missing checklist attribution.
- **Full regression:** 314 passed in 213.86 seconds. All 286 existing tests passed. The final review-disposition check was also covered in the focused rerun.
- **Artifact integrity:** The primary ENG-047 SHA-256 is `270f5d36bb3eeca693cd8f8620fa9e2a4caeccd09eabc1af89aa1fe223fa26bd`. The primary WH-082 SHA-256 is `1de12581dcaade1d977ea025c170c9ba6edbe789e8bbb2d08628b3cabe7ddada`. Both match the archived validation reports and the pre-pilot hashes. All replay and validation was offline.

## Limits and Phase 10C readiness

The first contract supports bounded patterns and one storyboard section per unit. It does not infer decisions from general prose, connect activities solely because of proximity, route complex graphs, determine display packing, or certify classroom readability. Its original-art references bind existing hashed metadata rather than generating crops. Fallback clauses can remain prose when evidence is insufficient to show independent nodes and edges. SME/QA still needs to review the exact operator-facing presentation and the preserved distinction between the interlock contexts.

Phase 10C can begin a controlled editable-renderer prototype using these validated specs. Use the source-linked component IDs, directed edge endpoints and parameter fields and verify the resulting PowerPoint objects separately. Default production output and the existing SME/QA release process continue to apply.

## Artifacts

- [ENG_VISUAL_SLIDE_SPEC.json](../samples/output/phase10b_pilot/ENG_VISUAL_SLIDE_SPEC.json)
- [WH_VISUAL_SLIDE_SPEC.json](../samples/output/phase10b_pilot/WH_VISUAL_SLIDE_SPEC.json)
- [ENG_VISUAL_STORYBOARD.md](../samples/output/phase10b_pilot/ENG_VISUAL_STORYBOARD.md)
- [WH_VISUAL_STORYBOARD.md](../samples/output/phase10b_pilot/WH_VISUAL_STORYBOARD.md)
- [VISUAL_EVIDENCE_CROSSWALK.json](../samples/output/phase10b_pilot/VISUAL_EVIDENCE_CROSSWALK.json)
- [VISUAL_SPEC_VALIDATION.json](../samples/output/phase10b_pilot/VISUAL_SPEC_VALIDATION.json)
- [MUTATION_TEST_RESULTS.md](../samples/output/phase10b_pilot/MUTATION_TEST_RESULTS.md)
- [PHASE9_VS_PHASE10B_COMPARISON.md](../samples/output/phase10b_pilot/PHASE9_VS_PHASE10B_COMPARISON.md)

