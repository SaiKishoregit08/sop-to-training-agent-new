"""Generic accuracy, semantic classification, annexure/form, and negative validation tests."""

from __future__ import annotations

import pathlib
import re

import pytest

from src.api.main import run_deterministic_prompt_stages
from src.core.config import Settings
from src.core.instructional_evidence import TRAINING_EXAMPLE_LABEL
from src.core.numerical_semantics import classify_quantity, format_labeled_quantities
from src.core.schemas import (
    AnnexureItem,
    Classification,
    DocumentMetadata,
    ExtractionProvenance,
    IntermediateJSONPackage,
    T05Module,
    RequirementEligibility,
    RequirementItem,
    ReviewStatus,
    SourceCitation,
)
from src.first_stage.pdf_inventory import extract_pdf_inventory
from src.ingestion.parser import (
    collect_annexure_criteria,
    extract_annexure_forms,
    parse_sop_pdf_with_pdf_reader,
)
from src.ppt_builder.builder import build_powerpoint
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import SlidePlan, ModuleSlide
from src.validation.source_grounding_gate import validate_source_grounding
from src.validation.training_validator import validate_slide_presentation_integrity

_PRD071_PDF = pathlib.Path(
    r"C:\Users\Asus\OneDrive\Documents\SOP-PRD-071___Cleanroom_Gowning_Personnel_Hygiene_and_Routine_Environmental_Monitoring_of_Classified_Areas.pdf"
)
_ENG047_PDF = pathlib.Path(
    r"C:\Users\Asus\OneDrive\Documents\SOP-ENG-047 — Routine Preventive Maintenance and Periodic Equipment Inspection T05-07.pdf"
)
_QC064_PDF = pathlib.Path(
    r"C:\Users\Asus\OneDrive\Documents\SOP-QC-064___Receipt_Labeling_Storage_and_Disposal_of_QC_Samples_Reference_Standards_and_Reagents.pdf"
)
_WH082_PDF = pathlib.Path(
    r"C:\Users\Asus\OneDrive\Documents\SOP-WH-082 — Raw Material_ In-Process_ and Finished Product Handling and Transfer T05-08.pdf"
)


def _settings() -> Settings:
    return Settings(ingestion_provider="pdf_reader", allow_unapproved_draft_review=False)


def test_no_sop_prd071_hardcoding_in_src() -> None:
    """Production src/ must remain completely generic with zero document-specific literals."""
    forbidden = (
        "SOP-PRD-071",
        "FORM-PRD-071-A",
        "FORM-PRD-071-B",
        "glove print",
        "garment surface",
        "NMT 1 CFU per glove",
        "Excursion, Illness, and Restricted-Entry Escalation Controls",
    )
    src_root = pathlib.Path("src")
    hits: list[str] = []
    for py_file in src_root.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8", errors="ignore")
        for token in forbidden:
            if token.casefold() in text.casefold():
                hits.append(f"{py_file}: {token}")
    assert not hits, f"Document-specific literals found in src/: {hits}"


def test_numerical_semantic_classification_generic() -> None:
    """Context-aware classifier distinguishes specs, concentrations, criteria, durations, and retention."""
    assert classify_quantity("0.5 µm", "Particles ≥ 0.5 µm / m³", section="7.3 Limits").category == "measurement_category"
    assert classify_quantity("90 mm", "TSA 90 mm settle plates", section="5.0 Materials").category == "material_specification"
    assert classify_quantity("70% v/v", "70% v/v isopropyl alcohol", section="6.1 Safety").category == "required_concentration"
    assert classify_quantity("NMT 1 CFU per glove", "Acceptance Criteria: NMT 1 CFU per glove", section="Annexure 1").category == "acceptance_criterion"
    assert classify_quantity("4 hours", "exposure not exceeding 4 hours", section="7.3 Settle Plate").category in {"maximum_duration", "escalation_trigger"}
    assert classify_quantity("5 years", "Archive records for minimum of 5 years", section="7.5 Retention").category == "retention_period"

    grouped = dict(format_labeled_quantities(
        ["90 mm", "NMT 50 CFU"],
        "Settle Plate (90 mm): NMT 50 CFU per plate",
        section="7.3 Acceptance Criteria",
    ))
    assert "Material Specifications" in grouped
    assert "Acceptance Criteria" in grouped


def test_negative_mislabeled_limits_heading() -> None:
    """Validator flags a 'Verbatim Limits:' line that contains only non-limit specifications."""
    slide = ModuleSlide(
        slide_number=2,
        module_id="M05",
        module_key="parameters",
        slide_title="Media Specifications",
        part_index=1,
        total_parts=1,
        part_indicator="Part 1 of 1",
        group_labels=["Culture Media"],
        primary_presentation_hint="table",
        visual_asset_refs=[],
        footer_citation="5.0 Media | p. 2",
        slide_kind="equipment",
        requirements=[
            RequirementItem(
                req_id="M05-REQ-001",
                group_label="Culture Media",
                statement="TSA 90 mm settle plates and 55 mm contact plates.",
                verbatim_limits=["90 mm", "55 mm"],
                exceptions=[],
                source=SourceCitation(section="5.0 Media", page=2),
                presentation="table",
                visual_asset_ids=[],
                eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
            )
        ],
    )
    plan = SlidePlan(
        total_slides=2,
        watermark_banner="",
        module_slides=[slide],
        annexure_slides=[],
    )
    prompt = (
        "## Section 3 — Slide-by-Slide Specifications\n\n"
        "### Slide 2 — Media Specifications\n"
        "- **Verbatim Limits:** 90 mm; 55 mm\n"
    )
    findings = validate_slide_presentation_integrity(plan, prompt)
    assert any(f.code == "MISLABELED_LIMITS_HEADING" for f in findings)


def test_negative_empty_rendered_component() -> None:
    """Validator catches empty governing-control or bare labeled bullet placeholders."""
    slide = ModuleSlide(
        slide_number=2,
        module_id="M06",
        module_key="controls",
        slide_title="Excursion Controls",
        part_index=1,
        total_parts=1,
        part_indicator="Part 1 of 1",
        group_labels=["Excursion"],
        primary_presentation_hint="decision_flowchart",
        visual_asset_refs=[],
        footer_citation="7.4 Excursion | p. 3",
        requirements=[
            RequirementItem(
                req_id="M06-REQ-001",
                group_label="Excursion",
                statement="Escalate any excursion immediately.",
                verbatim_limits=[],
                exceptions=[],
                source=SourceCitation(section="7.4 Excursion", page=3),
                presentation="decision_flowchart",
                visual_asset_ids=[],
                eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
            )
        ],
    )
    plan = SlidePlan(
        total_slides=2,
        watermark_banner="",
        module_slides=[slide],
        annexure_slides=[],
    )
    prompt = (
        "## Section 3 — Slide-by-Slide Specifications\n\n"
        "### Slide 2 — Excursion Controls\n"
        "(1) Governing control\n"
        "- **Verbatim Limits:**\n"
    )
    findings = validate_slide_presentation_integrity(plan, prompt)
    assert sum(1 for f in findings if f.code == "EMPTY_RENDERED_COMPONENT") >= 2


def test_negative_skipped_list_numbering() -> None:
    """Validator catches non-contiguous numbering such as 1, 2, 3, 5."""
    slide = ModuleSlide(
        slide_number=2,
        module_id="M01",
        module_key="equipment",
        slide_title="Definitions",
        part_index=1,
        total_parts=1,
        part_indicator="Part 1 of 1",
        group_labels=["Definitions"],
        primary_presentation_hint="checklist",
        visual_asset_refs=[],
        footer_citation="4.0 Definitions | p. 1",
        requirements=[
            RequirementItem(
                req_id="M01-REQ-001",
                group_label="Definitions",
                statement="Definitions for controlled terms.",
                verbatim_limits=[],
                exceptions=[],
                source=SourceCitation(section="4.0 Definitions", page=1),
                presentation="checklist",
                visual_asset_ids=[],
                eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
            )
        ],
    )
    plan = SlidePlan(
        total_slides=2,
        watermark_banner="",
        module_slides=[slide],
        annexure_slides=[],
    )
    prompt = (
        "## Section 3 — Slide-by-Slide Specifications\n\n"
        "### Slide 2 — Definitions\n"
        "1. First definition\n"
        "2. Second definition\n"
        "3. Third definition\n"
        "5. Fifth definition\n"
    )
    findings = validate_slide_presentation_integrity(plan, prompt)
    assert any(f.code == "SKIPPED_LIST_NUMBERING" for f in findings)


def test_negative_mismatched_slide_title() -> None:
    """Validator flags unrelated template titles that share zero terms with slide requirements."""
    slide = ModuleSlide(
        slide_number=2,
        module_id="M06",
        module_key="controls",
        slide_title="Cleaning Verification & Failed-Clean Escalation",
        part_index=1,
        total_parts=1,
        part_indicator="Part 1 of 1",
        group_labels=["Illness Restriction"],
        primary_presentation_hint="decision_flowchart",
        visual_asset_refs=[],
        footer_citation="7.4 Illness | p. 3",
        requirements=[
            RequirementItem(
                req_id="M06-REQ-001",
                group_label="Illness Restriction",
                statement="Personnel with skin lesions or respiratory illness must not enter.",
                verbatim_limits=[],
                exceptions=[],
                source=SourceCitation(section="7.4 Illness", page=3),
                presentation="decision_flowchart",
                visual_asset_ids=[],
                eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
            )
        ],
    )
    plan = SlidePlan(
        total_slides=2,
        watermark_banner="",
        module_slides=[slide],
        annexure_slides=[],
    )
    prompt = "## Section 3 — Slide-by-Slide Specifications\n\n### Slide 2 — Cleaning Verification & Failed-Clean Escalation\n"
    findings = validate_slide_presentation_integrity(plan, prompt)
    assert any(f.code == "MISMATCHED_SLIDE_TITLE" for f in findings)


def test_negative_low_confidence_category_does_not_force_wrong_subcategory() -> None:
    """Low-confidence classifier output must display review warning rather than misleading subcategory."""
    pkg = IntermediateJSONPackage(
        schema_version="1.2.0",
        document_metadata=DocumentMetadata(
            sop_id="SOP-TEST-CAT",
            title="Synthetic Cross-Functional SOP",
            version="1.0",
            department="QA",
            effective_date="2026-01-01",
            total_pages=2,
            source_filename="test.pdf",
            source_sha256="a" * 64,
        ),
        review_status=ReviewStatus(
            approval_status="APPROVED",
            approved_by=["QA Head"],
            approval_date="2026-01-01",
            is_training_eligible=True,
            watermark_required=False,
            blocking_reasons=[],
        ),
        classification=Classification(
            category_code="C05",
            category_name="Manufacturing and Laboratory",
            structure_code="T05",
            subcategory_code="T05-06",
            subcategory_name="Production and Laboratory Area Cleaning",
            confidence=0.45,
            matched_topics=[],
            rationale="Low-confidence test classification.",
            training_rigor="TR3",
        ),
        extraction_provenance=ExtractionProvenance(
            parser="pdf_reader",
            extracted_at="2026-01-01T00:00:00Z",
            extractor_version="1.3.0",
            model_id="test",
        ),
        modules=[
            T05Module(
                module_id="M01",
                module_key="equipment",
                module_title="Overview",
                requirements=[
                    RequirementItem(
                        req_id="M01-REQ-001",
                        group_label="Purpose",
                        statement="Ensure controlled handling of items.",
                        verbatim_limits=[],
                        exceptions=[],
                        source=SourceCitation(section="1.0 Purpose", page=1),
                        presentation="checklist",
                        visual_asset_ids=[],
                        eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
                    )
                ],
            ),
            T05Module(module_id="M02", module_key="safety", module_title="Safety", requirements=[]),
            T05Module(module_id="M03", module_key="pre_checks", module_title="Pre-Checks", requirements=[]),
            T05Module(module_id="M04", module_key="practical_sequence", module_title="Procedure", requirements=[]),
            T05Module(module_id="M05", module_key="parameters", module_title="Parameters", requirements=[]),
            T05Module(module_id="M06", module_key="controls", module_title="Controls", requirements=[]),
            T05Module(module_id="M07", module_key="records", module_title="Records", requirements=[]),
        ],
        annexures=[],
        visual_asset_manifest=[],
        warnings=[],
    )
    res = run_deterministic_prompt_stages(
        pkg, _settings(), use_training_arrangement=True, summarize_training_content=True,
        summarization_mode="mode_b_deterministic", interactive=True,
    )
    assert "General / Cross-Functional (Review Recommended)" in res.compiled_prompt_markdown
    assert "General / Cross-Functional (Review Recommended)" in res.compiled_interactive_prompt_markdown


def test_negative_ungrounded_annexure_citation_fails_grounding() -> None:
    """Fabricated annexure requirement citations must still fail closed in source grounding."""
    if not _PRD071_PDF.exists():
        pytest.skip("SOP-PRD-071 PDF not present locally.")
    parsed = parse_sop_pdf_with_pdf_reader(_PRD071_PDF)
    pkg = extract_pdf_inventory(parsed, _settings())
    # Inject a bogus non-table annexure claim.
    m05 = next(m for m in pkg.modules if m.module_id == "M05")
    m05.requirements.append(
        RequirementItem(
            req_id="M05-REQ-999",
            group_label="Fabricated",
            statement="Invented requirement not in annexure table.",
            verbatim_limits=[],
            exceptions=[],
            source=SourceCitation(section="Annexure 1 FORM-PRD-071-A: Gowning Qualification & Cleanroom Entry", page=4),
            presentation="checklist",
            visual_asset_ids=[],
            eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
        )
    )
    gr = validate_source_grounding(parsed, pkg, strict=False, verify_claims=True)
    assert gr.status == "FAIL"
    assert any(i.code == "UNGROUNDED_CITATION" and i.item_id == "M05-REQ-999" for i in gr.issues)


@pytest.mark.skipif(not _PRD071_PDF.exists(), reason="SOP-PRD-071 PDF not present locally.")
def test_sop_prd071_end_to_end_enhancements() -> None:
    """Full SOP-PRD-071 verification covering all 11 review enhancements."""
    settings = _settings()
    parsed = parse_sop_pdf_with_pdf_reader(_PRD071_PDF)
    pkg = extract_pdf_inventory(parsed, settings)
    gr = validate_source_grounding(parsed, pkg, strict=False, verify_claims=True, verify_sequence=True)

    # 1. Cover category accuracy & strict grounding pass.
    assert pkg.classification.category_name == "Manufacturing and Laboratory (Cleanroom Hygiene and Environmental Control)"
    assert gr.status == "PASS"
    assert gr.issues == []

    # 2. Promoted Annexure 1 mandatory criteria.
    m05_text = "\n".join(r.statement for m in pkg.modules if m.module_id == "M05" for r in m.requirements)
    assert "NMT 1 CFU per glove" in m05_text
    assert "NMT 50" in m05_text and "NMT 25 CFU" in m05_text

    # 3. Both blank forms + worked examples extracted with merged headers.
    criteria = collect_annexure_criteria(parsed, pkg.annexures)
    rec_rules = [r.statement for m in pkg.modules if m.module_id == "M07" for r in m.requirements]
    forms = extract_annexure_forms(parsed, pkg.annexures, criteria, rec_rules)
    assert {f.annexure_id for f in forms} == {"FORM-PRD-071-A", "FORM-PRD-071-B"}
    form_b = next(f for f in forms if f.annexure_id == "FORM-PRD-071-B")
    assert "Test Type (Particle / Settle / Air / Contact)" in form_b.column_headings
    assert all(f.example_label == TRAINING_EXAMPLE_LABEL and f.example_rows for f in forms)

    # 4. Prompt & interactive compilation & validation.
    res = run_deterministic_prompt_stages(
        pkg, settings, use_training_arrangement=True, summarize_training_content=True,
        summarization_mode="mode_b_deterministic", interactive=True,
        vendor_id="microsoft_powerpoint_copilot", annexure_forms=forms,
    )
    assert res.traceability_passed is True
    assert res.content_validation_report.passed is True
    assert res.content_validation_report.findings == []
    assert res.interactive_validation_report.passed is True
    assert "Production and Laboratory Area Cleaning" not in res.compiled_prompt_markdown
    assert "Production and Laboratory Area Cleaning" not in res.compiled_interactive_prompt_markdown
    assert "Cleaning Verification & Failed-Clean Escalation" not in res.compiled_prompt_markdown
    assert "Excursion, Illness, and Restricted-Entry Escalation Controls" in res.compiled_prompt_markdown
    assert "Material Specifications" in res.compiled_prompt_markdown
    assert "Measurement Categories" in res.compiled_prompt_markdown
    assert "Record Retention" in res.compiled_prompt_markdown
    assert TRAINING_EXAMPLE_LABEL in res.compiled_prompt_markdown

    # 5. Alert Level definition must not be classified as a K4 warning banner.
    def_slides = [s for s in res.interactive_storyboard.slides if "Definitions" in s.title]
    assert def_slides
    assert not any("Alert Level" in w for s in def_slides for w in s.mandatory_safety_warnings)

    # 6. Editable PPTX builds cleanly with blank form + worked example slides.
    pptx_res = build_powerpoint(
        pkg, settings, annexure_criteria=criteria, annexure_forms=forms,
        training_mode="balanced", summarization_mode="mode_b_deterministic",
        training_content=res.training_content,
    )
    assert pptx_res.layout_report.passed is True
    assert pptx_res.slide_count > pptx_res.main_slide_count + 4


@pytest.mark.parametrize(
    "pdf_path",
    [_ENG047_PDF, _QC064_PDF, _WH082_PDF],
    ids=["SOP-ENG-047", "SOP-QC-064", "SOP-WH-082"],
)
def test_cross_sop_grounding_regression(pdf_path: pathlib.Path) -> None:
    """Representative SOPs across categories must continue to ground cleanly with zero errors."""
    if not pdf_path.exists():
        pytest.skip(f"{pdf_path.name} not present locally.")
    settings = _settings()
    parsed = parse_sop_pdf_with_pdf_reader(pdf_path)
    pkg = extract_pdf_inventory(parsed, settings)
    gr = validate_source_grounding(parsed, pkg, strict=False, verify_claims=True, verify_sequence=True)
    assert gr.status == "PASS", f"{pdf_path.name} failed grounding: {gr.issues}"
    res = run_deterministic_prompt_stages(
        pkg, settings, use_training_arrangement=True, summarize_training_content=True,
        summarization_mode="mode_b_deterministic", interactive=False,
    )
    assert res.content_validation_report.passed is True, res.content_validation_report.findings


def test_interactive_glossary_and_popup_regression() -> None:
    """Definitions slides must use clean I01 glossary cards, no equipment hotspots, no triple duplication, and initially closed popups."""
    qc031_pdf = pathlib.Path(
        r"C:\Users\Asus\OneDrive\Documents\SOP-QC-031___Calibration_Daily_Verification_and_Use_of_Laboratory_Balances_and_pH_Meters.pdf"
    )
    if not qc031_pdf.exists():
        pytest.skip("SOP-QC-031 PDF not present locally.")
    settings = _settings()
    parsed = parse_sop_pdf_with_pdf_reader(qc031_pdf)
    pkg = extract_pdf_inventory(parsed, settings)
    crit = collect_annexure_criteria(parsed, pkg.annexures)
    rec = [r.statement for m in pkg.modules if m.module_id == "M07" for r in m.requirements]
    forms = extract_annexure_forms(parsed, pkg.annexures, crit, rec)
    res = run_deterministic_prompt_stages(
        pkg, settings, use_training_arrangement=True, summarize_training_content=True,
        summarization_mode="mode_b_deterministic", interactive=True,
        vendor_id="microsoft_powerpoint_copilot", annexure_forms=forms,
    )
    assert res.interactive_validation_report.passed is True

    # 1. Definitions slides must use conceptual_glossary_card_board, I01 only, and zero equipment/hotspot objects.
    def_slides = [s for s in res.interactive_storyboard.slides if s.content_bucket == "references_and_definitions" and s.is_interactive]
    assert def_slides
    for ds in def_slides:
        assert ds.interaction_strategies == ["I01"]
        assert ds.visual_scene is not None
        assert ds.visual_scene.environment == "conceptual_glossary_card_board"
        assert not any(o.is_illustration_hotspot or o.object_type == "equipment_component" for o in ds.visual_scene.objects)
        assert ds.guided_conversation is None

    # 2. Varied visual environments across the deck (never one maintenance bay repeated on every slide).
    envs = {s.visual_scene.environment for s in res.interactive_storyboard.slides if s.visual_scene}
    assert len(envs) >= 5
    assert "conceptual_pharmaceutical_maintenance_bay" not in envs

    # 3. Verb false-positive 'Press' must never appear as an equipment hotspot.
    all_hotspots = [
        o.label.casefold()
        for s in res.interactive_storyboard.slides if s.visual_scene
        for o in s.visual_scene.objects if o.is_illustration_hotspot
    ]
    assert "press" not in all_hotspots
    assert "instrument" not in all_hotspots

    # 4. Compiled prompt enforces initially-closed, compact non-obstructing popups and avoids triple duplication on glossary slides.
    ip = res.compiled_interactive_prompt_markdown
    assert "INITIALLY HIDDEN/CLOSED" in ip
    assert "max one-third of slide width and height" in ip
    for blk in ip.split("\n---\n"):
        if "Definitions and Abbreviations" in blk:
            assert "Mandatory SOP Content & Citations (Always Visible):" not in blk
            assert "Guided Instructor Dialogue" not in blk
            assert "click-to-zoom" not in blk


def test_negative_validator_catches_glossary_hotspot_strategy_and_popup_rules() -> None:
    """Interactive validator must fail closed on equipment hotspots or simulations forced onto glossary slides."""
    from src.validation.interactive_validator import validate_interactive_specification
    from src.prompt_engine.eligibility import evaluate_eligibility
    from src.prompt_engine.training_content import prepare_training_content
    from src.prompt_engine.paginator import build_slide_plan_from_training_content
    from src.prompt_engine.interactive_designer import build_interactive_storyboard
    from src.prompt_engine.interactive_compiler import compile_interactive_powerpoint_prompt

    qc031_pdf = pathlib.Path(
        r"C:\Users\Asus\OneDrive\Documents\SOP-QC-031___Calibration_Daily_Verification_and_Use_of_Laboratory_Balances_and_pH_Meters.pdf"
    )
    if not qc031_pdf.exists():
        pytest.skip("SOP-QC-031 PDF not present locally.")
    settings = _settings()
    parsed = parse_sop_pdf_with_pdf_reader(qc031_pdf)
    pkg = extract_pdf_inventory(parsed, settings)
    elig = evaluate_eligibility(pkg, settings)
    tc = prepare_training_content(pkg, elig, settings, summarization_mode="mode_b_deterministic")
    plan = build_slide_plan_from_training_content(pkg, elig, tc)
    sb = build_interactive_storyboard(pkg, plan, settings, training_content=tc)
    md = compile_interactive_powerpoint_prompt(pkg, plan, sb)

    # Inject prohibited simulation strategy + equipment hotspot onto a definitions slide + remove popup rule.
    mutated_sb = sb.model_copy(deep=True)
    target = next(s for s in mutated_sb.slides if s.content_bucket == "references_and_definitions" and s.is_interactive)
    target.interaction_strategies.append("I02")
    target.visual_scene.objects[0].object_type = "equipment_component"
    target.visual_scene.objects[0].is_illustration_hotspot = True
    mutated_md = md.replace("INITIALLY HIDDEN/CLOSED", "VISIBLE")

    report = validate_interactive_specification(pkg, elig, plan, mutated_sb, mutated_md, training_content=tc)
    codes = {f.code for f in report.findings}
    assert report.passed is False
    assert "INAPPROPRIATE_STRATEGY_ON_GLOSSARY" in codes
    assert "INAPPROPRIATE_HOTSPOT_ON_GLOSSARY" in codes
    assert "POPUP_VISIBILITY_RULE_MISSING" in codes
