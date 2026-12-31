"""Phase 1 unit and integration tests for extraction fixes and unified training content."""

from __future__ import annotations

import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from fastapi.testclient import TestClient
import pymupdf
import pytest

from src.api.main import app, get_output_dir, ingest_sop_pdf, run_deterministic_prompt_stages
from src.api.visual_training_artifacts import make_visual_review
from src.core.config import Settings, get_settings
from src.first_stage import classifier, mapper
from src.first_stage.pdf_inventory import extract_pdf_inventory
from src.ingestion.parser import collect_annexure_criteria
from src.ingestion.source_visuals import bind_source_visuals
from src.ppt_builder.builder import build_powerpoint
from src.ppt_builder.teaching_units import TeachingProposal, TeachingProposalBatch, apply_teaching_proposals, prepare_teaching_units
from src.prompt_engine import training_content as tc_module
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.training_content import prepare_training_content
from src.validation.source_grounding_gate import validate_source_grounding
from tests.pdf_samples import source_package


def _make_reference_handling_pdf(dest: Path) -> Path:
    """Create a multi-page synthetic SOP with an operational '7.2.2 Reference Solution...' section."""
    doc = pymupdf.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((40, 28), "SOP-QA-901 (v1.0) - Control of Analytical Reference Solutions [APPROVED]", fontsize=8)
    p1.insert_text(
        (40, 70),
        "SOP-QA-901: Control of Analytical Reference Solutions\n"
        "Document Control\n"
        "SOP ID\nSOP-QA-901\n"
        "Version\n1.0\n"
        "Approval Status\nAPPROVED\n"
        "Department\nQuality Control\n"
        "Effective Date\n2026-10-01\n\n"
        "1.0 Purpose\n"
        "Define mandatory handling, equilibration, and disposal controls for reference standards.\n\n"
        "2.0 Scope\n"
        "Applies to QC analysts handling primary reference standards in Analytical Laboratories.\n"
        "Exclusions: Does not cover production manufacturing batch dispensing.\n\n"
        "3.0 Responsibilities\n"
        "QC Analyst: Must equilibrate vials, log opening dates, and seal desiccators.\n\n"
        "6.0 Pre-Checks\n"
        "Confirm balance calibration status prior to weighing.\n",
        fontsize=10,
    )
    p1.insert_text((40, 815), "SOP-QA-901 (v1.0) [APPROVED] | Page 1 of 2", fontsize=8)

    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((40, 28), "SOP-QA-901 (v1.0) - Control of Analytical Reference Solutions [APPROVED]", fontsize=8)
    p2.insert_text(
        (40, 70),
        "7.0 Operating Procedure\n"
        "7.2.2 Reference Standard and Reagent Handling\n"
        "1. Verify Certificate of Analysis validity before opening any primary reference standard vial.\n"
        "2. Equilibrate refrigerated vials to room temperature for 30 minutes before weighing.\n"
        "3. Record the date opened and assigned retest expiry on the container label immediately.\n"
        "4. Store moisture-sensitive standards tightly sealed inside a desiccator at <= 25 degC.\n\n"
        "8.0 References\n"
        "USP <11> USP Reference Standards\n\n"
        "Annexure 1: FORM-QA-901-A — Reference Standard Handling\n"
        "(Blank Form)\n",
        fontsize=10,
    )
    p2.insert_text((40, 815), "SOP-QA-901 (v1.0) [APPROVED] | Page 2 of 2", fontsize=8)
    doc.save(dest)
    doc.close()
    return dest


def test_operational_reference_heading_extraction_strips_headers_and_passes_grounding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf_path = _make_reference_handling_pdf(tmp_path / "sop_qa_901.pdf")
    settings = Settings(_env_file=None)
    monkeypatch.setattr(
        "src.first_stage.pdf_inventory.classify_sop",
        lambda *_args, **_kwargs: classifier.load_category_template("T05-08").classification,
    )
    parsed = ingest_sop_pdf(pdf_path, settings, asset_directory=tmp_path / "assets", separate_reviewed_figure_text=True)
    package = extract_pdf_inventory(parsed, settings)
    grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False, verify_claims=True, verify_sequence=True)

    assert grounding.status == "PASS", grounding.issues
    m04 = next(m for m in package.modules if m.module_id == "M04")
    ref_steps = [r for r in m04.requirements if "7.2.2" in r.source.section]
    assert len(ref_steps) == 4
    assert "30 minutes" in ref_steps[1].statement
    assert all("Page 1 of 2" not in r.statement and "Page 2 of 2" not in r.statement for m in package.modules for r in m.requirements)
    assert any("FORM-QA-901-A" in a.annexure_id and "Reference Standard Handling" in a.title for a in package.annexures)


def test_no_circular_import_from_semantic_propositions() -> None:
    import importlib
    import sys

    for mod in ("src.prompt_engine.semantic_propositions", "src.ppt_builder.instructional_designer"):
        sys.modules.pop(mod, None)
    sem = importlib.import_module("src.prompt_engine.semantic_propositions")
    assert hasattr(sem, "_canonical_actions_in")


def test_mode_c_requires_explicit_config_and_never_runs_implicitly(monkeypatch: pytest.MonkeyPatch) -> None:
    pkg = source_package("SOP-ENG-047")
    elig = evaluate_eligibility(pkg, Settings(_env_file=None))

    def _forbid(*_args, **_kwargs):
        raise AssertionError("LLM client must not be called in Mode B even when API key exists.")

    with monkeypatch.context() as mp:
        mp.setattr(tc_module, "create_instructor_client", _forbid)
        tc_b = prepare_training_content(
            pkg,
            elig,
            Settings(_env_file=None, llm_api_key="sk-present-but-mode-b"),
            summarization_mode="mode_b_deterministic",
        )
        assert tc_b.summarization_mode == "mode_b_deterministic"
        assert tc_b.telemetry.get("llm_invocations", 0) == 0

    with pytest.raises(ValueError, match="Mode C .* requires an explicit configured LLM_API_KEY"):
        prepare_training_content(
            pkg,
            elig,
            Settings(_env_file=None, llm_api_key=""),
            summarization_mode="mode_c_hybrid_llm",
        )


def test_teaching_units_accepts_verified_paraphrases_and_rejects_numeric_mutation() -> None:
    pkg = source_package("SOP-ENG-047")
    from src.ingestion.parser import parse_sop_pdf_with_pdf_reader
    from tests.pdf_samples import source_pdf

    settings = Settings(_env_file=None)
    with TemporaryDirectory() as tmp:
        parsed = parse_sop_pdf_with_pdf_reader(source_pdf("SOP-ENG-047"), Path(tmp))
    grounding = validate_source_grounding(parsed, pkg, strict=True, raise_on_strict=False, verify_claims=True, verify_sequence=True)
    from src.ppt_builder.teaching_units import ActivityScope

    baseline = prepare_teaching_units(
        pkg,
        grounding,
        settings,
        scope=(ActivityScope(sequence=("M04-REQ-006",)),),
    )

    trial_unit = next(u for u in baseline.units if "M04-REQ-006" in u.source_requirement_ids)
    paraphrased_lines = list(trial_unit.wording)
    for idx, line in enumerate(paraphrased_lines):
        if "15-minute continuous no-load trial" in line.text:
            paraphrased_lines[idx] = line.model_copy(update={"text": "Perform 15-minute continuous no-load trial."})
        elif "motor vibration" in line.text:
            paraphrased_lines[idx] = line.model_copy(update={"text": "Track motor vibration, interlock stop response, and bearing housing temperature (must remain ≤ 65 °C)."})
    accepted = apply_teaching_proposals(
        baseline,
        TeachingProposalBatch(proposals=(TeachingProposal(unit_id=trial_unit.unit_id, wording=tuple(paraphrased_lines)),)),
    )
    dec = next(d for d in accepted.decisions if d.unit_id == trial_unit.unit_id)
    assert dec.outcome == "accepted", dec.reason

    # Numeric tampering must still fail closed!
    bad_lines = [
        line.model_copy(update={"text": line.text.replace("15-minute", "10-minute").replace("≤ 65 °C", "≤ 80 °C")})
        for line in trial_unit.wording
    ]
    rejected = apply_teaching_proposals(
        baseline,
        TeachingProposalBatch(proposals=(TeachingProposal(unit_id=trial_unit.unit_id, wording=tuple(bad_lines)),)),
    )
    rej_dec = next(d for d in rejected.decisions if d.unit_id == trial_unit.unit_id)
    assert rej_dec.outcome == "rejected"


def test_unified_training_content_shared_across_all_three_pipelines(tmp_path: Path) -> None:
    pkg = source_package("SOP-ENG-047")
    settings = Settings(_env_file=None)

    prompt_res = run_deterministic_prompt_stages(pkg, settings, summarization_mode="mode_b_deterministic")
    editable_res = build_powerpoint(pkg, settings, training_mode="balanced", summarization_mode="mode_b_deterministic")

    assert prompt_res.training_content is not None
    assert editable_res.training_content is not None
    assert [tp.source_requirement_ids for tp in prompt_res.training_content.teaching_points] == [
        tp.source_requirement_ids for tp in editable_res.training_content.teaching_points
    ]

    app.dependency_overrides.clear()
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, allow_unapproved_draft_review=False)
    app.dependency_overrides[get_output_dir] = lambda: tmp_path
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/v1/sops/generate-pptx-from-json?bundle=true&summarization_mode=mode_b_deterministic",
            json=pkg.model_dump(mode="json"),
        )
        assert resp.status_code == 200
        with ZipFile(io.BytesIO(resp.content)) as zf:
            names = zf.namelist()
            assert any(n.endswith("_FINALIZED_TRAINING_CONTENT.json") for n in names), names

        fail_c = client.post(
            "/api/v1/sops/compile-from-json?summarization_mode=mode_c_hybrid_llm",
            json=pkg.model_dump(mode="json"),
        )
        assert fail_c.status_code in (422, 503)
    finally:
        app.dependency_overrides.clear()
