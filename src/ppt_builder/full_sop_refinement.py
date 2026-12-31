"""Opt-in full-document assembly, objective comparison and fail-closed readback."""

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Inches, Pt

from src.ppt_builder.generic_visual_design import generic_offers, measure_design, rank_valid_offers, teaching_priority
from src.ppt_builder.layouts import line_count, line_height
from src.ppt_builder.semantic_decomposition import certify_inputs
from src.ppt_builder.semantic_visual_rendering import displayed_text
from src.ppt_builder.teaching_units import TeachingUnitPlan
from src.ppt_builder.visual_deck_layout import BOTTOM, TOP, WIDTH
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.visual_readability import measure_slide


@dataclass(frozen=True)
class RefinementResult:
    content: bytes
    pdf: bytes
    pages: tuple[dict, ...]
    crosswalk: tuple[dict, ...]


def _digest(data):
    return sha256(data).hexdigest()


def _notes(slide):
    return slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""


def _element_signature(element):
    # Preserve expanded XML names and all native values independent of inherited prefixes.
    return (element.tag, tuple(sorted(element.attrib.items())), element.text,
            tuple(_element_signature(child) for child in element))


def slide_signature(slide):
    return (tuple(_element_signature(sh._element) for sh in slide.shapes), _notes(slide), slide._element.get("show"),
            tuple(_digest(sh.image.blob) for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE))


def _shape_tree_has_external_parts(slide):
    return any("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}" in name
               for element in slide.shapes._spTree.iter() for name in element.attrib)


def _number(slide, page):
    for shape in slide.shapes:
        if shape.name not in {"Chrome: footer", "Chrome: review status"}:
            continue
        for paragraph in shape.text_frame.paragraphs:
            for run in paragraph.runs:
                run.text = re.sub(r"(/\s*)\d+\b", lambda match: f"{match[1]}{page:02d}", run.text)


def _put_slide(target, source, number):
    if _shape_tree_has_external_parts(source):
        raise ValueError("The proposed native page references other presentation parts.")
    _number(source, number)
    old = target.shapes._spTree
    old.getparent().replace(old, deepcopy(source.shapes._spTree))
    target.notes_slide.notes_text_frame.text = _notes(source)


def _table_cells(shape):
    return tuple(tuple(cell.text for cell in row.cells) for row in shape.table.rows)


def resize_table(shape, *, maximum=20):
    """Increase editable row sizes when the exact cells fit on the existing page."""
    if not shape.has_table or shape.top + shape.height > Inches(BOTTOM):
        return None
    table = shape.table
    if any(cell.is_spanned or cell.is_merge_origin for cell in table.iter_cells()):
        return None
    data = _table_cells(shape)
    widths = [column.width.inches for column in table.columns]
    fonts = [p.font.size.pt for row in tuple(table.rows)[1:] for cell in tuple(row.cells)[:-1]
             for p in cell.text_frame.paragraphs if p.font.size and p.text]
    if not fonts:
        return None
    old = min(fonts)
    for size in range(maximum, int(old), -1):
        heights = []
        for index, row in enumerate(data):
            sizes = (13,) * len(row) if index == 0 else (size,) * (len(row) - 1) + (11,)
            needed = max(line_count(value, width, pt, True) * line_height(pt) + .20
                         for value, width, pt in zip(row, widths, sizes, strict=True))
            heights.append(max(needed, table.rows[index].height.inches))
        if sum(heights) + shape.top.inches <= BOTTOM:
            break
    else:
        return None
    for i, (row, height) in enumerate(zip(table.rows, heights, strict=True)):
        row.height = Inches(height)
        if i:
            for cell in tuple(row.cells)[:-1]:
                for p in cell.text_frame.paragraphs:
                    p.font.size = Pt(size)
                    p.line_spacing = Pt(line_height(size) * 72)
                    for run in p.runs:
                        if run.font.size:
                            run.font.size = Pt(size)
    return {"from_pt": old, "to_pt": size, "rows": len(data) - 1}


def enlarge_original(slide, canvas_width):
    """Only scale a standalone source artwork, with its full pixels and aspect ratio."""
    pictures = [s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE]
    if len(pictures) != 1 or any(
            s.has_text_frame and s.text and not s.name.startswith("Chrome:") for s in slide.shapes):
        return None
    picture = pictures[0]
    if not picture.name.startswith("Original:") or any(
            abs(crop) > .0001 for crop in (picture.crop_left, picture.crop_right, picture.crop_top, picture.crop_bottom)):
        return None
    available_height = BOTTOM - TOP - .10
    scale = min(WIDTH / picture.width.inches, available_height / picture.height.inches)
    if scale < 1.10 or picture.image.size[0] / (picture.width.inches * scale) < 96:
        return None
    picture.width, picture.height = round(picture.width * scale), round(picture.height * scale)
    picture.left, picture.top = (canvas_width - picture.width) // 2, Inches(TOP)
    return {"scale": round(scale, 3), "original_sha256": _digest(picture.image.blob)}


def _body(slide):
    return " ".join(sh.text for sh in slide.shapes if sh.has_text_frame and
                    sh.name.endswith(("/text/body", "/text/source")))


def _normalized(text):
    return re.sub(r"\s+", " ", text).strip().casefold()


def _certified_prior_links(slide, catalog):
    shapes = {s.shape_id: s for s in slide.shapes}
    names = {s.name: s for s in slide.shapes}
    edges = {edge.edge_id: edge for edge in catalog.relationships}
    eligible = set()
    for option in catalog.options:
        groups = {key: g for g in option.groups for key in g.display_ids}
        links = option.allowed_relationship_ids
        endpoints = {(groups[edges[key].from_display_id].group_id, groups[edges[key].to_display_id].group_id)
                     for key in links}
        for start, end in endpoints:
            if start not in names or end not in names:
                continue
            # The native panels must still enclose every certified clause of their group.
            def owns(group):
                panel = names[group]
                required = next(g.display_ids for g in option.groups if g.group_id == group)
                for key in required:
                    label = names.get(key + "/text/body")
                    if (label is None or label.left < panel.left or label.top < panel.top or
                            label.left + label.width > panel.left + panel.width or
                            label.top + label.height > panel.top + panel.height):
                        return False
                return True

            if owns(start) and owns(end):
                eligible.add((start, end))
    seen = set()
    for line in (s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.LINE):
        start = line._element.xpath(".//a:stCxn")
        end = line._element.xpath(".//a:endCxn")
        arrow = line._element.xpath(".//a:tailEnd[@type='triangle']")
        if len(start) != 1 or len(end) != 1 or len(arrow) != 1 or line._element.xpath(
                ".//a:headEnd[@type!='none']"):
            return False
        endpoints = tuple(shapes.get(int(node.get("id"))) for node in (start[0], end[0]))
        if any(node is None for node in endpoints):
            return False
        pair = tuple(node.name for node in endpoints)
        if pair not in eligible or pair in seen:
            return False
        seen.add(pair)
    return True


def exact_previous_page(slide, catalog):
    """Admit a pinned prior treatment only when its complete text still maps to the source."""
    if (_shape_tree_has_external_parts(slide) or catalog.inputs.source_sha256 not in _notes(slide)
            or not _certified_prior_links(slide, catalog) or
            not any(sh.has_text_frame and "REVIEW REQUIRED" in sh.text for sh in slide.shapes)):
        return False
    body = _normalized(_body(slide))
    exact = _normalized(" ".join(s.original_statement for s in catalog.inputs.statements))
    if body == exact:
        return True
    # This second form is the existing certified display rule for independent atoms.
    projected = _normalized(" ".join(displayed_text(unit.atom) for unit in catalog.display_units))
    if body != projected:
        return False
    missing = {f.kind for source in catalog.inputs.statements for f in source.protected_facets
               if f.kind not in {"source_clause", "technical_row"} and _normalized(f.source_text) not in body}
    if not missing:
        return True
    # Joined condition/response phrases may differ only by the existing terminal delimiter rule,
    # and only when the certified connector encloses the complete independent-response group.
    return (missing <= {"condition", "response"} and
            any(sh.shape_type == MSO_SHAPE_TYPE.LINE for sh in slide.shapes) and
            any(edge.relation.kind == "triggers_response" for edge in catalog.relationships))


def _render(data, directory, settings):
    status, findings, _ = inspect_rendered_deck(data, directory, settings.pptx_render_executable)
    pdf = directory / "training.pdf"
    if status != "passed" or not pdf.is_file():
        return None, [{"code": f.code, "slide": f.slide} for f in findings]
    return pdf.read_bytes(), []


def _coverage_sets(crosswalk):
    pages = defaultdict(set)
    for row in crosswalk:
        if row["verification"] == "held":
            raise ValueError("A requirement had no fully verified baseline placement.")
        for placement in row["visible_placements"]:
            pages[placement["slide"]].add(row["requirement_id"])
    return pages


def _unchanged_components(fidelity, number):
    return not any(c["original_visual_ids"] or any(not e["evidence_id"].startswith("requirement:") for e in c["evidence"])
                   for c in fidelity["components"] if c["slide"] == number)


def _presentation(content):
    return Presentation(BytesIO(content))


def _save(deck):
    output = BytesIO()
    deck.save(output)
    return output.getvalue()


def _critical(catalog, slide):
    by_name = {s.name: s for s in slide.shapes}
    cards = {}
    for option in catalog.options if catalog else ():
        for group in option.groups:
            if group.group_id in by_name:
                cards.update({key: by_name[group.group_id] for key in (*group.display_ids, group.group_id)})
    cards.update({name: value for name, value in by_name.items() if re.fullmatch(r"Section \d+", name)})
    critical = {s.name for s in slide.shapes if s.name.endswith(("/text/body", "/text/source", "/focus", "/text/value"))}
    return cards, critical


def _check_cells(slide, previous, page):
    found = [s for s in slide.shapes if s.has_table]
    expected = [s for s in previous.shapes if s.has_table]
    if len(found) != len(expected):
        return False
    for new, old in zip(found, expected, strict=True):
        if _table_cells(new) != _table_cells(old):
            return False
        y = new.top.pt
        for row in new.table.rows:
            x = new.left.pt
            for cell, width in zip(row.cells, new.table.columns, strict=True):
                text = re.sub(r"\s+", "", page.get_textbox(pymupdf.Rect(x, y, x+width.width.pt, y+row.height.pt)))
                if cell.text and re.sub(r"\s+", "", cell.text) not in text:
                    return False
                x += width.width.pt
            y += row.height.pt
    return True


def refine_verified_deck(files, grounding, workdir: Path, settings, *, previous=None, advisory=None):
    """Refine only complete, partitioned page scopes; validate the assembled native deck and rendered file."""
    content = files["ACTUAL_PPT.pptx"]
    original = _presentation(content)
    prior = _presentation(previous) if previous else None
    if prior and (len(prior.slides) != len(original.slides) or prior.core_properties.subject != "REVIEW REQUIRED"):
        raise ValueError("The comparison deck must use the same verified page inventory and review mark.")
    plan = TeachingUnitPlan.model_validate_json(files["TEACHING_UNIT_PLAN.json"])
    crosswalk = json.loads(files["SOURCE_TO_FINAL_SLIDE_CROSSWALK.json"])
    fidelity = json.loads(files["SAVED_PPTX_OBJECT_VALIDATION.json"])
    if not fidelity["automated_checks_passed"] or not grounding.passed or not grounding.strict_mode:
        raise ValueError("Full-document source and baseline verification are required before refinement.")
    groups = _coverage_sets(crosswalk)
    source_order = {row["requirement_id"]: i for i, row in enumerate(crosswalk)}
    edits, reports, catalogs, backups = {}, {}, {}, {}
    for number, slide in enumerate(original.slides, 1):
        row = {"slide": number, "disposition": "incumbent", "objective": "reference", "candidates": []}
        reports[number] = row
        reqs = tuple(sorted(groups[number], key=source_order.__getitem__))
        if any(sh.has_table or sh.shape_type == MSO_SHAPE_TYPE.PICTURE for sh in slide.shapes):
            # Content and citations stay intact for original reference pages and native tables.
            draft = _presentation(content)
            edit = draft.slides[number - 1]
            tables = [sh for sh in edit.shapes if sh.has_table]
            details = resize_table(tables[0]) if len(tables) == 1 else (
                enlarge_original(edit, draft.slide_width) if not tables else None)
            if details:
                edits[number] = ("table" if tables else "artwork", _save(draft))
                row.update(disposition="larger_editable_table" if tables else "enlarged_original", details=details)
            else:
                row["reason"] = "Intact table or original asset retained at its verified size."
            continue
        if not reqs or not _unchanged_components(fidelity, number):
            row["reason"] = "Supporting context or annexure evidence is outside a replaceable page scope."
            continue
        title = next((s.text for s in slide.shapes if s.name == "Chrome: visual title"), "Verified source instruction")
        try:
            semantic = certify_inputs(plan, grounding, case_id=f"page-{number:03}", title=title, requirement_ids=reqs)
            director, profile, offers = generic_offers(semantic)
        except ValueError as exc:
            row["reason"] = f"Exact baseline retained: {exc}"
            continue
        catalogs[number] = director.evidence
        incumbents = measure_design(profile, slide)
        row.update(objective=profile.objective, incumbent=incumbents, requirements=reqs)
        if prior and slide_signature(prior.slides[number-1]) != slide_signature(slide):
            prior_slide = prior.slides[number-1]
            if exact_previous_page(prior_slide, director.evidence):
                alternative = measure_design(profile, prior_slide)
                if teaching_priority(profile, alternative) >= teaching_priority(profile, incumbents):
                    edits[number] = ("prior", previous)
                    backups[number] = edits[number]
                    incumbents = alternative
                    row.update(disposition="verified_prior", previous=alternative)
        data, metrics = {}, {}
        for offer in offers:
            try:
                one = offer.render()
                if not offer.validate(one)["passed"]:
                    raise ValueError("The native candidate failed its independent source checks.")
            except ValueError as exc:
                row["candidates"].append({"id": offer.key, "layout": offer.name, "rejected": str(exc)})
                continue
            score = measure_design(profile, _presentation(one).slides[0])
            row["candidates"].append({"id": offer.key, "layout": offer.name, "measures": score})
            data[offer.key], metrics[offer.key] = (offer, one), score
        advice = advisory(director) if advisory and rank_valid_offers(profile, incumbents, metrics) else None
        for key in rank_valid_offers(profile, incumbents, metrics, director=director, advice=advice):
            offer, one = data[key]
            candidate_pdf, findings = _render(one, workdir / f"page_{number:03}" / key, settings)
            if candidate_pdf and offer.validate(one, rendered=candidate_pdf)["passed"]:
                edits[number] = ("candidate", one)
                row.update(disposition=offer.name, selected=key, final=metrics[key])
                break
            row["candidates"].append({"id": key, "render_rejected": findings or "local saved-file readback"})
        if row["disposition"] == "incumbent":
            row["reason"] = "No verified candidate exceeded the incumbent on the instructional objective."

    rejected = set()
    attempt = 0
    while True:
        attempt += 1
        deck = _presentation(content)
        expected = {}
        for number, (kind, data) in edits.items():
            if number in rejected:
                continue
            proposal = _presentation(data)
            source = proposal.slides[0 if kind == "candidate" else number-1]
            target = deck.slides[number-1]
            if kind in {"candidate", "prior"}:
                _put_slide(target, source, number)
            else:
                # Only certified native table or identical picture geometry is changed.
                for shape in target.shapes:
                    if (kind == "table" and shape.has_table) or (kind == "artwork" and shape.shape_type == MSO_SHAPE_TYPE.PICTURE):
                        changed = next(s for s in source.shapes if s.name == shape.name)
                        shape._element.getparent().replace(shape._element, deepcopy(changed._element))
            expected[number] = slide_signature(source)
        saved = _save(deck)
        reopened = _presentation(saved)
        if len(reopened.slides) != len(original.slides) or reopened.core_properties.subject != "REVIEW REQUIRED":
            raise ValueError("The saved deck lost its verified page count or review disposition.")
        bad = {n for n, slide in enumerate(reopened.slides, 1)
               if slide_signature(slide) != expected.get(n, slide_signature(original.slides[n-1]))}
        if bad - expected.keys():
            reasons = {}
            for n in sorted(bad - expected.keys()):
                current = slide_signature(reopened.slides[n-1])
                trusted = slide_signature(original.slides[n-1])
                reasons[n] = [name for name, a, b in zip(("shapes", "notes", "visibility", "artwork"),
                                                        current, trusted, strict=True) if a != b]
            raise ValueError(f"The untouched baseline unexpectedly changed in saved PowerPoint: {reasons}")
        final_pdf, failures = _render(saved, workdir / f"assembly_{attempt}", settings)
        if not final_pdf:
            bad.update(f["slide"] for f in failures)
            if not bad or bad - expected.keys():
                raise ValueError(f"The assembled deck failed LibreOffice validation: {failures}")
        else:
            canvas = pymupdf.Rect(0, 0, reopened.slide_width.pt, reopened.slide_height.pt)
            with pymupdf.open(stream=final_pdf) as final, pymupdf.open(stream=files["RENDERED_DECK.pdf"]) as baseline:
                for n, slide in enumerate(reopened.slides, 1):
                    page = final[n-1]
                    if n not in expected:
                        if page.get_pixmap().samples != baseline[n-1].get_pixmap().samples:
                            raise ValueError(f"Untouched baseline slide {n} changed in LibreOffice.")
                    elif edits[n][0] == "table":
                        if not _check_cells(slide, original.slides[n-1], page):
                            bad.add(n)
                    elif edits[n][0] != "artwork":
                        cards, critical = _critical(catalogs.get(n), slide)
                        _, _, findings = measure_slide(slide, n, canvas, cards, critical, page)
                        if any(f.severity in {"HIGH", "BLOCKER"} for f in findings):
                            bad.add(n)
                        if edits[n][0] == "candidate" and any(s.has_table for s in slide.shapes):
                            proven = _presentation(edits[n][1]).slides[0]
                            if not _check_cells(slide, proven, page):
                                bad.add(n)
        if not bad:
            break
        for number in bad:
            if number in backups and edits[number] != backups[number]:
                edits[number] = backups[number]
                reports[number].update(disposition="verified_prior", reason="Final readback held the new alternative.")
            else:
                rejected.add(number)
                reports[number].update(disposition="incumbent", reason="Final saved-file or LibreOffice verification held the alternative.")
    for n, synopsis in reports.items():
        if synopsis.get("incumbent", {}).get("concurrent_direction_risk") and synopsis["disposition"] == "incumbent":
            raise ValueError(f"No verified alternative removed an ambiguous concurrent-instruction arrow on slide {n}.")
    final_crosswalk = []
    for row in crosswalk:
        places = row["visible_placements"]
        keep = [p for p in places if p["slide"] not in expected or edits[p["slide"]][0] in {"artwork", "table"}]
        additions = [{"slide": n, "role": next(p["role"] for p in places if p["slide"] == n),
                      "form": reports[n]["disposition"], "protected_facet_ids": [f["facet_id"] for f in row["protected_facets"]],
                      "verification": "same complete source page scope; certified visible native text"}
                     for n in sorted({p["slide"] for p in places} & (expected.keys() - rejected))
                     if edits[n][0] in {"candidate", "prior"}]
        present = {value for p in [*keep, *additions] for value in p["protected_facet_ids"]}
        if row["verification"] == "verified" and {f["facet_id"] for f in row["protected_facets"]} - present:
            raise ValueError("The final deck lost a protected witness after page selection.")
        final_crosswalk.append({**row, "visible_placements": [*keep, *additions]})
    return RefinementResult(saved, final_pdf, tuple(reports.values()), tuple(final_crosswalk))
