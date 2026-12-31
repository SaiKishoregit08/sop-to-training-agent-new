# Production PowerPoint from an original SOP

In the React workbench, upload an SOP PDF and select **Editable PowerPoint**. Enable **Save verified PowerPoint on server** in **Generation settings** to publish a saved deck. **Balanced** is the default training mode. **Concise** consolidates introductory material when it fits. **Comprehensive** preserves more source wording in the teaching layouts. All modes use the same source requirements and release gates.

## Production flow

1. `src/api/main.py` receives the PDF and calls the configured First Stage parser. PyMuPDF captures native tables and original visuals. Reviewed figure regions stay separate from nearby numbered procedure text. Its raster-only warning blocks publication when page text is unavailable.
2. `src/first_stage/pdf_inventory.py` reads document control, preserves page-bounded clauses and chronological steps, and maps the inventory to the existing T05 package. It retains both pages in the existing citation fields when the same clause crosses a page boundary. The model selects the supported category. Requirement statements and table values come directly from the parsed source. A one-column table returned by the PDF detector can be reconstructed when the positioned text proves the separate glossary columns.
3. `src/validation/source_grounding_gate.py` independently checks page and section coverage, exact claim evidence, quantities, table obligations, and numbered step order before instructional design. A confirmed missing or altered mandatory obligation yields **FAIL**. Unresolved source uncertainty yields **REVIEW REQUIRED**. Either source status blocks publication on the saved PDF path.
4. The builder uses the validated package and the existing instructional plan. Procedures use ordered actions, technical values are highlighted, and uniquely supported failure responses are placed beside the actions they govern. Background may be shortened only when it passes the existing wording checks. The optional structured storyboard can select validated titles, wording, and layouts. Blank forms and original visuals remain available in the deck and its supporting artifacts.
5. The saved-file gate reopens the editable PowerPoint and checks requirement coverage, exact values and citations, editable table cells, source image fidelity, and prohibited assessment content. The optional local preview checks the rendered file. The generated training deck remains **REVIEW REQUIRED** for SME/QA, even when the source SOP is approved and automated grounding passes.

## Publication and download

`POST /api/v1/sops/generate-pptx-from-pdf?save_actual=true` runs the saved workflow. Set `animate=true` to request native animation from local Windows PowerPoint. The static deck remains available if animation is unavailable. Disabling saved mode uses the existing request-local ZIP workflow. The external PPT API and prompt generation have separate entry points.

| Artifact | Location and purpose |
| --- | --- |
| `ACTUAL_PPT.pptx` | `samples/output/actual_ppt/<SOP_ID>/`, the current validated editable deck |
| `ACTUAL_PPT_ANIMATED.pptx` | Current animated export when available, plus the verified run copy and animation report |
| `CURRENT_RUN.json` | The latest published run and its exact disk paths |
| `VALIDATION_REPORT.json` and `TRACEABILITY_REPORT.json` | Saved checks, source IDs and citations, and visual placements |
| `SOURCE_INVENTORY.json` | The exact Intermediate JSON used for the saved plan, with no temporary asset paths |
| `SOURCE_GROUNDING_REPORT.json` | Source-specific PASS, REVIEW REQUIRED, or FAIL and requirement evidence when extraction reached the source gate |
| `TRAINING_SLIDE_PLAN.json` | Teaching topics, source IDs, and storyboard diagnostics when a plan was built |
| `ACTUAL_PPT_RUN.json` | The attempt’s status, run directory, and published paths when available |

Reports are stored under `samples/output/actual_ppt/<SOP_ID>/runs/<run_id>/`. The workbench provides the current attempt’s review bundle. A blocked attempt saves diagnostics and leaves the current validated static deck in place. Run snapshots preserve earlier deck bytes when a later successful run replaces the current copy.

PowerPoint readback verifies the native effects, their target order and duration, and source content fidelity. An SME or QA reviewer must still review slide-show playback, original form readability, and any instructional placement findings before use.
