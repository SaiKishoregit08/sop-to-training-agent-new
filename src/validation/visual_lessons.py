"""Independent readback of the source, objects and topology of visual lessons."""

from collections import Counter
from hashlib import sha256
from io import BytesIO

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.first_stage.source_obligations import normalized_text
from src.ppt_builder.instructional_designer import source_categories
from src.ppt_builder.semantic_decomposition import certify_inputs
from src.ppt_builder.training_redesign import REVIEW, _sources
from src.ppt_builder.visual_design_director import build_director_catalog, check_candidate
from src.ppt_builder.visual_lessons import CHECKLIST, PROCESS, QUALIFIED, _ordered, qualified_pair
from src.validation.traceability_gate import enforce_no_question_rule
from src.validation.training_redesign import _native_rows, _print_key, _source_row, _strip_details


def _verify_condition(cells, certified, requirement):
    director = build_director_catalog(certified)
    offer = next(candidate for candidate in director.candidates if candidate.treatment == "response_flow")
    check_candidate(director, offer)
    atoms = [entry.atom for entry in director.evidence.display_units]
    trigger = next(i for i, atom in enumerate(atoms) if atom.kind == "condition")
    if (not offer.edge_ids or len(atoms) <= trigger + 1 or
            not all(atom.kind == "response" for atom in atoms[trigger + 1:]) or
            normalized_text(cells[0]) != normalized_text(" ".join(atom.text for atom in atoms[:trigger + 1])) or
            normalized_text(_strip_details(cells[-1], requirement)) != normalized_text(
                " ".join(atom.text for atom in atoms[trigger + 1:]))):
        raise ValueError("The saved trigger or response differs from its evidence.")


def _verify_shape_print(shape, spans):
    frame = pymupdf.Rect(shape.left.pt - .13, shape.top.pt - .13,
                         shape.left.pt + shape.width.pt + .13, shape.top.pt + shape.height.pt + .13)
    actual = [span for span in spans if pymupdf.Rect(span["bbox"]) in frame]
    text = _print_key("".join(span["text"] for span in actual))
    if shape.has_table:
        paragraphs = [p.text for cell in shape.table.iter_cells() for p in cell.text_frame.paragraphs]
    else:
        paragraphs = [p.text for p in shape.text_frame.paragraphs]
    if any(token not in text for paragraph in paragraphs if (token := _print_key(paragraph))):
        raise ValueError(f"Rendered text extends outside or is missing from {shape.name}.")


def _verify_edges(slide, design, named, requirements, headings):
    rows = design.page.rows
    permit = []
    if design.pattern == "action_flow":
        row = rows[0]
        n = len(row.cells[1].splitlines())
        permit = [("certified_action_order", f"{row.key}/action panel/{i-1}", f"{row.key}/action panel/{i}")
                  for i in range(1, n)]
    elif design.pattern in PROCESS:
        if not _ordered(rows, design.page, requirements, headings):
            raise ValueError("The rendered process has no certified consecutive step numbers.")
        permit = [("source_numbered_order", f"{a.key}/panel", f"{b.key}/panel") for a, b in zip(rows, rows[1:])]
    elif design.pattern in {"response_branch", "response_stack"}:
        if len(rows) != 1 or not rows[0].connector:
            raise ValueError("The response diagram has no certified source trigger.")
        key = rows[0].key
        permit = [("certified_trigger_response", f"{key}/trigger", f"{key}/response")]
    elif design.pattern in QUALIFIED and not qualified_pair(rows, requirements, headings):
        raise ValueError("The depiction cannot establish the exception's governing rule.")
    wires = {shape.name: shape for shape in slide.shapes if shape.shape_type == MSO_SHAPE_TYPE.LINE}
    expected = {f"Relationship {kind} {frm} => {to}" for kind, frm, to in permit}
    if set(wires) != expected:
        raise ValueError("The diagram lost a required connector or invents an uncertified link.")
    horizontal = design.pattern in {"numbered_flow", "action_flow", "response_branch"}
    for kind, frm, to in permit:
        connector = wires[f"Relationship {kind} {frm} => {to}"]
        start = connector._element.xpath(".//a:stCxn")
        end = connector._element.xpath(".//a:endCxn")
        tip = connector._element.xpath(".//a:tailEnd")
        actual = ([(node.get("id"), node.get("idx")) for node in start],
                  [(node.get("id"), node.get("idx")) for node in end])
        if (actual != ([(str(named[frm].shape_id), "3" if horizontal else "2")],
                       [(str(named[to].shape_id), "1" if horizontal else "0")])
                or len(tip) != 1 or tip[0].get("type") != "triangle"):
            raise ValueError("A native arrow has an altered direction or endpoint.")
    return len(permit)


def _verify_action_flow(row, certified):
    director = build_director_catalog(certified)
    option = next(candidate for candidate in director.candidates if candidate.treatment == "walkthrough")
    check_candidate(director, option)
    units = director.evidence.display_units
    links = {(edge.from_display_id, edge.to_display_id): edge.relation.kind for edge in director.evidence.relationships}
    if (len(units) != len(row.cells[1].splitlines())
            or any(links.get((first.display_id, second.display_id)) not in {"mandated_sequence", "source_listed_order"}
                   for first, second in zip(units, units[1:]))):
        raise ValueError("Not every displayed action connection is supported by a certified relation.")


def preflight(entries, groundings):
    """Prove each operational text treatment against the source before drawing."""
    for context, design in entries:
        package, base, requirements, _, _ = context
        page = design.page
        for row in (*page.rows, page.context) if page.context else page.rows:
            for key in row.source_ids:
                req = requirements[key]
                certified = certify_inputs(base.certificate, groundings[package.document_metadata.sop_id],
                                           case_id=key, title=req.group_label, requirement_ids=(key,))
                context_row = row is page.context
                cells = (row.cells[-1],) if context_row else row.cells
                _source_row(cells, req, certified.statements[0], page.headers, context_row,
                            base.headings.get(key, {}), certified)
                if row.connector:
                    _verify_condition(cells, certified, req)
                if design.pattern == "action_flow":
                    _verify_action_flow(row, certified)


def audit_lessons(content, entries, groundings, pdf_path, *, complete):
    ppt = Presentation(BytesIO(content))
    findings, crosswalk, slide_audits = [], [], []
    placements, annexures, artworks = set(), set(), set()
    expected_requirements, expected_annexures, expected_originals = set(), set(), set()
    if len(ppt.slides) != len(entries) or ppt.core_properties.subject != REVIEW:
        raise ValueError("Saved deck length or review identity differs.")
    with pymupdf.open(pdf_path) as pdf:
        if len(pdf) != len(entries):
            raise ValueError("Rendered slide count differs.")
        for i, ((context, design), saved, printed) in enumerate(zip(entries, ppt.slides, pdf, strict=True), 1):
            package, base, requirements, criteria, artwork = context
            sop = package.document_metadata.sop_id
            page = design.page
            grounding = groundings[sop]
            expected_requirements.update((sop, key) for key, req in requirements.items() if req.eligibility.include_in_ppt)
            expected_annexures.update((sop, key) for key in criteria)
            expected_originals.update((sop, key) for key in base.artwork_index)
            named = {shape.name: shape for shape in saved.shapes}
            try:
                citation = _sources(page, requirements, base.artwork_index, criteria)
                visible = printed.get_text()
                for name, value in (("Training title", page.title), ("Learning objective", page.objective),
                                    ("Visible citation", citation), ("Review status", f"{REVIEW}  /  {i:02}")):
                    if named[name].text != value:
                        raise ValueError(f"{name} changed in editable and rendered content.")
                enforce_no_question_rule(visible)
                spans = [s for b in printed.get_text("dict")["blocks"] for line in b.get("lines", ())
                         for s in line["spans"] if s["text"].strip()]
                shapes = [s for s in saved.shapes if s.has_table or s.has_text_frame and s.text.strip()]
                for a, shape in enumerate(shapes):
                    _verify_shape_print(shape, spans)
                    if (shape.left < 0 or shape.top < 0 or shape.left + shape.width > ppt.slide_width
                            or shape.top + shape.height > ppt.slide_height):
                        raise ValueError(f"{shape.name} exceeds the slide boundary.")
                    for other in shapes[a + 1:]:
                        dx = min(shape.left + shape.width, other.left + other.width) - max(shape.left, other.left)
                        dy = min(shape.top + shape.height, other.top + other.height) - max(shape.top, other.top)
                        if dx > 25000 and dy > 25000:
                            raise ValueError(f"Text frames intersect: {shape.name} and {other.name}.")
                if design.pattern in CHECKLIST:
                    if any(named[f"{row.key}/check"].shape_type != MSO_SHAPE_TYPE.AUTO_SHAPE for row in page.rows):
                        raise ValueError("A documented checklist marker is missing.")
                link_count = _verify_edges(saved, design, named, requirements, base.headings)
                if page.asset_id:
                    photo = named[f"Original artwork {page.asset_id}"]
                    asset = base.artwork_index[page.asset_id]
                    if (sha256(photo.image.blob).hexdigest() != asset["sha256"]
                            or not printed.get_image_info()
                            or abs(photo.width / photo.height / (asset["width"] / asset["height"]) - 1) > .005):
                        raise ValueError("The original source image changed, was distorted or was not rendered.")
                    artworks.add((sop, page.asset_id))
                for key, item in base.artwork_index.items():
                    if item["placement"] == "evidence_reference" and sha256(artwork[key]).hexdigest() == item["sha256"]:
                        artworks.add((sop, key))
                if design.pattern == "exact_lookup":
                    native = _native_rows(saved, page)
                elif page.asset_id:
                    native = ()
                elif design.pattern in {"action_flow", "response_branch", "response_stack"}:
                    row = page.rows[0]
                    key = "action" if design.pattern == "action_flow" else "response"
                    cue = named[f"{row.key}/cell/0"]
                    parts = [named[f"{row.key}/{key}/{j}"] for j in range(len(row.cells[1].splitlines()))]
                    native = ((row, (cue.text, "\n".join(part.text for part in parts)),
                               [cue.shape_id, *(part.shape_id for part in parts)]),)
                else:
                    native = [(row, tuple(named[f"{row.key}/cell/{j}"].text for j in range(len(row.cells))),
                               [named[f"{row.key}/cell/{j}"].shape_id for j in range(len(row.cells))])
                              for row in page.rows]
                for row, cells, ids in native:
                    context_row = page.context is row
                    if design.pattern == "exception_gate" and row is page.rows[-1]:
                        qualifier = named[f"{row.key}/qualification"]
                        if not qualifier.text.casefold().startswith("provided "):
                            raise ValueError("The additional qualification lost its source condition.")
                        cells = (cells[0], f"{cells[1]} {qualifier.text}")
                        ids = [*ids, qualifier.shape_id]
                    if cells != ((row.cells[-1],) if context_row else row.cells):
                        raise ValueError(f"Visible teaching row {row.key} changed after planning.")
                    if row.key in criteria:
                        form = criteria[row.key]
                        if cells != (form.activity, form.criterion):
                            raise ValueError("A certified form label or criterion was changed.")
                        annexures.add((sop, row.key))
                    for key in row.source_ids:
                        req = requirements[key]
                        certified = certify_inputs(base.certificate, grounding, case_id=key, title=req.group_label,
                                                   requirement_ids=(key,))
                        source = certified.statements[0]
                        facets = _source_row(cells, req, source, page.headers, context_row,
                                             base.headings.get(key, {}), certified)
                        if row.connector:
                            _verify_condition(cells, certified, req)
                        if design.pattern == "action_flow":
                            _verify_action_flow(row, certified)
                        if design.pattern in {"scope_and_limit", "limit_then_action"}:
                            director = build_director_catalog(certified)
                            offer = next(c for c in director.candidates if c.treatment == "scoped_value")
                            check_candidate(director, offer)
                            values = {a.source_text for a in director.evidence.attributes
                                      if a.kind == "complete_parameter" and a.attribute_id in offer.emphasis_ids}
                            hero = named[f"{row.key}/threshold"]
                            if hero.text not in values or hero.text not in cells[-1] or hero.text_frame.paragraphs[0].font.size.pt < 26:
                                raise ValueError("The quantitative limit and its full applicability are separated.")
                            ids = [*ids, hero.shape_id]
                        if complete and (sop, key) in placements:
                            raise ValueError(f"Duplicate requirement {key}.")
                        placements.add((sop, key))
                        crosswalk.append({"sop_id": sop, "requirement_id": key, "source": req.source.model_dump(mode="json"),
                                          "slide": i, "learner_text": cells, "native_shape_ids": ids,
                                          "protected_facets": facets, "pattern": design.pattern,
                                          "category": source_categories(package)[key], "source_certificate": source.certificate})
                slide_audits.append({"slide": i, "sop_id": sop, "title": page.title, "objective": page.objective,
                                     "kind": page.kind, "pattern": design.pattern,
                                     "eligible_patterns": design.alternatives, "certified_links": link_count,
                                     "reference_artwork_sha256": base.artwork_index[page.asset_id]["sha256"] if page.asset_id else None})
            except (KeyError, ValueError, StopIteration) as exc:
                findings.append({"slide": i, "issue": str(exc)})
    if complete:
        for label, needed, present in (("requirement", expected_requirements, placements),
                                       ("form criterion", expected_annexures, annexures),
                                       ("original source asset", expected_originals, artworks)):
            findings.extend({"issue": f"Missing {label}: {value}."} for value in sorted(needed - present))
        procedure = [item for item in slide_audits if item["kind"] == "procedure"]
        if procedure and sum(item["pattern"] in PROCESS | {"response_branch", "response_stack"} for item in procedure) * 2 <= len(procedure):
            findings.append({"issue": "Most procedure slides do not have a certified process or response diagram."})
    return {"status": "FAILED" if findings else REVIEW, "findings": findings,
            "slides": slide_audits, "crosswalk": crosswalk, "form_criteria": len(annexures),
            "verified_original_assets": len(artworks), "patterns": dict(Counter(row["pattern"] for row in slide_audits))}
