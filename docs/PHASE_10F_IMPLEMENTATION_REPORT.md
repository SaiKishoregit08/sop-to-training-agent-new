# Phase 10F full-SOP visual training integration

**Disposition** REVIEW REQUIRED · **Pilot only** · **Date** 10 December 2026

Choose **Visual training deck** in the React workbench to use this workflow. It accepts an original SOP PDF and produces a separately published, editable review deck only after strict source grounding, complete visible coverage, saved-file validation and applicable rendered checks. The source-approved SOP and the generated training deck retain separate dispositions.

## Integration boundaries

| Stage | Implementation |
| --- | --- |
| Upload and First Stage | The React workbench sends the original PDF to `POST /api/v1/sops/generate-pptx-from-pdf?presentation_mode=visual_training`. `src/api/main.py` reuses the same isolated upload, parser, Phase 9 deterministic inventory, eligibility and strict grounding used by the saved production path. The full inventory is rebuilt for every run. |
| Teaching | Every eligible requirement is assigned to an activity scope using the existing lesson grouping and source order. Connected procedures and source decisions retain their own verified teaching units. Independent related clauses share physical pages when they fit. Nonbinding definitions and bibliography use supporting placement. Unsupported decomposition retains the complete exact source clause and is recorded. Optional AI wording still passes the existing Phase 10A verifier. |
| Visual semantics | Phase 10B reconstructs VisualSlideSpec 1.0 from the verified teaching units. Native diagrams are reserved for explicit source relationships. A whole operational table can use real editable columns and rows. Numeric limits, units, conditions and responses stay in their source context. The pilot never infers a branch from an unsupported fallback. |
| Physical composition | Phase 10D places the source-backed cards, graphs and tables, fitting comparable content where safe. The plan carries per-page component IDs, placements, citations and continuation decisions. Original images remain separate supporting slides with exact bytes. |
| Forms | Phase 10E.1 certifies selected rows at the raw-PDF ingestion boundary and checks pixels, coordinates, labels, and attribution on the saved deck. The engine retains the complete original for ambiguous or unlinked rows. Form excerpts and their exact editable cues are supporting views. |
| Final QA | Phase 10C reads back the actual PPTX. Native technical cells are checked individually, including scope, comparator text and row order. Phase 10E and LibreOffice check the visible presentation. The crosswalk verifies source facets against the actual visible teaching components and requires main placement for essential requirements. The persisted reports carry unresolved readability and instructional findings. |
| Safe publication | The pilot uses `samples/output/phase10f_pilot/<SOP_ID>/runs/<run_id>/` and a validated `ACTUAL_PPT.pptx` alias, with checksums and source revision in `CURRENT_RUN.json`. A blocked attempt returns diagnostics for its own run and withdraws the pilot alias. Prior successful bytes remain in their historical run. The production publisher and direct production artifacts continue under `samples/output/actual_ppt/`. |

The review bundle includes the run state, source identity, verified requirements, main and supporting counts, and current download. Native PowerPoint animation is deferred. The opt-in route never calls desktop COM. API errors invalidating a submitted deck withhold the PPTX. Review findings accompany verified static decks.

## Implementation files

| File | Change |
| --- | --- |
| [main.py](../src/api/main.py) and [React workbench](../frontend/src/main.jsx) | Visual training API, review status, and download. |
| [visual_training_artifacts.py](../src/api/visual_training_artifacts.py) | Phase orchestration, source/visible coverage, form integration, rendered previews, reports and isolated publication. |
| [full_visual_training.py](../src/ppt_builder/full_visual_training.py) | Complete eligible scope and full-SOP teaching, semantics, adaptive planning and saved-deck entry point. |
| [teaching_units.py](../src/ppt_builder/teaching_units.py) and [visual_storyboard.py](../src/ppt_builder/visual_storyboard.py) | Source-preserving complete-scope grouping, bounded decisions, references and source-supported artwork placement. |
| [visual_technical_references.py](../src/ppt_builder/visual_technical_references.py) and [rendering.py](../src/ppt_builder/rendering.py) | Shared native PowerPoint table primitives and exact saved-cell validation. |
| [visual_deck_layout.py](../src/ppt_builder/visual_deck_layout.py), [adaptive_visual_layout.py](../src/ppt_builder/adaptive_visual_layout.py) and [visual_rendering.py](../src/ppt_builder/visual_rendering.py) | Bounded packing, native table placement, and readable chrome. |
| [visual_spec.py validator](../src/validation/visual_spec.py), [visual_pptx.py](../src/validation/visual_pptx.py) and [visual_quality.py](../src/validation/visual_quality.py) | Rebuild and verify the full-scope certificate, actual native table rows, graphs, artwork and readability. |
| [phase10f_full_sop.py](../samples/phase10f_full_sop.py) and [test_full_visual_training.py](../tests/test_full_visual_training.py) | Original-PDF acceptance, source reconciliation, synthetic scaling and targeted regression coverage. |

Run `.venv/Scripts/python.exe -B -m samples.phase10f_full_sop` from the repository root. This runner replays only the category selection. It extracts complete fresh inventories from the input PDFs and uses deterministic teaching during acceptance. The archived Phase 9 inventories are read after generation for independent control comparison. No real external provider evaluation was performed. `--scale` exercises the local synthetic size ladder through editable saved-file readback.

## End-to-end results

| Source | Pages | Verified source requirements with visible placements | Teaching units | Visual components | Graphs / connectors | Editable technical tables / rows | Original images | Main / supporting slides |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `SOP_ENG_047(T05-07).pdf` | 7 | 54 / 54 | 21 | 79 | 7 / 15 | 4 / 13 | 5 | 25 / 12 |
| `SOP_WH_082(T05-08).pdf` | 7 | 54 / 54 | 22 | 58 | 2 / 2 | 5 / 13 | 5 | 27 / 7 |
| `SOP-TEST-833.pdf`, checked-in cleaning fixture constructor | 1 | 6 / 6 | 6 | 7 | 1 / 1 | 0 / 0 | 0 | 6 / 0 |
| `SOP-TEST-904.pdf`, checked-in cross-page procedure fixture constructor | 2 | 4 / 4 | 3 | 4 | 0 / 0 | 0 / 0 | 0 | 3 / 0 |

All four inputs passed strict source grounding, the storyboard certificate, saved-file verification and headless rendering for all 80 slides. The two original PDFs match the archived Phase 9 inventory controls on all 54 complete requirement records. Each visible placement in the source crosswalk identifies the verified teaching unit, protected facets, component, native shape or table and physical slide. Every protected facet for the 47 essential Engineering requirements and 48 essential Warehouse requirements has main teaching coverage. The original source art retained its checksum in each case. The fixture with a procedure spanning pp. 1–2 kept the cross-page exact clause after diagram fallback. Pilot manifests were rehashed from disk and matched the current deck aliases and source files. No blocker remained in the published runs. Instructional acceptance remains incomplete on every deck.

| Source | Accepted verified transformations | Exact-source units | Units with fallback advisories | Held units in published plan |
| --- | ---: | ---: | ---: | ---: |
| Engineering | 7 | 14 | 7 | 0 |
| Warehouse | 1 | 21 | 14 | 0 |
| Cleaning fixture | 1 | 5 | 3 | 0 |
| Cross-page procedure fixture | 0 | 3 | 1 | 0 |

Fallback advisories can occur in a unit that contains verified source or transformation content. Engineering's three certified checklist rows are presented on two supporting slides at 450 DPI and above the 16 pt apparent-size floor. Its two complete originals on slides 34–35 retain their high-severity readability findings. Warehouse's complete escalation form on slide 34 has the same high-severity finding, and neither Warehouse blank form had a uniquely linked teaching row. These original-artwork findings are carried in the published review bundles. [Slide-by-slide review](../samples/output/phase10f_pilot/SLIDE_BY_SLIDE_PRESENTATION_REVIEW.md)

| Source | Editable PowerPoint | Published evidence |
| --- | --- | --- |
| Engineering | [ACTUAL_PPT.pptx](../samples/output/phase10f_pilot/SOP-ENG-047/ACTUAL_PPT.pptx) | [Manifest](../samples/output/phase10f_pilot/SOP-ENG-047/CURRENT_RUN.json) · [Rendered PDF](../samples/output/phase10f_pilot/SOP-ENG-047/runs/f64c5927f7ad40ca86ebe7b57b464821/RENDERED_DECK.pdf) · [Source crosswalk](../samples/output/phase10f_pilot/SOP-ENG-047/runs/f64c5927f7ad40ca86ebe7b57b464821/SOURCE_TO_FINAL_SLIDE_CROSSWALK.json) |
| Warehouse | [ACTUAL_PPT.pptx](../samples/output/phase10f_pilot/SOP-WH-082/ACTUAL_PPT.pptx) | [Manifest](../samples/output/phase10f_pilot/SOP-WH-082/CURRENT_RUN.json) · [Rendered PDF](../samples/output/phase10f_pilot/SOP-WH-082/runs/83753b9bef19417abbf66359ee1c5baf/RENDERED_DECK.pdf) · [Source crosswalk](../samples/output/phase10f_pilot/SOP-WH-082/runs/83753b9bef19417abbf66359ee1c5baf/SOURCE_TO_FINAL_SLIDE_CROSSWALK.json) |
| Cleaning | [ACTUAL_PPT.pptx](../samples/output/phase10f_pilot/SOP-TEST-833/ACTUAL_PPT.pptx) | [Manifest](../samples/output/phase10f_pilot/SOP-TEST-833/CURRENT_RUN.json) · [Rendered PDF](../samples/output/phase10f_pilot/SOP-TEST-833/runs/3a2f95326719441188cb139466e11f26/RENDERED_DECK.pdf) |
| Cross-page procedure | [ACTUAL_PPT.pptx](../samples/output/phase10f_pilot/SOP-TEST-904/ACTUAL_PPT.pptx) | [Manifest](../samples/output/phase10f_pilot/SOP-TEST-904/CURRENT_RUN.json) · [Rendered PDF](../samples/output/phase10f_pilot/SOP-TEST-904/runs/f976eb2b589a48649a910f3989c89e4b/RENDERED_DECK.pdf) |

Every run directory contains the source coverage and inventory, teaching plan and verification, storyboard and verification, resolved plan, saved-PPTX object verification, final report, instructional and readability reports, source-to-final-slide crosswalk, applicable form verification, rendered PDF, one PNG per slide and contact sheets. The final report and manifest record the hash of the downloadable file. When a deck has a form supplement, the saved-object report records the normalized base portion that the validator reads back from the final file. `FORM_VALIDATION.json` covers the appended pages and checks that the base portion is preserved. [Consolidated PDF acceptance results and production checksum controls](../samples/output/phase10f_pilot/END_TO_END_RESULTS.json)

## Scope and presentation decisions

The planner grouped related independent guidance into source-topic bands for the two orientations, role groups, safety and prerequisites, procedural safeguards, and records. It also combined editable rows by technical scope. After the initial pages were composed, the adaptive pass merged supporting definition bands from baseline pages 28–29 in each deck and enlarged Engineering's handover labels while preserving the graph. Connected maintenance steps and explicit decisions remained intact. The phase retained source guidance when a source relationship was insufficient for a diagram.

Engineering retained distinct continuations for exclusions, roles, the dedicated-tool table row, safety, pre-checks, the work and trial checklist references, records and definitions. Warehouse retained distinct continuations for exclusions, roles, the scale row, readiness, receipt, the transit row and records. The placement and decision entries list each physical continuation and considered merge. The comparison and visual inspection identify the densest slides and the sparse pages requiring SME or trainer review. [Phase 9 comparison](PHASE9_VS_PHASE10F_COMPARISON.md)

## Large SOP readiness

| Pages | Verified source claims | Static slides | Extraction / grounding / composition and readback (s) | Process peak working set (MiB) |
| ---: | ---: | ---: | ---: | ---: |
| 10 | 19 | 10 | 5.05 / 0.01 / 0.77 | 348.3 |
| 30 | 59 | 30 | 10.01 / 0.10 / 1.67 | 359.3 |
| 60 | 119 | 60 | 28.37 / 0.23 / 4.20 | 369.6 |
| 120 | 239 | 120 | 43.54 / 0.94 / 9.13 | 401.6 |

Each test is a synthetic SOP using simple text-based numbered obligations. The measurements are cumulative process high-water marks covering the offline benchmark process. Rendering, full visual inspection, and representative long documents with complex figures, scanned pages, and ambiguous layouts remain untested at these lengths. Local classification receives a bounded excerpt, and default teaching generation is deterministic. Optional teaching proposals are evaluated per unit. A 120-slide single-file result is a reason to add modular delivery by source topic, with one immutable cross-module coverage index, before expanding operational use. [Benchmark evidence](../samples/output/phase10f_pilot/LARGE_SOP_BENCHMARK.json)

## Regression and release status

All **425 offline tests passed**, including eight Phase 10F tests. Coverage includes isolated publication and stale-file prevention, the real Streamlit opt-in workflow, original artwork, wrong physical placement, typed table scope mutation, rejected AI wording, a cross-page procedure and a simulated 30-page layout hold with retained source diagnostics. The Phase 9 production SHA-256 values matched before and after the acceptance run. [Regression evidence](../samples/output/phase10f_pilot/REGRESSION_TEST_RESULTS.txt)

Visual Training Mode can enter wider controlled SOP testing. Default deployment remains open pending user comprehension, classroom readability, representative long-SOP testing, and SME and QA review. [Remaining gaps](PHASE_10F_REMAINING_GAPS.md)
