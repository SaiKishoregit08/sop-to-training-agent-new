"""Unit tests for Stage 1 PDF quality checks and deterministic layout chunking."""

import hashlib
from pathlib import Path
import re

import pypdfium2 as pdfium
import pytest

from src.core.schemas import SourceCitation, VisualAsset
from src.ingestion import parser as parser_module
from src.ingestion.parser import (
    ParsedBlock,
    ParsedSOPDocument,
    chunk_parsed_blocks,
    parse_sop_pdf,
    parse_sop_pdf_with_pdf_reader,
)
from src.ingestion.quality_check import (
    PDFQualityError,
    PDFQualityReport,
    check_pdf_quality,
    compute_sha256,
)


def _create_minimal_pdf(path: Path, num_pages: int = 2) -> Path:
    """Create a valid multi-page blank PDF using pypdfium2 for deterministic tests."""
    doc = pdfium.PdfDocument.new()
    try:
        for _ in range(num_pages):
            doc.new_page(width=612, height=792)
        doc.save(str(path))
    finally:
        doc.close()
    return path


def _make_quality_report(pdf_path: Path, total_pages: int = 10) -> PDFQualityReport:
    """Construct a synthetic PDFQualityReport for chunking tests."""
    return PDFQualityReport(
        source_filename=pdf_path.name,
        file_path=str(pdf_path),
        file_size_bytes=2048,
        source_sha256="a" * 64,
        total_pages=total_pages,
        warnings=[],
    )


def test_check_pdf_quality_valid_pdf_computes_sha256_and_pages(tmp_path: Path) -> None:
    """check_pdf_quality returns exact SHA-256, byte size, and page count."""
    pdf_path = _create_minimal_pdf(tmp_path / "sop_valid.pdf", num_pages=3)
    expected_sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()

    report = check_pdf_quality(pdf_path)

    assert report.source_filename == "sop_valid.pdf"
    assert report.total_pages == 3
    assert report.source_sha256 == expected_sha
    assert compute_sha256(pdf_path) == expected_sha
    assert report.file_size_bytes == pdf_path.stat().st_size
    assert report.warnings == []


def test_check_pdf_quality_emits_warning_when_exceeding_max_pages(tmp_path: Path) -> None:
    """Large SOPs exceeding max_pages emit LARGE_SOP_PAGE_COUNT warning without failing."""
    pdf_path = _create_minimal_pdf(tmp_path / "sop_large.pdf", num_pages=4)
    report = check_pdf_quality(pdf_path, max_pages=3)

    assert report.total_pages == 4
    assert len(report.warnings) == 1
    assert report.warnings[0].code == "LARGE_SOP_PAGE_COUNT"
    assert report.warnings[0].severity == "warning"


def test_check_pdf_quality_rejects_invalid_inputs(tmp_path: Path) -> None:
    """Missing, non-PDF, empty, and corrupt files must raise PDFQualityError."""
    with pytest.raises(PDFQualityError, match="not found"):
        check_pdf_quality(tmp_path / "missing.pdf")

    txt_file = tmp_path / "not_a_pdf.txt"
    txt_file.write_text("hello", encoding="utf-8")
    with pytest.raises(PDFQualityError, match=r"\.pdf"):
        check_pdf_quality(txt_file)

    empty_pdf = tmp_path / "empty.pdf"
    empty_pdf.write_bytes(b"")
    with pytest.raises(PDFQualityError, match="empty"):
        check_pdf_quality(empty_pdf)

    bad_header = tmp_path / "corrupt_header.pdf"
    bad_header.write_bytes(b"NOT_A_PDF_HEADER")
    with pytest.raises(PDFQualityError, match="%PDF-"):
        check_pdf_quality(bad_header)

    corrupt_body = tmp_path / "corrupt_body.pdf"
    corrupt_body.write_bytes(b"%PDF-1.4\n%%corrupted garbage bytes")
    with pytest.raises(PDFQualityError, match="Corrupted or unreadable"):
        check_pdf_quality(corrupt_body)


def test_chunk_parsed_blocks_groups_sections_tables_and_visual_assets(tmp_path: Path) -> None:
    """Multi-page sections, tables, visual assets, and front matter assemble accurately."""
    report = _make_quality_report(tmp_path / "SOP-ENG-001.pdf", total_pages=6)
    visual_assets = [
        VisualAsset(
            asset_id="VIS-001",
            asset_type="diagram",
            caption="Filter Housing Seal Diagram",
            source=SourceCitation(section="6.2", page=5),
            file_ref=None,
        )
    ]
    blocks = [
        ParsedBlock(block_type="text", text="Document ID: SOP-ENG-001 | Effective: 2026-01-01", page=1),
        ParsedBlock(block_type="heading", text="1.0 Purpose", page=1, heading_level=2),
        ParsedBlock(block_type="text", text="Define routine maintenance checks for tablet press.", page=1),
        ParsedBlock(block_type="heading", text="6.2 Routine Inspection", page=4, heading_level=2),
        ParsedBlock(block_type="text", text="Inspect drive belts and torque bolts to 25 Nm.", page=4),
        ParsedBlock(
            block_type="table",
            text="",
            page=5,
            table_rows=[
                ["Parameter", "Limit"],
                ["Torque", "25 Nm (+/- 2 Nm)"],
            ],
        ),
        ParsedBlock(
            block_type="figure",
            text="Filter Housing Seal Diagram",
            page=5,
            asset_id="VIS-001",
        ),
    ]

    parsed_doc = chunk_parsed_blocks(
        blocks=blocks,
        quality_report=report,
        visual_assets=visual_assets,
        warnings=[],
    )

    assert len(parsed_doc.chunks) == 3
    front, sec1, sec6 = parsed_doc.chunks

    assert front.section_number == "FRONT_MATTER"
    assert front.page_start == 1 and front.page_end == 1

    assert sec1.chunk_id == "CHK-002"
    assert sec1.section_number == "1.0"
    assert sec1.section_title == "Purpose"
    assert sec1.is_likely_annexure is False

    assert sec6.chunk_id == "CHK-003"
    assert sec6.section_number == "6.2"
    assert sec6.section_title == "Routine Inspection"
    assert sec6.page_start == 4
    assert sec6.page_end == 5
    assert sec6.visual_asset_ids == ["VIS-001"]
    assert len(sec6.tables) == 1
    assert sec6.tables[0].headers == ["Parameter", "Limit"]
    assert sec6.tables[0].rows == [["Torque", "25 Nm (+/- 2 Nm)"]]
    assert "| Torque | 25 Nm (+/- 2 Nm) |" in sec6.tables[0].markdown
    assert "Document ID: SOP-ENG-001" in parsed_doc.front_matter_markdown
    assert "Define routine maintenance checks" in parsed_doc.front_matter_markdown


def test_chunk_parsed_blocks_flags_annexures_and_blank_forms(tmp_path: Path) -> None:
    """Annexure and Blank Form sections must set is_likely_annexure=True."""
    report = _make_quality_report(tmp_path / "SOP-ANN.pdf", total_pages=8)
    blocks = [
        ParsedBlock(block_type="text", text="6.1 Normal Execution Step", page=4),
        ParsedBlock(block_type="text", text="Execute step per SOP.", page=4),
        ParsedBlock(block_type="text", text="Annexure 1: Blank Maintenance Logbook Form", page=7),
        ParsedBlock(block_type="text", text="Date | Equipment ID | Technician Sign", page=8),
    ]

    parsed_doc = chunk_parsed_blocks(blocks, report, visual_assets=[], warnings=[])

    assert len(parsed_doc.chunks) == 2
    assert parsed_doc.chunks[0].is_likely_annexure is False
    assert parsed_doc.chunks[1].is_likely_annexure is True
    assert parsed_doc.chunks[1].page_start == 7
    assert parsed_doc.chunks[1].page_end == 8


def test_chunk_parsed_blocks_splits_oversized_section_without_data_loss(tmp_path: Path) -> None:
    """Sections exceeding max_chunk_chars split deterministically preserving all text."""
    report = _make_quality_report(tmp_path / "SOP-LONG.pdf", total_pages=15)
    paragraphs = [f"REQ-{i:03d}: " + ("X" * 80) for i in range(1, 11)]
    blocks = [
        ParsedBlock(block_type="heading", text="7.1 Long Procedure", page=5, heading_level=2),
        *[
            ParsedBlock(block_type="text", text=para, page=5 + (idx // 3))
            for idx, para in enumerate(paragraphs)
        ],
    ]

    parsed_doc = chunk_parsed_blocks(
        blocks=blocks,
        quality_report=report,
        visual_assets=[],
        warnings=[],
        max_chunk_chars=250,
    )

    assert len(parsed_doc.chunks) > 2
    for chunk in parsed_doc.chunks:
        assert chunk.section_number == "7.1"
        assert chunk.section_title == "Long Procedure"
        assert chunk.page_start <= chunk.page_end
        assert len(chunk.content_markdown) <= 250

    combined = "\n".join(c.content_markdown for c in parsed_doc.chunks)
    for i in range(1, 11):
        assert f"REQ-{i:03d}" in combined


def test_parse_sop_pdf_end_to_end_with_monkeypatched_docling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """parse_sop_pdf integrates quality_check + extract_blocks_with_docling + chunking."""
    pdf_path = _create_minimal_pdf(tmp_path / "SOP-E2E.pdf", num_pages=2)
    synthetic_blocks = [
        ParsedBlock(block_type="heading", text="1.0 Scope", page=1, heading_level=2),
        ParsedBlock(block_type="text", text="Applies to all cleanroom transfer operations.", page=1),
        ParsedBlock(block_type="heading", text="6.1 Transfer Sequence", page=2, heading_level=2),
        ParsedBlock(block_type="text", text="Transfer within 30 minutes at 2°C to 8°C.", page=2),
    ]

    def _fake_extract(pdf_path: Path, assets_output_dir: Path | None = None):
        _ = (pdf_path, assets_output_dir)
        return synthetic_blocks, [], []

    monkeypatch.setattr(parser_module, "extract_blocks_with_docling", _fake_extract)

    doc = parse_sop_pdf(pdf_path)
    assert isinstance(doc, ParsedSOPDocument)
    assert doc.quality_report.total_pages == 2
    assert len(doc.chunks) == 2
    assert doc.chunks[1].section_number == "6.1"
    assert "within 30 minutes" in doc.chunks[1].content_markdown


@pytest.mark.parametrize("citation_block_type", ["text", "heading"])
def test_regulatory_citations_stay_inside_references_section(
    tmp_path: Path, citation_block_type: str
) -> None:
    """Regulatory citations like 21 CFR must never split into Sec 21 chunks."""
    report = _make_quality_report(tmp_path / "SOP-ENG-047.pdf", total_pages=10)
    blocks = [
        ParsedBlock(block_type="heading", text="8.0 References", page=9, heading_level=2),
        ParsedBlock(
            block_type=citation_block_type,
            text="21 CFR Part 211.67 - Equipment Cleaning and Maintenance.",
            page=9,
        ),
        ParsedBlock(
            block_type=citation_block_type,
            text="21 CFR Part 11 - Electronic Records",
            page=9,
        ),
        ParsedBlock(
            block_type=citation_block_type,
            text="21 U.S.C. 351 - Adulterated drugs and devices",
            page=9,
        ),
        ParsedBlock(
            block_type="text",
            text="30 days routine preventive schedule grace window",
            page=10,
        ),
    ]

    parsed_doc = chunk_parsed_blocks(
        blocks=blocks,
        quality_report=report,
        visual_assets=[],
        warnings=[],
    )

    assert len(parsed_doc.chunks) == 1
    ref_chunk = parsed_doc.chunks[0]
    assert ref_chunk.section_number == "8.0"
    assert ref_chunk.section_title == "References"
    assert ref_chunk.page_start == 9
    assert ref_chunk.page_end == 10
    assert "21 CFR Part 211.67 - Equipment Cleaning and Maintenance." in ref_chunk.content_markdown
    assert "21 CFR Part 11 - Electronic Records" in ref_chunk.content_markdown
    assert "21 U.S.C. 351 - Adulterated drugs and devices" in ref_chunk.content_markdown
    assert not any(c.section_number == "21" for c in parsed_doc.chunks)


def test_multilevel_prefixed_and_alphanumeric_headings_avoid_synthetic_sec_ids(
    tmp_path: Path,
) -> None:
    """Multi-level, prefixed, and alphanumeric headings extract exact section numbers."""
    report = _make_quality_report(tmp_path / "SOP-GENERIC.pdf", total_pages=8)
    blocks = [
        ParsedBlock(block_type="heading", text="3.1.2 Pre-Execution Readiness", page=1, heading_level=3),
        ParsedBlock(block_type="text", text="Verify work-order readiness before start.", page=1),
        ParsedBlock(block_type="heading", text="10.4.2.1 Torque Calibration Verification", page=2, heading_level=4),
        ParsedBlock(block_type="text", text="Confirm torque wrench calibration validity.", page=2),
        ParsedBlock(block_type="heading", text="A.2.1 Environmental Monitoring", page=3, heading_level=2),
        ParsedBlock(block_type="text", text="Monitor differential pressure continuously.", page=3),
        ParsedBlock(block_type="heading", text="Section 5.3.1: Deviation Escalation", page=4, heading_level=2),
        ParsedBlock(block_type="text", text="Notify QA upon out-of-tolerance reading.", page=4),
        ParsedBlock(block_type="heading", text="Clause 2.1.4 - Material Segregation", page=5, heading_level=2),
        ParsedBlock(block_type="text", text="Segregate rejected containers immediately.", page=5),
        ParsedBlock(block_type="heading", text="1) General Applicability", page=6, heading_level=2),
        ParsedBlock(block_type="text", text="Applies to all controlled manufacturing suites.", page=6),
        ParsedBlock(block_type="heading", text="9.0 Regulatory References", page=7, heading_level=2),
        ParsedBlock(block_type="heading", text="21 CFR Part 11 - Electronic Signatures", page=7, heading_level=3),
        ParsedBlock(block_type="text", text="40 CFR Part 261 - Hazardous Waste Identification", page=7),
        ParsedBlock(block_type="heading", text="Appendix A: Blank Inspection Checklist", page=8, heading_level=2),
        ParsedBlock(block_type="text", text="Item | Status | Verified By", page=8),
    ]

    parsed_doc = chunk_parsed_blocks(
        blocks=blocks,
        quality_report=report,
        visual_assets=[],
        warnings=[],
    )

    sec_numbers = [c.section_number for c in parsed_doc.chunks]
    assert sec_numbers == [
        "3.1.2",
        "10.4.2.1",
        "A.2.1",
        "5.3.1",
        "2.1.4",
        "9.0",
        "Appendix A",
    ]
    assert not any(num.startswith("SEC-") for num in sec_numbers)
    ref_chunk = parsed_doc.chunks[5]
    assert "21 CFR Part 11 - Electronic Signatures" in ref_chunk.content_markdown
    assert "40 CFR Part 261 - Hazardous Waste Identification" in ref_chunk.content_markdown
    assert parsed_doc.chunks[6].is_likely_annexure is True


def test_numbered_steps_remain_inside_nested_sections_and_top_level_headings_advance() -> None:
    blocks = [
        ParsedBlock(block_type="heading", text="1. Purpose", page=1, heading_level=1),
        ParsedBlock(block_type="text", text="Purpose paragraph one.", page=1),
        ParsedBlock(block_type="text", text="Purpose paragraph two.", page=1),
        ParsedBlock(block_type="heading", text="2. Scope", page=1, heading_level=1),
        ParsedBlock(block_type="heading", text="7.1 Preparation", page=2, heading_level=2),
        ParsedBlock(block_type="heading", text="1. Step One: Perform the check.", page=2, heading_level=3),
        ParsedBlock(block_type="heading", text="2. Step Two; continue operation", page=2, heading_level=3),
        ParsedBlock(block_type="heading", text="7.2.1 Initial Operation", page=3, heading_level=3),
        ParsedBlock(block_type="text", text="1. First action.", page=3),
        ParsedBlock(block_type="text", text="8. Eighth action.", page=3),
        ParsedBlock(block_type="heading", text="7.2.2 Final Operation", page=4, heading_level=3),
        ParsedBlock(block_type="text", text="All procedural text is retained.", page=4),
        ParsedBlock(block_type="table", text="", page=4, table_rows=[["Parameter", "Limit"], ["Duration", "10 minutes"]]),
        ParsedBlock(block_type="heading", text="8. Records", page=5, heading_level=1),
    ]
    parsed = chunk_parsed_blocks(blocks, _make_quality_report(Path("generic.pdf"), 5), [], [])

    section_numbers = [chunk.section_number for chunk in parsed.chunks]
    assert section_numbers == ["1", "2", "7.1", "7.2.1", "7.2.2"]
    assert not any(section in {str(number) for number in range(1, 9)} for section in section_numbers[2:])
    nested = "\n".join(chunk.content_markdown for chunk in parsed.chunks)
    assert "Purpose paragraph one." in nested and "Purpose paragraph two." in nested
    assert "1. Step One: Perform the check." in nested
    assert "8. Eighth action." in nested
    assert "| Parameter | Limit |" in nested
    assert "8. Records" in nested


def test_wrapped_annexure_form_label_stays_with_annexure_chunk() -> None:
    blocks = [
        ParsedBlock(block_type="heading", text="Annexure 2 — Material Transfer Log", page=3, heading_level=2),
        ParsedBlock(block_type="heading", text="Form (Blank Form)", page=3, heading_level=2),
        ParsedBlock(block_type="text", text="Enter the source and destination details.", page=3),
    ]
    parsed = chunk_parsed_blocks(blocks, _make_quality_report(Path("generic.pdf"), 3), [], [])

    assert [chunk.section_number for chunk in parsed.chunks] == ["Annexure 2"]
    assert parsed.chunks[0].is_likely_annexure is True
    assert parsed.chunks[0].section_title == "Material Transfer Log Form (Blank Form)"
    citation = f"{parsed.chunks[0].section_number} — {parsed.chunks[0].section_title}"
    assert "Annexure 2 — Annexure 2:" not in citation
    assert parsed.chunks[0].content_markdown.count("Annexure 2") == 1
    assert "Form (Blank Form)" in parsed.chunks[0].content_markdown
    assert "Form (Blank Form)" in parsed.chunks[0].section_title


def test_leading_decimal_ranges_are_content_not_section_headings() -> None:
    blocks = [
        ParsedBlock(block_type="heading", text="4.0 Operating Conditions", page=1, heading_level=2),
        ParsedBlock(block_type="heading", text="4.0–4.5 bar regulated", page=1, heading_level=3),
        ParsedBlock(block_type="text", text="Maintain the specified pressure range.", page=1),
        ParsedBlock(block_type="text", text="2.0–8.0 °C during storage.", page=1),
    ]

    parsed = chunk_parsed_blocks(blocks, _make_quality_report(Path("generic.pdf"), 1), [], [])

    assert [chunk.section_number for chunk in parsed.chunks] == ["4.0"]
    assert "4.0–4.5 bar regulated" in parsed.chunks[0].content_markdown
    assert "2.0–8.0 °C during storage." in parsed.chunks[0].content_markdown
    assert not any(chunk.section_number.startswith("SEC-") for chunk in parsed.chunks)


def test_numbered_headings_after_tables_and_inline_body_are_split_into_sections() -> None:
    blocks = [
        ParsedBlock(block_type="heading", text="1.0 Purpose", page=1, heading_level=2),
        ParsedBlock(block_type="text", text="Purpose text.", page=1),
        ParsedBlock(
            block_type="table",
            text="",
            page=1,
            table_rows=[["Field", "Value"], ["Status", "Approved"]],
        ),
        ParsedBlock(block_type="heading", text="5.0 Equipment", page=1, heading_level=2),
        ParsedBlock(
            block_type="table",
            text="",
            page=1,
            table_rows=[["Equipment", "Limit"], ["Scale", "300 kg"]],
        ),
        ParsedBlock(block_type="heading", text="6.0 Safety", page=1, heading_level=2),
        ParsedBlock(
            block_type="heading",
            text="6.1 PPE: Wear the required gloves before handling.",
            page=1,
            heading_level=3,
        ),
    ]

    parsed = chunk_parsed_blocks(blocks, _make_quality_report(Path("generic.pdf"), 1), [], [])

    assert [chunk.section_number for chunk in parsed.chunks] == ["1.0", "5.0", "6.0", "6.1"]
    assert parsed.chunks[0].tables[0].rows == [["Status", "Approved"]]
    equipment = parsed.chunks[1]
    assert len(equipment.tables) == 1
    assert "300 kg" in equipment.content_markdown
    assert equipment.tables[0].markdown in equipment.content_markdown
    safety = parsed.chunks[3]
    assert safety.section_title == "PPE"
    assert "Wear the required gloves before handling." in safety.content_markdown
    assert not any(chunk.section_number.startswith("SEC-") for chunk in parsed.chunks)


def test_wrapped_hyphenated_annexure_title_is_joined_without_truncation() -> None:
    blocks = [
        ParsedBlock(
            block_type="heading",
            text="Annexure 1: Transfer Log Chain-of-",
            page=1,
            heading_level=2,
        ),
        ParsedBlock(block_type="text", text="Custody Log (Blank Form)", page=1),
        ParsedBlock(block_type="text", text="Form fields follow.", page=1),
    ]

    parsed = chunk_parsed_blocks(blocks, _make_quality_report(Path("generic.pdf"), 1), [], [])

    assert len(parsed.chunks) == 1
    assert parsed.chunks[0].section_title == "Transfer Log Chain-of-Custody Log (Blank Form)"
    assert "Chain-of-Custody Log (Blank Form)" in parsed.chunks[0].content_markdown


def test_multiline_cover_title_and_page_boundaries_are_preserved() -> None:
    blocks = [
        ParsedBlock(block_type="text", text="Comprehensive Instrument Calibration and", page=1),
        ParsedBlock(block_type="text", text="Performance Verification Procedure", page=1),
        ParsedBlock(block_type="heading", text="6.0 Operating Conditions", page=4, heading_level=2),
        ParsedBlock(block_type="text", text="Verify the pressure range before operation.", page=4),
        ParsedBlock(block_type="table", text="", page=5, table_rows=[["Parameter", "Limit"], ["Pressure", "40 kPa"]]),
    ]

    parsed = chunk_parsed_blocks(blocks, _make_quality_report(Path("generic.pdf"), 5), [], [])

    assert "Comprehensive Instrument Calibration and Performance Verification Procedure" in parsed.front_matter_markdown
    operating = next(chunk for chunk in parsed.chunks if chunk.section_number == "6.0")
    assert "[Page 4]" in operating.content_markdown
    assert "[Page 5]" in operating.content_markdown


def test_full_cover_title_wins_over_repeated_abbreviated_running_header() -> None:
    blocks = [
        ParsedBlock(block_type="text", text="Comprehensive Instrument Calibration and Performance Verification Procedure", page=1),
        ParsedBlock(block_type="text", text="Instrument Calibration Procedure", page=2),
        ParsedBlock(block_type="text", text="Instrument Calibration Procedure", page=3),
        ParsedBlock(block_type="text", text="Operating instructions continue here.", page=3),
    ]
    parsed = chunk_parsed_blocks(blocks, _make_quality_report(Path("generic.pdf"), 3), [], [])

    assert "Comprehensive Instrument Calibration and Performance Verification Procedure" in parsed.front_matter_markdown
    assert "Instrument Calibration Procedure" not in parsed.front_matter_markdown


def test_real_sop_wh_082_pdf_sections_tables_and_annexure_titles(tmp_path: Path) -> None:
    """The available SOP PDF preserves its operational headings, table, and annexures."""
    repo_root = Path(__file__).resolve().parents[1]
    search_roots = [repo_root, repo_root / "samples", repo_root / "samples" / "input_sops"]
    pdf_candidates = [
        path
        for root in search_roots
        if root.is_dir()
        for path in root.glob("*.pdf")
        if "sop-wh-082" in path.stem.casefold().replace("_", "-")
    ]
    if not pdf_candidates:
        pytest.skip("SOP-WH-082 PDF is not present in the workspace.")

    parsed = parse_sop_pdf_with_pdf_reader(
        pdf_candidates[0], assets_output_dir=tmp_path / "assets"
    )
    section_numbers = {chunk.section_number for chunk in parsed.chunks}
    expected_sections = {
        "1.0", "2.0", "3.0", "5.0", "6.0", "6.1", "6.2", "6.3", "6.4",
        "7.1", "7.2.1", "7.2.2", "7.3", "7.4", "7.5",
    }
    assert expected_sections <= section_numbers
    assert not any(re.fullmatch(r"\d+[.)]?", section) for section in section_numbers)
    assert not any(section.startswith("SEC-") for section in section_numbers)

    for chunk in parsed.chunks:
        for table in chunk.tables:
            assert table.markdown in chunk.content_markdown

    equipment = next(chunk for chunk in parsed.chunks if chunk.section_number == "5.0")
    equipment_text = equipment.content_markdown + "\n" + "\n".join(
        table.markdown for table in equipment.tables
    )
    for value in ("300 kg", "0.05 kg", "24 hours", "SS 316", "HDPE"):
        assert value in equipment_text
    normalized_equipment_content = " ".join(equipment.content_markdown.split())
    assert "Use only clean, dedicated handling aids" in normalized_equipment_content
    assert "Wooden pallets are strictly prohibited" in normalized_equipment_content
    assert len(equipment.tables) == 1
    assert len(equipment.tables[0].rows) == 5

    section_7_4 = next(chunk for chunk in parsed.chunks if chunk.section_number == "7.4")
    control_text = section_7_4.content_markdown
    expected_controls = (
        "Single-Batch Transfer Rule",
        "Exception for Sealed Finished Goods Dispatch",
        "Damaged, Leaking, or Unlabeled Containers",
        "Cold-Chain Excursion Escalation",
        "Rejected Material Segregation",
    )
    assert all(control in control_text for control in expected_controls)

    annexures = [chunk for chunk in parsed.chunks if chunk.is_likely_annexure]
    assert len(annexures) == 2
    annexure_1 = next(chunk for chunk in annexures if chunk.section_number == "Annexure 1")
    assert annexure_1.section_title == (
        "FORM-WH-082-A: Intra-Facility Material Transfer & "
        "Chain-of-Custody Log (Blank Form)"
    )
    annexure_text = f"{annexure_1.section_title}\n{annexure_1.content_markdown}"
    assert "Chain-of-Custody" in annexure_text
    assert "(Blank Form)" in annexure_text
    annexure_2 = next(chunk for chunk in annexures if chunk.section_number == "Annexure 2")
    assert annexure_2.section_title == (
        "FORM-WH-082-B: Damaged / Quarantine Material Escalation Form (Blank Form)"
    )
    assert "Form (Blank Form)" in annexure_2.content_markdown


def test_pdf_reader_maps_embedded_images_and_page_numbers_to_canonical_assets(
    tmp_path: Path,
) -> None:
    """The PyMuPDF provider saves image bytes and preserves their source page."""
    import pymupdf

    pdf_path = tmp_path / "SOP-IMAGE-001.pdf"
    pdf_document = pymupdf.open()
    page = pdf_document.new_page(width=612, height=792)
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 2, 2), 0)
    pixmap.clear_with(0xFFFFFF)
    page.insert_image(pymupdf.Rect(100, 100, 200, 200), stream=pixmap.tobytes("png"))
    pdf_document.save(pdf_path)
    pdf_document.close()

    assets_dir = tmp_path / "visual_assets"
    parsed = parse_sop_pdf_with_pdf_reader(pdf_path, assets_output_dir=assets_dir)

    assert len(parsed.visual_asset_manifest) == 1
    asset = parsed.visual_asset_manifest[0]
    assert asset.source.page == 1
    assert asset.file_ref is not None
    assert Path(asset.file_ref).is_file()
    assert parsed.chunks[0].visual_asset_ids == [asset.asset_id]


def test_real_sop_eng_047_recovers_page2_and_page4_tables_for_strict_grounding(
    tmp_path: Path,
) -> None:
    """pdf_reader recovers 5.0 (p. 2) and 7.3 (p. 4) bordered tables with exact numeric tokens."""
    from src.first_stage.mapper import _build_table_row_requirements
    from src.first_stage.source_obligations import quantity_key
    from src.validation.source_grounding_gate import _extract_quantitative_tokens

    pdf_path = Path(__file__).resolve().parents[1] / "samples" / "input_sops" / "SOP_ENG_047(T05-07).pdf"
    if not pdf_path.is_file():
        pytest.skip("SOP-ENG-047 PDF is not present in the workspace.")

    parsed = parse_sop_pdf_with_pdf_reader(pdf_path, assets_output_dir=tmp_path / "assets")
    sec5 = next(chunk for chunk in parsed.chunks if chunk.section_number == "5.0")
    sec73 = next(chunk for chunk in parsed.chunks if chunk.section_number == "7.3")

    assert len(sec5.tables) == 1 and sec5.tables[0].page == 2
    assert any(tbl.page == 4 for tbl in sec73.tables)

    reqs_5 = _build_table_row_requirements(sec5)
    reqs_73_p4 = [r for r in _build_table_row_requirements(sec73) if r.source_page == 4]
    toks_5 = {quantity_key(t) for r in reqs_5 for f in (r.statement, *r.verbatim_limits) for t in _extract_quantitative_tokens(f)}
    toks_73_p4 = {quantity_key(t) for r in reqs_73_p4 for f in (r.statement, *r.verbatim_limits) for t in _extract_quantitative_tokens(f)}

    assert quantity_key("5–50 N·m") in toks_5
    assert quantity_key("±10 calendar days") in toks_73_p4
    assert quantity_key("8–12 mm") in toks_73_p4
