"""Deterministic elastic slide-splitting paginator (max 5 requirements per slide)."""

from collections import Counter
from math import ceil
import re
from typing import Any, Literal, TypeVar

from pydantic import Field

from src.core.requirement_text import (
    is_reference_heading as _is_reference_heading,
    is_standalone_reference_requirement as _is_standalone_reference_req,
    parse_table_fields as _parse_table_fields,
)
from src.core.schemas import (
    AnnexureItem,
    IntermediateJSONPackage,
    ModuleID,
    ModuleKey,
    PresentationHint,
    RequirementItem,
    SourceCitation,
    StrictContractModel,
    VisualAsset,
)
from src.prompt_engine.eligibility import EligibilityDecision

T = TypeVar("T")
SlideArchetype = Literal[
    "two_column_scope",
    "data_table",
    "warning_plus_controls",
    "numbered_steps",
    "role_grid",
    "escalation_cards",
    "compliance_checklist",
]


class ModuleSlide(StrictContractModel):
    """Single paginated module slide (max `max_requirements_per_slide` items)."""

    slide_number: int
    slide_title: str
    module_id: ModuleID
    module_key: ModuleKey
    part_index: int
    total_parts: int
    part_indicator: str
    group_labels: list[str]
    primary_presentation_hint: PresentationHint
    visual_asset_refs: list[str]
    requirements: list[RequirementItem]
    slide_archetype: SlideArchetype = "compliance_checklist"
    footer_citation: str = ""
    slide_kind: str = ""
    layout_directive: str = ""
    visual_guidance: str = ""
    teaching_points: list[Any] = Field(default_factory=list)


class AnnexureSlide(StrictContractModel):
    """Single paginated annexure index slide."""

    slide_number: int
    slide_title: str
    part_index: int
    total_parts: int
    part_indicator: str
    annexures: list[AnnexureItem]
    footer_citation: str = ""


class SlidePlan(StrictContractModel):
    """Complete deterministic slide-by-slide plan derived from IntermediateJSONPackage."""

    total_slides: int
    watermark_banner: str
    module_slides: list[ModuleSlide]
    annexure_slides: list[AnnexureSlide]
    relocated_audit_requirements: list[RequirementItem] = Field(default_factory=list)


def _chunk_items(items: list[T], chunk_size: int) -> list[list[T]]:
    """Split a non-empty list into contiguous chunks of at most `chunk_size`."""
    return [items[i : i + chunk_size] for i in range(0, len(items), chunk_size)]


def _classify_requirement_archetype(
    module_id: ModuleID,
    req: RequirementItem,
) -> SlideArchetype:
    """Choose a deterministic presentation archetype from contract fields."""
    fields = _parse_table_fields(req.statement) if req.presentation == "table" else []
    if fields:
        return "data_table"

    scope_context = f"{req.group_label} {req.source.section}"
    if module_id == "M01" and re.search(r"\b(?:purpose|scope|applicability)\b", scope_context, re.I):
        return "two_column_scope"
    if module_id == "M02":
        return "warning_plus_controls"
    if module_id in {"M03", "M04"}:
        return "numbered_steps"
    if module_id == "M07" and re.search(r"\b(?:responsibilit\w*|roles?)\b", scope_context, re.I):
        return "role_grid"
    if module_id == "M06":
        return "escalation_cards"
    return "compliance_checklist"


def _requirement_char_count(req: RequirementItem) -> int:
    """Estimate visible text size without dropping any source content."""
    citation = f"{req.source.section} | {_format_page_citation(req.source)}"
    return len(" ".join((req.group_label, req.statement, *req.verbatim_limits, *req.exceptions, citation)))


def _format_page_citation(source: SourceCitation) -> str:
    page = source.page
    page_end = source.page_end
    if page_end is None or page_end == page:
        return f"p. {page}"
    return f"p. {page}-{page_end}"


def _paginate_requirements(
    requirements: list[RequirementItem],
    max_requirements_per_slide: int,
    max_chars_per_slide: int,
) -> list[list[RequirementItem]]:
    """Greedily paginate one archetype bucket by item count and visible text size."""
    chunks: list[list[RequirementItem]] = []
    current: list[RequirementItem] = []
    current_chars = 0
    for req in requirements:
        req_chars = _requirement_char_count(req)
        if current and (
            len(current) >= max_requirements_per_slide
            or current_chars + req_chars > max_chars_per_slide
        ):
            chunks.append(current)
            current = []
            current_chars = 0
        current.append(req)
        current_chars += req_chars
    if current:
        chunks.append(current)
    return chunks


def _aggregate_footer_citation(items: list[RequirementItem] | list[AnnexureItem]) -> str:
    citations = list(dict.fromkeys(
        f"{item.source.section} | {_format_page_citation(item.source)}" for item in items
    ))
    return "; ".join(citations)


def _group_preserving_order(requirements: list[RequirementItem]) -> list[RequirementItem]:
    """Group requirements by `group_label` preserving first-appearance SOP order."""
    grouped: dict[str, list[RequirementItem]] = {}
    for req in requirements:
        grouped.setdefault(req.group_label, []).append(req)
    return [req for bucket in grouped.values() for req in bucket]


def _select_primary_presentation_hint(requirements: list[RequirementItem]) -> PresentationHint:
    """Return the most frequent presentation hint, breaking ties by first occurrence."""
    counts = Counter(req.presentation for req in requirements)
    max_count = max(counts.values())
    for req in requirements:
        if counts[req.presentation] == max_count:
            return req.presentation
    return requirements[0].presentation


def _format_visual_asset_refs(
    requirements: list[RequirementItem],
    asset_lookup: dict[str, VisualAsset],
) -> list[str]:
    """Resolve and format unique visual asset references for a slide slice."""
    seen: set[str] = set()
    refs: list[str] = []
    for req in requirements:
        for asset_id in req.visual_asset_ids:
            if asset_id in seen:
                continue
            seen.add(asset_id)
            asset = asset_lookup[asset_id]
            base = f"{asset.asset_id} ({asset.asset_type}): {asset.caption}"
            refs.append(f"{base} [file: {asset.file_ref}]" if asset.file_ref else base)
    return refs


def build_slide_plan(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    max_requirements_per_slide: int = 5,
    max_annexures_per_slide: int = 5,
    max_chars_per_slide: int = 1600,
) -> SlidePlan:
    """Build a deterministic slide plan with elastic splitting and zero data loss."""
    if not eligibility.allowed:
        raise ValueError("Cannot build SlidePlan when eligibility.allowed is False.")
    if max_requirements_per_slide < 1:
        raise ValueError("max_requirements_per_slide must be >= 1.")
    if max_annexures_per_slide < 1:
        raise ValueError("max_annexures_per_slide must be >= 1.")
    if max_chars_per_slide < 1:
        raise ValueError("max_chars_per_slide must be >= 1.")

    asset_lookup = {asset.asset_id: asset for asset in package.visual_asset_manifest}
    module_slides: list[ModuleSlide] = []
    deferred_reference_items: list[tuple[ModuleID, ModuleKey, RequirementItem]] = []
    annexure_slides: list[AnnexureSlide] = []
    next_slide_number = 2  # Slide 1 is always Title & Document Control.

    for module in package.modules:
        raw_eligible = eligibility.eligible_requirements_by_module.get(module.module_id, [])
        if not raw_eligible:
            continue

        # Defer standalone reference/bibliography items past all core operational modules
        # regardless of which source section number or module they originated from.
        eligible_reqs: list[RequirementItem] = []
        for req in raw_eligible:
            if _is_standalone_reference_req(req.source.section, req.group_label):
                deferred_reference_items.append((module.module_id, module.module_key, req))
            else:
                eligible_reqs.append(req)
        if not eligible_reqs:
            continue

        ordered_reqs = _group_preserving_order(eligible_reqs)
        archetype_runs: list[tuple[SlideArchetype, list[RequirementItem]]] = []
        for req in ordered_reqs:
            archetype = _classify_requirement_archetype(module.module_id, req)
            if not archetype_runs or archetype_runs[-1][0] != archetype:
                archetype_runs.append((archetype, []))
            archetype_runs[-1][1].append(req)
        chunks_with_archetypes: list[tuple[SlideArchetype, list[RequirementItem]]] = []
        for archetype, bucket in archetype_runs:
            chunks_with_archetypes.extend(
                (archetype, chunk)
                for chunk in _paginate_requirements(
                    bucket, max_requirements_per_slide, max_chars_per_slide
                )
            )
        total_parts = len(chunks_with_archetypes)

        for part_index, (archetype, chunk) in enumerate(chunks_with_archetypes, start=1):
            if total_parts == 1:
                slide_title = f"{module.module_id}: {module.module_title}"
                part_indicator = "Single Slide"
            else:
                slide_title = f"{module.module_id}: {module.module_title} (Part {part_index} of {total_parts})"
                part_indicator = f"Part {part_index} of {total_parts}"

            group_labels = list(dict.fromkeys(req.group_label for req in chunk))
            module_slides.append(
                ModuleSlide(
                    slide_number=next_slide_number,
                    slide_title=slide_title,
                    module_id=module.module_id,
                    module_key=module.module_key,
                    part_index=part_index,
                    total_parts=total_parts,
                    part_indicator=part_indicator,
                    group_labels=group_labels,
                    primary_presentation_hint=_select_primary_presentation_hint(chunk),
                    visual_asset_refs=_format_visual_asset_refs(chunk, asset_lookup),
                    requirements=chunk,
                    slide_archetype=archetype,
                    footer_citation=_aggregate_footer_citation(chunk),
                )
            )
            next_slide_number += 1

    # Emit standalone reference/bibliography slides strictly after core operational modules
    # and before Annexures & Reference Forms, preserving full req_id and source traceability.
    if deferred_reference_items:
        ref_reqs = [item[2] for item in deferred_reference_items]
        ref_mod_id, ref_mod_key = deferred_reference_items[0][0], deferred_reference_items[0][1]
        ref_chunks = _paginate_requirements(
            ref_reqs, max_requirements_per_slide, max_chars_per_slide
        )
        total_ref_parts = len(ref_chunks)
        for part_index, chunk in enumerate(ref_chunks, start=1):
            if total_ref_parts == 1:
                slide_title = "References & Related Documents"
                part_indicator = "Single Slide"
            else:
                slide_title = f"References & Related Documents (Part {part_index} of {total_ref_parts})"
                part_indicator = f"Part {part_index} of {total_ref_parts}"
            module_slides.append(
                ModuleSlide(
                    slide_number=next_slide_number,
                    slide_title=slide_title,
                    module_id=ref_mod_id,
                    module_key=ref_mod_key,
                    part_index=part_index,
                    total_parts=total_ref_parts,
                    part_indicator=part_indicator,
                    group_labels=list(dict.fromkeys(req.group_label for req in chunk)),
                    primary_presentation_hint=_select_primary_presentation_hint(chunk),
                    visual_asset_refs=_format_visual_asset_refs(chunk, asset_lookup),
                    requirements=chunk,
                    slide_archetype="compliance_checklist",
                    footer_citation=_aggregate_footer_citation(chunk),
                    slide_kind="references",
                )
            )
            next_slide_number += 1

    if package.annexures:
        annex_chunks = _chunk_items(package.annexures, max_annexures_per_slide)
        total_annex_parts = len(annex_chunks)
        for part_index, chunk in enumerate(annex_chunks, start=1):
            if total_annex_parts == 1:
                slide_title = "Annexures & Reference Forms"
                part_indicator = "Single Slide"
            else:
                slide_title = f"Annexures & Reference Forms (Part {part_index} of {total_annex_parts})"
                part_indicator = f"Part {part_index} of {total_annex_parts}"

            annexure_slides.append(
                AnnexureSlide(
                    slide_number=next_slide_number,
                    slide_title=slide_title,
                    part_index=part_index,
                    total_parts=total_annex_parts,
                    part_indicator=part_indicator,
                    annexures=chunk,
                    footer_citation=_aggregate_footer_citation(chunk),
                )
            )
            next_slide_number += 1

    total_slides = 1 + len(module_slides) + len(annexure_slides)
    return SlidePlan(
        total_slides=total_slides,
        watermark_banner=eligibility.watermark_banner,
        module_slides=module_slides,
        annexure_slides=annexure_slides,
    )


_PURPOSE_SCOPE_RE = re.compile(
    r"\b(?:purpose|objectives?|scope|applicabilit\w*|introduction|background)\b",
    re.I,
)
_PURPOSE_ONLY_RE = re.compile(r"\b(?:purpose|objectives?)\b", re.I)
_SCOPE_ONLY_RE = re.compile(r"\b(?:scope|applicabilit\w*)\b", re.I)
_ROLE_RE = re.compile(
    r"\b(?:responsibilit\w*|roles?|role\s+assignments?|accountabilit\w*)\b",
    re.I,
)
_DEFINITION_RE = re.compile(
    r"\b(?:definitions?|abbreviations?|glossary|terminology|acronyms?)\b",
    re.I,
)
_REFERENCE_RE = re.compile(
    r"^(?:(?:Section|Clause)\s+)?(?:[A-Z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)*[.)]?)?\s*"
    r"(?:references?(?:\s*(?:&|and)\s*(?:related|supporting|external)?\s*(?:documents?|bibliography|standards?|guidelines?))?"
    r"|bibliography|related\s+documents|supporting\s+documents|reference\s+(?:documents?|list))(?:\s*[:\-\u2013\u2014].*)?$",
    re.I,
)
_INSPECTION_VERIFICATION_RE = re.compile(
    r"\b(?:in-?process\s+inspection|inspection\s+and\s+verification|"
    r"post-?\w+\s+verification|quality\s+verification)\b",
    re.I,
)
_FREQUENCY_SCHEDULE_RE = re.compile(
    r"\b(?:frequenc\w*|schedule|interval|grace\s+window|timeline|holding\s+time)\b",
    re.I,
)
_SECTION_PREFIX_STRIP_RE = re.compile(
    r"^(?:(?:Section|Clause)\s+)?(?:[A-Z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)*[.)]?)\s*(?:[:\-\u2013\u2014]\s*|\s+)?",
    re.I,
)
_SECTION_NUMBER_TOKEN_RE = re.compile(
    r"^(?:(?:Section|Clause)\s+)?([A-Z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)*)\b",
    re.I,
)

_TRAINING_TOPIC_ORDER: tuple[str, ...] = (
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
)


def _strip_section_number(section: str) -> str:
    """Return the descriptive heading after any leading section number, or empty if bare."""
    return _SECTION_PREFIX_STRIP_RE.sub("", " ".join(section.split())).strip()


def _section_identity(section: str) -> str:
    """Normalize section number/title to preserve natural SOP subsection boundaries."""
    match = _SECTION_NUMBER_TOKEN_RE.match(section.strip())
    if match:
        return match.group(1).casefold()
    stripped = _strip_section_number(section)
    return (stripped or " ".join(section.split())).strip().casefold()


def _classify_training_topic(module_id: ModuleID, req: RequirementItem) -> str:
    """Assign each requirement to its logical 13-stage training presentation topic."""
    section = req.source.section
    label = req.group_label
    combined = f"{section} {label}"

    if _is_standalone_reference_req(section, label) or _REFERENCE_RE.fullmatch(section.strip()):
        return "references"
    if _DEFINITION_RE.search(section) or (module_id == "M01" and _DEFINITION_RE.search(label)):
        return "definitions"
    if _ROLE_RE.search(section) or _ROLE_RE.search(label):
        return "roles"
    if module_id == "M01" and _PURPOSE_SCOPE_RE.search(combined) and not _parse_table_fields(req.statement):
        return "purpose_scope"
    if module_id == "M01":
        return "equipment"
    if module_id == "M02":
        return "safety"
    if module_id == "M03":
        return "pre_checks"
    if module_id == "M04":
        return "procedures"
    if module_id == "M05":
        return "parameters"
    if module_id == "M06":
        return "exceptions_escalation"
    if _INSPECTION_VERIFICATION_RE.search(section) and not _parse_table_fields(req.statement):
        return "inspection_verification"
    return "documentation_records"


def _effective_text_metrics(req: RequirementItem) -> tuple[int, int, int]:
    """Return (word_count, display_char_count, table_columns) without inflated table labels."""
    fields = _parse_table_fields(req.statement) if req.presentation == "table" else []
    extras = [*req.verbatim_limits, *req.exceptions]
    extra_words = sum(len(v.split()) for v in extras)
    extra_chars = sum(len(v) for v in extras)
    if fields:
        cell_words = sum(len(value.split()) for _, value in fields)
        cell_chars = sum(len(value) for _, value in fields)
        return cell_words + extra_words, cell_chars + extra_chars, len(fields)
    words = len(req.statement.split()) + len(req.group_label.split()) + extra_words
    chars = len(req.statement) + len(req.group_label) + extra_chars
    return words, chars, 0


def _topic_layout_spec(
    topic_kind: str,
    requirements: list[RequirementItem],
) -> tuple[SlideArchetype, PresentationHint, str, str]:
    """Return consistent (slide_archetype, primary_hint, layout_directive, visual_guidance)."""
    has_table = any(_parse_table_fields(req.statement) for req in requirements)
    all_timeline = all(req.presentation == "timeline_sla" for req in requirements)
    has_freq_context = any(
        _FREQUENCY_SCHEDULE_RE.search(f"{req.source.section} {req.group_label} {req.statement}")
        for req in requirements
    )

    if topic_kind == "purpose_scope":
        return (
            "two_column_scope",
            "checklist",
            "Two-Column Scope & Applicability Layout",
            "Render a balanced two-column layout separating Purpose/Applicability on the left from Scope/Explicit Exclusions on the right.",
        )
    if topic_kind == "roles":
        return (
            "role_grid",
            "table",
            "Responsibility Matrix / Role Cards",
            "Render each role and its exact responsibilities cleanly in a structured responsibility matrix or aligned role cards.",
        )
    if topic_kind == "definitions":
        return (
            "compliance_checklist",
            "table",
            "Structured Term & Definition Table",
            "Render a clean two-column Term / Definition table so operators can scan terminology quickly.",
        )
    if topic_kind == "equipment":
        if has_table:
            return (
                "data_table",
                "table",
                "Structured Equipment & Materials Table",
                "Render any governing mandate above the table and display all equipment, specifications, and control requirements in an aligned table.",
            )
        return (
            "compliance_checklist",
            "checklist",
            "Equipment & Materials Specification List",
            "Render approved equipment, tools, and materials as clear scannable specification blocks.",
        )
    if topic_kind == "safety":
        return (
            "warning_plus_controls",
            "warning_callout",
            "Safety Warning Cards",
            "Render safety mandates, LOTO controls, permits, and PPE requirements as high-contrast warning callout cards using amber/red accents.",
        )
    if topic_kind == "pre_checks":
        return (
            "compliance_checklist",
            "checklist",
            "Pre-Operation Verification Checklist",
            "Render pre-operation readiness items as a clean read-only verification checklist with clear check indicators.",
        )
    if topic_kind == "procedures":
        return (
            "numbered_steps",
            "step_sequence",
            "Numbered Step Sequence / Process Flow",
            "Render ordered execution steps sequentially as numbered step cards or a linear process flow preserving exact step order and sub-actions.",
        )
    if topic_kind == "parameters":
        if has_table:
            label = (
                "Technical Parameter & Frequency Table"
                if has_freq_context
                else "Critical Parameters & Acceptance Criteria Table"
            )
            return (
                "data_table",
                "table",
                label,
                "Render any governing rule above the table and present parameters, frequencies, tolerances, and escalation triggers in a full-width aligned table.",
            )
        if all_timeline:
            return (
                "compliance_checklist",
                "timeline_sla",
                "Schedule / Timeline & Intervals",
                "Render intervals, frequencies, and grace windows along a clear visual timeline with exact quantitative tolerances.",
            )
        return (
            "compliance_checklist",
            "table",
            "Acceptance Criteria & Parameters Summary",
            "Present quantitative limits and acceptance criteria in clearly highlighted callout blocks or a structured parameter grid.",
        )
    if topic_kind == "inspection_verification":
        return (
            "compliance_checklist",
            "checklist",
            "Inspection & Verification Checklist",
            "Render inspection checkpoints and acceptance criteria as structured verification cards.",
        )
    if topic_kind == "exceptions_escalation":
        return (
            "escalation_cards",
            "decision_flowchart",
            "Conditional Escalation Cards / Decision Flow",
            "Render conditional triggers, hold/tag actions, and escalation paths as clear If -> Then -> Escalate cards or a clean decision flow.",
        )
    if topic_kind == "documentation_records":
        return (
            "compliance_checklist",
            "table",
            "Documentation & Records Table",
            "Render required forms, logbooks, review SLAs, and retention rules in a clean records table or structured compliance cards.",
        )
    return (
        "compliance_checklist",
        "checklist",
        "Structured Reference List",
        "Render referenced regulations, guidelines, and related SOP documents as a clean structured reference list.",
    )


def _topic_capacity(
    topic_kind: str,
    requirements: list[RequirementItem],
    max_requirements_per_slide: int,
) -> tuple[int, int, int]:
    """Return (max_items, max_words, max_chars) tuned to layout readability."""
    cols = max((_effective_text_metrics(req)[2] for req in requirements), default=0)
    if cols >= 4:
        return min(max_requirements_per_slide, 4), 135, 950
    if cols in (2, 3):
        return min(max_requirements_per_slide, 5), 165, 1150
    if topic_kind == "procedures":
        return min(max_requirements_per_slide, 4), 160, 1150
    if topic_kind == "exceptions_escalation":
        return min(max_requirements_per_slide, 4), 155, 1050
    if topic_kind == "safety":
        return min(max_requirements_per_slide, 5), 175, 1250
    if topic_kind in {"roles", "definitions"}:
        return min(max_requirements_per_slide, 5), 170, 1200
    if topic_kind == "references":
        return min(max_requirements_per_slide, 5), 180, 1300
    return min(max_requirements_per_slide, 5), 165, 1150


def _paginate_balanced(
    items: list[RequirementItem],
    max_items: int,
    max_words: int,
    max_chars: int,
    *,
    lead_in: RequirementItem | None = None,
) -> list[list[RequirementItem]]:
    """Split items across balanced slides avoiding 1-item orphan tails while obeying hard caps."""
    if not items:
        return [[lead_in]] if lead_in is not None else []

    lead_words, lead_chars, _ = _effective_text_metrics(lead_in) if lead_in is not None else (0, 0, 0)
    effective_first_max = max(1, max_items - (1 if lead_in is not None else 0))

    greedy: list[list[RequirementItem]] = []
    current: list[RequirementItem] = []
    cur_words = lead_words
    cur_chars = lead_chars
    for req in items:
        req_words, req_chars, _ = _effective_text_metrics(req)
        item_cap = effective_first_max if not greedy else max_items
        if current and (
            len(current) >= item_cap
            or cur_words + req_words > max_words
            or cur_chars + req_chars > max_chars
        ):
            greedy.append(current)
            current = []
            cur_words = 0
            cur_chars = 0
        current.append(req)
        cur_words += req_words
        cur_chars += req_chars
    if current:
        greedy.append(current)

    chunk_count = len(greedy)
    if chunk_count >= 2 and len(greedy[-1]) == 1 and len(items) >= chunk_count * 2:
        # Rebalance items evenly across `chunk_count` slides when a greedy split leaves a 1-item orphan,
        # verifying every balanced slice still fits hard item/word/char limits.
        total = len(items)
        base, rem = divmod(total, chunk_count)
        balanced: list[list[RequirementItem]] = []
        cursor = 0
        valid = True
        for idx in range(chunk_count):
            size = base + (1 if idx < rem else 0)
            slice_items = items[cursor : cursor + size]
            cursor += size
            slice_cap = effective_first_max if idx == 0 else max_items
            slice_words = sum(_effective_text_metrics(r)[0] for r in slice_items) + (lead_words if idx == 0 else 0)
            slice_chars = sum(_effective_text_metrics(r)[1] for r in slice_items) + (lead_chars if idx == 0 else 0)
            if len(slice_items) > slice_cap or slice_words > max_words * 1.15 or slice_chars > max_chars * 1.15:
                valid = False
                break
            balanced.append(slice_items)
        if valid:
            greedy = balanced

    if lead_in is not None:
        greedy[0] = [lead_in, *greedy[0]]
    return greedy


def _derive_topic_base_title(
    topic_kind: str,
    requirements: list[RequirementItem],
    module_title_by_id: dict[ModuleID, str],
) -> str:
    """Generate an accurate, content-grounded slide title independent of parent module defaults."""
    if topic_kind == "purpose_scope":
        text = " ".join(f"{r.source.section} {r.group_label}" for r in requirements)
        has_purpose = bool(_PURPOSE_ONLY_RE.search(text))
        has_scope = bool(_SCOPE_ONLY_RE.search(text))
        if has_purpose and has_scope:
            return "Purpose & Scope"
        if has_purpose:
            return "Purpose & Objectives"
        if has_scope:
            return "Scope & Applicability"
        return "Purpose & Scope"
    if topic_kind == "roles":
        return "Roles & Responsibilities"
    if topic_kind == "definitions":
        sections = list(dict.fromkeys(_strip_section_number(r.source.section) for r in requirements))
        if len(sections) == 1 and _DEFINITION_RE.search(sections[0]):
            return sections[0]
        return "Definitions & Abbreviations"
    if topic_kind == "references":
        return "References & Related Documents"

    clean_sections = list(
        dict.fromkeys(
            heading
            for r in requirements
            if (heading := _strip_section_number(r.source.section))
        )
    )
    # Use the predominant single descriptive section heading whenever present.
    if clean_sections:
        if len(clean_sections) == 1 and len(clean_sections[0]) <= 85:
            return clean_sections[0]
        # Prefer the longest/most specific heading if shared by majority of requirements.
        sec_counts = Counter(
            heading
            for r in requirements
            if (heading := _strip_section_number(r.source.section))
        )
        top_heading, top_count = sec_counts.most_common(1)[0]
        if top_count > len(requirements) / 2 and len(top_heading) <= 85:
            return top_heading

    groups = list(dict.fromkeys(" ".join(r.group_label.split()) for r in requirements if r.group_label.strip()))
    if len(groups) == 1 and len(groups[0]) <= 85:
        return groups[0]
    if topic_kind == "safety" and clean_sections:
        # Prefer the parent safety section heading (e.g. 6.0) when sub-clauses 6.1..6.4 share one slide.
        parent_sec = next((s for s in clean_sections if re.search(r"\b(?:safety|LOTO|PPE|precautions|hazards?|hygiene)\b", s, re.I)), "")
        if parent_sec and len(parent_sec) <= 85:
            return parent_sec

    # Only use the category template module title if its key domain terms actually appear in the slide content.
    fallback_mod = requirements[0].req_id.split("-", 1)[0]
    content_low = " ".join(
        f"{r.source.section} {r.group_label} {r.statement}" for r in requirements
    ).casefold()
    if fallback_mod in module_title_by_id:
        candidate = module_title_by_id[fallback_mod]  # type: ignore[index]
        cand_tokens = [
            tok for tok in re.findall(r"[a-z]{4,}", candidate.casefold())
            if tok not in {"and", "the", "with", "from", "into", "controls", "checks", "rules", "logs", "records", "sequence", "parameters", "verification", "escalation", "handling", "safety", "area", "areas"}
        ]
        if not cand_tokens or any(tok in content_low for tok in cand_tokens):
            return candidate
    if groups:
        synthesized = " & ".join(groups[:2])
        if len(synthesized) <= 85:
            return synthesized
    return clean_sections[0][:85] if clean_sections else "Training Requirements"


def build_training_slide_plan(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    max_requirements_per_slide: int = 5,
    max_annexures_per_slide: int = 5,
) -> SlidePlan:
    """Build a logically sequenced, topic-grouped SlidePlan without altering SOP wording."""
    if not eligibility.allowed:
        raise ValueError("Cannot build SlidePlan when eligibility.allowed is False.")
    if max_requirements_per_slide < 1:
        raise ValueError("max_requirements_per_slide must be >= 1.")
    if max_annexures_per_slide < 1:
        raise ValueError("max_annexures_per_slide must be >= 1.")

    asset_lookup = {asset.asset_id: asset for asset in package.visual_asset_manifest}
    module_title_by_id = {m.module_id: m.module_title for m in package.modules}
    module_key_by_id = {m.module_id: m.module_key for m in package.modules}

    bucketed: dict[str, list[tuple[ModuleID, RequirementItem]]] = {
        kind: [] for kind in _TRAINING_TOPIC_ORDER
    }
    for module in package.modules:
        for req in eligibility.eligible_requirements_by_module.get(module.module_id, []):
            kind = _classify_training_topic(module.module_id, req)
            bucketed[kind].append((module.module_id, req))

    raw_slides: list[tuple[str, str, ModuleID, list[RequirementItem]]] = []

    for topic_kind in _TRAINING_TOPIC_ORDER:
        entries = bucketed[topic_kind]
        if not entries:
            continue

        # Preserve exact SOP subsection order within procedures, parameters, and other multi-section topics.
        sub_buckets: list[list[tuple[ModuleID, RequirementItem]]] = []
        if topic_kind in {"procedures", "equipment", "parameters", "documentation_records"}:
            by_section: dict[str, list[tuple[ModuleID, RequirementItem]]] = {}
            for mod_id, req in entries:
                sec_id = _section_identity(req.source.section)
                by_section.setdefault(sec_id, []).append((mod_id, req))
            sub_buckets.extend(by_section.values())
        else:
            sub_buckets.append(entries)

        for sub_entries in sub_buckets:
            reqs = [req for _, req in sub_entries]
            primary_mod = sub_entries[0][0]
            base_title = _derive_topic_base_title(topic_kind, reqs, module_title_by_id)

            table_indices = [idx for idx, r in enumerate(reqs) if _parse_table_fields(r.statement)]
            if table_indices and len(table_indices) < len(reqs):
                first_table = table_indices[0]
                pre_table = reqs[:first_table]
                table_only = [r for r in reqs[first_table:] if _parse_table_fields(r.statement)]
                post_non_table = [r for r in reqs[first_table:] if not _parse_table_fields(r.statement)]

                # Attach a single concise governing lead-in directly above the first table slide
                # instead of emitting a sparse 1-requirement orphan slide.
                lead_in: RequirementItem | None = None
                if len(pre_table) == 1 and not post_non_table:
                    lead_in = pre_table[0]
                else:
                    if pre_table:
                        cap = _topic_capacity(topic_kind, pre_table, max_requirements_per_slide)
                        for chunk in _paginate_balanced(pre_table, *cap):
                            raw_slides.append((topic_kind, base_title, primary_mod, chunk))

                if table_only:
                    cap = _topic_capacity(topic_kind, table_only, max_requirements_per_slide)
                    for chunk in _paginate_balanced(table_only, *cap, lead_in=lead_in):
                        raw_slides.append((topic_kind, base_title, primary_mod, chunk))

                if post_non_table:
                    cap = _topic_capacity(topic_kind, post_non_table, max_requirements_per_slide)
                    for chunk in _paginate_balanced(post_non_table, *cap):
                        raw_slides.append((topic_kind, base_title, primary_mod, chunk))
            else:
                cap = _topic_capacity(topic_kind, reqs, max_requirements_per_slide)
                for chunk in _paginate_balanced(reqs, *cap):
                    raw_slides.append((topic_kind, base_title, primary_mod, chunk))

    # Count continuations per (topic_kind, base_title) so `(Part X of N)` appears ONLY when
    # the same topic genuinely requires multiple slides.
    topic_slide_counts = Counter((kind, title) for kind, title, _, _ in raw_slides)
    topic_part_counter: dict[tuple[str, str], int] = {}

    module_slides: list[ModuleSlide] = []
    next_slide_number = 2
    for topic_kind, base_title, primary_mod, chunk in raw_slides:
        key = (topic_kind, base_title)
        total_parts = topic_slide_counts[key]
        part_index = topic_part_counter.get(key, 0) + 1
        topic_part_counter[key] = part_index

        if total_parts == 1:
            slide_title = base_title
            part_indicator = "Single Slide"
        else:
            slide_title = f"{base_title} (Part {part_index} of {total_parts})"
            part_indicator = f"Part {part_index} of {total_parts}"

        archetype, hint, layout_directive, visual_guidance = _topic_layout_spec(topic_kind, chunk)
        group_labels = list(dict.fromkeys(req.group_label for req in chunk))
        module_slides.append(
            ModuleSlide(
                slide_number=next_slide_number,
                slide_title=slide_title,
                module_id=primary_mod,
                module_key=module_key_by_id[primary_mod],
                part_index=part_index,
                total_parts=total_parts,
                part_indicator=part_indicator,
                group_labels=group_labels,
                primary_presentation_hint=hint,
                visual_asset_refs=_format_visual_asset_refs(chunk, asset_lookup),
                requirements=chunk,
                slide_archetype=archetype,
                footer_citation=_aggregate_footer_citation(chunk),
                slide_kind=topic_kind,
                layout_directive=layout_directive,
                visual_guidance=visual_guidance,
            )
        )
        next_slide_number += 1

    annexure_slides: list[AnnexureSlide] = []
    if package.annexures:
        annex_chunks = _chunk_items(package.annexures, max_annexures_per_slide)
        total_annex_parts = len(annex_chunks)
        for part_index, chunk in enumerate(annex_chunks, start=1):
            if total_annex_parts == 1:
                slide_title = "Annexures & Reference Forms"
                part_indicator = "Single Slide"
            else:
                slide_title = f"Annexures & Reference Forms (Part {part_index} of {total_annex_parts})"
                part_indicator = f"Part {part_index} of {total_annex_parts}"

            annexure_slides.append(
                AnnexureSlide(
                    slide_number=next_slide_number,
                    slide_title=slide_title,
                    part_index=part_index,
                    total_parts=total_annex_parts,
                    part_indicator=part_indicator,
                    annexures=chunk,
                    footer_citation=_aggregate_footer_citation(chunk),
                )
            )
            next_slide_number += 1

    total_slides = 1 + len(module_slides) + len(annexure_slides)
    return SlidePlan(
        total_slides=total_slides,
        watermark_banner=eligibility.watermark_banner,
        module_slides=module_slides,
        annexure_slides=annexure_slides,
    )


def _effective_tp_metrics(tp: Any, topic_kind: str = "") -> tuple[int, int, int]:
    """Compute actual rendered learner-facing word/char density including headings and prefixes."""
    stmt = " ".join(tp.training_text)
    if tp.is_table_row and (fields := _parse_table_fields(stmt)):
        extras = [*tp.verbatim_limits, *tp.exceptions]
        cell_words = sum(len(v.split()) for _, v in fields) + sum(len(x.split()) for x in extras)
        cell_chars = sum(len(v) for _, v in fields) + sum(len(x) for x in extras)
        return cell_words, cell_chars, len(fields)
    prefix_overhead_w = 0
    if topic_kind == "safety":
        prefix_overhead_w = 3  # `- **WARNING — <label>:**`
    elif topic_kind == "pre_checks":
        prefix_overhead_w = 3  # `- [ ] **<label>:**`
    elif topic_kind == "exceptions_escalation":
        prefix_overhead_w = 4  # `- **Trigger & Response (<label>):**`
    elif topic_kind in {"roles", "definitions", "documentation_records"}:
        prefix_overhead_w = 1
    words = len(stmt.split()) + len(tp.group_label.split()) + prefix_overhead_w
    chars = len(stmt) + len(tp.group_label) + (prefix_overhead_w * 7)
    return words, chars, 0


def _paginate_tps_balanced(
    tps: list[Any],
    max_items: int,
    max_words: int,
    max_chars: int,
    *,
    lead_in: Any | None = None,
    topic_kind: str = "",
) -> list[list[Any]]:
    """Paginate finalized TeachingPoints by condensed rendered word/char/table budget without 1-item orphans."""
    if not tps:
        return [[lead_in]] if lead_in is not None else []

    lead_w, lead_c, _ = _effective_tp_metrics(lead_in, topic_kind) if lead_in is not None else (0, 0, 0)
    first_cap = max(1, max_items - (1 if lead_in is not None else 0))

    greedy: list[list[Any]] = []
    cur: list[Any] = []
    cur_w = lead_w
    cur_c = lead_c
    for tp in tps:
        tp_w, tp_c, _ = _effective_tp_metrics(tp, topic_kind)
        cap = first_cap if not greedy else max_items
        if cur and (len(cur) >= cap or cur_w + tp_w > max_words or cur_c + tp_c > max_chars):
            greedy.append(cur)
            cur = []
            cur_w = 0
            cur_c = 0
        cur.append(tp)
        cur_w += tp_w
        cur_c += tp_c
    if cur:
        greedy.append(cur)

    chunk_count = len(greedy)
    if chunk_count >= 2 and len(greedy[-1]) == 1 and len(tps) >= chunk_count * 2:
        total = len(tps)
        base, rem = divmod(total, chunk_count)
        balanced: list[list[Any]] = []
        cursor = 0
        valid = True
        for idx in range(chunk_count):
            size = base + (1 if idx < rem else 0)
            sl = tps[cursor : cursor + size]
            cursor += size
            slice_cap = first_cap if idx == 0 else max_items
            sl_w = sum(_effective_tp_metrics(x, topic_kind)[0] for x in sl) + (lead_w if idx == 0 else 0)
            sl_c = sum(_effective_tp_metrics(x, topic_kind)[1] for x in sl) + (lead_c if idx == 0 else 0)
            if len(sl) > slice_cap or sl_w > max_words * 1.15 or sl_c > max_chars * 1.15:
                valid = False
                break
            balanced.append(sl)
        if valid:
            greedy = balanced

    if lead_in is not None:
        greedy[0] = [lead_in, *greedy[0]]
    return greedy


def build_slide_plan_from_training_content(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    training_content: Any,
    max_requirements_per_slide: int = 5,
) -> SlidePlan:
    """Arrange finalized Phase 2 TeachingPoints using Phase 1 topic flow, layouts, and titles."""
    if not eligibility.allowed:
        raise ValueError("Cannot build SlidePlan when eligibility.allowed is False.")

    asset_lookup = {asset.asset_id: asset for asset in package.visual_asset_manifest}
    module_title_by_id = {m.module_id: m.module_title for m in package.modules}
    module_key_by_id = {m.module_id: m.module_key for m in package.modules}
    req_by_id = {
        req.req_id: req
        for reqs in eligibility.eligible_requirements_by_module.values()
        for req in reqs
    }

    bucketed: dict[str, list[Any]] = {kind: [] for kind in _TRAINING_TOPIC_ORDER}
    for tp in training_content.teaching_points:
        if tp.priority == "C":
            continue
        topic_key = tp.topic if tp.topic in bucketed else "documentation_records"
        bucketed[topic_key].append(tp)

    raw_slides: list[tuple[str, str, ModuleID, list[Any]]] = []
    for topic_kind in _TRAINING_TOPIC_ORDER:
        tps = bucketed[topic_kind]
        if not tps:
            continue

        sub_buckets: list[list[Any]] = []
        if topic_kind in {"procedures", "equipment", "parameters", "documentation_records"}:
            by_section: dict[str, list[Any]] = {}
            for tp in tps:
                by_section.setdefault(_section_identity(tp.section_name), []).append(tp)
            sub_buckets.extend(by_section.values())
        else:
            sub_buckets.append(tps)

        for sub_tps in sub_buckets:
            primary_mod = sub_tps[0].module_id
            mapped_reqs = [req_by_id[rid] for tp in sub_tps for rid in tp.source_requirement_ids if rid in req_by_id]
            base_title = _derive_topic_base_title(topic_kind, mapped_reqs, module_title_by_id)
            cols = max((_effective_tp_metrics(tp, topic_kind)[2] for tp in sub_tps), default=0)
            if topic_kind == "safety":
                # Keep 3-4 safety warning cards max and ~100-130 visible words/slide to prevent overcrowding.
                cap = (min(max_requirements_per_slide, 3), 130, 920)
            elif topic_kind == "exceptions_escalation":
                cap = (min(max_requirements_per_slide, 3), 135, 950)
            elif cols >= 4:
                cap = (min(max_requirements_per_slide, 4), 130, 950)
            elif cols in (2, 3):
                cap = (min(max_requirements_per_slide, 5), 130, 950)
            elif topic_kind in {"purpose_scope", "definitions", "roles", "documentation_records"}:
                cap = (min(max_requirements_per_slide, 5), 130, 950)
            elif topic_kind in {"procedures", "pre_checks"}:
                cap = (min(max_requirements_per_slide, 4), 130, 950)
            else:
                cap = (min(max_requirements_per_slide, 4), 130, 950)

            table_indices = [idx for idx, tp in enumerate(sub_tps) if tp.is_table_row]
            if table_indices and len(table_indices) < len(sub_tps):
                first_table = table_indices[0]
                pre_table = sub_tps[:first_table]
                table_only = [tp for tp in sub_tps[first_table:] if tp.is_table_row]
                post_non_table = [tp for tp in sub_tps[first_table:] if not tp.is_table_row]

                lead_in: Any | None = None
                if len(pre_table) == 1 and not post_non_table:
                    lead_in = pre_table[0]
                elif pre_table:
                    for chunk in _paginate_tps_balanced(pre_table, *cap, topic_kind=topic_kind):
                        raw_slides.append((topic_kind, base_title, primary_mod, chunk))
                if table_only:
                    for chunk in _paginate_tps_balanced(table_only, *cap, lead_in=lead_in, topic_kind=topic_kind):
                        raw_slides.append((topic_kind, base_title, primary_mod, chunk))
                if post_non_table:
                    for chunk in _paginate_tps_balanced(post_non_table, *cap, topic_kind=topic_kind):
                        raw_slides.append((topic_kind, base_title, primary_mod, chunk))
            else:
                for chunk in _paginate_tps_balanced(sub_tps, *cap, topic_kind=topic_kind):
                    raw_slides.append((topic_kind, base_title, primary_mod, chunk))

    topic_counts = Counter((kind, title) for kind, title, _, _ in raw_slides)
    part_counter: dict[tuple[str, str], int] = {}
    module_slides: list[ModuleSlide] = []
    next_slide_number = 2

    for topic_kind, base_title, primary_mod, tp_chunk in raw_slides:
        key = (topic_kind, base_title)
        total_parts = topic_counts[key]
        part_index = part_counter.get(key, 0) + 1
        part_counter[key] = part_index
        if total_parts == 1:
            slide_title = base_title
            part_indicator = "Single Slide"
        else:
            slide_title = f"{base_title} (Part {part_index} of {total_parts})"
            part_indicator = f"Part {part_index} of {total_parts}"

        chunk_reqs: list[RequirementItem] = []
        seen_req_ids: set[str] = set()
        for tp in tp_chunk:
            for rid in tp.source_requirement_ids:
                if rid in req_by_id and rid not in seen_req_ids:
                    seen_req_ids.add(rid)
                    chunk_reqs.append(req_by_id[rid])

        archetype, hint, layout_directive, visual_guidance = _topic_layout_spec(topic_kind, chunk_reqs)
        group_labels = list(dict.fromkeys(tp.group_label for tp in tp_chunk))
        module_slides.append(
            ModuleSlide(
                slide_number=next_slide_number,
                slide_title=slide_title,
                module_id=primary_mod,
                module_key=module_key_by_id[primary_mod],
                part_index=part_index,
                total_parts=total_parts,
                part_indicator=part_indicator,
                group_labels=group_labels,
                primary_presentation_hint=hint,
                visual_asset_refs=_format_visual_asset_refs(chunk_reqs, asset_lookup),
                requirements=chunk_reqs,
                slide_archetype=archetype,
                footer_citation=_aggregate_footer_citation(chunk_reqs),
                slide_kind=topic_kind,
                layout_directive=layout_directive,
                visual_guidance=visual_guidance,
                teaching_points=tp_chunk,
            )
        )
        next_slide_number += 1

    relocated_req_ids = {
        item.source_id
        for item in training_content.relocated_references
        if item.item_kind == "requirement"
    }
    relocated_audit_reqs = [
        req_by_id[rid]
        for rid in req_by_id
        if rid in relocated_req_ids
    ]

    annexure_slides: list[AnnexureSlide] = []
    if package.annexures:
        annex_chunks = _chunk_items(package.annexures, max(1, max_requirements_per_slide))
        total_annex_parts = len(annex_chunks)
        for part_index, chunk in enumerate(annex_chunks, start=1):
            slide_title = (
                "Annexures & Reference Forms"
                if total_annex_parts == 1
                else f"Annexures & Reference Forms (Part {part_index} of {total_annex_parts})"
            )
            part_indicator = "Single Slide" if total_annex_parts == 1 else f"Part {part_index} of {total_annex_parts}"
            annexure_slides.append(
                AnnexureSlide(
                    slide_number=next_slide_number,
                    slide_title=slide_title,
                    part_index=part_index,
                    total_parts=total_annex_parts,
                    part_indicator=part_indicator,
                    annexures=chunk,
                    footer_citation=_aggregate_footer_citation(chunk),
                )
            )
            next_slide_number += 1

    total_slides = 1 + len(module_slides) + len(annexure_slides)
    return SlidePlan(
        total_slides=total_slides,
        watermark_banner=eligibility.watermark_banner,
        module_slides=module_slides,
        annexure_slides=annexure_slides,
        relocated_audit_requirements=relocated_audit_reqs,
    )
