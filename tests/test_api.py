"""Unit and endpoint tests for FastAPI routes and ExternalPPTAPIClient."""

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from src.adapters.ppt_api_client import ExternalPPTAPIClient
from src.api import main as api_main
from src.api.main import app, get_output_dir, get_ppt_client
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.first_stage.classifier import ClassificationError
from src.ingestion.parser import ParsedSOPDocument, SectionChunk
from src.ingestion.quality_check import PDFQualityError, PDFQualityReport
from src.prompt_engine.eligibility import DRAFT_WATERMARK_BANNER

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_T05_07 = REPO_ROOT / "templates" / "categories" / "t05_07_maintenance.json"


def _load_package(*, draft: bool = False) -> IntermediateJSONPackage:
    """Load T05-07 template as a validated IntermediateJSONPackage."""
    with TEMPLATE_T05_07.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if draft:
        payload["review_status"]["approval_status"] = "DRAFT"
        payload["review_status"]["is_training_eligible"] = False
        payload["review_status"]["watermark_required"] = True
        payload["review_status"]["blocking_reasons"] = ["Pending QA approval"]
    return IntermediateJSONPackage.model_validate(payload)


@pytest.fixture(autouse=True)
def _reset_overrides() -> Any:
    """Ensure FastAPI dependency_overrides never leak across tests."""
    app.dependency_overrides.clear()
    yield
    app.dependency_overrides.clear()


def test_health_endpoint_returns_default_fail_closed_posture() -> None:
    """GET /health returns 200 with allow_unapproved_draft_review=False by default."""
    app.dependency_overrides[get_settings] = lambda: Settings(allow_unapproved_draft_review=False)
    client = TestClient(app)

    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "status": "ok",
        "version": "1.2.0",
        "allow_unapproved_draft_review": False,
    }


def test_workbench_api_only_entry_point_exposes_services_without_frontend_assets() -> None:
    from src.api.workbench import api_app

    with TestClient(api_app) as client:
        for route in ("/health", "/workbench/status", "/workbench/library", "/api/v1/voice/health"):
            assert client.get(route).is_success
        assert client.get("/").status_code == 404
        assert client.get("/assets/main.js").status_code == 404


def test_compile_from_json_approved_and_saves_artifacts(tmp_path: Path) -> None:
    """POST /compile-from-json compiles approved JSON and writes .md and .json to tmp_path."""
    pkg = _load_package(draft=False)
    app.dependency_overrides[get_settings] = lambda: Settings(allow_unapproved_draft_review=False)
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/compile-from-json",
        json=pkg.model_dump(mode="json"),
    )
    assert response.status_code == 200
    data = response.json()
    assert data["traceability_passed"] is True
    assert data["watermark_banner"] == ""
    assert len(data["compiled_prompt_markdown"]) > 100

    prompt_file = tmp_path / "SOP-ENG-T0507-TEMPLATE_POWERPOINT_TRAINING_PROMPT.md"
    json_file = tmp_path / "SOP-ENG-T0507-TEMPLATE_intermediate.json"
    assert prompt_file.exists()
    assert json_file.exists()
    assert prompt_file.read_text(encoding="utf-8") == data["compiled_prompt_markdown"]


def test_compile_from_json_draft_fails_closed_and_allows_override(tmp_path: Path) -> None:
    """Unapproved DRAFT returns 403 by default and 200 with watermark under override."""
    draft_pkg = _load_package(draft=True)
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    app.dependency_overrides[get_settings] = lambda: Settings(allow_unapproved_draft_review=False)
    blocked = client.post(
        "/api/v1/sops/compile-from-json",
        json=draft_pkg.model_dump(mode="json"),
    )
    assert blocked.status_code == 403
    assert "DRAFT" in blocked.json()["detail"]

    app.dependency_overrides[get_settings] = lambda: Settings(allow_unapproved_draft_review=True)
    allowed = client.post(
        "/api/v1/sops/compile-from-json",
        json=draft_pkg.model_dump(mode="json"),
    )
    assert allowed.status_code == 200
    body = allowed.json()
    assert body["watermark_banner"] == DRAFT_WATERMARK_BANNER
    assert DRAFT_WATERMARK_BANNER in body["compiled_prompt_markdown"]


def test_generate_prompt_writes_artifacts_and_deletes_temp_pdf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /generate-prompt writes .md/.json to tmp_path and removes temp upload file."""
    pkg = _load_package(draft=False)
    seen_temp_paths: list[Path] = []

    def _fake_extract(pdf_path: Path, settings: Settings) -> IntermediateJSONPackage:
        _ = settings
        assert pdf_path.exists()
        seen_temp_paths.append(pdf_path)
        return pkg

    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", _fake_extract)
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/generate-prompt",
        files={"file": ("SOP-ENG-047.pdf", b"%PDF-1.4\n%synthetic", "application/pdf")},
    )
    assert response.status_code == 200
    assert len(seen_temp_paths) == 1
    assert not seen_temp_paths[0].exists()

    data = response.json()
    assert data["sop_id"] == "SOP-ENG-T0507-TEMPLATE"
    assert Path(data["saved_prompt_path"]).parent == tmp_path
    assert Path(data["saved_prompt_path"]).exists()
    assert Path(data["saved_json_path"]).exists()


def test_generate_prompt_maps_quality_and_classification_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PDFQualityError maps to 400 and ClassificationError maps to 422."""
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    def _raise_quality(pdf_path: Path, settings: Settings) -> IntermediateJSONPackage:
        _ = (pdf_path, settings)
        raise PDFQualityError("Corrupt PDF payload")

    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", _raise_quality)
    res_400 = client.post(
        "/api/v1/sops/generate-prompt",
        files={"file": ("bad.pdf", b"notpdf", "application/pdf")},
    )
    assert res_400.status_code == 400
    assert "Corrupt PDF payload" in res_400.json()["detail"]

    def _raise_classification(pdf_path: Path, settings: Settings) -> IntermediateJSONPackage:
        _ = (pdf_path, settings)
        raise ClassificationError("Out of Phase 1 scope (T05-02)")

    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", _raise_classification)
    res_422 = client.post(
        "/api/v1/sops/generate-prompt",
        files={"file": ("cleaning.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert res_422.status_code == 422
    assert "T05-02" in res_422.json()["detail"]


def test_generate_prompt_markdown_returns_raw_markdown_and_saves_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /generate-prompt/markdown returns raw text/markdown and persists identical file."""
    pkg = _load_package(draft=False)
    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", lambda p, s: pkg)
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/generate-prompt/markdown",
        files={"file": ("SOP-ENG-047.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert "_POWERPOINT_TRAINING_PROMPT.md" in response.headers["content-disposition"]
    assert response.text.startswith("# POWERPOINT_TRAINING_PROMPT")

    saved_md = tmp_path / "SOP-ENG-T0507-TEMPLATE_POWERPOINT_TRAINING_PROMPT.md"
    assert saved_md.exists()
    assert saved_md.read_text(encoding="utf-8") == response.text


def test_generate_ppt_fails_closed_503_when_unconfigured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /generate-ppt returns 503 when PPT_API_URL or PPT_API_KEY is missing."""
    pkg = _load_package(draft=False)
    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", lambda p, s: pkg)
    app.dependency_overrides[get_settings] = lambda: Settings(ppt_api_url=None, ppt_api_key=None)
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/generate-ppt",
        files={"file": ("SOP-ENG-047.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


def test_generate_ppt_succeeds_with_mock_transport_and_enforces_no_stock_images(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /generate-ppt sends Bearer auth and fetch_images=False to external PPT API."""
    pkg = _load_package(draft=False)
    captured: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "auth": request.headers.get("authorization"),
                "json": json.loads(request.content.decode("utf-8")),
            }
        )
        return httpx.Response(
            200,
            json={
                "status": "queued",
                "job_id": "job-123",
                "download_url": "https://ppt-api.example.com/jobs/job-123.pptx",
            },
        )

    settings = Settings(
        ppt_api_url="https://ppt-api.example.com/v1/generate",
        ppt_api_key="secret-ppt-key",
    )
    mock_client = ExternalPPTAPIClient(
        settings=settings,
        transport=httpx.MockTransport(_handler),
    )

    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", lambda p, s: pkg)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    app.dependency_overrides[get_ppt_client] = lambda: mock_client
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/generate-ppt",
        files={"file": ("SOP-ENG-047.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ppt_job"]["status"] == "queued"
    assert body["ppt_job"]["job_id"] == "job-123"
    assert body["ppt_job"]["download_url"] == "https://ppt-api.example.com/jobs/job-123.pptx"

    assert len(captured) == 1
    assert captured[0]["auth"] == "Bearer secret-ppt-key"
    assert captured[0]["json"]["fetch_images"] is False
    assert captured[0]["json"]["sop_id"] == "SOP-ENG-T0507-TEMPLATE"


def test_generate_ppt_returns_502_when_external_api_500_exhausts_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """External PPT API 500 after retries maps cleanly to 502 Bad Gateway."""
    pkg = _load_package(draft=False)
    attempts = 0

    def _failing_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        _ = request
        attempts += 1
        return httpx.Response(500, text="Internal Server Error")

    settings = Settings(
        ppt_api_url="https://ppt-api.example.com/v1/generate",
        ppt_api_key="secret-ppt-key",
    )
    mock_client = ExternalPPTAPIClient(
        settings=settings,
        max_retries=2,
        transport=httpx.MockTransport(_failing_handler),
    )

    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", lambda p, s: pkg)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    app.dependency_overrides[get_ppt_client] = lambda: mock_client
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/generate-ppt",
        files={"file": ("SOP-ENG-047.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert response.status_code == 502
    assert attempts == 3  # 1 initial + 2 retries
    assert "500" in response.json()["detail"]


def test_upload_preserves_original_filename_and_removes_temp_dir_on_success_and_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Uploaded filename is preserved in temp dir and cleaned up on both success and failure."""
    pkg = _load_package(draft=False)
    original_name = "SOP-ENG-047 — Maintenance (T05-07).pdf"
    seen_paths: list[Path] = []

    def _success_extract(pdf_path: Path, settings: Settings) -> IntermediateJSONPackage:
        _ = settings
        assert pdf_path.exists()
        assert pdf_path.name == original_name
        seen_paths.append(pdf_path)
        return pkg

    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", _success_extract)
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    ok_resp = client.post(
        "/api/v1/sops/generate-prompt",
        files={"file": (original_name, b"%PDF-1.4\n%synthetic", "application/pdf")},
    )
    assert ok_resp.status_code == 200
    assert len(seen_paths) == 1
    assert seen_paths[0].name == original_name
    assert not seen_paths[0].parent.exists()

    md_resp = client.post(
        "/api/v1/sops/generate-prompt/markdown",
        files={"file": (original_name, b"%PDF-1.4\n%synthetic", "application/pdf")},
    )
    assert md_resp.status_code == 200
    assert len(seen_paths) == 2
    assert seen_paths[1].name == original_name
    assert not seen_paths[1].parent.exists()

    def _failing_extract(pdf_path: Path, settings: Settings) -> IntermediateJSONPackage:
        _ = settings
        assert pdf_path.exists()
        assert pdf_path.name == original_name
        seen_paths.append(pdf_path)
        raise PDFQualityError("Simulated extraction failure")

    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", _failing_extract)
    err_resp = client.post(
        "/api/v1/sops/generate-prompt",
        files={"file": (original_name, b"%PDF-1.4\n%broken", "application/pdf")},
    )
    assert err_resp.status_code == 400
    assert len(seen_paths) == 3
    assert seen_paths[2].name == original_name
    assert not seen_paths[2].parent.exists()

    ppt_err_resp = client.post(
        "/api/v1/sops/generate-ppt",
        files={"file": (original_name, b"%PDF-1.4\n%broken", "application/pdf")},
    )
    assert ppt_err_resp.status_code == 400
    assert len(seen_paths) == 4
    assert seen_paths[3].name == original_name
    assert not seen_paths[3].parent.exists()


def _make_matching_parsed_doc(pkg: IntermediateJSONPackage) -> ParsedSOPDocument:
    """Build a ParsedSOPDocument aligned with TEMPLATE_T05_07 sections and annexure."""
    chunks = [
        SectionChunk(
            chunk_id="CHK-001",
            section_number="4.1",
            section_title="Tools",
            page_start=3,
            page_end=3,
            content_markdown="4.1 Use calibrated torque wrenches and NSF H1 food/pharma-grade lubricant.",
            tables=[],
            visual_asset_ids=["VIS-001"],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-002",
            section_number="5.1",
            section_title="LOTO",
            page_start=4,
            page_end=4,
            content_markdown="5.1 Isolate energy sources and apply LOTO.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-003",
            section_number="6.1",
            section_title="Pre-Checks",
            page_start=5,
            page_end=5,
            content_markdown="6.1 Verify equipment is idle before handover.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-004",
            section_number="7.2",
            section_title="Execution",
            page_start=6,
            page_end=7,
            content_markdown="7.2 Inspect drive belts and seals.",
            tables=[],
            visual_asset_ids=["VIS-001"],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-005",
            section_number="8.1",
            section_title="Parameters",
            page_start=8,
            page_end=8,
            content_markdown="8.1 Monthly PM within +/- 5 days, annual +/- 15 days, torque 25 Nm (+/- 2 Nm).",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-006",
            section_number="9.1",
            section_title="Controls",
            page_start=9,
            page_end=9,
            content_markdown="9.1 If PM is overdue, notify QA/Engineering immediately.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-007",
            section_number="10.1",
            section_title="Records",
            page_start=10,
            page_end=10,
            content_markdown="10.1 Record maintenance actions in the Maintenance Logbook.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-008",
            section_number="Annexure 1",
            section_title="Annexure 1: Routine Equipment Preventive Maintenance Checklist",
            page_start=11,
            page_end=12,
            content_markdown="Blank checklist FORM-ENG-101.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=True,
        ),
    ]
    return ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename=pkg.document_metadata.source_filename,
            file_path=f"/tmp/{pkg.document_metadata.source_filename}",
            file_size_bytes=4096,
            source_sha256="a" * 64,
            total_pages=pkg.document_metadata.total_pages,
            warnings=[],
        ),
        front_matter_markdown="SOP-ENG-T0507-TEMPLATE | Approved",
        chunks=chunks,
        visual_asset_manifest=pkg.visual_asset_manifest,
        warnings=[],
    )


def test_generate_prompt_includes_grounding_report_and_writes_json_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /generate-prompt returns grounding_report and persists <sop_id>_grounding_report.json."""
    pkg = _load_package(draft=False)
    parsed_doc = _make_matching_parsed_doc(pkg)

    monkeypatch.setattr(api_main, "parse_sop_pdf", lambda p: parsed_doc)
    monkeypatch.setattr(api_main, "classify_sop", lambda d, s: pkg.classification)
    monkeypatch.setattr(api_main, "map_parsed_sop_to_package", lambda d, c, s: pkg)

    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/generate-prompt?save_to_disk=true",
        files={"file": ("SOP-ENG-T0507-TEMPLATE.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["grounding_report"] is not None
    assert body["grounding_report"]["passed"] is True
    assert body["grounding_report"]["strict_mode"] is False

    report_file = tmp_path / "SOP-ENG-T0507-TEMPLATE_grounding_report.json"
    assert report_file.exists()
    persisted = json.loads(report_file.read_text(encoding="utf-8"))
    assert persisted["sop_id"] == "SOP-ENG-T0507-TEMPLATE"
    assert persisted["passed"] is True


def test_generate_prompt_strict_grounding_maps_error_to_422(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /generate-prompt?strict_grounding=true maps SourceGroundingError to HTTP 422."""
    pkg = _load_package(draft=False)
    parsed_doc = _make_matching_parsed_doc(pkg)
    # Add an unindexed annexure chunk so strict grounding fails deterministically
    parsed_doc.chunks.append(
        SectionChunk(
            chunk_id="CHK-009",
            section_number="Annexure 2",
            section_title="Annexure 2: Unindexed Calibration Form",
            page_start=11,
            page_end=12,
            content_markdown="Unindexed form.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=True,
        )
    )

    monkeypatch.setattr(api_main, "parse_sop_pdf", lambda p: parsed_doc)
    monkeypatch.setattr(api_main, "classify_sop", lambda d, s: pkg.classification)
    monkeypatch.setattr(api_main, "map_parsed_sop_to_package", lambda d, c, s: pkg)

    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/generate-prompt?strict_grounding=true",
        files={"file": ("SOP-ENG-T0507-TEMPLATE.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert response.status_code == 422
    assert "UNINDEXED_ANNEXURE" in response.json()["detail"]


def test_generate_video_prompt_markdown_returns_and_saves_colossyan_prompt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PDF video route reuses the pipeline and returns copy-paste-ready Markdown."""
    pkg = _load_package(draft=False)
    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", lambda path, settings: pkg)
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/generate-video-prompt/markdown",
        params={"narration_mode": "deterministic", "save_to_disk": "true"},
        files={"file": ("SOP-ENG-047.pdf", b"%PDF-1.4\n", "application/pdf")},
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/markdown")
    assert response.headers["content-disposition"].endswith(
        '"SOP-ENG-T0507-TEMPLATE_COLOSSYAN_VIDEO_PROMPT.md"'
    )
    assert response.text.startswith("# COLOSSYAN_VIDEO_PROMPT")
    saved_prompt = tmp_path / "SOP-ENG-T0507-TEMPLATE_COLOSSYAN_VIDEO_PROMPT.md"
    saved_json = tmp_path / "SOP-ENG-T0507-TEMPLATE_intermediate.json"
    assert saved_prompt.read_text(encoding="utf-8") == response.text
    assert saved_json.exists()


def test_compile_video_from_json_never_reparses_a_pdf(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """JSON video route compiles from the supplied package without PDF ingestion."""
    pkg = _load_package(draft=False)

    def fail_if_called(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("compile-video-from-json must not parse a PDF")

    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", fail_if_called)
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    response = client.post(
        "/api/v1/sops/compile-video-from-json",
        params={"narration_mode": "deterministic", "save_to_disk": "true"},
        json=pkg.model_dump(mode="json"),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["traceability_passed"] is True
    assert body["total_scenes"] == len(body["video_script_plan"]["scenes"])
    assert body["compiled_video_prompt_markdown"].startswith("# COLOSSYAN_VIDEO_PROMPT")
    assert Path(body["saved_video_prompt_path"]).exists()
    assert Path(body["saved_json_path"]).exists()


def test_presentation_catalog_avatar_profile_and_static_images(tmp_path: Path) -> None:
    """Catalog, avatar profile endpoints, and static avatar preview PNGs work cleanly."""
    import shutil

    catalog_copy = tmp_path / "presentation_catalog.json"
    profile_copy = tmp_path / "ai_avatar_profile.json"
    shutil.copy2(REPO_ROOT / "config" / "presentation_catalog.json", catalog_copy)
    shutil.copy2(REPO_ROOT / "config" / "ai_avatar_profile.json", profile_copy)

    app.dependency_overrides[get_settings] = lambda: Settings(
        avatar_profile_path=str(profile_copy),
        presentation_catalog_path=str(catalog_copy),
    )
    client = TestClient(app)

    cat_res = client.get("/api/v1/video-prompts/presentation-catalog")
    assert cat_res.status_code == 200
    avatars = cat_res.json()["catalog"]["avatars"]
    assert len(avatars) == 5

    img_res = client.get("/images/avatars/professional_female.png")
    assert img_res.status_code == 200
    assert img_res.headers["content-type"].startswith("image/png")
    assert len(img_res.content) > 100

    assert client.get("/images/avatars/nonexistent.png").status_code == 404

    prof_res = client.get("/api/v1/video-prompts/avatar-profile?avatar_id=laboratory_trainer")
    assert prof_res.status_code == 200
    profile_data = prof_res.json()["avatar_profile"]
    assert profile_data["avatar_id"] == "laboratory_trainer"

    updated_payload = {**profile_data, "avatar_role": "Updated GMP Lab Lead"}
    put_res = client.put(
        "/api/v1/video-prompts/avatar-profile",
        json={"avatar_id": "laboratory_trainer", "avatar_profile": updated_payload},
    )
    assert put_res.status_code == 200
    assert put_res.json()["avatar_profile"]["avatar_role"] == "Updated GMP Lab Lead"

    invalid_prof = client.get("/api/v1/video-prompts/avatar-profile?avatar_id=fake_avatar")
    assert invalid_prof.status_code == 422


def test_presentation_validation_preview_and_session_stale_download_lifecycle(tmp_path: Path) -> None:
    """Validate settings, preview scenes without altering facts, and block stale downloads with 409."""
    pkg = _load_package(draft=False)
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    invalid_res = client.post(
        "/api/v1/video-prompts/presentation-settings/validate",
        json={"presentation_settings": {"avatar": {"avatar_id": "invalid_one"}}},
    )
    assert invalid_res.status_code == 422

    custom_settings = {
        "avatar": {
            "avatar_id": "professional_male",
            "position": "left",
            "size": "large",
            "gesture_style": "expressive",
            "presenter_tone": "friendly",
            "speaking_speed": "slow",
            "pauses": "deliberate",
        },
        "text_theme": {"theme_id": "clinical_white"},
        "typography": {
            "heading_font": "Roboto",
            "body_font": "Open Sans",
            "font_size": "large",
            "font_weight": "bold",
            "alignment": "center",
            "subtitle_style": "minimal",
        },
        "scene_layout": {
            "mode": "automatic",
            "default_layout": None,
            "scene_overrides": {"SCENE_002": "highlight"},
            "scene_avatar_overrides": {
                "SCENE_002": {"position": "center", "size": "small", "gesture_style": "minimal"}
            },
        },
    }
    val_res = client.post(
        "/api/v1/video-prompts/presentation-settings/validate",
        json={"presentation_settings": custom_settings},
    )
    assert val_res.status_code == 200
    assert val_res.json()["resolved_summary"]["text_theme"] == "Clinical White"
    assert val_res.json()["resolved_summary"]["avatar_position"] == "left"

    preview_res = client.post(
        "/api/v1/video-prompts/preview-scenes",
        json={
            "intermediate_package": pkg.model_dump(mode="json"),
            "presentation_settings": custom_settings,
            "narration_mode": "deterministic",
            "max_scene_chars": 2000,
        },
    )
    assert preview_res.status_code == 200, preview_res.text
    preview_body = preview_res.json()
    scene2 = preview_body["video_script_plan"]["scenes"][1]
    assert scene2["layout_id"] == "highlight"
    assert scene2["avatar_position"] == "center"
    assert scene2["avatar_size"] == "small"
    assert scene2["gesture_style"] == "minimal"

    # Session creation -> generate -> mutate -> 409 stale -> regenerate -> download 200
    sess_res = client.post(
        "/api/v1/video-prompts/sessions",
        json={
            "intermediate_package": pkg.model_dump(mode="json"),
            "presentation_settings": custom_settings,
            "narration_mode": "deterministic",
            "max_scene_chars": 2000,
        },
    )
    assert sess_res.status_code == 200
    session_id = sess_res.json()["session_id"]

    assert client.get(f"/api/v1/video-prompts/sessions/{session_id}").status_code == 200

    gen_res = client.post(
        f"/api/v1/video-prompts/sessions/{session_id}/generate",
        params={"save_to_disk": "true"},
    )
    assert gen_res.status_code == 200, gen_res.text
    gen_body = gen_res.json()
    assert gen_body["prompt_outdated"] is False
    assert Path(gen_body["saved_scene_json_path"]).exists()
    assert Path(gen_body["saved_subtitles_path"]).exists()

    # Updating presentation settings marks session outdated and blocks download with 409
    no_avatar_settings = {
        **custom_settings,
        "avatar": {**custom_settings["avatar"], "avatar_id": "no_avatar"},
        "text_theme": {"theme_id": "high_contrast"},
    }
    upd_res = client.put(
        f"/api/v1/video-prompts/sessions/{session_id}/presentation-settings",
        json={"presentation_settings": no_avatar_settings},
    )
    assert upd_res.status_code == 200
    assert upd_res.json()["prompt_outdated"] is True

    stale_dl = client.get(f"/api/v1/video-prompts/sessions/{session_id}/download/markdown")
    assert stale_dl.status_code == 409

    # Regenerate clears outdated state and enables all 3 downloads
    regen_res = client.post(f"/api/v1/video-prompts/sessions/{session_id}/generate")
    assert regen_res.status_code == 200
    assert regen_res.json()["prompt_outdated"] is False

    md_dl = client.get(f"/api/v1/video-prompts/sessions/{session_id}/download/markdown")
    assert md_dl.status_code == 200
    assert "No On-Screen AI Avatar Mode (no_avatar)" in md_dl.text
    assert "High Contrast" in md_dl.text

    json_dl = client.get(f"/api/v1/video-prompts/sessions/{session_id}/download/scene-json")
    assert json_dl.status_code == 200
    assert json_dl.json()["presentation_summary"]["avatar_enabled"] is False

    sub_dl = client.get(f"/api/v1/video-prompts/sessions/{session_id}/download/subtitles")
    assert sub_dl.status_code == 200
    assert "UNTIMED SUBTITLE TEXT" in sub_dl.text


def test_video_endpoints_accept_presentation_settings_and_reject_stale_direct_download(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Extended PDF/JSON compile endpoints & direct download endpoint validate freshness."""
    pkg = _load_package(draft=False)
    monkeypatch.setattr(api_main, "run_pdf_extraction_stages", lambda path, settings: pkg)
    app.dependency_overrides[get_settings] = lambda: Settings()
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    client = TestClient(app)

    pres = {
        "avatar": {
            "avatar_id": "manufacturing_trainer",
            "position": "left",
            "size": "small",
            "gesture_style": "minimal",
            "presenter_tone": "formal",
        },
        "text_theme": {"theme_id": "modern_minimal"},
    }
    pdf_res = client.post(
        "/api/v1/sops/generate-video-prompt",
        params={"narration_mode": "deterministic", "save_to_disk": "false"},
        data={"presentation_settings": json.dumps(pres)},
        files={"file": ("SOP-ENG-047.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert pdf_res.status_code == 200, pdf_res.text
    compiled = pdf_res.json()
    assert "Modern Minimal" in compiled["compiled_video_prompt_markdown"]
    assert "position=left, size=small" in compiled["compiled_video_prompt_markdown"]

    bad_form_res = client.post(
        "/api/v1/sops/generate-video-prompt",
        params={"narration_mode": "deterministic", "save_to_disk": "false"},
        data={"presentation_settings": "{not-json"},
        files={"file": ("SOP-ENG-047.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert bad_form_res.status_code == 422

    # Direct stateless download endpoint succeeds when SHA matches, fails 409 when settings changed
    dl_ok = client.post(
        "/api/v1/video-prompts/download/subtitles",
        json={
            "intermediate_package": pkg.model_dump(mode="json"),
            "presentation_settings": compiled["presentation_settings"],
            "video_script_plan": compiled["video_script_plan"],
            "compiled_video_prompt_markdown": compiled["compiled_video_prompt_markdown"],
            "expected_settings_sha256": compiled["presentation_settings_sha256"],
        },
    )
    assert dl_ok.status_code == 200
    assert "Synchronization by the external video platform is required" in dl_ok.text

    dl_stale = client.post(
        "/api/v1/video-prompts/download/markdown",
        json={
            "intermediate_package": pkg.model_dump(mode="json"),
            "presentation_settings": {**pres, "text_theme": {"theme_id": "high_contrast"}},
            "video_script_plan": compiled["video_script_plan"],
            "compiled_video_prompt_markdown": compiled["compiled_video_prompt_markdown"],
            "expected_settings_sha256": compiled["presentation_settings_sha256"],
        },
    )
    assert dl_stale.status_code == 409

    # JSON compile route accepts {intermediate_package, presentation_settings} envelope
    json_res = client.post(
        "/api/v1/sops/compile-video-from-json",
        params={"narration_mode": "deterministic", "save_to_disk": "false"},
        json={
            "intermediate_package": pkg.model_dump(mode="json"),
            "presentation_settings": pres,
        },
    )
    assert json_res.status_code == 200, json_res.text
    assert "Modern Minimal" in json_res.json()["compiled_video_prompt_markdown"]


@pytest.mark.parametrize(
    ("narration_mode", "max_scene_chars", "status", "message"),
    [
        ("deterministic", 1, 422, "Increase Characters per scene"),
        ("llm", 950, 503, "select Deterministic narration"),
    ],
)
def test_video_prompt_returns_actionable_errors_without_saving_artifacts(
    tmp_path: Path, narration_mode: str, max_scene_chars: int, status: int, message: str,
) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, llm_api_key="")
    app.dependency_overrides[get_output_dir] = lambda: tmp_path

    response = TestClient(app).post(
        "/api/v1/sops/compile-video-from-json",
        params={"narration_mode": narration_mode, "max_scene_chars": max_scene_chars},
        json=_load_package(draft=False).model_dump(mode="json"),
    )

    assert response.status_code == status
    assert message in response.json()["detail"]
    assert not list(tmp_path.iterdir())
