# Phase 10D adaptive visual slide composition

**Disposition** REVIEW REQUIRED · **Pilot date** 9 December 2026

ENG-047 uses eight instructional slides and three original artwork slides. Its Phase 10C deck used nine instructional slides and the same three originals. WH-082 retains one instructional slide. Independent readback of both adaptive PPTX files verified 36 native-backed components, 19 graph nodes, 14 attached connectors, 81 protected facets, 16 source evidence references and all three original pictures.

## Audit of the Phase 10C composer

| Question | Finding |
| --- | --- |
| Physical page boundaries | `visual_storyboard.py` derives evidence-bound teaching units and relationships before layout. `visual_deck_layout.py` starts with each verified storyboard section, computes connected groups in reveal order, attempts a topology-specific layout and paginates remaining independent cards. It adds cited original artwork as separate pages. `visual_rendering.py` adds native chrome, notes and objects. |
| Indivisible groups | Each connected component of the operational graph shares a page with its attached edges and sequence marker. Trial actions and monitoring, a condition and its prescribed response, and the gated handover actions retain their graph membership. A source image is a complete byte-verified artifact on one page. |
| Separable components | Independent guidance and supporting evidence can move to a continuation when fitting them beside the operational group would require excess height. Technical parameters, checklist criteria, warnings and roles first use the existing source-aware attachment rules. Each standalone card retains its evidence. |
| Sparse ENG pages 6 and 8 | Page 6 placed one short responsibility and one short checklist row in large equal-height cards. The fill colors occupied space while the text box occupancy reached 25.48%, below the existing 27% threshold. Page 8 reserved space for a prerequisite, three short action labels and five connectors. This spacing supports clear relationships, and the text can be enlarged within it. |
| Why related material split | The initial trial layout reserves space for the connected sequence, monitoring and the two applicable value callouts. The separate pre-shift criteria, detailed bearing-temperature source row, technician responsibility and original checklist evidence had different scopes from that compact sequence. Phase 10C used the fixed card layout for the detached guidance, which produced the short continuation. The separate trial-failure response also carries an independent trigger and associated accountability. |
| How size is estimated | `layouts.py` measures widths with Pillow using the slide font and wrapping margins. `visual_deck_layout.py` uses line count, line height, padding and variant-specific widths. The slide title, footer and source area are reserved. `composition.py` and `builder.py` serve the existing production layout and stay outside this opt-in pilot. |
| Validation reuse | `validation/visual_spec.py` independently reconstructs semantic evidence and validates approved teaching-unit facts and relationships. `validation/visual_pptx.py` independently checks the saved package against expected geometry, native text and connectors, source notes, review footer and picture hashes. |

## Implementation and evidence handling

| File | Change |
| --- | --- |
| [adaptive_visual_layout.py](../src/ppt_builder/adaptive_visual_layout.py) | Adds `ResolvedVisualPagePlan` 1.0, source-backed grouping proofs, bounded layout candidates, and quality and fit checks. |
| [visual_rendering.py](../src/ppt_builder/visual_rendering.py) | Accepts the optional resolved plan, checks it against the verified storyboard, and renders the supplied physical geometry. |
| [visual_pptx.py](../src/validation/visual_pptx.py) | Rebuilds the resolved plan from independently verified semantics and checks the actual saved objects, ordering, position, styling, route bindings, notes and original references. |
| [phase10d_adaptive_training.py](../samples/phase10d_adaptive_training.py) | Loads the approved Phase 10B specimens and trusted 10A evidence. Emits editable PPTX, validation data, mutations, static previews, contact sheets and comparisons. |
| [test_adaptive_visual_layout.py](../tests/test_adaptive_visual_layout.py) | Covers both pilots, visible scopes, accepted grouping, and real-payload or resolved-plan mutations. |

The grouping proof records component and graph identities, ordered placement, mapped requirement and facet IDs, and the original evidence references. The component payload preserves the conditions, parameter scopes, exception applicability and exact fields the group displays. The resolved page adds physical bounds and font sizes, explicit connector positions and native attachment sites, expected layer order, source citations, split rationale, and artwork identity and SHA-256. The source, package, teaching-plan and VisualSlideSpec hashes bind the resolved plan to its inputs.

The planner builds from the existing horizontal and vertical sequences, split procedure and monitoring cards, condition/response panels and stacked fallback, technical grids, linked checklists, record cards and original references. It evaluates single-band and two-band arrangements for adjacent independent evidence, and a two-column sequence layout when its verified page already carries technical, safety, checklist or record guidance. A separate candidate enlarges prerequisite and action labels on a gated graph. Cross-unit evidence-only grouping requires identical independent witness, wording, citation and spans, with no attached edge or operational chronology. Other page boundaries preserve each verified unit or graph.

Candidate fit accounts for reserved body bounds, formatted text dimensions, minimum typography, occupancy, text footprint, concept count, card spacing, connector crossings and intersections, and the aspect fit of original artwork. Fonts are at least 16 pt for body text and 22 pt for prominent adaptive value callouts. The existing 11 pt role labels remain supplementary. Small citations stay in the footer and exact bindings in slide notes. Candidate checks use 27% body occupancy as the sparse threshold, with crowding flagged above 155 visible words, five distinct evidence scopes, or a 68% estimated text footprint. Occupancy uses body text boxes and the width-based estimate is a separate measure of the text itself. Manual review confirms the effects of whitespace and word wrapping.

## Pilot results

| Measure | ENG-047 Phase 10C → 10D | WH-082 Phase 10C → 10D |
| --- | ---: | ---: |
| Total / instructional / original artwork slides | 12 / 9 / 3 → 11 / 8 / 3 | 1 / 1 / 0 → 1 / 1 / 0 |
| Sparse / crowded instructional slides | 2 / 0 → 0 / 0 | 0 / 0 → 0 / 0 |
| Mean body occupancy | 37.87% → 44.11% | 34.48% → 34.48% |
| Mean estimated text footprint | 17.46% → 21.40% | 15.05% → 15.05% |
| Median / maximum visible body words | 49 / 85 → 50.5 / 122 | 43 / 43 → 43 / 43 |
| Minimum body font | 16 pt → 16 pt | 16 pt → 16 pt |
| Editable shapes including connectors | 196 → 176 | 21 → 21 |
| Verified attached connectors | 13 → 13 | 1 → 1 |
| Native-backed components / graph nodes | 33 / 17 → 33 / 17 | 3 / 2 → 3 / 2 |
| Protected facets / cited evidence | 74 / 15 → 74 / 15 | 7 / 1 → 7 / 1 |

ENG Phase 10C pages 5 and 6 share one verified teaching unit and their four supporting cards have no operational edges between them. They now form adaptive slide 5 in two labeled evidence bands. The pre-shift and post-PM trial criteria keep separate applicability, technical values, methods and escalation clauses. Engineering Technician and FORM-ENG-047-A remain visible. The single-band version exceeded body bounds. The resulting slide uses 16 pt details and 22 pt value callouts, with clear room above the footer in the local static rendering.

On the handover page, the 22 pt prerequisite and 20 pt actions replace the 18 pt labels. The prerequisite remains directly above all three actions and all five bindings survive. Body occupancy rises from 26.48% to 30.58% while maintaining routing clearance. The original layout was retained where consolidation would have combined distinct scopes, altered reading order, joined independent graphs or displaced original artwork. The alternate side-by-side sequence and checklist fit but offered insufficient improvement over ENG page 2. The WH slide keeps its existing 48 pt single-operator limit and 34 pt handling trigger. The comparison traces every proposal and old-to-new page mapping. [Full comparison](../samples/output/phase10d_pilot/PHASE10C_VS_PHASE10D_COMPARISON.md)

## Verification and Phase 10E readiness

Both serialized adaptive decks passed with zero saved-file diagnostics. Seventeen resolved-plan mutations and eleven saved-PPTX mutations were held, including the source and ordering changes, unsupported graph relationships, technical comparator changes, missing roles or actions, hidden or covered text, altered artwork and review status. Every new slide was rendered with LibreOffice and inspected individually. All 373 offline regression tests passed in 305.16 seconds, covering Phase 9 production, Phase 10A source fidelity, Phase 10B semantic validation, Phase 10C saved-file checks, the source-grounding and SME/QA gates, and the existing prompt, video and Streamlit paths. [Mutation results](../samples/output/phase10d_pilot/LAYOUT_MUTATION_RESULTS.md) · [Regression run](../samples/output/phase10d_pilot/REGRESSION_TEST_RESULTS.txt) · [Visual findings](../samples/output/phase10d_pilot/SLIDE_BY_SLIDE_VISUAL_REVIEW.md)

Both Phase 10C pilot digests matched their published validation results. The original production ENG SHA-256 is `270f5d36bb3eeca693cd8f8620fa9e2a4caeccd09eabc1af89aa1fe223fa26bd` and the WH SHA-256 is `1de12581dcaade1d977ea025c170c9ba6edbe789e8bbb2d08628b3cabe7ddada`. Both matched before and after the adaptive pilot. The pilot used local fixtures and preview tools. Microsoft PowerPoint and COM were never launched for this phase.

Phase 10E can begin controlled validation hardening with these artifacts as review baselines. The planner is bounded to the supported graph families. Projection legibility for the portrait checklist and dense technical slide, additional source and layout shapes, desktop behavior, and SME/QA disposition remain open before production integration. The decks remain **REVIEW REQUIRED**.

## Pilot artifacts

- [ENG PPTX](../samples/output/phase10d_pilot/ENG_VISUAL_TRAINING_ADAPTIVE.pptx) · [ENG PDF](../samples/output/phase10d_pilot/ENG_VISUAL_TRAINING_ADAPTIVE.pdf) · [ENG before-and-after contact sheet](../samples/output/phase10d_pilot/ENG_BEFORE_AFTER_CONTACT_SHEET.png)
- [WH PPTX](../samples/output/phase10d_pilot/WH_VISUAL_TRAINING_ADAPTIVE.pptx) · [WH PDF](../samples/output/phase10d_pilot/WH_VISUAL_TRAINING_ADAPTIVE.pdf) · [WH before-and-after contact sheet](../samples/output/phase10d_pilot/WH_BEFORE_AFTER_CONTACT_SHEET.png)
- [Resolved page plans](../samples/output/phase10d_pilot/RESOLVED_PAGE_PLAN.json) · [Adaptive layout validation](../samples/output/phase10d_pilot/ADAPTIVE_LAYOUT_VALIDATION.json) · [Component placement crosswalk](../samples/output/phase10d_pilot/COMPONENT_PLACEMENT_CROSSWALK.json)
