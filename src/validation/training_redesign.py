"""Readback and protected-source audit for the isolated redesign."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import re
import unicodedata

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.core.requirement_text import has_instruction, parse_table_fields
from src.first_stage.source_obligations import normalized_text
from src.ppt_builder.instructional_designer import source_categories
from src.ppt_builder.semantic_decomposition import certify_inputs
from src.ppt_builder.training_redesign import REVIEW, _PLAIN, source_action_lines
from src.ppt_builder.visual_design_director import build_director_catalog, check_candidate
from src.validation.traceability_gate import enforce_no_question_rule


def _canon(text):
    return normalized_text(text)


def _print_key(text):
    return re.sub(r"\s+|\u00ad", "", unicodedata.normalize("NFKC", text))


def _match_body(actual, expected, exact):
    original = _canon(expected)
    if _canon(actual) == original:
        return True
    alternate = expected
    for phrase, shortened in _PLAIN:
        alternate = re.sub(phrase, shortened, alternate, flags=re.I)
    return (_canon(actual) == _canon(alternate) and
            all(_canon(term) in _canon(actual) for term in exact if _canon(term) in original))


def _strip_details(value, req):
    lines = value.splitlines()
    details = tuple(dict.fromkeys(term for term in (*req.verbatim_limits, *req.exceptions)
                                  if has_instruction(term) and term not in req.statement))
    if details and tuple(lines[-len(details):]) != details:
        raise ValueError("A separate source limit or exception is missing.")
    return "\n".join(lines[:-len(details)] if details else lines)


def _source_row(cells, req, source, headers, context, heading, certified):
    """Reconstitute the requirement from actual editable fields, without slide notes."""
    facets = source.protected_facets
    details = tuple(f.source_text for f in facets if f.kind in {
        "quantity", "prohibition", "prerequisite", "criterion", "role", "exception"
    })
    if req.presentation == "table" and (fields := parse_table_fields(req.statement)):
        names, expected = zip(*fields)
        actual = (*cells[:-1], _strip_details(cells[-1], req))
        if tuple(headers) != names or actual != expected:
            raise ValueError("An original technical header or cell changed.")
    else:
        body = _strip_details(cells[-1], req)
        cue = cells[0] if len(cells) == 2 else ""
        if not context and _match_body(f"{cue} {body}", req.statement, details):
            pass
        elif not _match_body(body, req.statement, details):
            graph = build_director_catalog(certified)
            atoms = [unit.atom for unit in graph.evidence.display_units]
            protections = (*req.verbatim_limits, *req.exceptions, *details)
            if body != "\n".join(source_action_lines(atoms, protections)):
                raise ValueError("The row cannot be reconstructed as an equivalent certified instruction.")
        elif (cue and cue != heading.get("cue")
              and not any(_canon(cue) in _canon(span) for span in source.source_spans)):
            raise ValueError("The visible row cue is absent from its original source.")
    native = "\n".join(cells)
    # The source clause and technical-key facets are proven by reconstruction
    # above. Terms bound to a separate field must be present in the saved row.
    for facet in facets:
        if facet.field != "original_statement" or facet.kind == "quantity":
            witness = _canon(facet.source_text)
            if witness not in _canon(native) and not (
                    req.presentation == "table" and witness in _canon(req.statement)):
                raise ValueError(f"Protected {facet.kind} not found in the editable row.")
    return [dict(facet_id=facet.facet_id, kind=facet.kind, source_text=facet.source_text,
                 governed_by=list(facet.governed_by), parent_id=facet.parent_id,
                 comparator=facet.comparator, unit=facet.unit, values=list(facet.values))
            for facet in facets]


def _native_rows(actual, plan):
    index = {shape.name: shape for shape in actual.shapes}
    tables = [shape for shape in actual.shapes if shape.has_table]
    if tables:
        if len(tables) != 1:
            raise ValueError("A teaching table is ambiguous.")
        table = tables[0].table
        cells = tuple(tuple(cell.text for cell in row.cells) for row in table.rows)
        if not cells or cells[0] != plan.headers or len(cells) != len(plan.rows) + 1:
            raise ValueError("The saved teaching table lost its headers or row count.")
        if any(cell.is_spanned or cell.is_merge_origin for cell in table.iter_cells()):
            raise ValueError("The saved teaching table has an ambiguous merged field.")
        result = [(row, values, [tables[0].shape_id]) for row, values in zip(plan.rows, cells[1:], strict=True)]
    else:
        result = []
        for row in plan.rows:
            shapes = [index[f"Source row {row.key} / {i}"] for i in (1, 2)]
            result.append((row, tuple(shape.text for shape in shapes), [shape.shape_id for shape in shapes]))
    if plan.context:
        shape = index[f"Source row {plan.context.key} / 2"]
        result.insert(0, (plan.context, (shape.text,), [shape.shape_id]))
    return result


def _boxes(slide):
    return [(shape.name, (shape.left, shape.top, shape.left + shape.width, shape.top + shape.height))
            for shape in slide.shapes if shape.has_table or shape.has_text_frame and shape.text.strip()]


def audit_redesign(content, plan, package, grounding, criteria, artwork, pdf_path):
    """Audit every saved row against the strict certificate, then check the rendered slides."""
    deck = Presentation(BytesIO(content))
    reqs = {req.req_id: req for module in package.modules for req in module.requirements
            if req.eligibility.include_in_ppt}
    classes = source_categories(package)
    accepted = {}
    form_rows = {f"{row.annexure_id}:{row.page}:{row.table_id}:{row.row}": row for row in criteria}
    issues, comparisons = [], []
    seen_forms, assets = set(), set()

    def finding(slide, code, message):
        issues.append({"slide": slide, "code": code, "message": message})

    if deck.core_properties.subject != REVIEW or len(deck.slides) != len(plan.pages):
        finding(None, "DECK_IDENTITY", "The deck lost its review status or planned pages.")
    with pymupdf.open(pdf_path) as pdf:
        if len(pdf) != len(deck.slides):
            finding(None, "RENDER_COUNT", "Rendered and editable page counts differ.")
        for n, (slide, page, rendered) in enumerate(zip(deck.slides, plan.pages, pdf), 1):
            named = {shape.name: shape for shape in slide.shapes}
            for name, expected in (("Training title", page.title), ("Learning objective", page.objective),
                                   ("Review status", f"{REVIEW}  /  {n:02}")):
                shape = named.get(name)
                if shape is None or not shape.has_text_frame or shape.text != expected:
                    finding(n, "VISIBLE_LEARNING_CHROME", f"Missing or altered {name}.")
            visible = rendered.get_text()
            if REVIEW not in visible or _canon(page.objective) not in _canon(visible):
                finding(n, "RENDERED_OBJECTIVE", "The rendered objective or review mark is missing.")
            enforce_no_question_rule(visible)
            boxes = _boxes(slide)
            for i, (name, (x1, y1, x2, y2)) in enumerate(boxes):
                if x1 < 0 or y1 < 0 or x2 > deck.slide_width + 2000 or y2 > deck.slide_height + 2000:
                    finding(n, "NATIVE_FRAME_BOUNDS", name)
                for other, (a1, b1, a2, b2) in boxes[i + 1:]:
                    if min(x2, a2) - max(x1, a1) > 21000 and min(y2, b2) - max(y1, b1) > 21000:
                        finding(n, "NATIVE_FRAME_OVERLAP", f"{name} intersects {other}.")
            connectors = [s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.LINE]
            expected_connectors = {f"Documented response {row.key}" for row in page.rows if row.connector}
            if {shape.name for shape in connectors} != expected_connectors or len(connectors) != len(expected_connectors):
                finding(n, "CONNECTOR_SCOPE", "A connector differs from the certified trigger mapping.")
            for connector in connectors:
                arrow = connector._element.xpath(".//a:tailEnd")
                if len(arrow) != 1 or arrow[0].get("type") != "triangle" or connector.rotation:
                    finding(n, "CONNECTOR_DIRECTION", connector.name)
            word_count = long_blocks = 0
            if page.asset_id:
                shape = named.get(f"Original artwork {page.asset_id}")
                if (shape is None or shape.shape_type != MSO_SHAPE_TYPE.PICTURE
                        or sha256(shape.image.blob).hexdigest() != plan.artwork_index[page.asset_id]["sha256"]):
                    finding(n, "ORIGINAL_ARTWORK", "Original diagram or form changed.")
                else:
                    record = plan.artwork_index[page.asset_id]
                    aspect = record["width"] / record["height"]
                    if abs((shape.width / shape.height) / aspect - 1) > .005:
                        finding(n, "ARTWORK_ASPECT", "Source visual changed proportions.")
                    x1, y1 = shape.left.pt, shape.top.pt
                    x2, y2 = x1 + shape.width.pt, y1 + shape.height.pt
                    image_boxes = [info["bbox"] for info in rendered.get_image_info()]
                    if not any(max(abs(a - b) for a, b in zip((x1, y1, x2, y2), box, strict=True)) < 2
                               for box in image_boxes):
                        finding(n, "RENDER_ARTWORK", "Original visual was not rendered at its verified placement.")
                    assets.add(page.asset_id)
            else:
                for row, cells, locations in _native_rows(slide, page):
                    expected_cells = (row.cells[-1],) if row is page.context else row.cells
                    word_count += sum(len(cell.split()) for cell in cells)
                    long_blocks += sum(len(p.split()) >= 35 for cell in cells for p in cell.splitlines())
                    if cells != expected_cells:
                        finding(n, "NATIVE_ROW_CHANGED", row.key)
                    if row.key in form_rows:
                        criterion = form_rows[row.key]
                        if cells != (criterion.activity, criterion.criterion):
                            finding(n, "ANNEXURE_CRITERION_CHANGED", criterion.citation)
                        else:
                            seen_forms.add(row.key)
                        continue
                    for key in row.source_ids:
                        req = reqs[key]
                        try:
                            certified = certify_inputs(plan.certificate, grounding, case_id=key, title=req.group_label,
                                                       requirement_ids=(key,))
                            source = certified.statements[0]
                            facets = _source_row(cells, req, source, page.headers, row is page.context,
                                                 plan.headings.get(key, {}), certified)
                            if row.scoped_value:
                                catalog = build_director_catalog(certified)
                                option = next(c for c in catalog.candidates if c.treatment == "scoped_value")
                                check_candidate(catalog, option)
                                expected_values = {a.source_text for a in catalog.evidence.attributes
                                                   if a.attribute_id in option.emphasis_ids and a.kind == "complete_parameter"}
                                hero = named.get(f"Scoped value {row.key}")
                                if (hero is None or hero.text not in expected_values or hero.text not in cells[-1]
                                        or hero.text_frame.paragraphs[0].font.size.pt < 21):
                                    raise ValueError("The verified scope and quantitative emphasis are not visible together.")
                                locations = [*locations, hero.shape_id]
                            if row.connector:
                                catalog = build_director_catalog(certified)
                                offer = next(c for c in catalog.candidates if c.treatment == "response_flow")
                                check_candidate(catalog, offer)
                                atoms = [item.atom for item in catalog.evidence.display_units]
                                cond = next(j for j, atom in enumerate(atoms) if atom.kind == "condition")
                                if (not offer.edge_ids or len(atoms) <= cond + 1
                                        or any(a.kind != "response" for a in atoms[cond + 1:])
                                        or _canon(cells[0]) != _canon(" ".join(atom.text for atom in atoms[:cond + 1]))
                                        or _canon(_strip_details(cells[1], req)) != _canon(
                                            " ".join(atom.text for atom in atoms[cond + 1:]))):
                                    raise ValueError("The arrow does not link the complete certified trigger and response.")
                            if key in accepted:
                                raise ValueError("The source instruction appears in more than one teaching row.")
                            if classes[key] == "A" and page.kind == "references":
                                raise ValueError("An essential instruction appears only in reference slides.")
                            accepted[key] = {
                                "requirement_id": key, "source": req.source.model_dump(mode="json"),
                                "source_class": classes[key], "slide": n, "objective": page.objective,
                                "native_objects": locations, "source_certificate": source.certificate,
                                "learner_text": list(cells), "protected_facets": facets,
                                "treatment": row.presentations, "verified_from_visible_cells": True,
                            }
                        except (ValueError, StopIteration) as exc:
                            finding(n, "PROTECTED_SOURCE_SCOPE", f"{key} · {exc}")
                print_spans = [span for block in rendered.get_text("dict")["blocks"] for line in block.get("lines", ())
                               for span in line["spans"] if span["text"].strip()]
                for name, (x1, y1, x2, y2) in boxes:
                    body = name.startswith(("Source row ", "Scoped value ")) or named[name].has_table
                    if not (body or name in {"Training title", "Learning objective"}):
                        continue
                    if not named[name].has_table and not named[name].text.strip():
                        continue
                    frame = pymupdf.Rect(x1 / 12700 - .12, y1 / 12700 - .12, x2 / 12700 + .12, y2 / 12700 + .12)
                    spans = [span for span in print_spans if pymupdf.Rect(span["bbox"]) in frame]
                    shape = named[name]
                    paragraphs = (p for cell in shape.table.iter_cells() for p in cell.text_frame.paragraphs
                                  ) if shape.has_table else shape.text_frame.paragraphs
                    printed = _print_key("".join(span["text"] for span in spans))
                    if any(token not in printed for paragraph in paragraphs if (token := _print_key(paragraph.text))):
                        finding(n, "LOCAL_RENDERED_TEXT", f"Text is missing or extends past its own frame in {name}.")
                    floor = 12.8 if shape.has_table else 21 if name.startswith("Scoped value ") else 16.8 if body else 14.8
                    if not spans or min(s["size"] for s in spans) < floor:
                        finding(n, "READABLE_NATIVE_TYPE", f"Rendered editable {name} is absent or too small.")
            actual_foot = max((y for _, (_, _, _, y) in boxes if y < 6.85 * 914400), default=0) / 914400
            comparisons.append({"slide": n, "title": page.title, "objective": page.objective, "layout": page.kind,
                                "source_artwork_sha256": (plan.artwork_index[page.asset_id]["sha256"]
                                                          if page.asset_id else None),
                                "rows": len(page.rows), "words": word_count, "paragraphs_35_words": long_blocks,
                                "connector_count": len(connectors), "table_count": sum(s.has_table for s in slide.shapes),
                                "body_bottom_in": round(actual_foot, 2),
                                "density_review": (word_count >= 125 and long_blocks >= 3),
                                "spare_space_review": not page.asset_id and actual_foot < 4.03})
    for key in sorted(reqs.keys() - accepted.keys()):
        finding(None, "REQUIREMENT_WITHOUT_VISIBLE_PROOF", key)
    for key in sorted(form_rows.keys() - seen_forms):
        finding(None, "FORM_CRITERION_WITHOUT_VISIBLE_PROOF", key)
    for key, item in plan.artwork_index.items():
        if key not in artwork or sha256(artwork[key]).hexdigest() != item["sha256"]:
            finding(None, "ORIGINAL_ARTWORK_EVIDENCE", key)
        if item["placement"] == "in_deck" and key not in assets:
            finding(None, "ORIGINAL_ARTWORK_WITHOUT_PLACEMENT", key)
    main = [row for row in comparisons if row["layout"] not in {"references", "forms", "artwork"}]
    structured = [row for row in main if (row["table_count"] or row["connector_count"]
                  or row["layout"] in {"procedure", "readiness", "safety", "records", "control", "decision"})]
    if len(structured) * 2 <= len(main):
        finding(None, "REDESIGN_NOT_ACHIEVED", "The main lesson pages primarily consist of source paragraphs.")
    return {
        "status": "NOT ACHIEVED" if issues else "PASSED AUTOMATED CHECKS · VISUAL REVIEW REQUIRED",
        "review_status": REVIEW, "trainer_approval": "pending", "sme_qa_approval": "pending",
        "requirements": len(reqs), "verified": len(accepted), "verified_form_rows": len(seen_forms),
        "protected_facets": sum(len(item["protected_facets"]) for item in accepted.values()),
        "pptx_sha256": sha256(content).hexdigest(), "source_sha256": plan.certificate.source_sha256,
        "slide_count": len(deck.slides), "main_slide_count": len(main),
        "instructional_layouts": dict(Counter(item["layout"] for item in main)), "findings": issues,
        "slides": comparisons, "crosswalk": list(accepted.values()),
    }
