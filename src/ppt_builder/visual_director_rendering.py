"""Native PowerPoint layout and saved-file validation for the isolated visual director."""

from dataclasses import dataclass
from io import BytesIO
import re

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Inches

from src.ppt_builder import styles
from src.ppt_builder.evidence_visual_rendering import _table
from src.ppt_builder.layouts import line_count
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.rendering import _page, _rectangle, _text
from src.ppt_builder.semantic_visual_rendering import _arrow, displayed_text
from src.ppt_builder.visual_deck_layout import BOTTOM, TOP, WIDTH, block_height
from src.ppt_builder.visual_design_director import DirectorCatalog, VisualCandidate, check_candidate
from src.validation.pptx_render import _normalize
from src.validation.traceability_gate import enforce_no_question_rule
from src.validation.visual_readability import measure_slide


@dataclass(frozen=True)
class DirectedSlide:
    catalog: DirectorCatalog
    candidate: VisualCandidate


_LABEL = {
    "action": "Action", "scope": "Applicability", "condition": "Trigger", "response": "Required response",
    "context": "Related instruction", "prohibition": "Operating rule", "exception": "Restricted exception",
    "prerequisite": "Before proceeding", "role": "Responsibility", "record": "Required record",
    "monitoring": "Monitoring", "limit": "Operating limit", "source": "Source detail",
}

_LEAD = re.compile(r"^(?:immediately\s+)?(?:abort|retain|notify|halt|contain|move|affix|log|quarantine|open|"
                   r"roll|close|wait|verify|transfer|complete|remove|perform|reinstall|download|review|record|"
                   r"document|check|confirm|reconcile|obtain|secure|initiate|archive|update|inspect|ensure|store|"
                   r"place|return|clean|enter|segregate)\b", re.I)


def _lead(text):
    """Emphasize an exact initial action phrase inside its complete instruction."""
    verb = _LEAD.match(text)
    if not verb:
        return ()
    end = re.search(r"\s+(?:with|using|before|until|upon|after|within|onto|inside|via|per)\b|[,(;]", text, re.I)
    phrase = text[:end.start()].strip() if end else text.strip().rstrip(".")
    # Do not emphasize just the first item of a conjunctive or alternative object.
    remainder = text[len(phrase):].strip()
    if re.search(r"\b(?:and|or)\b", text) and (
            re.match(r"^[,(;]?\s*(?:and|or)\b", remainder, re.I) or
            re.search(r"[,(;].*\b(?:and|or)\b", remainder, re.I)):
        return (verb.group(),)
    return (phrase,) if 1 < len(phrase.split()) <= 12 else (verb.group(),)


def _source_label(statement):
    label = statement.label.strip()
    return label if label and not re.match(r"^\d+\.", label) and len(label) <= 73 else None


def _label(group, treatment, statement):
    if treatment in {"walkthrough", "process_flow"}:
        return ""
    if treatment in {"checklist", "statement_bands", "exception_bands", "exception_comparison", "prose"}:
        source = _source_label(statement)
        if source and source != statement.original_statement:
            return source
    return _LABEL.get(group.role, "")


def _group_payload(item, option):
    evidence = item.catalog.evidence
    statements = {s.source_id: s for s in evidence.inputs.statements}
    units = {u.display_id: u.atom for u in evidence.display_units}
    focuses = {a.owner_id: a.source_text for a in evidence.attributes if a.attribute_id in item.candidate.emphasis_ids}
    roles = {}
    for a in evidence.attributes:
        if a.kind == "role" and a.source_text in units[a.owner_id].text:
            roles.setdefault(a.owner_id, []).append(a.source_text)
    treatment = item.candidate.treatment
    result = []
    for group in option.groups:
        statement = statements[units[group.display_ids[0]].source_id]
        label = _label(group, treatment, statement)
        if label == evidence.inputs.title:
            label = ""
        if group.role == "statement":
            lines = [(group.group_id, statement.original_statement, _lead(statement.original_statement)
                      if treatment != "prose" else ())]
        else:
            lines = []
            for uid in group.display_ids:
                text = units[uid].text.strip()
                marks = _lead(text)
                if units[uid].kind == "exception":
                    marks += tuple(match.group() for match in re.finditer(r"\b(?:ONLY|provided|prior to)\b", text))
                if treatment == "responsibility":
                    marks += tuple(roles.get(uid, ()))
                lines.append((uid, text, tuple(dict.fromkeys(marks))))
        focus = tuple((key, focuses[key]) for key in group.display_ids if key in focuses)
        result.append((group, label, lines, focus))
    return tuple(result)


def _tracks(item, payload):
    mode = item.candidate.treatment
    if mode in {"exception_comparison", "process_flow"}:
        return (payload,)
    if mode == "response_flow":
        return tuple((row,) for row in payload[:-2]) + (payload[-2:],)
    if mode == "scoped_value" and len(payload) == 4:
        return ((payload[0],), payload[1:3], (payload[3],))
    return tuple((row,) for row in payload)


def _row_columns(item, row):
    gap = .72 if item.candidate.edge_ids and len(row) > 1 else .28
    width = (WIDTH - gap * (len(row) - 1)) / len(row)
    if item.candidate.treatment == "response_flow" and len(row) == 2:
        # Multi-action response groups have more text than their trigger.
        width = (WIDTH - gap) * .42
    return (tuple(width for _ in row) if len(row) != 2 else (width, WIDTH - gap - width)), gap


def _dimensions(item, row, width, size):
    group, label, lines, focuses = row
    marker = len(lines) > 1 or item.candidate.treatment == "checklist"
    pad = .38 if marker else .18
    usable = width - pad - .13
    label_height = block_height(label, usable, 15, True) if label else 0
    focus = []
    for uid, value in focuses:
        value_size = next((n for n in (36, 32, 28, 26) if line_count(value, usable, n, True) <= 2), 25)
        focus.append((uid, value, value_size, block_height(value, usable, value_size, True)))
    bodies = [(uid, text, marks, block_height(text, usable, size, bool(marks))) for uid, text, marks in lines]
    height = .19 + label_height + sum(h for _, _, _, h in focus) + sum(h for _, _, _, h in bodies)
    return height, label_height, focus, bodies, pad, usable


def _content(slide, item, option):
    rows = _tracks(item, _group_payload(item, option))
    mode = item.candidate.treatment
    body_sizes = (30, 28, 26, 24, 22, 20, 18) if len(rows) == 1 and len(rows[0]) == 1 else (24, 22, 20, 18)
    for size in body_sizes:
        tracks = []
        for row in rows:
            widths, gap = _row_columns(item, row)
            cells = [_dimensions(item, group, width, size) for group, width in zip(row, widths, strict=True)]
            tracks.append((row, widths, gap, cells, max(parts[0] for parts in cells)))
        content_height = sum(track[-1] for track in tracks)
        inter = min(.39, max(.13, (BOTTOM - TOP - content_height) / max(1, len(rows) - 1)))
        height = content_height + inter * (len(rows) - 1)
        if height <= BOTTOM - TOP:
            break
    else:
        raise ValueError("Complete certified wording exceeds the slide at 18 pt.")

    # Position an intact single-column or comparison band using real text height.
    top = TOP + min(.30, (BOTTOM - TOP - height) / 4)
    panels = {}
    for row, widths, gap, cells, row_height in tracks:
        left = styles.LEFT
        for payload, width, parts in zip(row, widths, cells, strict=True):
            group, label, _, _ = payload
            _, label_height, focus, bodies, pad, usable = parts
            warning = group.role in {"response", "exception", "prohibition"}
            fill = styles.AMBER if warning else styles.LIGHT
            if len(row) > 1 or warning or focus:
                panel = _rectangle(slide, group.group_id, left, top, width, row_height, fill)
                panels.update((key, panel) for key in group.display_ids)
            elif len(rows) > 1:
                _rectangle(slide, group.group_id + "/rule", left, top, width, .013, styles.RULE)
            y = top + .10
            if label:
                _text(slide, group.group_id + "/heading", left + pad, y, usable, label_height, label,
                      size=15, color=styles.RED if warning else styles.TEAL, bold=True)
                y += label_height
            for uid, value, value_size, h in focus:
                _text(slide, uid + "/text/value", left + pad, y, usable, h, value,
                      size=value_size, color=styles.TEAL, bold=True)
                y += h
            for uid, text, marks, h in bodies:
                if pad > .20:
                    _rectangle(slide, uid + "/marker", left + .16, y + .18, .085, .085,
                               styles.RED if warning else styles.TEAL)
                _text(slide, uid + "/text/body", left + pad, y, usable, h, text,
                      size=size, color=styles.INK, highlights=marks)
                y += h
            left += width + gap
        top += row_height + inter
    edges = [e for e in item.catalog.evidence.relationships if e.edge_id in item.candidate.edge_ids]
    if mode == "response_flow" and edges:
        first = edges[0]
        _arrow(slide, panels[first.from_display_id], panels[first.to_display_id], "Verified trigger to complete response")
    elif mode == "process_flow":
        for edge in edges:
            _arrow(slide, panels[edge.from_display_id], panels[edge.to_display_id], edge.edge_id)


def render_directed_deck(items):
    result = Presentation()
    result.slide_width, result.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
    result.core_properties.subject = "REVIEW REQUIRED"
    for item in items:
        option, _ = check_candidate(item.catalog, item.candidate)
        catalog = item.catalog.evidence
        slide = _page(result, catalog.inputs.title, catalog.inputs.sop_id, "")
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = styles.WHITE
        _text(slide, "Chrome: review", styles.LEFT + 3.15, 7.01, 4, .36, "REVIEW REQUIRED",
              size=11, color=styles.RED, bold=True)
        citations = dict.fromkeys(f"{s.citation.section.split()[0]} p. {s.citation.page}" for s in catalog.inputs.statements)
        _text(slide, "Chrome: source", styles.LEFT + 7.8, 7.01, WIDTH - 7.8, .36,
              "Source " + " · ".join(citations), size=11, color=styles.MUTED)
        if item.candidate.treatment == "technical_table":
            _table(slide, option, {u.display_id: u for u in catalog.display_units})
        else:
            _content(slide, item, option)
        source = [f"{s.requirement_id} | {s.citation.section} | p. {s.citation.page}\n{s.original_statement}"
                  for s in catalog.inputs.statements]
        slide.notes_slide.notes_text_frame.text = "\n".join(
            ["REVIEW REQUIRED", catalog.inputs.source_sha256, digest(catalog), digest(item.candidate), *source])
        enforce_no_question_rule("\n".join(sh.text for sh in slide.shapes if sh.has_text_frame))
    out = BytesIO()
    result.save(out)
    return out.getvalue()


def validate_directed_deck(data, items, *, rendered=None):
    deck = Presentation(BytesIO(data))
    expected = Presentation(BytesIO(render_directed_deck(items)))
    errors, pages, locations = [], [], []
    if (len(deck.slides) != len(items) or deck.core_properties.subject != "REVIEW REQUIRED" or
            (deck.slide_width, deck.slide_height) != (expected.slide_width, expected.slide_height)):
        return {"passed": False, "errors": ["deck_identity_or_review_disposition"], "pages": [], "crosswalk": []}
    canvas = pymupdf.Rect(0, 0, deck.slide_width.pt, deck.slide_height.pt)
    with (pymupdf.open(stream=rendered, filetype="pdf") if rendered else pymupdf.open()) as pdf:
        if rendered and len(pdf) != len(items):
            return {"passed": False, "errors": ["rendered_page_count"], "pages": [], "crosswalk": []}
        for idx, (slide, proof, item) in enumerate(zip(deck.slides, expected.slides, items, strict=True), 1):
            def issue(code):
                errors.append(f"{idx}:{code}")

            option, _ = check_candidate(item.catalog, item.candidate)
            actual = {sh.name: sh for sh in slide.shapes}
            if (list(actual) != [sh.name for sh in proof.shapes] or len(actual) != len(slide.shapes)
                    or slide._element.get("show") in {"0", "false"}):
                issue("missing_duplicate_hidden_or_reordered_shape")
            if (not slide.has_notes_slide or
                    slide.notes_slide.notes_text_frame.text != proof.notes_slide.notes_text_frame.text):
                issue("source_notes_review_or_sha256")
            for sh in proof.shapes:
                if sh.name not in actual or actual[sh.name]._element.xml != sh._element.xml:
                    issue("saved_object_integrity:" + sh.name)
            cards = {key: actual[g.group_id] for g in option.groups if g.group_id in actual
                     for key in (g.group_id, *g.display_ids)}
            critical = {name for name in actual if name.endswith(("/text/body", "/text/value"))}
            page = pdf[idx - 1] if rendered else None
            metrics, labels, findings = measure_slide(slide, idx, canvas, cards, critical, page)
            for finding in findings:
                if finding.severity in {"HIGH", "BLOCKER"}:
                    issue(f"{finding.code}:{finding.object_id}")
            units = item.catalog.evidence.display_units
            groups = {key: group for group in option.groups for key in group.display_ids}
            table = next((sh for sh in slide.shapes if sh.has_table), None)
            fonts = []
            for column, unit in enumerate(units):
                group = groups[unit.display_id]
                text = unit.atom.text.strip()
                if option.family == "technical_table":
                    path = None
                    if table is not None and len(table.table.rows) == 2 and column < len(table.table.columns):
                        header, body = table.table.cell(0, column), table.table.cell(1, column)
                        font_sizes = [p.font.size.pt for p in body.text_frame.paragraphs if p.font.size]
                        fonts.extend(font_sizes)
                        def visible_cell(text, row):
                            if page is None:
                                return True
                            x = table.left.pt + sum(table.table.columns[j].width.pt for j in range(column))
                            y = table.top.pt + sum(table.table.rows[j].height.pt for j in range(row))
                            rect = pymupdf.Rect(x, y, x + table.table.columns[column].width.pt,
                                                y + table.table.rows[row].height.pt)
                            return _normalize(text) in _normalize(page.get_textbox(rect * canvas.torect(page.rect)))

                        if (header.text + ": " + body.text == displayed_text(unit.atom) and
                                visible_cell(header.text, 0) and visible_cell(body.text, 1)):
                            path = {"shape_id": table.shape_id, "cells": [[0, column], [1, column]]}
                else:
                    name = (group.group_id if group.role == "statement" else unit.display_id) + "/text/body"
                    sh = actual.get(name)
                    visible = next((label.visible for label in labels if label.name == name), False)
                    path = {"shape_id": sh.shape_id, "object_name": name} if (
                        sh is not None and sh.has_text_frame and visible and
                        (text in sh.text if group.role == "statement" else text == sh.text)) else None
                if path is None:
                    issue("missing_or_changed_visible_source:" + unit.display_id)
                locations.append({"case_id": item.catalog.evidence.inputs.case_id, "candidate_id": item.candidate.candidate_id,
                                  "slide": idx, "display_id": unit.display_id, "source": unit.atom.model_dump(mode="json"),
                                  "source_sha256": item.catalog.evidence.inputs.source_sha256,
                                  "attribute_ids": [a.attribute_id for a in item.catalog.evidence.attributes
                                                    if a.owner_id == unit.display_id],
                                  "placement": path, "libreoffice_verified": bool(rendered and path)})
            if option.family == "technical_table":
                metrics["min_critical_font_pt"] = min(fonts, default=None)
            if (metrics["min_critical_font_pt"] or 0) < 18:
                issue("critical_body_below_18pt")
            physical = [label.box for label in labels if label.critical]
            metrics["body_used_height_pt"] = round(max((r.y1 for r in physical), default=0)
                                                    - min((r.y0 for r in physical), default=0), 1)
            metrics["largest_value_pt"] = max((max(label.fonts, default=0) for label in labels
                                               if label.name.endswith("/text/value")), default=None)
            pages.append({"case_id": item.catalog.evidence.inputs.case_id, "candidate_id": item.candidate.candidate_id,
                          "treatment": item.candidate.treatment, "slide": idx,
                          "verified_native_connectors": sum(sh.shape_type == MSO_SHAPE_TYPE.LINE for sh in slide.shapes),
                          "native_tables": sum(sh.has_table for sh in slide.shapes), **metrics,
                          "findings": [finding.model_dump(mode="json") for finding in findings]})
    return {"passed": not errors, "errors": errors, "pages": pages, "crosswalk": locations}
