"""Versioned source visual metadata shared by ingestion and deck rendering."""

from math import isfinite
from typing import Literal

from pydantic import Field, model_validator

from src.core.schemas import StrictContractModel

Box = tuple[float, float, float, float]
VisualKind = Literal["photo", "flowchart", "diagram", "table", "annexure"]


def valid_box(box: Box) -> bool:
    return all(isfinite(value) for value in box) and box[0] < box[2] and box[1] < box[3]


class SourceVisual(StrictContractModel):
    asset_id: str = Field(pattern=r"^SRC-[a-zA-Z0-9-]+$")
    page: int = Field(ge=1)
    section: str
    kind: VisualKind
    caption: str
    bbox: Box
    page_box: Box
    method: Literal["embedded_image", "rendered_region"]
    preservation_mode: Literal["original_bytes", "pdf_region"]
    file_ref: str | None = None
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    requirement_ids: list[str] = Field(default_factory=list)
    annexure_ids: list[str] = Field(default_factory=list)
    mandatory: bool = True
    needs_review: bool = False
    issue: str | None = None

    @model_validator(mode="after")
    def check_bounds(self) -> "SourceVisual":
        a, b, c, d = self.bbox
        x, y, right, bottom = self.page_box
        if not valid_box(self.bbox) or not valid_box(self.page_box) or not (
            x <= a < c <= right and y <= b < d <= bottom
        ):
            raise ValueError("Visual bounding box must be inside its source page.")
        return self


class SourceVisualInventory(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    sop_id: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    assets: list[SourceVisual]

    @model_validator(mode="after")
    def unique_ids(self) -> "SourceVisualInventory":
        if len({asset.asset_id for asset in self.assets}) != len(self.assets):
            raise ValueError("Source visual IDs must be unique.")
        return self


class VisualRegionReview(StrictContractModel):
    page: int = Field(ge=1)
    bbox: Box | None = None
    kind: VisualKind = "diagram"
    caption: str = "Reviewed source visual"
    replace_asset_id: str | None = None
    mandatory: bool = True

    @model_validator(mode="after")
    def check_action(self) -> "VisualRegionReview":
        if self.bbox is None and not self.replace_asset_id:
            raise ValueError("Provide a bounding box or identify a candidate to dismiss.")
        if self.bbox is not None and not valid_box(self.bbox):
            raise ValueError("Reviewed bounding box must have finite positive dimensions.")
        return self
