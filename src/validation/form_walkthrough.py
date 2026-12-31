"""Independently reopen the saved form supplement and verify original PDF bindings."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

import pymupdf
from PIL import Image, ImageChops, ImageFilter
from pptx import Presentation
from pptx.enum.dml import MSO_FILL
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_SHAPE_TYPE
from pptx.util import Pt

from src.core.form_regions import ExtractedFormRegion, VerifiedFormRegion
from src.core.schemas import StrictContractModel
from src.ppt_builder import styles
from src.ppt_builder.form_walkthrough import (
    FormLayoutError, FormPicture, apparent_font, compose_form_pages, form_notes, reference_highlights,
)
from src.ppt_builder.visual_rendering import ORIGINAL_PREFIX
from src.validation.traceability_gate import TraceabilityGateError, enforce_no_question_rule
from src.validation.visual_pptx import _at, _hidden, _locked, _rgb, _style_matches
from src.validation.visual_readability import EMU_PER_POINT, QualityFinding, box, measure_slide


class FormWalkthroughReport(StrictContractModel):
    review_status: str = "REVIEW REQUIRED"
    classroom_projection: str = "not_assessed"
    passed: bool
    baseline_slides: int
    supplement_slides: int
    rows: tuple[dict, ...]
    findings: tuple[QualityFinding, ...]


@dataclass(frozen=True)
class CheckedFormWalkthrough:
    report: FormWalkthroughReport
    baseline_view: bytes


def _read_preview(pdf: pymupdf.Document | None, index: int):
    return pdf[index - 1] if pdf is not None and len(pdf) >= index else None


def _read_base_view(deck, count: int) -> bytes:
    for entry in list(deck.slides._sldIdLst)[count:]:
        deck.part.drop_rel(entry.rId)
        deck.slides._sldIdLst.remove(entry)
    output = BytesIO()
    deck.save(output)
    return output.getvalue()


def _regions_match(submitted: tuple[VerifiedFormRegion, ...], trusted: tuple[VerifiedFormRegion, ...], flag) -> None:
    if len(submitted) != len(trusted):
        flag("row_coverage", "The submitted crosswalk must contain every reviewed form row exactly once.",
             "Regenerate the complete crosswalk from the verified source PDF.")
        return
    for actual, source in zip(submitted, trusted, strict=True):
        item = f"{source.request.form_id} row {source.request.row}"
        explained = False
        for changed, code, message in (
            ((actual.sop_id, actual.source_sha256, actual.original_sha256) != (
                source.sop_id, source.source_sha256, source.original_sha256), "unverified_source", "SOP revision or original digest changed."),
            ((actual.request.page, actual.source.page) != (source.request.page, source.source.page),
             "source_page", "The excerpt no longer names the authoritative PDF page."),
            ((actual.request.table_id, actual.request.row) != (source.request.table_id, source.request.row),
             "source_row", "The excerpt row or table identifier changed."),
            ((actual.request.form_id, actual.request.original_asset_id) != (source.request.form_id, source.request.original_asset_id),
             "source_form", "The form identity or complete original artwork changed."),
            ((actual.table_bbox, actual.header.bbox, actual.excerpt.bbox, actual.original_bbox) != (
                source.table_bbox, source.header.bbox, source.excerpt.bbox, source.original_bbox),
             "source_coordinates", "The selected coordinates would clip or substitute verified context."),
            ((actual.column_labels, actual.row_cells, actual.activity, actual.criterion) != (
                source.column_labels, source.row_cells, source.activity, source.criterion),
             "source_cell_content", "A verified source label, value or condition changed."),
        ):
            if changed:
                explained = True
                flag(code, message, "Re-extract the full row from the independently verified original PDF.", object_id=item)
        if actual != source and not explained:
            flag("source_region_binding", "The region checksum, coordinates provenance or citation changed.",
                 "Restore the crosswalk regenerated during independent source verification.", object_id=item)


def _rendered_ink_match(page: pymupdf.Page, shape, data: bytes) -> float:
    """Compare visible dark pixels after LibreOffice rasterization and scale conversion."""
    rect = box(shape)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), clip=rect, alpha=False)
    current = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
    with Image.open(BytesIO(data)) as image:
        expected = image.convert("L").resize(current.size, Image.Resampling.LANCZOS)
    first, second = [img.point(lambda v: 255 if v < 150 else 0, mode="1") for img in (current, expected)]
    # A small tolerance is needed for renderer antialiasing and fractional slide points.
    padded_first = first.convert("L").filter(ImageFilter.MaxFilter(5)).convert("1")
    padded_second = second.convert("L").filter(ImageFilter.MaxFilter(5)).convert("1")
    matched = ImageChops.logical_and(first, padded_second).histogram()[255]
    reverse = ImageChops.logical_and(second, padded_first).histogram()[255]
    return min(matched / max(1, first.histogram()[255]), reverse / max(1, second.histogram()[255]))


def _actual_picture(shape, expected: FormPicture, number: int, preview, flag) -> dict:
    object_id = expected.name
    if shape is None or shape.shape_type != MSO_SHAPE_TYPE.PICTURE:
        flag("excerpt_missing", "The complete row or header excerpt is missing.", "Restore the verified source excerpt.",
             number, object_id)
        return {"name": object_id, "present": False}
    actual = sha256(shape.image.blob).hexdigest()
    if actual != expected.source.sha256:
        flag("excerpt_bytes", "The saved picture bytes differ from the new original-PDF extraction.",
             "Restore the checksum-verified PNG from the correct source row.", number, object_id)
    width, height = shape.image.size
    cropped = any((shape.crop_left, shape.crop_right, shape.crop_top, shape.crop_bottom))
    if cropped or shape.height <= 0 or abs((shape.width / shape.height) / (width / height) - 1) > 0.001:
        flag("excerpt_crop", "The excerpt was cropped or distorted inside PowerPoint.",
             "Use the complete source row image with its native aspect ratio.", number, object_id)
    if not _at(shape, expected.box):
        flag("excerpt_geometry", "The saved excerpt was moved or resized outside its checked allocation.",
             "Restore the verified readable placement.", number, object_id)
    ratio = min(shape.width / (expected.box.width * 914400), shape.height / (expected.box.height * 914400))
    font = apparent_font(expected) * ratio
    if font < 15.99:
        flag("excerpt_unreadable", "The saved zoom shows source text below 16 pt equivalent.",
             "Use the full-width teaching view or continue on a separate slide.", number, object_id)
    score = None
    if preview is not None and not _hidden(shape) and box(shape) in preview.rect and not cropped:
        score = _rendered_ink_match(preview, shape, expected.data)
        if score < 0.80:
            flag("excerpt_rendering", "The rendered row does not visibly match the verified source excerpt.",
                 "Inspect the overlay, crop and font rendering at the slide's displayed scale.", number, object_id)
    return {"name": object_id, "present": True, "sha256": actual,
            "applicable_source_text_pt": round(font, 2), "preview_ink_match": round(score, 3) if score is not None else None}


def validate_form_walkthrough(content: bytes, baseline_content: bytes, groups: tuple[tuple[ExtractedFormRegion, ...], ...],
                              submitted: tuple[VerifiedFormRegion, ...], rendered_pdf: bytes | None = None) -> CheckedFormWalkthrough:
    """Validate the exact form suffix, original locator, and normalized baseline view."""
    findings: list[QualityFinding] = []

    def flag(code, message, correction, slide=None, object_id=None):
        findings.append(QualityFinding(code=code, severity="BLOCKER", domain="artwork", slide=slide,
                                       object_id=object_id, message=message, correction=correction))

    _regions_match(submitted, tuple(item.verified for group in groups for item in group), flag)
    deck, base = Presentation(BytesIO(content)), Presentation(BytesIO(baseline_content))
    # python-pptx can materialize a text frame while measuring an empty native shape.
    # Keep preview inspection separate from the original-slide XML comparison.
    preview_deck = Presentation(BytesIO(content)) if rendered_pdf is not None else None
    baseline_count = len(base.slides)
    row_results = []
    if deck.core_properties.subject != "REVIEW REQUIRED" or deck.core_properties.subject != base.core_properties.subject:
        flag("review_status", "The saved deck changed its review disposition.", "Restore REVIEW REQUIRED.")
    if (deck.slide_width, deck.slide_height) != (base.slide_width, base.slide_height):
        flag("slide_dimensions", "The pilot slide canvas changed.", "Restore the verified original slide canvas.")
    try:
        pages = compose_form_pages(groups)
        references = {ref.slide: ref for ref in reference_highlights(base, pages)}
    except FormLayoutError as exc:
        flag("missing_complete_form", str(exc), "Keep the complete source reference and verify the requested form scope.")
        return CheckedFormWalkthrough(FormWalkthroughReport(passed=False, baseline_slides=baseline_count,
                                      supplement_slides=0, rows=(), findings=tuple(findings)), b"")
    if len(deck.slides) != baseline_count + len(pages):
        flag("slide_coverage", "The complete original deck and its authorized walkthrough pages are required.",
             "Restore the missing original or remove unsupported pages.")
    with pymupdf.open(stream=rendered_pdf, filetype="pdf") if rendered_pdf is not None else pymupdf.open() as pdf:
        if rendered_pdf is not None and len(pdf) != len(deck.slides):
            flag("preview_slide_count", "The rendered preview does not match the improved PPTX page count.",
                 "Render the exact candidate file again with LibreOffice.")
        for number, slide in enumerate(deck.slides, 1):
            if slide._element.get("show") in {"0", "false"}:
                flag("hidden_slide", "A required slide was hidden.", "Restore the visible slide.", number)
            names = {s.name: s for s in slide.shapes}
            if len(names) != len(slide.shapes):
                flag("duplicate_shape", "Multiple saved shapes have the same source-role identifier.",
                     "Restore unique source-bound shape identities.", number)
            reference = references.get(number)
            page = pages[number - baseline_count - 1] if baseline_count < number <= baseline_count + len(pages) else None
            if reference is None and page is None:
                continue
            labels = reference.labels if reference else page.labels
            allowed = set(labels) | (set(reference.outlines) if reference else {p.name for p in page.pictures})
            overlay = {key for key in names if key.startswith("Form: ")} if reference else set(names)
            if overlay != allowed:
                flag("unsupported_form_object", "The form view contains a missing or unsupported annotation, label or source image.",
                     "Keep only the verified exact row, column header and source-linked labels.", number)
            for name in sorted(overlay):
                shape = names[name]
                if _hidden(shape) or _locked(shape) or abs(shape.rotation) > 0.01:
                    flag("hidden_form_content", "A form label or excerpt was hidden, locked or rotated.",
                         "Restore editable labels and visible source images.", number, name)
            for key, label in labels.items():
                shape = names.get(key)
                unchanged = shape is not None and shape.shape_type == MSO_SHAPE_TYPE.TEXT_BOX and shape.text == label.text
                if not unchanged:
                    flag("form_citation" if key == "Form: source" else "form_label", "A verified editable label is missing or changed.",
                         "Restore the exact form label, row wording, criterion or citation.", number, key)
                elif not _at(shape, label.box) or not _style_matches(shape, label):
                    flag("form_label_geometry", "A source-linked label changed its placement or readable style.",
                         "Restore the verified visible formatting and geometry.", number, key)
            if reference:
                preview = _read_preview(pdf, number) if rendered_pdf is not None else None
                if preview is not None:
                    canvas = pymupdf.Rect(0, 0, deck.slide_width / EMU_PER_POINT, deck.slide_height / EMU_PER_POINT)
                    _, _, problems = measure_slide(preview_deck.slides[number - 1], number, canvas, {},
                                                   set(reference.labels), preview)
                    findings.extend(issue for issue in problems if issue.severity in {"BLOCKER", "HIGH"})
                for key, rect in reference.outlines.items():
                    shape = names.get(key)
                    if (shape is None or shape.shape_type != MSO_SHAPE_TYPE.AUTO_SHAPE
                            or shape.auto_shape_type != MSO_AUTO_SHAPE_TYPE.RECTANGLE or not _at(shape, rect)
                            or shape.fill.type != MSO_FILL.BACKGROUND or shape.line.fill.type != MSO_FILL.SOLID
                            or not _rgb(shape.line.color, styles.TEAL) or shape.line.width != Pt(1.1)
                            or shape._element.xpath("./p:style/a:effectRef/@idx") != ["0"]
                            or shape._element.xpath("./p:spPr/a:effectLst/* | ./p:spPr/a:effectDag")):
                        flag("misleading_highlight", "A locator highlight no longer frames its verified complete source row.",
                             "Rebuild the outline from the original image and exact PDF row coordinates.", number, key)
                for name in overlay:
                    shape = names[name]
                    shape._element.getparent().remove(shape._element)
                continue
            preview = _read_preview(pdf, number) if rendered_pdf is not None else None
            try:
                enforce_no_question_rule("\n".join(s.text for s in slide.shapes if s.has_text_frame))
            except TraceabilityGateError as exc:
                flag("no_question", str(exc), "Retain the source form and remove unsupported learner prompts.", number)
            canvas = pymupdf.Rect(0, 0, deck.slide_width / EMU_PER_POINT, deck.slide_height / EMU_PER_POINT)
            operational = {name for name in labels if name.startswith("Form: row ")}
            _, _, problems = measure_slide(slide, number, canvas, {}, operational, preview)
            findings.extend(issue for issue in problems if issue.severity in {"BLOCKER", "HIGH"})
            pics = tuple(_actual_picture(names.get(p.name), p, number, preview, flag) for p in page.pictures)
            row_results.append({"slide": number, "rows": [r.verified.request.row for r in page.regions], "pictures": pics})
            if (not slide.has_notes_slide or slide.notes_slide.notes_text_frame.text != form_notes(page)):
                flag("form_source_notes", "Precise row coordinates, digests or review notes changed.",
                     "Rebuild the source-linked audit notes for this walkthrough.", number)

    for n, (candidate, original) in enumerate(zip(deck.slides, base.slides), 1):
        if candidate._element.xml != original._element.xml:
            flag("baseline_slide_changed", "Existing instructional or original-reference slide XML changed.",
                 "Start with the verified Phase 10D slide and add only the validated source locator.", n)
        expected_images = {s.name: sha256(s.image.blob).hexdigest() for s in original.shapes
                           if s.shape_type == MSO_SHAPE_TYPE.PICTURE}
        actual_images = {s.name: sha256(s.image.blob).hexdigest() for s in candidate.shapes
                         if s.shape_type == MSO_SHAPE_TYPE.PICTURE}
        if expected_images != actual_images:
            flag("missing_complete_form", "An authoritative original picture was removed or its bytes changed.",
                 "Restore the complete byte-verified original artwork.", n)
    return CheckedFormWalkthrough(FormWalkthroughReport(passed=not findings, baseline_slides=baseline_count,
                                  supplement_slides=len(pages), rows=tuple(row_results), findings=tuple(findings)),
                                  _read_base_view(deck, baseline_count))
