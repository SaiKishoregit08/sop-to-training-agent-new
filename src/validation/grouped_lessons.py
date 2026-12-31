"""Audit each grouped teaching block against certified source and saved geometry."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import re

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.ppt_builder.instructional_designer import source_categories
from src.ppt_builder.semantic_decomposition import certify_inputs
from src.ppt_builder.training_redesign import REVIEW, _sources
from src.ppt_builder.visual_design_director import build_director_catalog, check_candidate
from src.ppt_builder.visual_lessons import _ordered, qualified_pair
from src.validation.traceability_gate import enforce_no_question_rule
from src.validation.training_redesign import _native_rows, _source_row
from src.validation.visual_lessons import _verify_action_flow, _verify_condition, _verify_shape_print


_CONNECTIVES = {
    ("prior", "to"): ("before",), ("conducted", "in"): ("in",),
    ("subsequent", "to"): ("after",), ("at", "the", "time", "of"): ("during",),
    ("in", "cases", "where"): ("if",),
}


def _tokens(text):
    return tuple(re.findall(r"\w+|[^\w\s]", text.casefold()))


def _equivalent(saved, licensed):
    """Match the source text lexically, with only listed whole-phrase alternatives."""
    original, actual = _tokens(licensed), _tokens(saved)
    i = j = 0
    while i < len(original) and j < len(actual):
        if original[i] == actual[j]:
            i, j = i + 1, j + 1
            continue
        option = next(((src, dst) for src, dst in _CONNECTIVES.items()
                       if original[i:i+len(src)] == src and actual[j:j+len(dst)] == dst), None)
        if not option:
            return False
        i, j = i + len(option[0]), j + len(option[1])
    return i == len(original) and j == len(actual)


def _native_block(panel, named, reqs, headings, expected_edges):
    rows = panel.page.rows
    treatment = panel.pattern
    if treatment == "qualified_rule" and not qualified_pair(rows, reqs, headings):
        raise ValueError("The exception cannot be bound to the stated rule.")
    if treatment == "numbered_flow":
        if not _ordered(rows, panel.page, reqs, headings):
            raise ValueError("A stage connector lacks consecutive scope-compatible source steps.")
        expected_edges.extend(("source_numbered_order", f"{a.key}/panel", f"{b.key}/panel")
                              for a, b in zip(rows, rows[1:]))
    result = []
    for row in rows:
        ids = []

        def read(name):
            shape = named[f"{row.key}/{name}"]
            ids.append(shape.shape_id)
            return shape.text

        a = read("cell/0")
        if treatment == "action_flow":
            expected = row.cells[1].splitlines()
            pieces = []
            for i, statement in enumerate(expected):
                actual = read(f"action/{i}")
                runs = named[f"{row.key}/action/{i}"].text_frame.paragraphs[0].runs
                if not runs or not runs[0].font.bold or not runs[0].text.strip() or re.fullmatch(r"ACTION\s+\d+", runs[0].text, re.I):
                    raise ValueError("The task-specific action label is missing.")
                if not _equivalent(actual, statement):
                    raise ValueError("The action lead and instruction no longer teach the full certified action.")
                pieces.append(actual)
                if i:
                    expected_edges.append(("certified_action_order", f"{row.key}/action panel/{i-1}", f"{row.key}/action panel/{i}"))
            b = "\n".join(pieces)
        else:
            b = read("cell/1")
            if f"{row.key}/eligibility" in named:
                scope = read("eligibility")
                if treatment != "qualified_rule" or row is not rows[-1] or not scope.startswith("ONLY for "):
                    raise ValueError("Restricted eligibility is separated from its own exception.")
                b += f" {scope}"
            if f"{row.key}/qualification" in named:
                qualifier = read("qualification")
                if treatment != "qualified_rule" or row is not rows[-1] or not qualifier.casefold().startswith("provided "):
                    raise ValueError("The qualification is separated from its own exception.")
                b += f" {qualifier}"
            if f"{row.key}/limit lead" in named:
                if treatment != "scoped_limit":
                    raise ValueError("Limit applicability is connected to an incompatible block.")
                b = f"{read('limit lead')} {read('threshold')} {b}"
        if a != row.cells[0] or not _equivalent(b, row.cells[-1]):
            raise ValueError("A displayed instruction differs outside the permitted connective changes.")
        if treatment == "response_branch":
            expected_edges.append(("certified_trigger_response", f"{row.key}/trigger", f"{row.key}/response"))
        if treatment == "check" and named[f"{row.key}/check"].shape_type != MSO_SHAPE_TYPE.AUTO_SHAPE:
            raise ValueError("An inspection check lost its native marker.")
        result.append((panel.page, row, (a, b), ids, treatment))
    return result


def _arrows(slide, named, expected):
    wires = [s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.LINE]
    by_name = {s.name: s for s in wires}
    if len(wires) != len(expected) or set(by_name) != {f"Relationship {r} {a} => {b}" for r, a, b in expected}:
        raise ValueError("A connector is missing or has no independently certified source relation.")
    for relation, origin, target in expected:
        arrow = by_name[f"Relationship {relation} {origin} => {target}"]
        a, b = named[origin], named[target]
        start = arrow._element.xpath(".//a:stCxn")
        end = arrow._element.xpath(".//a:endCxn")
        tip = arrow._element.xpath(".//a:tailEnd")
        ids = ([(node.get("id"), node.get("idx")) for node in start],
               [(node.get("id"), node.get("idx")) for node in end])
        if (ids != ([(str(a.shape_id), "3")], [(str(b.shape_id), "1")])
                or arrow.rotation or a.left + a.width >= b.left
                or len(tip) != 1 or tip[0].get("type") != "triangle"):
            raise ValueError("A saved arrow changed direction, relationship or endpoint.")


def _frames(slide, deck, rendered):
    spans = [span for block in rendered.get_text("dict")["blocks"] for line in block.get("lines", ())
             for span in line["spans"] if span["text"].strip()]
    editable = [s for s in slide.shapes if s.has_table or s.has_text_frame and s.text.strip()]
    for i, a in enumerate(editable):
        _verify_shape_print(a, spans)
        if a.left < 0 or a.top < 0 or a.left+a.width > deck.slide_width or a.top+a.height > deck.slide_height:
            raise ValueError(f"{a.name} is outside the slide.")
        for b in editable[i+1:]:
            dx = min(a.left+a.width,b.left+b.width)-max(a.left,b.left)
            dy = min(a.top+a.height,b.top+b.height)-max(a.top,b.top)
            if min(dx, dy) > 25000:
                raise ValueError(f"Editable frames intersect: {a.name} and {b.name}.")


def _protected(req, cells, issued, base, ground, page, row, treatment, ids, named):
    certified = certify_inputs(base.certificate, ground, case_id=req.req_id, title=req.group_label,
                               requirement_ids=(req.req_id,))
    source = certified.statements[0]
    planned = (row.cells[-1],) if row is page.context else row.cells
    if treatment == "exact_lookup" and cells != planned:
        raise ValueError("A saved look-up header, value or governing context changed.")
    facets = _source_row(cells if treatment == "exact_lookup" else planned, req, source, page.headers, row is page.context,
                         base.headings.get(req.req_id, {}), certified)
    if treatment == "action_flow":
        _verify_action_flow(row, certified)
    if treatment == "response_branch":
        _verify_condition(cells, certified, req)
    result = "\n".join(cells)
    original = "\n".join(planned)
    for term in (*req.verbatim_limits, *req.exceptions):
        if _tokens(term) and _contains(_tokens(original), _tokens(term)) and not _contains(_tokens(result), _tokens(term)):
            raise ValueError("A mandatory quantitative, limit or exception phrase changed.")
    if treatment == "scoped_limit":
        director = build_director_catalog(certified)
        option = next(c for c in director.candidates if c.treatment == "scoped_value")
        check_candidate(director, option)
        valid = {a.source_text for a in director.evidence.attributes
                 if a.kind == "complete_parameter" and a.attribute_id in option.emphasis_ids}
        threshold = named[f"{row.key}/threshold"]
        if (threshold.text.rstrip(".") not in valid or threshold.text not in result
                or threshold.text_frame.paragraphs[0].font.size.pt < 26):
            raise ValueError("The prominent value lost its complete certified applicability.")
        ids = (*ids, threshold.shape_id)
    return {"requirement_id": req.req_id, "source": req.source.model_dump(mode="json"),
            "source_statement": req.statement, "verbatim_limits": req.verbatim_limits, "exceptions": req.exceptions,
            "learner_text": cells, "native_shape_ids": ids, "protected_facets": facets,
            "source_certificate": source.certificate, "treatment": treatment, "category": issued[req.req_id]}


def _contains(text, phrase):
    return any(text[i:i+len(phrase)] == phrase for i in range(len(text)-len(phrase)+1))


def audit_grouped_lessons(content, entries, groundings, pdf_path, *, complete):
    deck = Presentation(BytesIO(content))
    crosswalk, slides, findings = [], [], []
    required, placed, required_forms, forms, required_art, art = (set() for _ in range(6))
    with pymupdf.open(pdf_path) as pdf:
        if len(deck.slides) != len(entries) or len(pdf) != len(entries) or deck.core_properties.subject != REVIEW:
            raise ValueError("Editable and rendered counts or review status differ.")
        for i, ((context, lesson), saved, printed) in enumerate(zip(entries, deck.slides, pdf, strict=True), 1):
            package, base, reqs, criteria, artwork = context
            sop = package.document_metadata.sop_id
            categories = source_categories(package)
            required.update((sop, k) for k, req in reqs.items() if req.eligibility.include_in_ppt)
            required_forms.update((sop, k) for k in criteria)
            required_art.update((sop, k) for k in base.artwork_index)
            page = lesson.page
            named = {s.name: s for s in saved.shapes}
            try:
                if len(named) != len(saved.shapes):
                    raise ValueError("A saved native object name is ambiguous.")
                _frames(saved, deck, printed)
                enforce_no_question_rule(printed.get_text())
                citation = _sources(page, reqs, base.artwork_index, criteria)
                for name, value in (("Training title", page.title), ("Learning objective", page.objective),
                                    ("Visible citation", citation), ("Review status", f"{REVIEW}  /  {i:02}")):
                    if named[name].text != value:
                        raise ValueError(f"{name} changed.")
                expected_edges = []
                if page.asset_id:
                    item = base.artwork_index[page.asset_id]
                    p = named[f"Original artwork {page.asset_id}"]
                    if (sha256(p.image.blob).hexdigest() != item["sha256"] or not printed.get_image_info()
                            or abs(p.width/p.height/(item["width"]/item["height"])-1) > .005):
                        raise ValueError("Original artwork is altered, distorted or missing.")
                    art.add((sop, page.asset_id))
                    native = []
                elif lesson.native_lookup:
                    native = [(page, row, cells, ids, "exact_lookup") for row, cells, ids in _native_rows(saved, page)]
                else:
                    native = [item for pane in lesson.visuals
                              for item in _native_block(pane, named, reqs, base.headings, expected_edges)]
                _arrows(saved, named, expected_edges)
                for key, item in base.artwork_index.items():
                    if item["placement"] == "evidence_reference" and sha256(artwork[key]).hexdigest() == item["sha256"]:
                        art.add((sop, key))
                row_count = 0
                for block, row, cells, ids, treatment in native:
                    if row.key in criteria:
                        criterion = criteria[row.key]
                        if cells != (criterion.activity, criterion.criterion):
                            raise ValueError("A form acceptance criterion changed.")
                        forms.add((sop, row.key))
                    for key in row.source_ids:
                        if complete and (sop, key) in placed:
                            raise ValueError(f"Duplicate coverage for {key}.")
                        proof = _protected(reqs[key], cells, categories, base, groundings[sop], block, row,
                                           treatment, ids, named)
                        placed.add((sop, key))
                        row_count += 1
                        crosswalk.append({"sop_id": sop, "slide": i, "lesson_title": page.title, **proof})
                if row_count > 5:
                    raise ValueError("The grouped lesson exceeds the five-requirement cap.")
                plots = tuple(v.pattern for v in lesson.visuals)
                slides.append({"slide": i, "sop_id": sop, "title": page.title, "kind": page.kind, "objective": page.objective,
                               "pattern": " / ".join(dict.fromkeys(plots)) or ("exact_lookup" if lesson.native_lookup else "source_artwork"),
                               "certified_links": len(expected_edges), "requirements": row_count,
                               "reference_artwork_sha256": base.artwork_index[page.asset_id]["sha256"] if page.asset_id else None})
            except (KeyError, ValueError, StopIteration) as error:
                findings.append({"slide": i, "issue": str(error)})
    if complete:
        for label, expected, actual in (("requirement", required, placed), ("form row", required_forms, forms), ("artwork", required_art, art)):
            findings.extend({"issue": f"Missing {label}: {value}."} for value in sorted(expected-actual))
    return {"status": "FAILED" if findings else REVIEW, "findings": findings, "slides": slides, "crosswalk": crosswalk,
            "verified_original_assets": len(art), "form_criteria": len(forms),
            "patterns": dict(Counter(s["pattern"] for s in slides))}
