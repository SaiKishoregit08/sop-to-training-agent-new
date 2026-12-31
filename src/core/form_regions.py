"""Source-bound certificates for optional checklist teaching views."""

from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from src.core.schemas import SourceCitation, StrictContractModel
from src.core.source_visuals import Box


class FormRowRequest(StrictContractModel):
    form_id: str
    original_asset_id: str
    page: int = Field(ge=1)
    table_id: str
    row: int = Field(ge=1)
    reviewed_row_bbox: Box | None = None


class FormExcerpt(StrictContractModel):
    bbox: Box
    sha256: str
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)
    min_source_font_pt: float = Field(gt=0)


class VerifiedFormRegion(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    review_status: Literal["REVIEW REQUIRED"] = "REVIEW REQUIRED"
    sop_id: str
    source_sha256: str
    request: FormRowRequest
    source: SourceCitation
    original_bbox: Box
    original_sha256: str
    table_bbox: Box
    header: FormExcerpt
    excerpt: FormExcerpt
    rendering_dpi: Literal[450] = 450
    coordinates: Literal["automatic verified table", "reviewed coordinates matched to verified table"]
    column_labels: tuple[str, ...]
    row_cells: tuple[str, ...]
    activity: str
    criterion: str


@dataclass(frozen=True)
class ExtractedFormRegion:
    verified: VerifiedFormRegion
    header_png: bytes
    row_png: bytes
