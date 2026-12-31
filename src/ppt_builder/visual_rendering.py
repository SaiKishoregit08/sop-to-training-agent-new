"""Opt-in native PowerPoint rendering for verified VisualSlideSpec artifacts."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from typing import TYPE_CHECKING, Mapping
import re

from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.oxml.xmlchemy import OxmlElement
from pptx.parts.image import Image
from pptx.util import Inches, Pt

from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder import styles
from src.ppt_builder.rendering import _rectangle, _text
from src.ppt_builder.teaching_units import TeachingUnitPlan
from src.ppt_builder.visual_deck_layout import TOP, Block, Page, Rect, WIDTH, block_height, build_render_plan
from src.ppt_builder.visual_spec import VisualDiagnostic, VisualSlideSpec
from src.ppt_builder.visual_technical_references import TABLE_LAYOUT, draw_native_table, native_table
from src.ppt_builder.visuals import verify_image
from src.validation.visual_spec import VisualSpecRejected, require_verified_visual_spec, validate_visual_slide_spec

if TYPE_CHECKING:
    from src.ppt_builder.adaptive_visual_layout import ResolvedVisualPagePlan
    from src.validation.visual_pptx import VisualPptxReport

CARD_FILLS = {
    "standard": styles.LIGHT, "condition": styles.LIGHT, "risk": styles.AMBER,
    "reference": styles.LIGHT, "marker": styles.WHITE,
}
RULE_BOX = Rect(styles.LEFT, 1.43, WIDTH, 0.025)
_RULE_NAME = "Decoration: visual header rule"
ORIGINAL_PREFIX = "Original:"


@dataclass(frozen=True)
class VisualRenderResult:
    content: bytes
    report: "VisualPptxReport"


def _sources(page: Page, spec: VisualSlideSpec):
    keys = {(r.unit_id, r.evidence_id) for card in page.cards for r in card.component.evidence}
    if page.picture:
        art = next(ref for ref in spec.original_visual_references if ref.asset_id == page.picture.asset_id)
        keys.update((r.unit_id, r.evidence_id) for r in art.evidence)
    return tuple(ref for ref in spec.source_references if (ref.unit_id, ref.evidence_id) in keys)


def _compact_citation(section: str, first: int, last: int | None) -> str:
    lead = re.match(r"^(?:\d+(?:\.\d+)+|Annexure\s+[\w-]+)", section, re.I)
    prefix = lead.group() if lead else section
    return f"{prefix} p.{first}" + (f"–{last}" if last is not None else "")


def page_chrome(page: Page, spec: VisualSlideSpec, number: int, count: int, *, full_document: bool = False) -> dict[str, Block]:
    citations = tuple(dict.fromkeys(_compact_citation(
        ref.citation.section, ref.citation.page, ref.citation.page_end,
    ) for ref in _sources(page, spec)))
    if full_document and page.picture:
        art = next(ref for ref in spec.original_visual_references if ref.asset_id == page.picture.asset_id)
        own_citation = _compact_citation(art.source_section, art.source_page, None)
        if own_citation not in citations:
            citations = (own_citation,)
    source = "Source: " + " · ".join(citations)
    if len(source) > 100:
        source = "Source: " + " · ".join(citations[:3]) + " · full citations in notes"
    status = f"{spec.review_status}   /   {number:02d}"
    if not full_document:
        status += f" of {count:02d}"
    title = page.title
    if full_document and page.picture and (form := re.match(r"^(Annexure\s+[\w-]+)\s*[—–-]\s*(FORM-[\w-]+)\b", title, re.I)):
        title = " · ".join(form.groups())
    title_size = 24 if len(title) > 62 else 30
    if block_height(title, WIDTH, title_size, True) > 1.01:
        title_size = 21
    if block_height(title, WIDTH, title_size, True) > 1.01:
        title = page.layout
    blocks = {
        "Chrome: layout label": Block(f"{spec.sop_id}  /  {page.layout.upper()}",
                                     Rect(styles.LEFT, 0.21, WIDTH, 0.38), 11, "TEAL", True),
        "Chrome: visual title": Block(title, Rect(styles.LEFT, 0.51, WIDTH, 0.98), title_size, "NAVY", True),
        "Chrome: source citation": Block(source, Rect(styles.LEFT, 6.98, 8.14, 0.41), 11, "MUTED"),
        "Chrome: review status": Block(status, Rect(9.15, 6.98, WIDTH + styles.LEFT - 9.15, 0.41),
                                       11, "RED", True),
    }
    if spec.watermark:
        blocks["Chrome: watermark"] = Block(spec.watermark, Rect(8.02, 0.21, 4.72, 0.38), 11, "RED", True)
        blocks["Chrome: layout label"] = Block(f"{spec.sop_id}  /  {page.layout.upper()}",
                                               Rect(styles.LEFT, 0.21, 7.3, 0.38), 11, "TEAL", True)
    return blocks


def page_notes(page: Page, spec: VisualSlideSpec) -> str:
    lines = [spec.review_status, f"SOP {spec.sop_id}", f"Source PDF SHA-256 {spec.source_sha256}",
             f"Teaching plan SHA-256 {spec.teaching_plan_sha256}", f"Storyboard section {page.section_id}"]
    if spec.watermark:
        lines.append(spec.watermark)
    for card in page.cards:
        lines.append(f"Component {card.component.component_id} · {card.component.kind} · {card.component.display_label}")
    for wire in page.wires:
        edge = wire.edge
        lines.append(f"Edge {edge.edge_id} · {edge.kind} · {edge.from_node_id} → {edge.to_node_id}")
    if page.picture:
        art = next(ref for ref in spec.original_visual_references if ref.asset_id == page.picture.asset_id)
        lines.append(f"Original artwork {art.asset_id} · SHA-256 {art.content_sha256} · source page {art.source_page}")
    for ref in _sources(page, spec):
        c = ref.citation
        pages = f"{c.page}–{c.page_end}" if c.page_end is not None else str(c.page)
        lines.append(f"Evidence {ref.evidence_id} · {c.section} · p. {pages}")
        if row := ref.annexure_row:
            lines.append(f"Original annexure {row.annexure_id} · {row.table_id} · row {row.row}")
        lines.append(ref.original_statement)
        lines.extend(span for span in ref.source_spans if span != ref.original_statement)
        lines.append("Protected facets " + ", ".join(facet.facet_id for facet in ref.protected_facets))
    # PowerPoint stores notes as paragraphs and may normalize newlines on reopen.
    return "\n".join(lines)


def _description(shape, text: str) -> None:
    shape._element.xpath("./*/p:cNvPr")[0].set("descr", text)


def connector_description(wire) -> str:
    e = wire.edge
    return f"{e.kind} · {e.from_node_id} → {e.to_node_id}"


def color(name: str):
    return getattr(styles, name)


def _draw_block(slide, name: str, block: Block):
    return _text(slide, name, block.box.x, block.box.y, block.box.width, block.box.height,
                 block.text, size=block.size, color=color(block.color), bold=block.bold)


def _draw_page(deck, page: Page, spec: VisualSlideSpec, number: int, count: int,
               artwork: Mapping[str, bytes], *, full_document: bool) -> None:
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    bg = slide.background.fill
    bg.solid()
    bg.fore_color.rgb = styles.WHITE
    _rectangle(slide, _RULE_NAME, RULE_BOX.x, RULE_BOX.y, RULE_BOX.width, RULE_BOX.height, styles.RULE)
    for name, block in page_chrome(page, spec, number, count, full_document=full_document).items():
        _draw_block(slide, name, block)
    if page.layout == TABLE_LAYOUT:
        citations = {(ref.unit_id, ref.evidence_id): ref.citation for ref in _sources(page, spec)}
        draw_native_table(slide, native_table(tuple(card.component for card in page.cards), citations), TOP)
        slide.notes_slide.notes_text_frame.text = page_notes(page, spec)
        return
    native = {}
    for card in page.cards:
        rect = card.box
        component = card.component
        shape = _rectangle(slide, component.component_id, rect.x, rect.y, rect.width, rect.height,
                           CARD_FILLS[card.tone])
        _description(shape, f"{component.kind} · {component.display_label}")
        native[component.component_id] = shape
    for wire in page.wires:
        start, end = native[wire.start_component], native[wire.end_component]
        connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, start.left, start.top, end.left, end.top)
        connector.name = wire.edge.edge_id
        connector.begin_connect(start, wire.start_site)
        connector.end_connect(end, wire.end_site)
        connector.line.color.rgb = styles.RED if wire.edge.kind == "triggers_response" else styles.TEAL
        connector.line.width = Pt(2.2)
        tail = OxmlElement("a:tailEnd")
        tail.set("type", "triangle")
        connector.line._get_or_add_ln().append(tail)
        _description(connector, connector_description(wire))
    for card in page.cards:
        for i, block in enumerate(card.blocks, 1):
            _draw_block(slide, f"{card.component.component_id}/text/{i}", block)
    if page.picture:
        box = page.picture.box
        pic = slide.shapes.add_picture(BytesIO(artwork[page.picture.asset_id]), Inches(box.x), Inches(box.y),
                                      width=Inches(box.width), height=Inches(box.height))
        pic.name = ORIGINAL_PREFIX + page.picture.asset_id
    slide.notes_slide.notes_text_frame.text = page_notes(page, spec)


def render_visual_powerpoint(
    spec: VisualSlideSpec, plan: TeachingUnitPlan, baseline: TeachingUnitPlan, *,
    inventory: SourceVisualInventory | None = None, original_artwork: Mapping[str, bytes] | None = None,
    resolved_plan: "ResolvedVisualPagePlan | None" = None,
) -> VisualRenderResult:
    """Reverify the storyboard, build a static draft, then validate the saved native objects."""
    if spec.validation_status != "verified":
        raise VisualSpecRejected((VisualDiagnostic(
            code="spec_not_verified", message="Submit a VisualSlideSpec carrying the verified state.",
        ),))
    spec = require_verified_visual_spec(validate_visual_slide_spec(spec, plan, baseline, inventory))
    if resolved_plan is None:
        pages = build_render_plan(spec, inventory)
    else:
        from src.ppt_builder.adaptive_visual_layout import validate_resolved_pages

        pages = validate_resolved_pages(resolved_plan, spec, inventory)
    assets = {a.asset_id: a for a in inventory.assets} if inventory else {}
    artwork = original_artwork or {}
    for ref in spec.original_visual_references:
        data = artwork.get(ref.asset_id)
        if data is None:
            raise VisualSpecRejected((VisualDiagnostic(
                code="artwork_missing", message=f"Missing original bytes for {ref.asset_id}.",
            ),))
        if sha256(data).hexdigest() != ref.content_sha256:
            raise VisualSpecRejected((VisualDiagnostic(
                code="artwork_invalid", message="Original artwork bytes do not match the verified digest.", item_id=ref.asset_id,
            ),))
        issue = verify_image(assets[ref.asset_id], Image.from_blob(data))
        if issue:
            raise VisualSpecRejected((VisualDiagnostic(code="artwork_invalid", message=issue, item_id=ref.asset_id),))
    deck = Presentation()
    deck.slide_width = Inches(styles.SLIDE_WIDTH)
    deck.slide_height = Inches(styles.SLIDE_HEIGHT)
    deck.core_properties.title = f"{spec.sop_id} visual training"
    deck.core_properties.subject = spec.review_status
    for i, page in enumerate(pages, 1):
        _draw_page(deck, page, spec, i, len(pages), artwork, full_document=not plan.outside_scope_requirement_ids)
    stream = BytesIO()
    deck.save(stream)
    content = stream.getvalue()
    from src.validation.visual_pptx import validate_visual_powerpoint

    report = validate_visual_powerpoint(content, spec, plan, baseline, inventory=inventory,
                                        resolved_plan=resolved_plan)
    if not report.automated_checks_passed:
        raise VisualSpecRejected(report.diagnostics)
    return VisualRenderResult(content, report)

