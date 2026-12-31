"""Source-bound corrections for the Phase 10G0.3 review deck."""

from dataclasses import dataclass
from io import BytesIO

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Inches

from src.ppt_builder import styles
from src.ppt_builder.evidence_candidates import EvidenceCatalog
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.rendering import _page, _rectangle, _text
from src.ppt_builder.visual_deck_layout import TOP, BOTTOM, WIDTH, block_height
from src.validation.traceability_gate import enforce_no_question_rule
from src.validation.visual_readability import measure_slide


@dataclass(frozen=True)
class Section:
    statement: int
    start: int
    end: int
    heading: str
    breaks: tuple[int, ...] = ()
    emphasis: tuple[str, ...] = ()


@dataclass(frozen=True)
class Correction:
    topic: str
    evidence: EvidenceCatalog
    sections: tuple[Section, ...]
    objective: str


def _find(text, witness):
    if text.count(witness) != 1:
        raise ValueError(f"Expected one exact source witness for {witness!r}.")
    return text.index(witness)


def correction_for(topic, evidence):
    """Resolve correction labels and boundaries strictly against certified text."""
    sources = evidence.inputs.statements
    text = sources[0].original_statement
    if topic == "T15" and evidence.inputs.case_id == "eng-trial-new":
        cut = _find(text, "and execute a 15-minute continuous no-load trial run")
        concurrent = _find(text, "while monitoring")
        sections = (
            Section(0, 0, cut, "Verify personnel are clear", emphasis=("remove personal LOTO padlocks", "restore utilities")),
            Section(0, cut, len(text), "15-minute continuous no-load trial run", (concurrent,),
                    ("while monitoring", "bearing housing temperature (must remain ≤ 65 °C)")),
        )
        objective = "concurrent_monitoring"
    elif topic == "T07" and evidence.inputs.case_id == "wh-exception":
        clause = sources[1].original_statement
        sections = (
            Section(0, 0, len(text), sources[0].label, emphasis=("one material code and one batch number",)),
            Section(1, 0, len(clause), sources[1].label, (_find(clause, "provided each batch"),),
                    ("ONLY", "provided", "physically separated by shrink-wrapped tiers", "verified via barcode scan")),
        )
        objective = "qualified_exception"
    elif topic == "T04" and evidence.inputs.case_id == "wh-lift":
        bound = _find(text, "Drums or bulk containers exceeding 20 kg")
        sections = (
            Section(0, 0, bound, "maximum of 20 kg per single operator"),
            Section(0, bound, len(text), "Drums or bulk containers exceeding 20 kg"),
        )
        objective = "scoped_limits"
    else:
        headings = {
            ("T03", "wh-mal"): ("Open the outer MAL door", "roll the loaded HDPE pallet or SS 316 trolley",
                                 "close the outer door", "wait a minimum 5-minute air-flush recovery cycle"),
            ("T08", "wh-receipt-unseen"): ("open the inner MAL or dynamic pass-box door",
                                          "verify label and seal integrity a second time",
                                          "transfer containers onto cleanroom-dedicated SS 316 trolleys",
                                          "complete immediate transfer"),
        }[(topic, evidence.inputs.case_id)]
        sections = tuple(Section(0, u.atom.start, u.atom.end, label)
                         for u, label in zip(evidence.display_units, headings, strict=True))
        objective = "action_navigation"
    return Correction(topic, evidence, sections, objective)


def _check_sections(item):
    sources = item.evidence.inputs.statements
    positions = [0] * len(sources)
    order = [s.statement for s in item.sections]
    if order != sorted(order):
        raise ValueError("Sections changed the source statement order.")
    for section in item.sections:
        source = sources[section.statement]
        statement = source.original_statement
        if not (positions[section.statement] == section.start < section.end <= len(statement)):
            raise ValueError("Sections must cover the full source without gaps or overlaps.")
        positions[section.statement] = section.end
        span = statement[section.start:section.end]
        if section.heading != source.label:
            _find(span, section.heading)
        for value in section.emphasis:
            _find(span, value)
        for cut in (section.start, section.end, *section.breaks):
            for facet in source.protected_facets:
                if (facet.field == "original_statement" and facet.kind != "source_clause"
                        and facet.start < cut < facet.end):
                    raise ValueError("A presentation boundary bisects a protected source detail.")
        if tuple(sorted(set(section.breaks))) != section.breaks or any(
                not section.start < offset < section.end for offset in section.breaks):
            raise ValueError("Invalid paragraph break.")
    if positions != [len(source.original_statement) for source in sources]:
        raise ValueError("Complete mandatory source wording is required.")


def _text_of(item, section):
    source = item.evidence.inputs.statements[section.statement].original_statement
    offsets = (section.start, *section.breaks, section.end)
    return "\n".join(source[left:right].strip() for left, right in zip(offsets, offsets[1:]))


def _owned_by(item, statement, offset):
    return [i for i, section in enumerate(item.sections, 1)
            if section.statement == statement and section.start <= offset < section.end]


def _normalize(text):
    return " ".join(text.split())


def emphasized_actions(shapes):
    return {run.text for shape in shapes if shape.has_text_frame and "/text/body" in shape.name
            for paragraph in shape.text_frame.paragraphs for run in paragraph.runs if run.font.bold}


def render_corrections(items):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
    deck.core_properties.subject = "REVIEW REQUIRED"
    for item in items:
        _check_sections(item)
        data = item.evidence.inputs
        slide = _page(deck, data.title, data.sop_id, "")
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = styles.WHITE
        _text(slide, "Chrome: review", styles.LEFT + 3.15, 7.01, 4, .36, "REVIEW REQUIRED",
              size=11, color=styles.RED, bold=True)
        cited = " · ".join(dict.fromkeys(f"{s.citation.section.split()[0]} p. {s.citation.page}" for s in data.statements))
        _text(slide, "Chrome: source", styles.LEFT + 7.8, 7.01, WIDTH - 7.8, .36, "Source " + cited,
              size=11, color=styles.MUTED)
        lead = 31 if item.objective == "scoped_limits" else 19
        use_panel = len(item.sections) == 2
        inline = item.objective == "action_navigation"
        width = WIDTH - .46
        gap = .22 if use_panel else .30
        for body_size in (24, 22, 20, 18):
            blocks = [
                (_text_of(item, s), 0 if inline else block_height(s.heading, width, lead, True),
                 block_height(_text_of(item, s), width, body_size, inline or bool(s.emphasis)))
                for s in item.sections
            ]
            if sum(top + body + .16 for _, top, body in blocks) + gap * (len(blocks) - 1) <= BOTTOM - TOP:
                break
        else:
            raise ValueError(f"{item.topic} has no readable, complete layout.")
        y = TOP + .04
        for i, (section, (text, heading_h, body_h)) in enumerate(zip(item.sections, blocks, strict=True), 1):
            name = f"Section {i}"
            if use_panel:
                fill = styles.AMBER if i == 2 and item.objective in {"qualified_exception", "scoped_limits"} else styles.LIGHT
                _rectangle(slide, name, styles.LEFT, y, WIDTH, heading_h + body_h + .16, fill)
            else:
                _rectangle(slide, name + "/rule", styles.LEFT, y, WIDTH, .012, styles.RULE)
            if not inline:
                _text(slide, name + "/heading", styles.LEFT + .23, y + .05, width, heading_h, section.heading,
                      size=lead, color=styles.TEAL, bold=True)
            _text(slide, name + "/text/body", styles.LEFT + .23, y + .05 + heading_h, width, body_h, text,
                  size=body_size, color=styles.INK, highlights=(section.heading,) if inline else section.emphasis)
            y += heading_h + body_h + .16 + gap
        sources = [f"{s.requirement_id} | {s.citation.section} | p. {s.citation.page}\n{s.original_statement}"
                   for s in data.statements]
        slide.notes_slide.notes_text_frame.text = "\n".join(["REVIEW REQUIRED", data.source_sha256,
                                                              digest(item.evidence), *sources])
        enforce_no_question_rule("\n".join(sh.text for sh in slide.shapes if sh.has_text_frame))
    output = BytesIO()
    deck.save(output)
    return output.getvalue()


def validate_corrections(content, items, *, rendered=None):
    deck = Presentation(BytesIO(content))
    expected = Presentation(BytesIO(render_corrections(items)))
    errors, pages, crosswalk = [], [], []
    if (len(deck.slides) != len(items) or deck.core_properties.subject != "REVIEW REQUIRED" or
            (deck.slide_width, deck.slide_height) != (expected.slide_width, expected.slide_height)):
        return {"passed": False, "errors": ["deck_identity_or_review"], "pages": [], "crosswalk": []}
    canvas = pymupdf.Rect(0, 0, deck.slide_width.pt, deck.slide_height.pt)
    with (pymupdf.open(stream=rendered, filetype="pdf") if rendered else pymupdf.open()) as pdf:
        if rendered and len(pdf) != len(items):
            return {"passed": False, "errors": ["render_page_count"], "pages": [], "crosswalk": []}
        for index, (slide, proof, item) in enumerate(zip(deck.slides, expected.slides, items, strict=True), 1):
            shape = {s.name: s for s in slide.shapes}
            errors_here = []
            if (len(shape) != len(slide.shapes) or list(shape) != [s.name for s in proof.shapes] or
                    slide._element.get("show") in {"0", "false"} or any(
                        s.name not in shape or shape[s.name]._element.xml != s._element.xml for s in proof.shapes)):
                errors_here.append("native_editability_geometry_and_integrity")
            if not slide.has_notes_slide or slide.notes_slide.notes_text_frame.text != proof.notes_slide.notes_text_frame.text:
                errors_here.append("source_citation_and_notes")
            wires = [s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.LINE]
            if wires or any(s._element.xpath(".//a:headEnd|.//a:tailEnd") for s in slide.shapes):
                errors_here.append("unsupported_connector_or_arrow")
            inline = item.objective == "action_navigation"
            critical = {f"Section {i}/{suffix}" for i in range(1, len(item.sections) + 1)
                        for suffix in (("text/body",) if inline else ("text/body", "heading"))}
            body = {s.name: s for s in slide.shapes if s.name.startswith("Section ") and "/" not in s.name}
            metrics, labels, findings = measure_slide(slide, index, canvas, body, critical, pdf[index-1] if rendered else None)
            checked = {label.name: label for label in labels}
            seen = {n: [] for n, _ in enumerate(item.evidence.inputs.statements)}
            verified_headings = []
            for i, section in enumerate(item.sections, 1):
                name = f"Section {i}/text/body"
                label = checked.get(name)
                heading = checked.get(f"Section {i}/heading")
                heading_ok = (name in shape and section.heading in emphasized_actions((shape[name],))) if inline else (
                    heading and heading.visible and heading.text == section.heading)
                if not (label and label.visible and heading_ok and
                        _normalize(label.text) == _normalize(_text_of(item, section))):
                    errors_here.append(f"visible_source_section:{i}")
                    continue
                verified_headings.append({"text": section.heading, "font_pt": min((label if inline else heading).fonts, default=0)})
                seen[section.statement].append(label.text)
            for source_index, source in enumerate(item.evidence.inputs.statements):
                visible = _normalize(" ".join(seen[source_index]))
                if visible != _normalize(source.original_statement):
                    errors_here.append(f"incomplete_source:{source.requirement_id}")
                for facet in source.protected_facets:
                    value = getattr(source, facet.field)
                    if facet.field_index is not None:
                        value = value[facet.field_index]
                    if value[facet.start:facet.end] != facet.source_text or _normalize(facet.source_text) not in visible:
                        errors_here.append(f"protected_facet:{facet.facet_id}")
                    placements = [i for i, section in enumerate(item.sections, 1) if section.statement == source_index]
                    if facet.field == "original_statement":
                        placements = sorted({i for i, section in enumerate(item.sections, 1)
                                             if section.statement == source_index and
                                             section.start < facet.end and section.end > facet.start})
                    crosswalk.append({"topic": item.topic, "slide": index, "requirement_id": source.requirement_id,
                                      "citation": source.citation.model_dump(mode="json"), "source_sha256": item.evidence.inputs.source_sha256,
                                      "facet": facet.model_dump(mode="json"),
                                      "native_shape_ids": [shape[f"Section {i}/text/body"].shape_id for i in placements
                                                           if f"Section {i}/text/body" in shape]})
            if item.objective == "concurrent_monitoring":
                text = item.evidence.inputs.statements[0].original_statement
                trial = _owned_by(item, 0, _find(text, "execute a 15-minute"))
                monitoring = _owned_by(item, 0, _find(text, "while monitoring"))
                if not trial or trial != monitoring:
                    errors_here.append("trial_monitoring_attachment")
            errors_here.extend(f"{f.code}:{f.object_id}" for f in findings if f.severity in {"HIGH", "BLOCKER"})
            floor = min((min(x.fonts) for x in labels if "/text/body" in x.name and x.fonts), default=0)
            if floor < 18:
                errors_here.append("critical_body_below_18pt")
            errors.extend(f"{index}:{problem}" for problem in errors_here)
            pages.append({"topic": item.topic, "objective": item.objective, "slide": index,
                          "source_heading_count": len(verified_headings), "native_connector_count": len(wires),
                          "headings": verified_headings,
                          "body_floor_pt": floor, **metrics,
                          "findings": [f.model_dump(mode="json") for f in findings]})
    return {"passed": not errors, "errors": errors, "pages": pages, "crosswalk": crosswalk}
