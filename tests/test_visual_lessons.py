"""Exercise source-numbered diagrams with an unfamiliar inert procedure."""

from io import BytesIO

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.api.main import ingest_sop_pdf
from src.core.config import Settings
from src.first_stage.pdf_inventory import extract_pdf_inventory
from src.first_stage.training_heading_evidence import training_headings
from src.ingestion.source_visuals import bind_source_visuals
from src.ppt_builder.training_redesign import plan_redesign
from src.ppt_builder.visual_lessons import PROCESS, compose_visual_lessons, render_lessons
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import validate_source_grounding
from src.validation.visual_lessons import audit_lessons


def test_unfamiliar_fixture_requires_certified_native_edges(tmp_path):
    source = tmp_path / "fixture.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for i, text in enumerate((
            "SOP-TEST-984: Mounting Inert Display Fixtures",
            "Version: 1.0", "Department: Training", "Approval Status: APPROVED",
            "Approved By: Fixture Quality Assurance", "Approval Date: 2026-01-01", "Effective Date: 2026-01-02",
            "1.0 Purpose", "This procedure covers mounting the inert display fixture.",
            "2.0 Procedure",
            "1. Check the mounting rail: Inspect the rail and confirm the rail is clear.",
            "2. Position the fixture: Position the fixture on the cleared rail and record the fit.",
            "3.0 Documentation", "Enter the position in the fixture register.",
        )):
            page.insert_text((38, 35 + i * 18), text, fontsize=10)
        pdf.save(source)
    settings = Settings(_env_file=None)
    parsed = ingest_sop_pdf(source, settings)
    package = extract_pdf_inventory(parsed, settings, verified_category="T05-07")
    grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                          verify_claims=True, verify_sequence=True)
    inventory = bind_source_visuals(package, package.document_metadata.source_sha256, ())
    plan = plan_redesign(package, grounding, settings, inventory, (), training_headings(parsed, package))
    requirements = {r.req_id: r for module in package.modules for r in module.requirements}
    cases = [((package, plan, requirements, {}, {}), design)
             for design in compose_visual_lessons(plan, requirements)]
    assert any(item.pattern in PROCESS for _, item in cases)
    content = render_lessons(cases)
    status, _, _ = inspect_rendered_deck(content, tmp_path / "rendered", settings.pptx_render_executable)
    assert status == "passed"
    pdf = tmp_path / "rendered/training.pdf"
    groundings = {package.document_metadata.sop_id: grounding}
    good = audit_lessons(content, cases, groundings, pdf, complete=True)
    assert not good["findings"]
    assert len(good["crosswalk"]) == len(requirements)
    saved = Presentation(BytesIO(content))
    for slide in saved.slides:
        connectors = [shape for shape in slide.shapes if shape.shape_type == MSO_SHAPE_TYPE.LINE]
        if connectors:
            link = connectors[0]
            end = link._element.xpath(".//a:endCxn")[0]
            end.set("id", link._element.xpath(".//a:stCxn")[0].get("id"))
            break
    modified = BytesIO()
    saved.save(modified)
    result = audit_lessons(modified.getvalue(), cases, groundings, pdf, complete=True)
    assert result["status"] == "FAILED"
    assert any("endpoint" in item["issue"] for item in result["findings"])
