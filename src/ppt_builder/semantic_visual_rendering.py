"""Editable Phase 10G0.1 compositions using the shared PowerPoint and QA primitives."""

from dataclasses import dataclass
from io import BytesIO
import re

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE_TYPE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from src.ppt_builder import styles
from src.ppt_builder.layouts import line_count
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.rendering import _page, _rectangle, _text
from src.ppt_builder.semantic_decomposition import Atom, Decomposition, SemanticInput, coverage_issues
from src.ppt_builder.semantic_visual_planning import SemanticVisualPlan, select_visual
from src.ppt_builder.visual_deck_layout import BOTTOM, TOP, WIDTH, block_height
from src.validation.traceability_gate import enforce_no_question_rule
from src.validation.visual_readability import measure_slide


@dataclass(frozen=True)
class Composition:
    inputs: SemanticInput
    graph: Decomposition
    design: SemanticVisualPlan


_LABELS = {"condition": "Condition", "scope": "Applicability", "response": "Required response",
           "prerequisite": "Prerequisite", "exception": "Exception", "prohibition": "Operating rule",
           "limit": "Required limit", "record": "Record", "monitoring": "Monitoring", "role": "Responsibility"}


def displayed_text(atom: Atom) -> str:
    text = atom.text.strip()
    # Remove punctuation used solely to join source-listed items. The exact source is in the witness.
    return re.sub(r"[,;](?:\s+and|\s+then)?$", "", text).rstrip()


def _body(slide, atom, x, y, w, *, size=18):
    text = displayed_text(atom)
    h = block_height(text, w, size)
    _text(slide, f"{atom.unit_id}/text/body", x, y, w, h, text, size=size, color=styles.INK)
    return h


def _panel(slide, atom, x, y, w, h, *, label=None, tone=None, focus=None):
    label = label or _LABELS.get(atom.kind)
    fill = tone or (styles.AMBER if atom.kind in {"response", "prohibition"} else styles.LIGHT)
    panel = _rectangle(slide, atom.unit_id, x, y, w, h, fill)
    top, inset = y + 0.19, w - 0.30
    if label:
        _text(slide, f"{atom.unit_id}/label", x + 0.15, top, inset, 0.37, label,
              size=14, color=styles.RED if fill == styles.AMBER else styles.TEAL, bold=True)
        top += 0.42
    if focus:
        fs = next((size for size in (32, 29, 26, 23) if line_count(focus, inset, size, True) == 1), 23)
        height = block_height(focus, inset, fs, True)
        _text(slide, f"{atom.unit_id}/focus", x + 0.15, top, inset, height, focus,
              size=fs, color=styles.TEAL, bold=True)
        top += height + 0.04
    content_h = _body(slide, atom, x + 0.15, top, inset)
    if top + content_h > y + h + 0.02:
        raise ValueError(f"Complete source text exceeds the panel for {atom.unit_id}.")
    return panel


def _arrow(slide, first, last, name):
    connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, first.left, first.top, last.left, last.top)
    connector.name = name
    connector.begin_connect(first, 3)
    connector.end_connect(last, 1)
    connector.line.color.rgb = styles.RED
    connector.line.width = Pt(2.25)
    head = OxmlElement("a:tailEnd")
    head.set("type", "triangle")
    connector.line._get_or_add_ln().append(head)


def _decision(slide, graph):
    pairs = tuple(r for r in graph.relationships if r.kind == "triggers_response")
    left = {p.from_unit for p in pairs}
    right = {p.to_unit for p in pairs}
    if len(left) != 1 or not right:
        raise ValueError("The grouped response visual requires one independently verified condition.")
    condition = next(a for a in graph.atoms if a.unit_id in left)
    other = [a for a in graph.atoms if a.unit_id not in left | right]
    effects = [a for a in graph.atoms if a.unit_id in right]
    # Related but independent source actions remain separate from the trigger connector.
    y = TOP
    for atom in other:
        h = block_height(displayed_text(atom), WIDTH - 0.30, 18) + 0.68
        _panel(slide, atom, styles.LEFT, y, WIDTH, h, label=_LABELS.get(atom.kind, "Separate instruction"))
        y += h + 0.17
    gap = 0.67
    cw = (WIDTH - gap) * 0.40
    rw = WIDTH - gap - cw
    x = styles.LEFT + cw + gap
    available = BOTTOM - y
    left_panel = _panel(slide, condition, styles.LEFT, y, cw, available)
    group = _rectangle(slide, "G-RESPONSE", x, y, rw, available, styles.AMBER)
    _text(slide, "G-RESPONSE/label", x + 0.17, y + 0.19, rw - 0.34, 0.37,
          "Required response", size=14, color=styles.RED, bold=True)
    top = y + 0.62
    for atom in effects:
        _rectangle(slide, atom.unit_id, x + 0.16, top, 0.085, 0.085, styles.RED)
        h = _body(slide, atom, x + 0.34, top - 0.08, rw - 0.51)
        top += h + 0.035
    if top > BOTTOM + 0.13:
        raise ValueError("The complete response group exceeds its readable space.")
    _arrow(slide, left_panel, group, "TRIGGER-RESPONSE")


def _grid(slide, composition):
    graph, design = composition.graph, composition.design
    atoms = graph.atoms
    if design.visual_type == "source_prose" and len(atoms) > 5:
        raise ValueError("Too many exact prose sections for one source-faithful review slide.")
    if design.visual_type == "steps":
        width = (WIDTH - 0.20 * (len(atoms)-1)) / len(atoms)
        for i, atom in enumerate(atoms):
            _panel(slide, atom, styles.LEFT + i*(width + 0.20), TOP + 0.12, width, BOTTOM - TOP - 0.12,
                   label=f"{i+1:02}  Source order")
        return
    cols = 2 if len(atoms) > 1 and design.visual_type != "source_prose" else 1
    lines = (len(atoms)+cols-1)//cols
    gap = 0.18
    width, height = (WIDTH - gap*(cols-1))/cols, (BOTTOM-TOP-gap*(lines-1))/lines
    for i, atom in enumerate(atoms):
        x, y = styles.LEFT + i % cols * (width+gap), TOP + i//cols*(height+gap)
        focus = design.emphasis if design.emphasis and design.emphasis in atom.text else None
        label = (_LABELS.get(atom.kind) or ("Source instruction" if design.visual_type == "source_prose"
                                           else "Check or action"))
        _panel(slide, atom, x, y, width, height, label=label, focus=focus)


def _table(slide, composition):
    from src.ppt_builder.layouts import Layout, Row
    from src.ppt_builder.rendering import _render_table

    atoms = composition.graph.atoms
    parsed = [displayed_text(a).partition(": ") for a in atoms]
    if any(not sep for _, sep, _ in parsed):
        raise ValueError("The selected table contains a source clause without an authentic column heading.")
    headers = tuple(label for label, _, _ in parsed) + ("Source",)
    data = tuple(text for _, _, text in parsed) + (f"p. {atoms[0].citation.page}",)
    cell_width = (WIDTH - 1.00) / (len(headers)-1)
    layout = Layout("Source technical row", (cell_width,) * (len(headers)-1) + (1.00,), headers, kind="table", font_size=18)
    table = _render_table(slide, [Row(data, "")], layout, top=TOP+0.22, header_height=0.73).shape
    if table.top + table.height > Inches(BOTTOM):
        raise ValueError("The complete native technical row does not fit at readable size.")


def render_semantic_deck(compositions) -> bytes:
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
    deck.core_properties.subject = "REVIEW REQUIRED"
    for item in compositions:
        inputs, graph, design = item.inputs, item.graph, item.design
        if coverage_issues(inputs, graph) or design.decomposition_sha256 != digest(graph):
            raise ValueError("The layout is not bound to a verified decomposition.")
        permitted, issue = select_visual(inputs, graph, layout_override=design.visual_type)
        if issue or permitted is None or design.emphasis != permitted.emphasis:
            raise ValueError("The proposed rendering disagrees with the verified visual structure.")
        slide = _page(deck, inputs.title, f"{inputs.sop_id}  /  {design.visual_type.replace('_', ' ').upper()}", "")
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = styles.WHITE
        _text(slide, "Chrome: review", styles.LEFT+3.18, 7.01, 4.0, 0.36, "REVIEW REQUIRED",
              size=11, color=styles.RED, bold=True)
        cites = dict.fromkeys(f"{s.citation.section.split()[0]} p. {s.citation.page}" for s in inputs.statements)
        _text(slide, "Chrome: source", styles.LEFT+7.8, 7.01, WIDTH-7.8, 0.36, "Source " + " · ".join(cites),
              size=11, color=styles.MUTED)
        if design.visual_type in {"decision", "escalation"}:
            _decision(slide, graph)
        elif design.visual_type == "table":
            _table(slide, item)
        else:
            _grid(slide, item)
        notes = ["REVIEW REQUIRED", inputs.sop_id, inputs.source_sha256, digest(graph), digest(design)]
        notes.extend(f"{s.requirement_id} | {s.citation.section} | p. {s.citation.page}\n{s.original_statement}"
                     for s in inputs.statements)
        slide.notes_slide.notes_text_frame.text = "\n".join(notes)
        enforce_no_question_rule("\n".join(s.text for s in slide.shapes if s.has_text_frame))
    output = BytesIO()
    deck.save(output)
    return output.getvalue()


def validate_semantic_deck(content: bytes, compositions, *, pdf_bytes: bytes | None = None):
    """Independently test the native slide, exact visible text and rendered accessibility."""
    deck = Presentation(BytesIO(content))
    reference = Presentation(BytesIO(render_semantic_deck(compositions)))
    issues, pages, placements = [], [], []
    if (deck.core_properties.subject != "REVIEW REQUIRED" or len(deck.slides) != len(compositions)
            or (deck.slide_width, deck.slide_height) != (reference.slide_width, reference.slide_height)):
        return {"passed": False, "issues": ["deck_scope_or_review_label"], "slides": [], "crosswalk": []}
    canvas = pymupdf.Rect(0, 0, deck.slide_width.pt, deck.slide_height.pt)
    pdf = pymupdf.open(stream=pdf_bytes, filetype="pdf") if pdf_bytes else pymupdf.open()
    with pdf:
        if pdf_bytes and len(pdf) != len(compositions):
            return {"passed": False, "issues": ["rendered_slide_count"], "slides": [], "crosswalk": []}
        for i, (slide, expected, item) in enumerate(zip(deck.slides, reference.slides, compositions, strict=True), 1):
            shapes = {s.name: s for s in slide.shapes}
            if (len(shapes) != len(slide.shapes) or list(shapes) != [s.name for s in expected.shapes]
                    or slide._element.get("show") in {"0", "false"}):
                issues.append(f"{i}: unexpected_duplicate_missing_or_hidden_shape")
            if not slide.has_notes_slide or slide.notes_slide.notes_text_frame.text != expected.notes_slide.notes_text_frame.text:
                issues.append(f"{i}: changed_review_or_source_notes")
            for expected_shape in expected.shapes:
                actual = shapes.get(expected_shape.name)
                if actual is None or actual._element.xml != expected_shape._element.xml:
                    issues.append(f"{i}: object_integrity:{expected_shape.name}")
            critical = {f"{atom.unit_id}/text/body" for atom in item.graph.atoms}
            cards = {name: shape for name, shape in shapes.items() if re.fullmatch(r"U[0-9]+", name)
                     and shape.width.pt > 60}
            metrics, labels, findings = measure_slide(slide, i, canvas, cards, critical, pdf[i-1] if pdf_bytes else None)
            issues.extend(f"{i}: {f.code}:{f.object_id}" for f in findings if f.severity in {"HIGH", "BLOCKER"})
            tables = [s for s in slide.shapes if s.has_table]
            for j, atom in enumerate(item.graph.atoms):
                if item.design.visual_type == "table" and len(tables) == 1:
                    table = tables[0]
                    if len(table.table.rows) < 2 or len(table.table.columns) <= j:
                        issues.append(f"{i}: missing_native_cells:{atom.unit_id}")
                        continue
                    actual_text = table.table.cell(0,j).text + ": " + table.table.cell(1,j).text
                    hit = table
                    shape = {"shape_id": hit.shape_id, "cells": [[0,j],[1,j]]}
                else:
                    hit = shapes.get(f"{atom.unit_id}/text/body")
                    actual_text = hit.text if hit and hit.has_text_frame else None
                    shape = {"shape_id": hit.shape_id, "name": hit.name} if hit else {}
                if actual_text != displayed_text(atom):
                    issues.append(f"{i}: altered_displayed_meaning:{atom.unit_id}")
                placements.append({"slide": i, "case_id": item.inputs.case_id, **atom.model_dump(mode="json"),
                                   "native": shape, "rendered": bool(pdf_bytes), "displayed_text": actual_text})
            metrics.update(largest_source_unit_words=max(len(displayed_text(a).split()) for a in item.graph.atoms),
                           native_connectors=sum(s.shape_type == MSO_SHAPE_TYPE.LINE for s in slide.shapes),
                           native_tables=len(tables))
            pages.append({"slide": i, "case_id": item.inputs.case_id, "design": item.design.visual_type, **metrics,
                          "readability_review": [f.code for f in findings]})
    return {"passed": not issues, "issues": issues, "slides": pages, "crosswalk": placements}
