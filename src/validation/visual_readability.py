"""Measure the saved slide and its optional LibreOffice preview in slide points."""

from dataclasses import dataclass
from math import hypot
import re
from typing import Literal

import pymupdf
from pptx.enum.dml import MSO_FILL
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.core.schemas import StrictContractModel
from src.ppt_builder.layouts import line_count
from src.validation.pptx_render import _normalize
from src.validation.visual_pptx import _hidden

Severity = Literal["BLOCKER", "HIGH", "MEDIUM", "LOW"]
EMU_PER_POINT = 12700


class QualityFinding(StrictContractModel):
    code: str
    severity: Severity
    domain: Literal["source_fidelity", "visual_semantics", "readability", "instructional", "artwork"]
    slide: int | None = None
    object_id: str | None = None
    message: str
    correction: str
    origin: Literal["automatic", "reviewer"] = "automatic"


@dataclass(frozen=True)
class TextLabel:
    name: str
    text: str
    box: pymupdf.Rect
    fonts: tuple[float, ...]
    contrast: float | None
    lines: int
    critical: bool
    ink: tuple[pymupdf.Rect, ...]
    visible: bool


def box(shape) -> pymupdf.Rect:
    return pymupdf.Rect(*(v / EMU_PER_POINT for v in (
        shape.left, shape.top, shape.left + shape.width, shape.top + shape.height,
    )))


def contains(outer: pymupdf.Rect, inner: pymupdf.Rect, tolerance: float = 1.0) -> bool:
    return (outer.x0 - tolerance <= inner.x0 and outer.y0 - tolerance <= inner.y0
            and outer.x1 + tolerance >= inner.x1 and outer.y1 + tolerance >= inner.y1)


def _rgb(color):
    try:
        return tuple(color.rgb)
    except (AttributeError, TypeError, ValueError):
        return None


def solid_rgb(shape):
    fill = getattr(shape, "fill", None)
    return _rgb(fill.fore_color) if fill is not None and fill.type == MSO_FILL.SOLID else None


def _luminance(rgb: tuple[int, int, int]) -> float:
    return sum(weight * (channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4)
               for weight, channel in zip((0.2126, 0.7152, 0.0722), (v / 255 for v in rgb), strict=True))


def _contrast(foreground, background) -> float:
    lower, upper = sorted((_luminance(foreground), _luminance(background)))
    return (upper + 0.05) / (lower + 0.05)


def connector_segment(shape) -> tuple[float, float, float, float]:
    return tuple(v / EMU_PER_POINT for v in (shape.begin_x, shape.begin_y, shape.end_x, shape.end_y))


def segment_crosses_label(segment: tuple, rect: pymupdf.Rect) -> bool:
    """Clip the line against the text interior, excluding nonprinting margins."""
    x0, y0, x1, y1 = segment
    entry, exit_at = 0.0, 1.0
    for a, b, lower, upper in ((x0, x1, rect.x0, rect.x1), (y0, y1, rect.y0, rect.y1)):
        if lower >= upper:
            return False
        if a == b:
            if not lower < a < upper:
                return False
        else:
            start, end = sorted(((lower - a) / (b - a), (upper - a) / (b - a)))
            entry, exit_at = max(entry, start), min(exit_at, end)
            if entry >= exit_at:
                return False
    return (exit_at - entry) * hypot(x1 - x0, y1 - y0) > 3


def _rendered_lines(page: pymupdf.Page | None, canvas: pymupdf.Rect) -> tuple:
    if page is None:
        return ()
    transform = pymupdf.Rect(page.rect).torect(canvas)
    return tuple((pymupdf.Rect(span["bbox"]) * transform, span["text"], span["size"] * transform.d,
                  span["font"], ((span["color"] >> 16) & 255, (span["color"] >> 8) & 255, span["color"] & 255))
                 for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]
                 for line in block.get("lines", ()) for span in line["spans"] if span["text"].strip())


def measure_slide(slide, number: int, canvas: pymupdf.Rect, cards: dict, critical_labels: set[str],
                  page: pymupdf.Page | None) -> tuple[dict, tuple[TextLabel, ...], list[QualityFinding]]:
    shapes = tuple(slide.shapes)
    raw_spans = _rendered_lines(page, canvas)
    inverse = canvas.torect(page.rect) if page is not None else None
    slide_fill = slide.background.fill
    background = _rgb(slide_fill.fore_color) if slide_fill.type == MSO_FILL.SOLID else None
    labels = []
    findings = []

    def flag(code: str, severity: Severity, name: str, message: str, correction: str) -> None:
        findings.append(QualityFinding(code=code, severity=severity, domain="readability", slide=number,
                                       object_id=name, message=message, correction=correction))

    for index, shape in enumerate(shapes):
        if not shape.has_text_frame or not shape.text_frame.text.strip():
            continue
        name, frame, rect = shape.name, shape.text_frame, box(shape)
        owner = cards.get(name.partition("/text/")[0])
        critical = name in critical_labels
        target = "Expand the panel or reflow the complete label at a readable size."
        font_slots = [(p.font, run.font) for p in frame.paragraphs for run in p.runs if run.text.strip()]
        fonts = tuple(float((run.size or base.size).pt) for base, run in font_slots if run.size or base.size)
        colors = tuple(rgb for base, run in font_slots if (rgb := _rgb(run.color) or _rgb(base.color)))
        card_rgb = solid_rgb(owner) if owner is not None else None
        bg = solid_rgb(shape) or card_rgb or background
        inset = pymupdf.Rect(rect.x0 + frame.margin_left / EMU_PER_POINT, rect.y0 + frame.margin_top / EMU_PER_POINT,
                             rect.x1 - frame.margin_right / EMU_PER_POINT, rect.y1 - frame.margin_bottom / EMU_PER_POINT)
        span_matches = [(b, t, size, family, col) for b, t, size, family, col in raw_spans
                        if inset.x0 - 3 <= (b.x0 + b.x1) / 2 <= inset.x1 + 3
                        and inset.y0 - 3 <= (b.y0 + b.y1) / 2 <= inset.y1 + 3]
        ratios = [_contrast(col, bg) for col in (*colors, *(span[-1] for span in span_matches))] if bg else []
        ratio = min(ratios, default=None)
        visible = not _hidden(shape) and contains(canvas, rect, 0.5)
        if not visible:
            flag("hidden_or_off_slide_text", "BLOCKER" if critical else "HIGH", name,
                 "Slide text is hidden or outside the visible canvas.", "Restore the complete label inside the slide.")
        if owner is not None and not contains(box(owner), inset, 1.2):
            flag("text_outside_card", "BLOCKER" if critical else "MEDIUM", name,
                 "The label's text area leaves its allocated card.", target)
        if critical and fonts and min(fonts) < 14:
            flag("tiny_critical_label", "BLOCKER" if min(fonts) < 10 else "HIGH", name,
                 f"An operational label uses {min(fonts):g} pt.", target)
        elif fonts and min(fonts) < 9:
            flag("tiny_supporting_label", "MEDIUM", name,
                 f"A supporting label uses {min(fonts):g} pt.", "Enlarge the label for the intended display.")
        if critical and inset.width < 90 and len(frame.text.split()) >= 8:
            flag("narrow_instruction", "MEDIUM", name, "Instruction text has less than 90 pt of usable width.", target)
        if ratio is not None and ratio < 4.5:
            flag("low_contrast", "BLOCKER" if critical and ratio < 2 else ("HIGH" if critical else "MEDIUM"), name,
                 f"The minimum measured text-to-background contrast is {ratio:.2f}:1.",
                 "Restore a strong text and background contrast in the rendered review copy.")
        if critical and ratio is None:
            flag("contrast_unmeasured", "MEDIUM", name, "The font or background color could not be resolved.",
                 "Check the projected label against its actual background.")

        lines = 0
        used_height = 0.0
        for p in frame.paragraphs:
            size = int(max((r.font.size.pt for r in p.runs if r.font.size), default=p.font.size.pt if p.font.size else 16))
            # Use the production Arial/Liberation Sans measuring helper with the actual available width.
            count = line_count(p.text, inset.width / 72 + 0.26, size, bool(p.font.bold))
            spacing = p.line_spacing
            advance = spacing.pt if hasattr(spacing, "pt") else (size + 4) * (spacing if spacing else 1)
            used_height += count * advance
            lines += count
        if used_height > inset.height + 3:
            flag("text_overflow", "BLOCKER" if critical else "HIGH", name,
                 f"Measured wrapping needs about {used_height:.0f} pt in a {inset.height:.0f} pt text area.", target)
        if critical and len(frame.text.split()) > 28 and lines >= 4:
            flag("long_text_block", "MEDIUM", name, "A continuous operational label occupies four or more lines.",
                 "Review a wider card or source-preserving line breaks at a natural boundary.")

        # Match text within its allocated box, so the same phrase elsewhere cannot satisfy this check.
        if page is not None:
            local = pymupdf.Rect(rect.x0 - 2, rect.y0 - 2, rect.x1 + 2, rect.y1 + 2) * inverse
            rendered = _normalize(page.get_textbox(local)).casefold()
            missing = any(_normalize(p.text).casefold() not in rendered for p in frame.paragraphs if p.text.strip())
            if missing:
                flag("rendered_label_missing", "BLOCKER" if critical else "HIGH", name,
                     "The LibreOffice PDF omits some text in the saved label's location.",
                     "Inspect the exported slide and restore complete visible wording at this location.")
                visible = False

        ink = tuple(s[0] for s in span_matches)
        # Use line ink when rendering is available. An inset text area is a conservative native-only proxy.
        hit_area = ink or (pymupdf.Rect(inset.x0, inset.y0, inset.x1,
                                       min(inset.y1, inset.y0 + max(used_height, 8))),)
        for foreground in shapes[index + 1:]:
            if _hidden(foreground) or (foreground.shape_type != MSO_SHAPE_TYPE.PICTURE and solid_rgb(foreground) is None):
                continue
            if any((box(foreground) & glyph).get_area() > min(16, glyph.get_area() * 0.15) for glyph in hit_area):
                flag("covered_text", "BLOCKER" if critical else "HIGH", name,
                     "An opaque foreground object covers the label's occupied area.", "Move the overlay behind the training label.")
                visible = False
                break
        labels.append(TextLabel(name, frame.text, inset, fonts, ratio, lines, critical, hit_area, visible))

    for i, first in enumerate(labels):
        for second in labels[i + 1:]:
            if any((a & b).get_area() > 0.18 * min(a.get_area(), b.get_area()) and (a & b).height > 4
                   for a in first.ink for b in second.ink):
                flag("overlapping_labels", "BLOCKER" if first.critical or second.critical else "HIGH", second.name,
                     "Two label interiors occupy the same readable area.", "Separate the text blocks while retaining their association.")

    for wire in (s for s in shapes if s.shape_type == MSO_SHAPE_TYPE.LINE and not _hidden(s)):
        segment = connector_segment(wire)
        for label in (item for item in labels if item.critical):
            if any(segment_crosses_label(segment, glyph) for glyph in label.ink):
                flag("connector_crosses_text", "BLOCKER", wire.name,
                     f"The visible line intersects critical label {label.name}.",
                     "Route the connector through an empty gutter without changing its evidence-backed endpoints.")

    body = [label for label in labels if "/text/" in label.name]
    body_spans = [(r, t, size, family) for r, t, size, family, _ in raw_spans
                  if any(r in label.box + (-3, -3, 3, 3) for label in body)]
    text = "\n".join(label.text for label in body)
    fonts = [pt for label in body if label.critical for pt in label.fonts]
    boxes = [box(card) for card in cards.values()]
    return {
        "body_words": len(text.split()),
        "max_sentence_words": max((len(part.split()) for part in re.split(r"(?<=[.!?])\s+|\n", text)), default=0),
        "min_critical_font_pt": min(fonts, default=None),
        "min_column_text_width_pt": round(min((label.box.width for label in body if label.critical), default=0), 1),
        "min_body_contrast": round(min((label.contrast for label in body if label.contrast is not None), default=0), 2),
        "max_wrapped_lines_per_box_estimate": max((label.lines for label in body), default=0),
        "rendered_fonts": sorted({family for _, _, _, family in body_spans}),
        "min_rendered_body_font_pt": round(min((size for _, _, size, _ in body_spans), default=0), 1) if body_spans else None,
        "card_bottom_space_pt": round(canvas.y1 - max((r.y1 for r in boxes), default=canvas.y1), 1),
        "projected_size_assessed": False,
    }, tuple(labels), findings
