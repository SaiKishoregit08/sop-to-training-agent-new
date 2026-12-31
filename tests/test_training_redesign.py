"""Exercise unseen source headings, conditional scope and saved-file readback."""

from io import BytesIO

import pymupdf
from pptx import Presentation

from samples.redesign_visual_training import build
from src.core.config import Settings
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.training_redesign import audit_redesign


def test_unseen_manual_fixture_and_tampered_limit(tmp_path):
    source = tmp_path / "rack_inspection.pdf"
    with pymupdf.open() as document:
        page = document.new_page()
        for i, line in enumerate((
            "SOP-TEST-963: Inspecting Inert Shelf Fixtures",
            "Version: 1.0", "Department: Test Engineering", "Approval Status: APPROVED",
            "Approved By: Fixture Quality Assurance", "Approval Date: 2026-01-01", "Effective Date: 2026-01-02",
            "1.0 Purpose", "This procedure covers inspection of inert shelf fixtures.",
            "2.0 Procedure",
            "1. Check shelf alignment: Inspect both stops and record the clearance in the bench log.",
            "2. Clearance limit: Maintain a minimum clearance of 12 mm between the shelf and the frame.",
            "3.0 Deviations", "If the clearance drops below 12 mm, halt use and notify the bench lead.",
            "4.0 Records", "Enter the inspection date in the bench log.",
        )):
            page.insert_text((42, 35 + i * 19), line, fontsize=10)
        document.save(source)
    settings = Settings(_env_file=None)
    package, grounding, plan, criteria, artwork, deck = build(source, "T05-07", tmp_path, settings)
    assert any(item["cue"].startswith("1. Check shelf alignment") for item in plan.headings.values())
    renderer, _, _ = inspect_rendered_deck(deck, tmp_path / "preview", settings.pptx_render_executable)
    assert renderer == "passed"
    preview = tmp_path / "preview/training.pdf"
    result = audit_redesign(deck, plan, package, grounding, criteria, artwork, preview)
    assert result["findings"] == []
    assert result["verified"] == result["requirements"] == 5
    assert any(row["connector_count"] for row in result["slides"])
    assert all(row["verified_from_visible_cells"] for row in result["crosswalk"])
    presentation = Presentation(BytesIO(deck))
    body = next(shape for slide in presentation.slides for shape in slide.shapes if
                shape.name.startswith("Source row ") and shape.has_text_frame and "minimum clearance of 12 mm" in shape.text)
    body.text = body.text.replace("12 mm", "21 mm")
    modified = BytesIO()
    presentation.save(modified)
    held = audit_redesign(modified.getvalue(), plan, package, grounding, criteria, artwork, preview)
    assert held["status"] == "NOT ACHIEVED"
    assert any(item["code"] == "PROTECTED_SOURCE_SCOPE" for item in held["findings"])
