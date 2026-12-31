# Phase 10G0.1 semantic decomposition and instructional design

**REVIEW REQUIRED** · 10 December 2026

This is an isolated evaluation for 13 topics from ENG-047 and WH-082. It uses the same ten topics from the Phase 10G0 live evaluation and three additional source cases. Phase 10F and Phase 10G0 remain pinned comparison controls. The outputs are static editable PowerPoint reviews rendered in LibreOffice.

## What the Phase 10G0 evaluation showed

| Previous topic | Diagnosis |
| --- | --- |
| Failed trial handover | Phase 10G0 kept the trigger but grouped abort, equipment status and notification in one prose response. Phase 10F had stronger hierarchy. The constraint was response grouping and rendering. |
| Damaged container | Both previous decks treated the condition and multi-action response as two paragraphs. The trigger was understood. The representation did not expose the individual response actions. |
| Exterior material airlock transfer | The live process was clearer than the Phase 10F paragraph. The existing certified action sequence made this possible. |
| Manual lifting and heavy containers | The live model selected prose. It preserved the source but lost the prominent scoped comparators and separate handling alternatives that Phase 10F already rendered. |
| Tool count and reconciliation | The live model selected prose and compressed the reassembly and reconciliation flow. The issue was visual selection and previously pre-grouped action spans. |
| Controlled room temperature | The model requested two isolated emphasis facts for a single-value hero. The validator held the design because the complete range belongs with its applicability and monitoring. |
| Single-batch rule and dispatch exception | The live model used prose bands even though the rule and narrow exception were separate certified obligations. |
| Cleanroom receipt and pass-box handling | The Phase 10G0 process made the source-listed actions and transfer time easier to locate. Its units already existed before the model was asked to choose a design. |
| Cold-chain excursion escalation | The live conditional diagram distinguished arrival review from the complete trigger and response. It still kept containment and notification as a combined text block. |
| Idle status and return to service | The live model used one prose block. The exception and return requirements remained faithful but were hard to scan independently. |

These ten results distinguish three different problems. The model sometimes chose prose despite usable source structure. Some accepted formats hid hierarchy inside a large text box. The temperature hero was a scope problem and correctly failed validation.

## New proof and rendering path

| File | Purpose |
| --- | --- |
| [semantic_decomposition.py](../src/ppt_builder/semantic_decomposition.py) | Versioned source, proposal and atom contracts. It binds the complete source statement, citations, protected facets and exact witnesses to the archived strict source result. An independent grammar checks candidate boundaries and relationship meaning. |
| [semantic_visual_planning.py](../src/ppt_builder/semantic_visual_planning.py) | Existing Instructor/OpenAI client, blinded prompts, provider telemetry and design selection after semantic verification. Technical emphasis must preserve a complete source expression. Unsupported charts and document zoom are held because the selected sources supply no certified data or image regions. |
| [semantic_visual_rendering.py](../src/ppt_builder/semantic_visual_rendering.py) | Reuses the existing native PowerPoint panels, text, technical table, connector and readability primitives. An escalation connects the verified trigger to the response group while keeping each required action individually editable. Saved-file readback checks shape order, source notes, the actual body text or table cells, connector binding and rendered readability. |
| [phase10g01_pilot.py](../samples/phase10g01_pilot.py) | Isolated acceptance runner, provider and fallback provenance, pinned control images, side-by-side comparisons and artifact hashes. |
| [test_semantic_decomposition_pilot.py](../tests/test_semantic_decomposition_pilot.py) | Independent semantic, quantity, connector, visibility, saved-object and chart mutations. |

The old live evaluation started from presegmented facts and allowed the model to select a format. Phase 10G0.1 starts from complete certified statements and their exact protected evidence. The model proposes where whole display units begin, optional relationships and a visual type. It never writes the operational display wording. The verifier reconstructs the source text at certified boundaries and retains nested roles, values, prerequisites and exception qualifiers inside their owning clauses. It checks that the atoms reassemble to the entire source statement and attaches every applicable protected facet. An exact phrase is insufficient to create a relationship where the grammar has no proof.

The contract distinguishes source-listed order from explicit chronology. It only draws a connector where current source evidence supports the relationship. For example, numbered airlock steps follow the source's listing and do not imply a verified handoff or extra dependency. Where a model output fails, the proposal remains held. The local fallback is independently derived from exact source, with separate provenance. Unresolved boundaries can still remain as exact prose.

## Holdout design

The three added topics are ENG-047 non-like-for-like spare replacement (§7.4 p. 5), WH-082 rejected material cage and key custody (§7.4 p. 5), and WH-082 unsealed staging hold (§7.3 p. 5). The generic boundary rules were implemented before selecting these holdouts. The model received complete source statements and protected facets with neither the Phase 10F layouts, the prior model's choices, nor per-topic target anchors or designs. The repeat prompts used the same source inputs as their primary calls.

## Provider scope

The user authorized thirteen source topics and three repeated holdout calls for the first pass, then one additional follow-up call for each of the same thirteen topics. The configured alias is `gpt-4o-mini`, and the provider reported OpenAI `gpt-4o-mini-2024-07-18`. Credentials and raw provider exception messages were kept out of the artifacts. Token figures come from captured provider completion objects and do not establish billed cost. The API did not return pricing.

The follow-up isolates the partitioning question. It adds generic instructions to keep embedded values and roles in their owning block and to leave optional relationship assertions empty. The same verifier still checks every atom and independently applies only documented relationships. That follow-up tests boundary and visual selection, while the first pass also tests model-authored relationship proposals.

## First live pass and holdout repeats

The first pass received provider response IDs for all 13 primary topics and three repeats. Nine primary responses parsed as proposals. Four primary responses exhausted structured validation. All nine parsed primary proposals were held by the independent semantic verifier. Common failures were nested quantities or recipients asserted as independent display units, omitted action boundaries, and unsupported chronology or prerequisite claims. For the staging holdout, the primary response's field boundaries were usable, but it asserted a source-listed sequence between table fields. The verifier held the whole proposal.

Two holdout repeats returned structured proposals again. Both repeated the same unit lists and visual choices as their corresponding primary responses and changed the relationship assertions. Both were still held. The spare-replacement holdout failed the structured schema in both calls. The first run recorded 30,548 input and 7,560 output tokens from the available completion records, with 125.862 seconds of cumulative call wall time. The deck from that run uses separately verified local decomposition, never a rejected model proposal. [First provider report](../samples/output/phase10g01_pilot/runs/f10bc6898bfb4ac6aa2b920668a6c2ae/PROVIDER_INVOCATION_REPORT.json) · [First semantic holds](../samples/output/phase10g01_pilot/runs/f10bc6898bfb4ac6aa2b920668a6c2ae/SEMANTIC_VALIDATION.json) · [First local-layout deck](../samples/output/phase10g01_pilot/runs/f10bc6898bfb4ac6aa2b920668a6c2ae/C_TRIAL/DECOMPOSED_TRAINING.pptx)

## Follow-up results

| Measure | First pass including repeats | Partition follow-up |
| --- | ---: | ---: |
| Provider calls with returned completion IDs | 16 | 13 |
| Primary proposals parsed | 9 of 13 | 10 of 13 |
| Primary proposals held at semantic validation | 9 | 10 |
| Primary requests held at structured parsing | 4 | 3 |
| Primary model decompositions accepted | 0 | 0 |
| Reported input tokens | 30,548 | 29,128 |
| Reported output tokens | 7,560 | 5,350 |
| Cumulative call wall time | 125.862 s | 109.452 s |
| End-to-end elapsed time | 153.286 s | 145.834 s |

The two prompt envelopes have identical source payload digests. The follow-up improved schema parsing by one topic and reduced some extra inline fragments. It did not produce an accepted live decomposition. In the cleanroom-receipt and cold-chain cases the main units were recoverable, but the model still included an unsupported trigger or an unsourced relationship witness. The staging response again claimed order across technical columns. The verifier held each proposal and the separately proven local layout supplied the displayed source text. No rendered slide is represented as an accepted model design. [Follow-up provider telemetry](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/PROVIDER_INVOCATION_REPORT.json) · [Follow-up structured proposals](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/AI_VISUAL_INTENT_PROPOSALS.json) · [Semantic decisions](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/SEMANTIC_VALIDATION.json)

## Published source and presentation evidence

The published C set covers **15 requirements, 77 protected facets, 46 exact source atoms and 21 independently verified relationships**. All 13 slides passed the saved native object, text, connector and LibreOffice checks. Every standalone mini-deck matched the instructional objects on its corresponding reviewed combined slide. Both live-run manifests verified **1,378 protected existing files** and bound 74 new artifacts each. The two Phase 9 production SHA-256 values and the Phase 10F and Phase 10G0 artifact digests matched before and after the pilot.

| Evidence | Artifact |
| --- | --- |
| Editable review and rendered proof | [13-slide PowerPoint](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/C_TRIAL/DECOMPOSED_TRAINING.pptx) · [Rendered PDF](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/C_TRIAL/RENDERED_DECK.pdf) · [Saved-file validation](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/C_TRIAL/SAVED_AND_RENDERED_VALIDATION.json) |
| Exact source and protected meaning | [Semantic decomposition](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/SEMANTIC_DECOMPOSITION.json) · [Source-to-visual crosswalk](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/SOURCE_TO_VISUAL_CROSSWALK.json) · [Visual decisions and fallbacks](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/VISUAL_SELECTION_REPORT.json) |
| Actual A/B/C comparisons | [Per-topic engineering review and contact sheets](../samples/output/phase10g01_pilot/VISUAL_QUALITY_COMPARISON.md) · [Stronger design retained for each topic](../samples/output/phase10g01_pilot/RETAINED_DESIGN_SELECTION.json) |
| Native mini-deck examples | [Damaged-container escalation](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/MINI_DECKS/wh-damage.pptx) · [Complete temperature range](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/MINI_DECKS/wh-crt.pptx) · [Replacement controls](../samples/output/phase10g01_pilot/runs/36aae9d0859f46cc96444d93f2b83d5f/MINI_DECKS/eng-spares-holdout.pptx) |
| Run and regression coverage | [Current run manifest](../samples/output/phase10g01_pilot/CURRENT_RUN.json) · [24 focused mutation and fidelity tests](../samples/output/phase10g01_pilot/NEGATIVE_MUTATION_RESULTS.md) · [Full offline suite, 486 passed](../samples/output/phase10g01_pilot/REGRESSION_TEST_RESULTS.txt) |

The engineering comparison prefers six independently decomposed views for teaching their selected instruction. It retains Phase 10F for five topics and Phase 10G0 for two. The strongest improvements are separately readable escalation actions, the idle-return prerequisite and full parameter values with their conditions. Failed handover improved over the Phase 10G0 prose response but still benefits from Phase 10F's hierarchy. Lifting also remains clearer in Phase 10F. The rejected-material cage remains prose, and the long dispatch exception still requires careful reading. Neither of those cards supports a larger claim about understanding unfamiliar instructions.

## Readiness decision

The main limitation is the **model and verifier's semantic interface**. The live model repeatedly submitted embedded facts as complete blocks and asserted relationships absent from source. The independent gate held those errors. The local source grammar can certify several useful decompositions, but some structures remain indivisible. Layout hierarchy is a secondary limitation for lifting, handover and longer exception passages. Keep **Phase 10G1 on hold**. The evidence supports improving how semantic unit proposals distinguish embedded facts and optional relationships, then evaluating a stronger layout hierarchy against the pinned controls. The isolated source-fidelity and rendering pipeline is available for further blinded testing. Trainer and SME/QA approval remain open.
