"""Plan and validate placements of preserved source images."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

from PIL import Image as PillowImage
from pptx.parts.image import Image
from pptx.shapes.picture import Picture

from src.core.schemas import IntermediateJSONPackage, StrictContractModel
from src.core.source_visuals import SourceVisual, SourceVisualInventory
from src.prompt_engine.paginator import SlidePlan
from src.validation.traceability_gate import TraceabilityGateError

MIN_EFFECTIVE_DPI = 110


class VisualPlacement(StrictContractModel):
    asset_id: str
    source_page: int
    source_section: str
    kind: str
    planned_slide: int | None = None
    ppt_slide: int | None = None
    status: str
    mandatory: bool
    effective_dpi: float | None = None
    issue: str | None = None


class VisualTraceabilityReport(StrictContractModel):
    sop_id: str
    source_sha256: str
    status: str
    validated: bool
    placements: list[VisualPlacement]


@dataclass(frozen=True)
class VisualTarget:
    asset: SourceVisual
    planned_slide: int | None
    issue: str | None = None


def plan_visuals(
    package: IntermediateJSONPackage, plan: SlidePlan, inventory: SourceVisualInventory,
) -> list[VisualTarget]:
    meta = package.document_metadata
    if (inventory.sop_id, inventory.source_sha256) != (meta.sop_id, meta.source_sha256):
        raise TraceabilityGateError("Visual inventory belongs to a different SOP or PDF revision.")
    requirements = {
        req.req_id: (slide.slide_number, req.source)
        for slide in plan.module_slides for req in slide.requirements
    }
    annexures = {
        item.annexure_id: (slide.slide_number, item.source)
        for slide in plan.annexure_slides for item in slide.annexures
    }
    seen: set[tuple] = set()
    targets = []
    for asset in inventory.assets:
        refs = requirements if asset.kind != "annexure" else annexures
        ids = asset.requirement_ids if asset.kind != "annexure" else asset.annexure_ids
        matches = [
            refs[key][0] for key in ids if key in refs
            and refs[key][1].page <= asset.page <= (refs[key][1].page_end or refs[key][1].page)
        ]
        issue = asset.issue
        if asset.page > meta.total_pages or len(matches) != len(ids):
            issue = "Source page does not match the cited requirements or annexures."
        elif asset.kind == "annexure" and not matches:
            issue = "No matching annexure reference on this source page."
        key = (asset.page, asset.bbox)
        if key in seen:
            issue = "Duplicate source region; review the visual inventory."
        seen.add(key)
        targets.append(VisualTarget(asset, min(matches) if matches else None, issue))
    return targets


def verify_image(asset: SourceVisual, image: Image) -> str | None:
    if not asset.sha256 or sha256(image.blob).hexdigest() != asset.sha256:
        return "Image checksum does not match the source visual inventory."
    try:
        with PillowImage.open(BytesIO(image.blob)) as decoded:
            decoded.verify()
        with PillowImage.open(BytesIO(image.blob)) as decoded:
            decoded.load()
            if decoded.size != (asset.width, asset.height):
                return "Image dimensions do not match the source visual inventory."
    except (OSError, ValueError, SyntaxError, PillowImage.DecompressionBombError):
        return "Source image could not be decoded."
    return None


def verify_placement(
    picture: Picture, image: Image, slide_width: int, slide_height: int,
) -> tuple[float, str | None]:
    width, height = image.size
    dpi = round(min(width * 914400 / picture.width, height * 914400 / picture.height), 1)
    if (picture.left < 0 or picture.top < 0 or picture.left + picture.width > slide_width
            or picture.top + picture.height > slide_height):
        return dpi, "Image extends beyond the PowerPoint slide."
    if (abs((picture.width / picture.height) / (width / height) - 1) > 0.001
            or any((picture.crop_top, picture.crop_bottom, picture.crop_left, picture.crop_right))):
        return dpi, "Image has been distorted or cropped in PowerPoint."
    if picture.image.blob != image.blob:
        return dpi, "PowerPoint image bytes differ from the extracted source."
    if dpi < MIN_EFFECTIVE_DPI:
        return dpi, f"Image resolution is below {MIN_EFFECTIVE_DPI} effective DPI."
    return dpi, None
