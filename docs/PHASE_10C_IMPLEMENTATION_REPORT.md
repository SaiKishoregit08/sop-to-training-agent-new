# Phase 10C editable visual PowerPoint renderer

**Review status** REVIEW REQUIRED · **Pilot date** 9 December 2026

The isolated renderer generated and verified 12 ENG-047 slides and one WH-082 slide from the saved Phase 10B VisualSlideSpec artifacts. Together the decks contain 36 verified native-backed components, 19 graph nodes and 14 attached PowerPoint connectors. Local rendering checks and slide-by-slide inspection covered all 13 slides. Both production primary decks match their original SHA-256 hashes.

## Implementation

| New file | Purpose |
| --- | --- |
| [visual_deck_layout.py](../src/ppt_builder/visual_deck_layout.py) | Physical pages for connected evidence groups, horizontal and vertical sequences, documented conditions, prerequisites, value cards and original artwork. Uses the existing text measurement and corporate slide geometry. |
| [visual_rendering.py](../src/ppt_builder/visual_rendering.py) | Revalidates the trusted Phase 10B spec against the 10A source plan. Builds native slide objects, attaches connectors, writes source notes and reopens the resulting file for validation. |
| [visual_pptx.py](../src/validation/visual_pptx.py) | Independent readback of the verified page plan and serialized PowerPoint shapes, endpoint XML, notes, pictures and review status. |
| [phase10c_visual_training.py](../samples/phase10c_visual_training.py) | Offline pilot generator, production-hash check, original-art extraction, mutation runner, LibreOffice PDF and PNG export and bounded desktop animation attempt. |
| [test_visual_powerpoint.py](../tests/test_visual_powerpoint.py) | Tests both valid decks, unsafe saved-object changes, trusted input gates, and a stacked decision fallback with a correctly attached native edge. |

Run `.venv/Scripts/python.exe -B -m samples.phase10c_visual_training` from the repository root. Source parsing, provenance, existing layouts, default PPTX generation, API and prompt/video paths retain their previous entry points and contracts. The pilot reads the original referenced picture bytes from the verified production copies and rechecks their hashes before embedding.

## Native layout and visible facts

| Pilot | Physical slides | Native-backed components | Graph nodes | Attached connectors | Original images |
| --- | ---: | ---: | ---: | ---: | ---: |
| ENG-047 | 12 | 33 | 17 | 13 | 3 |
| WH-082 | 1 | 3 | 2 | 1 | 0 |

- **ENG-047.** Separate pre- and post-maintenance reconciliation displays retain their different timing and form rows. The trial rail preserves personnel clearance, padlock removal, utility restoration and the verified no-load run. The 15-minute and ≤65 °C value displays sit beside the steps and monitoring text. The failed-trial condition leads to aborting handover, with explicit OUT OF SERVICE retention and Engineering Supervisor and QA notifications. The pre-shift interlock row remains a separate reference context. The handover fan shows the combined satisfactory-results and supervisor-verification prerequisite, with a separate connector chain for tag removal, label update and joint sign-off. Cleaning, the no-abnormal-noise form criterion and the required record actions remain visible. Three preserved originals occupy dedicated reference slides.
- **WH-082.** A 48 pt **≤20 kg** hero value sits above the **manual lifting · per single operator** scope. The separate **>20 kg** drum/bulk-container condition has one native connector to the original hydraulic drum lifter, pallet jack or two-person mechanical assist alternatives.
- **PowerPoint object model.** Card backgrounds and every instructional label are native shapes or text boxes. The crosswalk binds the Phase 10B component and node IDs to saved native shape IDs. The edge report binds every edge ID to the native connector and its start/end attachment IDs and sites. Original illustrations and tables remain exact embedded source pictures.

The decision layout can switch to stacked editable condition/response rows when a side-by-side pair does not fit. Its verified edge remains attached. Independent supporting cards may continue on the next slide. An unsupported connected graph is held if it cannot fit intact with a readable native layout.

## Saved-deck validation

The validator independently rebuilds the physical layout from the verified storyboard. It checks source-linked labels, conditions and quantitative scopes, PowerPoint object types and IDs, page and shape geometry, visibility, layer order, arrowheads, stroke visibility, native `p:cxnSp` endpoints and connection sites, original picture checksum/crop, complete source notes, and REVIEW REQUIRED metadata. It rejects extra objects or invented branches. A connector must preserve both its expected XML binding and the visible contact points on its nodes. Notes contain the exact source evidence while critical instructions remain on the slides.

Both prototypes passed with zero blocking saved-object or rendered-text findings. **23 saved-deck mutations** and **3 input mutations** were held. The held cases include wrong values or comparator, absent scope, removed failure response, changed notification actor, reversed/detached/redirected connector, invented or missing branch, invisible connector, covered/hidden value, lost source citation or notes, changed image bytes or crop, changed review status, clipping, an off-slide node, and duplicate visual IDs. The input cases cover a pending storyboard, a source-tampered storyboard, and invalid original artwork bytes.

## Visual QA and comparison

LibreOffice rendered all 13 pages, and every page was inspected at PNG resolution. The trial instruction is split into a readable four-step rail, and the failure and handover prerequisites have separate diagrams. The WH slide has a visible numeric hierarchy and a single verified heavier-container connection. The original form appendix still has small source labels; ENG slides 6 and 8 carry sparse-content review advisories. Two technical table pictures and the checklist retain the original-art readability advisory. Review these at the intended projection distance. The complete findings are in the [slide-by-slide report](../samples/output/phase10c_pilot/VISUAL_INSPECTION_REPORT.md).

In the compared examples, ENG Phase 9 trial and failure slides contained 85 and 55 body words. Their pilot counterparts contain 61 and 42, with four and one attached connectors. WH Phase 9 slide 9 contained 82 body words with no attached connector. The WH pilot has 43 and one attached connector; the ≤20 kg value has a distinct 48 pt display. Body-area footprints in the [comparison](../samples/output/phase10c_pilot/PHASE9_VS_PHASE10C_COMPARISON.md) are shape bounds rather than measured ink. These differences support improved instructional structure. Operator comprehension remains unmeasured.

Desktop PowerPoint was registered and the ENG ordered-reveal attempt hit the 45-second limit. Neither animated output was published. Both static pilots remain verified. The existing production animation policy and animated decks were untouched.

## Regression and production preservation

- The full offline regression run passed **340** tests in 273.87 seconds, including all 314 inherited tests and 26 Phase 10C tests at collection. The final focused run passed **28** tests in 25.38 seconds, including the added invisible-connector and layer-covering checks. See the [full regression result](../samples/output/phase10c_pilot/REGRESSION_TEST_RESULTS.txt).
- The original ENG-047 hash is `270f5d36bb3eeca693cd8f8620fa9e2a4caeccd09eabc1af89aa1fe223fa26bd`. The original WH-082 hash is `1de12581dcaade1d977ea025c170c9ba6edbe789e8bbb2d08628b3cabe7ddada`. Both match the prior production validation reports.
- No external model or PPT service was needed. Both decks preserve the visible **REVIEW REQUIRED** footer and review metadata.

## Phase 10D readiness

Phase 10D can begin a controlled adaptive-composition prototype using the verified native components and object-level diagnostics. Preserve the edge and facet constraints while testing how much content can share a page without weakening readable scope or citation coverage. The two pilots establish support for their bounded graph shapes. Larger connected structures, additional layouts, desktop animation readback, and classroom projection remain review work before any production rollout.

## Pilot files

- [ENG_VISUAL_TRAINING.pptx](../samples/output/phase10c_pilot/ENG_VISUAL_TRAINING.pptx) · [ENG PDF](../samples/output/phase10c_pilot/ENG_VISUAL_TRAINING.pdf) · [ENG contact sheet](../samples/output/phase10c_pilot/ENG_CONTACT_SHEET.png)
- [WH_VISUAL_TRAINING.pptx](../samples/output/phase10c_pilot/WH_VISUAL_TRAINING.pptx) · [WH PDF](../samples/output/phase10c_pilot/WH_VISUAL_TRAINING.pdf) · [WH contact sheet](../samples/output/phase10c_pilot/WH_CONTACT_SHEET.png)
- [PPTX_OBJECT_CROSSWALK.json](../samples/output/phase10c_pilot/PPTX_OBJECT_CROSSWALK.json) · [CONNECTOR_VERIFICATION.json](../samples/output/phase10c_pilot/CONNECTOR_VERIFICATION.json) · [VISUAL_RENDER_VALIDATION.json](../samples/output/phase10c_pilot/VISUAL_RENDER_VALIDATION.json)
- [VISUAL_INSPECTION_REPORT.md](../samples/output/phase10c_pilot/VISUAL_INSPECTION_REPORT.md) · [PHASE9_VS_PHASE10C_COMPARISON.md](../samples/output/phase10c_pilot/PHASE9_VS_PHASE10C_COMPARISON.md)

