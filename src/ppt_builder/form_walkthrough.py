"""Opt-in form references and walkthroughs built from verified First Stage assets."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

from pptx import Presentation
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_SHAPE_TYPE
from pptx.util import Inches, Pt

from src.core.form_regions import ExtractedFormRegion, FormExcerpt
from src.ppt_builder import styles
from src.ppt_builder.visual_deck_layout import BOTTOM, TOP, WIDTH, Block, Rect, block_height
from src.ppt_builder.visual_rendering import ORIGINAL_PREFIX, _draw_block
from src.validation.traceability_gate import enforce_no_question_rule


class FormLayoutError(ValueError):
    """Keep the source reference when the verified view cannot safely fit."""


@dataclass(frozen=True)
class FormPicture:
    name: str
    box: Rect
    source: FormExcerpt
    data: bytes


@dataclass(frozen=True)
class FormPage:
    regions: tuple[ExtractedFormRegion, ...]
    labels: dict[str, Block]
    pictures: tuple[FormPicture, ...]


@dataclass(frozen=True)
class FormReference:
    slide: int
    labels: dict[str, Block]
    outlines: dict[str, Rect]


def _block(text: str, x: float, y: float, width: float, size: int, ink: str = "NAVY", bold: bool = True) -> Block:
    return Block(text, Rect(x, y, width, block_height(text, width, size, bold)), size, ink, bold)


def _picture(name: str, y: float, excerpt: FormExcerpt, data: bytes) -> FormPicture:
    return FormPicture(name, Rect(styles.LEFT, y, WIDTH, WIDTH * excerpt.height_px / excerpt.width_px), excerpt, data)


def apparent_font(picture: FormPicture) -> float:
    b = picture.source.bbox
    return picture.source.min_source_font_pt * min(picture.box.width * 72 / (b[2] - b[0]),
                                                  picture.box.height * 72 / (b[3] - b[1]))


def _page(regions: tuple[ExtractedFormRegion, ...]) -> FormPage:
    first = regions[0]
    v = first.verified
    rows = ", ".join(str(item.verified.request.row) for item in regions)
    source = f"{v.sop_id} / ORIGINAL CHECKLIST EXCERPTS"
    title = f"{v.request.form_id} · Checklist walkthrough"
    labels = {
        "Form: kind": _block(source, styles.LEFT, 0.20, WIDTH, 11, "TEAL"),
        "Form: title": _block(title, styles.LEFT, 0.61, WIDTH, 28),
        "Form: source": _block(f"{v.source.section} · p. {v.request.page} · {v.request.table_id} · rows {rows}",
                               styles.LEFT, 6.97, 8.6, 11, "MUTED", False),
        "Form: review": _block("REVIEW REQUIRED", 9.50, 6.97, 3.05, 12, "RED"),
        "Form: header label": _block("Original column headings", styles.LEFT, TOP - 0.07, WIDTH, 13, "TEAL"),
    }
    header = _picture("Form: original column headings", TOP + 0.30, v.header, first.header_png)
    pictures = [header]
    y = header.box.y + header.box.height + 0.07
    for item in regions:
        w = item.verified
        row = w.request.row
        heading = _block(f"Row {row} · {w.activity}", styles.LEFT, y, WIDTH, 18)
        labels[f"Form: row {row} activity"] = heading
        image = _picture(f"Form: row {row} source pixels", y + heading.box.height - 0.04, w.excerpt, item.row_png)
        pictures.append(image)
        value = _block(f"Checklist criterion · {w.criterion}", styles.LEFT,
                       image.box.y + image.box.height + 0.04, WIDTH, 20, "TEAL")
        labels[f"Form: row {row} criterion"] = value
        y = value.box.y + value.box.height + 0.06
    if y - 0.06 > BOTTOM or any(apparent_font(picture) < 16 for picture in pictures):
        raise FormLayoutError("Original form text would be below 16 pt equivalent or exceed the teaching slide.")
    if labels["Form: source"].box.y + labels["Form: source"].box.height > styles.SLIDE_HEIGHT:
        raise FormLayoutError("The full source attribution does not fit in the reference footer.")
    enforce_no_question_rule("\n".join(label.text for label in labels.values()))
    return FormPage(regions, labels, tuple(pictures))


def compose_form_pages(groups: tuple[tuple[ExtractedFormRegion, ...], ...]) -> tuple[FormPage, ...]:
    """Try at most two complete rows per page and retain a readable single-row fallback."""
    if not groups or not all(groups):
        raise FormLayoutError("Select at least one complete, verified row group.")
    pages = []
    seen = set()
    for group in groups:
        origin = group[0].verified
        for item in group:
            v = item.verified
            key = (v.source_sha256, v.request.form_id, v.request.page, v.request.table_id, v.request.row)
            if (key in seen or v.source_sha256 != origin.source_sha256 or v.sop_id != origin.sop_id
                    or v.source != origin.source or v.request.form_id != origin.request.form_id
                    or v.request.table_id != origin.request.table_id or v.header != origin.header
                    or v.request.original_asset_id != origin.request.original_asset_id):
                raise FormLayoutError("Form row groups must share one verified table, source and set of column headings.")
            if (sha256(item.header_png).hexdigest() != v.header.sha256 or sha256(item.row_png).hexdigest() != v.excerpt.sha256):
                raise FormLayoutError("Source excerpts do not match their verified checksums.")
            seen.add(key)
        cursor = 0
        while cursor < len(group):
            combined = group[cursor:cursor + 2]
            try:
                page = _page(combined)
            except FormLayoutError:
                page = _page(combined[:1])
            pages.append(page)
            cursor += len(page.regions)
    return tuple(pages)


def reference_highlights(deck, pages: tuple[FormPage, ...]) -> tuple[FormReference, ...]:
    """Map source row boxes onto the full original without altering any image pixels."""
    selections = {}
    for page in pages:
        for item in page.regions:
            v = item.verified
            selections.setdefault(v.request.original_asset_id, []).append(v)

    references = []
    for asset_id, regions in selections.items():
        pictures = [(n, shape) for n, slide in enumerate(deck.slides, 1) for shape in slide.shapes
                    if shape.name == ORIGINAL_PREFIX + asset_id and shape.shape_type == MSO_SHAPE_TYPE.PICTURE]
        if len(pictures) != 1 or sha256(pictures[0][1].image.blob).hexdigest() != regions[0].original_sha256:
            raise FormLayoutError("The complete byte-verified source form must be present exactly once.")
        number, picture = pictures[0]
        left, top, w, h = (v / 914400 for v in (picture.left, picture.top, picture.width, picture.height))
        source = regions[0].original_bbox
        sx, sy = w / (source[2] - source[0]), h / (source[3] - source[1])
        outlines = {f"Form: locate row {v.request.row}": Rect(left + (v.excerpt.bbox[0] - source[0]) * sx,
                    top + (v.excerpt.bbox[1] - source[1]) * sy, (v.excerpt.bbox[2] - v.excerpt.bbox[0]) * sx,
                    (v.excerpt.bbox[3] - v.excerpt.bbox[1]) * sy) for v in regions}
        rows = ", ".join(str(v.request.row) for v in sorted(regions, key=lambda item: item.request.row))
        label_width = left - styles.LEFT - 0.20
        labels = {}
        if label_width >= 2.4:
            labels["Form: complete reference role"] = _block("Complete original", styles.LEFT, 2.05, label_width, 20)
            labels["Form: highlighted rows"] = _block(f"Highlighted rows\n{rows}", styles.LEFT, 2.72, label_width, 17, "TEAL")
            labels["Form: teaching views pointer"] = _block("Enlarged walkthroughs follow.", styles.LEFT, 3.58,
                                                            label_width, 16, "INK", False)
        references.append(FormReference(number, labels, outlines))
    return tuple(references)


def form_notes(page: FormPage) -> str:
    lines = ["REVIEW REQUIRED", "Source form walkthrough"]
    for item in page.regions:
        v = item.verified
        lines.extend((f"{v.sop_id} · original PDF SHA-256 {v.source_sha256}",
                      f"{v.source.section} · p. {v.request.page} · {v.request.table_id} · row {v.request.row}",
                      f"Original {v.request.original_asset_id} · {v.original_sha256}",
                      f"Column headings {v.header.bbox} · {v.header.sha256}",
                      f"Complete row {v.excerpt.bbox} · {v.excerpt.sha256}", v.activity, v.criterion))
    return "\n".join(lines)


def render_form_walkthrough(content: bytes, groups: tuple[tuple[ExtractedFormRegion, ...], ...]) -> bytes:
    deck = Presentation(BytesIO(content))
    if deck.core_properties.subject != "REVIEW REQUIRED":
        raise FormLayoutError("Only a REVIEW REQUIRED source deck may receive form teaching pages.")
    pages = compose_form_pages(groups)
    for reference in reference_highlights(deck, pages):
        slide = deck.slides[reference.slide - 1]
        for name, label in reference.labels.items():
            _draw_block(slide, name, label)
        for name, r in reference.outlines.items():
            shape = slide.shapes.add_shape(MSO_AUTO_SHAPE_TYPE.RECTANGLE, Inches(r.x), Inches(r.y),
                                           Inches(r.width), Inches(r.height))
            shape.name = name
            shape.fill.background()
            shape.line.color.rgb = styles.TEAL
            shape.line.width = Pt(1.1)
            shape._element.xpath("./p:style/a:effectRef")[0].set("idx", "0")
    for page in pages:
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = styles.WHITE
        for name, label in page.labels.items():
            _draw_block(slide, name, label)
        for picture in page.pictures:
            r = picture.box
            shape = slide.shapes.add_picture(BytesIO(picture.data), Inches(r.x), Inches(r.y),
                                             width=Inches(r.width), height=Inches(r.height))
            shape.name = picture.name
        slide.notes_slide.notes_text_frame.text = form_notes(page)
    output = BytesIO()
    deck.save(output)
    return output.getvalue()
