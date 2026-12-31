"""Extract high-resolution form rows at the existing SOP PDF boundary."""

from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import pymupdf

from src.core.form_regions import ExtractedFormRegion, FormExcerpt, FormRowRequest, VerifiedFormRegion
from src.core.schemas import IntermediateJSONPackage
from src.core.source_visuals import SourceVisualInventory, valid_box
from src.ingestion.parser import collect_annexure_criteria, parse_sop_pdf_with_pdf_reader
from src.validation.source_grounding_gate import validate_source_grounding


class FormRegionError(ValueError):
    """A source row cannot safely become an independent teaching view."""


_CONTEXT_CUE = re.compile(
    r"\b(?:only|except|unless|must|shall|required|before|after|whenever|otherwise|do not|until|provided that)\b", re.I,
)
_FOOTNOTE_CUE = re.compile(r"[*†‡]|\[\d+\]")


def _cells(values) -> tuple[str, ...]:
    return tuple(" ".join((s or "").split()) for s in values)


def _excerpt(page: pymupdf.Page, rect: pymupdf.Rect) -> tuple[FormExcerpt, bytes]:
    # Rasterize the source PDF at its own coordinates. No bitmap scaling, OCR or alteration.
    rendered = page.get_pixmap(dpi=450, clip=rect, alpha=False)
    data = rendered.tobytes("png")
    spans = [span for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES,
                                             clip=rect)["blocks"] for line in block.get("lines", ())
             for span in line["spans"] if span["text"].strip()]
    if not spans or min(span["size"] for span in spans) <= 0:
        raise FormRegionError("The source crop lacks independently measurable PDF text. Use the complete original.")
    return FormExcerpt(bbox=tuple(rect), sha256=sha256(data).hexdigest(), width_px=rendered.width,
                       height_px=rendered.height, min_source_font_pt=min(span["size"] for span in spans)), data


def extract_form_regions(pdf_path: Path, package: IntermediateJSONPackage, inventory: SourceVisualInventory,
                         requests: tuple[FormRowRequest, ...]) -> tuple[ExtractedFormRegion, ...]:
    """Reproduce complete rows and original headers of a certified, uniquely located table."""
    metadata = package.document_metadata
    source_bytes = pdf_path.read_bytes()
    digest = sha256(source_bytes).hexdigest()
    if (digest != metadata.source_sha256 or digest != inventory.source_sha256 or metadata.sop_id != inventory.sop_id
            or not package.review_status.is_training_eligible or package.review_status.approval_status != "APPROVED"
            or package.review_status.watermark_required or package.review_status.blocking_reasons):
        raise FormRegionError("Source revision, eligibility or inventory could not be verified.")
    if not requests or len({(r.form_id, r.page, r.table_id, r.row) for r in requests}) != len(requests):
        raise FormRegionError("Select at least one unique source table row.")

    with TemporaryDirectory(prefix="form_source_") as directory:
        parsed = parse_sop_pdf_with_pdf_reader(pdf_path, Path(directory), separate_reviewed_figure_text=True)
        grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                              verify_claims=True, verify_sequence=True)
    if parsed.quality_report.source_sha256 != digest or grounding.status != "PASS" or not grounding.passed:
        raise FormRegionError("Strict source grounding did not pass for the same eligible PDF revision.")
    criteria = collect_annexure_criteria(parsed, package.annexures)
    tables = [table for section in parsed.chunks if section.is_likely_annexure for table in section.tables]
    assets = {asset.asset_id: asset for asset in inventory.assets}
    regions = []
    with pymupdf.open(stream=source_bytes, filetype="pdf") as pdf:
        for request in requests:
            form = [a for a in package.annexures if a.annexure_id == request.form_id
                    and a.source.page <= request.page <= (a.source.page_end or a.source.page)]
            original = assets.get(request.original_asset_id)
            if (len(form) != 1 or not original or original.page != request.page or request.page > len(pdf)
                    or request.form_id not in original.annexure_ids or original.kind != "annexure"
                    or original.needs_review or original.issue or original.method != "rendered_region"
                    or not original.sha256):
                raise FormRegionError("The requested form, PDF page and reviewed original artwork do not agree.")
            matched_tables = [t for t in tables if t.page == request.page and t.table_id == request.table_id]
            bound = [c for c in criteria if (c.annexure_id, c.page, c.table_id, c.row) == (
                request.form_id, request.page, request.table_id, request.row
            )]
            if len(matched_tables) != 1 or len(bound) != 1:
                raise FormRegionError("No uniquely indexed activity and acceptance row. Retain the complete original as a reference.")
            table, evidence = matched_tables[0], bound[0]
            page = pdf[request.page - 1]
            original_rect = pymupdf.Rect(original.bbox)
            if page.rotation or original_rect not in page.rect:
                raise FormRegionError("The original crop uses an unsupported rotation or lies outside its source page.")
            original_render = page.get_pixmap(dpi=300, clip=original_rect, alpha=False).tobytes("png")
            if sha256(original_render).hexdigest() != original.sha256:
                raise FormRegionError("The source PDF cannot reproduce the authoritative original artwork bytes.")

            expected = [_cells(row) for row in (table.headers, *table.rows)]
            matches = [t for t in page.find_tables(clip=original_rect).tables
                       if not t.header.external and [_cells(row) for row in t.extract()] == expected]
            if len(matches) != 1 or request.row >= len(expected):
                raise FormRegionError("Table or row geometry is ambiguous. Retain the complete original as a reference.")
            geometry = matches[0]
            table_rect = pymupdf.Rect(geometry.bbox)
            header_rect = pymupdf.Rect(geometry.rows[0].bbox)
            row_rect = pymupdf.Rect(geometry.rows[request.row].bbox)
            if [cells[0] for cells in expected[1:]] != [str(i) for i in range(1, len(expected))] or any(
                _FOOTNOTE_CUE.search(cell) for row in (expected[0], expected[request.row]) for cell in row
            ):
                raise FormRegionError("Row numbering or cross-row notes require the context of the complete original.")
            if not all(rect in original_rect for rect in (table_rect, header_rect, row_rect)):
                raise FormRegionError("The selected row or column headers leave the original artwork region.")
            if row_rect.x0 != header_rect.x0 or row_rect.x1 != header_rect.x1 or any(
                cell is None for row in (geometry.rows[0], geometry.rows[request.row]) for cell in row.cells
            ):
                raise FormRegionError("Merged or incomplete cells cannot be split into independently verified teaching strips.")
            for index in (0, request.row):
                clipped_cells = _cells(page.get_text(clip=pymupdf.Rect(cell)) for cell in geometry.rows[index].cells)
                if clipped_cells != expected[index]:
                    raise FormRegionError("The source clip does not preserve the complete visible row and column labels.")

            # Keep rows with table-level directions in the complete reference. A row excerpt alone cannot establish their scope.
            outside = " ".join(page.get_text(clip=pymupdf.Rect(original_rect.x0, y0, original_rect.x1, y1))
                               for y0, y1 in ((original_rect.y0, table_rect.y0), (table_rect.y1, original_rect.y1))
                               if y1 > y0)
            if not re.search(rf"(?<![\w-]){re.escape(request.form_id)}(?![\w-])", outside, re.I) or _CONTEXT_CUE.search(outside):
                raise FormRegionError("The form identifier or controlling context cannot be kept safely with a split row.")
            if request.reviewed_row_bbox is not None:
                if not valid_box(request.reviewed_row_bbox) or any(
                    abs(a - b) > 0.5 for a, b in zip(row_rect, request.reviewed_row_bbox, strict=True)
                ):
                    raise FormRegionError("Reviewed coordinates differ from the complete independently verified source row.")

            header, header_png = _excerpt(page, header_rect)
            excerpt, row_png = _excerpt(page, row_rect)
            region = VerifiedFormRegion(
                sop_id=metadata.sop_id, source_sha256=digest, request=request, source=form[0].source,
                original_bbox=original.bbox, original_sha256=original.sha256, table_bbox=tuple(table_rect),
                header=header, excerpt=excerpt, column_labels=expected[0], row_cells=expected[request.row],
                activity=evidence.activity, criterion=evidence.criterion,
                coordinates=("automatic verified table" if request.reviewed_row_bbox is None
                             else "reviewed coordinates matched to verified table"),
            )
            regions.append(ExtractedFormRegion(region, header_png, row_png))
    return tuple(regions)
