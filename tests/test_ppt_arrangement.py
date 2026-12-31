"""Phase 1 regression tests for PPT arrangement, titles, pagination, and Gamma prompts."""

import copy
import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.api.main import app, get_output_dir, run_deterministic_prompt_stages
from src.core.config import Settings, get_settings
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine.compiler import compile_powerpoint_prompt
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan, build_training_slide_plan
from src.validation.traceability_gate import (
    enforce_external_prompt_gate,
    enforce_traceability_gate,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
ENG_047_PATH = (
    REPO_ROOT
    / "samples"
    / "output"
    / "actual_ppt"
    / "SOP-ENG-047"
    / "runs"
    / "3a379e063d78468fbe7fb14637734c21"
    / "SOURCE_INVENTORY.json"
)
WH_082_PATH = (
    REPO_ROOT
    / "samples"
    / "output"
    / "actual_ppt"
    / "SOP-WH-082"
    / "runs"
    / "40781f49949741b789536a845e419d54"
    / "SOURCE_INVENTORY.json"
)
CATEGORY_DIR = REPO_ROOT / "templates" / "categories"


def _load_json_package(path: Path) -> IntermediateJSONPackage:
    if path.is_file():
        with path.open("r", encoding="utf-8") as handle:
            return IntermediateJSONPackage.model_validate(json.load(handle))
    from tests.pdf_samples import source_package, wh_082_60req_fallback

    if path == ENG_047_PATH:
        return source_package("SOP-ENG-047")
    if path == WH_082_PATH:
        return wh_082_60req_fallback()
    raise FileNotFoundError(path)


def _section_3_slice(markdown_text: str) -> str:
    marker = "## 3. Slide-by-Slide Generation Plan"
    idx = markdown_text.index(marker)
    return markdown_text[idx:]


def test_sop_eng_047_arrangement_sequence_titles_and_fidelity() -> None:
    """SOP-ENG-047 follows logical 13-stage sequence with accurate titles and 100% content."""
    package = _load_json_package(ENG_047_PATH)
    result = run_deterministic_prompt_stages(
        package, Settings(), summarize_training_content=False
    )
    assert result.traceability_passed is True
    assert result.total_slides == 19

    slides = result.slide_plan.module_slides
    assert [s.slide_kind for s in slides] == [
        "purpose_scope",
        "roles",
        "definitions",
        "equipment",
        "equipment",
        "safety",
        "safety",
        "pre_checks",
        "procedures",
        "procedures",
        "parameters",
        "parameters",
        "parameters",
        "exceptions_escalation",
        "exceptions_escalation",
        "documentation_records",
        "references",
    ]
    assert [s.slide_title for s in slides] == [
        "Purpose & Scope",
        "Roles & Responsibilities",
        "Definitions and Abbreviations",
        "Covered Equipment, Tools, and Approved Spares (Part 1 of 2)",
        "Covered Equipment, Tools, and Approved Spares (Part 2 of 2)",
        "Safety, Energy Isolation (LOTO), and Work Permits (Part 1 of 2)",
        "Safety, Energy Isolation (LOTO), and Work Permits (Part 2 of 2)",
        "Pre-Maintenance Checks and Status Tagging",
        "Mechanical Inspection, Lubrication, and Wear-Part Servicing",
        "Trial Run, Line Clearance, and Operational Handover",
        "Maintenance Frequencies, Operating Tolerances, and Grace Windows (Part 1 of 3)",
        "Maintenance Frequencies, Operating Tolerances, and Grace Windows (Part 2 of 3)",
        "Maintenance Frequencies, Operating Tolerances, and Grace Windows (Part 3 of 3)",
        "Breakdowns, Overdue PM, and Requalification Escalation Controls (Part 1 of 2)",
        "Breakdowns, Overdue PM, and Requalification Escalation Controls (Part 2 of 2)",
        "Maintenance Documentation, Logs, and Archival",
        "References & Related Documents",
    ]
    assert [s.slide_title for s in result.slide_plan.annexure_slides] == [
        "Annexures & Reference Forms",
    ]

    # Procedure steps stay in strict SOP order (7.2.1 -> 7.2.2) without cross-topic bleed.
    assert [r.req_id for r in slides[8].requirements] == [
        "M04-REQ-001",
        "M04-REQ-002",
        "M04-REQ-003",
        "M04-REQ-004",
    ]
    assert [r.req_id for r in slides[9].requirements] == [
        "M04-REQ-005",
        "M04-REQ-006",
        "M04-REQ-007",
        "M04-REQ-008",
    ]

    # Single consistent layout directive per slide; no conflicting Archetype vs Presentation Layout noise.
    prompt = result.compiled_prompt_markdown
    sec3 = _section_3_slice(prompt)
    assert "- **Slide Archetype:**" not in sec3
    assert "- **Presentation Layout:**" not in sec3
    assert sec3.count("\n---\n") == result.total_slides - 1

    # Zero duplicate req_ids and 100% verbatim coverage across all 54 requirements + 2 annexures.
    assigned_ids = [r.req_id for s in slides for r in s.requirements]
    assert len(assigned_ids) == 54
    assert len(set(assigned_ids)) == 54
    assert "15-minute continuous no-load trial run" in sec3
    assert "bearing housing temperature (must remain ≤ 65 °C)" in sec3
    assert "within 24 hours of task completion" in sec3


def test_sop_wh_082_generic_t05_08_arrangement_and_balanced_definitions() -> None:
    """Generic arrangement works on SOP-WH-082 (T05-08) without 1-item definition orphans."""
    package = _load_json_package(WH_082_PATH)
    result = run_deterministic_prompt_stages(
        package, Settings(), summarize_training_content=False
    )
    assert result.traceability_passed is True

    slides = result.slide_plan.module_slides
    definition_slides = [s for s in slides if s.slide_kind == "definitions"]
    assert [len(s.requirements) for s in definition_slides] == [4, 4, 3]
    assert all("Definitions and Abbreviations (Part " in s.slide_title for s in definition_slides)

    # Topic order matches the dynamic 13-stage sequence without skipping or duplicating content.
    kinds_order = [s.slide_kind for s in slides]
    assert kinds_order == sorted(
        kinds_order,
        key=[
            "purpose_scope",
            "roles",
            "definitions",
            "equipment",
            "safety",
            "pre_checks",
            "procedures",
            "parameters",
            "inspection_verification",
            "exceptions_escalation",
            "documentation_records",
            "references",
        ].index,
    )
    assigned_ids = [r.req_id for s in slides for r in s.requirements]
    assert len(assigned_ids) == 60
    assert len(set(assigned_ids)) == 60


def test_all_eight_t05_category_templates_compile_cleanly() -> None:
    """All T05-01..T05-08 subcategory fixtures compile and pass both traceability gates."""
    template_files = sorted(CATEGORY_DIR.glob("t05_*.json"))
    assert len(template_files) == 8

    for template_path in template_files:
        raw = json.loads(template_path.read_text(encoding="utf-8"))
        raw["review_status"]["approval_status"] = "APPROVED"
        raw["review_status"]["is_training_eligible"] = True
        raw["review_status"]["watermark_required"] = False
        raw["review_status"]["blocking_reasons"] = []
        pkg = IntermediateJSONPackage.model_validate(raw)

        result = run_deterministic_prompt_stages(
            pkg, Settings(), summarize_training_content=False
        )
        assert result.traceability_passed is True, template_path.name
        for slide in result.slide_plan.module_slides:
            assert slide.layout_directive
            assert not slide.slide_title.startswith("Section "), (template_path.name, slide.slide_title)


def test_inspection_verification_section_routes_distinct_slide_kind() -> None:
    """An M07 In-Process Inspection section is sequenced before Exceptions & Documentation."""
    base_pkg = _load_json_package(ENG_047_PATH)
    raw = base_pkg.model_dump(mode="json")
    # Re-label one M07 requirement to exercise dynamic inspection_verification routing.
    for mod in raw["modules"]:
        if mod["module_id"] == "M07" and mod["requirements"]:
            mod["requirements"][0]["source"]["section"] = "8.1 In-Process Inspection and Verification"
            mod["requirements"][0]["group_label"] = "In-Process Inspection"
            break
    pkg = IntermediateJSONPackage.model_validate(raw)
    result = run_deterministic_prompt_stages(
        pkg, Settings(), summarize_training_content=False
    )
    assert result.traceability_passed is True
    kinds = [s.slide_kind for s in result.slide_plan.module_slides]
    assert "inspection_verification" in kinds
    assert kinds.index("inspection_verification") < kinds.index("exceptions_escalation")
    assert kinds.index("inspection_verification") > kinds.index("parameters")


def test_video_endpoint_remains_isolated_on_legacy_slide_plan(tmp_path: Path) -> None:
    """Colossyan video prompt route remains unaffected on legacy build_slide_plan()."""
    package = _load_json_package(ENG_047_PATH)
    eligibility = evaluate_eligibility(package, Settings())
    legacy_plan = build_slide_plan(package, eligibility, max_requirements_per_slide=5)
    training_plan = build_training_slide_plan(package, eligibility, max_requirements_per_slide=5)
    assert all(slide.layout_directive == "" for slide in legacy_plan.module_slides)
    assert all(slide.layout_directive != "" for slide in training_plan.module_slides)

    # Confirm legacy prompt output still compiles and passes both validation gates cleanly.
    audit_legacy = compile_powerpoint_prompt(package, legacy_plan, include_internal_traceability=True)
    ext_legacy = compile_powerpoint_prompt(package, legacy_plan, include_internal_traceability=False)
    assert enforce_traceability_gate(package, eligibility, legacy_plan, audit_legacy).passed
    assert enforce_external_prompt_gate(package, eligibility, legacy_plan, ext_legacy).passed

    app.dependency_overrides.clear()
    app.dependency_overrides[get_settings] = lambda: Settings(allow_unapproved_draft_review=False)
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    try:
        client = TestClient(app)
        ppt_resp = client.post(
            "/api/v1/sops/compile-from-json?summarize_mode=verbatim",
            json=copy.deepcopy(package.model_dump(mode="json")),
        )
        assert ppt_resp.status_code == 200
        ppt_data = ppt_resp.json()
        assert ppt_data["slide_plan"]["module_slides"][0]["slide_title"] == "Purpose & Scope"
        assert "---\n\n### Slide 2 — Purpose & Scope" in ppt_data["compiled_prompt_markdown"]

        video_resp = client.post(
            "/api/v1/sops/compile-video-from-json?narration_mode=deterministic",
            json=copy.deepcopy(package.model_dump(mode="json")),
        )
        assert video_resp.status_code == 200
        video_data = video_resp.json()
        assert video_data["traceability_passed"] is True
        scenes = video_data["video_script_plan"]["scenes"]
        assert scenes[0]["scene_number"] == 1
        assert scenes[1]["scene_title"] == legacy_plan.module_slides[0].slide_title.removeprefix("M01: ")
        assert all(s["scene_title"] != "Purpose & Scope" for s in scenes)
    finally:
        app.dependency_overrides.clear()
