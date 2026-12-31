"""Stage 2.5 Source Grounding Gate validating extracted JSON against ParsedSOPDocument."""

import re
from typing import Literal

from src.core.schemas import IntermediateJSONPackage, StrictContractModel
from src.first_stage.claim_evidence import ClaimEvidence, audit_source_claims, matches_split_clause
from src.first_stage.source_obligations import (
    QUANTITY_RE, continuous_page_texts, definition_entries, is_operational, normalized_text, numbered_source_steps,
    obligation_similarity, page_texts,
    quantities, quantity_key, section_citation_keys, section_key, source_obligations,
)
from src.ingestion.parser import ParsedSOPDocument, SectionChunk

_SYNTHETIC_SEC_RE = re.compile(r"^\s*SEC-\d+\b", flags=re.IGNORECASE)
_PAGE_MARKER_RE = re.compile(r"\bPage\s+\d+(?:\s+of\s+\d+)?\b", flags=re.IGNORECASE)
_REG_CITATION_RE = re.compile(
    r"\b(?:\d+\s+(?:CFR|U\.?\s*S\.?\s*C\.?)|(?:CFR|U\.?\s*S\.?\s*C\.?)\s+\d+|ICH\s+[A-Z]\d+[A-Za-z0-9.\-]*)\b[^\n,;]*",
    flags=re.IGNORECASE,
)
_HEADING_PREFIX_RE = re.compile(
    r"^#+\s*(?:(?:Section|Clause)\s+)?(?:[A-Z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)*[.)]?)\s+",
    flags=re.IGNORECASE | re.MULTILINE,
)

_UNIT_ALT = (
    r"°\s*[CF]|deg\s*[CF]|mbar|kPa|bar|Pa|N[·\-]m|Nm|"
    r"mm|cm|mg|µg|ug|kg|mL|minutes?|mins?|months?|hours?|hrs?|days?|weeks?|years?|seconds?|secs?|"
    r"v/v|w/v|w/w|rpm|Hz|%|m|g|L"
)
_QUANT_OPERATOR_TOKEN_RE = re.compile(
    rf"(?:±|\+/-|≤|≥|<=|>=|<|>)\s*\d+(?:[.,]\d+)?(?:\s*(?:{_UNIT_ALT})(?![A-Za-z]))?"
)
_QUANT_UNIT_TOKEN_RE = re.compile(
    rf"(?<![\d.])\d+(?:[.,]\d+)?\s*(?:{_UNIT_ALT})(?![A-Za-z])"
)
_CLASS_TOKEN_RE = re.compile(r"\bClass\s+\d+\b", flags=re.IGNORECASE)
_BINDING_KEYWORD_RE = re.compile(
    r"\b(?:shall|must|required|mandatory|prohibited|never|exempt|exception|verify|record|retain|archive|escalate|deviation|capa)\b",
    flags=re.IGNORECASE,
)
_METHODS_RE = re.compile(r"\b(?:must|shall)\b[^.!?]{0,90}?\busing\s+([^.!?]+)", re.I)
_PROHIBITION_RE = re.compile(r"\b(?:must not|shall not|never|prohibited|do not)\b", re.I)


class SourceGroundingError(ValueError):
    """Raised in strict mode when Stage 2 output fails Source Grounding validation."""


class GroundingIssue(StrictContractModel):
    """Single source-grounding error or warning detected against ParsedSOPDocument."""

    code: Literal[
        "UNGROUNDED_CITATION",
        "SYNTHETIC_SECTION_ID",
        "OUT_OF_RANGE_PAGE",
        "MISSING_NUMERIC_TOKEN",
        "UNCOVERED_BINDING_CHUNK",
        "UNINDEXED_ANNEXURE",
        "ANNEXURE_FROM_REFERENCES",
        "UNGROUNDED_ANNEXURE",
        "MANDATORY_SOURCE_CLAUSE_MISSING",
        "SOURCE_CLAUSE_REVIEW",
        "MANDATORY_TABLE_VALUE_MISSING",
        "CONFLICTING_SOURCE_VALUE",
        "SOURCE_PAGE_TEXT_UNREADABLE",
        "SOURCE_DEFINITION_MISSING",
        "MISPLACED_STEP_CONDITION",
        "UNSUPPORTED_OPERATIONAL_CLAIM",
        "OPERATIONAL_CLAIM_REVIEW",
        "SOURCE_STEP_ORDER",
    ]
    severity: Literal["error", "warning"]
    message: str
    source_ref: str | None = None
    item_id: str | None = None


class SourceGroundingReport(StrictContractModel):
    """Summary report emitted by the deterministic Stage 2.5 Source Grounding Gate."""

    sop_id: str
    passed: bool
    status: Literal["PASS", "REVIEW REQUIRED", "FAIL"] = "PASS"
    strict_mode: bool
    total_source_chunks: int
    extracted_requirements_count: int
    extracted_annexures_count: int
    missing_numeric_tokens: list[str]
    uncovered_binding_sections: list[str]
    unindexed_annexure_sections: list[str]
    issues: list[GroundingIssue]
    claim_evidence: list[ClaimEvidence] = []


def _norm_text(value: str) -> str:
    """Collapse whitespace runs and casefold text for comparison."""
    return re.sub(r"\s+", " ", value).strip().casefold()


def _compact_text(value: str) -> str:
    """Remove all whitespace and casefold text for unit/operator tolerant matching."""
    return re.sub(r"\s+", "", value).casefold()


def _is_page_range_valid(page: int, page_end: int | None, total_pages: int) -> bool:
    """Return True when page and optional page_end lie within [1, total_pages]."""
    if page < 1 or page > total_pages:
        return False
    if page_end is not None and (page_end < page or page_end > total_pages):
        return False
    return True


_NON_OPERATIONAL_SECTION_RE = re.compile(
    r"^(?:table\s+of\s+contents|contents|revision\s+history|document\s+control|"
    r"references?|bibliography|related\s+documents|supporting\s+documents|"
    r"definitions?|abbreviations?|glossary)\b",
    flags=re.IGNORECASE,
)
_EXTERNAL_BIBLIOGRAPHY_RE = re.compile(
    r"\b(?:\d+\s*CFR|CFR\s+\d+|WHO\b|ICH\s+[A-Z]\d|ISO\s*\d+|SOP[-\s][A-Z0-9])",
    flags=re.IGNORECASE,
)


def _clean_section_title(value: str) -> str:
    cleaned = _HEADING_PREFIX_RE.sub("", value).strip()
    return re.sub(r"^\d+(?:\.\d+)*[.)]?\s*", "", cleaned)


def _is_non_operational_chunk(chunk: SectionChunk) -> bool:
    return bool(_NON_OPERATIONAL_SECTION_RE.match(_clean_section_title(chunk.section_title)))


def _is_reference_section(section: str) -> bool:
    cleaned = _clean_section_title(section)
    return bool(
        re.match(
            r"^(?:references?|bibliography|related\s+documents|supporting\s+documents)\b",
            cleaned,
            flags=re.IGNORECASE,
        )
    )


def _annexure_text_is_grounded(annexure_id: str, title: str, parsed_text: str) -> bool:
    source = _compact_text(parsed_text)
    identifier = _compact_text(annexure_id)
    if identifier and identifier in source:
        return True
    words = [
        word for word in re.findall(r"[a-z0-9]+", title.casefold())
        if len(word) > 1 and word not in {"blank", "form", "template", "checklist", "log", "annexure"}
    ]
    title_pattern = r"[^a-z0-9]+".join(re.escape(word) for word in words)
    return bool(len(words) >= 2 and re.search(title_pattern, parsed_text, re.I))


def _extract_quantitative_tokens(text: str) -> list[str]:
    """Extract ordered unique quantitative tokens with units/operators from source text."""
    scrubbed = _PAGE_MARKER_RE.sub(" ", text)
    scrubbed = _REG_CITATION_RE.sub(" ", scrubbed)
    scrubbed = _HEADING_PREFIX_RE.sub("", scrubbed)

    spans: list[tuple[int, int, str]] = []
    for pattern in (QUANTITY_RE, _QUANT_OPERATOR_TOKEN_RE, _CLASS_TOKEN_RE, _QUANT_UNIT_TOKEN_RE):
        for match in pattern.finditer(scrubbed):
            start, end = match.span()
            if any(not (end <= s or start >= e) for s, e, _ in spans):
                continue
            token = re.sub(r"\s+", " ", match.group(0)).strip()
            if token:
                spans.append((start, end, token))

    spans.sort(key=lambda item: item[0])
    return list(dict.fromkeys(tok for _, _, tok in spans))


def _is_grounded_annexure_table_req(req, annexure_chunks: list[SectionChunk]) -> bool:
    """Return True only when a promoted table requirement matches an exact annexure table row on its cited page."""
    if req.presentation != "table":
        return False
    sec_norm = _norm_text(req.source.section)
    stmt_norm = _norm_text(req.statement)
    for chunk in annexure_chunks:
        if sec_norm not in section_citation_keys(chunk):
            continue
        for table in chunk.tables:
            if table.page != req.source.page:
                continue
            for row in table.rows:
                row_text = "; ".join(
                    f"{(table.headers[idx].strip() if idx < len(table.headers) else '') or f'Column {idx + 1}'}: {val.strip()}"
                    for idx, val in enumerate(row)
                    if val.strip()
                )
                if row_text and _norm_text(row_text) == stmt_norm:
                    return True
    return False


def validate_source_grounding(
    parsed_doc: ParsedSOPDocument,
    package: IntermediateJSONPackage,
    strict: bool = False,
    *,
    raise_on_strict: bool = True,
    verify_claims: bool = False,
    verify_sequence: bool = False,
) -> SourceGroundingReport:
    """Validate IntermediateJSONPackage against ParsedSOPDocument before Stage 3 compilation."""
    issues = [
        GroundingIssue(
            code="SOURCE_PAGE_TEXT_UNREADABLE", severity="warning",
            message=warning.message,
            source_ref=f"p. {warning.source.page}" if warning.source else None,
        )
        for warning in parsed_doc.warnings
        if warning.code == "PDF_READER_IMAGE_ONLY_PAGE"
    ]
    issues.extend(GroundingIssue(
        code=warning.code, severity="warning", message=warning.message,
        source_ref=f"{warning.source.section} (p. {warning.source.page})" if warning.source else None,
    ) for warning in package.warnings if warning.code in {"SOURCE_INVENTORY_PAGE_UNPROVED", "REVIEWED_FIGURE_REQUIREMENT"})
    total_pages = parsed_doc.quality_report.total_pages
    non_annexure_chunks = [c for c in parsed_doc.chunks if not c.is_likely_annexure]
    annexure_chunks = [c for c in parsed_doc.chunks if c.is_likely_annexure]

    chunk_keys_by_index: list[set[str]] = [section_citation_keys(c) for c in non_annexure_chunks]
    all_valid_section_keys: set[str] = set()
    for keys in chunk_keys_by_index:
        all_valid_section_keys.update(keys)

    all_reqs = [req for mod in package.modules for req in mod.requirements]
    parsed_source_text = "\n".join(
        "\n".join([chunk.content_markdown, *(table.markdown for table in chunk.tables)])
        for chunk in parsed_doc.chunks
    )

    # 1. Citation & Page Integrity Check (error)
    for req in all_reqs:
        sec_raw = req.source.section.strip()
        sec_norm = _norm_text(sec_raw)
        if _SYNTHETIC_SEC_RE.match(sec_raw):
            issues.append(
                GroundingIssue(
                    code="SYNTHETIC_SECTION_ID",
                    severity="error",
                    message=(
                        f"Requirement '{req.req_id}' cites synthetic parser section ID '{sec_raw}'."
                    ),
                    source_ref=sec_raw,
                    item_id=req.req_id,
                )
            )
        elif sec_norm not in all_valid_section_keys and not _is_grounded_annexure_table_req(req, annexure_chunks):
            issues.append(
                GroundingIssue(
                    code="UNGROUNDED_CITATION",
                    severity="error",
                    message=(
                        f"Requirement '{req.req_id}' cites section '{sec_raw}' "
                        "which does not match any non-annexure source chunk."
                    ),
                    source_ref=sec_raw,
                    item_id=req.req_id,
                )
            )

        if not _is_page_range_valid(req.source.page, req.source.page_end, total_pages):
            issues.append(
                GroundingIssue(
                    code="OUT_OF_RANGE_PAGE",
                    severity="error",
                    message=(
                        f"Requirement '{req.req_id}' has invalid page range "
                        f"({req.source.page}, {req.source.page_end}) for {total_pages}-page document."
                    ),
                    source_ref=sec_raw,
                    item_id=req.req_id,
                )
            )

    for ann in package.annexures:
        sec_raw = ann.source.section.strip()
        bibliography_text = " ".join((ann.annexure_id, ann.title, ann.purpose))
        if _is_reference_section(sec_raw) or (
            ann.annexure_type == "reference_table"
            and _EXTERNAL_BIBLIOGRAPHY_RE.search(bibliography_text)
        ):
            issues.append(
                GroundingIssue(
                    code="ANNEXURE_FROM_REFERENCES",
                    severity="error",
                    message=f"Annexure '{ann.annexure_id}' cites a References or bibliography section.",
                    source_ref=sec_raw,
                    item_id=ann.annexure_id,
                )
            )
        if not _annexure_text_is_grounded(ann.annexure_id, ann.title, parsed_source_text):
            issues.append(
                GroundingIssue(
                    code="UNGROUNDED_ANNEXURE",
                    severity="error",
                    message=(
                        f"Annexure '{ann.annexure_id}' has neither an identifier nor title "
                        "grounded in parsed source text."
                    ),
                    source_ref=sec_raw,
                    item_id=ann.annexure_id,
                )
            )
        if _is_reference_section(sec_raw):
            issues.append(
                GroundingIssue(
                    code="ANNEXURE_FROM_REFERENCES",
                    severity="error",
                    message=f"Annexure '{ann.annexure_id}' cites a References or bibliography section.",
                    source_ref=sec_raw,
                    item_id=ann.annexure_id,
                )
            )
        if not _annexure_text_is_grounded(ann.annexure_id, ann.title, parsed_source_text):
            issues.append(
                GroundingIssue(
                    code="UNGROUNDED_ANNEXURE",
                    severity="error",
                    message=(
                        f"Annexure '{ann.annexure_id}' has neither an identifier nor title "
                        "grounded in parsed source text."
                    ),
                    source_ref=sec_raw,
                    item_id=ann.annexure_id,
                )
            )
        if _SYNTHETIC_SEC_RE.match(sec_raw):
            issues.append(
                GroundingIssue(
                    code="SYNTHETIC_SECTION_ID",
                    severity="error",
                    message=(
                        f"Annexure '{ann.annexure_id}' cites synthetic parser section ID '{sec_raw}'."
                    ),
                    source_ref=sec_raw,
                    item_id=ann.annexure_id,
                )
            )
        if not _is_page_range_valid(ann.source.page, ann.source.page_end, total_pages):
            issues.append(
                GroundingIssue(
                    code="OUT_OF_RANGE_PAGE",
                    severity="error",
                    message=(
                        f"Annexure '{ann.annexure_id}' has invalid page range "
                        f"({ann.source.page}, {ann.source.page_end}) for {total_pages}-page document."
                    ),
                    source_ref=sec_raw,
                    item_id=ann.annexure_id,
                )
            )

    # A matching number on another page or rule is not evidence of local coverage.
    eligible = [req for req in all_reqs if req.eligibility.include_in_ppt]

    def local_requirements(chunk: SectionChunk, page: int):
        keys = section_citation_keys(chunk)
        return [
            req for req in eligible
            if (_norm_text(req.source.section) in keys
                or section_key(req.source.section) == section_key(chunk.section_number))
            and req.source.page <= page <= (req.source.page_end or req.source.page)
        ]

    def numeric_tokens(req) -> set[str]:
        return {
            quantity_key(token)
            for field in [req.statement, *req.verbatim_limits, *req.exceptions]
            for token in _extract_quantitative_tokens(field)
        }

    missing_numeric_tokens: list[str] = []
    seen_missing_norm: set[tuple[str, int, str]] = set()
    for chunk in non_annexure_chunks:
        for page, term, definition in definition_entries(chunk):
            if not any(normalized_text(term) in normalized_text(f"{req.group_label} {req.statement}")
                       and normalized_text(definition) in normalized_text(req.statement)
                       for req in local_requirements(chunk, page)):
                issues.append(GroundingIssue(
                    code="SOURCE_DEFINITION_MISSING", severity="warning",
                    message=f"Definition-table entry '{term}' needs a cited, complete definition.",
                    source_ref=f"{chunk.section_number} (p. {page})",
                ))
        if not is_operational(chunk):
            continue
        evidence = [*page_texts(chunk), *((tbl.page, tbl.markdown) for tbl in chunk.tables)]
        for page, text in evidence:
            steps = [(label, normalized_text(body)) for label, body in numbered_source_steps(text)]
            for req in local_requirements(chunk, page) if steps else ():
                statement = normalized_text(req.statement)
                own_steps = [body for _, body in steps if body in statement]
                if len(own_steps) != 1:
                    continue
                for exception in req.exceptions:
                    condition = normalized_text(exception).rstrip(".")
                    if len(condition) < 20 or condition in own_steps[0]:
                        continue
                    owner = next((label for label, body in steps if condition in body), None)
                    if owner is not None:
                        issues.append(GroundingIssue(
                            code="MISPLACED_STEP_CONDITION", severity="error",
                            message=f"Condition on {req.req_id} belongs to source step '{owner}'.",
                            source_ref=f"{chunk.section_number} (p. {page})",
                            item_id=req.req_id,
                        ))
            local = set().union(*(numeric_tokens(req) for req in local_requirements(chunk, page)))
            for token in _extract_quantitative_tokens(text):
                key = (chunk.section_number, page, quantity_key(token))
                if key[-1] in local or key in seen_missing_norm:
                    continue
                seen_missing_norm.add(key)
                missing_numeric_tokens.append(token)
                issues.append(
                    GroundingIssue(
                        code="MISSING_NUMERIC_TOKEN",
                        severity="warning",
                        message=(
                            f"Quantitative source expression '{token}' lacks a matching eligible "
                            f"requirement citing section '{chunk.section_number}', page {page}."
                        ),
                        source_ref=f"{chunk.section_number} (p. {page})",
                    )
                )

        for table in chunk.tables:
            for row in table.rows:
                if len(row) < 2 or not row[0].strip():
                    continue
                anchor = normalized_text(row[0])
                values = quantities(" ".join(row))
                if not values:
                    continue
                if any(anchor in normalized_text(req.statement) and values <= quantities(req.statement)
                       for req in local_requirements(chunk, table.page)):
                    continue
                issues.append(GroundingIssue(
                    code="MANDATORY_TABLE_VALUE_MISSING", severity="error",
                    message=f"Quantitative values for operational table row '{row[0]}' are missing or altered.",
                    source_ref=f"{chunk.section_number} (p. {table.page})",
                ))

        for obligation in source_obligations(chunk):
            local = local_requirements(chunk, obligation.page)
            source_text = normalized_text(obligation.text)
            source_quantities = quantities(obligation.text)
            exact, alternatives = [], []
            for req in local:
                supported = source_text in normalized_text(req.statement) or source_text == normalized_text(
                    f"{req.group_label}: {req.statement}"
                ) or matches_split_clause(
                    req.statement, req.exceptions, obligation.text,
                )
                (exact if supported else alternatives).append(req)
            if exact:
                for req in alternatives:
                    if (obligation_similarity(obligation.text, req.statement) >= 0.86
                            and quantities(req.statement) - source_quantities
                            and source_quantities - quantities(req.statement)):
                        issues.append(GroundingIssue(
                            code="CONFLICTING_SOURCE_VALUE", severity="error",
                            message=f"Requirement '{req.req_id}' changes a value in source clause '{obligation.label}': "
                                    f"{obligation.text}",
                            source_ref=f"{obligation.section} (p. {obligation.page})",
                            item_id=req.req_id,
                        ))
                continue
            close = max(local, key=lambda req: obligation_similarity(obligation.text, req.statement),
                        default=None)
            score = obligation_similarity(obligation.text, close.statement) if close else 0
            qualifier = re.search(r"\bper\s+(?:single\s+)?[a-z-]+", obligation.text, re.I)
            uses_original_qualifier = not qualifier or (
                close is not None and normalized_text(qualifier.group()) in normalized_text(close.statement)
            )
            methods = _METHODS_RE.search(obligation.text)
            missing_method = False
            if methods and close:
                options = [
                    normalized_text(part) for part in re.split(r",|\bor\b", methods[1], flags=re.I)
                    if part.strip()
                ]
                present = sum(option in normalized_text(close.statement) for option in options)
                missing_method = 0 < present < len(options)
            changed_prohibition = bool(
                close and score >= 0.78 and (
                    bool(_PROHIBITION_RE.search(obligation.text)) != bool(_PROHIBITION_RE.search(close.statement))
                )
            )
            incomplete = not close or score < 0.58 or (
                not source_quantities <= quantities(close.statement) or not uses_original_qualifier
                or missing_method or changed_prohibition
            )
            issues.append(GroundingIssue(
                code="MANDATORY_SOURCE_CLAUSE_MISSING" if incomplete else "SOURCE_CLAUSE_REVIEW",
                severity="error" if incomplete else "warning",
                message=f"Verify source clause '{obligation.label}': {obligation.text}",
                source_ref=f"{obligation.section} (p. {obligation.page})",
                item_id=close.req_id if close and score >= 0.58 else None,
            ))

    # 3. Binding-Section Coverage Check (warning)
    uncovered_binding_sections: list[str] = []
    for chunk in non_annexure_chunks:
        sec_upper = chunk.section_number.strip().upper()
        if sec_upper in {"FRONT_MATTER", "SEC-1"}:
            continue
        if _is_non_operational_chunk(chunk):
            continue
        chunk_text = "\n".join([chunk.content_markdown, *(tbl.markdown for tbl in chunk.tables)])
        has_binding_signal = len(chunk.tables) > 0 or bool(_BINDING_KEYWORD_RE.search(chunk_text))
        if not has_binding_signal:
            continue

        covered = any(local_requirements(chunk, page) for page in range(chunk.page_start, chunk.page_end + 1))

        if not covered:
            label = f"{chunk.section_number} ({chunk.section_title})"
            uncovered_binding_sections.append(label)
            issues.append(
                GroundingIssue(
                    code="UNCOVERED_BINDING_CHUNK",
                    severity="warning",
                    message=(
                        f"Binding source chunk '{label}' (p. {chunk.page_start}-{chunk.page_end}) "
                        "has zero extracted requirements."
                    ),
                    source_ref=label,
                )
            )

    # 4. Annexure Parity Check (error)
    unindexed_annexure_sections: list[str] = []
    for chunk in annexure_chunks:
        raw_num = chunk.section_number.strip()
        chunk_num = "" if _SYNTHETIC_SEC_RE.match(raw_num) else _norm_text(raw_num)
        chunk_title = _norm_text(chunk.section_title)

        found = False
        for ann in package.annexures:
            ann_sec = _norm_text(ann.source.section)
            if not ann_sec:
                continue
            if chunk_num and (ann_sec == chunk_num or chunk_num in ann_sec or ann_sec in chunk_num):
                found = True
                break
            if chunk_title and (
                ann_sec == chunk_title or chunk_title in ann_sec or ann_sec in chunk_title
            ):
                found = True
                break

        if not found:
            label = f"{chunk.section_number} ({chunk.section_title})"
            unindexed_annexure_sections.append(label)
            issues.append(
                GroundingIssue(
                    code="UNINDEXED_ANNEXURE",
                    severity="error",
                    message=(
                        f"Annexure chunk '{label}' (p. {chunk.page_start}-{chunk.page_end}) "
                        "is missing from package.annexures."
                    ),
                    source_ref=label,
                )
            )

    claim_evidence = audit_source_claims(parsed_doc, package) if verify_claims else []
    for claim in claim_evidence:
        if claim.status != "verified":
            contradicted = claim.status == "contradicted"
            issues.append(GroundingIssue(
                code="UNSUPPORTED_OPERATIONAL_CLAIM" if contradicted else "OPERATIONAL_CLAIM_REVIEW",
                severity="error" if contradicted else "warning",
                message=f"Check source evidence for {claim.requirement_id} ({claim.reason}).",
                source_ref=f"{claim.source.section} (p. {claim.source.page})",
                item_id=claim.requirement_id,
            ))
    if verify_sequence:
        positions = {req.req_id: index for index, req in enumerate(eligible)}
        for chunk in non_annexure_chunks:
            last_position = -1
            for page, end, text in continuous_page_texts(chunk):
                for label, body in numbered_source_steps(text):
                    if not body:
                        continue
                    candidates = [
                        req for req in local_requirements(chunk, page)
                        if normalized_text(body) in normalized_text(req.statement)
                        and (req.source.page_end or req.source.page) <= end
                    ]
                    if not candidates:
                        issues.append(GroundingIssue(
                            code="MANDATORY_SOURCE_CLAUSE_MISSING", severity="error",
                            message=f"The numbered source step '{label}' is missing or incomplete.",
                            source_ref=f"{chunk.section_number} (p. {page})",
                        ))
                        continue
                    position = min(positions[req.req_id] for req in candidates)
                    if position <= last_position:
                        issues.append(GroundingIssue(
                            code="SOURCE_STEP_ORDER", severity="error",
                            message=f"The extracted source step '{label}' is out of order.",
                            source_ref=f"{chunk.section_number} (p. {page})",
                        ))
                    last_position = position
    has_errors = any(issue.severity == "error" for issue in issues)
    status = "FAIL" if has_errors else "REVIEW REQUIRED" if issues else "PASS"
    passed = status == "PASS"

    report = SourceGroundingReport(
        sop_id=package.document_metadata.sop_id,
        passed=passed,
        status=status,
        strict_mode=strict,
        total_source_chunks=len(parsed_doc.chunks),
        extracted_requirements_count=len(all_reqs),
        extracted_annexures_count=len(package.annexures),
        missing_numeric_tokens=missing_numeric_tokens,
        uncovered_binding_sections=uncovered_binding_sections,
        unindexed_annexure_sections=unindexed_annexure_sections,
        issues=issues,
        claim_evidence=claim_evidence,
    )

    if strict and not passed and raise_on_strict:
        summary = "; ".join(f"[{issue.code}] {issue.message}" for issue in issues)
        raise SourceGroundingError(f"Source grounding gate failed in strict mode: {summary}")

    return report
