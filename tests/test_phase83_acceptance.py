"""Exercise the PDF upload, extraction boundary, and saved deck with varied invented SOPs."""

import json
import os
from pathlib import Path
import re

from fastapi.testclient import TestClient
import pymupdf
import pytest

from src.api import main
from src.core.config import Settings, get_settings
from src.first_stage import classifier, mapper
from src.ppt_builder import instructional_designer as designer
from tests.test_instructional_pptx import synthetic_completion, synthetic_pdf, upload_review_bundle
from tests.test_phase7_acceptance import _test_provider, make_synthetic_sop
from tests.test_training_designer import _replay_storyboard


_CLEANING_ID = "SOP-TEST-833"
_CLEANING_TITLE = "Cleaning a Demonstration Fixture"
_CLEANING = (
    ("1.0 Purpose", "M01", "Purpose", "This procedure covers cleaning of the inert demonstration fixture."),
    ("2.0 Safety", "M02", "Power isolation", "Operators must disconnect power before wiping the fixture."),
    ("3.0 Cleaning procedure", "M04", "Fixture wipe", "Wipe the fixture using a damp lint-free cloth."),
    ("3.0 Cleaning procedure", "M04", "Surface inspection", "Inspect the dry fixture for visible residue."),
    ("4.0 Acceptance limits", "M05", "Drying time", "The fixture must dry for at least 15 minutes."),
    ("5.0 Deviations", "M06", "Visible residue", "If visible residue remains, repeat wiping and keep the fixture out of use."),
    ("6.0 Records", "M07", "Cleaning log", "Record the date and initials in the cleaning log after inspection."),
)
_VISUAL_REVIEW = [
    {"page": 2, "replace_asset_id": "SRC-P002-FLOWCHART-01", "kind": "flowchart",
     "bbox": [34, 129, 522, 435], "caption": "Figure 1. Camera decision flowchart"},
    {"page": 4, "replace_asset_id": "SRC-P004-DIAGRAM-01", "kind": "diagram",
     "bbox": [37, 253, 360, 420], "caption": "Figure 3. Equipment diagram"},
]


def cleaning_pdf():
    with pymupdf.open() as doc:
        page = doc.new_page()
        lines = [
            f"{_CLEANING_ID}: {_CLEANING_TITLE}", "SYNTHETIC TEST FIXTURE",
            "Version: 1.0", "Department: Test Engineering", "Approval Status: APPROVED",
            "Approved By: Fixture Quality Assurance", "Approval Date: 2026-01-01", "Effective Date: 2026-01-02",
        ]
        prior = None
        for heading, _, _, statement in _CLEANING:
            if heading != prior:
                lines.extend(("", heading))
            lines.append(statement)
            prior = heading
        for index, line in enumerate(lines):
            page.insert_text((42, 44 + 19 * index), line, fontsize=10)
        return doc.tobytes()


def cleaning_completion(client, *, settings, response_model, messages):
    if response_model is classifier.LLMClassificationResponse:
        return response_model(is_in_scope=True, subcategory_code="T05-02", confidence=0.99,
                              matched_topics=["Equipment cleaning"], rationale="Routine wiping of an inert fixture.")
    if response_model is mapper.HeaderExtractionResponse:
        return response_model(sop_id=_CLEANING_ID, title=_CLEANING_TITLE, version="1.0",
                              department="Test Engineering", approval_status="APPROVED",
                              approved_by=["Fixture Quality Assurance"], effective_date="2026-01-02",
                              approval_date="2026-01-01", blocking_reasons=[])
    if response_model is mapper.ChunkAnnexuresResponse:
        return response_model(annexures=[])
    prompt = messages[-1]["content"]
    section = re.search(r"^Section: (.+)$", prompt, re.M)[1]
    page = int(re.search(r"Page Range: (\d+) to ", prompt)[1])
    return response_model(requirements=[
        mapper.RawExtractedRequirement(
            module_id=module, group_label=label, statement=statement, verbatim_limits=[], exceptions=[],
            source_section=section, source_page=page, presentation="step_sequence" if module == "M04" else "checklist",
            visual_asset_ids=[],
        )
        for heading, module, label, statement in _CLEANING
        if section.startswith(heading.split()[0]) and statement in prompt
    ], annexures=[])


@pytest.mark.parametrize("case", ["seal", "visual", "scanned", "cleaning"])
def test_varied_sop_uses_normal_pdf_upload_workflow(case, monkeypatch):
    visual_review = None
    if case == "seal":
        code, pdf, provider = "SOP-TEST-072", synthetic_pdf(), synthetic_completion
    elif case == "cleaning":
        code, pdf, provider = _CLEANING_ID, cleaning_pdf(), cleaning_completion
    else:
        code = "SOP-TEST-702" if case == "scanned" else "SOP-TEST-701"
        pdf, provider, visual_review = make_synthetic_sop(code, scanned=case == "scanned"), _test_provider(code), _VISUAL_REVIEW
    for module in (classifier, mapper, designer):
        monkeypatch.setattr(module, "create_instructor_client", lambda settings: object())
        monkeypatch.setattr(module, "call_structured_completion", _replay_storyboard if module is designer else provider)
    monkeypatch.setitem(main.app.dependency_overrides, get_settings, lambda: Settings(_env_file=None))
    out = os.getenv("SOP_PHASE83_EXPORT")
    with TestClient(main.app) as client:
        result = upload_review_bundle(client, pdf, f"{code}.pdf", ai=True, preview=bool(out),
                                      visual_review=visual_review, strict_grounding=case == "scanned")
    report, artifacts = result["report"], result["artifacts"]
    assert report["approval"] == "SME_QA_REVIEW_REQUIRED"
    if out:
        folder = Path(out) / code
        folder.mkdir(parents=True, exist_ok=True)
        for name, content in artifacts.items():
            (folder / name).write_bytes(content)
        (folder / f"{code}.pdf").write_bytes(pdf)
    if case == "scanned":
        assert f"{code}_TRAINING.pptx" not in artifacts
        assert any(issue["code"] == "SOURCE_PAGE_TEXT_UNREADABLE" for issue in report["grounding"]["issues"])
    else:
        assert f"{code}_TRAINING.pptx" in artifacts, report["grounding"]["issues"]
        assert report["grounding"]["status"] == "PASS"
        assert report["verified_requirements"] == report["requirements"]
        assert report["storyboard"]["responses"] > 0
