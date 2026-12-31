"""Structured LLM extraction mapping a ParsedSOPDocument into T05 Intermediate JSON."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import time
from difflib import SequenceMatcher
from typing import Any

from src.core.config import Settings
from src.core.requirement_text import has_instruction, is_technical_limit, parse_table_fields
from src.core.schemas import (
    VALID_MODULE_IDS,
    AnnexureItem,
    ApprovalStatus,
    Classification,
    DocumentMetadata,
    ExtractionProvenance,
    IntermediateJSONPackage,
    ModuleID,
    PresentationHint,
    ProcessingWarning,
    RequirementEligibility,
    RequirementItem,
    ReviewStatus,
    SourceCitation,
    StrictContractModel,
    T05Module,
    VisualAsset,
)
from src.first_stage.claim_evidence import matches_prose_claim
from src.first_stage.classifier import (
    call_structured_completion,
    create_instructor_client,
    load_category_template,
)
from src.first_stage.source_obligations import (
    QUANTITY_RE, definition_entries, normalized_text, obligation_similarity, page_texts, quantities,
    section_citation_keys, section_key, source_obligations,
)
from src.ingestion.parser import ParsedSOPDocument, SectionChunk

_HEADER_SYSTEM_PROMPT = """You are a Pharmaceutical GxP SOP metadata & QA approval extractor.
Extract the exact controlled document metadata and QA approval status from the SOP front matter.
When the official SOP title wraps across adjacent lines, join those lines in order and retain every word.
Do NOT guess or fabricate missing approval signatures or approval dates:
- Set approval_status to "APPROVED" ONLY if explicit QA/final approval evidence is present.
- Otherwise set approval_status to "DRAFT", "PENDING_APPROVAL", "SUPERSEDED", or "UNKNOWN" and record why in blocking_reasons."""

_CHUNK_REQUIREMENTS_SYSTEM_PROMPT = """You are a Pharmaceutical & Life Sciences GxP SOP requirement extractor.
The SOP has already been classified. Preserve that classification and map its operational rules, scope/exclusions, responsibilities, equipment/materials, safety precautions, pre-checks, execution steps, critical parameters, controls, and records into the fixed 7-module T05 backbone with strict module assignment boundaries:
- M01: equipment (Equipment, Tools & Materials): Scope, applicability, and explicit exclusions (place explicit exclusions in `exceptions`), plus the equipment, instruments, reagents, materials, samples, cleaning agents, tools, components, containers, or consumables required for this SOP. Do NOT place idle, exempt, mothballed, or decommissioned status rules here (those belong in M06).
- M02: safety (Safety, PPE & Hazards): Safety precautions, PPE/gowning, isolation hazards, chemical/biological/dust/ergonomic hazards, and live-work/permit prohibitions.
- M03: pre_checks (Pre-Execution Checks & Readiness): ONLY readiness checks performed BEFORE the operation, test, sample collection, cleaning, manufacturing, maintenance, or handling begins (schedule/work-order review, batch/area clearance, instrument calibration, sample/material identification, reagent status, pre-work tool count, container integrity, and applying pre-work status tags).
- M04: practical_sequence (Practical Execution Sequence): ALL hands-on execution steps and procedural actions in SOP order through end-of-execution handover: equipment operation, cleaning/disinfection, laboratory testing and reagent preparation, sample collection/preparation/transport, manufacturing/dispensing/mixing/granulation, area cleaning, inspection/lubrication/maintenance, material/product handling and transfer, post-work checks, and operational release/handover sign-off. Include every required sub-action; do not summarize or skip steps.
- M05: parameters (Critical Parameters & Limits): Quantitative acceptance limits, tolerances, frequencies/SLAs, temperatures, pressures, torque specs, weights, concentrations, test conditions, and hold-time limits. When a parameter/frequency/tolerance table includes an out-of-spec, escalation, or corrective-action column, keep each table row cohesive as ONE requirement in M05 (capture parameter, interval, and numeric tolerance in `statement` + `verbatim_limits`, and that row's escalation/corrective action in `exceptions`).
- M06: controls (In-Process Controls & Deviation Handling): In-process checks, invalid/out-of-specification results, deviations, alarms, escalation, excursions, breakdown, hold/quarantine, change-control, CAPA, cleaning verification failures, and status/exemption procedures (including all conditions and clearance required before return to service/use). Every M06 requirement MUST be self-contained (never write vague references like "exceeds the specified limit" or "outside the range" without restating the concrete threshold from the source chunk).
- M07: records (Documentation & Records): Contemporaneous recording rules, logbook/checklist completion rules, laboratory results, batch/cleaning/sample records, verification/review SLAs, transfer/reconciliation logs, chain-of-custody, record retention/archival rules, and documentation sign-off rules.

NON-NEGOTIABLE EXTRACTION RULES:
Copy each complete operational clause from the cited page and section. Use source wording for the statement and any attached conditions, roles, limits, or exceptions. Use the printed heading or a neutral noun phrase for the group label. Preserve the actual reference relationship: a table or list below is part of this SOP, never a separately issued inventory, register, form, or instruction unless the source explicitly says so. Do not add any cross-reference, task, approver, or control from general knowledge. Do not rewrite source prose into training language during extraction.
1. COMPLETE `verbatim_limits` CAPTURE: Include EVERY concrete numeric threshold, range, tolerance, duration, frequency, grace window, count, temperature, pressure, rating, percentage, concentration, or retention period that appears in that requirement's own `statement` and source chunk. NEVER copy or borrow a limit from a neighboring bullet or another role in the same section.
2. PRESERVE MULTI-CLAUSE ACTIONS & SUB-STEPS: When a procedural step or rule contains multiple sequential or mandatory sub-actions (such as sealing, labeling, tagging, notifying, or verifying), keep ALL sub-actions intact in `statement`; never drop or condense away trailing sub-clauses.
3. PRESERVE SPECIFICATION TABLE COLUMNS & EXACT PROHIBITION/CLEARANCE PHRASING: When extracting rows from specification, parameter, equipment, test, or tolerance tables, retain all relevant column details for that row, including applicability/control requirements, quantitative limits, and monitoring/verification method or instrument column, within `statement` (or `exceptions` when it is an out-of-range/escalation action). Never invert or weaken prohibition or clearance phrasing.
4. Copy ALL conditional branches, alarms, deviations, explicit scope exclusions, table row escalation actions, and "if not" rules into `exceptions`.
5. ALWAYS EXTRACT BINDING SECTIONS: Extract Role & department responsibilities, and extract scope, applicability, or exclusions ONLY when the source chunk explicitly defines them. Never invent a "Scope: ... Exclusions: ..." statement from equipment checklists or procedure steps. Route each binding duty to its ONE primary module; do not emit duplicate or paraphrased copies across modules. Preserve Mandatory lead-in / governing statements above tables or sub-lists.
6. Assign each requirement an accurate `module_id` (M01-M07), `group_label`, `source_section`, `source_page`, `source_page_end` (if multi-page), and `presentation` hint (`table`, `checklist`, `step_sequence`, `decision_flowchart`, `timeline_sla`, `warning_callout`, `labelled_diagram`). Put citation fields on each requirement object, not only at the response root.
7. Only reference `visual_asset_ids` explicitly listed in the chunk's available visual assets.
8. STRICT NO-QUESTION RULE: Never invent learner quizzes, knowledge checks, polls, or assessment questions.
9. SKIP POLICY: Return `requirements=[]` ONLY for pure document-control cover metadata, table of contents (TOC), document revision history, pure terminology glossaries with no binding operational rule, external reference/bibliography lists, or heading-only parent headers with no operational content. NEVER invent generic procedural advice.
10. Index a blank form, logbook, or checklist in `annexures` only when its form ID or explicit blank-form/exhibit designation appears verbatim in this source chunk. Never index bibliography citations, regulations, guidelines, or other SOPs listed under References as annexures. Do not flatten blank form fields into operational steps.
11. When M03 pre-checks are required, distinguish them from execution: pre-checks happen BEFORE hands-on work begins.
12. Route exempt, idle, mothballed, decommissioned, or suspended status rules to M06, with every return-to-service condition intact."""
_CHUNK_REQUIREMENTS_SYSTEM_PROMPT += """

13. ZERO EXTRAPOLATION / NO UNSTATED RULES: Extract only rules, consequences, escalation actions, and logbooks explicitly stated in this source chunk. Never invent unstated logbook names, contamination consequences, or quarantine steps.
14. ATOMIC PROCEDURAL STEPS (M04): When an execution section contains multiple distinct numbered procedural steps, emit one concise requirement per logical step, keeping all sub-actions of that step intact. Do not fuse a multi-step section into one long requirement.
15. STRICT M07 VS M04 BOUNDARY: Route transfer-log recording, logbook entry, ERP/WMS posting, signature verification, and archival rules exclusively to M07 (records), not M04.
16. NUMERIC-ONLY verbatim_limits: Include only concrete numeric limits, ranges, tolerances, durations, frequencies, counts, or quantitative ratings. Do not put material categories, room/zone names, or applicability descriptions in verbatim_limits."""
_CHUNK_REQUIREMENTS_SYSTEM_PROMPT += """

17. NO FABRICATED EXEMPTIONS OR GENERIC FALLBACKS: Never create an exemption, exception, corrective action, or disposition that is not explicitly stated in this source chunk. Do not infer product or process exemptions from category names or context. Do not add vague boilerplate such as directing action according to general SOP guidance when the source does not state that action. If the source contains no applicable rule, leave it out rather than filling the gap with a generic rule."""
_CHUNK_REQUIREMENTS_SYSTEM_PROMPT += """

18. NO SYNTHETIC DEVIATIONS OR ESCALATIONS: Never invent an excursion, deviation, quarantine, hold, rejection, or escalation rule from a parameter/specification table, scope section, or general safety precaution. Emit M06 only when this source chunk explicitly states an excursion, deviation, quarantine, hold, rejection, or escalation action.
19. PURPOSE AND RESPONSIBILITIES: Always extract the governing operational purpose statement from a Purpose or Objective section into M01 under group_label `Purpose & Scope`. Never emit a meta-summary of a Responsibilities section in M01; route only actual role duties to M07.
20. SCOPE OWNERSHIP AND SINGLE PRIMARY OWNER: Keep Scope applicability and Exclusions exclusively in M01 (`exceptions` for explicit exclusions); never duplicate Scope exclusions into M06. Assign each safety/equipment/containment clause to its single best-fit primary module, and do not duplicate the same rule across M01/M02 or M05/M06.
21. COMPLETE OPERATIONAL TABLE ROWS: For every operational table row, preserve every non-empty column in the requirement statement, including item/parameter, applicable material or zone, quantitative limit/tolerance, and monitoring/verification/control method. Route every quantitative specification/parameter table row to M05 unless that same row explicitly states an escalation/deviation action in its own cells.
22. SOURCE CITATIONS: Treat `[Page N]` markers in chunk content as exact source page boundaries and cite the page containing the extracted statement or table row. Copy the source section number or heading from the chunk. Keep labels such as `Purpose & Scope` in `group_label` when they are not printed source headings. Never cite a synthetic `SEC-N` identifier."""
_CHUNK_REQUIREMENTS_SYSTEM_PROMPT += """

23. PRESERVE ESCALATION PREREQUISITES: When an escalation rule has a prerequisite action before its threshold check, preserve the full multi-sentence operational instruction verbatim in one requirement, including the opening action and every following conditional action."""
_CHUNK_REQUIREMENTS_SYSTEM_PROMPT += """

24. SECTION-FIRST PRIMARY OWNERSHIP: When the chunk prompt supplies a default primary module for this section, keep all clauses from that section in that module unless an individual clause explicitly defines a distinct primary obligation owned by another module under the boundaries above. Do not scatter a single Purpose, Scope, Deviation Controls, or other section across unrelated modules merely because it mentions a parameter, action, or record; preserve distinct, explicit safety, readiness, execution, parameter, control, or record obligations in their proper modules.
25. NUMBERED SUB-CLAUSE COVERAGE: Extract every numbered operational sub-clause in a section as its own requirement, retaining all conditions and sub-actions. Do not skip any numbered operational sub-clause.
26. TABLE LEAD-IN MANDATES: Emit each single-sentence introductory mandate above a table once as a complete requirement. Keep all clauses of that sentence together and do not repeat it as paraphrases or table-row requirements.
27. STEP CONDITIONS: Copy a condition or exception only when the source explicitly puts it on that step. Keep a later release or handover prerequisite on the release or handover step. Do not invent an inverse condition or turn a related escalation clause into an exception for an earlier step.
28. ACCEPTANCE CRITERIA: Equipment IDs, part numbers, section numbers, glossary terms, and material or certificate identifiers are context. Keep them with the actions or specifications that use them and do not label them as limits."""

_CHUNK_ANNEXURE_SYSTEM_PROMPT = """You are a Pharmaceutical GxP SOP annexure indexer.
This chunk represents an annexure, appendix, blank form, logbook template, or exhibit.
Index every blank form, checklist template, logbook, reference table, or diagram exhibit into `annexures` with its exact `annexure_id`, `title`, `annexure_type`, `purpose`, `source`, and `related_module_ids` (M01-M07).
Always cite the annexure's own section heading and exact page range (`source.page`, `source.page_end`) from this chunk.
Do NOT extract standalone definitions, terminology glossaries, or abbreviation tables/sections as annexure items unless they are explicitly titled/designated as an Annexure, Appendix, Attachment, Exhibit, or blank controlled form/log template.
Only index a form when its identifier or explicit blank-form/exhibit designation appears verbatim in this source chunk. Never index bibliography citations, regulations, guidelines, or other SOPs listed under References. Do NOT flatten blank form fields into operational steps and do NOT invent quiz questions."""

_SYNTHETIC_SECTION_RE = re.compile(r"^SEC-\d+\b", flags=re.IGNORECASE)
_SYNTHETIC_SECTION_PREFIX_RE = re.compile(r"^SEC-\d+\b", flags=re.IGNORECASE)
_EXPLICIT_ANNEXURE_DESIGNATION_RE = re.compile(
    r"\b(?:annexure|appendix|attachment|exhibit|blank\s+form|controlled\s+form|logbook\s+template|checklist\s+form|log\s+template|form)\b|\bform[-_]\w+",
    flags=re.IGNORECASE,
)
_GLOSSARY_DEFINITION_RE = re.compile(
    r"\b(?:definitions?|glossary|terminology|abbreviations?|acronyms?)\b",
    flags=re.IGNORECASE,
)
_NON_OPERATIONAL_HEADING_RE = re.compile(
    r"^(?:table\s+of\s+contents|contents|revision\s+history|document\s+control|"
    r"bibliography|related\s+documents|supporting\s+documents|"
    r"definitions?(?:\s*(?:&|and)\s*(?:abbreviations?|acronyms?|terminology))?|"
    r"abbreviations?|acronyms?|glossary)(?:\b|\s*[:\-\u2013\u2014])|"
    r"^(?:references?(?:\s*(?:&|and)\s*(?:related|supporting|external)?\s*(?:documents?|bibliography|standards?|guidelines?))?"
    r"|reference\s+(?:documents?|list|regulations?|standards?))(?:\s*[:\-\u2013\u2014].*|\s*)$",
    flags=re.IGNORECASE,
)
_EXTERNAL_BIBLIOGRAPHY_RE = re.compile(
    r"\b(?:\d+\s*CFR|CFR\s+\d+|WHO\b|ICH\s+[A-Z]\d|ISO\s*\d+|SOP[-\s][A-Z0-9])",
    flags=re.IGNORECASE,
)
_QUANTITATIVE_EXPRESSION_RE = re.compile(
    r"(?<![\w.])(?:"
    r"(?:(?:NMT|NLT|[<>]=?|[\u2264\u2265\u00B1])\s*)?"
    r"\d+(?:[.,]\d+)?(?:\s*(?:to|[-\u2013\u2014])\s*\d+(?:[.,]\d+)?)?\s*"
    r"(?:N(?:\s*[\u00B7-]\s*)?m|mbar|bar|kPa|Pa|psi|rpm|mm|cm)|"
    r"(?:NMT|NLT)\s*\d+(?:[.,]\d+)?(?:\s*(?:%|\w+))?|"
    r"[<>\u2264\u2265\u00B1]\s*\d+(?:[.,]\d+)?\s*(?:(?:\u00B0\s*[CF]|deg\s*[CF])|"
    r"(?:cumulative|calendar|working|business|consecutive)\s+"
    r"(?:minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|seconds?|secs?)|%|\w+)?|"
    r"\d+(?:[.,]\d+)?\s*[-\u2013\u2014]\s*(?:minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|seconds?|secs?)|"
    r"\d+(?:[.,]\d+)?\s*(?:(?:to|[\-\u2013\u2014])\s*\d+(?:[.,]\d+)?\s*)?"
    r"(?:(?:cumulative|calendar|working|business|consecutive)\s+)?"
    r"(?:\u00B0\s*[CF]|deg\s*[CF]|mg|ug|kg|mL|minutes?|mins?|"
    r"months?|hours?|hrs?|days?|weeks?|years?|seconds?|secs?|v/v|w/v|w/w|Hz|%|m|g|L)"
    r")(?=$|[^\w])",
    flags=re.IGNORECASE,
)
_TIME_UNIT_RE = re.compile(
    r"(?<=\d)[\s\-\u2013\u2014]+(minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|seconds?|secs?)\b",
    flags=re.IGNORECASE,
)
_TIME_UNIT_SINGULAR = {
    "min": "minute",
    "mins": "minute",
    "minute": "minute",
    "minutes": "minute",
    "hr": "hour",
    "hrs": "hour",
    "hour": "hour",
    "hours": "hour",
    "day": "day",
    "days": "day",
    "week": "week",
    "weeks": "week",
    "month": "month",
    "months": "month",
    "year": "year",
    "years": "year",
    "second": "second",
    "seconds": "second",
    "sec": "second",
    "secs": "second",
}
_EMBEDDED_NUMBERED_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:(?:Section|Clause)\s+)?\d+(?:\.\d+)+[.)]?\s+(.+)$",
    flags=re.IGNORECASE,
)
_OPERATIONAL_TABLE_SIGNAL_RE = re.compile(
    r"\b(?:action|acceptance|calibration|capacity|check|control|criteria|duration|equipment|"
    r"frequency|limit|method|parameter|procedure|readability|requirement|specification|step|"
    r"temperature|tolerance|verification|weight)\b",
    flags=re.IGNORECASE,
)
_DISTINCT_CONTROL_ACTION_RE = re.compile(
    r"\b(?:alarm|CAPA|deviation|escalat\w*|excursion|hold|investigat\w*|notify|out[- ]of[- ]"
    r"(?:specification|tolerance|range)|quarantin\w*|reject\w*|corrective|disposition)\b",
    flags=re.IGNORECASE,
)


class HeaderExtractionResponse(StrictContractModel):
    """Instructor response model for SOP front-matter metadata and approval status."""

    sop_id: str
    title: str
    version: str
    effective_date: str | None = None
    department: str
    approval_status: ApprovalStatus
    approved_by: list[str]
    approval_date: str | None = None
    blocking_reasons: list[str]


class RawExtractedRequirement(StrictContractModel):
    """Instructor response model for a single extracted requirement prior to sanitization."""

    module_id: ModuleID
    group_label: str
    statement: str
    verbatim_limits: list[str]
    exceptions: list[str]
    source_section: str
    source_page: int
    source_page_end: int | None = None
    presentation: PresentationHint
    visual_asset_ids: list[str]
    include_in_ppt: bool = True
    exclusion_reason: str | None = None


class ChunkRequirementsResponse(StrictContractModel):
    """Instructor response model for standard SOP section chunks."""

    requirements: list[RawExtractedRequirement]
    annexures: list[AnnexureItem]
    # Some compatible structured-output providers repeat chunk-level citation context
    # at the response root as well as on each requirement. These fields are accepted
    # for parsing only; package citations continue to come from individual requirements.
    source_section: str | None = None
    source_page: int | None = None


class ChunkAnnexuresResponse(StrictContractModel):
    """Instructor response model for annexure / blank form chunks."""

    annexures: list[AnnexureItem]


def _build_review_status(header: HeaderExtractionResponse) -> ReviewStatus:
    """Enforce deterministic fail-closed ReviewStatus from extracted header metadata."""
    if header.approval_status == "APPROVED" and not header.blocking_reasons:
        return ReviewStatus(
            approval_status="APPROVED",
            approved_by=header.approved_by,
            approval_date=header.approval_date,
            is_training_eligible=True,
            watermark_required=False,
            blocking_reasons=[],
        )

    reasons = (
        list(header.blocking_reasons)
        if header.blocking_reasons
        else [f"Document approval_status is '{header.approval_status}'."]
    )
    return ReviewStatus(
        approval_status=header.approval_status,
        approved_by=header.approved_by,
        approval_date=header.approval_date,
        is_training_eligible=False,
        watermark_required=True,
        blocking_reasons=reasons,
    )


def _normalize_citation(
    section: str,
    raw_page: int,
    raw_page_end: int | None,
    chunk: SectionChunk,
    item_label: str,
    warnings: list[ProcessingWarning],
    *,
    requirement: RawExtractedRequirement | None = None,
) -> SourceCitation:
    """Clamp source page numbers to chunk bounds, clean synthetic SEC-N IDs, and ensure page_end >= page."""
    norm_section = section.strip() or chunk.section_number.strip()
    clean_title = " ".join(chunk.section_title.split())
    if _SYNTHETIC_SECTION_RE.match(norm_section) and clean_title:
        norm_section = clean_title
    chunk_number = chunk.section_number.strip()
    if re.fullmatch(r"(?:[A-Z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)+)", chunk_number, re.I):
        has_number = re.match(
            rf"^(?:(?:section|clause)\s+)?{re.escape(chunk_number)}(?:\b|[.):\-\u2013\u2014])",
            norm_section,
            re.I,
        )
        if not has_number:
            if re.match(r"^(?:(?:section|clause)\s+)?(?:[A-Z]\.)?\d+(?:\.\d+)+\b", norm_section, re.I):
                norm_section = clean_title or chunk_number
            norm_section = f"{chunk_number} \u2014 {norm_section or clean_title}".strip()

    norm_page = min(max(raw_page, chunk.page_start), chunk.page_end)
    if raw_page_end is None:
        norm_page_end = None
    else:
        norm_page_end = min(max(raw_page_end, norm_page), chunk.page_end)

    if (
        requirement is not None
        and not chunk.is_likely_annexure
        and norm_page_end in (None, norm_page)
        and _normalize_whitespace_lower(norm_section) not in section_citation_keys(chunk)
        and any(
            page == norm_page and matches_prose_claim(
                requirement.statement, [*requirement.verbatim_limits, *requirement.exceptions], text
            )
            for page, text in page_texts(chunk, require_proven_page=True)
        )
    ):
        if _SYNTHETIC_SECTION_RE.match(chunk_number):
            replacement = clean_title
        else:
            replacement = f"{chunk_number} — {clean_title}" if chunk_number and clean_title else chunk_number or clean_title
        if replacement:
            warnings.append(ProcessingWarning(
                code="CITATION_SECTION_NORMALIZED",
                severity="warning",
                message=f"Replaced section '{norm_section}' for '{item_label}' with the verified source heading.",
                source=SourceCitation(section=replacement, page=norm_page, page_end=norm_page_end),
            ))
            norm_section = replacement

    citation = SourceCitation(section=norm_section, page=norm_page, page_end=norm_page_end)
    if norm_page != raw_page or norm_page_end != raw_page_end:
        warnings.append(
            ProcessingWarning(
                code="CITATION_PAGE_NORMALIZED",
                severity="warning",
                message=(
                    f"Normalized citation pages for '{item_label}' from "
                    f"({raw_page}, {raw_page_end}) to ({norm_page}, {norm_page_end}) "
                    f"within chunk '{chunk.chunk_id}' [{chunk.page_start}-{chunk.page_end}]."
                ),
                source=citation,
            )
        )
    return citation


_M06_DISPOSITION_PATTERNS = (
    re.compile(r"\bquarantin\w*\b", re.I),
    re.compile(r"\bdeviation\w*\b", re.I),
    re.compile(r"\bcapa\b", re.I),
    re.compile(r"\bescalat\w*\b", re.I),
    re.compile(r"\breject\w*\b", re.I),
    re.compile(r"\babort(?:ed|ing)?\b", re.I),
    re.compile(r"\bre[- ]?qualif\w*\b", re.I),
    re.compile(r"\bout of service\b", re.I),
    re.compile(r"\blockout\b", re.I),
    re.compile(r"\b(?:held|hold)\b", re.I),
    re.compile(r"\breturn to compliance\b", re.I),
    re.compile(r"\bmust not be used\b", re.I),
    re.compile(r"\bceas\w*\b", re.I),
    re.compile(r"\bsuspend\w*\b", re.I),
    re.compile(r"\bcompliance\s+is\s+verified\b", re.I),
)


def _is_scope_or_purpose_section(chunk: SectionChunk) -> bool:
    section = f"{chunk.section_number} {chunk.section_title}".casefold()
    return bool(re.search(r"\b(?:scope|purpose|objective)\b", section))


def _page_marked_content(chunk: SectionChunk) -> list[tuple[int, str]]:
    """Split chunk text into page-local content using parser-inserted page markers."""
    matches = list(re.finditer(r"(?m)^\[Page\s+(\d+)\]\s*$", chunk.content_markdown))
    if not matches:
        return []
    pages: list[tuple[int, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(chunk.content_markdown)
        pages.append((int(match.group(1)), chunk.content_markdown[match.end():end]))
    return pages


_CHUNK_MODULE_STRONG_SIGNALS: dict[ModuleID, re.Pattern[str]] = {
    "M01": re.compile(
        r"\b(?:purpose|objective|scope|applicability|handling\s+aids?|spares?|transfer\s+zones?)\b",
        re.I,
    ),
    "M02": re.compile(
        r"\b(?:safet\w*|PPE|LOTO|work\s+permits?|hazard\w*|precautions?|ergonomic\w*|lifting)\b",
        re.I,
    ),
    "M03": re.compile(r"\b(?:pre[-\w]*|readiness|status\s+tagging)\b", re.I),
    "M04": re.compile(
        r"\b(?:procedures?|execution|transfers?|de[- ]dusting|inspections?|servicing|"
        r"trial\s+runs?|handovers?|staging)\b",
        re.I,
    ),
    "M05": re.compile(
        r"\b(?:parameters?|limits?|tolerances?|frequenc\w*|grace\s+windows?|holding\s+times?)\b",
        re.I,
    ),
    "M06": re.compile(
        r"\b(?:deviations?|escalations?|breakdowns?|excursions?|quarantines?|"
        r"mix[- ]ups?|segregations?|requalifications?)\b",
        re.I,
    ),
    "M07": re.compile(
        r"\b(?:responsibilit\w*|roles?|documentation|records?|logs?|archival|retention|reconciliation)\b",
        re.I,
    ),
}
_CHUNK_MODULE_GENERIC_M01_SIGNALS = re.compile(
    r"\b(?:materials?|equipment|tools?|containers?)\b",
    re.I,
)
_MODULE_TITLE_TOKEN_RE = re.compile(r"[a-z0-9]+", re.I)
_MODULE_TITLE_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "by", "for", "from", "in", "into",
    "of", "on", "or", "the", "to", "with", "module", "section",
}
_CHUNK_MODULE_TIE_ORDER: tuple[ModuleID, ...] = (
    "M02", "M03", "M06", "M05", "M07", "M04", "M01",
)


def _infer_chunk_default_module(
    chunk: SectionChunk,
    template_modules: list[T05Module] | None = None,
) -> ModuleID | None:
    """Score section intent, generic nouns, and optional category module titles."""
    signals = [f"{chunk.section_number} {chunk.section_title}"]
    signals.extend(" ".join(table.headers) for table in chunk.tables)
    signal_text = " ".join(signals)
    scores: dict[ModuleID, int] = {module_id: 0 for module_id in _CHUNK_MODULE_STRONG_SIGNALS}

    for module_id, pattern in _CHUNK_MODULE_STRONG_SIGNALS.items():
        scores[module_id] += 3 * sum(1 for _ in pattern.finditer(signal_text))

    scores["M01"] += sum(1 for _ in _CHUNK_MODULE_GENERIC_M01_SIGNALS.finditer(signal_text))

    if template_modules is not None:
        section_tokens = {
            token.casefold()
            for token in _MODULE_TITLE_TOKEN_RE.findall(chunk.section_title)
            if token.casefold() not in _MODULE_TITLE_STOPWORDS
        }
        for module in template_modules:
            module_tokens = {
                token.casefold()
                for token in _MODULE_TITLE_TOKEN_RE.findall(module.module_title)
                if token.casefold() not in _MODULE_TITLE_STOPWORDS
            }
            scores[module.module_id] += len(section_tokens & module_tokens)

    highest_score = max(scores.values())
    if highest_score == 0:
        return None
    tied_modules = [module_id for module_id, score in scores.items() if score == highest_score]
    return min(tied_modules, key=_CHUNK_MODULE_TIE_ORDER.index)


def _snap_statement_page(statement: str, chunk: SectionChunk, page: int) -> int:
    """Use a unique source-text match to improve a citation within a multi-page chunk."""
    if chunk.page_start >= chunk.page_end:
        return page
    normalized_statement = _normalize_whitespace_lower(statement)
    if len(normalized_statement) < 12:
        return page
    exact_pages: list[int] = []
    for candidate_page, text in page_texts(chunk, require_proven_page=True):
        if _normalize_whitespace_lower(text).find(normalized_statement) >= 0:
            exact_pages.append(candidate_page)
    return exact_pages[0] if len(set(exact_pages)) == 1 else page


def _filter_fabricated_m06_requirements(
    raw_by_module: dict[
        ModuleID,
        list[tuple[RawExtractedRequirement, SectionChunk, int, _ChunkExtractionContext]],
    ],
    warnings: list[ProcessingWarning],
) -> None:
    """Drop M06 dispositions absent from their source and same-chunk duplicates."""
    primary_modules = {"M01", "M02", "M05"}
    primary_by_chunk: dict[str, list[RawExtractedRequirement]] = {}
    for module_id in primary_modules:
        for req, chunk, _idx, _ctx in raw_by_module[module_id]:
            primary_by_chunk.setdefault(chunk.chunk_id, []).append(req)

    kept: list[tuple[RawExtractedRequirement, SectionChunk, int, _ChunkExtractionContext]] = []
    for entry in raw_by_module["M06"]:
        requirement, chunk, _idx, _ctx = entry
        statement_concepts = [
            pattern for pattern in _M06_DISPOSITION_PATTERNS
            if pattern.search(requirement.statement)
        ]
        source_text = chunk.content_markdown
        reason: str | None = None
        if _is_scope_or_purpose_section(chunk):
            reason = "M06 requirement came from a Scope/Purpose/Objective section"
        elif statement_concepts and not any(
            pattern.search(source_text) for pattern in statement_concepts
        ):
            reason = "M06 disposition or escalation language is absent from the source chunk"
        else:
            for primary in primary_by_chunk.get(chunk.chunk_id, []):
                if _has_distinct_control_procedure(requirement, primary, source_text):
                    continue
                if _shares_core_limit_or_action(requirement, primary) or SequenceMatcher(
                    None,
                    _normalize_whitespace_lower(requirement.statement),
                    _normalize_whitespace_lower(primary.statement),
                ).ratio() >= 0.82:
                    reason = f"M06 duplicates a same-chunk {primary.module_id} requirement without a distinct escalation action"
                    break
        if reason:
            citation = SourceCitation(
                section=chunk.section_number,
                page=min(max(requirement.source_page, chunk.page_start), chunk.page_end),
            )
            warnings.append(ProcessingWarning(
                code="FABRICATED_M06_REQUIREMENT_DROPPED",
                severity="warning",
                message=f"Dropped M06 requirement '{requirement.statement}': {reason}.",
                source=citation,
            ))
            continue
        kept.append(entry)
    raw_by_module["M06"] = kept


def _build_chunk_prompt(
    chunk: SectionChunk,
    classification: Classification,
    asset_lookup: dict[str, VisualAsset],
    default_module_id: ModuleID | None = None,
) -> str:
    """Format a section chunk and its available visual assets for LLM extraction."""
    asset_lines: list[str] = []
    for asset_id in chunk.visual_asset_ids:
        asset = asset_lookup.get(asset_id)
        if asset is not None:
            asset_lines.append(
                f"- {asset.asset_id} ({asset.asset_type}, p. {asset.source.page}): {asset.caption}"
            )
    assets_block = "\n".join(asset_lines) if asset_lines else "- None in this chunk"
    content = chunk.content_markdown
    native_tables = bool(chunk.tables) and _table_chunk_is_operational(chunk)
    if native_tables:
        for table in chunk.tables:
            if table.markdown:
                content = content.replace(table.markdown, "")
        content = "\n".join(line for line in content.splitlines() if not line.strip().startswith("|"))
    table_notice = (
        "Native tables are mapped separately. Extract governing prose, and preserve its qualifiers. "
        "Do not synthesize an instruction from multiple table rows.\n\n" if native_tables else ""
    )

    default_module_line = (
        f"Default primary module for this section: {default_module_id}\n"
        if default_module_id is not None
        else ""
    )
    return (
        f"SOP Classification: {classification.subcategory_code} — {classification.subcategory_name}\n"
        "The classification is routing metadata. Only the chunk content can supply a requirement.\n"
        f"{default_module_line}"
        f"Chunk ID: {chunk.chunk_id}\n"
        f"Section: {chunk.section_number} — {chunk.section_title}\n"
        f"Page Range: {chunk.page_start} to {chunk.page_end}\n"
        f"Available Visual Assets:\n{assets_block}\n\n"
        f"{table_notice}"
        f"=== CHUNK CONTENT ===\n{content}"
    )


_TABLE_OWNER_PATTERNS: dict[ModuleID, re.Pattern[str]] = {
    "M01": re.compile(
        r"\b(?:equipment|tools?|containers?|spares?|handling\s+aids?|transfer\s+zones?|"
        r"materials?|instruments?|components?|devices?|infrastructure|containment)\b", re.I
    ),
    "M05": re.compile(
        r"\b(?:parameters?|limits?|tolerances?|frequencies|frequency|intervals?|monitoring|"
        r"holding\s+times?|hold\s+times?|acceptance|ranges?|set\s*points?|specifications?|"
        r"durations?|temperatures?|pressures?|speeds?|weights?|concentrations?)\b", re.I
    ),
    "M02": re.compile(
        r"\b(?:safety|PPE|hazards?|precautions?|protective|risks?|isolation|gowning|lift\w*)\b", re.I
    ),
    "M07": re.compile(
        r"\b(?:responsibilities|responsibility|roles?|records?|retention|archival|archives?|"
        r"logbooks?|signatures?|signoffs?|documentation|review)\b", re.I
    ),
}

_NON_OPERATIONAL_TABLE_SECTION_RE = re.compile(
    r"\b(?:front\s+matter|cover|document\s+control|revision\s+history|table\s+of\s+contents|"
    r"definitions?|glossary|terminology|abbreviations?|references?|bibliography)\b", re.I
)


def _operational_table_module(
    chunk: SectionChunk,
    table: Any,
    fallback_module: ModuleID | None = None,
) -> ModuleID:
    """Choose one table owner from generic section and column-header signals."""
    title = f"{chunk.section_number} {chunk.section_title}"
    headers = " ".join(table.headers)
    scores: dict[ModuleID, int] = {}
    for module_id, pattern in _TABLE_OWNER_PATTERNS.items():
        scores[module_id] = 2 * len(pattern.findall(title)) + len(pattern.findall(headers))
    best = max(scores.values(), default=0)
    if best:
        # Stable tie order reflects the module ownership boundaries in the contract.
        return next(module_id for module_id in ("M05", "M01", "M02", "M07") if scores[module_id] == best)
    return fallback_module or "M05"


def _table_chunk_is_operational(chunk: SectionChunk) -> bool:
    if not chunk.tables or chunk.is_likely_annexure:
        return False
    if chunk.section_number.strip().upper() == "FRONT_MATTER":
        return False
    return not _NON_OPERATIONAL_TABLE_SECTION_RE.search(
        f"{chunk.section_number} {chunk.section_title}"
    )


def _table_row_page(table: Any, row: list[str], chunk: SectionChunk) -> int:
    """Snap a table row to the unique marked page containing its non-empty cells."""
    fallback = min(max(table.page, chunk.page_start), chunk.page_end)
    cells = [_normalize_whitespace_lower(str(value)) for value in row if str(value).strip()]
    if not cells:
        return fallback
    pages = [
        page for page, text in _page_marked_content(chunk)
        if all(cell in _normalize_whitespace_lower(text) for cell in cells)
    ]
    return pages[0] if len(set(pages)) == 1 else fallback


def _build_table_row_requirements(
    chunk: SectionChunk,
    fallback_module: ModuleID | None = None,
) -> list[RawExtractedRequirement]:
    """Create one verbatim requirement for every non-empty operational table row."""
    if not _table_chunk_is_operational(chunk):
        return []
    requirements: list[RawExtractedRequirement] = []
    for table in chunk.tables:
        owner = _operational_table_module(chunk, table, fallback_module)
        for row in table.rows:
            fields: list[str] = []
            for column_idx, raw_value in enumerate(row):
                value = str(raw_value)
                if not value.strip():
                    continue
                header = table.headers[column_idx].strip() if column_idx < len(table.headers) else ""
                fields.append(f"{header or f'Column {column_idx + 1}'}: {value.strip()}")
            if not fields:
                continue
            statement = "; ".join(fields)
            source_page = _table_row_page(table, row, chunk)
            limits = _backfill_verbatim_limits(
                statement,
                [],
                _build_chunk_normalized_text(chunk),
            )
            requirements.append(RawExtractedRequirement(
                module_id=owner,
                group_label=" ".join(chunk.section_title.split()) or chunk.section_number,
                statement=statement,
                verbatim_limits=limits,
                exceptions=[],
                source_section=chunk.section_number,
                source_page=source_page,
                presentation="table",
                visual_asset_ids=list(chunk.visual_asset_ids),
            ))
    return requirements


def _llm_requirement_duplicates_table_row(
    requirement: RawExtractedRequirement,
    table_requirements: list[RawExtractedRequirement],
) -> bool:
    """Match complete row values in order, allowing only connective wording."""
    statement = normalized_text(requirement.statement)
    connective = {"a", "an", "the", "is", "are", "its", "and", "for", "with", "in", "used"}

    def tokens(text: str, filler: set[str]) -> list[str]:
        matches = re.findall(r"\d+(?:[.,]\d+)?|\w+|[<>]=?|[≤≥±%°·/+&-]", normalized_text(text))
        return [token for token in matches if token not in filler]

    for table_requirement in table_requirements:
        raw = normalized_text(table_requirement.statement)
        fields = parse_table_fields(table_requirement.statement)
        filler = connective | ({"monitored"} if any("monitor" in name.casefold() for name, _ in fields) else set())
        authored = tokens(requirement.statement, filler)
        source = [token for _, value in fields for token in tokens(value, filler)]
        covered_fields = all(normalized_text(value) in raw for value in [
            *requirement.verbatim_limits, *requirement.exceptions,
        ] if has_instruction(value))
        if covered_fields and (statement == raw or (source and authored == source)):
            return True
    return False


@dataclass
class _ChunkExtractionContext:
    """Normalized chunk text and extracted statements used for limit grounding checks."""

    norm_chunk_text: str
    norm_statements: list[str]


@dataclass
class _AnnexureRecord:
    """Deduplicated annexure entry tracking whether a dedicated annexure chunk owns its metadata."""

    item: AnnexureItem
    from_dedicated_chunk: bool


def _normalize_whitespace_lower(text: str) -> str:
    """Collapse whitespace runs and lowercase text for deterministic matching."""
    return re.sub(r"\s+", " ", text).strip().casefold()


def _is_heading_only_chunk(chunk: SectionChunk) -> bool:
    """Return True when a non-annexure chunk has only headings and <20 body characters."""
    if chunk.is_likely_annexure or chunk.tables or chunk.visual_asset_ids:
        return False

    norm_num = _normalize_whitespace_lower(chunk.section_number)
    norm_title = _normalize_whitespace_lower(chunk.section_title)
    heading_candidates = {
        c
        for c in (
            norm_num,
            norm_title,
            f"{norm_num} {norm_title}".strip(),
            f"{norm_num}: {norm_title}".strip(),
            f"{norm_num} - {norm_title}".strip(),
            f"{norm_num} — {norm_title}".strip(),
            f"{norm_num} – {norm_title}".strip(),
            f"{norm_num}. {norm_title}".strip(),
            f"section {norm_num}".strip() if norm_num else "",
            f"section {norm_num} {norm_title}".strip() if norm_num else "",
            f"section {norm_num}: {norm_title}".strip() if norm_num else "",
            f"section {norm_num} - {norm_title}".strip() if norm_num else "",
            f"section {norm_num} — {norm_title}".strip() if norm_num else "",
        )
        if c
    }

    body_lines: list[str] = []
    for raw_line in chunk.content_markdown.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if _normalize_whitespace_lower(stripped) in heading_candidates:
            continue
        body_lines.append(stripped)

    non_ws_chars = sum(len(re.sub(r"\s+", "", line)) for line in body_lines)
    return non_ws_chars < 20


def _build_chunk_normalized_text(chunk: SectionChunk) -> str:
    """Build normalized combined text from chunk markdown and all parsed table markdowns."""
    parts = [chunk.content_markdown, *(tbl.markdown for tbl in chunk.tables)]
    return _normalize_whitespace_lower("\n".join(parts))


def _chunk_has_explicit_annexure_designation(chunk: SectionChunk) -> bool:
    heading = f"{chunk.section_number} {chunk.section_title}".strip()
    return bool(
        re.match(r"^(?:annexure|appendix|attachment|exhibit)\b", heading, re.I)
        or re.search(r"\b(?:blank|controlled)\s+form\b", heading, re.I)
        or re.search(r"\b(?:logbook|checklist|log)\s+template\b", heading, re.I)
        or re.match(r"^form\s*(?:[-:#]\s*)?[A-Za-z0-9][A-Za-z0-9.\-]*\b", heading, re.I)
    )


def _is_non_operational_reference_chunk(chunk: SectionChunk) -> bool:
    """Identify generic non-operational headings while preserving designated annexures."""
    if _chunk_has_explicit_annexure_designation(chunk):
        return False
    if _has_embedded_operational_heading(chunk) or _has_operational_table(chunk):
        return False
    if re.search(r"(?<!\S)\d{1,3}\.\s+[A-Z][^:\n]{2,85}:\s+", chunk.content_markdown):
        return False
    if chunk.section_number.strip().upper() == "FRONT_MATTER":
        has_binding_language = re.search(
            r"\b(?:shall|must|required|mandatory|prohibited|never|verify|record|retain|escalate)\b",
            chunk.content_markdown,
            re.IGNORECASE,
        )
        return not has_binding_language and not chunk.tables
    candidates = (chunk.section_title.strip(), chunk.section_number.strip())
    for value in candidates:
        cleaned = re.sub(r"^(?:(?:section|clause)\s+)?[A-Z]?\d+(?:\.\d+)*[.)]?\s*[:\-\u2013\u2014]?\s*", "", value, flags=re.I)
        if _NON_OPERATIONAL_HEADING_RE.match(cleaned):
            return True
    return False


def _has_embedded_operational_heading(chunk: SectionChunk) -> bool:
    """Detect numbered operational headings embedded in chunks with generic section labels."""
    for line in chunk.content_markdown.splitlines():
        match = _EMBEDDED_NUMBERED_HEADING_RE.match(line)
        if not match:
            continue
        title = re.sub(r"^\s*[:\-\u2013\u2014]+\s*", "", match.group(1)).strip()
        if not _NON_OPERATIONAL_HEADING_RE.match(title):
            return True
    return False


def _has_operational_table(chunk: SectionChunk) -> bool:
    """Keep tables with operational fields from being discarded as generic references."""
    return any(
        _OPERATIONAL_TABLE_SIGNAL_RE.search(" ".join([*table.headers, table.markdown]))
        for table in chunk.tables
    )


def _is_reference_section(section: str, title: str = "") -> bool:
    for value in (section.strip(), title.strip()):
        cleaned = re.sub(r"^(?:(?:section|clause)\s+)?[A-Z]?\d+(?:\.\d+)*[.)]?\s*[:\-\u2013\u2014]?\s*", "", value, flags=re.I)
        if re.match(
            r"^(?:references?(?:\s*(?:&|and)\s*(?:related|supporting|external)?\s*(?:documents?|bibliography|standards?|guidelines?))?(?:\s*[:\-\u2013\u2014].*|\s*)$|"
            r"(?:bibliography|related\s+documents|supporting\s+documents|reference\s+(?:documents?|list))\b)",
            cleaned,
            re.I,
        ):
            return True
    return False


def _annexure_is_grounded(raw_annexure: AnnexureItem, chunk: SectionChunk) -> bool:
    source_text = _build_chunk_normalized_text(chunk)
    annexure_id = _normalize_whitespace_lower(raw_annexure.annexure_id)
    if annexure_id and re.search(rf"(?<![\w-]){re.escape(annexure_id)}(?![\w-])", source_text):
        return True
    title_words = [
        word for word in re.findall(r"[a-z0-9]+", raw_annexure.title.casefold())
        if len(word) > 1 and word not in {"blank", "form", "template", "checklist", "log", "annexure"}
    ]
    title_pattern = r"[^a-z0-9]+".join(re.escape(word) for word in title_words)
    return bool(len(title_words) >= 2 and re.search(title_pattern, source_text, re.I))


def _sanitize_verbatim_limits(
    raw_limits: list[str],
    own_statement: str,
    other_norm_statements: list[str],
    norm_chunk_text: str,
    req_id: str,
    source: SourceCitation,
    warnings: list[ProcessingWarning],
) -> list[str]:
    """Drop verbatim_limits absent from chunk text or borrowed from sibling statements."""
    norm_own = _normalize_whitespace_lower(own_statement)
    kept: list[str] = []
    for limit in raw_limits:
        norm_limit = _normalize_quantitative_grounding(limit)
        normalized_chunk = _normalize_quantitative_grounding(norm_chunk_text)
        in_chunk = bool(norm_limit) and is_technical_limit(limit) and norm_limit in normalized_chunk
        borrowed_from_sibling = (
            bool(norm_limit)
            and norm_limit not in _normalize_quantitative_grounding(norm_own)
            and any(
                norm_limit in _normalize_quantitative_grounding(other)
                for other in other_norm_statements
            )
        )
        if not in_chunk or borrowed_from_sibling:
            warnings.append(
                ProcessingWarning(
                    code="UNGROUNDED_VERBATIM_LIMIT_DROPPED",
                    severity="warning",
                    message=(
                        f"Dropped ungrounded verbatim limit '{limit}' from requirement '{req_id}'."
                    ),
                    source=source,
                )
            )
            continue
        kept.append(limit)
    return kept


def _backfill_verbatim_limits(
    statement: str,
    limits: list[str],
    normalized_chunk_text: str,
) -> list[str]:
    """Add quantitative expressions only when the same expression occurs in source text."""
    result = [value for value in limits if is_technical_limit(value)]
    seen = [_normalize_quantitative_grounding(value) for value in result]
    normalized_source = _normalize_quantitative_grounding(normalized_chunk_text)
    from src.first_stage.source_obligations import QUANTITY_RE

    # Prefer compound-unit expressions from QUANTITY_RE when they extend a shorter match
    # (e.g. '28.3 L/min' over '28.3 L'), while keeping exact _QUANTITATIVE_EXPRESSION_RE
    # spans (e.g. '5-minute' without leading prose qualifier 'minimum').
    qty_matches = list(QUANTITY_RE.finditer(statement))
    for match in _QUANTITATIVE_EXPRESSION_RE.finditer(statement):
        expression = match.group(0).strip()
        for qm in qty_matches:
            if qm.start() < match.start() and qm.end() >= match.end() and statement[match.start() - 1] in "-\u2212":
                # "20 °C" is not the limit of a statement that says "-20 °C" or "-25 to -15 °C".
                expression = qm.group()[re.search(r"[-\u2212]?\d", qm.group()).start():].strip()
                break
            if qm.start() <= match.start() and qm.end() > match.end():
                # Keep compound unit/ratio suffix without pulling extra leading words.
                expression = statement[match.start():qm.end()].strip()
                break
        normalized = _normalize_quantitative_grounding(expression)
        if (
            normalized
            and is_technical_limit(expression)
            and normalized in normalized_source
            and not any(normalized in existing for existing in seen)
        ):
            result.append(expression)
            seen.append(normalized)
    for qm in qty_matches:
        expression = qm.group(0).strip()
        normalized = _normalize_quantitative_grounding(expression)
        if (
            normalized
            and is_technical_limit(expression)
            and normalized in normalized_source
            and not any(
                normalized in existing or existing in normalized
                for existing in seen
            )
        ):
            result.append(expression)
            seen.append(normalized)
    # A unitless number adds no information when the same numeric value is already
    # represented with its unit or symbol (for example, 110 beside 110%).
    filtered: list[str] = []
    for value in result:
        numeric_only = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*", value)
        if numeric_only:
            number = numeric_only.group(1)
            number_pattern = re.compile(rf"(?<![\w.]){re.escape(number)}(?![\w.])")
            if any(
                other != value and number_pattern.search(other)
                for other in result
            ):
                continue
        filtered.append(value)
    return filtered


def _normalize_quantitative_grounding(text: str) -> str:
    """Normalize hyphenated and singular/plural time units for source-grounding checks."""
    normalized = _normalize_whitespace_lower(text)

    def _singularize(match: re.Match[str]) -> str:
        unit = match.group(1).casefold()
        return f" { _TIME_UNIT_SINGULAR[unit] }"

    return _TIME_UNIT_RE.sub(_singularize, normalized)


_MODULE_OWNERSHIP_SIGNALS: dict[ModuleID, re.Pattern[str]] = {
    "M01": re.compile(r"\b(?:equipment|instrument|tool|material|reagent|sample|component|container|containment)\b", re.I),
    "M02": re.compile(r"\b(?:safety|hazard|PPE|gowning|protective|ergonomic|SDS|permit|lift\w*)\b", re.I),
    "M03": re.compile(r"\b(?:before|pre-?work|pre-?check|readiness|calibration|clearance|verify before)\b", re.I),
    "M04": re.compile(r"\b(?:perform|operate|transfer|collect|prepare|clean|mix|recording sequence|step)\b", re.I),
    "M05": _QUANTITATIVE_EXPRESSION_RE,
    "M06": re.compile(r"\b(?:deviation|alarm|out of specification|OOS|escalat|quarantine|hold|corrective|excursion)\b", re.I),
    "M07": re.compile(r"\b(?:record|logbook|documentation|retain|archive|sign-?off|reconcile|form)\b", re.I),
}


def _requirement_ownership_score(requirement: RawExtractedRequirement) -> int:
    return len(_MODULE_OWNERSHIP_SIGNALS[requirement.module_id].findall(requirement.statement))


_CROSS_MODULE_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "before", "by", "for", "from",
    "in", "into", "is", "it", "of", "on", "or", "the", "to", "when", "with",
    "must", "shall", "should", "this", "that", "all", "any", "each",
}
_LEADING_STEP_NUMBER_RE = re.compile(r"^\s*(?:(?:step|item)\s*)?\(?([0-9]+)[.)]\s*", re.I)
_OBLIGATION_ACTION_RE = re.compile(
    r"\b(?:wear|don|use|lift|carry|handle|secure|attach|verify|inspect|check|record|"
    r"retain|archive|review|notify|report|transfer|move|operate|prepare|clean|remove|"
    r"install|maintain|isolate|stop|cease|suspend|hold|quarantine|reject|escalate|"
    r"sign|complete|ensure|confirm|protect|segregate|label|tag|calibrate|monitor|"
    r"document|enter|post|reconcile|dispose)\w*\b", re.I
)


def _normalized_obligation_actions(text: str) -> set[str]:
    """Collapse common inflections so paraphrased copies share action tokens."""
    roots = (
        "complete", "transfer", "operate", "prepare", "remove", "install", "maintain",
        "isolate", "notify", "record", "retain", "archive", "review", "verify", "inspect",
        "check", "monitor", "document", "protect", "segregate", "label", "calibrate",
        "reconcile", "dispose", "quarantine", "escalate", "reject", "suspend", "carry",
        "handle", "secure", "attach", "clean", "cease", "hold", "sign", "ensure",
        "confirm", "report", "move", "stop", "lift", "wear", "don", "use", "enter", "post",
    )
    actions = set()
    for match in _OBLIGATION_ACTION_RE.finditer(text.casefold()):
        word = match.group(0)
        root = next((candidate for candidate in roots if word.startswith(candidate)), word)
        actions.add(root)
    return actions


def _cross_module_duplicate(
    left: RawExtractedRequirement,
    right: RawExtractedRequirement,
) -> bool:
    """Detect a same-chunk paraphrase/subset while preserving distinct numbered steps."""
    left_step = _LEADING_STEP_NUMBER_RE.match(left.statement)
    right_step = _LEADING_STEP_NUMBER_RE.match(right.statement)
    if left_step and right_step and left_step.group(1) != right_step.group(1):
        return False

    left_text = " ".join([left.statement, *left.exceptions])
    right_text = " ".join([right.statement, *right.exceptions])
    left_words = set(re.findall(r"[a-z0-9]+", left_text.casefold())) - _CROSS_MODULE_STOPWORDS
    right_words = set(re.findall(r"[a-z0-9]+", right_text.casefold())) - _CROSS_MODULE_STOPWORDS
    if len(left_words) < 3 or len(right_words) < 3:
        return False
    shared = left_words & right_words
    overlap = len(shared) / min(len(left_words), len(right_words))
    if len(shared) < 3 or overlap < 0.72:
        return False

    left_actions = _normalized_obligation_actions(left_text)
    right_actions = _normalized_obligation_actions(right_text)
    if left_actions != right_actions:
        return False
    return True


def _requirement_detail_score(requirement: RawExtractedRequirement) -> tuple[int, int, int, int]:
    """Prefer numeric fidelity, then fuller text, then the strongest ownership signal."""
    text = " ".join([requirement.statement, *requirement.verbatim_limits, *requirement.exceptions])
    quantitative = {
        _normalize_quantitative_grounding(match.group(0))
        for match in _QUANTITATIVE_EXPRESSION_RE.finditer(text)
    }
    explicit_limits = len({value.casefold() for value in requirement.verbatim_limits})
    detail_tokens = set(re.findall(r"[a-z0-9]+", text.casefold())) - _CROSS_MODULE_STOPWORDS
    return (
        len(quantitative),
        explicit_limits,
        len(detail_tokens),
        _requirement_ownership_score(requirement),
    )


_MODULE_PRIMARY_TIE_ORDER: dict[ModuleID, int] = {
    "M02": 0, "M01": 1, "M04": 2, "M05": 3, "M06": 4, "M07": 5, "M03": 6,
}


def _has_distinct_control_procedure(
    control: RawExtractedRequirement,
    primary: RawExtractedRequirement,
    source_chunk_text: str,
) -> bool:
    """Keep an M06 item when it adds an explicit escalation/deviation action."""
    control_text = " ".join([control.statement, *control.exceptions])
    primary_text = " ".join([primary.statement, *primary.exceptions])
    control_actions = set(_DISTINCT_CONTROL_ACTION_RE.findall(control_text.casefold()))
    primary_actions = set(_DISTINCT_CONTROL_ACTION_RE.findall(primary_text.casefold()))
    source_actions = set(_DISTINCT_CONTROL_ACTION_RE.findall(source_chunk_text.casefold()))
    return bool((control_actions - primary_actions) & source_actions)


def _shares_core_limit_or_action(
    control: RawExtractedRequirement,
    primary: RawExtractedRequirement,
) -> bool:
    """Compare numeric expressions and meaningful action words across module owners."""
    control_limits = {
        _normalize_quantitative_grounding(match.group(0))
        for match in _QUANTITATIVE_EXPRESSION_RE.finditer(control.statement)
    }
    primary_limits = {
        _normalize_quantitative_grounding(match.group(0))
        for match in _QUANTITATIVE_EXPRESSION_RE.finditer(primary.statement)
    }
    if control_limits & primary_limits:
        return True

    ignored = {
        "a", "an", "and", "are", "as", "at", "be", "before", "by", "for", "from",
        "in", "into", "is", "it", "of", "on", "or", "the", "to", "when", "with",
    }
    control_words = set(re.findall(r"[a-z0-9]+", control.statement.casefold())) - ignored
    primary_words = set(re.findall(r"[a-z0-9]+", primary.statement.casefold())) - ignored
    shared_words = control_words & primary_words
    if len(shared_words) < 2:
        return False
    return SequenceMatcher(
        None,
        _normalize_whitespace_lower(control.statement),
        _normalize_whitespace_lower(primary.statement),
    ).ratio() >= 0.55


def _deduplicate_extracted_requirements(
    raw_by_module: dict[
        ModuleID,
        list[tuple[RawExtractedRequirement, SectionChunk, int, _ChunkExtractionContext]],
    ],
) -> None:
    """Collapse overlapping same-citation requirements, preserving one primary module owner."""
    entries = [entry for module_entries in raw_by_module.values() for entry in module_entries]
    kept: list[tuple[RawExtractedRequirement, SectionChunk, int, _ChunkExtractionContext]] = []
    for entry in entries:
        requirement = entry[0]
        source_key = (
            _normalize_whitespace_lower(requirement.source_section),
            requirement.source_page,
        )
        statement = _normalize_whitespace_lower(requirement.statement)
        duplicate_index: int | None = None
        for idx, existing in enumerate(kept):
            other = existing[0]
            other_key = (
                _normalize_whitespace_lower(other.source_section),
                other.source_page,
            )
            same_chunk = entry[1].chunk_id == existing[1].chunk_id
            same_module = requirement.module_id == other.module_id
            if same_module and source_key != other_key:
                continue
            if not same_module and not same_chunk:
                continue
            if statement != _normalize_whitespace_lower(other.statement) and (
                set(requirement.exceptions) != set(other.exceptions)
            ):
                continue
            if (
                requirement.presentation == "table"
                and other.presentation == "table"
                and same_chunk
            ):
                continue
            control_pair = (
                (requirement.module_id == "M06" and other.module_id in {"M01", "M02", "M04"})
                or (other.module_id == "M06" and requirement.module_id in {"M01", "M02", "M04"})
            )
            if control_pair:
                control_req = requirement if requirement.module_id == "M06" else other
                primary_req = other if requirement.module_id == "M06" else requirement
                if _has_distinct_control_procedure(
                    control_req,
                    primary_req,
                    f"{entry[3].norm_chunk_text} {existing[3].norm_chunk_text}",
                ):
                    continue
                if _shares_core_limit_or_action(control_req, primary_req):
                    duplicate_index = idx
                    break
            if not same_module and _cross_module_duplicate(requirement, other):
                duplicate_index = idx
                break
            similarity = SequenceMatcher(
                None, statement, _normalize_whitespace_lower(other.statement)
            ).ratio()
            if same_module and similarity >= 0.82:
                duplicate_index = idx
                break
        if duplicate_index is None:
            kept.append(entry)
            continue

        existing = kept[duplicate_index]
        prior = existing[0]
        primary = existing
        if requirement.module_id != prior.module_id:
            candidate_score = _requirement_detail_score(requirement)
            prior_score = _requirement_detail_score(prior)
            if candidate_score > prior_score or (
                candidate_score == prior_score
                and _MODULE_PRIMARY_TIE_ORDER[requirement.module_id]
                < _MODULE_PRIMARY_TIE_ORDER[prior.module_id]
            ):
                primary = entry
        richer = (
            requirement
            if _requirement_detail_score(requirement) > _requirement_detail_score(prior)
            else prior
        )
        primary_req = primary[0].model_copy(
            update={
                "statement": richer.statement,
                "verbatim_limits": list(dict.fromkeys([*prior.verbatim_limits, *requirement.verbatim_limits])),
                "exceptions": list(dict.fromkeys([*prior.exceptions, *requirement.exceptions])),
            }
        )
        kept[duplicate_index] = (primary_req, *primary[1:])

    for module_id in raw_by_module:
        raw_by_module[module_id] = []
    for entry in kept:
        raw_by_module[entry[0].module_id].append(entry)


def _is_glossary_or_definition_annexure(
    raw_annexure: AnnexureItem,
    chunk: SectionChunk,
) -> bool:
    """Return True if an extracted annexure is an un-designated glossary/definitions section."""
    designation_fields = (
        raw_annexure.annexure_id,
        raw_annexure.title,
        raw_annexure.source.section,
        chunk.section_number,
        chunk.section_title,
    )
    if any(
        re.match(r"^(?:annexure|appendix|attachment|exhibit)\b", field.strip(), re.I)
        or re.search(r"\b(?:blank|controlled)\s+form\b", field, re.I)
        or re.search(r"\b(?:logbook|checklist|log)\s+template\b", field, re.I)
        for field in designation_fields if field
    ):
        return False

    glossary_fields = (
        raw_annexure.annexure_id,
        raw_annexure.title,
        raw_annexure.purpose,
        chunk.section_title,
    )
    return any(_GLOSSARY_DEFINITION_RE.search(field) for field in glossary_fields if field)


def _merge_annexure(
    registry: dict[str, _AnnexureRecord],
    raw_annexure: AnnexureItem,
    chunk: SectionChunk,
    warnings: list[ProcessingWarning],
) -> None:
    """Sanitize and deduplicate an extracted AnnexureItem, preferring dedicated annexure chunks."""
    clean_id = raw_annexure.annexure_id.strip() or raw_annexure.annexure_id
    norm_id = clean_id.upper()
    norm_source = _normalize_citation(
        section=raw_annexure.source.section,
        raw_page=raw_annexure.source.page,
        raw_page_end=raw_annexure.source.page_end,
        chunk=chunk,
        item_label=clean_id,
        warnings=warnings,
    )
    drop_reason: str | None = None
    if chunk.section_number.strip().upper() == "FRONT_MATTER":
        drop_reason = "front-matter content is not an annexure source"
    elif norm_id in {asset_id.upper() for asset_id in chunk.visual_asset_ids}:
        drop_reason = "a parser-generated visual asset ID cannot identify a source annexure"
    elif _SYNTHETIC_SECTION_PREFIX_RE.match(chunk.section_number.strip()) or _SYNTHETIC_SECTION_PREFIX_RE.match(
        raw_annexure.source.section.strip()
    ):
        drop_reason = "synthetic section fragments cannot ground annexures"
    elif _is_reference_section(chunk.section_number, chunk.section_title) or _is_reference_section(
        raw_annexure.source.section
    ):
        drop_reason = "reference and bibliography sections cannot contribute annexures"
    elif raw_annexure.annexure_type == "reference_table" and _EXTERNAL_BIBLIOGRAPHY_RE.search(
        " ".join((raw_annexure.annexure_id, raw_annexure.title, raw_annexure.purpose))
    ):
        drop_reason = "external standards and other SOP bibliography entries cannot be annexures"
    elif not _annexure_is_grounded(raw_annexure, chunk):
        drop_reason = "annexure identifier and title are not grounded in the source chunk"

    if drop_reason:
        warnings.append(
            ProcessingWarning(
                code="UNGROUNDED_ANNEXURE_DROPPED",
                severity="warning",
                message=f"Dropped annexure '{clean_id}': {drop_reason}.",
                source=norm_source,
            )
        )
        return

    if _is_glossary_or_definition_annexure(raw_annexure, chunk):
        warnings.append(
            ProcessingWarning(
                code="NON_ANNEXURE_GLOSSARY_DROPPED",
                severity="info",
                message=(
                    f"Excluded standalone definitions/glossary item '{clean_id}' "
                    f"from annexures (not explicitly designated as an annexure or controlled form)."
                ),
                source=norm_source,
            )
        )
        return
    valid_modules = [
        mid for mid in dict.fromkeys(raw_annexure.related_module_ids) if mid in VALID_MODULE_IDS
    ]

    existing_rec = registry.get(norm_id)
    if existing_rec is None:
        registry[norm_id] = _AnnexureRecord(
            item=AnnexureItem(
                annexure_id=clean_id,
                title=raw_annexure.title,
                annexure_type=raw_annexure.annexure_type,
                purpose=raw_annexure.purpose,
                source=norm_source,
                related_module_ids=valid_modules,
            ),
            from_dedicated_chunk=chunk.is_likely_annexure,
        )
        return

    existing = existing_rec.item
    merged_modules = list(dict.fromkeys([*existing.related_module_ids, *valid_modules]))

    if chunk.is_likely_annexure and not existing_rec.from_dedicated_chunk:
        registry[norm_id] = _AnnexureRecord(
            item=AnnexureItem(
                annexure_id=clean_id,
                title=raw_annexure.title,
                annexure_type=raw_annexure.annexure_type,
                purpose=raw_annexure.purpose,
                source=norm_source,
                related_module_ids=merged_modules,
            ),
            from_dedicated_chunk=True,
        )
        return

    if existing_rec.from_dedicated_chunk and not chunk.is_likely_annexure:
        registry[norm_id] = _AnnexureRecord(
            item=AnnexureItem(
                annexure_id=existing.annexure_id,
                title=existing.title,
                annexure_type=existing.annexure_type,
                purpose=existing.purpose,
                source=existing.source,
                related_module_ids=merged_modules,
            ),
            from_dedicated_chunk=True,
        )
        return

    start_page = min(existing.source.page, norm_source.page)
    end_candidates = [
        p
        for p in (
            existing.source.page,
            existing.source.page_end,
            norm_source.page,
            norm_source.page_end,
        )
        if p is not None
    ]
    end_page = max(end_candidates)
    updated_source = SourceCitation(
        section=existing.source.section,
        page=start_page,
        page_end=end_page if end_page > start_page else existing.source.page_end,
    )
    registry[norm_id] = _AnnexureRecord(
        item=AnnexureItem(
            annexure_id=existing.annexure_id,
            title=existing.title,
            annexure_type=existing.annexure_type,
            purpose=existing.purpose,
            source=updated_source,
            related_module_ids=merged_modules,
        ),
        from_dedicated_chunk=existing_rec.from_dedicated_chunk or chunk.is_likely_annexure,
    )


def map_parsed_sop_to_package(
    parsed_doc: ParsedSOPDocument,
    classification: Classification,
    settings: Settings,
    llm_client: Any = None,
    templates_dir: Path | None = None,
) -> IntermediateJSONPackage:
    """Map a ParsedSOPDocument into a strictly validated IntermediateJSONPackage."""
    client = llm_client if llm_client is not None else create_instructor_client(settings)
    template = load_category_template(classification.subcategory_code, templates_dir)

    header_prompt = (
        f"Source Filename: {parsed_doc.quality_report.source_filename}\n"
        f"Total Pages: {parsed_doc.quality_report.total_pages}\n\n"
        f"=== FRONT MATTER ===\n"
        f"{parsed_doc.front_matter_markdown.strip() or '(Empty front matter)'}"
    )
    header_resp: HeaderExtractionResponse = call_structured_completion(
        client,
        settings=settings,
        response_model=HeaderExtractionResponse,
        messages=[
            {"role": "system", "content": _HEADER_SYSTEM_PROMPT},
            {"role": "user", "content": header_prompt},
        ],
    )

    document_metadata = DocumentMetadata(
        sop_id=header_resp.sop_id,
        title=header_resp.title,
        version=header_resp.version,
        effective_date=header_resp.effective_date,
        department=header_resp.department,
        total_pages=parsed_doc.quality_report.total_pages,
        source_filename=parsed_doc.quality_report.source_filename,
        source_sha256=parsed_doc.quality_report.source_sha256,
    )
    review_status = _build_review_status(header_resp)

    raw_by_module: dict[
        ModuleID,
        list[tuple[RawExtractedRequirement, SectionChunk, int, _ChunkExtractionContext]],
    ] = {mod.module_id: [] for mod in template.modules}
    annexure_registry: dict[str, _AnnexureRecord] = {}
    asset_lookup = {asset.asset_id: asset for asset in parsed_doc.visual_asset_manifest}
    valid_asset_ids = set(asset_lookup.keys())
    mapper_warnings: list[ProcessingWarning] = []

    for chunk in parsed_doc.chunks:
        if not chunk.content_markdown.strip() or _is_heading_only_chunk(chunk):
            continue
        if _is_non_operational_reference_chunk(chunk):
            continue

        if settings.llm_request_interval_seconds > 0:
            time.sleep(settings.llm_request_interval_seconds)

        default_module_id = _infer_chunk_default_module(chunk, template.modules)
        if default_module_id is None:
            chunk_prompt = _build_chunk_prompt(chunk, classification, asset_lookup)
        else:
            chunk_prompt = _build_chunk_prompt(
                chunk,
                classification,
                asset_lookup,
                default_module_id=default_module_id,
            )
        if (
            chunk.is_likely_annexure
            and chunk.section_number.strip().upper() != "FRONT_MATTER"
            and not _SYNTHETIC_SECTION_PREFIX_RE.match(chunk.section_number.strip())
        ):
            annex_resp: ChunkAnnexuresResponse = call_structured_completion(
                client,
                settings=settings,
                response_model=ChunkAnnexuresResponse,
                messages=[
                    {"role": "system", "content": _CHUNK_ANNEXURE_SYSTEM_PROMPT},
                    {"role": "user", "content": chunk_prompt},
                ],
            )
            for annex in annex_resp.annexures:
                _merge_annexure(annexure_registry, annex, chunk, mapper_warnings)
            continue

        req_resp: ChunkRequirementsResponse = call_structured_completion(
            client,
            settings=settings,
            response_model=ChunkRequirementsResponse,
            messages=[
                {"role": "system", "content": _CHUNK_REQUIREMENTS_SYSTEM_PROMPT},
                {"role": "user", "content": chunk_prompt},
            ],
        )
        llm_requirements = list(req_resp.requirements)
        table_requirements: list[RawExtractedRequirement] = []
        if _table_chunk_is_operational(chunk):
            fallback_module = llm_requirements[0].module_id if llm_requirements else None
            table_requirements = _build_table_row_requirements(chunk, fallback_module)
            kept_llm_requirements: list[RawExtractedRequirement] = []
            for raw_req in llm_requirements:
                if _llm_requirement_duplicates_table_row(raw_req, table_requirements):
                    mapper_warnings.append(ProcessingWarning(
                        code="LLM_TABLE_ROW_DUPLICATE_DROPPED",
                        severity="info",
                        message=(
                            f"Dropped LLM requirement '{raw_req.statement}' because a deterministic "
                            "table-row requirement preserves that source content."
                        ),
                        source=SourceCitation(section=chunk.section_number, page=chunk.page_start),
                    ))
                else:
                    kept_llm_requirements.append(raw_req)
            llm_requirements = kept_llm_requirements

        combined_requirements = [*llm_requirements, *table_requirements]
        chunk_ctx = _ChunkExtractionContext(
            norm_chunk_text=_build_chunk_normalized_text(chunk),
            norm_statements=[_normalize_whitespace_lower(r.statement) for r in combined_requirements],
        )
        for req_idx, raw_req in enumerate(combined_requirements):
            raw_by_module[raw_req.module_id].append((raw_req, chunk, req_idx, chunk_ctx))
        for annex in req_resp.annexures:
            _merge_annexure(annexure_registry, annex, chunk, mapper_warnings)

    _filter_fabricated_m06_requirements(raw_by_module, mapper_warnings)
    _deduplicate_extracted_requirements(raw_by_module)

    assembled_modules: list[T05Module] = []
    for template_mod in template.modules:
        mod_id = template_mod.module_id
        sanitized_reqs: list[RequirementItem] = []

        for idx, (raw_req, origin_chunk, req_idx, chunk_ctx) in enumerate(
            raw_by_module[mod_id], start=1
        ):
            req_id = f"{mod_id}-REQ-{idx:03d}"
            snapped_page = _snap_statement_page(
                raw_req.statement,
                origin_chunk,
                min(max(raw_req.source_page, origin_chunk.page_start), origin_chunk.page_end),
            )
            norm_source = _normalize_citation(
                section=raw_req.source_section,
                raw_page=snapped_page,
                raw_page_end=raw_req.source_page_end,
                chunk=origin_chunk,
                item_label=req_id,
                warnings=mapper_warnings,
                requirement=raw_req,
            )
            other_norm_statements = [
                stmt for i, stmt in enumerate(chunk_ctx.norm_statements) if i != req_idx
            ]
            grounded_limits = _sanitize_verbatim_limits(
                raw_limits=raw_req.verbatim_limits,
                own_statement=raw_req.statement,
                other_norm_statements=other_norm_statements,
                norm_chunk_text=chunk_ctx.norm_chunk_text,
                req_id=req_id,
                source=norm_source,
                warnings=mapper_warnings,
            )
            grounded_limits = _backfill_verbatim_limits(
                raw_req.statement, grounded_limits, chunk_ctx.norm_chunk_text
            )
            deduped_assets = list(dict.fromkeys(raw_req.visual_asset_ids))
            kept_assets = [vid for vid in deduped_assets if vid in valid_asset_ids]
            dropped_assets = [vid for vid in deduped_assets if vid not in valid_asset_ids]

            if dropped_assets:
                mapper_warnings.append(
                    ProcessingWarning(
                        code="UNKNOWN_VISUAL_ASSET_DROPPED",
                        severity="warning",
                        message=(
                            f"Dropped unknown visual_asset_ids {dropped_assets} "
                            f"from requirement '{req_id}'."
                        ),
                        source=norm_source,
                    )
                )

            sanitized_reqs.append(
                RequirementItem(
                    req_id=req_id,
                    group_label=raw_req.group_label,
                    statement=raw_req.statement,
                    verbatim_limits=grounded_limits,
                    exceptions=raw_req.exceptions,
                    source=norm_source,
                    presentation=raw_req.presentation,
                    visual_asset_ids=kept_assets,
                    eligibility=RequirementEligibility(
                        include_in_ppt=raw_req.include_in_ppt,
                        reason=raw_req.exclusion_reason,
                    ),
                )
            )

        assembled_modules.append(
            T05Module(
                module_id=mod_id,
                module_key=template_mod.module_key,
                module_title=template_mod.module_title,
                requirements=sanitized_reqs,
            )
        )

    provenance = ExtractionProvenance(
        parser=settings.ingestion_provider,
        extracted_at=datetime.now(timezone.utc).isoformat(),
        extractor_version="1.2.0",
        model_id=settings.llm_model,
    )

    package = IntermediateJSONPackage(
        schema_version="1.2.0",
        document_metadata=document_metadata,
        extraction_provenance=provenance,
        classification=classification,
        review_status=review_status,
        modules=assembled_modules,
        annexures=[rec.item for rec in annexure_registry.values()],
        visual_asset_manifest=parsed_doc.visual_asset_manifest,
        warnings=[*parsed_doc.warnings, *mapper_warnings],
    )
    return reconcile_source_requirements(parsed_doc, package)


def reconcile_source_requirements(
    parsed_doc: ParsedSOPDocument,
    package: IntermediateJSONPackage,
    *,
    recover_tables: bool = False,
) -> IntermediateJSONPackage:
    """Keep bounded source clauses verbatim and restore their page and section citations."""
    if parsed_doc.quality_report.source_sha256 != package.document_metadata.source_sha256:
        raise ValueError("Cannot reconcile requirements against a different source PDF revision.")
    modules = {module.module_id: list(module.requirements) for module in package.modules}

    def add(module_id: ModuleID, requirement: RequirementItem) -> None:
        items = modules[module_id]
        sequence = max(
            (int(m[1]) for item in items if (m := re.search(r"-REQ-(\d+)$", item.req_id))),
            default=0,
        )
        items.append(requirement.model_copy(update={"req_id": f"{module_id}-REQ-{sequence + 1:03d}"}))

    for chunk in parsed_doc.chunks:
        if (_is_reference_section(chunk.section_number, chunk.section_title)
                and _is_non_operational_reference_chunk(chunk) and not chunk.tables):
            key = section_key(chunk.section_number)
            for page, text in page_texts(chunk):
                text = re.sub(
                    rf"^{re.escape(chunk.section_number)}\s+(?:[—–-]\s*)?{re.escape(chunk.section_title)}\s*:\s*",
                    "", text, count=1, flags=re.I,
                ).strip()
                if not text or any(
                    section_key(req.source.section) == key
                    and req.source.page <= page <= (req.source.page_end or req.source.page)
                    and normalized_text(text) in normalized_text(req.statement)
                    for items in modules.values() for req in items
                ):
                    continue
                add("M01", RequirementItem(
                    req_id="pending", group_label="Source references", statement=text,
                    verbatim_limits=[], exceptions=[],
                    source=SourceCitation(section=f"{chunk.section_number} — {chunk.section_title}", page=page),
                    presentation="checklist", visual_asset_ids=[],
                    eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
                ))
        for page, term, definition in definition_entries(chunk):
            key = section_key(chunk.section_number)
            if any(section_key(req.source.section) == key and req.source.page == page
                   and normalized_text(term) in normalized_text(f"{req.group_label} {req.statement}")
                   and normalized_text(definition) in normalized_text(req.statement)
                   for req in modules["M01"]):
                continue
            add("M01", RequirementItem(
                req_id="pending", group_label=term, statement=definition, verbatim_limits=[], exceptions=[],
                source=SourceCitation(section=f"{chunk.section_number} — {chunk.section_title}", page=page),
                presentation="checklist", visual_asset_ids=[],
                eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
            ))
        if recover_tables and _table_chunk_is_operational(chunk):
            for raw in _build_table_row_requirements(chunk):
                existing = any(
                    section_key(item.source.section) == section_key(chunk.section_number)
                    and normalized_text(item.statement) == normalized_text(raw.statement)
                    for items in modules.values() for item in items
                )
                if existing:
                    continue
                add(raw.module_id, RequirementItem(
                    req_id="pending", group_label=raw.group_label, statement=raw.statement,
                    verbatim_limits=raw.verbatim_limits, exceptions=raw.exceptions,
                    source=SourceCitation(section=f"{chunk.section_number} — {chunk.section_title}",
                                          page=raw.source_page),
                    presentation=raw.presentation, visual_asset_ids=raw.visual_asset_ids,
                    eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
                ))

        for obligation in source_obligations(chunk):
            source = SourceCitation(section=obligation.section, page=obligation.page)
            key = section_key(obligation.section)
            candidates = []
            for module_id, items in modules.items():
                for index, req in enumerate(items):
                    if not req.source.page <= source.page <= (req.source.page_end or req.source.page):
                        continue
                    score = obligation_similarity(obligation.text, req.statement)
                    if score >= 0.62:
                        candidates.append((score, section_key(req.source.section) == key, module_id, index, req))
            candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
            limits = list(dict.fromkeys(match.group().strip() for match in QUANTITY_RE.finditer(obligation.text)))
            if candidates:
                score, same_section, module_id, index, req = candidates[0]
                if not req.eligibility.include_in_ppt:
                    continue
                if (score >= 0.75 or (same_section and score >= 0.67)) and (
                    len(req.statement) <= len(obligation.text) + 45
                ) and (
                    quantities(req.statement) <= quantities(obligation.text)
                    or normalized_text(req.statement) == normalized_text(obligation.text)
                ):
                    # Retain separately extracted exceptions and limits. The original
                    # mandatory statement and citation are recovered from the source.
                    modules[module_id][index] = req.model_copy(update={
                        "statement": obligation.text, "source": source,
                        "verbatim_limits": list(dict.fromkeys([*limits, *req.verbatim_limits])),
                    })
                    continue
            owner = _infer_chunk_default_module(chunk, package.modules)
            if obligation.is_step:
                owner = "M04"
            owner = owner or "M05"
            add(owner, RequirementItem(
                req_id="pending", group_label=obligation.label, statement=obligation.text,
                verbatim_limits=limits, exceptions=[], source=source,
                presentation="step_sequence" if obligation.is_step else "checklist",
                visual_asset_ids=list(chunk.visual_asset_ids),
                eligibility=RequirementEligibility(include_in_ppt=True, reason=None),
            ))
    return IntermediateJSONPackage.model_validate({
        **package.model_dump(),
        "modules": [
            module.model_copy(update={"requirements": modules[module.module_id]}).model_dump()
            for module in package.modules
        ],
    })
