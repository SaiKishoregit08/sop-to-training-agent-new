"""Editable review slides driven by independently certified evidence choices."""

from dataclasses import dataclass
from io import BytesIO

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Inches

from src.ppt_builder import styles
from src.ppt_builder.evidence_candidates import EvidenceCatalog, EvidenceSelection, build_catalog, validate_selection
from src.ppt_builder.layouts import Layout, Row, line_count
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.rendering import _page, _rectangle, _render_table, _text
from src.ppt_builder.semantic_visual_rendering import _arrow, displayed_text
from src.ppt_builder.visual_deck_layout import BOTTOM, TOP, WIDTH, block_height
from src.validation.traceability_gate import enforce_no_question_rule
from src.validation.visual_readability import measure_slide


@dataclass(frozen=True)
class EvidenceComposition:
    catalog: EvidenceCatalog
    selection: EvidenceSelection


LABELS = {"condition": "When this applies", "response": "Required response", "context": "Scope or prior instruction",
          "scope": "Applicability", "limit": "Required limit", "monitoring": "Monitoring",
          "exception": "Exception", "prerequisite": "Before proceeding", "prohibition": "Operating rule",
          "source": "Source detail", "role": "Accountability", "action": "Required action", "record": "Required record",
          "statement": "Source instruction"}


def _frame(slide, group, x, y, w, h, label, *, warning=False):
    fill = styles.AMBER if warning else styles.LIGHT
    panel = _rectangle(slide, group.group_id, x, y, w, h, fill)
    _text(slide, group.group_id + "/label", x + .15, y + .12, w-.30, .38, label,
          size=14, color=styles.RED if warning else styles.TEAL, bold=True)
    return panel


def _focus_height(value, width):
    size = next((x for x in (34, 30, 26, 23) if line_count(value, width, x, True) == 1), 23)
    return size, block_height(value, width, size, True)


def _group_height(group, units, width, emphases):
    return .66 + sum(block_height(displayed_text(units[key].atom), width-.56, 18) + .035 +
                     (_focus_height(emphases[key], width-.56)[1] if key in emphases else 0)
                     for key in group.display_ids)


def _render_group(slide, group, units, rect, emphases, label, *, warning=False):
    x, y, width, height = rect
    if y + height > BOTTOM + .03 or _group_height(group, units, width, emphases) > height + .03:
        raise ValueError("The complete source group does not fit at 18 pt.")
    panel = _frame(slide, group, x, y, width, height, label, warning=warning)
    cursor = y+.57
    for key in group.display_ids:
        value = emphases.get(key)
        if value:
            size, h = _focus_height(value, width-.56)
            _text(slide, key+"/focus", x+.26, cursor, width-.56, h, value, size=size, color=styles.TEAL, bold=True)
            cursor += h
        text = displayed_text(units[key].atom)
        bold = warning and "immediately" in text.casefold() and key == group.display_ids[0]
        h = block_height(text, width-.56, 18, bold)
        if len(group.display_ids) > 1:
            _rectangle(slide, key+"/marker", x+.11, cursor+.05, .065, .065, styles.RED if warning else styles.TEAL)
        _text(slide, key+"/text/body", x+.26, cursor, width-.56, h,
              text, size=18, color=styles.INK, bold=bold)
        cursor += h+.035
    if cursor > y + height + .02:
        raise ValueError("Source text overflows its verified group.")
    return panel


def _exact(slide, catalog, option):
    y = TOP
    for source, group in zip(catalog.inputs.statements, option.groups, strict=True):
        h = block_height(source.original_statement, WIDTH-.5, 18) + .12
        panel_h = min(BOTTOM - y, max(1.22, h+.64))
        if h+.52 > panel_h:
            raise ValueError("The exact source fallback exceeds the readable slide area.")
        _frame(slide, group, styles.LEFT, y, WIDTH, panel_h, "Source instruction")
        _text(slide, group.group_id+"/text/source", styles.LEFT+.25, y+.55, WIDTH-.5, h,
              source.original_statement, size=18, color=styles.INK)
        y += panel_h+.16


def _response(slide, option, units, emphases, links):
    y = TOP
    groups = option.groups
    if groups[0].role == "context":
        group = groups[0]
        h = _group_height(group, units, WIDTH, emphases)
        tag = "Applicability and limit" if any(d in emphases for d in group.display_ids) else LABELS["context"]
        _render_group(slide, group, units, (styles.LEFT, y, WIDTH, h), emphases, tag)
        y += h+.16
        groups = groups[1:]
    condition, response = groups
    gap = .74
    left = (WIDTH-gap)*.41
    right = WIDTH-gap-left
    height = max(_group_height(condition, units, left, emphases),
                 _group_height(response, units, right, emphases)+.25, 2.3)
    c = _render_group(slide, condition, units, (styles.LEFT, y, left, height), emphases, LABELS["condition"])
    r = _render_group(slide, response, units, (styles.LEFT+left+gap, y, right, height), emphases,
                      LABELS["response"], warning=True)
    if links:
        _arrow(slide, c, r, "VERIFIED-TRIGGER")


def _structured(slide, catalog, option, units, emphases, chosen_edges):
    groups = option.groups
    gap = .18
    # Qualified exceptions benefit from more width. Separate checkpoints are grouped by source witness.
    columns = len(groups) if option.family == "ordered_steps" else 1 if option.family == "rule_exception" else 2
    width = (WIDTH-gap*(columns-1))/columns
    y = TOP
    panels = {}
    for start in range(0, len(groups), columns):
        row = groups[start:start+columns]
        height = max(1.22, *(_group_height(group, units, width, emphases) for group in row))
        for j, group in enumerate(row, start):
            i = j-start
            text = LABELS.get(group.role, "Instruction")
            if option.family == "ordered_steps":
                text = f"Source-listed step {j+1}"
            elif option.family == "checkpoints":
                statement = next(s for s in catalog.inputs.statements
                                 if s.source_id == units[group.display_ids[0]].atom.source_id)
                text = statement.label
            panel = _render_group(slide, group, units, (styles.LEFT+i*(width+gap), y, width, height),
                                  emphases, text, warning=group.role in {"prohibition", "response"})
            panels.update((key, panel) for key in group.display_ids)
        y += height + gap
    if option.family == "ordered_steps":
        for edge in chosen_edges:
            _arrow(slide, panels[edge.from_display_id], panels[edge.to_display_id], edge.edge_id)


def _table(slide, option, units):
    ordered = [units[key] for key in option.groups[0].display_ids]
    source = [displayed_text(u.atom).partition(": ") for u in ordered]
    if any(not delimiter for _, delimiter, _ in source):
        raise ValueError("Source table headings are required.")
    headers = tuple(name for name, _, _ in source) + ("Source",)
    cells = tuple(value for _, _, value in source) + (f"p. {ordered[0].atom.citation.page}",)
    width = (WIDTH-1.0)/len(source)
    layout = Layout("Source technical row", (width,)*len(source) + (1.,), headers, kind="table", font_size=18)
    shape = _render_table(slide, [Row(cells, "")], layout, top=TOP+.15, header_height=.75).shape
    if shape.top + shape.height > Inches(BOTTOM):
        raise ValueError("The complete native technical row exceeds the canvas.")


def render_evidence_deck(compositions):
    result = Presentation()
    result.slide_width, result.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
    result.core_properties.subject = "REVIEW REQUIRED"
    for item in compositions:
        catalog, selection = item.catalog, item.selection
        issues = validate_selection(build_catalog(catalog.inputs), selection, catalog=catalog)
        if issues:
            raise ValueError(", ".join(issues))
        option = next(o for o in catalog.options if o.layout_id == selection.layout_id)
        units = {u.display_id: u for u in catalog.display_units}
        focuses = {a.owner_id: a.source_text for a in catalog.attributes if a.attribute_id in selection.emphasis_ids}
        edges = tuple(e for e in catalog.relationships if e.edge_id in selection.relationship_ids)
        slide = _page(result, catalog.inputs.title,
                      f"{catalog.inputs.sop_id} / {option.family.replace('_',' ').upper()}", "")
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = styles.WHITE
        _text(slide, "Chrome: review", styles.LEFT+3.15, 7.01, 4.0, .36, "REVIEW REQUIRED",
              size=11, color=styles.RED, bold=True)
        citations = dict.fromkeys(f"{s.citation.section.split()[0]} p. {s.citation.page}" for s in catalog.inputs.statements)
        _text(slide, "Chrome: source", styles.LEFT+7.8, 7.01, WIDTH-7.8, .36, "Source " + " · ".join(citations),
              size=11, color=styles.MUTED)
        if option.family == "exact_source":
            _exact(slide, catalog, option)
        elif option.family in {"response_group", "threshold_and_response"}:
            _response(slide, option, units, focuses, edges)
        elif option.family == "technical_table":
            _table(slide, option, units)
        else:
            _structured(slide, catalog, option, units, focuses, edges)
        source = [f"{s.requirement_id} | {s.citation.section} | p. {s.citation.page}\n{s.original_statement}"
                  for s in catalog.inputs.statements]
        lines = ["REVIEW REQUIRED", catalog.inputs.source_sha256, digest(catalog), digest(selection)]
        lines.extend(source)
        slide.notes_slide.notes_text_frame.text = "\n".join(lines)
        enforce_no_question_rule("\n".join(s.text for s in slide.shapes if s.has_text_frame))
    out = BytesIO()
    result.save(out)
    return out.getvalue()


def validate_evidence_deck(content, compositions, *, rendered=None):
    result = Presentation(BytesIO(content))
    expected = Presentation(BytesIO(render_evidence_deck(compositions)))
    errors, pages, placements = [], [], []
    if (len(result.slides) != len(compositions) or result.core_properties.subject != "REVIEW REQUIRED" or
            (result.slide_width,result.slide_height) != (expected.slide_width,expected.slide_height)):
        return {"passed": False, "errors": ["deck_identity_or_review_disposition"], "crosswalk": [], "pages": []}
    canvas = pymupdf.Rect(0,0,result.slide_width.pt,result.slide_height.pt)
    pdf = pymupdf.open(stream=rendered,filetype="pdf") if rendered else pymupdf.open()
    with pdf:
        if rendered and len(pdf) != len(result.slides):
            return {"passed": False, "errors": ["rendered_page_count"], "crosswalk": [], "pages": []}
        for index, (slide, proof, comp) in enumerate(zip(result.slides,expected.slides,compositions,strict=True), 1):
            actual = {s.name:s for s in slide.shapes}
            if (len(actual) != len(slide.shapes) or list(actual) != [s.name for s in proof.shapes] or
                    slide._element.get("show") in {"0","false"}):
                errors.append(f"{index}:missing_duplicate_or_hidden_object")
            if not slide.has_notes_slide or slide.notes_slide.notes_text_frame.text != proof.notes_slide.notes_text_frame.text:
                errors.append(f"{index}:source_notes_or_review_label")
            for item in proof.shapes:
                shape = actual.get(item.name)
                if shape is None or shape._element.xml != item._element.xml:
                    errors.append(f"{index}:saved_object_integrity:{item.name}")
            option = next(o for o in comp.catalog.options if o.layout_id == comp.selection.layout_id)
            group_by_display = {key:g for g in option.groups for key in g.display_ids}
            panels = {key:actual[g.group_id] for key,g in group_by_display.items() if g.group_id in actual}
            panels.update({g.group_id:actual[g.group_id] for g in option.groups if g.group_id in actual})
            critical = {n for n in actual if n.endswith(("/text/body","/text/source","/focus"))}
            metrics, _, findings = measure_slide(slide,index,canvas,panels,critical,pdf[index-1] if rendered else None)
            errors.extend(f"{index}:{f.code}:{f.object_id}" for f in findings if f.severity in {"HIGH","BLOCKER"})
            tables = [s for s in slide.shapes if s.has_table]
            for j, unit in enumerate(comp.catalog.display_units):
                exact = displayed_text(unit.atom)
                location = None
                if option.family == "technical_table" and len(tables) == 1:
                    t = tables[0]
                    if len(t.table.rows) > 1 and len(t.table.columns) > j and (
                            t.table.cell(0,j).text + ": " + t.table.cell(1,j).text == exact):
                        location = {"native_shape_id": t.shape_id, "cells": [[0,j],[1,j]]}
                else:
                    group = group_by_display[unit.display_id]
                    name = (group.group_id+"/text/source" if option.family=="exact_source" else unit.display_id+"/text/body")
                    s = actual.get(name)
                    if s is not None and s.has_text_frame and (exact in s.text if option.family=="exact_source" else exact==s.text):
                        location = {"native_shape_id": s.shape_id, "object": name}
                if not location:
                    errors.append(f"{index}:missing_or_changed_source_text:{unit.display_id}")
                placements.append({"case_id": comp.catalog.inputs.case_id, "slide": index, "display_id": unit.display_id,
                                   "source_witness": unit.atom.model_dump(mode="json"), "native_location": location,
                                   "embedded_attribute_ids": [a.attribute_id for a in comp.catalog.attributes
                                                             if a.owner_id == unit.display_id],
                                   "rendered": bool(rendered)})
            pages.append({"case_id":comp.catalog.inputs.case_id,"slide":index,"family":option.family,**metrics,
                          "verified_native_connectors":sum(s.shape_type==MSO_SHAPE_TYPE.LINE for s in slide.shapes),
                          "native_tables":len(tables),"review_codes":[f.code for f in findings]})
    return {"passed": not errors, "errors": errors, "crosswalk": placements, "pages": pages}
