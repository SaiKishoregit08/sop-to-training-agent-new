"""Reusable, source-certified treatments and ranking for full-deck refinement."""

from dataclasses import dataclass
from io import BytesIO
import re

import pymupdf
from pptx import Presentation
from pptx.util import Inches

from src.ppt_builder import styles
from src.ppt_builder.layouts import Layout, Row
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.rendering import _page, _render_table, _text
from src.ppt_builder.semantic_decomposition import SemanticInput
from src.ppt_builder.visual_design_corrections import Correction, Section, render_corrections, validate_corrections
from src.ppt_builder.visual_design_director import build_director_catalog, ranking_issues
from src.ppt_builder.visual_director_rendering import DirectedSlide, render_directed_deck, validate_directed_deck
from src.ppt_builder.visual_deck_layout import TOP, BOTTOM, WIDTH
from src.validation.traceability_gate import enforce_no_question_rule


_RESTRICTION = re.compile(r"\b(?:except|unless|only|provided|however|exempt)\b", re.I)
_CONCURRENT = re.compile(r"\b(?:while\s+\w+ing|throughout|during)\b", re.I)
_BOUND = re.compile(r"[≤≥±<>]|\b(?:minimum|maximum|at least|at most|exceed\w*|within|no more than|no less than)\b", re.I)
_VALUE = re.compile(r"[+−±-]?\d+(?:[.,]\d+)?\s*(?:%|°\s*[CF]|[\wµμ]+)", re.I)


@dataclass(frozen=True)
class LearningProfile:
    objective: str
    action_witnesses: tuple[str, ...]
    value_witnesses: tuple[str, ...]
    condition_witnesses: tuple[str, ...]
    restriction_witnesses: tuple[str, ...]
    role_witnesses: tuple[str, ...]
    concurrent_witnesses: tuple[str, ...]


@dataclass(frozen=True)
class RoleMatrix:
    inputs: SemanticInput
    rows: tuple[tuple[str, str, str], ...]

    def render(self):
        if _role_matrix(self.inputs) != self:
            raise ValueError("Each responsibility row must match its exact independent source role.")
        deck = Presentation()
        deck.slide_width, deck.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
        deck.core_properties.subject = "REVIEW REQUIRED"
        slide = _page(deck, self.inputs.title, self.inputs.sop_id, "")
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = styles.WHITE
        _text(slide, "Chrome: review", styles.LEFT + 3.15, 7.01, 4, .36, "REVIEW REQUIRED",
              size=11, color=styles.RED, bold=True)
        table = Layout("Responsibility matrix", (WIDTH*.23, WIDTH*.58, WIDTH*.19),
                       ("Role", "Source instruction", "Source"), kind="roles", font_size=18)
        shape = _render_table(slide, [Row(row, "") for row in self.rows], table, top=TOP, header_height=.55).shape
        if shape.top + shape.height > Inches(BOTTOM):
            raise ValueError("The complete responsibility matrix cannot fit at readable size.")
        slide.notes_slide.notes_text_frame.text = "\n".join(
            ["REVIEW REQUIRED", self.inputs.source_sha256, *(s.original_statement for s in self.inputs.statements)])
        enforce_no_question_rule("\n".join(cell.text for cell in shape.table.iter_cells()))
        result = BytesIO()
        deck.save(result)
        return result.getvalue()

    def validate(self, data, rendered=None):
        saved = Presentation(BytesIO(data))
        expected = Presentation(BytesIO(self.render()))
        if (len(saved.slides) != 1 or saved.core_properties.subject != "REVIEW REQUIRED" or
                (saved.slide_width, saved.slide_height) != (expected.slide_width, expected.slide_height)):
            return {"passed": False}
        slide = saved.slides[0]
        if ([s._element.xml for s in slide.shapes] != [s._element.xml for s in expected.slides[0].shapes] or
                slide.notes_slide.notes_text_frame.text != expected.slides[0].notes_slide.notes_text_frame.text):
            return {"passed": False}
        if rendered:
            with pymupdf.open(stream=rendered) as doc:
                if len(doc) != 1:
                    return {"passed": False}
                table = next(s for s in slide.shapes if s.has_table)
                y = table.top.pt
                for row in table.table.rows:
                    x = table.left.pt
                    for cell, column in zip(row.cells, table.table.columns, strict=True):
                        rect = pymupdf.Rect(x, y, x + column.width.pt, y + row.height.pt)
                        if _normalize_pdf(cell.text) not in _normalize_pdf(doc[0].get_textbox(rect)):
                            return {"passed": False}
                        x += column.width.pt
                    y += row.height.pt
        return {"passed": True}


def _normalize_pdf(text):
    return re.sub(r"\s+", "", text)


def _role_matrix(inputs):
    rows = []
    for source in inputs.statements:
        verified_roles = {f.source_text for f in source.protected_facets if f.kind == "role"}
        if source.label not in verified_roles or len(verified_roles) != 1:
            return None
        rows.append((source.label, source.original_statement, f"{source.citation.section.split()[0]} p. {source.citation.page}"))
    if len({row[0] for row in rows}) < 2:
        return None
    return RoleMatrix(inputs, tuple(rows))


@dataclass(frozen=True)
class LayoutOffer:
    key: str
    name: str
    design: DirectedSlide | Correction | RoleMatrix

    def render(self):
        if isinstance(self.design, DirectedSlide):
            return render_directed_deck((self.design,))
        if isinstance(self.design, RoleMatrix):
            return self.design.render()
        return render_corrections((self.design,))

    def validate(self, content, *, rendered=None):
        if isinstance(self.design, DirectedSlide):
            return validate_directed_deck(content, (self.design,), rendered=rendered)
        if isinstance(self.design, RoleMatrix):
            return self.design.validate(content, rendered)
        return validate_corrections(content, (self.design,), rendered=rendered)


def _clean(text):
    return " ".join(text.split())


def _witnesses(values):
    return tuple(dict.fromkeys(_clean(value) for value in values if value and value.strip()))


def build_profile(catalog):
    atoms = [a.atom for a in catalog.display_units]
    statements = catalog.inputs.statements
    facets = [f for s in statements for f in s.protected_facets if f.field == "original_statement"]
    responses = [a.text for a in atoms if a.kind == "response"]
    raw_actions = (responses or [f.source_text for f in facets if f.kind in {"action", "response"}] or
                   [a.text.strip(" ,;") for a in atoms if a.kind in {"action", "record", "response"}])
    actions = _witnesses([_action_cue(phrase) or phrase for phrase in raw_actions])
    candidates = _witnesses([a.source_text for a in catalog.attributes if a.kind == "complete_parameter"] +
                             [a.text.strip(" ,;") for a in atoms if a.kind in {"scope", "condition", "limit"}
                              and len(a.text) <= 135 and _BOUND.search(a.text) and _VALUE.search(a.text)] +
                             [f.source_text for f in facets if f.kind == "criterion" and _BOUND.search(f.source_text)
                              and _VALUE.search(f.source_text)])
    distinct = []
    for value in candidates:
        if not any(_contains(old, value) or _contains(value, old) for old in distinct):
            distinct.append(value)
    values = tuple(distinct)
    conditions = _witnesses([a.text for a in atoms if a.kind == "condition"])
    restrictions = _witnesses([a.text for a in atoms if a.kind == "exception"] +
                              [f.source_text for f in facets if f.kind == "exception"])
    roles = _witnesses([f.source_text for f in facets if f.kind == "role"] +
                       [a.source_text for a in catalog.attributes if a.kind == "role"])
    concurrent = _witnesses([f.source_text for f in facets if f.kind == "monitoring" and
                             re.match(r"\s*while\b", f.source_text, re.I)])
    if not concurrent:
        concurrent = _witnesses([m.group() for s in statements for m in
                                 re.finditer(r"\bwhile\s+\w+ing\b", s.original_statement, re.I)])
    objective = ("concurrency" if concurrent and actions else "exception" if restrictions else
                 "value" if values and not conditions or values and any(a.kind == "scope" for a in atoms) else
                 "response" if conditions and any(e.relation.kind == "triggers_response" for e in catalog.relationships) else
                 "roles" if len(roles) > 1 else "action" if len(actions) > 1 else "reference")
    return LearningProfile(objective, actions, values, conditions, restrictions, roles, concurrent)


def _safe_boundary(statement, offset):
    return not any(f.field == "original_statement" and f.kind not in {"source_clause", "technical_row"}
                   and f.start < offset < f.end for f in statement.protected_facets)


def _action_cue(span):
    action = re.sub(r"^(?:on|at|in|for)\s+[^,]+,\s+(?=\w)", "", span.strip(), flags=re.I)
    phrase = re.split(r"\s+\b(?:before|after|while|until|upon|using|within|according to)\b|\s*\(", action, 1,
                      flags=re.I)[0].strip(" ,;.")
    phrase = re.sub(r",?\s+and$", "", phrase, flags=re.I)
    return phrase if 1 < len(phrase.split()) <= 13 else ""


def _sections(catalog, profile, *, mode):
    sections = []
    for i, source in enumerate(catalog.inputs.statements):
        text = source.original_statement
        units = [u for u in catalog.display_units if u.atom.source_id == source.source_id]
        atoms = [u.atom for u in units]
        # Source-certified cuts may be used only when they do not divide a protected witness.
        cuts = {0, len(text)}
        if mode in {"scoped_limits", "action_navigation"}:
            dependent = {edge.to_display_id for edge in catalog.relationships if edge.relation.kind == "triggers_response"}
            cuts.update(u.atom.start for u in units if u.display_id not in dependent and _safe_boundary(source, u.atom.start))
        if mode == "concurrent_bands" and len(atoms) > 1:
            cuts.update(a.start for a in atoms if _safe_boundary(source, a.start) and _CONCURRENT.search(a.text))
        ends = sorted(cuts)
        for left, right in zip(ends, ends[1:]):
            span = text[left:right]
            cue = source.label
            marks = ()
            breaks = ()
            if mode == "action_navigation":
                choices = [phrase for phrase in profile.action_witnesses if phrase in span and span.count(phrase) == 1]
                cue = _action_cue(max(choices, key=len, default=span))
                if not cue or span.count(cue) != 1:
                    return ()
            elif mode == "scoped_limits":
                part = span.strip(" ,;.")
                matches = [w for w in profile.value_witnesses if w in span and span.count(w) == 1]
                if matches:
                    cue = max(matches, key=len)
                elif len(part) <= 100 and _BOUND.search(part) and _VALUE.search(part):
                    cue = part
            elif mode == "concurrent_bands":
                found = _CONCURRENT.search(span)
                if found and found.group().casefold().startswith("while"):
                    cut = left + found.start()
                    if cut > left and _safe_boundary(source, cut):
                        breaks = (cut,)
                    marks = (found.group(),) if span.count(found.group()) == 1 else ()
            elif mode == "exception_bands":
                found = re.search(r"\b(?:provided|unless|except)\b", span, re.I)
                if found and found.start() > 0 and _safe_boundary(source, left + found.start()):
                    breaks = (left + found.start(),)
                marks = tuple(dict.fromkeys(m.group() for m in _RESTRICTION.finditer(span) if span.count(m.group()) == 1))
            sections.append(Section(i, left, right, cue, breaks, marks))
    return tuple(sections)


def generic_offers(inputs):
    director = build_director_catalog(inputs)
    profile = build_profile(director.evidence)
    offers = [LayoutOffer(candidate.candidate_id, candidate.treatment, DirectedSlide(director, candidate))
              for candidate in director.candidates]
    additional = {"action": "action_navigation", "value": "scoped_limits", "exception": "exception_bands",
                  "concurrency": "concurrent_bands", "roles": "role_bands"}.get(profile.objective)
    if additional:
        sections = _sections(director.evidence, profile, mode=additional)
        if sections and (additional != "action_navigation" or len(sections) > 1):
            key = "L" + digest([inputs.case_id, additional, [(s.start, s.end, s.heading) for s in sections]])[:16]
            offers.append(LayoutOffer(key, additional, Correction(inputs.case_id, director.evidence, sections, additional)))
    if profile.objective == "roles" and (matrix := _role_matrix(inputs)):
        offers.append(LayoutOffer("L" + digest([inputs.case_id, "role_matrix", matrix.rows])[:16], "role_matrix", matrix))
    return director, profile, tuple(offers)


def _contains(text, witness):
    def words(value):
        return re.sub(r"\s+", " ", value).strip(" ,. ;").casefold()

    return bool(witness and words(witness) in words(text))


def _font_properties(element, path):
    matches = element.xpath(path)
    return matches[0].attrib if matches else {}


def _font_size(properties):
    return int(properties["sz"]) / 100 if properties.get("sz", "").isdigit() else 0


def _bold(properties):
    return properties.get("b") in {"1", "true"}


def _prominent(shapes):
    # Font property accessors in python-pptx create missing OOXML nodes even on reads.
    for sh in shapes:
        for paragraph in sh.text_frame.paragraphs:
            default = _font_properties(paragraph._p, "./a:pPr/a:defRPr")
            size = _font_size(default)
            if _bold(default) and size >= 17:
                yield paragraph.text, size
            else:
                for run in paragraph.runs:
                    style = _font_properties(run._r, "./a:rPr")
                    actual = _font_size(style) or size
                    if _bold(style) and actual >= 17:
                        yield run.text, actual


def measure_design(profile, slide):
    shapes = [s for s in slide.shapes if s.has_text_frame and s.text
              and ("/text/" in s.name or s.name.endswith("/heading"))]
    text = [s.text for s in shapes]
    callouts = tuple(_prominent(shapes))
    sizes = [_font_size(_font_properties(p._p, "./a:pPr/a:defRPr"))
             for s in shapes if not s.name.endswith("/heading") for p in s.text_frame.paragraphs if p.text]
    floor = min((size for size in sizes if size), default=0)
    connectors = [s for s in slide.shapes if s.shape_type.name == "LINE"]
    direction_implied = any(not s._element.xpath(".//a:stCxn|.//a:endCxn") or
                            "applies_when" in (s._element.xpath("./*/p:cNvPr")[0].get("descr") or "")
                            for s in connectors)
    def count(witnesses, minimum=17):
        return sum(any(_contains(visible, w) and size >= minimum for visible, size in callouts) for w in witnesses)

    result = {
        "visible_action_cues": count(profile.action_witnesses),
        "prominent_bound_witnesses": count(profile.value_witnesses, 24),
        "visible_role_cues": count(profile.role_witnesses),
        "separate_response_actions": sum(any(_contains(t, w) and len(t.split()) <= len(w.split()) + 10
                                             for t in text) for w in profile.action_witnesses),
        "wide_qualifications": sum(any(_contains(sh.text, w) and sh.width.inches >= 8.5 for sh in shapes)
                                   for w in profile.restriction_witnesses),
        "attached_qualification_breaks": sum(any(
            any(p.text.strip().casefold().startswith(("provided", "except", "unless")) for p in sh.text_frame.paragraphs[1:])
            and _contains(sh.text, w) and sh.width.inches >= 8.5 for sh in shapes) for w in profile.restriction_witnesses),
        "concurrent_cues_visible": count(profile.concurrent_witnesses),
        "concurrent_direction_risk": bool(profile.concurrent_witnesses and direction_implied),
        "min_body_pt": floor,
        "native_connectors": len(connectors),
        "safety_callout": any(sh._element.xpath(f".//a:srgbClr[@val='{styles.RED}']")
                              for sh in slide.shapes if sh.has_text_frame and not sh.name.startswith("Chrome:")),
        "long_blocks": sum(len(sh.text.split()) > 36 for sh in shapes if not sh.name.endswith("/heading")),
        "body_area_fraction": round(sum(sh.width.inches * sh.height.inches for sh in shapes) / (13.333 * 7.5), 3),
    }
    matrix = next((s for s in slide.shapes if s.has_table and s.name == "Responsibility_Matrix"), None)
    if matrix:
        actual = [row.cells[0].text for row in tuple(matrix.table.rows)[1:]]
        result["visible_role_cues"] = sum(witness in actual for witness in profile.role_witnesses)
        result["min_body_pt"] = min((_font_size(_font_properties(p._p, "./a:pPr/a:defRPr"))
                                     for row in tuple(matrix.table.rows)[1:]
                                     for p in row.cells[1].text_frame.paragraphs), default=0)
    return result


def teaching_priority(profile, measured):
    """Compare explicit source presentation properties. Empty space alone cannot select a design."""
    m = measured
    readability = int(m["min_body_pt"] >= 18)
    if profile.objective == "concurrency":
        return (int(not m["concurrent_direction_risk"]), m["concurrent_cues_visible"],
                m["visible_action_cues"], readability)
    if profile.objective == "value":
        return (m["prominent_bound_witnesses"], readability)
    if profile.objective == "response":
        return (m["separate_response_actions"], m["visible_action_cues"], m.get("visible_role_cues", 0), readability)
    if profile.objective == "exception":
        return (m["wide_qualifications"], m["attached_qualification_breaks"], readability)
    if profile.objective == "roles":
        return (m["visible_role_cues"], readability)
    if profile.objective == "action":
        return (m["visible_action_cues"], readability)
    return (0,)


def rank_valid_offers(profile, incumbent, offers, *, director=None, advice=None):
    """Model ordering can break a tie among improvements only. It cannot replace a tied incumbent."""
    score = teaching_priority(profile, incumbent)
    model_positions = {}
    if director and advice and not ranking_issues(director, advice):
        model_positions = {item.candidate_id: i for i, item in enumerate(advice.ranking)}
    eligible = [(key, value) for key, value in offers.items() if teaching_priority(profile, value) > score
                and (value["min_body_pt"] >= min(18, incumbent["min_body_pt"]) or
                     incumbent["concurrent_direction_risk"] and not value["concurrent_direction_risk"])
                and not (profile.objective == "response" and incumbent.get("native_connectors")
                         and not value.get("native_connectors"))
                and not (incumbent.get("safety_callout") and not value.get("safety_callout"))]
    return [key for key, _ in sorted(eligible, key=lambda pair: (
        teaching_priority(profile, pair[1]), -model_positions.get(pair[0], len(model_positions)),
        pair[1]["min_body_pt"], -pair[1]["long_blocks"]), reverse=True)]
