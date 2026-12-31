"""Static native rendering and saved-object proof for accepted Phase 10G0 intents."""

from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from re import findall, sub

import pymupdf
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_CONNECTOR, MSO_SHAPE_TYPE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from src.ppt_builder import styles
from src.ppt_builder.layouts import Layout, Row, line_count
from src.ppt_builder.operational_fact_graph import OperationalFactGraph, digest
from src.ppt_builder.rendering import _page, _rectangle, _render_table, _text
from src.ppt_builder.visual_deck_layout import BOTTOM, GAP, TOP, WIDTH, Rect, _card, _wires, block_height
from src.ppt_builder.visual_rendering import CARD_FILLS, _draw_block
from src.ppt_builder.visual_spec import VisualComponent, VisualEdge, VisualEvidenceRef, VisualField, VisualParameter
from src.ppt_builder.visual_storyboard import parse_table_fields
from src.validation.pptx_render import _normalize
from src.validation.traceability_gate import enforce_no_question_rule
from src.validation.visual_intent import AIVisualIntentProposal, chart_values, validate_visual_intent
from src.validation.visual_readability import box, measure_slide


def _component(graph, block, *, literal=None):
    anchor = block.evidence
    evidence = (VisualEvidenceRef(unit_id=graph.case_id, evidence_id=anchor.evidence_id, facet_ids=anchor.facet_ids),)
    kinds = {"alternative_trigger": "decision_condition", "condition": "decision_condition",
             "failure_response": "condition_response", "action": "action_step", "prohibition": "safety_warning"}
    return VisualComponent(component_id=block.block_id, kind=kinds.get(block.kind, "source_reference"),
                           display_label=block.label, placement=graph.placement, evidence=evidence,
                           fields=(VisualField(label="Source instruction", text=literal or anchor.source_text.strip()),))


def _source_display(block, kind):
    text = block.evidence.source_text.strip()
    if kind in {"process", "timeline"} and block.kind == "action":
        # Layout may remove the comma or coordinating conjunction between certified steps.
        text = sub(r",\s*(?:and)?$", "", text).rstrip(".")
        return text[0].upper() + text[1:] + "."
    return text


def _fit_hero(card, expression):
    blocks = []
    offset = 0.0
    for block in card.blocks:
        if block.text == expression:
            size = next((size for size in (48, 42, 38, 34, 30)
                         if line_count(expression, block.box.width, size, True) == 1), 30)
            height = block_height(expression, block.box.width, size, True)
            blocks.append(replace(block, size=size, box=replace(block.box, height=height)))
            offset = block.box.height - height
        else:
            blocks.append(replace(block, box=replace(block.box, y=block.box.y - offset)))
    return replace(card, blocks=tuple(blocks))


def _cards(graph, proposal, slide):
    kind = proposal.visual_type
    blocks = graph.blocks
    items = [_component(graph, block, literal=_source_display(block, kind)) for block in blocks]
    if kind in {"conditional_response", "process", "timeline", "swimlane"}:
        count = len(items)
        vertical = kind == "swimlane"
        if vertical:
            lane_height = min(2.15, (BOTTOM - TOP - (count - 1) * 0.38) / count)
            cards = tuple(_card(item, Rect(styles.LEFT, TOP + i * (lane_height + 0.38), WIDTH, lane_height))
                          for i, item in enumerate(items))
        else:
            gutter = 0.9 if kind == "conditional_response" else 0.43
            width = (WIDTH - gutter * (count - 1)) / count
            cards = tuple(_card(item, Rect(styles.LEFT + i * (width + gutter), TOP + 0.40, width, 4.05))
                          for i, item in enumerate(items))
        edges = [VisualEdge(edge_id=e.edge_id,
                            kind={"handoff": "required_before_handover"}.get(e.kind, e.kind),
                            from_node_id=e.from_block_id, to_node_id=e.to_block_id,
                            evidence=items[0].evidence) for e in graph.relations]
        wires = _wires(edges, {b.block_id: b.block_id for b in blocks},
                       frozenset(e.edge_id for e in edges if vertical))
    elif kind == "parameter_hero":
        focus = next(f for f in graph.facts if f.fact_id == proposal.emphasis_fact_ids[0])
        width = (WIDTH - 0.32) / 2
        focus_block = focus.block_ids[0]
        unit = next((f.text for f in graph.facts if f.kind == "unit" and f.block_ids == focus.block_ids
                     and f.text in focus.text), "source units")
        cards = []
        for i, item in enumerate(items):
            box_ = Rect(styles.LEFT + i * (width + 0.32), TOP + 0.55, width, 3.58)
            if item.component_id == focus_block:
                parameter = VisualParameter(parameter_id=focus.fact_id, values=tuple(findall(r"\d+(?:\.\d+)?", focus.text)),
                                            unit=unit, source_expression=focus.text, display_value=focus.text,
                                            scope=item.display_label, evidence=item.evidence[0])
                item = item.model_copy(update={"kind": "technical_parameter", "parameters": (parameter,)})
            hero = item.component_id == focus_block
            card = _card(item, box_, hero=hero)
            cards.append(_fit_hero(card, focus.text) if hero else card)
        wires = ()
    elif kind == "checklist":
        row = min(2.23, (BOTTOM - TOP - (len(items) - 1) * GAP) / len(items))
        cards = tuple(_card(item, Rect(styles.LEFT + 0.44, TOP + i * (row + GAP), WIDTH - 0.44, row), role="CHECK")
                      for i, item in enumerate(items))
        wires = ()
    else:
        # The control uses the same exact facts, rejoined into their original prose per requirement.
        groups = {}
        for block in blocks:
            groups.setdefault(block.evidence.requirement_id, []).append(block)
        items = [_component(graph, group[0].model_copy(update={"label": group[0].label if len(group) == 1 else graph.title}),
                            literal="".join(block.evidence.source_text for block in group).strip()) for group in groups.values()]
        start = TOP + (2.55 if kind in {"bar", "line", "pie", "donut", "document_zoom"} else 0.1)
        row = min(4.5, (BOTTOM - start - (len(items) - 1) * GAP) / len(items))
        cards = tuple(_card(item, Rect(styles.LEFT, start + i * (row + GAP), WIDTH, row))
                      for i, item in enumerate(items))
        wires = ()
    return cards, wires


def _matrix(slide, graph):
    first = graph.blocks[0]
    parsed = [parse_table_fields(b.evidence.source_text) for b in graph.blocks]
    if all(parsed):
        headers = tuple(k for k, _ in parsed[0]) + ("Source",)
        if any(tuple(k for k, _ in row) != headers[:-1] for row in parsed):
            raise ValueError("Exact technical headers are incompatible.")
        cite = tuple(f"p. {b.evidence.citation.page}" for b in graph.blocks)
        rows = [Row(tuple(v for _, v in row) + (page,), "") for row, page in zip(parsed, cite, strict=True)]
        widths = (WIDTH - 1.05) / (len(headers) - 1)
        layout = Layout("Source comparison", (widths,) * (len(headers) - 1) + (1.05,),
                        headers, kind="table", font_size=18)
    else:
        headers = tuple(b.label for b in graph.blocks) + ("Source",)
        rows = [Row(tuple(b.evidence.source_text.strip() for b in graph.blocks) +
                    (f"p. {first.evidence.citation.page}",), "")]
        layout = Layout("Source comparison", ((WIDTH - 1.05) / 2,) * 2 + (1.05,),
                        headers, kind="table", font_size=18)
    return _render_table(slide, rows, layout, top=TOP + 0.36, header_height=0.64).shape


def _page_from_intent(slide, graph, proposal, assets):
    kind = proposal.visual_type
    if kind == "comparison_matrix":
        table = _matrix(slide, graph)
        if table.top + table.height > Inches(BOTTOM):
            raise ValueError("The readable native matrix exceeds the slide.")
        return
    if kind in {"bar", "line", "pie", "donut"}:
        labels, values, unit = chart_values(graph, proposal)
        types = {"bar": XL_CHART_TYPE.COLUMN_CLUSTERED, "line": XL_CHART_TYPE.LINE_MARKERS,
                 "pie": XL_CHART_TYPE.PIE, "donut": XL_CHART_TYPE.DOUGHNUT}
        data = CategoryChartData()
        data.categories = labels
        data.add_series(unit, tuple(float(v) for v in values))
        chart = slide.shapes.add_chart(types[kind], Inches(styles.LEFT + 1.0), Inches(TOP),
                                       Inches(WIDTH - 2), Inches(2.37), data)
        chart.name = "Native source chart"
        chart.chart.has_legend = kind in {"pie", "donut"}
        chart.chart.plots[0].has_data_labels = True
    if kind == "document_zoom":
        asset = next(a for a in graph.source_zooms if a.asset_id == proposal.source_asset_id)
        original, excerpt = assets[asset.asset_id]
        if (sha256(original).hexdigest(), sha256(excerpt).hexdigest()) != (asset.original_sha256, asset.excerpt_sha256):
            raise ValueError("The actual original or certified excerpt bytes changed.")
        image = slide.shapes.add_picture(BytesIO(excerpt), Inches(styles.LEFT), Inches(TOP), height=Inches(2.15))
        image.name = "Original excerpt:" + asset.asset_id
    cards, wires = _cards(graph, proposal, slide)
    objects = {c.component.component_id: _rectangle(slide, c.component.component_id, c.box.x, c.box.y,
                                                     c.box.width, c.box.height, CARD_FILLS[c.tone]) for c in cards}
    if kind == "checklist":
        for c in cards:
            marker = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, Inches(styles.LEFT + 0.05),
                                            Inches(c.box.y + 0.20), Inches(0.24), Inches(0.24))
            marker.name = f"Decoration: checklist box {c.component.component_id}"
            marker.fill.background()
            marker.line.color.rgb = styles.TEAL
            marker.line.width = Pt(1.4)
    for wire in wires:
        start, end = objects[wire.start_component], objects[wire.end_component]
        connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, start.left, start.top, end.left, end.top)
        connector.name = wire.edge.edge_id
        connector.begin_connect(start, wire.start_site)
        connector.end_connect(end, wire.end_site)
        connector.line.color.rgb = styles.RED if wire.edge.kind == "triggers_response" else styles.TEAL
        connector.line.width = Pt(2.2)
        arrow = OxmlElement("a:tailEnd")
        arrow.set("type", "triangle")
        connector.line._get_or_add_ln().append(arrow)
    for card in cards:
        for i, label in enumerate(card.blocks):
            _draw_block(slide, f"{card.component.component_id}/text/{i + 1}", label)


def render_intents(choices, *, assets=None) -> bytes:
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
    deck.core_properties.title = "Source-certified visual design pilot"
    deck.core_properties.subject = "REVIEW REQUIRED"
    for graph, proposal in choices:
        result = validate_visual_intent(graph, proposal, trusted=graph)
        if result.status != "verified":
            raise ValueError(", ".join(result.findings))
        title = graph.title
        layout = proposal.visual_type.replace("_", " ").upper()
        slide = _page(deck, title, f"{graph.sop_id}  /  {layout}", "")
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = styles.WHITE
        citations = dict.fromkeys(f"{b.evidence.citation.section.split()[0]} p. {b.evidence.citation.page}"
                                 for b in graph.blocks)
        _text(slide, "Chrome: review", styles.LEFT + 3.2, 7.01, 4.25, 0.36, "REVIEW REQUIRED",
              size=11, color=styles.RED, bold=True)
        _text(slide, "Chrome: source", styles.LEFT + 7.8, 7.01, WIDTH - 7.8, 0.36, "Source " + " · ".join(citations),
              size=11, color=styles.MUTED)
        _page_from_intent(slide, graph, proposal, assets or {})
        audit = ["REVIEW REQUIRED", graph.sop_id, graph.source_sha256, digest(graph), digest(proposal)]
        audit.extend(f"{b.evidence.requirement_id} | {b.evidence.citation.section} | p. {b.evidence.citation.page}"
                     for b in graph.blocks)
        slide.notes_slide.notes_text_frame.text = "\n".join(audit)
        enforce_no_question_rule("\n".join(s.text for s in slide.shapes if s.has_text_frame))
    out = BytesIO()
    deck.save(out)
    return out.getvalue()


def validate_intent_deck(content: bytes, choices, *, pdf_bytes: bytes | None = None, assets=None):
    """Read back the delivered slide objects, exact table cells, routing and rendered content."""
    deck = Presentation(BytesIO(content))
    reference = Presentation(BytesIO(render_intents(choices, assets=assets)))
    issues, slides, crosswalk = [], [], []
    if deck.core_properties.subject != "REVIEW REQUIRED" or len(deck.slides) != len(choices):
        return {"passed": False, "issues": ["deck_disposition_or_slide_count"], "slides": slides, "crosswalk": crosswalk}
    canvas = pymupdf.Rect(0, 0, deck.slide_width.pt, deck.slide_height.pt)
    pdf = pymupdf.open(stream=pdf_bytes, filetype="pdf") if pdf_bytes else pymupdf.open()
    with pdf:
        if pdf_bytes and len(pdf) != len(choices):
            return {"passed": False, "issues": ["rendered_slide_count"], "slides": slides, "crosswalk": crosswalk}
        for i, (slide, expected, (graph, proposal)) in enumerate(zip(deck.slides, reference.slides, choices, strict=True), 1):
            actual = {s.name: s for s in slide.shapes}
            if (len(actual) != len(slide.shapes) or list(actual) != [s.name for s in expected.shapes]
                    or slide._element.get("show") in {"0", "false"}):
                issues.append(f"{i}: duplicate_hidden_or_missing_component")
            if not slide.has_notes_slide or slide.notes_slide.notes_text_frame.text != expected.notes_slide.notes_text_frame.text:
                issues.append(f"{i}: source_notes_changed")
            for s in expected.shapes:
                obj = actual.get(s.name)
                if obj is None or obj._element.xml != s._element.xml:
                    issues.append(f"{i}: object_integrity {s.name}")
                    continue
                if s.shape_type == MSO_SHAPE_TYPE.PICTURE and sha256(obj.image.blob).digest() != sha256(s.image.blob).digest():
                    issues.append(f"{i}: source_image_bytes")
                if s.has_chart and (list(obj.chart.series[0].values) != list(s.chart.series[0].values)
                                    or [c.label for c in obj.chart.plots[0].categories] !=
                                    [c.label for c in s.chart.plots[0].categories]):
                    issues.append(f"{i}: native_chart_values")
            page = pdf[i - 1] if pdf_bytes else None
            bodies = {n for n in actual if "/text/" in n and not n.endswith("/text/1")}
            cards = {n: obj for n, obj in actual.items() if n.startswith("B") and "/" not in n}
            metrics, _, findings = measure_slide(slide, i, canvas, cards, bodies, page)
            issues.extend(f"{i}: {f.code} {f.object_id}" for f in findings if f.severity in {"BLOCKER", "HIGH"})
            operational = [s.text for s in slide.shapes if s.name in bodies and s.has_text_frame]
            tables = [s for s in slide.shapes if s.has_table]
            for table in tables:
                table_fonts = [p.font.size.pt for row in tuple(table.table.rows)[1:]
                               for cell in tuple(row.cells)[:-1] for p in cell.text_frame.paragraphs if p.font.size]
                if min(table_fonts, default=0) < 16:
                    issues.append(f"{i}: unreadable_native_table")
                if page is not None:
                    rendered = _normalize(page.get_textbox(box(table) * canvas.torect(page.rect)))
                    if any(_normalize(c.text) not in rendered for c in table.table.iter_cells()):
                        issues.append(f"{i}: rendered_table_text_missing")
                operational.extend(c.text for c in table.table.iter_cells())
                metrics["min_critical_font_pt"] = min(table_fonts, default=None)
            location = {}
            first_block = {}
            for index, block in enumerate(graph.blocks):
                exact = _source_display(block, proposal.visual_type)
                if tables:
                    table = tables[0]
                    fields = parse_table_fields(exact)
                    if fields:
                        cells = tuple((index + 1, col) for col in range(len(fields)))
                        recovered = tuple((table.table.cell(0, col).text, table.table.cell(index + 1, col).text)
                                          for _, col in cells) if (len(table.table.rows) > index + 1
                                                                   and len(table.table.columns) >= len(fields)) else ()
                        intact = recovered == tuple(fields)
                    else:
                        cells = ((1, index),)
                        intact = (len(table.table.rows) > 1 and len(table.table.columns) > index
                                  and table.table.cell(1, index).text == exact)
                    placements = [{"name": table.name, "native_shape_id": table.shape_id, "cells": cells}]
                else:
                    first_block.setdefault(block.evidence.requirement_id, block.block_id)
                    component_id = (first_block[block.evidence.requirement_id] if proposal.visual_type in
                                    {"source_prose", "bar", "line", "pie", "donut", "document_zoom"} else block.block_id)
                    text_shapes = [shape for name, shape in actual.items()
                                   if name.startswith(component_id + "/text/") and shape.has_text_frame]
                    body = next((shape for shape in reversed(text_shapes) if exact in shape.text), None)
                    intact = body is not None
                    placements = [{"name": body.name, "native_shape_id": body.shape_id}] if body is not None else []
                if not intact:
                    issues.append(f"{i}: exact_source_block_missing {block.block_id}")
                location[block.block_id] = placements
            metrics.update(body_words=sum(len(t.split()) for t in operational),
                           largest_body_block_words=max((len(t.split()) for t in operational), default=0),
                           native_connectors=sum(s.shape_type == MSO_SHAPE_TYPE.LINE for s in slide.shapes),
                           native_tables=len(tables),
                           meaningful_transformation=proposal.visual_type != "source_prose")
            slides.append({"case_id": graph.case_id, "slide": i, "visual_type": proposal.visual_type, **metrics,
                           "readability_findings": [f.model_dump(mode="json") for f in findings]})
            for fact in graph.facts:
                crosswalk.append({"case_id": graph.case_id, "slide": i, "fact_id": fact.fact_id,
                                  "witness": fact.evidence.model_dump(mode="json"), "source_block_ids": fact.block_ids,
                                  "native_locations": [place for b in fact.block_ids for place in location[b]],
                                  "rendered": bool(pdf_bytes)})
    return {"passed": not issues, "issues": issues, "slides": slides, "crosswalk": crosswalk}


def quality_regression(candidate: dict, fallback: dict) -> bool:
    """Keep the verified fallback when an alternate makes source text smaller or less complete."""
    if not candidate["passed"]:
        return True
    return any((a["min_critical_font_pt"] or 0) < min(b["min_critical_font_pt"] or 0, 18)
               for a, b in zip(candidate["slides"], fallback["slides"], strict=True))
