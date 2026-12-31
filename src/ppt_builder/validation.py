"""Validate editable PowerPoint text, table mapping, and physical layout."""

from dataclasses import dataclass
from typing import Any, Literal

from PIL import Image as PillowImage
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.presentation import Presentation
from pptx.slide import Slide

from src.core.schemas import StrictContractModel
from src.ppt_builder.layouts import line_count, line_height
from src.ppt_builder.styles import LEFT

_EMU_PER_INCH = 914400
_MIN_FONT_PT = 11
_TOLERANCE = 9144  # 0.01 inch


@dataclass(frozen=True)
class ShapeEvidence:
    slide: Slide
    shape: Any
    cells: tuple[tuple[str, ...], ...]
    audits: tuple[str, ...] = ()


class LayoutIssue(StrictContractModel):
    slide: int
    element: str
    code: str
    severity: Literal["error", "review"]


class LayoutReport(StrictContractModel):
    passed: bool
    issues: list[LayoutIssue]
    manual_review: list[str]


def _overlaps(left, right) -> bool:
    return (
        min(left.left + left.width, right.left + right.width) - max(left.left, right.left) > _TOLERANCE
        and min(left.top + left.height, right.top + right.height) - max(left.top, right.top) > _TOLERANCE
    )


def _frame_issues(frame, width: int, height: int) -> set[str]:
    codes = set()
    estimated_height = (frame.margin_top + frame.margin_bottom) / _EMU_PER_INCH
    for paragraph in frame.paragraphs:
        if paragraph.font.size is None:
            codes.add("FONT_SIZE_REQUIRES_REVIEW")
            continue
        size = int(paragraph.font.size.pt)
        if paragraph.text and size < _MIN_FONT_PT:
            codes.add("SMALL_FONT")
        estimated_height += line_count(
            paragraph.text, width / _EMU_PER_INCH, size, bool(paragraph.font.bold),
        ) * line_height(size)
    if estimated_height > (height + _TOLERANCE) / _EMU_PER_INCH:
        codes.add("ESTIMATED_TEXT_OVERFLOW")
    return codes


def validate_layout(
    deck: Presentation, evidence: list[ShapeEvidence], audit_refs: set[str],
) -> LayoutReport:
    issues: list[LayoutIssue] = []
    slide_numbers = {slide.slide_id: number for number, slide in enumerate(deck.slides, start=1)}
    evidence_shapes = {(item.slide.slide_id, item.shape.shape_id) for item in evidence}
    seen_audit_refs = set()
    has_images = False

    def flag(number: int, name: str, code: str, severity: Literal["error", "review"] = "error") -> None:
        issues.append(LayoutIssue(slide=number, element=name, code=code, severity=severity))

    for item in evidence:
        shape = item.shape
        actual = (
            tuple(tuple(cell.text for cell in row.cells) for row in shape.table.rows)
            if shape.has_table else ((shape.text_frame.text,),)
        )
        if actual != item.cells:
            flag(slide_numbers[item.slide.slide_id], shape.name, "CONTENT_OR_TABLE_MAPPING")

    for number, slide in enumerate(deck.slides, start=1):
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            seen_audit_refs.update(slide.notes_slide.notes_text_frame.text.splitlines())
        occupied = []
        for shape in slide.shapes:
            if (shape.left < -_TOLERANCE or shape.top < -_TOLERANCE
                    or shape.left + shape.width > deck.slide_width + _TOLERANCE
                    or shape.top + shape.height > deck.slide_height + _TOLERANCE):
                flag(number, shape.name, "OUTSIDE_SLIDE")
            if shape.name.startswith("Decoration:"):
                continue
            for other in occupied:
                if _overlaps(shape, other):
                    flag(number, f"{other.name} / {shape.name}", "SHAPE_OVERLAP")
            occupied.append(shape)
            if ((slide.slide_id, shape.shape_id) in evidence_shapes or shape.shape_type == MSO_SHAPE_TYPE.PICTURE) and (
                shape.left < LEFT * _EMU_PER_INCH - _TOLERANCE
                or shape.left + shape.width > deck.slide_width - LEFT * _EMU_PER_INCH + _TOLERANCE
            ):
                flag(number, shape.name, "CONTENT_MARGIN")
            if shape.has_text_frame and shape.text_frame.text:
                for code in sorted(_frame_issues(shape.text_frame, shape.width, shape.height)):
                    flag(number, shape.name, code, "review")
            if shape.has_table:
                for row_index, row in enumerate(shape.table.rows):
                    for col_index, (cell, column) in enumerate(zip(row.cells, shape.table.columns, strict=True)):
                        for code in sorted(_frame_issues(cell.text_frame, column.width, row.height)):
                            flag(number, f"Table row {row_index + 1}, column {col_index + 1}", code, "review")
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                has_images = True
                try:
                    image_width, image_height = shape.image.size
                except (OSError, ValueError, SyntaxError, PillowImage.DecompressionBombError):
                    flag(number, shape.name, "IMAGE_UNREADABLE")
                    continue
                if (abs((shape.width / shape.height) / (image_width / image_height) - 1) > 0.001
                        or any((shape.crop_top, shape.crop_bottom, shape.crop_left, shape.crop_right))):
                    flag(number, shape.name, "IMAGE_DISTORTED_OR_CROPPED")
    for ref in sorted(audit_refs - seen_audit_refs):
        flag(0, ref, "MISSING_REQUIREMENT_AUDIT")
    review = ["Confirm font fit in the target PowerPoint renderer."]
    if has_images:
        review.append("Review the smallest original image labels at the intended display size.")
    return LayoutReport(
        passed=not any(issue.severity == "error" for issue in issues), issues=issues, manual_review=review,
    )
