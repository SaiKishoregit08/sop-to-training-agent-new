# Phase 2 PowerPoint content understanding

## What was losing context

The reader flattened table rows into semicolon-separated strings. The local writer had to guess which punctuation marked a cell boundary, so punctuation inside a specification could look like a new column. The AI received those same flattened rows and a list of shape kinds. Native headers, row membership, merged cells, indentation, and group anchors were unavailable as explicit relationships. The old callout check also relied on matching a numeric substring, which could confuse different values or bounds.

## Implementation

- `read_presentation()` and `_table_rows()` retain native table coordinates, headers, cells, spans, source-column information, and the evidence ID of each narrated row. They also preserve original text paragraphs, indentation, group anchors, and notes for inspection. The existing evidence text and citations continue to support the validator. [PowerPoint extraction](../src/voice_generator/src/voice_engine/presentation.py)
- `understand_slide()` adds topic and source-supported key-message hints, ordered groups, teaching and mandatory fact IDs, procedure steps, condition and responsibility facets, values linked to their row and column, and prose segments linked to their original fact ID. It identifies visual and relationship gaps for review. [Slide interpretation](../src/voice_generator/src/voice_engine/slide_understanding.py)
- `PresenterScriptGenerator.write()` sends the structured interpretation alongside the original evidence. Independent review receives the same teaching relationships plus the full source evidence it already checks. Both paths retain critical values, conditions, roles, and exceptions. [Authoring and review](../src/voice_generator/src/voice_engine/presentation.py)
- `_guided_script()` uses the interpreted reading order and renders native cells directly. Display repeats can share a spoken passage when the evidence supports the same fact. Both evidence IDs stay available to review. Identical tables in separate contexts are flagged as possible repeats and kept intact. [Local narration](../src/voice_generator/src/voice_engine/presentation.py) · [Relationship checks](../src/voice_generator/src/voice_engine/slide_understanding.py)

## Representative outputs inspected

The examples below use synthetic decks. Each preview retained its original extracted evidence alongside the new structure.

| Slide | Original extracted representation | New structure and observed result |
| --- | --- | --- |
| Equipment guide | `Category: Portable unit; Specification: Outlet: 8 bar; inlet: 4 bar; Required action: Record the result in the maintenance log.` | The native row has three cells. `Outlet: 8 bar; inlet: 4 bar` stays in one specification cell for the portable unit. The logging action stays in its own cell on that same row. |
| Pressure controls | `Feed pressure must not exceed 8 bar.` and `Summary: Feed pressure: at most 8 bar.` | The matching subject, bound, and unit support one display-repeat relationship. Both evidence IDs remain mandatory. Local narration says “Feed pressure must not exceed 8 bar” once. |
| Start procedure | Three text entries with prefixes `1.`, `2.`, and `3.` | The three evidence IDs have explicit step numbers. Local narration keeps the door check first and ties “if the latch is closed” to starting the test. |
| Subscription revenue | `Metric: Subscription revenue; 2025: $2,500; 2026: $3,000` | `2025` and `2026` are comparison columns. `$2,500` stays with 2025 and `$3,000` with 2026, both on the subscription revenue row. A separate business-table test verified the same row bindings reached the writer and reviewer. |

Further fixtures cover notes, grouped labels, paragraph indentation, dense prose, two-column reading order, repeated rows and tables, schedules, responsibilities, and safety controls. Ambiguous examples preserve their values while leaving their associations unresolved. An image-only slide with no supplied description returns `review_required` and stays silent. A genuinely blank slide returns `empty`. [Content-understanding tests](../tests/test_powerpoint_content_understanding.py)

## Evidence preservation

I compared the interpretation with the native PowerPoint tables in two existing decks. The audit matched every cell’s original text, including headers and empty cells. The mandatory fact IDs matched the instruction IDs supplied by the classifier. A numeric presence check found no missing or extra values across the 65 narrated slides. In the Engineering deck, two numeric cues directly above matching body text in the same PowerPoint shapes were retained as evidence and spoken only through the body text.

| Deck | Slides | Native tables | Cells matched | Confirmed display repeats |
| --- | ---: | ---: | ---: | ---: |
| SOP-ENG-047 | 37 | 6 | 96 | 2 |
| SOP-WH-082 | 34 | 7 | 101 | 0 |
| **Total** | **71** | **13** | **197** | **2** |

The deck-wide numeric check compared normalized values. The targeted tests also verified exact native row and column mappings, distinct units and conditions, and ambiguous cases such as a merged label or a numeric first data row.

## Verification

- Required PowerPoint and presenter suites — 78 passed.
- New content-understanding suite and affected API, schema, pagination, traceability, and video-prompt suites — 77 passed, including 19 new tests.
- Standalone voice suite — 3 passed.
- React and Streamlit browser suites — 8 passed.

## Remaining limits

Column and label associations depend on usable PowerPoint geometry, native groups, or explicit hierarchy. Overlapping panels, rotated shapes, and ambiguous labels can require human review. Unresolved table headers and merged subject cells retain their source data without a guessed binding. Prose segments are advisory passages, with the full source fact retained for coverage. Numeric and textual repetition without compatible context remains in the evidence and narration review.

Visual interpretation uses supplied captions, alt text, and reviewer descriptions. The phase adds no image or chart-pixel interpretation. The existing audio and Kokoro paths consume the selected script through their established interfaces.
