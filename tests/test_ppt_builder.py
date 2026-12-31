"""Direct PowerPoint export and API tests on editable slide contents."""

from base64 import b64decode
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.util import Inches, Pt

from src.api.main import app
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.ppt_builder import PPTX_MEDIA_TYPE, build_powerpoint, generate_pptx
from src.ppt_builder.layouts import Layout, Row
from src.ppt_builder.composition import requirement_values
from src.ppt_builder.rendering import render_pages
from src.ppt_builder.styles import SLIDE_HEIGHT, SLIDE_WIDTH
from src.ppt_builder.validation import validate_layout
from src.prompt_engine.compiler import format_page_citation
from src.prompt_engine.eligibility import DRAFT_WATERMARK_BANNER, EligibilityError
from src.validation.traceability_gate import TraceabilityGateError

from tests.pdf_samples import source_package
TEST_PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jv3cAAAAASUVORK5CYII="
)


def _sample(sop_id: str = "SOP-ENG-047") -> IntermediateJSONPackage:
    return source_package(sop_id)


def _slide_text(slide) -> str:
    parts = []
    for shape in slide.shapes:
        if shape.has_text_frame:
            parts.append(shape.text_frame.text)
        if shape.has_table:
            if shape.name == "Decision_Table":
                for row in shape.table.rows:
                    condition, response, citation = (cell.text for cell in row.cells)
                    parts.extend((condition + response, citation))
            else:
                parts.extend(cell.text for cell in shape.table.iter_cells())
    return "\n".join(parts)


def _draft(package: IntermediateJSONPackage) -> IntermediateJSONPackage:
    data = package.model_dump()
    data["review_status"].update(
        approval_status="DRAFT", is_training_eligible=False, watermark_required=True,
    )
    return IntermediateJSONPackage.model_validate(data)


@pytest.mark.parametrize("sop_id", ["SOP-ENG-047", "SOP-WH-082"])
def test_sample_deck_preserves_all_content_as_editable_elements(tmp_path, sop_id):
    package = _sample(sop_id)
    destination = tmp_path / f"{sop_id}.pptx"
    result = generate_pptx(package, destination, Settings(_env_file=None))
    deck = Presentation(destination)
    assert result.slide_count == len(deck.slides) > 1
    assert any(shape.has_table for slide in deck.slides for shape in slide.shapes)
    assert package.document_metadata.title in _slide_text(deck.slides[0])
    assert "No visual assets were supplied" in _slide_text(deck.slides[0])
    assert not result.visual_warnings
    assert result.layout_report.passed
    for module in package.modules:
        for req in module.requirements:
            citation = f"{req.source.section} | {format_page_citation(req.source)}"
            match = f"{req.req_id} | {citation}"
            matched = [
                slide for slide in deck.slides if slide.has_notes_slide
                and match in slide.notes_slide.notes_text_frame.text.splitlines()
            ]
            assert bool(matched) == req.eligibility.include_in_ppt
            if matched:
                content = " ".join(" ".join(_slide_text(slide) for slide in matched).split())
                for value in [*requirement_values(req), citation]:
                    assert " ".join(value.split()) in content, req.req_id
    deck_text = "\n".join(_slide_text(slide) for slide in deck.slides)
    for annexure in package.annexures:
        assert annexure.annexure_id in deck_text
        assert annexure.purpose in deck_text
        assert f"{annexure.source.section} | {format_page_citation(annexure.source)}" in deck_text


def test_continuations_preserve_long_content_and_original_audit_id():
    data = _sample().model_dump()
    statement = " ".join(f"Record item {index:03d}." for index in range(280))
    req = data["modules"][6]["requirements"][-1]
    req["statement"] = statement
    deck = Presentation(BytesIO(build_powerpoint(
        IntermediateJSONPackage.model_validate(data), Settings(_env_file=None)
    ).content))
    pages = [
        slide for slide in deck.slides if slide.has_notes_slide
        and req["req_id"] in slide.notes_slide.notes_text_frame.text
    ]
    assert len(pages) > 1
    fragments = [shape.text for slide in pages for shape in slide.shapes
                 if shape.name == "Content: requirement" and "Record item" in shape.text]
    assert all(fragment.strip().endswith(".") for fragment in fragments[:-1])
    editable_text = "".join(fragments)
    assert statement in editable_text
    assert all("Continuation" in _slide_text(slide) for slide in pages)


def test_oversized_procedure_is_withheld_instead_of_cut_at_a_word():
    data = _sample().model_dump()
    data["modules"][3]["requirements"][1]["statement"] = (
        "Verify " + "the previously validated control " * 130 + " before proceeding."
    )
    package = IntermediateJSONPackage.model_validate(data)
    with pytest.raises(TraceabilityGateError, match="intact training block"):
        build_powerpoint(package, Settings(_env_file=None))


def test_cited_table_aliases_share_one_row_and_roles_stay_out_of_procedures():
    package = _sample().model_dump()
    template = package["modules"][3]["requirements"][0]
    for module in package["modules"]:
        module["requirements"] = []
    package["modules"][3]["requirements"] = [
        {**template, "group_label": "Technician responsibilities", "statement": "The technician executes the inspection.",
         "source": {"section": "3.0 Responsibilities", "page": 2}},
    ]
    table = {
        **template, "req_id": "M05-REQ-001", "group_label": "Temperature acceptance",
        "statement": "Control: Temperature; Acceptance: ≤ 65 °C; Escalation: Hold the equipment",
        "presentation": "table", "verbatim_limits": ["65 °C", "EQ-PRD-014"], "exceptions": ["None"],
        "source": {"section": "7.3 Acceptance limits", "page": 5},
    }
    package["modules"][4]["requirements"] = [
        table,
        {**table, "req_id": "M05-REQ-002"},
        {**table, "req_id": "M05-REQ-003",
         "statement": table["statement"].replace("Hold the equipment", "Isolate the equipment")},
    ]
    built = build_powerpoint(IntermediateJSONPackage.model_validate(package), Settings(_env_file=None))
    assert built.final_validation.automated_checks_passed
    rows = {item.requirement_id: item for item in built.final_validation.requirements}
    assert rows["M05-REQ-002"].primary_requirement_id == "M05-REQ-001"
    assert rows["M05-REQ-003"].primary_requirement_id is None
    deck = Presentation(BytesIO(built.content))
    assert not any(shape.name.startswith(("Procedure_Step_", "Flow_Node_"))
                   for slide in deck.slides for shape in slide.shapes)
    technical = [s.table for slide in deck.slides for s in slide.shapes if s.name == "Technical_Table"]
    assert sum(len(table.rows) - 1 for table in technical) == 2
    text = "\n".join(_slide_text(slide) for slide in deck.slides)
    assert "Detail: EQ-PRD-014" in text
    assert "Limit: EQ-PRD-014" not in text and "Exception: None" not in text


def test_referenced_images_are_embedded_or_reported(tmp_path):
    data = _sample().model_dump()
    req = data["modules"][0]["requirements"][0]
    req["visual_asset_ids"] = ["VIS-001", "VIS-002", "VIS-003"]
    (tmp_path / "image.png").write_bytes(TEST_PNG)
    (tmp_path / "broken.png").write_text("not an image", encoding="utf-8")
    for asset_id, filename in zip(req["visual_asset_ids"], ("image.png", "missing.png", "broken.png")):
        data["visual_asset_manifest"].append({
            "asset_id": asset_id, "asset_type": "diagram", "caption": "Source layout",
            "source": req["source"], "file_ref": filename,
        })
    result = build_powerpoint(
        IntermediateJSONPackage.model_validate(data), Settings(_env_file=None), asset_root=tmp_path,
    )
    deck = Presentation(BytesIO(result.content))
    assert any(shape.shape_type == MSO_SHAPE_TYPE.PICTURE for slide in deck.slides for shape in slide.shapes)
    assert len(result.visual_warnings) == 2
    assert "VIS-002" in result.visual_warnings[0]
    assert "VIS-003" in result.visual_warnings[1]
    assert "Unavailable visual assets" in _slide_text(deck.slides[-1])


def test_eligibility_and_no_question_rule(tmp_path):
    package = _draft(_sample())
    destination = tmp_path / "blocked.pptx"
    with pytest.raises(EligibilityError):
        generate_pptx(package, destination, Settings(_env_file=None))
    assert not destination.exists()

    result = build_powerpoint(package, Settings(_env_file=None, allow_unapproved_draft_review=True))
    assert all(DRAFT_WATERMARK_BANNER in _slide_text(slide)
               for slide in Presentation(BytesIO(result.content)).slides)

    data = _sample().model_dump()
    data["modules"][0]["requirements"][0]["statement"] = "Knowledge check: Which tool should you use?"
    with pytest.raises(TraceabilityGateError, match="No-Question Rule"):
        generate_pptx(IntermediateJSONPackage.model_validate(data), destination, Settings(_env_file=None))
    assert not destination.exists()


def test_excluded_requirement_is_absent_from_slides_and_notes():
    data = _sample().model_dump()
    req = data["modules"][0]["requirements"][0]
    req["statement"] = "This obsolete instruction is excluded from training."
    req["eligibility"] = {"include_in_ppt": False, "reason": "Superseded"}
    deck = Presentation(BytesIO(build_powerpoint(
        IntermediateJSONPackage.model_validate(data), Settings(_env_file=None)
    ).content))
    for slide in deck.slides:
        assert req["statement"] not in _slide_text(slide)
        if slide.has_notes_slide:
            assert req["req_id"] not in slide.notes_slide.notes_text_frame.text


def test_direct_endpoint_returns_binary_and_rejects_drafts(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: Settings(_env_file=None))
    client = TestClient(app)
    url = "/api/v1/sops/generate-pptx-from-json"
    package = _sample()
    response = client.post(url, json=package.model_dump(mode="json"))
    assert response.status_code == 200
    assert response.headers["content-type"] == PPTX_MEDIA_TYPE
    assert response.headers["content-disposition"] == 'attachment; filename="SOP-ENG-047_TRAINING.pptx"'
    assert response.headers["x-pptx-visual-warning-count"] == "0"
    deck = Presentation(BytesIO(response.content))
    assert int(response.headers["x-pptx-slide-count"]) == len(deck.slides)
    assert client.post(url, json=_draft(package).model_dump(mode="json")).status_code == 403
    assert client.post(url, json={}).status_code == 422


def test_editable_flow_uses_only_ordered_source_steps():
    payload = _sample().model_dump()
    source_rows = payload["modules"][3]["requirements"][:2]
    for module in payload["modules"]:
        module["requirements"] = []
    payload["modules"][3]["requirements"] = source_rows
    for index, row in enumerate(source_rows, start=1):
        row.update(
            group_label="Inspection", statement=f"Perform verified step {index}.",
            presentation="step_sequence", verbatim_limits=[], exceptions=[],
            source={"section": f"Section 7.2.{index}", "page": 4},
        )
    result = build_powerpoint(IntermediateJSONPackage.model_validate(payload), Settings(_env_file=None))
    deck = Presentation(BytesIO(result.content))
    flow = next(slide for slide in deck.slides if "Procedure flow" in _slide_text(slide))
    steps = [shape.text_frame.text for shape in flow.shapes if shape.name.startswith("Flow_Node_")]
    assert len(steps) == 2
    assert "Perform verified step 1." in steps[0]
    assert "Perform verified step 2." in steps[1]
    assert sum(shape.name.startswith("Flow_Connector_") for shape in flow.shapes) == 1
    assert result.layout_report.passed

    source_rows[0]["source"]["section"] = "Section 7.2.3"
    result = build_powerpoint(IntermediateJSONPackage.model_validate(payload), Settings(_env_file=None))
    deck = Presentation(BytesIO(result.content))
    assert not any(shape.name.startswith("Flow_Connector_") for slide in deck.slides for shape in slide.shapes)

    source_rows[0]["source"]["section"] = "Section 3.0"
    result = build_powerpoint(IntermediateJSONPackage.model_validate(payload), Settings(_env_file=None))
    deck = Presentation(BytesIO(result.content))
    assert not any(shape.name.startswith("Flow_Connector_") for slide in deck.slides for shape in slide.shapes)


def test_layout_gate_detects_wrong_table_cells_overflow_and_overlap():
    deck = Presentation()
    deck.slide_width = Inches(SLIDE_WIDTH)
    deck.slide_height = Inches(SLIDE_HEIGHT)
    layout = Layout("Technical table", (7.0, 5.13), ("Specification", "Source"), kind="table")
    evidence = render_pages(deck, "Limits", layout, [Row(("18–22 N·m", "Section 7 | p. 4"))], "")
    table = evidence[0].shape
    assert validate_layout(deck, evidence, set()).passed
    table.table.cell(1, 0).text = "Wrong value"
    table.table.cell(1, 1).text_frame.paragraphs[0].font.size = Pt(8)
    table.top = Inches(0.5)
    table.left = Inches(-0.1)
    overflow = deck.slides[0].shapes.add_textbox(Inches(5), Inches(2), Inches(0.7), Inches(0.1))
    overflow.text = "This text exceeds the available height."
    overflow.text_frame.paragraphs[0].font.size = Pt(16)
    report = validate_layout(deck, evidence, {"missing requirement"})
    assert not report.passed
    assert {
        "CONTENT_OR_TABLE_MAPPING", "OUTSIDE_SLIDE", "SHAPE_OVERLAP", "CONTENT_MARGIN",
        "MISSING_REQUIREMENT_AUDIT", "SMALL_FONT", "ESTIMATED_TEXT_OVERFLOW",
    } <= {issue.code for issue in report.issues}
