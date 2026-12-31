"""Round-trip checks for preserving photographic and PDF-drawn source artwork."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage
from src.core.source_visuals import SourceVisualInventory, VisualRegionReview
from src.ingestion.source_visuals import extract_source_visual_inventory
from src.ppt_builder import build_powerpoint
from src.validation.traceability_gate import TraceabilityGateError

from tests.pdf_samples import source_package


def _package() -> IntermediateJSONPackage:
    return source_package()


@pytest.fixture
def original_pdf(tmp_path):
    path = tmp_path / "original.pdf"
    with pymupdf.open() as doc:
        raster = doc.new_page()
        raster.insert_text((55, 40), "4.0 Equipment")
        photo = BytesIO()
        Image.new("RGB", (1200, 900), "green").save(photo, "PNG")
        raster.insert_image(pymupdf.Rect(60, 70, 350, 290), stream=photo.getvalue())

        diagram = doc.new_page()
        diagram.insert_text((55, 40), "7.2 Procedure")
        diagram.insert_text((55, 120), "Flowchart: verify then release")
        for i, label in enumerate(("Inspect", "Verify", "Release")):
            y = 145 + i * 68
            diagram.draw_rect(pymupdf.Rect(110, y, 250, y + 30), width=2)
            diagram.insert_text((125, y + 20), label)
            if i < 2:
                diagram.draw_line((180, y + 30), (180, y + 68), width=2)
                diagram.draw_polyline([(175, y + 60), (180, y + 68), (185, y + 60)], width=2)

        table = doc.new_page()
        table.insert_text((55, 40), "7.3 Acceptance parameters")
        for y in (70, 105, 140):
            table.draw_line((55, y), (355, y))
        for x in (55, 190, 355):
            table.draw_line((x, 70), (x, 140))
        for x, y, value in ((60, 90, "Parameter"), (195, 90, "Limit"),
                            (60, 125, "Torque"), (195, 125, "18-22 N-m")):
            table.insert_text((x, y), value)

        annexure = doc.new_page()
        annexure.insert_text((55, 160), "Annexure 1: FORM-TEST-001 Inspection checklist")
        annexure.draw_rect(pymupdf.Rect(55, 185, 350, 270))
        annexure.insert_text((60, 205), "Inspect item: ____________________")

        doc.new_page().insert_text((55, 40), "8.0 Closing text with no visual elements.")
        doc.save(path)
    payload = _package().model_dump()
    payload["document_metadata"].update(source_sha256=sha256(path.read_bytes()).hexdigest(), total_pages=5)
    payload["annexures"] = [payload["annexures"][0]]
    payload["annexures"][0].update(annexure_id="FORM-TEST-001", source={"section": "Annexure 1", "page": 4})
    return path, IntermediateJSONPackage.model_validate(payload)


def test_source_visuals_preserve_original_bytes_and_reviewed_regions(original_pdf, tmp_path):
    pdf, package = original_pdf
    root = tmp_path / "assets"
    inventory = extract_source_visual_inventory(pdf, package, root)
    assert {item.kind for item in inventory.assets} >= {"photo", "flowchart", "table", "annexure"}
    assert all(item.page != 5 for item in inventory.assets)
    candidate = next(item for item in inventory.assets if item.needs_review)
    pending = build_powerpoint(package, Settings(_env_file=None), asset_root=root, visual_inventory=inventory)
    assert not pending.visual_traceability.validated
    assert any(item.status == "review_required" for item in pending.visual_traceability.placements)

    review = VisualRegionReview(
        page=2, bbox=(50, 100, 280, 335), kind="flowchart", caption="Original release procedure",
        replace_asset_id=candidate.asset_id,
    )
    inventory = extract_source_visual_inventory(pdf, package, root, (review,))
    result = build_powerpoint(package, Settings(_env_file=None), asset_root=root, visual_inventory=inventory)
    assert result.visual_traceability.validated
    deck = Presentation(BytesIO(result.content))
    assert len({item.ppt_slide for item in result.visual_traceability.placements}) == len(inventory.assets)
    for placement in result.visual_traceability.placements:
        asset = next(item for item in inventory.assets if item.asset_id == placement.asset_id)
        slide = deck.slides[placement.ppt_slide - 1]
        picture = next(shape for shape in slide.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE)
        assert sha256(picture.image.blob).hexdigest() == asset.sha256
        assert placement.effective_dpi >= 110
        assert any(f"p. {asset.page}" in shape.text for shape in slide.shapes if shape.has_text_frame)
    assert next(asset for asset in inventory.assets if asset.kind == "photo").method == "embedded_image"
    assert next(asset for asset in inventory.assets if asset.kind == "annexure").annexure_ids == ["FORM-TEST-001"]
    left, top, right, bottom = next(asset.bbox for asset in inventory.assets if asset.kind == "table")
    assert left <= 55 and top <= 70 and right >= 355 and bottom >= 140


def test_invalid_bounding_boxes_and_mismatched_pdf_are_rejected(original_pdf, tmp_path):
    pdf, package = original_pdf
    review = VisualRegionReview(page=2, bbox=(0, 0, 10000, 10000))
    with pytest.raises(ValueError, match="outside page"):
        extract_source_visual_inventory(pdf, package, tmp_path, (review,))
    with pytest.raises(ValueError, match="revision"):
        extract_source_visual_inventory(pdf, _package(), tmp_path)


@pytest.mark.parametrize("damage", ["missing", "bad_bytes", "page", "empty", "low_resolution", "duplicate"])
def test_bad_or_incomplete_inventory_fails_visual_validation(original_pdf, tmp_path, damage):
    pdf, package = original_pdf
    inventory = extract_source_visual_inventory(pdf, package, tmp_path)
    asset = next(item for item in inventory.assets if item.kind == "annexure")
    if damage == "missing":
        Path(asset.file_ref).unlink()
    elif damage == "bad_bytes":
        Path(asset.file_ref).write_bytes(b"damaged image")
    elif damage == "page":
        asset.page = 5
    elif damage == "empty":
        inventory.assets.clear()
    elif damage == "duplicate":
        inventory.assets.append(asset.model_copy(update={"asset_id": "SRC-DUPLICATE"}))
    else:
        tiny = Path(asset.file_ref)
        Image.new("RGB", (30, 20), "white").save(tiny, "PNG")
        asset.sha256 = sha256(tiny.read_bytes()).hexdigest()
        asset.width, asset.height = 30, 20
    result = build_powerpoint(package, Settings(_env_file=None), asset_root=tmp_path, visual_inventory=inventory)
    assert not result.visual_traceability.validated
    assert any(item.mandatory and item.status in {"failed", "missing"} for item in result.visual_traceability.placements)


def test_legacy_package_and_inventory_revision_boundary():
    package = _package()
    settings = Settings(_env_file=None)
    assert build_powerpoint(package, settings).visual_traceability is None
    inventory = SourceVisualInventory(
        sop_id=package.document_metadata.sop_id, source_sha256="a" * 64, assets=[],
    )
    with pytest.raises(TraceabilityGateError, match="different SOP or PDF revision"):
        build_powerpoint(package, settings, visual_inventory=inventory)
