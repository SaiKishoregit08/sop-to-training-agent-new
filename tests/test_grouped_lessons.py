"""Regress grouped source coverage, source wording and saved arrows."""

from io import BytesIO

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.api.main import ingest_sop_pdf
from src.core.config import Settings
from src.first_stage.pdf_inventory import extract_pdf_inventory
from src.first_stage.training_heading_evidence import training_headings
from src.ingestion.source_visuals import bind_source_visuals
from src.ppt_builder.grouped_lessons import compose_grouped_lessons, render_grouped_lessons
from src.ppt_builder.training_redesign import plan_redesign
from src.validation.grouped_lessons import _equivalent, audit_grouped_lessons
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import validate_source_grounding


def test_source_bounded_connectives_preserve_conditions():
    assert _equivalent("Verify the frame before moving the exhibit.", "Verify the frame prior to moving the exhibit.")
    assert not _equivalent("Verify the frame after moving the exhibit.", "Verify the frame prior to moving the exhibit.")
    assert not _equivalent("Hold below 10 units.", "Hold at 10 units.")
    assert not _equivalent("Move the exhibit.", "Only move the locked exhibit.")


def test_grouped_unfamiliar_source_rejects_moved_arrow(tmp_path):
    source = tmp_path / "fixture.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for i, line in enumerate((
            "SOP-TEST-731: Prepare an Inert Display Stand",
            "Version: 1.0", "Department: Training", "Approval Status: APPROVED",
            "Approved By: Fixture Quality Assurance", "Approval Date: 2026-01-01", "Effective Date: 2026-01-02",
            "1.0 Purpose", "This procedure covers setup of the inert display stand.",
            "2.0 Procedure",
            "1. Check the mounting rail: Inspect the rail and confirm the rail is clear.",
            "2. Position the fixture: Position the fixture on the cleared rail and record the fit.",
            "3.0 Documentation", "Enter the position in the fixture register.",
        )):
            page.insert_text((38, 35 + i * 18), line, fontsize=10)
        pdf.save(source)
    settings = Settings(_env_file=None)
    parsed = ingest_sop_pdf(source, settings)
    package = extract_pdf_inventory(parsed, settings, verified_category="T05-07")
    grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                          verify_claims=True, verify_sequence=True)
    inventory = bind_source_visuals(package, package.document_metadata.source_sha256, ())
    base = plan_redesign(package, grounding, settings, inventory, (), training_headings(parsed, package))
    requirements = {r.req_id: r for module in package.modules for r in module.requirements}
    entries = [((package, base, requirements, {}, {}), lesson) for lesson in compose_grouped_lessons(base, requirements)]
    assert any(len(lesson.blocks) >= 2 and any(panel.links for panel in lesson.visuals) for _, lesson in entries)
    content = render_grouped_lessons(entries)
    folder = tmp_path / "office"
    status, _, _ = inspect_rendered_deck(content, folder, settings.pptx_render_executable)
    assert status == "passed"
    certs = {package.document_metadata.sop_id: grounding}
    pdf = folder / "training.pdf"
    audit = audit_grouped_lessons(content, entries, certs, pdf, complete=True)
    assert audit["findings"] == []
    assert len(audit["crosswalk"]) == len(requirements)
    saved = Presentation(BytesIO(content))
    link = next(s for slide in saved.slides for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.LINE)
    link._element.xpath(".//a:endCxn")[0].set("id", link._element.xpath(".//a:stCxn")[0].get("id"))
    altered = BytesIO()
    saved.save(altered)
    rejected = audit_grouped_lessons(altered.getvalue(), entries, certs, pdf, complete=True)
    assert any("endpoint" in row["issue"] for row in rejected["findings"])
