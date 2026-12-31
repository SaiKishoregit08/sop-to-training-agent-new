"""Render PowerPoint pages as editable text, shapes, and native tables."""

from io import BytesIO

from pptx.enum.shapes import MSO_SHAPE
from pptx.presentation import Presentation
from pptx.shapes.picture import Picture
from pptx.slide import Slide
from pptx.util import Inches

from src.ppt_builder.layouts import (
    BODY_TOP,
    CELL_MARGIN,
    CONTENT_WIDTH,
    TABLE_HEADER_HEIGHT,
    TRACK_WIDTH,
    Layout,
    Row,
    line_count,
    paginate_rows,
    row_height,
    row_word_count,
)
from src.ppt_builder.styles import (
    AMBER,
    AMBER_RULE,
    INK,
    LEFT,
    LIGHT,
    MUTED,
    NAVY,
    RED,
    RULE,
    SLIDE_WIDTH,
    TEAL,
    WHITE,
    style_text,
)
from src.ppt_builder.validation import ShapeEvidence


def _rectangle(slide: Slide, name: str, x: float, y: float, w: float, h: float, color):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.name = name
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    shape.shadow.inherit = False
    for effect_reference in shape.element.xpath("./p:style/a:effectRef"):
        effect_reference.set("idx", "0")
    return shape


def _text(slide: Slide, name: str, x: float, y: float, w: float, h: float, value: str, **style):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    shape.name = name
    style_text(shape.text_frame, value, **style)
    return shape


def _page(
    deck: Presentation, title: str, label: str, watermark: str, *,
    cover: bool = False, section_start: bool = False,
) -> Slide:
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    if cover:
        _rectangle(slide, "Decoration: cover masthead", 0, 0, SLIDE_WIDTH, 1.43, NAVY)
    else:
        _rectangle(slide, "Decoration: top rule", LEFT, 1.42, CONTENT_WIDTH, 0.018,
                   TEAL if section_start else RULE)
    _text(slide, "Chrome: layout label", LEFT, 0.10, CONTENT_WIDTH, 0.36, label,
          size=11, color=WHITE if cover else TEAL, bold=True)
    title_size = next((size for size in (26, 24, 22, 20)
                       if line_count(title, CONTENT_WIDTH, size, True) <= (1 if size == 26 else 2)), 20)
    _text(slide, "Section_Title" if section_start else "Slide_Title", LEFT, 0.47, CONTENT_WIDTH, 0.94, title,
          size=title_size, color=WHITE if cover else NAVY, bold=True)
    _rectangle(slide, "Decoration: footer rule", LEFT, 6.92, CONTENT_WIDTH, 0.012, RULE)
    _text(slide, "Chrome: footer", LEFT, 7.01, 3.0, 0.36, f"SOP TRAINING  /  {len(deck.slides):02d}",
          size=11, color=MUTED, bold=True)
    if watermark:
        _text(slide, "Chrome: draft banner", LEFT + 3.15, 7.01, 8.9, 0.40, watermark,
              size=12, color=RED, bold=True)
    return slide


def _render_table(slide: Slide, rows: list[Row], layout: Layout, *, top: float = BODY_TOP,
                  header_height: float = TABLE_HEADER_HEIGHT) -> ShapeEvidence | None:
    rows = [row for row in rows if any(cell.strip() for cell in row.cells)]
    if not rows:
        return None
    heights = [header_height, *(row_height(row, layout) for row in rows)]
    frame = slide.shapes.add_table(
        len(heights), len(layout.widths), Inches(LEFT), Inches(top),
        Inches(CONTENT_WIDTH), Inches(sum(heights)),
    )
    frame.name = {
        "table": "Technical_Table", "decision": "Decision_Table", "roles": "Responsibility_Matrix",
    }[layout.kind]
    table = frame.table
    table.first_row = table.horz_banding = False
    for column, width in zip(table.columns, layout.widths, strict=True):
        column.width = Inches(width)
    for index, (cells, height) in enumerate(zip(
        [layout.headers, *(row.cells for row in rows)], heights, strict=True
    )):
        table.rows[index].height = Inches(height)
        for column, value in enumerate(cells):
            cell = table.cell(index, column)
            cell.margin_left = cell.margin_right = Inches(CELL_MARGIN)
            cell.margin_top = cell.margin_bottom = Inches(0.08)
            cell.fill.solid()
            cell.fill.fore_color.rgb = (NAVY if index == 0 else AMBER if layout.kind == "decision" and column == 1
                                       else LIGHT if index % 2 else WHITE)
            cite = index > 0 and layout.kind in {"table", "decision"} and column == len(cells) - 1
            style_text(
                cell.text_frame, value,
                size=13 if index == 0 else 11 if cite else layout.font_size,
                color=WHITE if index == 0 else MUTED if cite else INK,
                bold=index == 0 or (layout.kind == "roles" and column == 0),
                emphasize_lines=index > 0 and (
                    column == 0 or (column == 1 and (layout.kind == "roles" or len(layout.headers) == 3))
                ),
                emphasize_heading=column == 0,
                highlights=rows[index - 1].highlights if index > 0 and column != len(cells) - 1 else (),
            )
    if layout.kind == "decision":
        row_top = top + heights[0]
        for index, height in enumerate(heights[1:], 1):
            arrow = slide.shapes.add_shape(
                MSO_SHAPE.CHEVRON, Inches(LEFT + layout.widths[0] - 0.065), Inches(row_top + height / 2 - 0.06),
                Inches(0.13), Inches(0.12),
            )
            arrow.name = f"Decoration: decision direction {index:02d}"
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = TEAL
            arrow.line.fill.background()
            row_top += height
    return ShapeEvidence(slide, frame, (layout.headers, *(row.cells for row in rows)),
                         ("", *(row.audit for row in rows)))


def _render_column(slide: Slide, rows: list[Row], layout: Layout, left: float) -> list[ShapeEvidence]:
    top = BODY_TOP
    evidence = []
    has_track = layout.kind in {"procedure", "checklist", "timeline"}
    content_left = left + TRACK_WIDTH if has_track else left
    for index, row in enumerate(rows):
        if not any(cell.strip() for cell in row.cells):
            continue
        width = layout.widths[0]
        height = row_height(row, layout)
        number = index + 1
        if layout.warning or layout.kind == "flow":
            name = f"Critical_Warning_{number:02d}" if layout.warning else f"Flow_Node_{number:02d}"
            prohibition = row.cells[0].startswith("Prohibition · ")
            box = _rectangle(slide, name, content_left, top, width, height,
                             AMBER if layout.warning and (prohibition or layout.kind != "safety")
                             else LIGHT)
            if layout.warning:
                _rectangle(slide, f"Critical_Accent_{number:02d}", left - 0.07, top, 0.065, height, AMBER_RULE)
        else:
            box = slide.shapes.add_textbox(Inches(content_left), Inches(top), Inches(width), Inches(height))
            if layout.kind == "procedure":
                box.name = f"Procedure_Step_{number:02d}"
            elif layout.kind == "title" and row.font_size is not None:
                box.name = "Cover_Title"
            else:
                box.name = "Content: requirement"
        if has_track:
            marker = _rectangle(slide, "Decoration: track marker", left + 0.14, top + 0.15, 0.13, 0.13, TEAL)
            if layout.kind == "checklist":
                marker.fill.background()
                marker.line.color.rgb = TEAL
        style_text(
            box.text_frame, row.cells[0], size=row.font_size or layout.font_size,
            color=NAVY if layout.kind == "title" else INK,
            bold=row.font_size is not None, emphasize_lines=row.emphasis,
            highlights=row.highlights, bullet_lines=row.bullet_lines,
        )
        evidence.append(ShapeEvidence(slide, box, (row.cells,), (row.audit,)))
        if index + 1 < len(rows) and layout.kind == "flow":
            arrow = slide.shapes.add_shape(
                MSO_SHAPE.DOWN_ARROW, Inches(left + width / 2 - 0.09), Inches(top + height + 0.035),
                Inches(0.18), Inches(0.18),
            )
            arrow.name = f"Flow_Connector_{number:02d}"
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = TEAL
            arrow.line.fill.background()
            arrow.shadow.inherit = False
        elif index + 1 < len(rows) and not layout.warning:
            _rectangle(slide, "Decoration: row divider", left + 0.13, top + height + 0.04,
                       width - 0.26, 0.012, RULE)
        top += height + layout.gap
    return evidence


def render_pages(
    deck: Presentation, title: str, layout: Layout, rows: list[Row], watermark: str, *,
    section_start: bool = False, lead_in: Row | None = None,
) -> list[ShapeEvidence]:
    lead_layout = Layout("Acceptance introduction")
    reserve = row_height(lead_in, lead_layout) + 0.14 if lead_in is not None else 0
    pages = paginate_rows(rows, layout, first_page_reserve=reserve, first_page_rows=int(lead_in is not None),
                          first_page_words=row_word_count(lead_in) if lead_in else 0, title_words=len(title.split()))
    evidence = []
    for index, page in enumerate(pages, start=1):
        label = layout.label
        if len(pages) > 1:
            label = f"{label}  /  Continuation {index} of {len(pages)}"
        slide = _page(deck, title, label, watermark, cover=layout.kind == "title",
                      section_start=section_start and index == 1)
        intro = lead_in if index == 1 else None
        if intro is not None:
            evidence.extend(_render_column(slide, [intro], lead_layout, LEFT))
        if layout.headers:
            table_ev = _render_table(slide, page, layout, top=BODY_TOP + (reserve if intro is not None else 0))
            if table_ev is not None:
                evidence.append(table_ev)
        else:
            evidence.extend(_render_column(slide, page, layout, LEFT))
        audited_rows = [intro, *page] if intro is not None else page
        audit = list(dict.fromkeys(audit for row in audited_rows for audit in row.audit.splitlines()))
        notes = slide.notes_slide.notes_text_frame if audit else None
        if notes is not None:
            notes.text = "\n".join(audit)
    return evidence


def render_visual(
    deck: Presentation, title: str, image: bytes, size: tuple[int, int], watermark: str,
    *, minimum_dpi: int | None = None, source: str | None = None, label: str = "Source visual",
    full_form: bool = False,
    checklist: tuple[str, ...] = (),
) -> Picture:
    slide = _page(deck, title, label, watermark)
    width, height = size
    side_caption = full_form and (width / height <= 1.15)
    scale = min(CONTENT_WIDTH / width, (5.32 if side_caption else 4.88 if source else 5.18) / height)
    if minimum_dpi is not None:
        # Limit upscaling but keep small artwork large enough to review. The gate
        # reports images that cannot meet the resolution floor at this minimum size.
        scale = min(scale, max(1 / minimum_dpi, 2.5 / max(width, height)))
    display_width, display_height = width * scale, height * scale
    picture_left = (SLIDE_WIDTH - display_width) / 2
    if side_caption and checklist:
        detail_width = CONTENT_WIDTH - display_width - 0.25
        if detail_width >= 4.0:
            detail_y = 2.04
            for detail in checklist:
                height = row_height(Row((detail,)), Layout("Annexure detail", (detail_width,), font_size=15))
                if detail_y + height > 5.95:
                    continue
                if detail_y == 2.04:
                    picture_left = SLIDE_WIDTH - LEFT - display_width
                    _text(slide, "Chrome: annexure teaching label", LEFT, 1.52, detail_width, 0.50,
                          "CHECKLIST CRITERIA · ORIGINAL AT RIGHT", size=12, color=TEAL, bold=True)
                shape = _rectangle(slide, "Annexure teaching detail", LEFT, detail_y, detail_width, height, LIGHT)
                style_text(shape.text_frame, detail, size=15, emphasize_lines=True)
                detail_y += height + 0.10
    if source:
        if side_caption:
            caption_y = 6.00 if picture_left > (SLIDE_WIDTH - display_width) / 2 else 4.99
            _text(slide, "Chrome: visual citation", LEFT, caption_y, picture_left - LEFT - 0.22, 6.81 - caption_y,
                  source, color=MUTED, size=11)
        else:
            _text(slide, "Chrome: visual citation", LEFT, 6.39, CONTENT_WIDTH, 0.50, source, color=MUTED, size=11)
    picture = slide.shapes.add_picture(
        BytesIO(image),
        Inches(picture_left),
        Inches(BODY_TOP),
        Inches(display_width),
        Inches(display_height),
    )
    picture.name = "Content: original source visual"
    return picture
