"""Acceptance tests for fresh, entirely synthetic SOP PDFs.

Set SOP_PHASE7_LIVE=1 to send only these fixtures' parsed content to the
configured structured-output provider. The default suite uses typed replies at
the provider boundary and exercises the real PDF-to-PPTX workflow.
"""

from io import BytesIO
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pymupdf
import pytest

from src.api import main
from src.core.config import Settings, get_settings
from src.first_stage import classifier, mapper


_PHOTO = Path(__file__).parent / "fixtures/phase7/checkerboard-photo.jpg"
_RULES = (
    ("1.0", "M01", "Purpose", "This procedure governs routine inspection and verification of the carton label camera."),
    ("2.0", "M01", "Scope", "Only the training carton label camera is covered."),
    ("3.0", "M02", "Safety", "Operators must disconnect power before opening the camera enclosure."),
    ("4.0", "M04", "Verification", "Operators must place the reference checkerboard flat on the fixture."),
    ("4.0", "M04", "Disposition", "Operators must hold the carton when the camera reports an unreadable label."),
)


def _write(page, x, y, text, size=11):
    page.insert_text((x, y), text, fontsize=size)


def _table(page, y, headings, rows, widths):
    values = [headings, *rows]
    for row_index, row in enumerate(values):
        x = 42
        for text, width in zip(row, widths, strict=True):
            top = y + row_index * 23
            page.draw_rect(pymupdf.Rect(x, top, x + width, top + 23), width=0.6)
            _write(page, x + 5, top + 14, text, 9)
            x += width


def make_synthetic_sop(sop_id: str, *, scanned: bool = False) -> bytes:
    with pymupdf.open() as doc:
        cover = doc.new_page()
        _write(cover, 42, 45, f"{sop_id}: Routine Carton Label Camera Inspection", 15)
        header = (
            "SYNTHETIC TEST FIXTURE - NO PRODUCTION USE",
            "Version: 1.0",
            "Department: Test Engineering",
            "Approval Status: APPROVED",
            "Approved By: Fixture Quality Assurance",
            "Approval Date: 2026-01-01",
            "Effective Date: 2026-01-02",
        )
        for i, line in enumerate(header, start=1):
            _write(cover, 42, 51 + i * 17, line)
        for index, (section, _, title, statement) in enumerate(_RULES[:3]):
            _write(cover, 42, 203 + index * 51, f"{section} {title}", 13)
            _write(cover, 42, 225 + index * 51, statement)

        flow = doc.new_page()
        _write(flow, 42, 46, "4.0 Camera Inspection Procedure", 13)
        for i, (_, _, title, text) in enumerate(_RULES[3:], start=1):
            _write(flow, 42, 53 + i * 21, f"{i}. {title}: {text}", 10)
        _write(flow, 42, 145, "Figure 1. Camera decision flowchart", 12)
        nodes = (
            (215, 169, "Load reference"),
            (215, 236, "Read label"),
            (45, 309, "Readable"),
            (385, 309, "Unreadable"),
            (45, 385, "Record result"),
            (385, 385, "Hold carton"),
        )
        for x, y, text in nodes:
            flow.draw_rect(pymupdf.Rect(x, y, x + 124, y + 37))
            _write(flow, x + 9, y + 23, text)
        for start, end in (
            ((277, 206), (277, 236)), ((277, 273), (107, 309)), ((277, 273), (447, 309)),
            ((107, 346), (107, 385)), ((447, 346), (447, 385)),
        ):
            flow.draw_line(start, end)

        specs = doc.new_page()
        _write(specs, 42, 45, "5.0 Camera Parameters and Acceptance Limits", 13)
        rows = [(f"Fixture check {i:02d}", f"{i + 20} mm", f"Station {i:02d}", "Record result")
                for i in range(1, 11)]
        _table(specs, 68, ("Parameter", "Limit", "Location", "Control"), rows, (140, 95, 95, 150))

        images = doc.new_page()
        _write(images, 42, 45, "6.0 Camera Reference Visuals", 13)
        _write(images, 42, 70, "Figure 2. Reference checkerboard photograph")
        images.insert_image(pymupdf.Rect(42, 85, 242, 235), filename=str(_PHOTO))
        _write(images, 42, 271, "Figure 3. Equipment diagram")
        images.draw_rect(pymupdf.Rect(60, 292, 220, 406))
        images.draw_circle((135, 348), 38)
        images.draw_line((135, 310), (180, 292))
        _write(images, 245, 335, "Camera enclosure")
        _write(images, 245, 367, "Camera aperture")

        for part in ("Inspection readings", "Review signatures"):
            page = doc.new_page()
            _write(page, 42, 47, "Annexure 1 - FORM-TEST-7A: Blank Camera Inspection Record", 14)
            _write(page, 42, 72, part)
            _table(page, 95, ("Item", "Record entry", "Initials"), [("", "", "")] * 6, (110, 220, 150))

        if scanned:
            with pymupdf.open() as original:
                scan = original.new_page()
                _write(scan, 42, 53, "Unreviewed scan - Operators must record the test card revision.")
                pixmap = scan.get_pixmap(matrix=pymupdf.Matrix(2, 2))
                page = doc.new_page()
                page.insert_image(page.rect, pixmap=pixmap)
        return doc.tobytes()


def _test_provider(sop_id):
    def complete(client, *, settings, response_model, messages):
        if response_model is classifier.LLMClassificationResponse:
            return response_model(is_in_scope=True, subcategory_code="T05-07",
                                  matched_topics=["Routine camera inspection"], confidence=0.99,
                                  rationale="The fixture governs routine equipment verification.")
        if response_model is mapper.HeaderExtractionResponse:
            return response_model(
                sop_id=sop_id, title="Routine Carton Label Camera Inspection", version="1.0",
                department="Test Engineering", approval_status="APPROVED", approved_by=["Fixture Quality Assurance"],
                effective_date="2026-01-02", approval_date="2026-01-01", blocking_reasons=[],
            )
        prompt = messages[-1]["content"]
        section = next(line.removeprefix("Section: ") for line in prompt.splitlines() if line.startswith("Section: "))
        page, end = map(int, re.search(r"Page Range: (\d+) to (\d+)", prompt).groups())
        annexures = []
        if section.startswith("6.0") and "VIS-001" in prompt:
            annexures.append({
                "annexure_id": "VIS-001", "title": "Reference checkerboard photograph",
                "annexure_type": "diagram_exhibit", "purpose": "Visual reference",
                "source": {"section": section, "page": page}, "related_module_ids": ["M01"],
            })
        if "Annexure 1" in section and "FORM-TEST-7A" in prompt:
            annexures.append({
                "annexure_id": "FORM-TEST-7A", "title": "Blank Camera Inspection Record",
                "annexure_type": "blank_form", "purpose": "Record camera inspection readings and review signatures.",
                "source": {"section": section, "page": page, "page_end": end}, "related_module_ids": ["M07"],
            })
        if response_model is mapper.ChunkAnnexuresResponse:
            return response_model(annexures=annexures)
        requirements = [
            mapper.RawExtractedRequirement(
                module_id=module, group_label=label, statement=statement, verbatim_limits=[], exceptions=[],
                source_section=section, source_page=page,
                presentation="step_sequence" if module == "M04" else "checklist", visual_asset_ids=[],
            )
            for number, module, label, statement in _RULES
            if section.startswith(number) and statement in prompt
        ]
        return response_model(requirements=requirements, annexures=annexures)
    return complete


@pytest.mark.parametrize("sop_id,scanned,reviewed", [
    ("SOP-TEST-701", False, False),
    ("SOP-TEST-701", False, True),
    ("SOP-TEST-702", True, True),
])
def test_fresh_sop_pdf_acceptance(sop_id, scanned, reviewed, monkeypatch):
    live = os.environ.get("SOP_PHASE7_LIVE") == "1"
    if live:
        settings = Settings(ingestion_provider="pdf_reader", llm_rate_limit_max_retries=0)
        assert settings.llm_api_key, "Configure an LLM API key for the opt-in live check."
    else:
        settings = Settings(_env_file=None, llm_api_key="fixture")
        complete = _test_provider(sop_id)
        for module in (classifier, mapper):
            monkeypatch.setattr(module, "create_instructor_client", lambda settings: object())
            monkeypatch.setattr(module, "call_structured_completion", complete)
    monkeypatch.setitem(main.app.dependency_overrides, get_settings, lambda: settings)

    # Ground-truth rectangles for this synthetic drawing include all nodes,
    # labels and connectors, including the diagram text outside its outline.
    regions = [
        {"page": 2, "replace_asset_id": "SRC-P002-FLOWCHART-01", "kind": "flowchart",
         "bbox": [34, 129, 522, 435], "caption": "Figure 1. Camera decision flowchart"},
        {"page": 4, "replace_asset_id": "SRC-P004-DIAGRAM-01", "kind": "diagram",
         "bbox": [37, 253, 360, 420], "caption": "Figure 3. Equipment diagram"},
    ]
    response = TestClient(main.app).post(
        f"/api/v1/sops/generate-pptx-from-pdf?strict_grounding={str(scanned).lower()}",
        files={"file": (f"{sop_id}.pdf", make_synthetic_sop(sop_id, scanned=scanned), "application/pdf")},
        data={"visual_review": json.dumps(regions)} if reviewed else None,
    )
    assert response.status_code == 200, response.text[:1000]
    with ZipFile(BytesIO(response.content)) as bundle:
        report = json.loads(bundle.read(f"{sop_id}_VALIDATION.json"))
        trace = json.loads(bundle.read(f"{sop_id}_TRACEABILITY.json"))
        if live:
            outcome = "REVIEWED" if reviewed else "CANDIDATES"
            path = Path("samples/output") / f"{sop_id}_PHASE_7_LIVE_{outcome}.zip"
            path.write_bytes(response.content)
            print(sop_id, report["validation_status"], report["grounding"]["status"],
                  report["requirements"], report["source_visuals"])
        inventory = trace["source_visual_inventory"]
        assert {"table", "photo", "flowchart", "diagram", "annexure"} <= {asset["kind"] for asset in inventory}
        assert {asset["page"] for asset in inventory if asset["kind"] == "annexure"} == {5, 6}
        assert any(asset["needs_review"] for asset in inventory if asset["kind"] in {"flowchart", "diagram"}) is not reviewed
        assert report["requirements"] >= 13
        exported = f"{sop_id}_TRAINING.pptx" in bundle.namelist()
        if scanned:
            assert any(issue["code"] == "SOURCE_PAGE_TEXT_UNREADABLE" and issue["source_ref"] == "p. 7"
                       for issue in report["grounding"]["issues"])
            assert report["grounding"]["status"] != "PASS"
            assert not exported
        elif reviewed:
            assert exported, report["issues"]
            assert report["verified_requirements"] == report["requirements"]
            assert all(visual["status"] == "verified" for visual in trace["visuals"]["placements"])
        else:
            assert not exported
        assert report["approval"] == "SME_QA_REVIEW_REQUIRED"
