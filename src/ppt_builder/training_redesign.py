"""Opt-in topic planning and editable rendering for source-certified training."""

from dataclasses import dataclass, replace
from hashlib import sha256
from io import BytesIO
from math import sqrt
import re

from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches

from src.core.requirement_text import has_instruction
from src.first_stage.source_obligations import normalized_text
from src.ppt_builder import styles
from src.ppt_builder.composition import compose_lessons, table_fields
from src.ppt_builder.full_visual_training import complete_activity_scope
from src.ppt_builder.instructional_designer import source_categories
from src.ppt_builder.layouts import Layout, Row, line_count, line_height
from src.ppt_builder.rendering import _rectangle, _render_table, _text
from src.ppt_builder.semantic_decomposition import certify_inputs
from src.ppt_builder.teaching_units import TeachingUnitPlan, prepare_teaching_units, validate_teaching_units
from src.ppt_builder.visual_design_director import build_director_catalog, check_candidate
from src.ppt_builder.visual_rendering import _compact_citation, _description
from src.prompt_engine.eligibility import evaluate_eligibility
from src.validation.traceability_gate import enforce_no_question_rule

REVIEW = "REVIEW REQUIRED"
TOP = 1.68
BOTTOM = 6.82
WIDTH = styles.SLIDE_WIDTH - 2 * styles.LEFT
BODY_FONT = 18
TABLE_FONT = 17
MIN_BODY_FONT = 17
MAX_ROWS = 5
MAX_WORDS = 142


@dataclass(frozen=True)
class TrainingRow:
    key: str
    cells: tuple[str, ...]
    source_ids: tuple[str, ...]
    presentations: tuple[str, ...] = ()
    highlights: tuple[str, ...] = ()
    connector: bool = False
    trigger_prefix: str = ""
    scoped_value: str = ""


@dataclass(frozen=True)
class LessonPage:
    title: str
    objective: str
    kind: str
    headers: tuple[str, ...]
    widths: tuple[float, ...]
    rows: tuple[TrainingRow, ...]
    font: int = BODY_FONT
    context: TrainingRow | None = None
    asset_id: str | None = None


@dataclass(frozen=True)
class RedesignPlan:
    certificate: TeachingUnitPlan
    pages: tuple[LessonPage, ...]
    artwork_index: dict
    headings: dict


_OBJECTIVES = {
    "scope": "Identify where this procedure applies and where it stops.",
    "roles": "Identify who carries out, verifies and approves the responsibilities listed here.",
    "equipment": "Select the permitted equipment and materials and apply their controls.",
    "equipment_table": "Match the equipment or material to its approved specification and control.",
    "safety": "Apply the listed precautions and check the conditions before starting work.",
    "readiness": "Verify readiness and act on the restrictions before proceeding.",
    "procedure": "Follow the source steps and keep each instruction with its governing condition.",
    "decision": "Recognize the specified conditions and carry out their required responses.",
    "parameters": "Apply the acceptance limits to the stated conditions.",
    "parameter_table": "Match each limit to its scope, method or required response.",
    "control": "Distinguish the rule, its stated exceptions and any required response.",
    "records": "Complete and verify the controlled records within the stated time requirements.",
    "references": "Locate source definitions and references used in this procedure.",
    "forms": "Locate the original form and identify its source reference.",
    "artwork": "Locate the original source visual for the cited activity.",
}

_PLAIN = (
    (r"\bin order to\b", "to"), (r"\bby means of\b", "using"),
    (r"\bwith the use of\b", "using"), (r"\bwith the aid of\b", "using"),
    (r"\bfor the purpose of\b", "for"),
    (r"\bin accordance with\b(?=\s+(?:the|applicable)\b)", "per"),
)


def short_text(text, protected=()):
    """Use a finite connective vocabulary available to the independent verifier."""
    choices = text
    for pattern, substitute in _PLAIN:
        choices = re.sub(pattern, substitute, choices, flags=re.I)
    if any(witness in text and witness not in choices for witness in protected):
        return text
    return choices


def source_action_lines(atoms, protected):
    """Format a certified list of affirmative actions without dangling conjunctions."""
    pieces = tuple(atom.text.strip() for atom in atoms)
    if (len(pieces) < 2 or any(atom.kind not in {"action", "record"} for atom in atoms)
            or any(re.search(r"\bthen$", part, re.I) for part in pieces)):
        return ()
    lines = []
    for i, part in enumerate(pieces):
        if i < len(pieces) - 1:
            part = re.sub(r"(?:[,;]\s*(?:and)?|\s+and)$", "", part, flags=re.I).rstrip()
        part = short_text(part, protected)
        if not part:
            return ()
        part = part[0].upper() + part[1:]
        lines.append(part if part.endswith((".", "!", "?")) else part + ".")
    return tuple(lines)


def _section(text):
    return re.sub(r"^(?:Section\s+)?\d+(?:\.\d+)*\s*", "", text, flags=re.I).strip()


def _cue(req, source, headings):
    if req.req_id in headings:
        return headings[req.req_id]["cue"]
    label = req.group_label
    if len(label) <= 68 and any(normalized_text(label) in normalized_text(span)
                                 for span in source.source_spans):
        return label
    return ""


def _candidate(catalog, treatments):
    if catalog is None:
        return "exact_source_fallback"
    for treatment in treatments:
        offer = next((item for item in catalog.candidates if item.treatment == treatment), None)
        if offer is not None:
            check_candidate(catalog, offer)
            return offer.treatment
    return "exact_source"


def _source_rows(instruction, certificate, grounding, kind, headings):
    req = instruction.primary
    ids = tuple(item.req_id for item in (req, *instruction.aliases))
    certified = certify_inputs(certificate, grounding, case_id=req.req_id, title=req.group_label, requirement_ids=ids)
    source, *aliases = certified.statements
    if any(item.original_statement != source.original_statement for item in aliases):
        raise ValueError("A shared training row has nonidentical source statements.")
    try:
        director = build_director_catalog(certified)
    except ValueError:
        # The strict claim is still valid. Preserve its exact source wording
        # when the director cannot certify a distinct visual representation.
        director = None
    protections = (*req.verbatim_limits, *req.exceptions, *(
        facet.source_text for facet in source.protected_facets if facet.kind in
        {"quantity", "prohibition", "prerequisite", "criterion", "role", "exception"}))
    details = tuple(dict.fromkeys(value for value in (*req.verbatim_limits, *req.exceptions)
                                  if has_instruction(value) and value not in req.statement))
    fields = table_fields(req)
    cue = _cue(req, source, headings)
    emphasis = tuple(dict.fromkeys(x for x in req.verbatim_limits if 2 <= len(x) <= 48))
    treatment = "exact_source"
    connector = False
    prefix = value = ""
    if fields:
        headers, values = zip(*fields)
        cells = tuple(values)
        if details:
            cells = (*cells[:-1], "\n".join((cells[-1], *details)))
        treatment = _candidate(director, ("technical_table", "scoped_value", "statement_bands"))
    else:
        headers = ("Source cue", "Instruction")
        text = short_text(req.statement, protections) if director else req.statement
        atoms = tuple(unit.atom for unit in director.evidence.display_units
                      if unit.atom.requirement_id == req.req_id) if director else ()
        condition = next((i for i, atom in enumerate(atoms) if atom.kind == "condition"), None)
        if (kind in {"control", "decision"} and condition is not None and condition + 1 < len(atoms)
                and all(atom.kind in {"action", "record"} for atom in atoms[:condition])
                and all(atom.kind == "response" for atom in atoms[condition + 1:])):
            # A branch is offered only for the complete certified trigger and response group.
            treatment = _candidate(director, ("response_flow", "response_bands"))
            if treatment in {"response_flow", "response_bands"}:
                headers = ("Condition", "Required response")
                prefix = " ".join(atom.text.strip() for atom in atoms[:condition])
                cells = ("\n".join(part for part in (prefix, atoms[condition].text.strip()) if part),
                         "\n".join(atom.text.strip() for atom in atoms[condition + 1:]))
                connector = treatment == "response_flow"
        if headers == ("Source cue", "Instruction"):
            if kind in {"procedure", "readiness"}:
                treatment = _candidate(director, ("walkthrough", "checklist", "statement_bands"))
                if alternatives := source_action_lines(atoms, protections):
                    text = "\n".join(alternatives)
            if kind == "roles":
                treatment = _candidate(director, ("responsibility", "statement_bands"))
            if kind == "safety" and emphasis:
                treatment = _candidate(director, ("scoped_value", "exception_bands"))
                if treatment == "scoped_value":
                    offer = next(candidate for candidate in director.candidates if candidate.treatment == treatment)
                    value = next((attribute.source_text for attribute in director.evidence.attributes
                                  if attribute.attribute_id in offer.emphasis_ids and attribute.kind == "complete_parameter"), "")
            cells = (cue, text)
        if details:
            cells = (*cells[:-1], "\n".join((cells[-1], *details)))
        if kind in {"control", "decision"}:
            headers = ("Rule or condition", "Instruction or required response")
            if atoms and atoms[0].kind == "exception":
                emphasis = (*emphasis, *(match.group() for match in re.finditer(
                    r"\b(?:ONLY|provided each[^.!?]+)", req.statement)))
    return tuple(headers), TrainingRow(req.req_id, cells, ids, (treatment,), emphasis, connector, prefix, value)


def _layout(page):
    return Layout(page.kind, page.widths, page.headers, kind="roles", font_size=page.font)


def _header_height(page):
    return max(.44, max(line_count(header, width, 13, True)
                        for width, header in zip(page.widths, page.headers, strict=True)) * line_height(13) + .17)


def _native_row(row, page):
    return Row(row.cells, audit=row.key, font_size=page.font, highlights=row.highlights)


def _context_height(row):
    return _text_height(row.cells[-1], WIDTH, MIN_BODY_FONT) + .10 if row else 0


def _text_height(text, width, font, bold=False):
    return line_count(text, width, font, bold) * line_height(font) + .15


def _row_height(row, page):
    if page.kind in {"equipment_table", "parameter_table", "roles", "references", "form_checks"}:
        return .18 + max(line_count(cell, width, page.font, bold=index == 0) * line_height(page.font)
                         for index, (cell, width) in enumerate(zip(row.cells, page.widths, strict=True)))
    left, right = _row_widths(row, page)
    cue_height = _text_height(row.cells[0], left - _cue_inset(row, page), page.font, True)
    if row.scoped_value:
        cue_height += _text_height(row.scoped_value, left, 22, True)
    return max(cue_height, _text_height(row.cells[1], right, page.font) + _prefix_height(row, page, left)) + .04


def _row_widths(row, page):
    if row.connector and page.kind == "procedure":
        return (4.10, WIDTH - 4.10)
    return page.widths


def _cue_inset(row, page):
    return (.27 if page.kind == "readiness" else 0.) + (.20 if row.connector else .03)


def _prefix_height(row, page, left):
    if not row.trigger_prefix:
        return 0.
    return line_count(row.trigger_prefix, left - _cue_inset(row, page), page.font, True) * line_height(page.font)


def _height(page):
    head = _header_height(page) if page.kind in {
        "equipment_table", "parameter_table", "roles", "references", "form_checks"
    } else .28
    return head + _context_height(page.context) + sum(_row_height(row, page) for row in page.rows)


def _split(topic):
    """Find the minimum ordered partition subject to readable row and density limits."""
    count = len(topic.rows)
    best = {count: (0, 0., ())}
    row_limit = 10 if topic.kind == "form_checks" else 7 if topic.kind == "references" else MAX_ROWS
    word_limit = 170 if topic.kind == "references" else MAX_WORDS
    for start in range(count - 1, -1, -1):
        options = []
        for stop in range(start + 1, min(count, start + row_limit - int(start == 0 and topic.context is not None)) + 1):
            candidate = replace(topic, rows=topic.rows[start:stop], context=topic.context if start == 0 else None)
            words = sum(len(cell.split()) for row in candidate.rows for cell in row.cells)
            if candidate.context:
                words += len(candidate.context.cells[-1].split())
            height = _height(candidate)
            if stop in best and height <= BOTTOM - TOP and words <= word_limit:
                pages, penalty, tail = best[stop]
                options.append((pages + 1, penalty + (BOTTOM - TOP - height) ** 2, (candidate, *tail)))
        if options:
            best[start] = min(options, key=lambda item: (item[0], item[1]))
    if 0 not in best:
        raise ValueError(f"No readable partition for {topic.title}. Preserve the scope for review.")
    pages = best[0][2]
    fitted = []
    for page in pages:
        if not page.kind.endswith("_table") and _height(page) < (BOTTOM - TOP) * .55:
            for size in (22, 20):
                expanded = replace(page, font=size)
                if _height(expanded) <= BOTTOM - TOP:
                    page = expanded
                    break
        fitted.append(page)
    pages = tuple(fitted)
    if len(pages) == 1:
        return pages
    return tuple(replace(page, title=f"{page.title} ({i}/{len(pages)})") for i, page in enumerate(pages, 1))


def _widths(kind, headers, rows):
    if kind in {"equipment_table", "parameter_table"}:
        weights = tuple(sqrt(max(20, min(155, max(len(row.cells[i]) for row in rows))))
                        for i in range(len(headers)))
        return tuple(WIDTH * w / sum(weights) for w in weights)
    if kind == "form_checks":
        return (5.50, WIDTH - 5.50)
    if kind in {"control", "decision"}:
        return (4.38, WIDTH - 4.38)
    return (2.55, WIDTH - 2.55)


def _topic(kind, title, headers, rows, context=None):
    font = TABLE_FONT if kind in {"equipment_table", "parameter_table", "form_checks", "references"} else BODY_FONT
    obj = _OBJECTIVES[kind] if kind != "form_checks" else "Use the applicable checklist rows and their original acceptance criteria."
    return LessonPage(title, obj, kind, headers, _widths(kind, headers, rows), tuple(rows), font, context)


def plan_redesign(package, grounding, settings, inventory, criteria, headings=None):
    """Group certified instructions by related lesson, then choose presentation and pagination."""
    eligibility = evaluate_eligibility(package, settings)
    essential = frozenset(key for key, category in source_categories(package).items() if category == "A")
    source_lessons = compose_lessons(eligibility, criteria, essential_ids=essential)
    headings = headings or {}
    certificate = prepare_teaching_units(
        package, grounding, settings, scope=complete_activity_scope(package, settings, criteria),
        annexure_criteria=criteria,
    )
    validate_teaching_units(certificate, certificate)
    if certificate.watermark or certificate.outside_scope_requirement_ids:
        raise ValueError("The redesign requires a complete approved source.")
    pages, reference_rows = [], []
    table_sections = {entry.primary.source.section for lesson in source_lessons if lesson.kind.endswith("_table")
                      for entry in lesson.entries}
    context = {}
    topics = []
    for lesson in source_lessons:
        for entry in lesson.entries:
            headers, row = _source_rows(entry, certificate, grounding, lesson.kind, headings)
            section = entry.primary.source.section
            if lesson.kind in {"definitions", "references"}:
                reference_rows.append(row)
                continue
            if lesson.kind in {"equipment", "parameters"} and section in table_sections and section not in context:
                context[section] = row
                continue
            topic_kind = "control" if lesson.kind in {"decision", "control"} else lesson.kind
            key_section = section if topic_kind in {"procedure", "readiness", "equipment_table", "parameter_table"} else ""
            if lesson.kind == "decision" and topics and topics[-1][0][0] == "procedure":
                # Preserve the verified ordering returned by compose_lessons.
                # A checkpoint can share the preceding procedure's learning scope.
                topics[-1][-1].append(row)
                continue
            key = (topic_kind, key_section, headers)
            if not topics or topics[-1][0] != key:
                topics.append((key, lesson.title, []))
            topics[-1][-1].append(row)
    for (kind, section, headers), title, rows in topics:
        title = _section(section) or title
        if kind == "scope":
            title = package.document_metadata.title
        if kind == "roles":
            headers = ("Role", "Responsibilities")
        ready = _topic(kind, title, headers, rows, context.pop(section, None))
        pages.extend(_split(ready))
    if context:
        raise ValueError("A governing rule was left without its table context.")
    if reference_rows:
        pages.extend(_split(_topic("references", "Definitions and controlled references",
                                  ("Term or source", "Reference text"), reference_rows)))
    if not pages:
        raise ValueError("Empty training plan.")
    if (inventory.sop_id, inventory.source_sha256) != (certificate.sop_id, certificate.source_sha256):
        raise ValueError("Artwork inventory is bound to a different source.")
    index = {}
    annexures = {item.annexure_id: item for item in package.annexures}
    for asset in inventory.assets:
        if asset.needs_review or asset.issue or not asset.sha256:
            if asset.mandatory:
                raise ValueError(f"Mandatory source artwork {asset.asset_id} needs review.")
            continue
        kind = "forms" if asset.annexure_ids else "artwork"
        placement = "evidence_reference" if asset.kind == "table" and not asset.annexure_ids else "in_deck"
        index[asset.asset_id] = {"sha256": asset.sha256, "section": asset.section, "page": asset.page,
                                 "width": asset.width, "height": asset.height,
                                 "kind": asset.kind, "placement": placement, "caption": asset.caption,
                                 "annexures": list(asset.annexure_ids)}
        if placement == "in_deck":
            form = next((annexures[key] for key in asset.annexure_ids if key in annexures), None)
            title = (f"Original form · {form.annexure_id}" if form else f"Original source visual · p. {asset.page}")
            pages.append(LessonPage(title, _OBJECTIVES[kind], kind, (), (), (), asset_id=asset.asset_id))
    for form_id in annexures:
        if not any(form_id in entry["annexures"] and entry["placement"] == "in_deck" for entry in index.values()):
            raise ValueError(f"Original annexure {form_id} could not be placed.")
    for form_id in dict.fromkeys(c.annexure_id for c in criteria):
        rows = tuple(TrainingRow(f"{c.annexure_id}:{c.page}:{c.table_id}:{c.row}",
                                 (c.activity, c.criterion), (), ("original_checklist",))
                     for c in criteria if c.annexure_id == form_id)
        lesson = _topic("form_checks", f"Apply checklist criteria · {form_id}",
                        ("Inspection activity", "Original acceptance criterion"), rows)
        pages.extend(_split(lesson))
    return RedesignPlan(certificate, tuple(pages), index, headings)


def _sources(page, requirements, index, criteria):
    if page.asset_id:
        art = index[page.asset_id]
        return f"Source: {_compact_citation(art['section'], art['page'], None)}"
    rows = (*page.rows, page.context) if page.context else page.rows
    cites = []
    for row in rows:
        for key in row.source_ids:
            c = requirements[key].source
            cites.append(_compact_citation(c.section, c.page, c.page_end))
        if row.key in criteria:
            item = criteria[row.key]
            cites.append(f"{item.annexure_id} p.{item.page} row {item.row}")
    unique = tuple(dict.fromkeys(cites))
    if len(" · ".join(unique)) > 108 and page.kind == "form_checks":
        # The slide title carries the same form ID and each native row keeps its page/row in evidence.
        covered = tuple(dict.fromkeys(f"{criteria[r.key].annexure_id} p.{criteria[r.key].page}" for r in page.rows))
        unique = (*covered, "row citations in evidence")
    if len(" · ".join(unique)) > 108:
        unique = (*unique[:4], "row citations in evidence")
    return "Source: " + " · ".join(unique)


def _draw_chrome(slide, package, page, number, cites):
    left = styles.LEFT
    meta = package.document_metadata
    identity = f"{meta.sop_id}  /  REV {meta.version}  /  {page.kind.replace('_', ' ').upper()}"
    if page.kind == "scope" and meta.effective_date:
        identity += f"  /  EFFECTIVE {meta.effective_date}"
    _text(slide, "Deck identity", left, .18, WIDTH, .30, identity,
          size=11, color=styles.TEAL, bold=True)
    title_size = next((size for size in (29, 26, 24, 21)
                       if line_count(page.title, WIDTH - .32, size, True) == 1), 20)
    title_y, title_height = (.36, .78) if title_size == 20 else (.50, .65)
    if line_count(page.title, WIDTH, title_size, True) > 2:
        raise ValueError(f"The title needs an editorial source-backed cue: {page.title}")
    _text(slide, "Training title", left, title_y, WIDTH, title_height, page.title,
          size=title_size, color=styles.NAVY, bold=True)
    _text(slide, "Learning objective", left, 1.16, WIDTH, .40, page.objective, size=15, color=styles.INK)
    _rectangle(slide, "Header line", left, 1.60, WIDTH, .022, styles.RULE)
    _text(slide, "Visible citation", left, 6.96, 9.25, .35, cites, size=11, color=styles.MUTED)
    _text(slide, "Review status", 10.05, 6.96, 2.70, .35, f"{REVIEW}  /  {number:02}",
          size=11, color=styles.RED, bold=True)


def _draw_rows(slide, page):
    y = TOP
    if page.context:
        h = _context_height(page.context)
        _text(slide, f"Source row {page.context.key} / 2", styles.LEFT, y, WIDTH, h, page.context.cells[-1],
              size=MIN_BODY_FONT, color=styles.INK)
        y += h
    if page.kind in {"equipment_table", "parameter_table", "roles", "references", "form_checks"}:
        rendered = _render_table(slide, [_native_row(row, page) for row in page.rows], _layout(page),
                                 top=y, header_height=_header_height(page))
        if page.kind != "roles":
            rendered.shape.name = "Teaching table"
        for number, row in enumerate(page.rows, 1):
            rendered.shape.table.rows[number].height = Inches(_row_height(row, page))
            cell = rendered.shape.table.cell(number, len(page.headers) - 1)
            styles.style_text(cell.text_frame, cell.text, size=page.font, highlights=row.highlights)
        return
    branch = page.kind in {"control", "decision"}
    left, right = page.widths
    _text(slide, "Column cue", styles.LEFT, y, left, .31, page.headers[0], size=12, color=styles.TEAL, bold=True)
    _text(slide, "Column instruction", styles.LEFT + left, y, right, .31, page.headers[1],
          size=12, color=styles.TEAL, bold=True)
    y += .28
    for row in page.rows:
        h = _row_height(row, page)
        cue, text = row.cells
        left, right = _row_widths(row, page)
        indent = .27 if page.kind == "readiness" else 0.
        _rectangle(slide, f"Row guide {row.key}", styles.LEFT, y, WIDTH, .012, styles.RULE)
        if indent:
            marker = _rectangle(slide, f"Check marker {row.key}", styles.LEFT + .045, y + .16, .13, .13, styles.WHITE)
            marker.line.color.rgb = styles.TEAL
            _description(marker, "Required source checklist item")
        prohibitive = page.kind == "safety" and re.search(r"^(?:never|do not|must not)", text, re.I)
        color = styles.RED if prohibitive else styles.NAVY
        if prohibitive or row.connector:
            _rectangle(slide, f"Risk marker {row.key}", styles.LEFT + .012, y + .11, .027, .30, styles.RED)
        cue_width = left - _cue_inset(row, page)
        cue_height = _text_height(cue, cue_width, page.font, True) if row.scoped_value else h - .035
        block = _text(slide, f"Source row {row.key} / 1", styles.LEFT + indent, y + .02,
                      cue_width, cue_height, cue,
                      size=page.font, color=color, bold=True)
        if row.scoped_value:
            _text(slide, f"Scoped value {row.key}", styles.LEFT, y + cue_height + .025, left,
                  _text_height(row.scoped_value, left, 22, True), row.scoped_value,
                  size=22, color=styles.TEAL, bold=True)
        prefix_height = _prefix_height(row, page, left)
        _text(slide, f"Source row {row.key} / 2", styles.LEFT + left, y + .02 + prefix_height,
              right, h - .035 - prefix_height, text,
              size=page.font, color=styles.INK, highlights=row.highlights,
              bullet_lines=tuple(range(len(text.splitlines()))) if "\n" in text and not branch else ())
        if row.connector:
            x = block.left + block.width
            baseline = y + .25 + prefix_height
            connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x, Inches(baseline),
                                                   x + Inches(.20), Inches(baseline))
            connector.name = f"Documented response {row.key}"
            connector.line.color.rgb = styles.RED
            tail = OxmlElement("a:tailEnd")
            tail.set("type", "triangle")
            connector.line._get_or_add_ln().append(tail)
            _description(connector, "The documented condition triggers the complete response in this row.")
        y += h


def render_redesign(package, plan, artwork, criteria):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
    deck.core_properties.title = f"{package.document_metadata.sop_id} visual employee training"
    deck.core_properties.subject = REVIEW
    reqs = {req.req_id: req for module in package.modules for req in module.requirements}
    criterion = {f"{item.annexure_id}:{item.page}:{item.table_id}:{item.row}": item for item in criteria}
    slides = [deck.slides.add_slide(deck.slide_layouts[6]) for _ in plan.pages]
    form_destinations = {form: slide for page, slide in zip(plan.pages, slides, strict=True) if page.asset_id
                         for form in plan.artwork_index[page.asset_id]["annexures"]}
    record_links = {}
    for page, slide in zip(plan.pages, slides, strict=True):
        for row in page.rows:
            for key in row.source_ids:
                for form in form_destinations:
                    if re.search(rf"(?<![\w-]){re.escape(form)}(?![\w-])", reqs[key].statement):
                        record_links.setdefault(form, (slide, key))
    for i, (page, slide) in enumerate(zip(plan.pages, slides, strict=True), 1):
        _draw_chrome(slide, package, page, i, _sources(page, reqs, plan.artwork_index, criterion))
        notes = [REVIEW, f"Source PDF SHA-256 {package.document_metadata.source_sha256}",
                 f"Training objective {page.objective}"]
        if page.asset_id:
            art = plan.artwork_index[page.asset_id]
            data = artwork[page.asset_id]
            if sha256(data).hexdigest() != art["sha256"]:
                raise ValueError(f"Original artwork {page.asset_id} differs from its source digest.")
            width, height = art["width"], art["height"]
            scale = min(8.65 / width, (BOTTOM - TOP) / height)
            w, h = width * scale, height * scale
            pic = slide.shapes.add_picture(BytesIO(data), Inches(styles.LEFT), Inches(TOP),
                                           width=Inches(w), height=Inches(h))
            pic.name = f"Original artwork {page.asset_id}"
            _description(pic, f"Original {art['kind']} from p. {art['page']} · {', '.join(art['annexures']) or art['caption']}")
            if art["annexures"]:
                form = next((key for key in art["annexures"] if key in record_links), None)
                if form:
                    destination, req_id = record_links[form]
                    heading = plan.headings.get(req_id, {}).get("cue") or _section(reqs[req_id].source.section)
                    _text(slide, "Form navigation label", 9.40, 2.02, 3.25, .45,
                          "Linked training instruction", size=13, color=styles.TEAL, bold=True)
                    link = _text(slide, "Form navigation link", 9.40, 2.52, 3.25, 1.50,
                                 heading, size=18, color=styles.NAVY, bold=True)
                    link.click_action.target_slide = destination
            else:
                _text(slide, "Original visual name", 9.40, 2.02, 3.25, 2.1, art["caption"],
                      size=19, color=styles.NAVY, bold=True)
            notes.append(f"{page.asset_id} · {art['section']} · p. {art['page']} · {art['sha256']}")
        else:
            _draw_rows(slide, page)
            for shape in slide.shapes:
                if shape.has_text_frame and shape.name.startswith("Source row "):
                    linked = [target for form, target in form_destinations.items() if re.search(
                        rf"(?<![\w-]){re.escape(form)}(?![\w-])", shape.text)]
                    if len(linked) == 1:
                        shape.click_action.target_slide = linked[0]
            for row in ((*page.rows, page.context) if page.context else page.rows):
                if row.key in criterion:
                    notes.append(criterion[row.key].citation)
                for key in row.source_ids:
                    req = reqs[key]
                    notes.extend((f"{key} · {req.source.section} · p. {req.source.page}", req.statement))
        enforce_no_question_rule("\n".join(s.text for s in slide.shapes if s.has_text_frame))
        slide.notes_slide.notes_text_frame.text = "\n".join(notes)
    medium = BytesIO()
    deck.save(medium)
    return medium.getvalue()
