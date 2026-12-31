"""Preserve source artwork during the existing PyMuPDF page pass."""

import re
from hashlib import sha256
from pathlib import Path

import pymupdf

from src.core.schemas import IntermediateJSONPackage
from src.core.source_visuals import SourceVisual, SourceVisualInventory, VisualKind, VisualRegionReview

_ANNEXURE = re.compile(r"^(?:annexure|appendix|attachment|exhibit)\s+[A-Z0-9]+\b", re.I)
_SECTION = re.compile(r"^(?:section\s+)?(\d+(?:\.\d+)+)\b", re.I)
_VISUAL_CAPTION = re.compile(r"^(?:(?:figure|fig\.?)\s+[\dA-Z]+|flowchart|process diagram|equipment diagram)\b", re.I)
_NON_OPERATIONAL_TABLE = re.compile(r"document control|approval summary|abbreviation|glossary|revision history", re.I)
_FORM_ID = re.compile(r"\bFORM[-\w]+\b", re.I)


def collect_page_visuals(
    page: pymupdf.Page,
    events: list,
    tables: list,
    previous_section: str,
    directory: Path,
    reviews: tuple[VisualRegionReview, ...],
) -> list[SourceVisual]:
    """Inventory raster images, original tables and forms, and reviewable vector regions."""
    number = page.number + 1
    page_box = page.rect * page.derotation_matrix
    text = [(y, payload[0]) for y, _, kind, payload in events if kind == "text"]
    drawings = page.get_drawings()
    results: list[SourceVisual] = []
    counts: dict[str, int] = {}

    def record(
        kind: VisualKind, rect: pymupdf.Rect, caption: str, section: str,
        *, raster: tuple[bytes, str, int, int] | None = None, review: bool = False,
        mandatory: bool = True,
    ) -> None:
        counts[kind] = counts.get(kind, 0) + 1
        asset_id = f"SRC-P{number:03d}-{kind.upper()}-{counts[kind]:02d}"
        rect = rect & page_box
        if rect.is_empty:
            return
        asset = SourceVisual(
            asset_id=asset_id, page=number, section=section, kind=kind, caption=caption,
            bbox=tuple(rect), page_box=tuple(page_box),
            method="embedded_image" if raster else "rendered_region",
            preservation_mode="original_bytes" if raster else "pdf_region",
            mandatory=mandatory, needs_review=review,
            issue="Confirm the visual boundary and any nearby labels before export." if review else None,
        )
        if not review:
            try:
                if raster:
                    blob, suffix, width, height = raster
                else:
                    pix = page.get_pixmap(dpi=300, clip=rect * page.rotation_matrix, alpha=False)
                    blob, suffix, width, height = pix.tobytes("png"), "png", pix.width, pix.height
                directory.mkdir(parents=True, exist_ok=True)
                digest = sha256(blob).hexdigest()
                path = directory / f"{asset_id}-{digest[:16]}.{suffix}"
                path.write_bytes(blob)
                asset = asset.model_copy(update={
                    "file_ref": str(path.resolve()), "sha256": digest, "width": width, "height": height,
                })
            except (OSError, ValueError, RuntimeError):
                asset = asset.model_copy(update={"issue": "Source image could not be extracted or saved."})
        results.append(asset)

    def section_at(y: float) -> str:
        return next((line for top, line in reversed(text) if top <= y and _SECTION.match(line)),
                    previous_section)

    forms: list[pymupdf.Rect] = []
    headings = [(y, line) for y, line in text if _ANNEXURE.match(line)]
    if not headings and text and (
        _ANNEXURE.match(previous_section) and not any(_SECTION.match(line) for _, line in text)
    ):
        headings = [(page_box.y0 + 6, previous_section)]
    for index, (y, caption) in enumerate(headings):
        bottom = headings[index + 1][0] - 1 if index + 1 < len(headings) else page_box.y1
        rect = pymupdf.Rect(page_box.x0, max(page_box.y0, y - 6), page_box.x1, bottom)
        forms.append(rect)
        record("annexure", rect, caption, caption)

    table_boxes: list[pymupdf.Rect] = []
    for _, _, rows, bounds in tables:
        rect = pymupdf.Rect(bounds)
        table_boxes.append(rect)
        if any(form.intersects(rect) for form in forms) or len(rows) < 2:
            continue
        if len(rows[0]) < 2 or _NON_OPERATIONAL_TABLE.search(" ".join(rows[0])):
            continue
        # Table detection can return the cell text bounds inside the ruled frame.
        # Include nearby rules crossing that region before adding the crop margin.
        region = pymupdf.Rect(rect)
        vicinity = rect + (-12, -12, 12, 12)
        for drawing in drawings:
            border = drawing["rect"]
            horizontal = border.height <= 3 and border.width >= rect.width * 0.8
            vertical = border.width <= 3 and border.height >= rect.height * 0.8
            if (horizontal or vertical) and (border + (-1, -1, 1, 1)).intersects(vicinity):
                if border.width <= rect.width * 1.8 and border.height <= rect.height * 1.8:
                    region.include_rect(border + (-1, -1, 1, 1))
        record("table", region + (-4, -4, 4, 4), "Original technical table", section_at(rect.y0))

    for _, _, kind, payload in events:
        if kind != "image":
            continue
        block, blob = payload
        rect = pymupdf.Rect(block["bbox"])
        if any(rect in form for form in forms):
            continue  # Already present with its surrounding labels in the original form crop.
        suffix = str(block.get("ext") or "png").lower()
        if not re.fullmatch(r"[a-z0-9]{1,8}", suffix):
            suffix = "png"
        record("photo", rect, "Original embedded image", section_at(rect.y0),
               raster=(blob, suffix, block["width"], block["height"]), mandatory=False)

    clusters = page.cluster_drawings(drawings=drawings) if hasattr(page, "cluster_drawings") else []
    for rect in sorted(clusters, key=lambda box: (box.y0, box.x0)):
        if rect.width < 70 or rect.height < 35 or any(rect.intersects(box) for box in forms + table_boxes):
            continue
        labels = [line for top, line in text if rect.y0 - 50 <= top <= rect.y1 + 15]
        caption = next((line for line in labels if _VISUAL_CAPTION.match(line)), None)
        boxes = [
            item[1] for path in drawings if path["rect"] in rect
            for item in path["items"] if item[0] == "re"
            and item[1].width >= 18 and item[1].height >= 12
        ]
        separate_boxes = any(
            not first.intersects(second)
            for index, first in enumerate(boxes) for second in boxes[index + 1:]
        )
        has_connector = any(
            item[0] == "l" for path in drawings if path["rect"] in rect for item in path["items"]
        )
        if caption or (separate_boxes and has_connector and len(labels) >= 2):
            kind = "flowchart" if caption and "flowchart" in caption.casefold() else "diagram"
            region = rect + (-16, -30, 16, 28)
            if caption:
                for label_box in page.search_for(caption):
                    if rect.y0 - 50 <= label_box.y0 <= rect.y1 + 15:
                        region.include_rect(label_box)
            record(kind, region, caption or "Candidate vector diagram",
                   section_at(rect.y0), review=True)

    for review in reviews:
        if review.page != number:
            continue
        if review.replace_asset_id:
            old = next((asset for asset in results if asset.asset_id == review.replace_asset_id), None)
            if old is None:
                raise ValueError(f"Unknown source visual on page {number}: {review.replace_asset_id}")
            results.remove(old)
        if review.bbox is not None:
            rect = pymupdf.Rect(review.bbox)
            if rect not in page_box:
                raise ValueError(f"Reviewed visual bounding box falls outside page {number}.")
            record(review.kind, rect, review.caption, section_at(rect.y0), mandatory=review.mandatory)
    return results


def bind_source_visuals(
    package: IntermediateJSONPackage, source_sha256: str, visuals: list[SourceVisual],
) -> SourceVisualInventory:
    """Bind extracted assets to the matching SOP revision and its existing citations."""
    metadata = package.document_metadata
    if metadata.source_sha256 != source_sha256:
        raise ValueError("The source PDF does not match the Intermediate JSON revision.")

    def section_key(text: str) -> str:
        match = _SECTION.match(text)
        return match[1] if match else " ".join(text.casefold().split())

    assets = []
    for asset in visuals:
        related = []
        annexures = []
        if asset.kind == "annexure":
            form_ids = {key.casefold() for key in _FORM_ID.findall(asset.caption)}
            annexures = [
                item.annexure_id for item in package.annexures
                if item.source.page <= asset.page <= (item.source.page_end or item.source.page)
                and (not form_ids or item.annexure_id.casefold() in form_ids)
            ]
        else:
            candidates = [
                req for module in package.modules for req in module.requirements
                if req.eligibility.include_in_ppt
                and req.source.page <= asset.page <= (req.source.page_end or req.source.page)
            ]
            exact = [req for req in candidates if section_key(req.source.section) == section_key(asset.section)]
            if asset.kind == "table":
                exact_tables = [req for req in exact if req.presentation == "table"]
                exact = exact_tables or [req for req in candidates if req.presentation == "table"] or exact
            related = [req.req_id for req in exact]
        assets.append(asset.model_copy(update={"requirement_ids": related, "annexure_ids": annexures}))
    return SourceVisualInventory(sop_id=metadata.sop_id, source_sha256=source_sha256, assets=assets)


def extract_source_visual_inventory(
    pdf_path: Path,
    package: IntermediateJSONPackage,
    asset_directory: Path,
    reviews: tuple[VisualRegionReview, ...] = (),
) -> SourceVisualInventory:
    """Run the shared PyMuPDF parser with visual capture enabled for a known revision."""
    from src.ingestion.parser import extract_blocks_with_pdf_reader
    from src.ingestion.quality_check import check_pdf_quality

    report = check_pdf_quality(pdf_path)
    if (report.source_sha256 != package.document_metadata.source_sha256
            or report.total_pages != package.document_metadata.total_pages):
        raise ValueError("The source PDF does not match the Intermediate JSON revision.")
    assets: list[SourceVisual] = []
    extract_blocks_with_pdf_reader(
        pdf_path, source_visuals=assets, source_visual_directory=asset_directory, visual_reviews=reviews,
    )
    return bind_source_visuals(package, report.source_sha256, assets)
