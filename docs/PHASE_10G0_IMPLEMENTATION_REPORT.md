# Phase 10G0 semantic visual design proof of concept

**REVIEW REQUIRED** · **Selected source slices** · 10 December 2026

The standalone runner compares a fixed exact-source template with replayed visual design choices on the same seven topics. Source coverage is limited to these selected excerpts from ENG-047 and WH-082. The FastAPI, Streamlit, Phase 10F and Phase 9 entry points continue to use their existing generation paths.

## Repository audit

| Existing path | Finding |
| --- | --- |
| Teaching units, Phase 10F orchestration and Streamlit | The checkbox reaches `make_visual_review` and `build_full_visual_training`. The optional call is `suggest_teaching_units`, whose structured response is a set of wording lines. The next visual step calls `build_visual_slide_spec` deterministically. |
| Visual storyboard and specification | `project_unit` assigns component types from protected facets and controlled patterns. Recognized lifting, escalation, trial and handover cases get specific projections. A source clause with no supported decomposition stays a prose component. |
| Visual-spec and adaptive validators | `validate_visual_slide_spec` compares the components and relationships with the canonical projection. `validate_resolved_pages` rebuilds geometry and connector routing and compares the complete resolved plan. Those checks support a deterministic renderer and still run for existing workflows. |
| Saved-file validation and visual quality | The existing readback checks native objects, values, source assets, rendered text and readability. Phase 10G0 reuses editable PowerPoint primitives, LibreOffice rendering and readability measurement, with its own evidence and acceptance records. |

## Isolated implementation

| File | Responsibility |
| --- | --- |
| [operational_fact_graph.py](../src/ppt_builder/operational_fact_graph.py) | `OperationalFactGraph 1.0` binds exact source fields and protected facets to typed facts and relationships. Each witness carries the requirement ID, citation, offsets, original source spans and SHA-256 certificate. The pilot certifies adjacent actions and exact trigger-response connections within one requirement. |
| [visual_intent_provider.py](../src/ppt_builder/visual_intent_provider.py) | Builds the system and user messages from trusted facts and permitted design types. The configured OpenAI-compatible Instructor client is available through an explicit live flag and records provider usage when returned. |
| [visual_intent.py](../src/validation/visual_intent.py) | `AIVisualIntentProposal 1.0` accepts IDs, type, placement, optional bound asset or dataset IDs, fallback and design rationale. Validation freezes the factual payload and checks complete coverage and design eligibility. A verified trigger pair can use a native connection, a matrix or exact prose. |
| [visual_intent_rendering.py](../src/ppt_builder/visual_intent_rendering.py) | Uses existing native cards, tables, routes and typography. It adds an explicit checklist marker and a scoped parameter layout. Saved decks are reopened to verify exact source text and editable cells, connector bindings, source attribution, visible layout and review status. |
| [phase10g0_poc.py](../samples/phase10g0_poc.py) and [test_visual_intent_poc.py](../tests/test_visual_intent_poc.py) | Standalone acceptance runner, pilot/control manifests, design comparison and mutation suite. |

Run `.venv/Scripts/python.exe -B -m samples.phase10g0_poc` for the default hand-authored offline replay. The runner checks the original source PDF digest and the hashes of the selected archived Phase 10F teaching, grounding and visible crosswalk artifacts. It uses those existing strict grounding results. The POC does not reparse the SOP PDFs. Safe template fallback is recorded when an input cannot pass the renderer or provider gate. A failed attempt updates the pilot manifest without exposing an unverified deck. Rendering uses static native PowerPoint objects and headless LibreOffice.

The replay made zero live requests. There was no model or provider invocation and no token usage or charge. The exact message templates and case payloads are persisted per run in `PROMPT_MESSAGES.json`. The `--live` path uses `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL` and `LLM_API_KEY` when invoked. Its local test uses a stub completion with usage and an injected provider failure. A live latency or cost comparison requires a live run. Per-million token rates can be supplied to estimate that run's charge.

## Source slices and decisions

| Case | Source and requirement | Visual decision |
| --- | --- | --- |
| Engineering failed trial handover | ENG §7.4 p.5, `M06-REQ-003` | Two alternative conditions stay in one trigger group connected to the complete response, including the named recipients. |
| Warehouse damaged container | WH §7.4 p.5, `M06-REQ-003` | One group retains every alternative, with a single connection to the complete halt, contain, quarantine, tag and logging response. |
| Warehouse exterior MAL transfer | WH §7.2.1 p.4, `M04-REQ-003` | Four actions in their exact source order, with the duration bound and the recipient in the final step. |
| Warehouse lifting | WH §6.3 p.3, `M02-REQ-004` | The single-operator bound gets prominence inside its own scope panel. Heavy-container alternatives stay in a separate panel. |
| Engineering tool count | ENG §7.1 p.3 and §7.2.2 p.4, `M03-REQ-004` and `M04-REQ-005` | Two checklist checkpoints with their full conditions. No connector is inferred across the requirements. |
| Warehouse controlled room temperature | WH §7.3 p.4, `M05-REQ-002` | One native row keeps the applicability, limits and monitoring together. The pie proposal was rejected because the range gives no part-of-whole dataset. |
| Warehouse dispatch exception | WH §7.4 p.5, `M06-REQ-001` and `M06-REQ-002` | The general rule and tightly qualified exception use adjacent editable cells. |

Every arm covers nine requirements, 15 exact source blocks, 98 typed fact records and five relationships. The exact span text, normalized source evidence and physical native shape IDs or editable cell addresses are in the machine crosswalk. Fact count includes nested certified witnesses for such details as a comparator, unit or actor. It does not imply 98 independent source requirements.

The 37-slide Engineering and 34-slide Warehouse Phase 10F decks are the full-SOP references. The comparison uses a separate seven-slide fixed-template arm to isolate the choice of representation with the same facts. A native MAL process was added on the slice previously shown as prose. The two source decisions already use graphical forms in Phase 10F. The controlled-room-temperature native row also already exists in Phase 10F. This distinction keeps the replay from receiving credit for changes that were already available in the full-SOP renderer.

## Published run

Run `eb53c86d90a5417caa68037b0da7ba6d` completed in 39.752 seconds, including publication checks, rendering and saved-file verification. The seven selected designs and seven fixed controls rendered in LibreOffice. The manifest records 39 artifact digests, including both PowerPoints and seven individually editable mini-decks. Both Phase 9 production SHA-256 values and all 1,030 prior Phase 10F file digests matched before and after the run. [Current run manifest](../samples/output/phase10g0_poc/CURRENT_RUN.json)

| Evidence | Files |
| --- | --- |
| Editable static decks | [Visual intent](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/VISUAL_INTENT/VISUAL_INTENT.pptx) · [Fixed template](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/FIXED_TEMPLATE/FIXED_TEMPLATE.pptx) · [Standalone MAL process](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/MINI_DECKS/wh-mal.pptx) |
| Exact source and proof | [Fact graph](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/OPERATIONAL_FACT_GRAPH.json) · [Accepted intents](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/VISUAL_INTENT_VALIDATION.json) · [Rejected intents](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/REJECTED_INTENTS.json) · [Source-to-visual crosswalk](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/SOURCE_TO_VISUAL_CROSSWALK.json) |
| Provider and replay | [Exact message payloads](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/PROMPT_MESSAGES.json) · [Proposals](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/AI_VISUAL_INTENT_PROPOSALS.json) · [Invocation report](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/PROVIDER_INVOCATION_REPORT.json) |
| Visual review | [Before and after slide review](../samples/output/phase10g0_poc/BEFORE_AFTER_DESIGN_REVIEW.md) · [Contact sheet](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/BEFORE_AFTER_CONTACT_SHEET.png) · [Native and rendered validation](../samples/output/phase10g0_poc/runs/eb53c86d90a5417caa68037b0da7ba6d/VISUAL_INTENT/SAVED_AND_RENDERED_VALIDATION.json) |
| Regression | [Full offline suite, 458 passed](../samples/output/phase10g0_poc/REGRESSION_TEST_RESULTS.txt) · [Mutation and alternative-design tests, 33 passed](../samples/output/phase10g0_poc/NEGATIVE_MUTATION_RESULTS.txt) |

**Open for human review:** The 14 slide previews are engineering inspection evidence. Human design ratings, employee comprehension and SME/QA approval remain unassessed. The pilot has no published chart, swimlane or document zoom because its selected evidence does not certify those choices. Live model selection and pricing remain unmeasured. Phase 10G0 does not start full-SOP adoption.
