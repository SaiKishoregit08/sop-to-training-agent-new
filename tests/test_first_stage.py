"""Unit and Stage 2->3->4 integration tests for classifier and mapper (no network calls)."""

from types import SimpleNamespace
import json
from pathlib import Path
from typing import Any

import pytest

from src.core.config import Settings
from src.core.schemas import (
    AnnexureItem,
    IntermediateJSONPackage,
    SourceCitation,
    VisualAsset,
)
from src.first_stage.classifier import (
    ClassificationError,
    LLMClassificationResponse,
    LLMProviderError,
    LLMRateLimitError,
    call_structured_completion,
    classify_sop,
    load_category_template,
)
from src.first_stage.mapper import (
    _CHUNK_ANNEXURE_SYSTEM_PROMPT,
    _CHUNK_REQUIREMENTS_SYSTEM_PROMPT,
    _ChunkExtractionContext,
    _backfill_verbatim_limits,
    _deduplicate_extracted_requirements,
    _is_heading_only_chunk,
    _is_non_operational_reference_chunk,
    _filter_fabricated_m06_requirements,
    _infer_chunk_default_module,
    _normalize_citation,
    _snap_statement_page,
    _merge_annexure,
    _AnnexureRecord,
    ChunkAnnexuresResponse,
    ChunkRequirementsResponse,
    HeaderExtractionResponse,
    RawExtractedRequirement,
    map_parsed_sop_to_package,
)
from src.ingestion.parser import ParsedSOPDocument, ParsedTable, SectionChunk
from src.ingestion.quality_check import PDFQualityReport
from src.prompt_engine.compiler import compile_powerpoint_prompt
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan
from src.validation.source_grounding_gate import (
    SourceGroundingError,
    validate_source_grounding,
)
from src.validation.traceability_gate import enforce_traceability_gate


class FakeCompletions:
    """Lightweight fake Instructor chat.completions routing responses by response_model."""

    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def create(self, *, model: str, response_model: Any, messages: list[dict[str, str]], **options: Any) -> Any:
        self.calls.append(
            {"model": model, "response_model": response_model, "messages": messages, **options}
        )
        return self._handler(response_model=response_model, messages=messages)


class FakeInstructorClient:
    """Minimal Instructor-compatible client stub."""

    def __init__(self, handler: Any) -> None:
        self.chat = SimpleNamespace(completions=FakeCompletions(handler))


def _make_parsed_doc(total_pages: int = 12) -> ParsedSOPDocument:
    """Construct a realistic multi-chunk ParsedSOPDocument for Stage 2 tests."""
    sha = "b" * 64
    quality = PDFQualityReport(
        source_filename="SOP-ENG-047.pdf",
        file_path="/tmp/SOP-ENG-047.pdf",
        file_size_bytes=40960,
        source_sha256=sha,
        total_pages=total_pages,
        warnings=[],
    )
    chunks = [
        SectionChunk(
            chunk_id="CHK-001",
            section_number="1.0",
            section_title="Purpose & Scope",
            page_start=1,
            page_end=2,
            content_markdown="1.0 Purpose: Routine preventive maintenance of manufacturing equipment.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-002",
            section_number="5.0",
            section_title="Safety & LOTO",
            page_start=3,
            page_end=4,
            content_markdown="5.0 Apply Lockout/Tagout before opening guards.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-003",
            section_number="6.2",
            section_title="Routine Inspection & PM",
            page_start=5,
            page_end=7,
            content_markdown="6.2 Inspect seals and torque flange bolts to 25 Nm (+/- 2 Nm).",
            tables=[],
            visual_asset_ids=["VIS-001"],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-004",
            section_number="8.0",
            section_title="References",
            page_start=8,
            page_end=8,
            content_markdown="8.0 References: 21 CFR Part 211.67 Equipment Cleaning and Maintenance.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-005",
            section_number="Annexure 1",
            section_title="Annexure 1: Equipment PM Checklist Form",
            page_start=11,
            page_end=12,
            content_markdown="Blank Checklist Form FORM-ENG-101.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=True,
        ),
    ]
    visual_assets = [
        VisualAsset(
            asset_id="VIS-001",
            asset_type="diagram",
            caption="Equipment Seal Assembly Checkpoints",
            source=SourceCitation(section="6.2", page=6),
            file_ref=None,
        )
    ]
    return ParsedSOPDocument(
        quality_report=quality,
        front_matter_markdown="SOP-ENG-047 | Version 3.0 | Effective: 2026-01-15 | Approved by QA",
        chunks=chunks,
        visual_asset_manifest=visual_assets,
        warnings=[],
    )


@pytest.mark.parametrize(
    ("sub_code", "expected_name"),
    [
        ("T05-07", "Equipment Routine Maintenance"),
        ("T05-08", "Material and Product Handling"),
    ],
)
def test_classify_sop_and_load_templates(sub_code: str, expected_name: str) -> None:
    """classify_sop classifies T05-07 and T05-08 and loads matching JSON templates."""
    doc = _make_parsed_doc()
    settings = Settings(llm_model="gpt-4o")

    def _handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = messages
        assert response_model is LLMClassificationResponse
        return LLMClassificationResponse(
            is_in_scope=True,
            subcategory_code=sub_code,
            matched_topics=["Routine Maintenance" if sub_code == "T05-07" else "Material Transfer"],
            confidence=0.95,
            rationale="Matches active Phase 1 scope.",
            training_rigor="TR4",
        )

    classification = classify_sop(doc, settings, llm_client=FakeInstructorClient(_handler))
    assert classification.category_code == "C05"
    assert classification.structure_code == "T05"
    assert classification.subcategory_code == sub_code
    assert classification.subcategory_name == expected_name
    assert classification.training_rigor == "TR4"

    template = load_category_template(classification.subcategory_code)
    assert isinstance(template, IntermediateJSONPackage)
    assert template.classification.subcategory_code == sub_code
    assert len(template.modules) == 7


def test_classify_sop_fails_closed_out_of_scope_and_low_confidence() -> None:
    """Out-of-scope SOPs or low-confidence responses raise ClassificationError."""
    doc = _make_parsed_doc()
    settings = Settings()

    def _out_of_scope(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = (response_model, messages)
        return LLMClassificationResponse(
            is_in_scope=False,
            subcategory_code=None,
            matched_topics=[],
            confidence=0.92,
            rationale="Covers a clinical procedure outside the enabled T05 subcategories.",
            out_of_scope_reason="Clinical procedures are outside the enabled T05-01 through T05-08 scope.",
        )

    with pytest.raises(ClassificationError, match="Clinical"):
        classify_sop(doc, settings, llm_client=FakeInstructorClient(_out_of_scope))

    def _low_conf(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = (response_model, messages)
        return LLMClassificationResponse(
            is_in_scope=True,
            subcategory_code="T05-07",
            matched_topics=["Equipment Checks"],
            confidence=0.45,
            rationale="Ambiguous scope.",
        )

    with pytest.raises(ClassificationError, match="below minimum threshold"):
        classify_sop(doc, settings, llm_client=FakeInstructorClient(_low_conf), min_confidence=0.6)


def test_map_parsed_sop_to_package_preserves_zero_data_loss_and_sanitizes() -> None:
    """Mapper assigns sequential IDs, drops placeholder items, routes annexures, and sanitizes."""
    doc = _make_parsed_doc(total_pages=12)
    settings = Settings(llm_model="gpt-4o")

    def _classify_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = (response_model, messages)
        return LLMClassificationResponse(
            is_in_scope=True,
            subcategory_code="T05-07",
            matched_topics=["Routine Maintenance", "Equipment Inspection"],
            confidence=0.94,
            rationale="Routine equipment maintenance SOP.",
            training_rigor="TR4",
        )

    classification = classify_sop(doc, settings, llm_client=FakeInstructorClient(_classify_handler))

    def _map_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        user_msg = messages[-1]["content"]
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-ENG-047",
                title="Routine Preventive Maintenance",
                version="3.0",
                effective_date="2026-01-15",
                department="Engineering",
                approval_status="APPROVED",
                approved_by=["QA Head"],
                approval_date="2026-01-10",
                blocking_reasons=[],
            )
        if response_model is ChunkAnnexuresResponse:
            return ChunkAnnexuresResponse(
                annexures=[
                    AnnexureItem(
                        annexure_id="FORM-ENG-101",
                        title="Equipment PM Checklist Form",
                        annexure_type="checklist_form",
                        purpose="Blank sign-off checklist for routine PM.",
                        source=SourceCitation(section="Annexure 1", page=11, page_end=12),
                        related_module_ids=["M04", "M99"],  # M99 should be filtered out
                    )
                ]
            )
        if "Chunk ID: CHK-002" in user_msg:
            return ChunkRequirementsResponse(
                requirements=[
                    RawExtractedRequirement(
                        module_id="M02",
                        group_label="LOTO Isolation",
                        statement="Apply personal LOTO lock before opening equipment guards.",
                        verbatim_limits=["Zero-energy verification"],
                        exceptions=["Live diagnostics require Live Work Permit."],
                        source_section="5.0",
                        source_page=3,
                        source_page_end=4,
                        presentation="warning_callout",
                        visual_asset_ids=[],
                    )
                ],
                annexures=[],
            )
        if "Chunk ID: CHK-003" in user_msg:
            return ChunkRequirementsResponse(
                requirements=[
                    RawExtractedRequirement(
                        module_id="M04",
                        group_label="Inspection & Torque",
                        statement="Inspect seals and torque flange bolts to 25 Nm (+/- 2 Nm).",
                        verbatim_limits=["25 Nm (+/- 2 Nm)"],
                        exceptions=[],
                        source_section="6.2",
                        source_page=6,
                        source_page_end=2,  # Out-of-order page_end < page -> normalized!
                        presentation="step_sequence",
                        visual_asset_ids=["VIS-001", "VIS-HALLUCINATED"],
                    )
                ],
                annexures=[],
            )
        # CHK-001 (Purpose) and CHK-004 (References) are non-operational
        return ChunkRequirementsResponse(requirements=[], annexures=[])

    package = map_parsed_sop_to_package(
        doc, classification, settings, llm_client=FakeInstructorClient(_map_handler)
    )

    assert package.document_metadata.source_sha256 == "b" * 64
    assert package.document_metadata.total_pages == 12
    assert package.review_status.is_training_eligible is True
    assert package.review_status.watermark_required is False

    # The reference is kept verbatim as a supporting record, without template placeholders.
    (reference,) = package.modules[0].requirements
    assert reference.statement == "21 CFR Part 211.67 Equipment Cleaning and Maintenance."
    assert reference.source.page == 8
    assert [r.req_id for r in package.modules[1].requirements] == ["M02-REQ-001"]
    assert [r.req_id for r in package.modules[3].requirements] == ["M04-REQ-001"]

    m04_req = package.modules[3].requirements[0]
    assert m04_req.visual_asset_ids == ["VIS-001"]
    assert m04_req.source.page == 6
    assert m04_req.source.page_end == 6

    warning_codes = {w.code for w in package.warnings}
    assert "UNKNOWN_VISUAL_ASSET_DROPPED" in warning_codes
    assert "CITATION_PAGE_NORMALIZED" in warning_codes

    assert len(package.annexures) == 1
    assert package.annexures[0].annexure_id == "FORM-ENG-101"
    assert package.annexures[0].related_module_ids == ["M04"]


def test_mapper_forces_fail_closed_review_status_on_draft() -> None:
    """When LLM returns approval_status='DRAFT', ReviewStatus forces fail-closed flags."""
    doc = _make_parsed_doc()
    settings = Settings()

    def _cls_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = (response_model, messages)
        return LLMClassificationResponse(
            is_in_scope=True,
            subcategory_code="T05-07",
            matched_topics=["Routine Maintenance"],
            confidence=0.90,
            rationale="T05-07 maintenance SOP.",
        )

    classification = classify_sop(doc, settings, llm_client=FakeInstructorClient(_cls_handler))

    def _draft_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = messages
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-DRAFT-001",
                title="Draft Maintenance SOP",
                version="0.1",
                effective_date=None,
                department="Engineering",
                approval_status="DRAFT",
                approved_by=[],
                approval_date=None,
                blocking_reasons=[],
            )
        if response_model is ChunkAnnexuresResponse:
            return ChunkAnnexuresResponse(annexures=[])
        return ChunkRequirementsResponse(requirements=[], annexures=[])

    package = map_parsed_sop_to_package(
        doc, classification, settings, llm_client=FakeInstructorClient(_draft_handler)
    )
    assert package.review_status.approval_status == "DRAFT"
    assert package.review_status.is_training_eligible is False
    assert package.review_status.watermark_required is True
    assert len(package.review_status.blocking_reasons) >= 1


def test_end_to_end_stages_2_to_4_integration() -> None:
    """Output of map_parsed_sop_to_package passes Stages 3 and 4 end-to-end."""
    doc = _make_parsed_doc()
    settings = Settings(allow_unapproved_draft_review=False)

    def _cls_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = (response_model, messages)
        return LLMClassificationResponse(
            is_in_scope=True,
            subcategory_code="T05-07",
            matched_topics=["Equipment Inspection", "Routine Maintenance"],
            confidence=0.96,
            rationale="Matches T05-07.",
            training_rigor="TR4",
        )

    classification = classify_sop(doc, settings, llm_client=FakeInstructorClient(_cls_handler))

    def _map_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        user_msg = messages[-1]["content"]
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-ENG-047",
                title="Routine Preventive Maintenance",
                version="3.0",
                effective_date="2026-01-15",
                department="Engineering",
                approval_status="APPROVED",
                approved_by=["QA Director"],
                approval_date="2026-01-10",
                blocking_reasons=[],
            )
        if response_model is ChunkAnnexuresResponse:
            return ChunkAnnexuresResponse(
                annexures=[
                    AnnexureItem(
                        annexure_id="FORM-ENG-101",
                        title="Equipment PM Checklist",
                        annexure_type="checklist_form",
                        purpose="PM sign-off record.",
                        source=SourceCitation(section="Annexure 1", page=11, page_end=12),
                        related_module_ids=["M04"],
                    )
                ]
            )
        if "Chunk ID: CHK-003" in user_msg:
            return ChunkRequirementsResponse(
                requirements=[
                    RawExtractedRequirement(
                        module_id="M04",
                        group_label="Routine PM",
                        statement="Torque flange fasteners to 25 Nm (+/- 2 Nm) and inspect seals.",
                        verbatim_limits=["25 Nm (+/- 2 Nm)"],
                        exceptions=[],
                        source_section="6.2",
                        source_page=5,
                        source_page_end=7,
                        presentation="step_sequence",
                        visual_asset_ids=["VIS-001"],
                    )
                ],
                annexures=[],
            )
        return ChunkRequirementsResponse(requirements=[], annexures=[])

    package = map_parsed_sop_to_package(
        doc, classification, settings, llm_client=FakeInstructorClient(_map_handler)
    )
    decision = evaluate_eligibility(package, settings)
    plan = build_slide_plan(package, decision, max_requirements_per_slide=settings.max_requirements_per_slide)
    prompt = compile_powerpoint_prompt(package, plan)
    gate_result = enforce_traceability_gate(package, decision, plan, prompt)

    assert gate_result.passed is True
    assert "[M04-REQ-001 | 6.2 | p. 5-7]" in prompt
    assert "25 Nm (+/- 2 Nm)" in prompt
    assert "[FORM-ENG-101 | Annexure 1 | p. 11-12]" in prompt


def _approved_classification() -> Any:
    """Helper returning a validated T05-07 Classification without extra boilerplate."""
    doc = _make_parsed_doc()
    settings = Settings(llm_model="gpt-4o")

    def _cls(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = (response_model, messages)
        return LLMClassificationResponse(
            is_in_scope=True,
            subcategory_code="T05-07",
            matched_topics=["Routine Maintenance"],
            confidence=0.95,
            rationale="Routine maintenance SOP.",
            training_rigor="TR4",
        )

    return classify_sop(doc, settings, llm_client=FakeInstructorClient(_cls))


def test_is_heading_only_chunk_skips_parent_header_without_calling_llm() -> None:
    """Heading-only parent chunks are detected deterministically and never sent to the LLM."""
    heading_chunk = SectionChunk(
        chunk_id="CHK-HEAD",
        section_number="7.2",
        section_title="Preventive Maintenance Execution",
        page_start=4,
        page_end=4,
        content_markdown="## 7.2 Preventive Maintenance Execution\n7.2 Preventive Maintenance Execution",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    assert _is_heading_only_chunk(heading_chunk) is True

    prose_chunk = SectionChunk(
        chunk_id="CHK-PROSE",
        section_number="7.2.1",
        section_title="Seal Inspection",
        page_start=4,
        page_end=4,
        content_markdown="## 7.2.1 Seal Inspection\nInspect O-rings and replace worn seals.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    assert _is_heading_only_chunk(prose_chunk) is False

    doc = ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename="SOP-ENG-047.pdf",
            file_path="/tmp/SOP-ENG-047.pdf",
            file_size_bytes=2048,
            source_sha256="c" * 64,
            total_pages=4,
            warnings=[],
        ),
        front_matter_markdown="SOP-ENG-047 | Version 1.0 | Approved",
        chunks=[heading_chunk, prose_chunk],
        visual_asset_manifest=[],
        warnings=[],
    )
    seen_chunk_prompts: list[str] = []

    def _map_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-ENG-047",
                title="Maintenance",
                version="1.0",
                effective_date="2026-01-15",
                department="Engineering",
                approval_status="APPROVED",
                approved_by=["QA"],
                approval_date="2026-01-10",
                blocking_reasons=[],
            )
        seen_chunk_prompts.append(messages[-1]["content"])
        return ChunkRequirementsResponse(requirements=[], annexures=[])

    client = FakeInstructorClient(_map_handler)
    map_parsed_sop_to_package(doc, _approved_classification(), Settings(), llm_client=client)

    assert len(seen_chunk_prompts) == 1
    assert "Chunk ID: CHK-PROSE" in seen_chunk_prompts[0]
    assert all("CHK-HEAD" not in prompt for prompt in seen_chunk_prompts)


def test_verbatim_limits_sanitizer_drops_cross_bullet_bleed_and_hallucinations() -> None:
    """Cross-bullet limit bleed and ungrounded limits are dropped with warnings."""
    resp_chunk = SectionChunk(
        chunk_id="CHK-RESP",
        section_number="3.0",
        section_title="Responsibilities",
        page_start=2,
        page_end=2,
        content_markdown=(
            "3.0 Responsibilities:\n"
            "- Technician: Perform scheduled preventive maintenance and record observations.\n"
            "- Supervisor: Review completed maintenance checklist within 24 hours."
        ),
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    doc = ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename="SOP-ENG-047.pdf",
            file_path="/tmp/SOP-ENG-047.pdf",
            file_size_bytes=2048,
            source_sha256="d" * 64,
            total_pages=2,
            warnings=[],
        ),
        front_matter_markdown="SOP-ENG-047 | Version 1.0 | Approved",
        chunks=[resp_chunk],
        visual_asset_manifest=[],
        warnings=[],
    )

    def _map_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = messages
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-ENG-047",
                title="Maintenance",
                version="1.0",
                effective_date="2026-01-15",
                department="Engineering",
                approval_status="APPROVED",
                approved_by=["QA"],
                approval_date="2026-01-10",
                blocking_reasons=[],
            )
        return ChunkRequirementsResponse(
            requirements=[
                RawExtractedRequirement(
                    module_id="M04",
                    group_label="Technician Duties",
                    statement="Technician performs scheduled preventive maintenance and records observations.",
                    verbatim_limits=["24 hours", "999 bar"],  # 1 cross-bullet bleed + 1 hallucination
                    exceptions=[],
                    source_section="3.0",
                    source_page=2,
                    presentation="step_sequence",
                    visual_asset_ids=[],
                ),
                RawExtractedRequirement(
                    module_id="M07",
                    group_label="Supervisor Review",
                    statement="Supervisor reviews completed maintenance checklist within 24 hours.",
                    verbatim_limits=["24 hours"],
                    exceptions=[],
                    source_section="3.0",
                    source_page=2,
                    presentation="timeline_sla",
                    visual_asset_ids=[],
                ),
            ],
            annexures=[],
        )

    package = map_parsed_sop_to_package(
        doc, _approved_classification(), Settings(), llm_client=FakeInstructorClient(_map_handler)
    )

    tech_req = package.modules[3].requirements[0]  # M04
    sup_req = package.modules[6].requirements[0]  # M07
    assert tech_req.verbatim_limits == []
    assert sup_req.verbatim_limits == ["24 hours"]

    dropped_warnings = [w for w in package.warnings if w.code == "UNGROUNDED_VERBATIM_LIMIT_DROPPED"]
    assert len(dropped_warnings) == 2
    assert any("24 hours" in w.message for w in dropped_warnings)
    assert any("999 bar" in w.message for w in dropped_warnings)


def test_dedicated_annexure_chunk_wins_citation_and_merges_modules() -> None:
    """Dedicated annexure chunks overwrite source/metadata while keeping union of module links."""
    op_chunk = SectionChunk(
        chunk_id="CHK-OP",
        section_number="7.5",
        section_title="Documentation",
        page_start=5,
        page_end=6,
        content_markdown="7.5 Record all maintenance readings in FORM-ENG-047-A.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    annex_chunk = SectionChunk(
        chunk_id="CHK-ANN",
        section_number="Annexure 1",
        section_title="Annexure 1: Equipment PM Log Sheet (FORM-ENG-047-A)",
        page_start=6,
        page_end=6,
        content_markdown="Annexure 1 — Equipment PM Log Sheet FORM-ENG-047-A.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=True,
    )
    doc = ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename="SOP-ENG-047.pdf",
            file_path="/tmp/SOP-ENG-047.pdf",
            file_size_bytes=2048,
            source_sha256="e" * 64,
            total_pages=6,
            warnings=[],
        ),
        front_matter_markdown="SOP-ENG-047 | Version 1.0 | Approved",
        chunks=[op_chunk, annex_chunk],
        visual_asset_manifest=[],
        warnings=[],
    )

    def _map_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = messages
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-ENG-047",
                title="Maintenance",
                version="1.0",
                effective_date="2026-01-15",
                department="Engineering",
                approval_status="APPROVED",
                approved_by=["QA"],
                approval_date="2026-01-10",
                blocking_reasons=[],
            )
        if response_model is ChunkAnnexuresResponse:
            return ChunkAnnexuresResponse(
                annexures=[
                    AnnexureItem(
                        annexure_id="FORM-ENG-047-A",
                        title="Equipment PM Log Sheet",
                        annexure_type="logbook_template",
                        purpose="Official blank PM log sheet for equipment maintenance.",
                        source=SourceCitation(section="Annexure 1", page=6, page_end=None),
                        related_module_ids=["M07"],
                    )
                ]
            )
        return ChunkRequirementsResponse(
            requirements=[],
            annexures=[
                AnnexureItem(
                    annexure_id="FORM-ENG-047-A",
                    title="Referenced PM Form",
                    annexure_type="blank_form",
                    purpose="Referenced in section 7.5.",
                    source=SourceCitation(section="7.5", page=5, page_end=6),
                    related_module_ids=["M07", "M05"],
                )
            ],
        )

    package = map_parsed_sop_to_package(
        doc, _approved_classification(), Settings(), llm_client=FakeInstructorClient(_map_handler)
    )

    assert len(package.annexures) == 1
    ann = package.annexures[0]
    assert ann.annexure_id == "FORM-ENG-047-A"
    assert ann.title == "Equipment PM Log Sheet"
    assert ann.annexure_type == "logbook_template"
    assert ann.source.section == "Annexure 1"
    assert ann.source.page == 6
    assert ann.source.page_end is None
    assert set(ann.related_module_ids) == {"M05", "M07"}


def test_chunk_requirements_prompt_distinguishes_m03_and_m04() -> None:
    """Operational extraction prompt explicitly separates M03 pre-checks from M04 execution."""
    assert "M03: pre_checks" in _CHUNK_REQUIREMENTS_SYSTEM_PROMPT
    assert "BEFORE hands-on work begins" in _CHUNK_REQUIREMENTS_SYSTEM_PROMPT
    assert "M04: practical_sequence" in _CHUNK_REQUIREMENTS_SYSTEM_PROMPT
    assert "ALL hands-on execution steps" in _CHUNK_REQUIREMENTS_SYSTEM_PROMPT
    assert "PRESERVE ESCALATION PREREQUISITES" in _CHUNK_REQUIREMENTS_SYSTEM_PROMPT
    assert "including the opening action" in _CHUNK_REQUIREMENTS_SYSTEM_PROMPT


def test_synthetic_sec_n_citation_replaced_by_chunk_section_title() -> None:
    """Synthetic SEC-N section citations are replaced cleanly with chunk.section_title."""
    unnumbered_chunk = SectionChunk(
        chunk_id="CHK-UNNUM",
        section_number="SEC-3",
        section_title="Safety & Hazard Controls",
        page_start=3,
        page_end=3,
        content_markdown="## Safety & Hazard Controls\nWear safety glasses and isolate power before servicing.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    doc = ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename="SOP-GEN-001.pdf",
            file_path="/tmp/SOP-GEN-001.pdf",
            file_size_bytes=2048,
            source_sha256="f" * 64,
            total_pages=3,
            warnings=[],
        ),
        front_matter_markdown="SOP-GEN-001 | Version 1.0 | Approved",
        chunks=[unnumbered_chunk],
        visual_asset_manifest=[],
        warnings=[],
    )

    def _map_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = messages
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-GEN-001",
                title="Generic Equipment SOP",
                version="1.0",
                effective_date="2026-02-01",
                department="Manufacturing",
                approval_status="APPROVED",
                approved_by=["QA Lead"],
                approval_date="2026-01-25",
                blocking_reasons=[],
            )
        return ChunkRequirementsResponse(
            requirements=[
                RawExtractedRequirement(
                    module_id="M02",
                    group_label="PPE & Isolation",
                    statement="Wear safety glasses and isolate power before servicing.",
                    verbatim_limits=[],
                    exceptions=[],
                    source_section="SEC-3",
                    source_page=3,
                    presentation="warning_callout",
                    visual_asset_ids=[],
                ),
                RawExtractedRequirement(
                    module_id="M02",
                    group_label="PPE & Isolation",
                    statement="Isolate power before servicing.",
                    verbatim_limits=[],
                    exceptions=[],
                    source_section="",  # Falls back to chunk.section_number ("SEC-3")
                    source_page=3,
                    presentation="warning_callout",
                    visual_asset_ids=[],
                ),
            ],
            annexures=[],
        )

    package = map_parsed_sop_to_package(
        doc, _approved_classification(), Settings(), llm_client=FakeInstructorClient(_map_handler)
    )

    m02_reqs = package.modules[1].requirements
    assert len(m02_reqs) == 2
    assert all(r.source.section == "Safety & Hazard Controls" for r in m02_reqs)
    assert not any(r.source.section.startswith("SEC-") for r in m02_reqs)


def test_operational_prompt_enforces_generic_gxp_completeness_and_no_sop_hardcoding() -> None:
    """Operational prompt enforces generic GxP completeness rules without SOP-specific hardcoding."""
    prompt = _CHUNK_REQUIREMENTS_SYSTEM_PROMPT
    assert "Scope, applicability, and explicit exclusions" in prompt
    assert "Role & department responsibilities" in prompt
    assert "Mandatory lead-in / governing statements" in prompt
    assert "cohesive as ONE requirement in M05" in prompt
    assert "Every M06 requirement MUST be self-contained" in prompt
    assert "operational release/handover sign-off" in prompt
    assert "record retention/archival rules" in prompt
    assert "COMPLETE `verbatim_limits` CAPTURE" in prompt

    # Guard against document-specific hardcoding
    assert "7.1" not in prompt
    assert "7.2.1" not in prompt
    assert "7.2.2" not in prompt
    assert "SOP-" not in prompt
    assert "FORM-" not in prompt


def test_validate_source_grounding_passes_on_well_grounded_package() -> None:
    """validate_source_grounding passes cleanly when citations, limits, and annexures align."""
    doc = _make_parsed_doc(total_pages=12)
    settings = Settings(llm_model="gpt-4o")

    def _map_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        user_msg = messages[-1]["content"]
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-ENG-047",
                title="Routine Preventive Maintenance",
                version="3.0",
                effective_date="2026-01-15",
                department="Engineering",
                approval_status="APPROVED",
                approved_by=["QA Head"],
                approval_date="2026-01-10",
                blocking_reasons=[],
            )
        if response_model is ChunkAnnexuresResponse:
            return ChunkAnnexuresResponse(
                annexures=[
                    AnnexureItem(
                        annexure_id="FORM-ENG-101",
                        title="Equipment PM Checklist Form",
                        annexure_type="checklist_form",
                        purpose="Blank sign-off checklist for routine PM.",
                        source=SourceCitation(section="Annexure 1", page=11, page_end=12),
                        related_module_ids=["M04"],
                    )
                ]
            )
        if "Chunk ID: CHK-002" in user_msg:
            return ChunkRequirementsResponse(
                requirements=[
                    RawExtractedRequirement(
                        module_id="M02",
                        group_label="LOTO Isolation",
                        statement="Apply personal LOTO lock before opening equipment guards.",
                        verbatim_limits=[],
                        exceptions=[],
                        source_section="5.0",
                        source_page=3,
                        source_page_end=4,
                        presentation="warning_callout",
                        visual_asset_ids=[],
                    )
                ],
                annexures=[],
            )
        if "Chunk ID: CHK-003" in user_msg:
            return ChunkRequirementsResponse(
                requirements=[
                    RawExtractedRequirement(
                        module_id="M04",
                        group_label="Inspection & Torque",
                        statement="Inspect seals and torque flange bolts to 25 Nm (+/- 2 Nm).",
                        verbatim_limits=["25 Nm (+/- 2 Nm)"],
                        exceptions=[],
                        source_section="6.2",
                        source_page=5,
                        source_page_end=7,
                        presentation="step_sequence",
                        visual_asset_ids=["VIS-001"],
                    )
                ],
                annexures=[],
            )
        return ChunkRequirementsResponse(requirements=[], annexures=[])

    package = map_parsed_sop_to_package(
        doc, _approved_classification(), settings, llm_client=FakeInstructorClient(_map_handler)
    )
    report = validate_source_grounding(doc, package, strict=True)
    assert report.passed is True
    assert report.issues == []
    assert report.missing_numeric_tokens == []
    assert report.uncovered_binding_sections == []
    assert report.unindexed_annexure_sections == []


def test_validate_source_grounding_detects_synthetic_missing_token_uncovered_and_unindexed() -> None:
    """Source Grounding Gate flags synthetic SEC-N, missing tokens, uncovered chunks, and annexures."""
    chunks = [
        SectionChunk(
            chunk_id="CHK-001",
            section_number="SEC-11",
            section_title="Safety Isolation",
            page_start=1,
            page_end=2,
            content_markdown="Apply LOTO before opening guards.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-002",
            section_number="5.2",
            section_title="Grace Period Rules",
            page_start=3,
            page_end=4,
            content_markdown="5.2 Critical utilities shall have 0 days grace period.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-003",
            section_number="Annexure 2",
            section_title="Annexure 2: Unindexed Log Sheet",
            page_start=5,
            page_end=6,
            content_markdown="Blank log sheet.",
            tables=[],
            visual_asset_ids=[],
            is_likely_annexure=True,
        ),
    ]
    doc = ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename="SOP-GROUND-TEST.pdf",
            file_path="/tmp/SOP-GROUND-TEST.pdf",
            file_size_bytes=2048,
            source_sha256="a" * 64,
            total_pages=6,
            warnings=[],
        ),
        front_matter_markdown="SOP-GROUND-TEST | Version 1.0 | Approved",
        chunks=chunks,
        visual_asset_manifest=[],
        warnings=[],
    )

    def _map_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        user_msg = messages[-1]["content"]
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-GROUND-TEST",
                title="Grounding Test SOP",
                version="1.0",
                effective_date="2026-01-15",
                department="QA",
                approval_status="APPROVED",
                approved_by=["QA Lead"],
                approval_date="2026-01-10",
                blocking_reasons=[],
            )
        if response_model is ChunkAnnexuresResponse:
            return ChunkAnnexuresResponse(annexures=[])  # Leave Annexure 2 unindexed
        if "Chunk ID: CHK-001" in user_msg:
            return ChunkRequirementsResponse(
                requirements=[
                    RawExtractedRequirement(
                        module_id="M02",
                        group_label="LOTO",
                        statement="Apply LOTO before opening guards.",
                        verbatim_limits=[],
                        exceptions=[],
                        source_section="SEC-11",
                        source_page=1,
                        presentation="warning_callout",
                        visual_asset_ids=[],
                    )
                ],
                annexures=[],
            )
        # Leave CHK-002 uncovered (0 requirements extracted)
        return ChunkRequirementsResponse(requirements=[], annexures=[])

    package = map_parsed_sop_to_package(
        doc, _approved_classification(), Settings(), llm_client=FakeInstructorClient(_map_handler)
    )
    # Force synthetic section ID on requirement to verify gate catches SEC-11 even if bypassed
    package.modules[1].requirements[0].source.section = "SEC-11"

    report = validate_source_grounding(doc, package, strict=False)
    assert report.passed is False
    issue_codes = {issue.code for issue in report.issues}
    assert "SYNTHETIC_SECTION_ID" in issue_codes
    assert "MISSING_NUMERIC_TOKEN" in issue_codes
    assert "UNCOVERED_BINDING_CHUNK" in issue_codes
    assert "UNINDEXED_ANNEXURE" in issue_codes
    assert any("0 days" in tok for tok in report.missing_numeric_tokens)
    assert any("5.2" in sec for sec in report.uncovered_binding_sections)
    assert any("Annexure 2" in sec for sec in report.unindexed_annexure_sections)

    with pytest.raises(SourceGroundingError, match="SYNTHETIC_SECTION_ID"):
        validate_source_grounding(doc, package, strict=True)


def test_grounding_gate_catches_titled_sec_ids_and_annexure_fabrication_without_reference_warnings() -> None:
    package = IntermediateJSONPackage.model_validate(
        json.loads((Path(__file__).resolve().parent.parent / "templates/categories/t05_07_maintenance.json").read_text(encoding="utf-8"))
    )
    for module in package.modules:
        module.requirements = []
    source_chunks = [
        SectionChunk(
            chunk_id="CHK-DEF", section_number="4.0", section_title="Definitions",
            page_start=1, page_end=1, content_markdown="Definitions: required terms.",
            tables=[], visual_asset_ids=[], is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-REF", section_number="8.0", section_title="References",
            page_start=2, page_end=2, content_markdown="References: 21 CFR and external guidance.",
            tables=[], visual_asset_ids=[], is_likely_annexure=False,
        ),
        SectionChunk(
            chunk_id="CHK-SEC", section_number="SEC-2", section_title="Cover Header",
            page_start=1, page_end=1, content_markdown="Cover Header", tables=[],
            visual_asset_ids=[], is_likely_annexure=False,
        ),
    ]
    source_doc = ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename="generic.pdf", file_path="generic.pdf", file_size_bytes=100,
            source_sha256="a" * 64, total_pages=2, warnings=[],
        ),
        front_matter_markdown="", chunks=source_chunks, visual_asset_manifest=[], warnings=[],
    )
    template_req = IntermediateJSONPackage.model_validate(
        json.loads((Path(__file__).resolve().parent.parent / "templates/categories/t05_07_maintenance.json").read_text(encoding="utf-8"))
    ).modules[0].requirements[0]
    package.modules[0].requirements = [
        template_req.model_copy(update={"source": SourceCitation(section="SEC-2 — Cover", page=1)})
    ]
    package.annexures = [
        AnnexureItem(
            annexure_id="FORM-999", title="Fabricated Blank Form", annexure_type="blank_form",
            purpose="A form", source=SourceCitation(section="8.0 References", page=2),
            related_module_ids=["M07"],
        )
    ]

    report = validate_source_grounding(source_doc, package, strict=False)
    issue_codes = {issue.code for issue in report.issues}
    assert "SYNTHETIC_SECTION_ID" in issue_codes
    assert "ANNEXURE_FROM_REFERENCES" in issue_codes
    assert "UNGROUNDED_ANNEXURE" in issue_codes
    assert "UNCOVERED_BINDING_CHUNK" not in issue_codes


def test_operational_prompt_preserves_subclauses_tables_and_idle_status_routing() -> None:
    """Operational prompt enforces sub-clause retention, table columns, and M06 idle routing."""
    prompt = _CHUNK_REQUIREMENTS_SYSTEM_PROMPT
    assert "PRESERVE MULTI-CLAUSE ACTIONS & SUB-STEPS" in prompt
    assert "never drop or condense away trailing sub-clauses" in prompt
    assert "PRESERVE SPECIFICATION TABLE COLUMNS & EXACT PROHIBITION/CLEARANCE PHRASING" in prompt
    assert "monitoring/verification method or instrument column" in prompt
    assert "Never invert or weaken prohibition or clearance phrasing" in prompt
    assert "exempt, idle, mothballed, decommissioned, or suspended" in prompt
    assert "Do NOT place idle, exempt, mothballed, or decommissioned status rules here" in prompt
    assert "ZERO EXTRAPOLATION / NO UNSTATED RULES" in prompt
    assert "one concise requirement per logical step" in prompt
    assert "Route transfer-log recording, logbook entry, ERP/WMS posting" in prompt
    assert "NUMERIC-ONLY verbatim_limits" in prompt
    assert "NO FABRICATED EXEMPTIONS OR GENERIC FALLBACKS" in prompt
    assert "Never create an exemption, exception, corrective action, or disposition" in prompt
    assert "Do not add vague boilerplate" in prompt

    # Guard against document-specific hardcoding
    for forbidden in ("7.1", "7.2.1", "7.2.2", "SOP-", "FORM-", "no direct floor contact"):
        assert forbidden not in prompt


def test_annexure_prompt_and_merger_exclude_standalone_glossaries_but_keep_real_forms() -> None:
    """Standalone definitions/glossary tables are dropped while genuine annexures/forms survive."""
    assert "Do NOT extract standalone definitions, terminology glossaries" in _CHUNK_ANNEXURE_SYSTEM_PROMPT

    glossary_chunk = SectionChunk(
        chunk_id="CHK-DEF",
        section_number="2.0",
        section_title="Definitions & Abbreviations",
        page_start=2,
        page_end=2,
        content_markdown="2.0 Definitions & Abbreviations: QA = Quality Assurance.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    form_chunk = SectionChunk(
        chunk_id="CHK-FORM",
        section_number="Annexure 1",
        section_title="Annexure 1: Controlled Maintenance Log",
        page_start=10,
        page_end=10,
        content_markdown="Blank controlled logbook template FORM-ENG-900.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=True,
    )
    doc = ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename="SOP-GEN-002.pdf",
            file_path="/tmp/SOP-GEN-002.pdf",
            file_size_bytes=2048,
            source_sha256="g" * 64,
            total_pages=10,
            warnings=[],
        ),
        front_matter_markdown="SOP-GEN-002 | Version 1.0 | Approved",
        chunks=[glossary_chunk, form_chunk],
        visual_asset_manifest=[],
        warnings=[],
    )

    def _map_handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        _ = messages
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="SOP-GEN-002",
                title="Generic Handling SOP",
                version="1.0",
                effective_date="2026-02-01",
                department="Manufacturing",
                approval_status="APPROVED",
                approved_by=["QA Lead"],
                approval_date="2026-01-25",
                blocking_reasons=[],
            )
        if response_model is ChunkAnnexuresResponse:
            return ChunkAnnexuresResponse(
                annexures=[
                    AnnexureItem(
                        annexure_id="FORM-ENG-900",
                        title="Controlled Maintenance Log",
                        annexure_type="logbook_template",
                        purpose="Blank controlled maintenance log template.",
                        source=SourceCitation(section="Annexure 1", page=10),
                        related_module_ids=["M07"],
                    )
                ]
            )
        return ChunkRequirementsResponse(
            requirements=[],
            annexures=[
                AnnexureItem(
                    annexure_id="TBL-DEF-01",
                    title="Definitions and Abbreviations Table",
                    annexure_type="reference_table",
                    purpose="Lists acronyms and terminology used in the SOP.",
                    source=SourceCitation(section="2.0", page=2),
                    related_module_ids=["M01"],
                )
            ],
        )

    package = map_parsed_sop_to_package(
        doc, _approved_classification(), Settings(), llm_client=FakeInstructorClient(_map_handler)
    )

    assert [a.annexure_id for a in package.annexures] == ["FORM-ENG-900"]
    assert not any(a.annexure_id == "TBL-DEF-01" for a in package.annexures)


def test_reference_chunks_are_skipped_and_annexures_must_be_grounded() -> None:
    for section, title in (("8.0", "References"), ("4.0", "Definitions"), ("SEC-2", "Cover Header")):
        chunk = SectionChunk(
            chunk_id=f"CHK-{section}", section_number=section, section_title=title,
            page_start=1, page_end=1, content_markdown=title, tables=[],
            visual_asset_ids=[], is_likely_annexure=False,
        )
        assert _is_non_operational_reference_chunk(chunk) is (section != "SEC-2")

    reference_chunk = SectionChunk(
        chunk_id="CHK-REF", section_number="8.0", section_title="References",
        page_start=2, page_end=2,
        content_markdown="8.0 References: 21 CFR, WHO guidance, and another SOP.",
        tables=[], visual_asset_ids=[], is_likely_annexure=False,
    )
    fabricated = AnnexureItem(
        annexure_id="FORM-001", title="Unlisted Controlled Form", annexure_type="blank_form",
        purpose="A form", source=SourceCitation(section="8.0 References", page=2),
        related_module_ids=["M07"],
    )
    warnings = []
    registry: dict[str, _AnnexureRecord] = {}
    _merge_annexure(registry, fabricated, reference_chunk, warnings)
    assert registry == {}
    assert warnings[-1].code == "UNGROUNDED_ANNEXURE_DROPPED"

    cover_chunk = reference_chunk.model_copy(
        update={"chunk_id": "CHK-SEC", "section_number": "SEC-2", "section_title": "Cover Header", "content_markdown": "Cover Header"}
    )
    _merge_annexure(registry, fabricated, cover_chunk, warnings)
    assert registry == {}

    operational_chunk = reference_chunk.model_copy(
        update={
            "chunk_id": "CHK-OPS",
            "section_number": "6.1",
            "section_title": "Operational Checks",
            "content_markdown": "Perform the specified operational checks before release.",
        }
    )
    _merge_annexure(registry, fabricated, operational_chunk, warnings)
    assert registry == {}


def test_non_operational_chunk_guard_preserves_embedded_operational_headings_and_tables() -> None:
    front_matter_with_heading = SectionChunk(
        chunk_id="CHK-FRONT-OPS",
        section_number="FRONT_MATTER",
        section_title="Front Matter & Document Control",
        page_start=1,
        page_end=1,
        content_markdown="Document header\n5.0 Equipment and setup requirements",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    definitions_with_heading = SectionChunk(
        chunk_id="CHK-DEF-OPS",
        section_number="4.0",
        section_title="Definitions",
        page_start=2,
        page_end=2,
        content_markdown="4.0 Definitions\n6.1 Preparation: verify the equipment before use.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    definitions_with_operational_table = SectionChunk(
        chunk_id="CHK-DEF-TABLE",
        section_number="4.0",
        section_title="Definitions",
        page_start=2,
        page_end=2,
        content_markdown="Reference table with a procedure limit.",
        tables=[
            ParsedTable(
                table_id="TBL-001",
                page=2,
                headers=["Procedure", "Limit"],
                rows=[["Verify", "15 minutes"]],
                markdown="| Procedure | Limit |\n| --- | --- |\n| Verify | 15 minutes |",
            )
        ],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )

    assert _is_non_operational_reference_chunk(front_matter_with_heading) is False
    assert _is_non_operational_reference_chunk(definitions_with_heading) is False
    assert _is_non_operational_reference_chunk(definitions_with_operational_table) is False


def test_requirement_deduplication_keeps_primary_owner_and_backfills_grounded_limits() -> None:
    degree = chr(176)
    origin = SectionChunk(
        chunk_id="CHK-OPS", section_number="7.1", section_title="Execution",
        page_start=4, page_end=4,
        content_markdown=f"Maintain the solution at 2-8{degree}C for 30 minutes. Apply protective PPE before work.",
        tables=[], visual_asset_ids=[], is_likely_annexure=False,
    )
    context = _ChunkExtractionContext(
        norm_chunk_text=f"maintain the solution at 2-8{degree}c for 30 minutes. apply protective ppe before work.",
        norm_statements=[],
    )

    def requirement(module_id: str, statement: str) -> RawExtractedRequirement:
        return RawExtractedRequirement(
            module_id=module_id, group_label="Execution", statement=statement,
            verbatim_limits=[], exceptions=[], source_section="7.1", source_page=4,
            presentation="step_sequence", visual_asset_ids=[],
        )

    safety_copy = requirement("M02", "Apply protective PPE before work.")
    procedural_copy = requirement("M04", "Apply protective PPE before work.")
    raw_by_module = {
        "M01": [], "M02": [(safety_copy, origin, 0, context)],
        "M03": [], "M04": [(procedural_copy, origin, 0, context)],
        "M05": [], "M06": [], "M07": [],
    }
    _deduplicate_extracted_requirements(raw_by_module)
    assert len(raw_by_module["M02"]) == 1
    assert raw_by_module["M04"] == []

    longer = requirement("M04", "Change the filter after 200 hours of operation.").model_copy(
        update={"verbatim_limits": ["200 hours"], "exceptions": ["If the threshold is exceeded, replace immediately."]}
    )
    shorter = requirement("M04", "Change the filter after 200 hours.").model_copy(
        update={"verbatim_limits": ["200 hours"], "exceptions": ["Record the replacement."]}
    )
    same_module = {
        "M01": [], "M02": [], "M03": [],
        "M04": [(shorter, origin, 0, context), (longer, origin, 1, context)],
        "M05": [], "M06": [], "M07": [],
    }
    _deduplicate_extracted_requirements(same_module)
    assert [item[0] for item in same_module["M04"]] == [shorter, longer]

    statement = f"Maintain the solution at 2-8{degree}C for 30 minutes."
    limits = _backfill_verbatim_limits(statement, [], context.norm_chunk_text)
    assert limits == [f"2-8{degree}C", "30 minutes"]


def test_verbatim_backfill_is_numeric_hyphen_aware_and_avoids_redundant_subtokens() -> None:
    source = (
        "Complete the operation within 5-minute intervals and allow 15 cumulative minutes. "
        "Maintain the range at 2 °C to 8 °C and do not exceed 110% of target."
    ).casefold()
    statement = (
        "Complete within 5 minutes and allow 15 cumulative minutes. "
        "Maintain 2 °C to 8 °C and do not exceed 110%."
    )
    limits = _backfill_verbatim_limits(
        statement,
        ["Material category", "Room name", "2 °C to 8 °C", "110% of target"],
        source,
    )

    assert limits == ["2 °C to 8 °C", "110% of target", "5 minutes", "15 cumulative minutes"]


def test_verbatim_backfill_keeps_comparator_units_and_qualified_time_units() -> None:
    statement = "Hold at \u2264 65 \u00b0C and review within \u00b115 calendar days."

    limits = _backfill_verbatim_limits(statement, [], statement.casefold())

    assert limits == ["\u2264 65 \u00b0C", "\u00b115 calendar days"]


def test_verbatim_backfill_drops_unitless_number_when_unitful_limit_exists() -> None:
    statement = "The maximum is 110%."

    limits_with_unitful_value = _backfill_verbatim_limits(
        statement, ["110", "110%"], statement.casefold()
    )
    limits_requiring_backfill = _backfill_verbatim_limits(
        statement, ["110"], statement.casefold()
    )

    assert limits_with_unitful_value == ["110%"]
    assert limits_requiring_backfill == ["110%"]


@pytest.mark.parametrize(
    "limit",
    [
        "18–22 N·m", "5–50 N·m", "18 N-m", "22 Nm", "4.0–4.5 bar",
        "80–250 Pa", "≤ 100 kPa", "NMT 30 psi", "120 rpm", "5 mm", "10 cm",
    ],
)
def test_verbatim_backfill_preserves_engineering_limits(limit: str) -> None:
    statement = f"Maintain the specified setting at {limit}."
    assert _backfill_verbatim_limits(statement, [], statement.casefold()) == [limit]


def test_m06_paraphrase_duplicate_is_removed_but_distinct_escalation_is_retained() -> None:
    origin = SectionChunk(
        chunk_id="CHK-OPS",
        section_number="6.1",
        section_title="Operational Control",
        page_start=4,
        page_end=4,
        content_markdown="Complete the transfer within 30 minutes. If delayed, notify QA and quarantine the item.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    context = _ChunkExtractionContext(
        norm_chunk_text="complete the transfer within 30 minutes. if delayed, notify qa and quarantine the item.",
        norm_statements=[],
    )

    def requirement(module_id: str, statement: str) -> RawExtractedRequirement:
        return RawExtractedRequirement(
            module_id=module_id,
            group_label="Transfer",
            statement=statement,
            verbatim_limits=["30 minutes"],
            exceptions=[],
            source_section="6.1",
            source_page=4,
            presentation="step_sequence",
            visual_asset_ids=[],
        )

    primary = requirement("M04", "Complete the transfer within 30 minutes.")
    duplicate_control = requirement("M06", "The transfer must be completed within 30 minutes.")
    distinct_control = requirement("M06", "If delayed, notify QA and quarantine the item.")
    duplicate_map = {
        "M01": [], "M02": [], "M03": [], "M04": [(primary, origin, 0, context)],
        "M05": [], "M06": [(duplicate_control, origin, 1, context)], "M07": [],
    }
    _deduplicate_extracted_requirements(duplicate_map)
    assert len(duplicate_map["M04"]) == 1
    assert duplicate_map["M06"] == []

    distinct_map = {
        "M01": [], "M02": [], "M03": [], "M04": [(primary, origin, 0, context)],
        "M05": [], "M06": [(distinct_control, origin, 1, context)], "M07": [],
    }
    _deduplicate_extracted_requirements(distinct_map)
    assert len(distinct_map["M04"]) == 1
    assert len(distinct_map["M06"]) == 1


def test_m06_fabricated_disposition_scope_duplicate_and_grounded_escalation_filter() -> None:
    parameter_chunk = SectionChunk(
        chunk_id="CHK-PARAM", section_number="5.2", section_title="Operating Parameters",
        page_start=4, page_end=4,
        content_markdown="| Parameter | Limit | Method |\n| Speed | 120 rpm | Tachometer |",
        tables=[], visual_asset_ids=[], is_likely_annexure=False,
    )
    scope_chunk = SectionChunk(
        chunk_id="CHK-SCOPE", section_number="1.0", section_title="Scope",
        page_start=1, page_end=1,
        content_markdown="Applies to sealed containers; excludes damaged containers.",
        tables=[], visual_asset_ids=[], is_likely_annexure=False,
    )
    escalation_chunk = SectionChunk(
        chunk_id="CHK-CONTROL", section_number="8.1", section_title="Failed Result Response",
        page_start=8, page_end=8,
        content_markdown="If a failed result occurs, quarantine the sample and escalate to the supervisor.",
        tables=[], visual_asset_ids=[], is_likely_annexure=False,
    )

    def req(module_id: str, statement: str, section: str) -> RawExtractedRequirement:
        return RawExtractedRequirement(
            module_id=module_id, group_label="Synthetic procedure", statement=statement,
            verbatim_limits=[], exceptions=[], source_section=section, source_page=4,
            presentation="checklist", visual_asset_ids=[],
        )

    context = _ChunkExtractionContext(norm_chunk_text="", norm_statements=[])
    raw_by_module = {f"M{index:02d}": [] for index in range(1, 8)}
    raw_by_module["M05"] = [(req("M05", "Maintain speed at 120 rpm using a tachometer.", "5.2"), parameter_chunk, 0, context)]
    raw_by_module["M06"] = [
        (req("M06", "The setting must be quarantined until compliance is verified.", "5.2"), parameter_chunk, 1, context),
        (req("M06", "Maintain speed at 120 rpm using a tachometer.", "5.2"), parameter_chunk, 2, context),
        (req("M06", "Exclude damaged containers from processing.", "1.0"), scope_chunk, 3, context),
        (req("M06", "If a failed result occurs, quarantine the sample and escalate to the supervisor.", "8.1"), escalation_chunk, 4, context),
    ]
    warnings = []

    _filter_fabricated_m06_requirements(raw_by_module, warnings)

    assert [entry[0].statement for entry in raw_by_module["M06"]] == [
        "If a failed result occurs, quarantine the sample and escalate to the supervisor."
    ]
    assert len(warnings) == 3
    assert all(warning.code == "FABRICATED_M06_REQUIREMENT_DROPPED" for warning in warnings)


def test_m06_hold_and_return_to_compliance_phrase_requires_source_grounding() -> None:
    chunk = SectionChunk(
        chunk_id="CHK-LIMITS", section_number="4.2", section_title="Process Limits",
        page_start=3, page_end=3,
        content_markdown="Maintain the pressure within the listed operating range.",
        tables=[], visual_asset_ids=[], is_likely_annexure=False,
    )
    fabricated = RawExtractedRequirement(
        module_id="M06", group_label="Limit response",
        statement="The process must be held and monitored until conditions return to compliance.",
        verbatim_limits=[], exceptions=[], source_section="4.2", source_page=3,
        presentation="decision_flowchart", visual_asset_ids=[],
    )
    grounded_chunk = chunk.model_copy(update={
        "chunk_id": "CHK-GROUNDED",
        "section_title": "Out-of-Range Response",
        "content_markdown": "If the pressure is out of range, hold the process until conditions return to compliance.",
    })
    grounded = fabricated.model_copy(update={
        "statement": "Hold the process until conditions return to compliance.",
        "source_section": "4.3",
    })
    context = _ChunkExtractionContext(norm_chunk_text="", norm_statements=[])
    raw_by_module = {f"M{index:02d}": [] for index in range(1, 8)}
    raw_by_module["M06"] = [
        (fabricated, chunk, 0, context),
        (grounded, grounded_chunk, 1, context),
    ]

    _filter_fabricated_m06_requirements(raw_by_module, [])

    assert [entry[0].statement for entry in raw_by_module["M06"]] == [grounded.statement]


@pytest.mark.parametrize(
    ("source_section", "statement", "expected_section", "repaired"),
    [
        ("Purpose", "Establish the controlled method for preparing analytical samples.", "6.1 — Purpose", False),
        ("6.1 — Purpose & Scope", "Establish the controlled method for preparing analytical samples.", "6.1 — Purpose", True),
        ("6.1 — Purpose & Scope", "Set the acceptance criteria for analytical samples.", "6.1 — Purpose & Scope", False),
    ],
)
def test_purpose_chunk_maps_to_m01_and_repairs_only_grounded_citations(
    source_section: str, statement: str, expected_section: str, repaired: bool,
) -> None:
    chunk = SectionChunk(
        chunk_id="CHK-PURPOSE", section_number="6.1", section_title="Purpose",
        page_start=1, page_end=1,
        content_markdown="[Page 1]\n## 6.1 Purpose\nEstablish the controlled method for preparing analytical samples.",
        tables=[], visual_asset_ids=[], is_likely_annexure=False,
    )
    assert _is_non_operational_reference_chunk(chunk) is False

    doc = ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename="generic-process.pdf", file_path="generic-process.pdf",
            file_size_bytes=100, source_sha256="p" * 64, total_pages=1, warnings=[],
        ),
        front_matter_markdown="Generic process document", chunks=[chunk],
        visual_asset_manifest=[], warnings=[],
    )

    def handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="DOC-1", title="Sample Preparation", version="1", department="Laboratory",
                approval_status="APPROVED", approved_by=["QA"], approval_date=None,
                effective_date=None, blocking_reasons=[],
            )
        assert "Purpose & Scope" in _CHUNK_REQUIREMENTS_SYSTEM_PROMPT
        assert "Establish the controlled method" in messages[-1]["content"]
        return ChunkRequirementsResponse(
            requirements=[RawExtractedRequirement(
                module_id="M01", group_label="Purpose & Scope",
                statement=statement, verbatim_limits=[], exceptions=[],
                source_section=source_section, source_page=1,
                presentation="checklist", visual_asset_ids=[],
            )], annexures=[],
        )

    package = map_parsed_sop_to_package(
        doc, _approved_classification(), Settings(), llm_client=FakeInstructorClient(handler)
    )
    requirement = package.modules[0].requirements[0]
    assert requirement.group_label == "Purpose & Scope"
    assert requirement.source.section == expected_section
    assert requirement.source.page == 1
    assert any(warning.code == "CITATION_SECTION_NORMALIZED" for warning in package.warnings) == repaired
    if expected_section == "6.1 — Purpose":
        assert validate_source_grounding(doc, package, strict=True).passed
    else:
        with pytest.raises(SourceGroundingError, match="UNGROUNDED_CITATION"):
            validate_source_grounding(doc, package, strict=True)


def test_numbered_source_citation_is_restored_and_unique_page_match_is_snapped() -> None:
    chunk = SectionChunk(
        chunk_id="CHK-MULTIPAGE", section_number="6.0", section_title="Processing Conditions",
        page_start=4, page_end=5,
        content_markdown=(
            "[Page 4]\nGeneral processing instructions.\n\n"
            "[Page 5]\nMaintain the pressure at 40 kPa using the calibrated digital gauge."
        ),
        tables=[], visual_asset_ids=[], is_likely_annexure=False,
    )
    statement = "Maintain the pressure at 40 kPa using the calibrated digital gauge."
    snapped = _snap_statement_page(statement, chunk, 4)
    citation = _normalize_citation(
        section="Processing Conditions", raw_page=snapped, raw_page_end=5,
        chunk=chunk, item_label="M05-REQ-001", warnings=[],
    )
    assert citation.page == 5
    assert citation.page_end == 5
    assert citation.section == "6.0 \u2014 Processing Conditions"


def test_cross_module_ppe_duplicate_keeps_numeric_detail_under_primary_owner() -> None:
    chunk = SectionChunk(
        chunk_id="CHK-SAFE-HANDLING", section_number="3.4", section_title="Safe Handling",
        page_start=2, page_end=2,
        content_markdown="Use team lifting techniques; do not exceed 20 kg and wear protective gloves.",
        tables=[], visual_asset_ids=[], is_likely_annexure=False,
    )
    context = _ChunkExtractionContext(norm_chunk_text="", norm_statements=[])
    safety = RawExtractedRequirement(
        module_id="M02", group_label="Handling Safety",
        statement="Use team lifting techniques, do not exceed 20 kg, and wear protective gloves.",
        verbatim_limits=["20 kg"], exceptions=[], source_section="3.4", source_page=2,
        presentation="warning_callout", visual_asset_ids=[],
    )
    records_copy = safety.model_copy(update={
        "module_id": "M07",
        "statement": "Use team lifting techniques and wear protective gloves during handling.",
        "verbatim_limits": [],
        "presentation": "checklist",
    })
    raw_by_module = {f"M{index:02d}": [] for index in range(1, 8)}
    raw_by_module["M02"] = [(safety, chunk, 0, context)]
    raw_by_module["M07"] = [(records_copy, chunk, 1, context)]

    _deduplicate_extracted_requirements(raw_by_module)

    assert len(raw_by_module["M02"]) == 1
    assert raw_by_module["M07"] == []
    assert "20 kg" in raw_by_module["M02"][0][0].statement
    assert raw_by_module["M02"][0][0].verbatim_limits == ["20 kg"]


def test_operational_table_rows_are_emitted_atomically_with_all_columns() -> None:
    parameter_markdown = (
        "| Parameter | Applicable Material | Acceptance Limit | Monitoring Method |\n"
        "| --- | --- | --- | --- |\n"
        "| Temperature | Buffer solution | 2-8 C | Calibrated probe |\n"
        "| Humidity | Storage area | <= 60% | Digital hygrometer |"
    )
    equipment_markdown = (
        "| Handling Aid | Construction Material | Transfer Zone | Operational Control |\n"
        "| --- | --- | --- | --- |\n"
        "| Pallet jack | Stainless steel | Controlled corridor | Inspect wheels before use |\n"
        "| Tote | Food-grade polymer | Transfer bay | Keep lid secured during movement |"
    )
    parameter_chunk = SectionChunk(
        chunk_id="CHK-TABLE-PARAM", section_number="5.1", section_title="Process Parameters",
        page_start=2, page_end=2,
        content_markdown=f"[Page 2]\n5.1 Process Parameters\nConfirm the instrument is level before measurements.\n{parameter_markdown}",
        tables=[ParsedTable(
            table_id="TBL-PARAM", page=2,
            headers=["Parameter", "Applicable Material", "Acceptance Limit", "Monitoring Method"],
            rows=[
                ["Temperature", "Buffer solution", "2-8 C", "Calibrated probe"],
                ["Humidity", "Storage area", "<= 60%", "Digital hygrometer"],
            ], markdown=parameter_markdown,
        )],
        visual_asset_ids=[], is_likely_annexure=False,
    )
    equipment_chunk = SectionChunk(
        chunk_id="CHK-TABLE-EQUIP", section_number="2.3", section_title="Handling Equipment",
        page_start=3, page_end=3,
        content_markdown=f"[Page 3]\n2.3 Handling Equipment\n{equipment_markdown}",
        tables=[ParsedTable(
            table_id="TBL-EQUIP", page=3,
            headers=["Handling Aid", "Construction Material", "Transfer Zone", "Operational Control"],
            rows=[
                ["Pallet jack", "Stainless steel", "Controlled corridor", "Inspect wheels before use"],
                ["Tote", "Food-grade polymer", "Transfer bay", "Keep lid secured during movement"],
            ], markdown=equipment_markdown,
        )],
        visual_asset_ids=[], is_likely_annexure=False,
    )
    doc = ParsedSOPDocument(
        quality_report=PDFQualityReport(
            source_filename="generic-work-instruction.pdf", file_path="generic-work-instruction.pdf",
            file_size_bytes=100, source_sha256="t" * 64, total_pages=3, warnings=[],
        ),
        front_matter_markdown="Generic work instruction", chunks=[parameter_chunk, equipment_chunk],
        visual_asset_manifest=[], warnings=[],
    )

    def handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        if response_model is HeaderExtractionResponse:
            return HeaderExtractionResponse(
                sop_id="DOC-TABLE", title="Generic Work Instruction", version="1",
                department="Operations", approval_status="APPROVED", approved_by=["QA"],
                effective_date=None, approval_date=None, blocking_reasons=[],
            )
        user_prompt = messages[-1]["content"]
        assert "Monitoring Method" not in user_prompt
        if "CHK-TABLE-PARAM" in user_prompt:
            return ChunkRequirementsResponse(requirements=[
                RawExtractedRequirement(
                    module_id="M05", group_label="Parameters",
                    statement="Temperature for buffer solution is 2-8 C and is monitored with a calibrated probe.",
                    verbatim_limits=["2-8 C"], exceptions=[], source_section="5.1",
                    source_page=2, presentation="table", visual_asset_ids=[],
                ),
                RawExtractedRequirement(
                    module_id="M04", group_label="Readiness",
                    statement="Confirm the instrument is level before measurements.",
                    verbatim_limits=[], exceptions=[], source_section="5.1",
                    source_page=2, presentation="checklist", visual_asset_ids=[],
                ),
            ], annexures=[])
        return ChunkRequirementsResponse(requirements=[
            RawExtractedRequirement(
                module_id="M01", group_label="Equipment",
                statement="The pallet jack is stainless steel and used in the controlled corridor; inspect its wheels before use.",
                verbatim_limits=[], exceptions=[], source_section="2.3", source_page=3,
                presentation="table", visual_asset_ids=[],
            )
        ], annexures=[])

    package = map_parsed_sop_to_package(
        doc, _approved_classification(), Settings(), llm_client=FakeInstructorClient(handler)
    )
    m01_rows = [req for req in package.modules[0].requirements if req.presentation == "table"]
    m05_rows = [req for req in package.modules[4].requirements if req.presentation == "table"]
    assert len(m01_rows) == 2
    assert len(m05_rows) == 2
    assert all(req.source.page == 2 for req in m05_rows)
    assert all(req.source.page == 3 for req in m01_rows)
    assert all(
        phrase in m05_rows[0].statement
        for phrase in ("Parameter: Temperature", "Applicable Material: Buffer solution", "Acceptance Limit: 2-8 C", "Monitoring Method: Calibrated probe")
    )
    assert all(
        phrase in m01_rows[0].statement
        for phrase in ("Handling Aid: Pallet jack", "Construction Material: Stainless steel", "Transfer Zone: Controlled corridor", "Operational Control: Inspect wheels before use")
    )
    assert package.modules[3].requirements[0].statement == "Confirm the instrument is level before measurements."


def test_backfill_verbatim_limits_captures_hyphenated_singular_duration() -> None:
    statement = "Wait a minimum 5-minute air-flush recovery cycle."
    assert _backfill_verbatim_limits(statement, [], statement) == ["5-minute"]


def test_call_structured_completion_retries_on_429_and_recovers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transient 429 / InstructorRetryException backs off using retry hints and succeeds."""
    from instructor.v2.core.errors import InstructorRetryException

    sleep_calls: list[float] = []
    monkeypatch.setattr("src.first_stage.classifier.time.sleep", sleep_calls.append)

    class _FakeRateLimitError(Exception):
        status_code = 429

    attempts = 0

    def _handler(response_model: Any, messages: list[dict[str, str]]) -> Any:
        nonlocal attempts
        _ = (response_model, messages)
        attempts += 1
        if attempts == 1:
            cause = _FakeRateLimitError("Error code: 429 - Please retry in 7.5s.")
            raise InstructorRetryException(
                "Error code: 429",
                n_attempts=1,
                total_usage=0,
            ) from cause
        return LLMClassificationResponse(
            is_in_scope=True,
            subcategory_code="T05-07",
            matched_topics=["Routine preventive maintenance"],
            confidence=0.95,
            rationale="Matches T05-07.",
            training_rigor="TR3",
        )

    settings = Settings(llm_rate_limit_max_retries=3, llm_rate_limit_base_delay_seconds=10.0)
    result = call_structured_completion(
        FakeInstructorClient(_handler),
        settings=settings,
        response_model=LLMClassificationResponse,
        messages=[{"role": "user", "content": "classify"}],
    )

    assert attempts == 2
    assert result.subcategory_code == "T05-07"
    assert sleep_calls == [8.5]


def test_call_structured_completion_raises_llm_rate_limit_error_when_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exhausting rate-limit retries raises LLMRateLimitError; non-429 errors fail immediately."""
    sleep_calls: list[float] = []
    monkeypatch.setattr("src.first_stage.classifier.time.sleep", sleep_calls.append)

    class RateLimitError(Exception):
        status_code = 429

    attempts = 0

    def _always_429(response_model: Any, messages: list[dict[str, str]]) -> Any:
        nonlocal attempts
        _ = (response_model, messages)
        attempts += 1
        raise RateLimitError("Error code: 429")

    settings = Settings(llm_rate_limit_max_retries=2, llm_rate_limit_base_delay_seconds=5.0)
    with pytest.raises(LLMRateLimitError, match="after 3 attempts"):
        call_structured_completion(
            FakeInstructorClient(_always_429),
            settings=settings,
            response_model=LLMClassificationResponse,
            messages=[{"role": "user", "content": "classify"}],
        )

    assert attempts == 3
    assert sleep_calls == [5.0, 10.0]

    non_retry_attempts = 0

    def _bad_value(response_model: Any, messages: list[dict[str, str]]) -> Any:
        nonlocal non_retry_attempts
        _ = (response_model, messages)
        non_retry_attempts += 1
        raise ValueError("Invalid schema")

    with pytest.raises(LLMProviderError, match="Could not connect to the configured LLM provider"):
        call_structured_completion(
            FakeInstructorClient(_bad_value),
            settings=settings,
            response_model=LLMClassificationResponse,
            messages=[{"role": "user", "content": "classify"}],
        )
    assert non_retry_attempts == 1


@pytest.mark.parametrize(
    ("section_title", "expected_module"),
    [
        ("Purpose and Scope", "M01"),
        ("Safety and LOTO", "M02"),
        ("Pre-Execution Readiness Checks", "M03"),
        ("Execution and Handover", "M04"),
        ("Parameters and Storage Limits", "M05"),
        ("Escalation and Quarantine", "M06"),
        ("Responsibilities and Archival", "M07"),
        ("6.0 Material Safety, PPE, and Hazardous Precautions", "M02"),
        ("7.2.1 Exterior De-Dusting and Material Airlock (MAL) Transfer", "M04"),
        ("7.1 Pre-Maintenance Equipment Checks", "M03"),
        ("5.0 Handling Equipment, Containers, and Transfer Zones", "M01"),
        ("7.3 Environmental Storage Limits, Transit Windows, and Holding Times", "M05"),
        ("7.4 Breakdowns, Overdue PM, and Requalification Escalation Controls", "M06"),
        ("7.5 Maintenance Documentation, Logs, and Archival", "M07"),
    ],
)
def test_infer_chunk_default_module_from_generic_section_heading(
    section_title: str,
    expected_module: str,
) -> None:
    chunk = SectionChunk(
        chunk_id="CHK-DEFAULT-OWNER",
        section_number="4.1",
        section_title=section_title,
        page_start=2,
        page_end=2,
        content_markdown="Generic operational content.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )
    assert _infer_chunk_default_module(chunk) == expected_module


def test_template_module_titles_reinforce_chunk_default_module() -> None:
    template = load_category_template("T05-07")
    chunk = SectionChunk(
        chunk_id="CHK-TEMPLATE-OWNER",
        section_number="7.4",
        section_title="Overdue PM",
        page_start=8,
        page_end=8,
        content_markdown="Generic operational content.",
        tables=[],
        visual_asset_ids=[],
        is_likely_annexure=False,
    )

    assert _infer_chunk_default_module(chunk) is None
    assert _infer_chunk_default_module(chunk, template.modules) == "M06"


@pytest.mark.parametrize(
    ("model", "expected_effort"),
    [("gpt-5.6-luna", "none"), ("gpt-4o-mini", None)],
)
def test_structured_classification_provider_parameters(monkeypatch, model, expected_effort):
    import httpx

    from src.first_stage.classifier import call_structured_completion, create_instructor_client

    settings = Settings(
        _env_file=None, llm_provider="openai", llm_model=model, llm_api_key="test-only",
        llm_base_url="https://offline.invalid/v1", llm_rate_limit_max_retries=0,
    )
    client = create_instructor_client(settings)
    client.client.max_retries = 0

    def respond(request):
        payload = json.loads(request.content)
        assert payload["model"] == model
        if expected_effort is None:
            assert "reasoning_effort" not in payload
        else:
            assert payload["reasoning_effort"] == expected_effort
        assert "temperature" not in payload
        assert "max_tokens" not in payload
        function_name = payload["tools"][0]["function"]["name"]
        arguments = {
            "is_in_scope": True, "subcategory_code": "T05-07", "matched_topics": ["Inspection"],
            "confidence": 0.95, "rationale": "Routine inspection of equipment.",
        }
        return httpx.Response(200, request=request, json={
            "id": "mock", "model": model, "created": 0, "object": "chat.completion",
            "choices": [{
                "index": 0, "finish_reason": "tool_calls",
                "message": {"role": "assistant", "tool_calls": [{
                    "id": "call_mock", "type": "function",
                    "function": {"name": function_name, "arguments": json.dumps(arguments)},
                }]},
            }],
        })

    monkeypatch.setattr(client.client._client, "_send_single_request", respond)
    result = call_structured_completion(
        client, settings=settings, response_model=LLMClassificationResponse,
        messages=[{"role": "user", "content": "Inspect the equipment before use."}],
    )
    assert result.subcategory_code == "T05-07"
