"""Build an auditable training inventory directly from the parsed source."""

from datetime import date, datetime, timezone
import re

from src.core.config import Settings
from src.core.schemas import (
    AnnexureItem, DocumentMetadata, ExtractionProvenance, IntermediateJSONPackage,
    ModuleID, ProcessingWarning, RequirementEligibility, RequirementItem, SourceCitation, SubcategoryCode,
)
from src.first_stage.classifier import classify_sop, load_category_template
from src.first_stage.mapper import (
    HeaderExtractionResponse, _build_review_status, _build_table_row_requirements,
    _infer_chunk_default_module, _is_non_operational_reference_chunk,
)
from src.first_stage.source_obligations import QUANTITY_RE, continuous_page_texts, definition_entries, page_texts, section_key
from src.ingestion.parser import ParsedSOPDocument, SectionChunk


class SourceInventoryError(ValueError):
    """Source metadata or structure is insufficient for production extraction."""


_FIELDS = r"SOP ID|Title|Version|Revision|Effective Date|Approval Status|Department|Approval Date|Approved By"
_FIELD = re.compile(rf"^({_FIELDS})\s*:\s*(.+)$", re.I)
_STOP_TITLE = re.compile(rf"^(?:{_FIELDS})\b|^Controlled\s|^SYNTHETIC\s|^\|", re.I)
_SOP_TITLE = re.compile(r"^([A-Z][A-Z0-9_-]+)\s*:\s*(.+)$")
_ROLE = re.compile(r"\b(?:responsibilit\w*|roles?)\b", re.I)
_DEFINITION = re.compile(r"\b(?:definitions?|glossary|abbreviations?|terminology)\b", re.I)
_SCOPE = re.compile(r"\b(?:purpose|scope|applicability|objectives?|introduction|background)\b", re.I)
_SAFETY = re.compile(r"\b(?:safety|ppe|loto|permits?|hygiene|containment|ergonomic|hazards?|precautions?)\b", re.I)
_EQUIPMENT_SECTION = re.compile(
    r"\b(?:equipment|tools?|materials?|consumables?|garments?|items?|zones?|containers?|instruments?|apparatus|spares?)\b",
    re.I,
)
_PARAMETERS_SECTION = re.compile(
    r"\b(?:parameters?|limits?|criteria|tolerances?|frequenc\w*|windows?|schedules?|specifications?\s+and\s+limits?)\b",
    re.I,
)
_COVER_CATEGORY_RE = re.compile(r"\bCategory\s*:\s*([^|\n\r]+)", re.I)
_CONTROL = re.compile(r"\b(?:deviations?|escalat\w*|breakdowns?|excursions?)\b", re.I)
_RECORDS = re.compile(r"\b(?:documentation|records?|archival|retention|logs?)\b", re.I)
_READINESS = re.compile(r"^(?:pre[-\s]|readiness|preparation\b)", re.I)
_PROCEDURE = re.compile(r"\b(?:procedures?|sequences?|execution)\b", re.I)
_NUMBERED = re.compile(r"(?<!\S)(\d{1,3}(?:\.\d{1,3})*[.)])\s+(?=[A-Z])")
_LABEL = re.compile(r"^([^:!?]{2,85}):\s+")
_NEXT_LABEL = re.compile(r"(?<!\b[A-Za-z]\.)(?<!\bvs\.)(?<=[.!?])\s+(?=[A-Z][^:!?]{1,84}:\s)")
_FORM = re.compile(r"\bFORM[-_][A-Z0-9_-]+\b", re.I)


def _header(parsed: ParsedSOPDocument) -> HeaderExtractionResponse:
    chunks = [chunk for chunk in parsed.chunks if chunk.section_number == "FRONT_MATTER"]
    if not chunks:
        raise SourceInventoryError("The uploaded PDF does not have readable document-control metadata.")
    fields: dict[str, set[str]] = {}

    def record(key: str, value: str) -> None:
        fields.setdefault(key.casefold().strip(), set()).add(" ".join(value.split()))

    titles = []
    for chunk in chunks:
        for table in chunk.tables:
            for row in (table.headers, *table.rows):
                for key, value in zip(row[::2], row[1::2]):
                    if re.fullmatch(_FIELDS, key.strip(), re.I) and value.strip():
                        record(key, value)
        lines = [line.strip() for line in chunk.content_markdown.splitlines() if line.strip()]
        for index, line in enumerate(lines):
            if match := _FIELD.match(line):
                record(*match.groups())
            elif (
                re.fullmatch(_FIELDS, line, re.I)
                and index + 1 < len(lines)
                and not re.fullmatch(_FIELDS, lines[index + 1], re.I)
                and not _FIELD.match(lines[index + 1])
                and not lines[index + 1].startswith(("#", "|", "["))
            ):
                record(line, lines[index + 1])
            elif match := _SOP_TITLE.match(line):
                follow = []
                for following in lines[index + 1:]:
                    if _STOP_TITLE.search(following) or following.startswith(("#", "[")) or re.match(
                        r"^[A-Za-z][^:]{1,45}:\s", following
                    ):
                        break
                    follow.append(following)
                    if len(follow) >= 3:
                        break
                titles.append((match[1], " ".join([match[2], *follow])))
    if any(len(values) != 1 for values in fields.values()):
        raise SourceInventoryError("The source has conflicting document-control values.")
    values = {key: next(iter(entries)) for key, entries in fields.items()}
    if titles:
        identifier, title = titles[0]
        if values.get("sop id", identifier) != identifier:
            raise SourceInventoryError("The title and document-control table disagree on the SOP ID.")
        values.setdefault("sop id", identifier)
        values.setdefault("title", title)
    if not values.get("title"):
        # Fallback for cover pages whose document title appears as plain heading lines
        # above Category / Document control rather than prefixed with 'SOP-ID:'.
        title_lines: list[str] = []
        for chunk in chunks:
            for raw_ln in chunk.content_markdown.splitlines():
                ln = raw_ln.strip()
                if not ln or ln.startswith(("#", "|", "[")):
                    continue
                if re.search(r"\b(?:SYNTHETIC\s+GXP|STANDARD\s+OPERATING\s+PROCEDURE|PRIVATE\s+LIMITED|PVT\.?\s+LTD\.?)\b", ln, re.I):
                    title_lines.clear()
                    continue
                if re.match(r"^(?:Category|Controlled|Document\s+control|SOP\s+ID)\b", ln, re.I):
                    break
                title_lines.append(ln)
            if title_lines:
                break
        if title_lines:
            values["title"] = " ".join(title_lines)
    version = values.get("version") or values.get("revision")
    if not all((values.get("sop id"), values.get("title"), version, values.get("department"))):
        raise SourceInventoryError("Could not verify the SOP ID, title, revision, and department on the source cover.")
    status = values.get("approval status", "UNKNOWN").upper().replace(" ", "_")
    if status not in {"APPROVED", "DRAFT", "PENDING_APPROVAL", "SUPERSEDED"}:
        status = "UNKNOWN"
    try:
        dates = {
            key: date.fromisoformat(values[key]).isoformat() if values.get(key) else None
            for key in ("approval date", "effective date")
        }
    except ValueError as exc:
        raise SourceInventoryError("The source document-control dates could not be verified.") from exc
    return HeaderExtractionResponse(
        sop_id=values["sop id"], title=values["title"], version=version, department=values["department"],
        approval_status=status, approval_date=dates["approval date"], effective_date=dates["effective date"],
        approved_by=[name.strip() for name in values.get("approved by", "").split(";") if name.strip()],
        blocking_reasons=[],
    )


def _extract_source_category(parsed: ParsedSOPDocument) -> str | None:
    """Extract an explicit 'Category: ...' banner from front matter, joining wrapped parentheses."""
    for chunk in parsed.chunks:
        if chunk.section_number != "FRONT_MATTER":
            continue
        lines = chunk.content_markdown.splitlines()
        for idx, line in enumerate(lines):
            match = _COVER_CATEGORY_RE.search(line)
            if not match:
                continue
            cat = match.group(1).strip()
            # Join continuation non-empty line when an opening parenthesis wraps across PDF lines.
            if cat.count("(") > cat.count(")"):
                for nxt_raw in lines[idx + 1:]:
                    nxt = nxt_raw.strip()
                    if not nxt:
                        continue
                    if not nxt.startswith(("#", "|", "[")) and not _FIELD.match(nxt):
                        cat = f"{cat} {nxt}"
                    break
            cat = " ".join(cat.split()).strip(" |—–-")
            if cat and len(cat) <= 140:
                return cat
    return None


def _section_owner(chunk: SectionChunk, sections: dict[str, str], modules) -> ModuleID:
    title = chunk.section_title
    number = section_key(chunk.section_number)
    parent = sections.get(number.split(".", 1)[0] + ".0", "")
    is_sub = "." in number and not number.endswith(".0")
    if _ROLE.search(title) or _RECORDS.search(title):
        return "M07"
    if _SCOPE.search(title) or _DEFINITION.search(title) or _is_non_operational_reference_chunk(chunk):
        return "M01"
    if _CONTROL.search(title):
        return "M06"
    if _PARAMETERS_SECTION.search(title) and not _PROCEDURE.search(title):
        return "M05"
    if _READINESS.search(title):
        return "M03"
    if _PROCEDURE.search(title) or (is_sub and _PROCEDURE.search(parent) and not chunk.tables):
        return "M04"
    if _EQUIPMENT_SECTION.search(title) and not _SAFETY.search(title) and not _PROCEDURE.search(parent):
        return "M01"
    if _SAFETY.search(title) or (is_sub and _SAFETY.search(parent)):
        return "M02"
    if _PROCEDURE.search(parent) and not chunk.tables:
        return "M04"
    return _infer_chunk_default_module(chunk, modules) or "M04"


def _local_blocks(text: str, heading: str, *, scope: bool) -> list[tuple[str, str, list[str]]]:
    if not text:
        return []
    if scope:
        main, *exclusions = re.split(r"\s+Exclusions?\s*:\s*", text, maxsplit=1, flags=re.I)
        return [(heading, main, exclusions)]
    numbered = list(_NUMBERED.finditer(text))
    if numbered and numbered[0].start() == 0:
        blocks = [text[match.end():numbered[i+1].start() if i+1 < len(numbered) else len(text)].strip()
                  for i, match in enumerate(numbered)]
    elif _LABEL.match(text):
        blocks = _NEXT_LABEL.split(text)
    else:
        return [(heading, text, [])]
    return [
        (label[1], block[label.end():], []) if (label := _LABEL.match(block)) else (heading, block, [])
        for block in blocks if block
    ]


def extract_pdf_inventory(
    parsed: ParsedSOPDocument, settings: Settings, *, verified_category: SubcategoryCode | None = None,
) -> IntermediateJSONPackage:
    """Route by an explicit verified category or the classifier, and extract exact parser evidence."""
    metadata = _header(parsed)
    if verified_category:
        template = load_category_template(verified_category)
        classification = template.classification
    else:
        classification = classify_sop(parsed, settings)
        template = load_category_template(classification.subcategory_code)
    source_category = _extract_source_category(parsed)
    if source_category:
        classification = classification.model_copy(update={"category_name": source_category})
    items: dict[ModuleID, list[RequirementItem]] = {module.module_id: [] for module in template.modules}
    annexures = []
    warnings = list(parsed.warnings)
    sections = {section_key(chunk.section_number): chunk.section_title for chunk in parsed.chunks}

    def add(owner: ModuleID, chunk: SectionChunk, page: int, label: str, statement: str, *,
            presentation="checklist", exceptions=None, limits=None, end: int | None = None) -> None:
        if not statement.strip():
            return
        cited = chunk.section_number if not chunk.section_title else f"{chunk.section_number} {chunk.section_title}"
        items[owner].append(RequirementItem(
            req_id=f"{owner}-REQ-{len(items[owner]) + 1:03d}", group_label=label, statement=statement,
            verbatim_limits=list(dict.fromkeys(limits if limits is not None else
                           (match.group().strip() for match in QUANTITY_RE.finditer(statement)))),
            exceptions=exceptions or [], source=SourceCitation(section=cited, page=page, page_end=end),
            presentation=presentation, visual_asset_ids=[], eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
        ))

    for chunk in parsed.chunks:
        if chunk.section_number == "FRONT_MATTER":
            continue
        if chunk.is_likely_annexure:
            heading = chunk.section_title
            form_id = _FORM.search(heading)
            annexure_id = form_id.group() if form_id else chunk.section_number
            title = heading.partition(":")[2].strip() if form_id else heading.strip()
            annexures.append(AnnexureItem(
                annexure_id=annexure_id, title=title or heading or annexure_id,
                annexure_type="blank_form" if form_id else "diagram_exhibit", purpose="Original source reference",
                source=SourceCitation(section=f"{chunk.section_number} {heading}", page=chunk.page_start,
                                      page_end=chunk.page_end if chunk.page_end > chunk.page_start else None),
                related_module_ids=[],
            ))
            continue
        owner = _section_owner(chunk, sections, template.modules)
        pages = list(page_texts(chunk, require_proven_page=True))
        if not pages and chunk.page_start != chunk.page_end:
            warnings.append(ProcessingWarning(
                code="SOURCE_INVENTORY_PAGE_UNPROVED", severity="critical",
                message="Source page boundaries could not be verified for a multi-page section.",
                source=SourceCitation(section=chunk.section_number, page=chunk.page_start, page_end=chunk.page_end),
            ))
        supporting = _DEFINITION.search(chunk.section_title) or _is_non_operational_reference_chunk(chunk)
        presentation = {"M02": "warning_callout", "M04": "step_sequence", "M06": "decision_flowchart"}.get(
            owner, "checklist",
        )
        for page, last, text in continuous_page_texts(chunk):
            blocks = _local_blocks(text, chunk.section_title,
                                   scope=bool(_SCOPE.search(chunk.section_title))) if not supporting else (
                [(chunk.section_title, text, [])] if text else []
            )
            for index, (label, statement, exceptions) in enumerate(blocks, 1):
                add(owner, chunk, page, label, statement, presentation=presentation, exceptions=exceptions,
                    limits=[] if supporting else None, end=last if last != page and index == len(blocks) else None)
        if _DEFINITION.search(chunk.section_title):
            definitions = list(definition_entries(chunk))
            if definitions:
                for page, term, definition in definitions:
                    add("M01", chunk, page, term, definition, limits=[])
            else:
                for table in chunk.tables:
                    for row in table.rows:
                        record = "; ".join(f"{header}: {value}" for header, value in zip(table.headers, row) if value.strip())
                        add("M01", chunk, table.page, chunk.section_title, record, limits=[])
        else:
            for row in _build_table_row_requirements(chunk, owner):
                add(row.module_id, chunk, row.source_page, chunk.section_title, row.statement,
                    presentation="table", limits=row.verbatim_limits)

    # Promote mandatory quantitative/qualification acceptance criteria from annexure checklist tables
    # into M05 when their quantitative threshold is NOT already stated inside the SOP body,
    # preserving exact annexure table traceability.
    from src.first_stage.source_obligations import quantity_key

    body_qks_by_req = [
        (
            " ".join(f"{req.group_label} {req.source.section} {req.statement}".casefold().split()),
            {quantity_key(m.group()) for m in QUANTITY_RE.finditer(req.statement)},
        )
        for reqs in items.values()
        for req in reqs
    ]
    all_body_qks = {qk for _, qks in body_qks_by_req for qk in qks}
    _quant_crit_re = re.compile(
        r"\b(?:NMT|NLT|CFU|ACPH|Pa|kPa|bar|°[CF]|%|seconds?|minutes?|hours?|days?)\b|[<>≤≥±]",
        re.I,
    )
    for chunk in parsed.chunks:
        if not chunk.is_likely_annexure:
            continue
        for table in chunk.tables:
            hdrs = [" ".join(h.casefold().split()) for h in table.headers]
            crit_cols = [i for i, h in enumerate(hdrs) if h in {"acceptance criterion", "acceptance criteria"}]
            act_cols = [
                i for i, h in enumerate(hdrs)
                if re.search(r"\b(?:activity|task|check|inspection)\b", h)
                and not re.search(r"\b(?:criteria|result|reading|status|date|signature)\b", h)
            ]
            if len(crit_cols) != 1 or len(act_cols) != 1:
                continue
            ci, ai = crit_cols[0], act_cols[0]
            for row in table.rows:
                if len(row) <= max(ci, ai):
                    continue
                act, crit = row[ai].strip(), row[ci].strip()
                if not act or not crit or not _quant_crit_re.search(crit):
                    continue
                crit_qks = {quantity_key(m.group()) for m in QUANTITY_RE.finditer(crit)}
                if not crit_qks:
                    continue
                # Promote when at least one quantitative threshold/unit is absent from the body
                # OR when the checklist row targets a distinct qualified item whose criteria
                # are not covered in the body under the same activity terms.
                missing_qk = any(
                    qk not in all_body_qks and not any(
                        qk in bqk or bqk in qk for bqk in all_body_qks if re.search(r"\d", bqk) and re.search(r"\d", qk)
                    )
                    for qk in crit_qks
                )
                _generic_act_words = {
                    "qualification", "check", "checks", "activity", "surface", "test",
                    "verification", "inspection", "monitoring", "plate", "plates",
                    "sample", "sampling", "area", "areas", "room", "required",
                    "status", "pass", "fail", "limit", "limits", "result", "record",
                    "routine", "entry", "exit", "procedure", "step",
                    "applied", "verified", "confirmed", "checked", "completed",
                    "recorded", "inspected", "performed", "zero",
                }
                act_tokens = [
                    w for w in re.findall(r"[a-z0-9]{4,}", act.casefold())
                    if w not in _generic_act_words
                ]
                covered_text_for_qks = " ".join(
                    bn for bn, bqks in body_qks_by_req
                    if any(
                        any(cq == bq or (len(cq) >= 4 and cq in bq) for bq in bqks)
                        for cq in crit_qks
                    )
                )
                target_distinct = bool(
                    act_tokens
                    and any(tok not in covered_text_for_qks for tok in act_tokens)
                )
                if not missing_qk and not target_distinct:
                    continue
                row_stmt = "; ".join(
                    f"{(table.headers[idx].strip() if idx < len(table.headers) else '') or f'Column {idx + 1}'}: {val.strip()}"
                    for idx, val in enumerate(row)
                    if val.strip()
                )
                add(
                    "M05",
                    chunk,
                    table.page,
                    act,
                    row_stmt,
                    presentation="table",
                    limits=[m.group().strip() for m in QUANTITY_RE.finditer(crit)],
                )
                body_qks_by_req.append((" ".join(row_stmt.casefold().split()), crit_qks))
                all_body_qks.update(crit_qks)

    registry = {}
    for annexure in annexures:
        key = annexure.annexure_id.upper()
        existing = registry.get(key)
        if existing:
            end = max(existing.source.page_end or existing.source.page, annexure.source.page_end or annexure.source.page)
            existing.source.page_end = end
        else:
            registry[key] = annexure
    for annexure in registry.values():
        annexure.related_module_ids = [
            module_id for module_id, requirements in items.items()
            if any(
                annexure.annexure_id.casefold() in req.statement.casefold()
                or annexure.annexure_id.casefold() in req.source.section.casefold()
                for req in requirements
            )
        ]
        if annexure.purpose == "Original source reference":
            if annexure.annexure_type == "blank_form":
                matching_chunks = [
                    ch for ch in parsed.chunks
                    if ch.is_likely_annexure
                    and annexure.annexure_id.casefold() in f"{ch.section_number} {ch.section_title}".casefold()
                ]
                has_criteria = any(
                    any(h.strip().casefold() in {"acceptance criterion", "acceptance criteria"} for h in t.headers)
                    for ch in matching_chunks for t in ch.tables
                )
                annexure.purpose = (
                    "Qualification / verification checklist with mandatory acceptance criteria"
                    if has_criteria
                    else "Blank contemporaneous log template for operational recordkeeping"
                )
    return IntermediateJSONPackage(
        schema_version=template.schema_version,
        document_metadata=DocumentMetadata(
            **{name: getattr(metadata, name) for name in ("sop_id", "title", "version", "department", "effective_date")},
            total_pages=parsed.quality_report.total_pages, source_filename=parsed.quality_report.source_filename,
            source_sha256=parsed.quality_report.source_sha256,
        ),
        review_status=_build_review_status(metadata), classification=classification,
        extraction_provenance=ExtractionProvenance(parser=settings.ingestion_provider,
            extracted_at=datetime.now(timezone.utc).isoformat(), extractor_version="1.3.0", model_id=settings.llm_model),
        modules=[module.model_copy(update={"requirements": items[module.module_id]}) for module in template.modules],
        annexures=list(registry.values()),
        visual_asset_manifest=[asset.model_copy(update={"file_ref": None}) for asset in parsed.visual_asset_manifest],
        warnings=warnings,
    )
