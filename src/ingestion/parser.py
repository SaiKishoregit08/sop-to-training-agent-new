"""PDF parsing via Docling or PyMuPDF with deterministic section chunking."""

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import Field

from src.core.instructional_evidence import AnnexureCriterion, AnnexureFormSpec, TRAINING_EXAMPLE_LABEL
from src.core.schemas import (
    AnnexureItem,
    ProcessingWarning,
    SourceCitation,
    StrictContractModel,
    VisualAsset,
)
from src.core.source_visuals import SourceVisual, VisualRegionReview
from src.ingestion.quality_check import (
    PDFQualityError,
    PDFQualityReport,
    check_pdf_quality,
)

_REGULATORY_CITATION_RE = re.compile(
    r"^\s*(?:\d+\s+(?:CFR|U\.?\s*S\.?\s*C\.?)|(?:CFR|U\.?\s*S\.?\s*C\.?)\s+\d+)\b",
    flags=re.IGNORECASE,
)
_SECTION_PREFIX_RE = re.compile(
    r"^(?:Section|Clause)\s+([A-Z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)*)(?:[.)])?(?:\s*[:\-\u2013\u2014]\s*|\s+)(.+)$",
    flags=re.IGNORECASE,
)
_NUMBERED_HEADING_RE = re.compile(
    r"^([A-Z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)+|\d+[.)])(?:\s*[:\-\u2013\u2014]\s*|\s+)(.+)$",
)
_LEADING_NUMERIC_RANGE_RE = re.compile(r"^\s*\d+\.\d+\s*[-\u2013\u2014]\s*\d")
_LEADING_MEASUREMENT_RE = re.compile(
    r"^\s*\d+(?:\.\d+)?\s*(?:µg|ug|mg|kg|g|mL|µL|L|mm|cm²|cm2|cm|m²|m2|m³|m3|µm|μm|um|°\s*[CF]|kPa|mbar|Pa|bar|psi|rpm|Hz|%|CFU|ACPH)(?![A-Za-z])",
    flags=re.IGNORECASE,
)
_BARE_SECTION_ID_RE = re.compile(
    r"^(?:(?:Section|Clause)\s+)?([A-Z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)+)[.)]?$",
    flags=re.IGNORECASE,
)
_ANNEXURE_HEADING_RE = re.compile(
    r"^(Annexure|Appendix|Attachment|Exhibit|Form)\s*([-:#])?\s*([A-Za-z0-9.\-]+)?(?:\s*[:\-\u2013\u2014]?\s*(.*))?$",
    flags=re.IGNORECASE,
)
_ANNEXURE_IDENT_RE = re.compile(r"^(?:[A-Za-z0-9]*\d[A-Za-z0-9.\-]*|[A-Z]|[IVXLCDM]+)$")
_ANNEXURE_TITLE_RE = re.compile(
    r"\b(annexure|appendix|attachment|exhibit|blank\s+form|logbook\s+template|checklist\s+form)\b|^form\b|\bform-[a-z0-9]+",
    flags=re.IGNORECASE,
)


class ParsedBlock(StrictContractModel):
    """Atomic layout block emitted by PDF extraction or synthetic fixtures."""

    block_type: Literal["heading", "text", "table", "figure"]
    text: str
    page: int = Field(..., ge=1)
    heading_level: int | None = None
    table_rows: list[list[str]] | None = None
    asset_id: str | None = None


class PDFReaderConfigError(RuntimeError):
    """Raised when PyMuPDF is selected but not installed in the runtime environment."""


class ParsedTable(StrictContractModel):
    """Native Python table extracted without pandas."""

    table_id: str
    page: int = Field(..., ge=1)
    headers: list[str]
    rows: list[list[str]]
    markdown: str


class SectionChunk(StrictContractModel):
    """SOP section (or split continuation) bounded for Stage 2 LLM mapping."""

    chunk_id: str
    section_number: str
    section_title: str
    page_start: int = Field(..., ge=1)
    page_end: int = Field(..., ge=1)
    content_markdown: str
    tables: list[ParsedTable]
    visual_asset_ids: list[str]
    is_likely_annexure: bool


class ParsedSOPDocument(StrictContractModel):
    """Complete Stage 1 ingestion artifact passed to Stage 2."""

    quality_report: PDFQualityReport
    front_matter_markdown: str
    chunks: list[SectionChunk]
    visual_asset_manifest: list[VisualAsset]
    warnings: list[ProcessingWarning]


def collect_annexure_criteria(
    parsed: ParsedSOPDocument, annexures: list[AnnexureItem],
) -> tuple[AnnexureCriterion, ...]:
    """Copy explicit activity/acceptance cells from a uniquely indexed source form."""
    output = []
    for chunk in parsed.chunks:
        if not chunk.is_likely_annexure:
            continue
        heading = f"{chunk.section_number} {chunk.section_title}".casefold()
        for table in chunk.tables:
            owners = [
                item for item in annexures
                if item.source.page <= table.page <= (item.source.page_end or item.source.page)
                and any(re.search(rf"(?<![\w-]){re.escape(value.casefold())}(?![\w-])", heading)
                        for value in (item.annexure_id, item.title) if value)
            ]
            if len(owners) != 1:
                continue
            headers = [" ".join(value.casefold().split()) for value in table.headers]
            criteria = [i for i, value in enumerate(headers) if value in {"acceptance criterion", "acceptance criteria"}]
            activities = [i for i, value in enumerate(headers) if re.search(r"\b(?:activity|task|check|inspection)\b", value)
                          and not re.search(r"\b(?:criteria|result|reading|status|date|signature)\b", value)]
            if len(criteria) != 1 or len(activities) != 1:
                continue
            owner = owners[0]
            for row, values in enumerate(table.rows, 1):
                if len(values) <= max(activities[0], criteria[0]):
                    continue
                activity, criterion = values[activities[0]], values[criteria[0]]
                if activity.strip() and criterion.strip():
                    output.append(AnnexureCriterion(owner.annexure_id, owner.source.section, table.page,
                                                    table.table_id, row, activity, criterion))
    return tuple(dict.fromkeys(output))


def _synthesize_example_value(header: str, criterion: str = "") -> str:
    """Generate clearly fictional, criteria-consistent demo cell content (never real signatures)."""
    h = " ".join(header.casefold().split())
    if re.search(r"\b(?:sign(?:ature)?|initials?|done\s+by|verified\s+by|reviewed\s+by|approved\s+by)\b", h):
        return "[Demo Initials — Trainer Review]"
    if re.search(r"\bdate\b", h) and re.search(r"\btime\b", h):
        return "2026-01-15 08:30 (Demo)"
    if re.search(r"\bdate\b", h):
        return "2026-01-15 (Demo)"
    if re.search(r"\bstatus\b|pass\s*/\s*fail", h):
        return "Pass (Demo)"
    if re.search(r"\blocation\b|\barea\b|\bzone\b|\bsuite\b", h):
        return "LOC-DEMO-01"
    if re.search(r"\blot\b|\bbatch\b|\bvolume\b", h):
        return "LOT-DEMO-001 / Per SOP"
    if re.search(r"\btest\s+type\b|\bmethod\b|\bactivity\b", h):
        return "Sample Routine Check (Demo)"
    if re.search(r"\bresult\b|\breading\b|\bobserved\b|\bcount\b|\bvalue\b", h):
        if criterion:
            if m := re.search(r"\bNMT\s+(\d+(?:\.\d+)?)\s*([A-Za-zµμ/%³]*)", criterion, re.I):
                num = float(m.group(1))
                demo_num = 0 if num <= 1 else int(num // 2)
                unit = f" {m.group(2)}" if m.group(2) else ""
                return f"{demo_num}{unit} (Meets criterion — Demo)"
            if m := re.search(r"(?:≥|>=|\bNLT\b|\bminimum\s+(?:of\s+)?)\s*(\d+(?:\.\d+)?)\s*([A-Za-zµμ/%³]*)", criterion, re.I):
                num = float(m.group(1))
                demo_num = int(num) if num == int(num) else num
                unit = f" {m.group(2)}" if m.group(2) else ""
                return f"{demo_num}{unit} (Meets criterion — Demo)"
        return "Within SOP criterion (Demo)"
    if re.search(r"\bstep\b|#\b", h):
        return "1"
    return "Demo entry"


def extract_annexure_forms(
    parsed: ParsedSOPDocument,
    annexures: list[AnnexureItem],
    criteria: tuple[AnnexureCriterion, ...] = (),
    recording_requirements: list[str] | None = None,
) -> tuple[AnnexureFormSpec, ...]:
    """Extract header fields, columns, criteria, recording rules, and labeled demo examples for all annexure forms."""
    if not annexures:
        return ()
    criteria_by_id: dict[str, list[AnnexureCriterion]] = {}
    for crit in criteria:
        criteria_by_id.setdefault(crit.annexure_id.upper(), []).append(crit)

    forms: list[AnnexureFormSpec] = []
    for annex in annexures:
        start_p = annex.source.page
        end_p = annex.source.page_end or start_p
        matching_chunks = [
            ch for ch in parsed.chunks
            if ch.is_likely_annexure
            and ch.page_start <= end_p
            and ch.page_end >= start_p
            and any(
                val and val.casefold() in f"{ch.section_number} {ch.section_title}".casefold()
                for val in (annex.annexure_id, annex.title)
            )
        ]
        header_fields: list[str] = []
        col_headings: list[str] = []
        for ch in matching_chunks:
            for raw_line in ch.content_markdown.splitlines():
                line = raw_line.strip()
                if not line or line.startswith(("#", "|", "[Page", "[Visual")):
                    continue
                if "___" in line or "[ ]" in line or "____" in line:
                    for part in re.split(r"\s*\|\s*", line):
                        cleaned = " ".join(part.split()).strip()
                        if cleaned and cleaned not in header_fields:
                            header_fields.append(cleaned)
            for tbl in ch.tables:
                if tbl.headers and not col_headings:
                    merged_headers = [" ".join(h.split()).strip() for h in tbl.headers]
                    # Merge a wrapped continuation header row (e.g., blank leading cell,
                    # no digits, closing an unmatched '(' or trailing '/').
                    if tbl.rows:
                        first_row = tbl.rows[0]
                        non_empty = [c.strip() for c in first_row if c.strip()]
                        closes_wrap = any(
                            idx < len(merged_headers)
                            and first_row[idx].strip()
                            and (
                                merged_headers[idx].endswith("/")
                                or merged_headers[idx].count("(") > merged_headers[idx].count(")")
                            )
                            for idx in range(len(first_row))
                        )
                        if non_empty and not first_row[0].strip() and not any(re.search(r"\d", c) for c in non_empty) and closes_wrap:
                            for idx, cont in enumerate(first_row):
                                if idx < len(merged_headers) and cont.strip():
                                    merged_headers[idx] = " ".join(f"{merged_headers[idx]} {cont.strip()}".split())
                    col_headings = [h for h in merged_headers if h]

        own_crit = tuple(criteria_by_id.get(annex.annexure_id.upper(), []))
        form_kind = (
            "checklist_with_criteria"
            if own_crit
            else ("blank_log_template" if col_headings else "exhibit")
        )
        rec_rules = tuple(
            r for r in (recording_requirements or [])
            if annex.annexure_id.casefold() in r.casefold()
        )
        example_rows: list[tuple[str, ...]] = []
        if col_headings:
            if own_crit:
                # Build one clearly fictional demo row grounded on the first extracted criterion.
                for crit_row in own_crit[:3]:
                    row_vals = []
                    for col in col_headings:
                        cl = col.casefold()
                        if re.search(r"\bstep\b|^#$", cl):
                            row_vals.append(str(crit_row.row))
                        elif re.search(r"\b(?:activity|task|check|inspection)\b", cl) and not re.search(r"\bcriteria|result|status\b", cl):
                            row_vals.append(crit_row.activity)
                        elif re.search(r"\bcriteri", cl):
                            row_vals.append(crit_row.criterion)
                        else:
                            row_vals.append(_synthesize_example_value(col, crit_row.criterion))
                    example_rows.append(tuple(row_vals))
            else:
                example_rows.append(tuple(_synthesize_example_value(col) for col in col_headings))

        purpose_text = annex.purpose
        if not purpose_text or purpose_text == "Original source reference":
            if form_kind == "checklist_with_criteria":
                purpose_text = f"Qualification & verification checklist ({len(own_crit)} criteria rows)"
            elif form_kind == "blank_log_template":
                purpose_text = f"Contemporaneous blank log template ({len(col_headings)} columns)"

        forms.append(
            AnnexureFormSpec(
                annexure_id=annex.annexure_id,
                title=annex.title,
                form_kind=form_kind,
                section=annex.source.section,
                page=start_p,
                page_end=annex.source.page_end,
                purpose=purpose_text,
                header_fields=tuple(header_fields),
                column_headings=tuple(col_headings),
                criteria_rows=own_crit,
                recording_rules=rec_rules,
                example_label=TRAINING_EXAMPLE_LABEL,
                example_rows=tuple(example_rows),
            )
        )
    return tuple(forms)


@dataclass
class _RenderedItem:
    """Internal rendered block unit used for exact page/table tracking during chunk splits."""

    markdown: str
    page: int
    table: ParsedTable | None = None
    asset_id: str | None = None


@dataclass
class _SectionAccumulator:
    """Mutable accumulator for a logical SOP section before chunk-size splitting."""

    section_number: str
    section_title: str
    is_likely_annexure: bool
    items: list[_RenderedItem] = field(default_factory=list)


def _escape_md_cell(value: str) -> str:
    """Escape pipes and collapse newlines for valid Markdown table cells."""
    return " ".join(value.replace("|", "\\|").splitlines()).strip()


def _rows_to_markdown(raw_rows: list[list[str]]) -> tuple[list[str], list[list[str]], str]:
    """Normalize table rows into headers, body rows, and a Markdown pipe table."""
    if not raw_rows:
        return [], [], ""

    col_count = max(len(row) for row in raw_rows)
    if col_count == 0:
        return [], [], ""

    normalized = [
        [_escape_md_cell(row[idx]) if idx < len(row) else "" for idx in range(col_count)]
        for row in raw_rows
    ]
    headers = normalized[0]
    body_rows = normalized[1:]

    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in body_rows:
        lines.append("| " + " | ".join(row) + " |")
    return headers, body_rows, "\n".join(lines)


def _extract_table_rows_from_docling(table_item: Any) -> list[list[str]]:
    """Extract table cell grid strictly into native Python lists (never pandas)."""
    data = getattr(table_item, "data", None)
    grid = getattr(data, "grid", None) if data is not None else None
    if grid:
        rows: list[list[str]] = []
        for row in grid:
            rows.append([str(getattr(cell, "text", cell) or "").strip() for cell in row])
        if rows:
            return rows

    export_md = getattr(table_item, "export_to_markdown", None)
    if callable(export_md):
        md_text = str(export_md() or "").strip()
        if md_text:
            return _parse_markdown_table_rows(md_text)
    return []


def _parse_markdown_table_rows(markdown_text: str) -> list[list[str]]:
    """Parse pipe-delimited Markdown table text into native row lists."""
    rows: list[list[str]] = []
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(re.fullmatch(r":?-{3,}:?", cell or "---") for cell in cells):
            continue
        rows.append(cells)
    return rows


def _extract_page_no(
    item: Any,
    last_page: int,
    warnings: list[ProcessingWarning],
) -> int:
    """Extract 1-based PDF page number from Docling item provenance."""
    prov = getattr(item, "prov", None)
    if prov:
        page_no = getattr(prov[0], "page_no", None)
        if isinstance(page_no, int) and page_no >= 1:
            return page_no

    warnings.append(
        ProcessingWarning(
            code="MISSING_PROVENANCE_PAGE",
            severity="warning",
            message=(
                "Docling item lacked 1-based provenance page_no; "
                f"defaulted to page {last_page}."
            ),
            source=None,
        )
    )
    return max(1, last_page)


def _detect_heading_parts(
    text: str,
    explicit_heading: bool,
    fallback_index: int,
) -> tuple[str, str] | None:
    """Return `(section_number, section_title)` if block text is a section heading."""
    cleaned = " ".join(text.splitlines()).strip()
    cleaned = re.sub(r"^#+\s+", "", cleaned).strip()
    if not cleaned:
        return None
    # A decimal range at the start of a line is a quantitative value, not a section.
    # Return before the explicit-heading fallback so it cannot become a synthetic SEC-N.
    if _LEADING_NUMERIC_RANGE_RE.match(cleaned) or _LEADING_MEASUREMENT_RE.match(cleaned):
        return None
    if _REGULATORY_CITATION_RE.match(cleaned):
        return None
    if not explicit_heading and ("\n" in text.strip() or len(cleaned) > 140):
        return None

    annex_match = _ANNEXURE_HEADING_RE.match(cleaned)
    if annex_match:
        prefix = annex_match.group(1).title()
        delim = annex_match.group(2) or ""
        ident = (annex_match.group(3) or "").strip()
        rest = (annex_match.group(4) or "").strip()
        is_form = prefix.casefold() == "form"
        if (not is_form and (not ident or delim in {":", "-", "#"})) or (
            ident and _ANNEXURE_IDENT_RE.match(ident)
        ):
            sec_num = f"{prefix} {ident}".strip() if ident else prefix
            # Keep the identifier in section_number only; repeating it in the title
            # creates doubled citations such as an identifier followed by itself.
            sec_title = rest if rest else sec_num
            return sec_num, sec_title

    prefix_match = _SECTION_PREFIX_RE.match(cleaned)
    if prefix_match:
        raw_num = prefix_match.group(1).strip().rstrip(".)")
        if re.match(r"^[a-z]\.", raw_num):
            raw_num = raw_num[0].upper() + raw_num[1:]
        sec_title = prefix_match.group(2).strip()
        return raw_num, sec_title

    num_match = _NUMBERED_HEADING_RE.match(cleaned)
    if num_match:
        sec_num = num_match.group(1).strip().rstrip(".)")
        sec_title = num_match.group(2).strip()
        return sec_num, sec_title

    if explicit_heading:
        bare_match = _BARE_SECTION_ID_RE.match(cleaned)
        if bare_match:
            sec_num = bare_match.group(1).strip().rstrip(".)")
            if re.match(r"^[a-z]\.", sec_num):
                sec_num = sec_num[0].upper() + sec_num[1:]
            return sec_num, cleaned
        return f"SEC-{fallback_index}", cleaned
    return None


def _single_integer_heading_is_section(text: str, current_section: str) -> bool:
    """Accept only short, monotonic top-level integer headings, not numbered steps."""
    cleaned = " ".join(text.splitlines()).strip()
    match = _NUMBERED_HEADING_RE.match(cleaned)
    if not match or not re.fullmatch(r"\d+[.)]", match.group(1)):
        return True
    title = match.group(2).strip()
    if len(cleaned) > 100 or ":" in title or title.endswith((".", ";")):
        return False
    current = current_section.strip()
    if current == "FRONT_MATTER":
        return True
    if re.fullmatch(r"\d+(?:\.\d+)+", current) or re.fullmatch(
        r"[A-Z]\.\d+(?:\.\d+)*", current, re.IGNORECASE
    ):
        return False
    current_top = re.match(r"^(\d+)", current)
    candidate = int(match.group(1)[:-1])
    return current_top is None or candidate > int(current_top.group(1))


def _is_wrapped_form_label(text: str) -> bool:
    """Identify a wrapped blank-form label that belongs to the prior annexure title."""
    return bool(re.fullmatch(r"Form\s*\(\s*Blank\s+Form\s*\)", text.strip(), re.I))


def _split_inline_numbered_heading_body(text: str) -> tuple[str, str] | None:
    """Separate a numbered heading from prose printed after its title on the same line."""
    match = re.match(
        r"^((?:(?:Section|Clause)\s+)?\d+(?:\.\d+)+\s+[^:]+?):\s+(.+)$",
        text.strip(),
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    return match.group(1).strip(), match.group(2).strip()


def _normalize_heading_match(text: str) -> str:
    """Normalize heading/table text for matching without relying on document-specific names."""
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def _reconstruct_table_rows_from_positioned_lines(
    lines: list[tuple[float, float, str]],
    start_y: float,
) -> tuple[list[list[str]], list[tuple[float, float, str]], float | None]:
    """Recover complete table cell text when a PDF table detector merges sections."""
    positioned = sorted(
        ((y, x, text) for y, x, text in lines if y > start_y and text.strip()),
        key=lambda item: (item[0], item[1]),
    )
    baselines: list[tuple[float, list[tuple[float, str]]]] = []
    for y, x, text in positioned:
        if baselines and abs(y - baselines[-1][0]) <= 2.0:
            baselines[-1][1].append((x, text))
        else:
            baselines.append((y, [(x, text)]))

    first_table_baseline = next(
        (idx for idx, (_y, cells) in enumerate(baselines) if len(cells) >= 2),
        None,
    )
    if first_table_baseline is None:
        return [], [], None
    table_start_y = baselines[first_table_baseline][0]
    introductory_lines = [item for item in positioned if item[0] < table_start_y]
    x_positions = sorted(x for x, _text in baselines[first_table_baseline][1])
    columns: list[float] = []
    for x in x_positions:
        if not columns or x - columns[-1] > 30.0:
            columns.append(x)
    if len(columns) < 2:
        return [], [], None

    table_baselines = baselines[first_table_baseline:]
    gaps = sorted(
        table_baselines[idx][0] - table_baselines[idx - 1][0]
        for idx in range(1, len(table_baselines))
    )
    typical_line_gap = gaps[len(gaps) // 2] if gaps else 0.0
    row_gap_threshold = typical_line_gap * 1.5
    if not any(gap > row_gap_threshold for gap in gaps):
        return [], [], None

    rows: list[list[str]] = []
    prior_y: float | None = None
    for y, cells in table_baselines:
        if prior_y is None or y - prior_y > row_gap_threshold:
            rows.append([""] * len(columns))
        row = rows[-1]
        for x, text in cells:
            column_idx = min(range(len(columns)), key=lambda idx: abs(columns[idx] - x))
            row[column_idx] = " ".join(value for value in (row[column_idx], text) if value)
        prior_y = y
    if not any(any(cell for cell in row) for row in rows):
        return [], [], None
    return rows, introductory_lines, table_start_y


def _extract_strict_table_rows(
    bbox: tuple[float, float, float, float],
    table: Any,
    page_lines: list[tuple[float, float, float, float, str]],
) -> list[list[str]]:
    """Reconstruct crisp table rows from positioned page spans inside a strict-detected bbox."""
    in_box = [
        (y, x, cx, cy, txt)
        for y, x, cx, cy, txt in page_lines
        if bbox[0] <= cx <= bbox[2] and bbox[1] <= cy <= bbox[3]
    ]
    rows, _, _ = _reconstruct_table_rows_from_positioned_lines(
        [(y, x, txt) for y, x, _cx, _cy, txt in in_box],
        bbox[1] - 5.0,
    )
    if len(rows) >= 2 and len(rows[0]) >= 2:
        return rows

    table_rows = getattr(table, "rows", None) or []
    if len(table_rows) < 2:
        return []
    col_bounds = next(
        (
            [(float(cell[0]), float(cell[2])) for cell in cells]
            for tr in table_rows
            if (cells := getattr(tr, "cells", None) or [])
            and len(cells) >= 2
            and not any(cell is None for cell in cells)
        ),
        [],
    )
    if not col_bounds:
        return []
    # Split any cell bound that merges two side-by-side columns (e.g. borderless Key | Value pairs).
    refined_bounds: list[tuple[float, float]] = []
    for c0, c1 in col_bounds:
        split_xs: list[float] = []
        for tr in table_rows:
            rb = getattr(tr, "bbox", None)
            if not rb or len(rb) != 4:
                continue
            cell_lines = sorted(
                (y, x, cx, cy, txt)
                for y, x, cx, cy, txt in in_box
                if float(rb[1]) <= cy <= float(rb[3]) and c0 <= cx <= c1
            )
            by_baseline: list[list[tuple[float, float, float, str]]] = []
            for y, x, cx, _cy, txt in cell_lines:
                if by_baseline and abs(y - by_baseline[-1][0][0]) <= 3.0:
                    by_baseline[-1].append((y, x, cx, txt))
                else:
                    by_baseline.append([(y, x, cx, txt)])
            for grp in by_baseline:
                if len(grp) == 2:
                    left, right = sorted(grp, key=lambda item: item[1])
                    if right[1] - left[1] > 25.0 and right[2] > left[2]:
                        split_xs.append(right[1] - 2.0)
        if split_xs:
            mid = sorted(split_xs)[len(split_xs) // 2]
            refined_bounds.extend([(c0, mid - 0.1), (mid, c1)])
        else:
            refined_bounds.append((c0, c1))
    col_bounds = refined_bounds

    reconstructed: list[list[str]] = []
    for table_row in table_rows:
        rb = getattr(table_row, "bbox", None)
        if not rb or len(rb) != 4:
            continue
        row_cells = [""] * len(col_bounds)
        row_lines = sorted(
            (y, x, cx, cy, txt)
            for y, x, cx, cy, txt in in_box
            if float(rb[1]) <= cy <= float(rb[3])
        )
        for _y, _x, cx, _cy, txt in row_lines:
            cidx = next(
                (idx for idx, (c0, c1) in enumerate(col_bounds) if c0 <= cx <= c1),
                None,
            )
            if cidx is None:
                cidx = min(
                    range(len(col_bounds)),
                    key=lambda idx: abs((col_bounds[idx][0] + col_bounds[idx][1]) / 2.0 - cx),
                )
            row_cells[cidx] = " ".join(v for v in (row_cells[cidx], txt) if v)
        if any(row_cells):
            reconstructed.append(row_cells)
    return reconstructed if len(reconstructed) >= 2 else []


def extract_blocks_with_docling(
    pdf_path: Path,
    assets_output_dir: Path | None = None,
) -> tuple[list[ParsedBlock], list[VisualAsset], list[ProcessingWarning]]:
    """Parse PDF layout with Docling into native blocks, VisualAssets, and warnings."""
    from docling.document_converter import DocumentConverter

    converter = DocumentConverter()
    conversion = converter.convert(str(pdf_path))
    doc = conversion.document

    blocks: list[ParsedBlock] = []
    visual_assets: list[VisualAsset] = []
    warnings: list[ProcessingWarning] = []

    last_page = 1
    current_section = "FRONT_MATTER"
    heading_counter = 0
    asset_counter = 0

    for entry in doc.iterate_items():
        item, level = entry if isinstance(entry, tuple) else (entry, None)
        page_no = _extract_page_no(item, last_page, warnings)
        last_page = page_no

        label_raw = getattr(item, "label", "")
        label = str(getattr(label_raw, "value", label_raw)).lower()
        class_name = type(item).__name__.lower()

        if "table" in label or "table" in class_name:
            table_rows = _extract_table_rows_from_docling(item)
            _, _, md = _rows_to_markdown(table_rows)
            blocks.append(
                ParsedBlock(
                    block_type="table",
                    text=md,
                    page=page_no,
                    table_rows=table_rows,
                )
            )
            continue

        if "picture" in label or "figure" in label or "picture" in class_name:
            asset_counter += 1
            asset_id = f"VIS-{asset_counter:03d}"
            caption_fn = getattr(item, "caption_text", None)
            caption = (
                str(caption_fn(doc) or "").strip()
                if callable(caption_fn)
                else str(getattr(item, "text", "") or "").strip()
            ) or f"Figure {asset_counter}"

            file_ref: str | None = None
            if assets_output_dir is not None:
                get_image = getattr(item, "get_image", None)
                image = get_image(doc) if callable(get_image) else None
                if image is not None:
                    assets_output_dir.mkdir(parents=True, exist_ok=True)
                    out_path = assets_output_dir / f"{asset_id}.png"
                    image.save(out_path)
                    file_ref = str(out_path)

            visual_assets.append(
                VisualAsset(
                    asset_id=asset_id,
                    asset_type="diagram",
                    caption=caption,
                    source=SourceCitation(section=current_section, page=page_no),
                    file_ref=file_ref,
                )
            )
            blocks.append(
                ParsedBlock(
                    block_type="figure",
                    text=caption,
                    page=page_no,
                    asset_id=asset_id,
                )
            )
            continue

        text = str(getattr(item, "text", "") or "").strip()
        if not text:
            continue

        is_heading = (
            ("header" in label or "title" in label or "sectionheader" in class_name)
            and not _REGULATORY_CITATION_RE.match(text)
        )
        if is_heading:
            heading_counter += 1
            parts = _detect_heading_parts(text, explicit_heading=True, fallback_index=heading_counter)
            if parts is not None and not _single_integer_heading_is_section(text, current_section):
                parts = None
            if parts is not None:
                current_section = parts[0]
            blocks.append(
                ParsedBlock(
                    block_type="heading",
                    text=text,
                    page=page_no,
                    heading_level=int(level) if isinstance(level, int) and level >= 1 else 2,
                )
            )
            continue

        parts = _detect_heading_parts(text, explicit_heading=False, fallback_index=heading_counter + 1)
        if parts is not None and not _single_integer_heading_is_section(text, current_section):
            parts = None
        if parts is not None:
            current_section = parts[0]
        blocks.append(ParsedBlock(block_type="text", text=text, page=page_no))

    return blocks, visual_assets, warnings


def extract_blocks_with_pdf_reader(
    pdf_path: Path,
    assets_output_dir: Path | None = None,
    *,
    source_visuals: list[SourceVisual] | None = None,
    source_visual_directory: Path | None = None,
    visual_reviews: tuple[VisualRegionReview, ...] = (),
    separate_reviewed_figure_text: bool = False,
) -> tuple[list[ParsedBlock], list[VisualAsset], list[ProcessingWarning]]:
    """Extract page text, tables, and embedded images with the PyMuPDF engine."""
    try:
        import pymupdf
    except ImportError as exc:
        raise PDFReaderConfigError(
            "The pdf_reader ingestion provider requires PyMuPDF; install project dependencies."
        ) from exc

    path = Path(pdf_path)
    asset_dir = Path(assets_output_dir) if assets_output_dir is not None else None
    blocks: list[ParsedBlock] = []
    visual_assets: list[VisualAsset] = []
    warnings: list[ProcessingWarning] = []
    asset_ids_by_digest: dict[str, str] = {}
    current_section = "FRONT_MATTER"
    heading_counter = 0
    asset_counter = 0

    try:
        document = pymupdf.open(str(path))
    except Exception as exc:
        raise PDFQualityError(f"PyMuPDF could not open '{path.name}': {exc}") from exc

    try:
        if any(review.page > len(document) for review in visual_reviews):
            raise ValueError("Reviewed visual refers to a page outside the source PDF.")
        pages_meta: list[tuple[int, float, list[dict[str, Any]]]] = []
        margin_pages: dict[str, set[int]] = {}
        for page_index, page in enumerate(document):
            page_number = page_index + 1
            page_height = float(page.rect.height or 0.0)
            page_dict_blocks = page.get_text("dict").get("blocks", [])
            pages_meta.append((page_number, page_height, page_dict_blocks))
            if page_height > 0:
                for block in page_dict_blocks:
                    if block.get("type") != 0:
                        continue
                    blk_bbox = block.get("bbox") or (0, 0, 0, 0)
                    for line in block.get("lines", []):
                        lb = tuple(float(v) for v in (line.get("bbox") or blk_bbox))
                        if len(lb) != 4:
                            continue
                        if lb[1] <= page_height * 0.10 or lb[3] >= page_height * 0.90:
                            txt = "".join(str(s.get("text") or "") for s in line.get("spans", [])).strip()
                            if re.match(
                                r"^(?:annexure|appendix|exhibit|figure\s+\d|table\s+\d|\d+(?:\.\d+)+\b)",
                                txt,
                                re.I,
                            ):
                                continue
                            norm = _normalize_margin_line(txt)
                            if norm and len(norm.split()) >= 2:
                                margin_pages.setdefault(norm, set()).add(page_number)
        repeated_margin_lines = {norm for norm, pgset in margin_pages.items() if len(pgset) >= 2}

        for page_index, page in enumerate(document):
            page_number, page_height, page_dict_blocks = pages_meta[page_index]
            figure_boxes = [pymupdf.Rect(review.bbox) for review in visual_reviews
                            if separate_reviewed_figure_text and review.page == page_number
                            and review.kind in {"flowchart", "diagram"} and review.bbox is not None]
            table_events: list[tuple[float, float, list[list[str]], tuple[float, ...]]] = []
            table_bboxes: list[tuple[float, float, float, float]] = []

            find_tables = getattr(page, "find_tables", None)
            if callable(find_tables):
                try:
                    for table in find_tables().tables:
                        rows = [
                            [str(cell or "").strip() for cell in row]
                            for row in (table.extract() or [])
                        ]
                        rows = [row for row in rows if any(row)]
                        bbox = tuple(float(value) for value in table.bbox)
                        if rows and len(bbox) == 4:
                            table_bboxes.append(bbox)
                            table_events.append((bbox[1], bbox[0], rows, bbox))
                    if not table_bboxes:
                        page_line_coords: list[tuple[float, float, float, float, str]] = []
                        for blk in page_dict_blocks:
                            if blk.get("type") != 0:
                                continue
                            blk_bbox = blk.get("bbox") or (0, 0, 0, 0)
                            for ln in blk.get("lines", []):
                                line_txt = "".join(
                                    str(sp.get("text") or "") for sp in ln.get("spans", [])
                                ).strip()
                                if not line_txt:
                                    continue
                                lb = tuple(float(v) for v in (ln.get("bbox") or blk_bbox))
                                if len(lb) == 4:
                                    page_line_coords.append(
                                        (lb[1], lb[0], (lb[0] + lb[2]) / 2, (lb[1] + lb[3]) / 2, line_txt)
                                    )
                        sorted_coords = sorted(page_line_coords, key=lambda item: (item[0], item[1]))
                        has_multicolumn = any(
                            abs(sorted_coords[i][0] - sorted_coords[j][0]) <= 2.5
                            and abs(sorted_coords[i][1] - sorted_coords[j][1]) > 40.0
                            for i in range(len(sorted_coords))
                            for j in range(i + 1, min(i + 8, len(sorted_coords)))
                        )
                        if has_multicolumn:
                            for strict_table in find_tables(
                                vertical_strategy="lines_strict",
                                horizontal_strategy="lines_strict",
                            ).tables:
                                bbox = tuple(float(value) for value in strict_table.bbox)
                                if len(bbox) != 4:
                                    continue
                                rows = _extract_strict_table_rows(bbox, strict_table, page_line_coords)
                                if len(rows) >= 2 and len(rows[0]) >= 2:
                                    table_bboxes.append(bbox)
                                    table_events.append((bbox[1], bbox[0], rows, bbox))
                except Exception as exc:
                    warnings.append(
                        ProcessingWarning(
                            code="PDF_READER_TABLE_EXTRACTION_FAILED",
                            severity="warning",
                            message=(
                                f"PyMuPDF could not extract detected tables on page "
                                f"{page_number}: {exc}"
                            ),
                            source=SourceCitation(section=current_section, page=page_number),
                        )
                    )

            events: list[tuple[float, float, str, Any]] = []
            figure_lines: set[tuple[float, float, str]] = set()
            table_heading_breaks: dict[tuple[float, ...], list[tuple[float, str]]] = {}
            table_text_lines: dict[tuple[float, ...], list[tuple[float, float, str]]] = {}
            for block in page_dict_blocks:
                bbox_raw = block.get("bbox") or (0, 0, 0, 0)
                bbox = tuple(float(value) for value in bbox_raw)
                if len(bbox) != 4:
                    continue
                kind = block.get("type")
                if kind == 0:
                    center_x = (bbox[0] + bbox[2]) / 2
                    center_y = (bbox[1] + bbox[3]) / 2
                    for line in block.get("lines", []):
                        spans = line.get("spans", [])
                        line_text = "".join(str(span.get("text") or "") for span in spans).strip()
                        if not line_text:
                            continue
                        line_bbox = tuple(float(value) for value in (line.get("bbox") or bbox))
                        in_margin = page_height > 0 and (
                            line_bbox[1] <= page_height * 0.10 or line_bbox[3] >= page_height * 0.90
                        )
                        if (in_margin and _normalize_margin_line(line_text) in repeated_margin_lines) or (
                            (in_margin or current_section != "FRONT_MATTER")
                            and _RUNNING_FOOTER_RE.fullmatch(line_text)
                        ):
                            continue
                        if any(box.contains(pymupdf.Rect(line_bbox)) for box in figure_boxes):
                            figure_lines.add((line_bbox[1], line_bbox[0], line_text))
                        heading_parts = _detect_heading_parts(
                            line_text,
                            explicit_heading=False,
                            fallback_index=heading_counter + 1,
                        )
                        if heading_parts is not None and not _single_integer_heading_is_section(
                            line_text, current_section
                        ):
                            heading_parts = None
                        containing_table = next(
                            (
                                table_bbox
                                for table_bbox in table_bboxes
                                if table_bbox[0] <= (line_bbox[0] + line_bbox[2]) / 2 <= table_bbox[2]
                                and table_bbox[1] <= (line_bbox[1] + line_bbox[3]) / 2 <= table_bbox[3]
                            ),
                            None,
                        )
                        if containing_table is not None and heading_parts is not None:
                            table_heading_breaks.setdefault(containing_table, []).append(
                                (line_bbox[1], line_text)
                            )
                        if containing_table is not None:
                            table_text_lines.setdefault(containing_table, []).append(
                                (line_bbox[1], line_bbox[0], line_text)
                            )
                        if any(
                            x0 <= center_x <= x1 and y0 <= center_y <= y1
                            for x0, y0, x1, y1 in table_bboxes
                        ) and heading_parts is None:
                            continue
                        font_size = max((float(span.get("size") or 0) for span in spans), default=0)
                        is_bold = any(int(span.get("flags") or 0) & 16 for span in spans)
                        events.append((line_bbox[1], line_bbox[0], "text", (line_text, font_size, is_bold)))
                elif kind == 1:
                    image_bytes = block.get("image")
                    if image_bytes:
                        events.append((bbox[1], bbox[0], "image", (block, bytes(image_bytes))))

            recovered_visual_tables = []
            for y, x, rows, bbox in table_events:
                heading_breaks = sorted(table_heading_breaks.get(bbox, []))
                if not heading_breaks:
                    events.append((y, x, "table", (rows, bbox)))
                    continue

                row_start = 0
                segment_y = y
                recovered: list[tuple[float, str]] = []
                for heading_y, heading_text in heading_breaks:
                    parts = _detect_heading_parts(
                        heading_text,
                        explicit_heading=False,
                        fallback_index=heading_counter + 1,
                    )
                    if parts is None:
                        continue
                    title_norm = _normalize_heading_match(parts[1])
                    row_index = next(
                        (
                            idx
                            for idx in range(row_start, len(rows))
                            if title_norm
                            and title_norm
                            in _normalize_heading_match(" ".join(str(cell or "") for cell in rows[idx]))
                        ),
                        None,
                    )
                    if row_index is None:
                        continue
                    if row_index > row_start:
                        prior_rows = rows[row_start:row_index]
                        if len(prior_rows[0]) == 1:
                            earlier_lines = [line for line in table_text_lines.get(bbox, []) if line[0] < heading_y]
                            recovered_rows, _, _ = _reconstruct_table_rows_from_positioned_lines(
                                earlier_lines, segment_y - 2,
                            )
                            if (len(recovered_rows) > 1 and len(recovered_rows[0]) == 2
                                    and re.match(r"^(?:Term|Abbreviation)\b", recovered_rows[0][0], re.I)
                                    and re.match(r"^(?:Definition|Meaning)\b", recovered_rows[0][1], re.I)
                                    and all(left and right for left, right in recovered_rows)):
                                prior_rows = recovered_rows
                        events.append((segment_y, x, "table", (prior_rows, bbox)))
                    recovered.append((heading_y, heading_text))
                    row_start = row_index + 1
                    segment_y = heading_y + 0.01
                if row_start < len(rows):
                    recovered_rows, introductory_lines, table_start_y = _reconstruct_table_rows_from_positioned_lines(
                        table_text_lines.get(bbox, []), segment_y - 0.01
                    )
                    for intro_y, intro_x, intro_text in introductory_lines:
                        events.append(
                            (intro_y, intro_x, "text", (intro_text, 0.0, False))
                        )
                    segment_rows = recovered_rows or rows[row_start:]
                    events.append((table_start_y or segment_y, x, "table", (segment_rows, bbox)))
                    # A detector can collapse two different tables into one
                    # column across a section break. The confirmed multiline
                    # recovery already found the separate table's header.
                    if recovered and len(rows[0]) == 1 and recovered_rows and table_start_y is not None:
                        top = max(segment_y - 0.01, table_start_y - 10)
                        if top < bbox[3]:
                            recovered_visual_tables.append((
                                top, x, recovered_rows, (bbox[0], top, bbox[2], bbox[3]),
                            ))
                if not recovered:
                    events.append((y, x, "table", (rows, bbox)))
            events.sort(key=lambda item: (item[0], item[1], item[2]))
            if source_visuals is not None:
                from src.ingestion.source_visuals import collect_page_visuals

                if source_visual_directory is None:
                    raise ValueError("Source visual preservation requires an asset output directory.")
                page_visuals = collect_page_visuals(
                    page, events, [*table_events, *recovered_visual_tables],
                    current_section, source_visual_directory, visual_reviews,
                )
                source_visuals.extend(page_visuals)
                figure_captions = {asset.caption for asset in page_visuals if asset.kind in {"diagram", "flowchart", "photo"}}
                photo_boxes = [asset.bbox for asset in page_visuals if asset.kind == "photo"]
            else:
                figure_captions = set()
                photo_boxes = []
            page_had_text = False
            page_had_image = False

            for event_y, event_x, event_type, payload in events:
                if event_type == "table":
                    rows, _bbox = payload
                    _, _, markdown = _rows_to_markdown(rows)
                    blocks.append(
                        ParsedBlock(
                            block_type="table",
                            text=markdown,
                            table_rows=rows,
                            page=page_number,
                        )
                    )
                    continue

                if event_type == "text":
                    line_text, font_size, is_bold = payload
                    if (current_section != "FRONT_MATTER" and event_y >= page_height * 0.90
                            and _PAGE_COUNTER_RE.search(line_text)):
                        # A one-page document has no repeated margin line that would show its footer.
                        continue
                    if (event_y, event_x, line_text) in figure_lines:
                        if re.search(r"\b(?:shall|must|required|prohibited|never)\b", line_text, re.I):
                            warnings.append(ProcessingWarning(
                                code="REVIEWED_FIGURE_REQUIREMENT", severity="critical",
                                message=f"Verify operational text in the original figure: {line_text}",
                                source=SourceCitation(section=current_section, page=page_number),
                            ))
                        continue
                    if separate_reviewed_figure_text and re.match(r"^Figure\s+\d+[.:]\s", line_text, re.I):
                        near_photo = any(abs(event_x - x) <= 12 and 0 <= top - event_y <= 40
                                         for x, top, _, _ in photo_boxes)
                        if (near_photo or line_text in figure_captions) and not re.search(
                            r"\b(?:shall|must|required|prohibited|never)\b", line_text, re.I
                        ):
                            continue
                    inline_split = _split_inline_numbered_heading_body(line_text)
                    if inline_split is not None:
                        heading_text, body_text = inline_split
                        heading_parts = _detect_heading_parts(
                            heading_text,
                            explicit_heading=False,
                            fallback_index=heading_counter + 1,
                        )
                        if heading_parts is not None and _single_integer_heading_is_section(
                            heading_text, current_section
                        ):
                            heading_counter += 1
                            current_section = heading_parts[0]
                            blocks.append(
                                ParsedBlock(
                                    block_type="heading",
                                    text=heading_text,
                                    page=page_number,
                                    heading_level=2,
                                )
                            )
                            blocks.append(
                                ParsedBlock(
                                    block_type="text",
                                    text=body_text,
                                    page=page_number,
                                )
                            )
                            page_had_text = True
                            continue
                    heading_parts = _detect_heading_parts(
                        line_text,
                        explicit_heading=False,
                        fallback_index=heading_counter + 1,
                    )
                    if heading_parts is not None and not _single_integer_heading_is_section(
                        line_text, current_section
                    ):
                        heading_parts = None
                    style_heading = (
                        len(line_text) <= 140
                        and (font_size >= 14 or (is_bold and len(line_text) <= 100))
                        and not line_text.endswith((".", ";"))
                        and current_section != "FRONT_MATTER"
                        and not _is_wrapped_form_label(line_text)
                        and not (
                            _ANNEXURE_TITLE_RE.search(current_section)
                            and heading_parts is None
                        )
                    )
                    if heading_parts is not None or style_heading:
                        heading_counter += 1
                        if heading_parts is not None:
                            current_section = heading_parts[0]
                        else:
                            current_section = f"SEC-{heading_counter}"
                        blocks.append(
                            ParsedBlock(
                                block_type="heading",
                                text=line_text,
                                page=page_number,
                                heading_level=2,
                            )
                        )
                    elif (
                        current_section.casefold().startswith(
                            ("annexure ", "appendix ", "attachment ", "exhibit ", "form ")
                        )
                        and blocks
                        and blocks[-1].block_type == "heading"
                        and (
                            blocks[-1].text.rstrip().endswith("-")
                            or blocks[-1].text.count("(") > blocks[-1].text.count(")")
                        )
                        and line_text[:1].isupper()
                        and _detect_heading_parts(
                            blocks[-1].text,
                            explicit_heading=True,
                            fallback_index=heading_counter,
                        ) is not None
                    ):
                        joiner = "" if blocks[-1].text.rstrip().endswith("-") else " "
                        blocks[-1].text = f"{blocks[-1].text.rstrip()}{joiner}{line_text.strip()}"
                    else:
                        blocks.append(
                            ParsedBlock(block_type="text", text=line_text, page=page_number)
                        )
                    page_had_text = True
                    continue

                image_block, image_bytes = payload
                page_had_image = True
                image_digest = hashlib.sha256(image_bytes).hexdigest()
                asset_id = asset_ids_by_digest.get(image_digest)
                if asset_id is None:
                    asset_counter += 1
                    asset_id = f"VIS-{asset_counter:03d}"
                    asset_ids_by_digest[image_digest] = asset_id
                    raw_ext = str(image_block.get("ext") or "png").lower()
                    extension = raw_ext if re.fullmatch(r"[a-z0-9]{1,8}", raw_ext) else "png"
                    file_ref: str | None = None
                    if asset_dir is not None:
                        asset_dir.mkdir(parents=True, exist_ok=True)
                        image_path = asset_dir / f"{asset_id}.{extension}"
                        image_path.write_bytes(image_bytes)
                        file_ref = str(image_path.resolve())
                    visual_assets.append(
                        VisualAsset(
                            asset_id=asset_id,
                            asset_type="diagram",
                            caption=f"Embedded image from page {page_number}",
                            source=SourceCitation(section=current_section, page=page_number),
                            file_ref=file_ref,
                        )
                    )
                blocks.append(
                    ParsedBlock(
                        block_type="figure",
                        text=f"Embedded image {asset_id}",
                        page=page_number,
                        asset_id=asset_id,
                    )
                )

            if page_had_image and not page_had_text:
                warnings.append(
                    ProcessingWarning(
                        code="PDF_READER_IMAGE_ONLY_PAGE",
                        severity="warning",
                        message=(
                            f"Page {page_number} contains embedded images but no extractable text; "
                            "image OCR was not performed by the pdf_reader provider."
                        ),
                        source=SourceCitation(section=current_section, page=page_number),
                    )
                )
    finally:
        document.close()

    return blocks, visual_assets, warnings


def _split_long_markdown(text: str, max_chars: int) -> list[str]:
    """Split an oversized text block cleanly at line or character boundaries."""
    if len(text) <= max_chars:
        return [text]

    pieces: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in text.splitlines():
        line_len = len(line) + (1 if current_lines else 0)
        if current_lines and current_len + line_len > max_chars:
            pieces.append("\n".join(current_lines))
            current_lines = []
            current_len = 0

        if len(line) > max_chars:
            if current_lines:
                pieces.append("\n".join(current_lines))
                current_lines = []
                current_len = 0
            for start in range(0, len(line), max_chars):
                pieces.append(line[start : start + max_chars])
        else:
            current_lines.append(line)
            current_len += len(line) + (1 if len(current_lines) > 1 else 0)

    if current_lines:
        pieces.append("\n".join(current_lines))
    return pieces


def _finalize_section_chunks(
    section: _SectionAccumulator,
    max_chunk_chars: int,
    chunk_start_index: int,
) -> list[SectionChunk]:
    """Convert a section accumulator into one or more bounded SectionChunk objects."""
    if not section.items:
        return []

    expanded_items: list[_RenderedItem] = []
    for item in section.items:
        if len(item.markdown) > max_chunk_chars and item.table is None:
            for idx, piece in enumerate(_split_long_markdown(item.markdown, max_chunk_chars)):
                expanded_items.append(
                    _RenderedItem(
                        markdown=piece,
                        page=item.page,
                        table=None,
                        asset_id=item.asset_id if idx == 0 else None,
                    )
                )
        else:
            expanded_items.append(item)

    chunks: list[SectionChunk] = []
    bucket: list[_RenderedItem] = []
    bucket_chars = 0

    def _flush() -> None:
        if not bucket:
            return
        chunk_num = chunk_start_index + len(chunks)
        pages = [entry.page for entry in bucket]
        tables = [entry.table for entry in bucket if entry.table is not None]
        asset_ids = list(
            dict.fromkeys(entry.asset_id for entry in bucket if entry.asset_id is not None)
        )
        page_marked_parts: list[str] = []
        prior_page: int | None = None
        for entry in bucket:
            if entry.page != prior_page:
                page_marked_parts.append(f"[Page {entry.page}]")
                prior_page = entry.page
            page_marked_parts.append(entry.markdown)
        chunks.append(
            SectionChunk(
                chunk_id=f"CHK-{chunk_num:03d}",
                section_number=section.section_number,
                section_title=section.section_title,
                page_start=min(pages),
                page_end=max(pages),
                content_markdown="\n\n".join(page_marked_parts),
                tables=tables,
                visual_asset_ids=asset_ids,
                is_likely_annexure=section.is_likely_annexure,
            )
        )

    for entry in expanded_items:
        addition = len(entry.markdown) + (2 if bucket else 0)
        if bucket and bucket_chars + addition > max_chunk_chars:
            _flush()
            bucket = []
            bucket_chars = 0
        bucket.append(entry)
        bucket_chars += len(entry.markdown) + (2 if len(bucket) > 1 else 0)

    _flush()
    return chunks


def _build_front_matter_markdown(
    rendered_with_pages: list[tuple[int, str]],
    chunks: list[SectionChunk],
) -> str:
    """Build front matter markdown from opening pages (pages 1-3)."""
    early_items = [
        (page, re.sub(r"(?<!\n)\n(?!\n)", " ", md).strip())
        for page, md in rendered_with_pages
        if page <= 3 and md.strip()
    ]
    normalized_by_item = [
        re.sub(r"[^a-z0-9]+", " ", re.sub(r"^#+\s*", "", text, flags=re.M).casefold()).strip()
        for _page, text in early_items
    ]
    pages_by_text: dict[str, set[int]] = {}
    for (page, _text), normalized in zip(early_items, normalized_by_item):
        if normalized:
            pages_by_text.setdefault(normalized, set()).add(page)
    full_page_one_terms = [
        set(normalized.split())
        for (page, _text), normalized in zip(early_items, normalized_by_item)
        if page == 1 and len(normalized.split()) >= 4
    ]
    removed_running_text: set[str] = set()
    for normalized, seen_pages in pages_by_text.items():
        if len(seen_pages) < 2 or len(normalized.split()) < 2:
            continue
        terms = set(normalized.split())
        if any(terms < full_title_terms for full_title_terms in full_page_one_terms):
            removed_running_text.add(normalized)
    early_parts = [
        text
        for (page, text), normalized in zip(early_items, normalized_by_item)
        if normalized not in removed_running_text and not (page > 1 and len(pages_by_text.get(normalized, ())) > 1)
    ]
    if early_parts:
        # Cover titles are often emitted as adjacent one-line layout blocks. Flatten
        # those soft wraps for metadata extraction while retaining every source word.
        return " ".join(part for part in early_parts if part)
    if chunks:
        return chunks[0].content_markdown
    return ""


def chunk_parsed_blocks(
    blocks: list[ParsedBlock],
    quality_report: PDFQualityReport,
    visual_assets: list[VisualAsset],
    warnings: list[ProcessingWarning],
    max_chunk_chars: int = 12000,
) -> ParsedSOPDocument:
    """Group ParsedBlocks into bounded SectionChunks with exact page ranges."""
    if max_chunk_chars < 1:
        raise ValueError("max_chunk_chars must be >= 1.")

    sections: list[_SectionAccumulator] = [
        _SectionAccumulator(
            section_number="FRONT_MATTER",
            section_title="Front Matter & Document Control",
            is_likely_annexure=False,
        )
    ]
    rendered_with_pages: list[tuple[int, str]] = []
    heading_counter = 0
    table_counter = 0

    normalized_blocks: list[ParsedBlock] = []
    block_index = 0
    while block_index < len(blocks):
        block = blocks[block_index]
        parts = (
            _detect_heading_parts(
                block.text,
                explicit_heading=block.block_type == "heading",
                fallback_index=heading_counter + 1,
            )
            if block.block_type in ("heading", "text")
            else None
        )
        if (
            parts is not None
            and _ANNEXURE_TITLE_RE.search(f"{parts[0]} {parts[1]}")
            and (
                block.text.rstrip().endswith("-")
                or block.text.count("(") > block.text.count(")")
            )
            and block_index + 1 < len(blocks)
            and blocks[block_index + 1].block_type == "text"
            and blocks[block_index + 1].text[:1].isupper()
        ):
            continuation = blocks[block_index + 1]
            joiner = "" if block.text.rstrip().endswith("-") else " "
            block = block.model_copy(
                update={"text": f"{block.text.rstrip()}{joiner}{continuation.text.strip()}"}
            )
            block_index += 1
        normalized_blocks.append(block)
        block_index += 1

    for block in normalized_blocks:
        if block.block_type in ("heading", "text"):
            is_explicit = block.block_type == "heading"
            inline_split = _split_inline_numbered_heading_body(block.text)
            heading_text = inline_split[0] if inline_split is not None else block.text
            parts = _detect_heading_parts(
                heading_text,
                explicit_heading=is_explicit,
                fallback_index=heading_counter + 1,
            )
            if parts is not None and not _single_integer_heading_is_section(
                heading_text, sections[-1].section_number
            ):
                parts = None
            if (
                parts is not None
                and sections[-1].section_number == "FRONT_MATTER"
                and parts[0].upper().startswith("SEC-")
            ):
                parts = None
            if (
                parts is not None
                and sections[-1].is_likely_annexure
                and parts[0].upper().startswith("SEC-")
            ):
                parts = None
            if _is_wrapped_form_label(block.text) and sections[-1].is_likely_annexure:
                parts = None
                continuation = " ".join(block.text.split())
                existing_title = sections[-1].section_title.strip()
                if continuation.casefold() not in existing_title.casefold():
                    sections[-1].section_title = " ".join(
                        part for part in (existing_title, continuation) if part
                    )
            if parts is not None:
                heading_counter += 1
                sec_num, sec_title = parts
                is_annex = bool(
                    _ANNEXURE_TITLE_RE.search(sec_num) or _ANNEXURE_TITLE_RE.search(sec_title)
                )
                sections.append(
                    _SectionAccumulator(
                        section_number=sec_num,
                        section_title=sec_title,
                        is_likely_annexure=is_annex,
                    )
                )
                level = min(6, max(1, block.heading_level or 2))
                display_heading = heading_text.strip()
                if is_annex:
                    title_has_identifier = sec_title.casefold().startswith(sec_num.casefold())
                    if not title_has_identifier and sec_title.casefold() != sec_num.casefold():
                        display_heading = f"{sec_num}: {sec_title}"
                md = f"{'#' * level} {display_heading}"
                sections[-1].items.append(_RenderedItem(markdown=md, page=block.page))
                rendered_with_pages.append((block.page, md))
                if inline_split is not None:
                    body = inline_split[1]
                    sections[-1].items.append(_RenderedItem(markdown=body, page=block.page))
                    rendered_with_pages.append((block.page, body))
                continue

        if block.block_type == "table":
            table_counter += 1
            raw_rows = (
                block.table_rows
                if block.table_rows is not None
                else _parse_markdown_table_rows(block.text)
            )
            headers, body_rows, md = _rows_to_markdown(raw_rows)
            if not md and block.text.strip():
                md = block.text.strip()
            parsed_table = ParsedTable(
                table_id=f"TBL-{table_counter:03d}",
                page=block.page,
                headers=headers,
                rows=body_rows,
                markdown=md,
            )
            sections[-1].items.append(
                _RenderedItem(markdown=md, page=block.page, table=parsed_table)
            )
            if md:
                rendered_with_pages.append((block.page, md))
            continue

        if block.block_type == "figure":
            label = f"[Visual Asset: {block.asset_id}] " if block.asset_id else ""
            md = f"{label}{block.text.strip()}".strip()
            sections[-1].items.append(
                _RenderedItem(markdown=md, page=block.page, asset_id=block.asset_id)
            )
            if md:
                rendered_with_pages.append((block.page, md))
            continue

        cleaned = block.text.strip()
        if cleaned:
            sections[-1].items.append(_RenderedItem(markdown=cleaned, page=block.page))
            rendered_with_pages.append((block.page, cleaned))

    chunks: list[SectionChunk] = []
    for section in sections:
        section_chunks = _finalize_section_chunks(
            section=section,
            max_chunk_chars=max_chunk_chars,
            chunk_start_index=len(chunks) + 1,
        )
        chunks.extend(section_chunks)

    front_matter_markdown = _build_front_matter_markdown(rendered_with_pages, chunks)
    combined_warnings = [*quality_report.warnings, *warnings]

    return ParsedSOPDocument(
        quality_report=quality_report,
        front_matter_markdown=front_matter_markdown,
        chunks=chunks,
        visual_asset_manifest=visual_assets,
        warnings=combined_warnings,
    )


def parse_sop_pdf(
    pdf_path: Path,
    assets_output_dir: Path | None = None,
    max_chunk_chars: int = 12000,
) -> ParsedSOPDocument:
    """Run Stage 1 quality check, Docling layout parsing, and deterministic chunking."""
    quality_report = check_pdf_quality(pdf_path)
    blocks, visual_assets, warnings = extract_blocks_with_docling(
        pdf_path=pdf_path,
        assets_output_dir=assets_output_dir,
    )
    return chunk_parsed_blocks(
        blocks=blocks,
        quality_report=quality_report,
        visual_assets=visual_assets,
        warnings=warnings,
        max_chunk_chars=max_chunk_chars,
    )


_RUNNING_FOOTER_RE = re.compile(
    r"^(?:page\s+\d+\s+of\s+\d+|(?:controlled\s+)?sop-[a-z0-9_-]+.*?\[(?:approved|draft|pending_approval|superseded)\](?:\s+page\s+\d+\s+of\s+\d+)?)$",
    re.I,
)


_PAGE_COUNTER_RE = re.compile(r"\bpage\s+\d+\s+of\s+\d+$", re.I)


def _normalize_margin_line(text: str) -> str:
    stripped = re.sub(r"\bpage\s+\d+(?:\s+of\s+\d+)?\b", "", text, flags=re.I)
    return " ".join(stripped.casefold().split())


def parse_sop_pdf_with_pdf_reader(
    pdf_path: Path,
    assets_output_dir: Path | None = None,
    max_chunk_chars: int = 12000,
    *,
    source_visuals: list[SourceVisual] | None = None,
    source_visual_directory: Path | None = None,
    visual_reviews: tuple[VisualRegionReview, ...] = (),
    separate_reviewed_figure_text: bool = False,
) -> ParsedSOPDocument:
    """Parse an SOP with PyMuPDF, saving extracted image assets for downstream use."""
    quality_report = check_pdf_quality(pdf_path)
    resolved_assets_dir = assets_output_dir or (
        Path("samples/output/visual_assets") / quality_report.source_sha256
    )
    blocks, visual_assets, warnings = extract_blocks_with_pdf_reader(
        pdf_path=pdf_path,
        assets_output_dir=resolved_assets_dir,
        **({
            "source_visuals": source_visuals,
            "source_visual_directory": source_visual_directory,
            "visual_reviews": visual_reviews,
            "separate_reviewed_figure_text": separate_reviewed_figure_text,
        } if source_visuals is not None else {}),
    )
    return chunk_parsed_blocks(
        blocks=blocks,
        quality_report=quality_report,
        visual_assets=visual_assets,
        warnings=warnings,
        max_chunk_chars=max_chunk_chars,
    )
