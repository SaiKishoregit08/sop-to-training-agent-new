"""Transformation-aware Phase 2 validation for training content and Gamma prompts."""

from __future__ import annotations

import re

from pydantic import Field

from src.core.numerical_semantics import CATEGORY_DISPLAY_LABELS, classify_quantity
from src.core.requirement_text import is_standalone_reference_requirement
from src.core.schemas import IntermediateJSONPackage, StrictContractModel
from src.first_stage.source_obligations import QUANTITY_RE, normalized_text, quantity_key
from src.core.requirement_text import parse_table_fields
from src.prompt_engine.claim_alignment import (
    learner_body, markdown_cells, rendered_equivalent, row_evidence, same_fields,
)
from src.prompt_engine.compiler import _format_phase2_teaching_block
from src.prompt_engine.eligibility import EligibilityDecision
from src.prompt_engine.paginator import SlidePlan
from src.prompt_engine.semantic_propositions import segment_slide_block, verify_propositions
from src.prompt_engine.training_content import (
    TrainingContentPackage,
    _verify_protected_facts_local,
    _understand_requirement,
    _extract_protected_facts,
    supported_wording,
    table_fields,
)
from src.validation.traceability_gate import (
    SECTION_3_HEADER,
    GateViolation,
    TraceabilityGateError,
    enforce_no_question_rule,
)


class ContentValidationFinding(StrictContractModel):
    """Single detailed Phase 2 semantic/fact validation finding."""

    code: str
    severity: Literal["error", "warning"] = "error"  # type: ignore[name-defined]
    target_id: str
    message: str


from typing import Literal  # noqa: E402


class ContentValidationReport(StrictContractModel):
    """Machine-readable audit report verifying Phase 2 content & prompt fidelity."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    sop_id: str
    passed: bool
    total_eligible_requirements: int
    covered_requirements: int
    essential_obligations_total: int
    essential_obligations_covered: int
    protected_facts_checked: int
    protected_facts_passed: int
    propositions_checked: int = 0
    propositions_passed: int = 0
    relocated_items_verified: int
    checks_performed: list[str] = Field(default_factory=list)
    findings: list[ContentValidationFinding] = Field(default_factory=list)


_ACTION_VERB_STEMS = (
    "verify",
    "confirm",
    "remove",
    "restore",
    "execute",
    "conduct",
    "run",
    "monitor",
    "maintain",
    "inspect",
    "replace",
    "lubricate",
    "tighten",
    "drain",
    "reinstall",
    "reconcile",
    "notify",
    "affix",
    "complete",
    "record",
    "enter",
    "review",
    "counter-sign",
    "archive",
    "place",
    "initiate",
    "abort",
    "retain",
    "halt",
    "switch",
    "bleed",
    "close",
    "test",
    "obtain",
    "wear",
    "handle",
    "wipe",
    "quarantine",
    "segregate",
)
_ACTION_MAP = {
    "verify": {"verify", "confirm", "check", "ensure"},
    "confirm": {"confirm", "verify", "check"},
    "execute": {"execute", "conduct", "perform", "run"},
    "conduct": {"conduct", "execute", "perform", "run"},
    "perform": {"perform", "execute", "conduct"},
    "maintain": {"maintain", "keep", "remain"},
    "record": {"record", "log", "document", "enter"},
    "enter": {"enter", "record", "log"},
    "archive": {"archive", "retain"},
    "retain": {"retain", "archive", "keep"},
    "halt": {"halt", "stop", "abort"},
    "abort": {"abort", "halt", "stop"},
}


def _check_action_and_procedure_fidelity(
    orig_statements: list[str],
    training_lines: list[str],
    topic: str,
) -> list[str]:
    """Verify key mandatory verbs and conditional guards are not stripped or altered."""
    issues: list[str] = []
    orig_norm = normalized_text(" ".join(orig_statements))
    train_norm = normalized_text(" ".join(training_lines))
    for verb in _ACTION_VERB_STEMS:
        if re.search(rf"\b{re.escape(verb)}\b", orig_norm):
            equivalents = _ACTION_MAP.get(verb, {verb})
            if not any(re.search(rf"\b{re.escape(eq)}\b", train_norm) for eq in equivalents):
                # Exempt background nouns like 'perform maintenance' inside Priority B or headings.
                if topic in {"procedures", "pre_checks", "documentation_records", "exceptions_escalation", "safety"}:
                    issues.append(f"Mandatory operational verb '{verb}' lost during transformation.")
    return issues


_GENERIC_TITLE_TOKENS = frozenset({
    "overview", "training", "controls", "control", "verification", "summary", "part",
    "reference", "references", "annexures", "annexure", "forms", "form", "learning",
    "objectives", "objective", "sop", "and", "for", "with", "the", "from", "into",
    "requirements", "requirement", "details", "guide", "module", "section", "slide",
    "management", "process", "procedure", "procedures", "operational", "key", "rules",
    "rule", "records", "record", "documentation", "checks", "check", "safety", "general",
    "scope", "purpose", "definitions", "glossary", "roles", "responsibilities",
})
_NON_LIMIT_CATEGORIES = frozenset({
    "material_specification",
    "equipment_specification",
    "measurement_category",
    "required_concentration",
    "retention_period",
    "monitoring_frequency",
    "qualification_interval",
    "sampling_volume",
    "process_duration",
})
_NUMBERED_ITEM_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?(\d{1,2})\.(?:\*\*)?\s+\S")


def _stem_tokens(text: str) -> set[str]:
    return {
        tok[:5] if len(tok) > 6 else tok
        for tok in re.findall(r"[a-z0-9]{3,}", text.casefold())
        if tok not in _GENERIC_TITLE_TOKENS
    }


_OPERATIONAL_SLIDE_KINDS = frozenset({
    "safety", "pre_checks", "procedures", "parameters",
    "inspection_verification", "exceptions_escalation", "documentation_records",
})


def validate_slide_sequencing(slide_plan: SlidePlan) -> list[ContentValidationFinding]:
    """Generic validation detecting misplaced standalone references or inverted learning order."""
    findings: list[ContentValidationFinding] = []
    if not slide_plan.module_slides:
        return findings

    def is_ref_slide(sl) -> bool:
        return sl.slide_kind == "references" or (
            bool(sl.requirements)
            and all(is_standalone_reference_requirement(r.source.section, r.group_label) for r in sl.requirements)
        )

    def is_operational_slide(sl) -> bool:
        if is_ref_slide(sl):
            return False
        if sl.slide_kind in _OPERATIONAL_SLIDE_KINDS:
            return True
        if not sl.slide_kind and sl.module_id in {"M02", "M03", "M04", "M05", "M06", "M07"}:
            return True
        return False

    first_proc_idx = next(
        (i for i, sl in enumerate(slide_plan.module_slides) if sl.slide_kind == "procedures" or (not sl.slide_kind and sl.module_id == "M04")),
        None,
    )
    last_op_idx = max(
        (i for i, sl in enumerate(slide_plan.module_slides) if is_operational_slide(sl)),
        default=None,
    )

    for idx, sl in enumerate(slide_plan.module_slides):
        tid = f"Slide {sl.slide_number}"
        ref_count = sum(1 for r in sl.requirements if is_standalone_reference_requirement(r.source.section, r.group_label))
        if 0 < ref_count < len(sl.requirements):
            findings.append(
                ContentValidationFinding(
                    code="REFERENCE_MIXED_WITH_OPERATIONAL_CONTENT",
                    severity="error",
                    target_id=tid,
                    message=f"Standalone reference requirement(s) mixed into operational/other slide '{sl.slide_title}'.",
                )
            )
        if is_ref_slide(sl) and last_op_idx is not None and idx < last_op_idx:
            findings.append(
                ContentValidationFinding(
                    code="REFERENCE_SLIDE_BEFORE_CORE_CONTENT",
                    severity="error",
                    target_id=tid,
                    message=f"Standalone references slide '{sl.slide_title}' appears before core training content.",
                )
            )
        if sl.slide_kind == "purpose_scope" and first_proc_idx is not None and idx > first_proc_idx:
            findings.append(
                ContentValidationFinding(
                    code="PURPOSE_AFTER_OPERATIONAL_CONTENT",
                    severity="warning",
                    target_id=tid,
                    message=f"Purpose/scope slide '{sl.slide_title}' appears after procedural training content.",
                )
            )
        if sl.slide_kind == "definitions" and first_proc_idx is not None and idx > first_proc_idx:
            findings.append(
                ContentValidationFinding(
                    code="DEFINITIONS_AFTER_PROCEDURES",
                    severity="warning",
                    target_id=tid,
                    message=f"Definitions slide '{sl.slide_title}' appears after procedural execution slides.",
                )
            )
    return findings


def validate_slide_presentation_integrity(
    slide_plan: SlidePlan,
    external_prompt: str,
) -> list[ContentValidationFinding]:
    """Generic checks for mislabeled limits, skipped numbering, empty components, and mismatched titles."""
    findings: list[ContentValidationFinding] = []
    sec3_idx = external_prompt.find(SECTION_3_HEADER)
    sec3 = external_prompt[sec3_idx:] if sec3_idx != -1 else external_prompt

    slide_blocks: dict[int, str] = {}
    for block in re.split(r"(?=^### Slide \d+\b)", sec3, flags=re.MULTILINE):
        header = re.match(r"### Slide (\d+)\b", block)
        if header:
            slide_blocks[int(header.group(1))] = block

    for slide in slide_plan.module_slides:
        tid = f"Slide {slide.slide_number}"
        block = slide_blocks.get(slide.slide_number, "")

        # (a) Mismatched title vs actual slide content / section headings.
        clean_title = re.sub(r"\(Part \d+ of \d+\)", "", slide.slide_title, flags=re.I)
        title_tokens = _stem_tokens(clean_title)
        if title_tokens and slide.requirements:
            content_text = " ".join(
                f"{r.group_label} {r.statement} {r.source.section}"
                for r in slide.requirements
            )
            content_tokens = _stem_tokens(content_text)
            if not (title_tokens & content_tokens):
                findings.append(
                    ContentValidationFinding(
                        code="MISMATCHED_SLIDE_TITLE",
                        severity="warning",
                        target_id=tid,
                        message=f"Slide title '{slide.slide_title}' shares no domain terms with its cited requirements.",
                    )
                )

        if not block:
            continue

        # (b) Empty rendered components (bare 'Governing control' or empty bullets/table cells).
        for raw_ln in block.splitlines():
            ln = raw_ln.strip()
            if re.fullmatch(r"[-*]\s*\*\*(?:Verbatim Limits|Exceptions|Explicit Exclusions|Governing control|Acceptance Criterion):\*\*", ln, re.I):
                findings.append(
                    ContentValidationFinding(
                        code="EMPTY_RENDERED_COMPONENT",
                        severity="error",
                        target_id=tid,
                        message=f"Empty labeled component found: '{ln}'.",
                    )
                )
            elif re.fullmatch(r"(?:\|\s*)+\|", ln) and "-" not in ln:
                findings.append(
                    ContentValidationFinding(
                        code="EMPTY_RENDERED_COMPONENT",
                        severity="error",
                        target_id=tid,
                        message="Completely empty markdown table row rendered.",
                    )
                )
            elif re.fullmatch(r"(?:\(\d+\)\s*)?Governing control\s*:?\s*", ln, re.I):
                findings.append(
                    ContentValidationFinding(
                        code="EMPTY_RENDERED_COMPONENT",
                        severity="error",
                        target_id=tid,
                        message=f"Empty governing control placeholder rendered: '{ln}'.",
                    )
                )

        # (c) Mislabeled 'Limits:' / 'Verbatim Limits:' holding only non-limit quantities.
        for raw_ln in block.splitlines():
            lim_m = re.match(r"^\s*[-*]\s*\*\*(?:Verbatim\s+)?Limits:\*\*\s*(.+)$", raw_ln, re.I)
            if not lim_m:
                continue
            lim_vals = [v.strip() for v in re.split(r";|,(?=\s*(?:\d|NMT|NLT|≥|≤|<|>|±))", lim_m.group(1)) if v.strip()]
            if not lim_vals:
                continue
            cats = [
                classify_quantity(v, block, section=slide.slide_title).category
                for v in lim_vals
            ]
            if cats and all(c in _NON_LIMIT_CATEGORIES for c in cats):
                findings.append(
                    ContentValidationFinding(
                        code="MISLABELED_LIMITS_HEADING",
                        severity="warning",
                        target_id=tid,
                        message=f"Line labeled as Limits contains only non-limit categories {sorted(set(cats))}: '{lim_m.group(1)[:80]}'.",
                    )
                )

        # (d) Skipped contiguous numbering inside definition/step lists (e.g. 1, 2, 3, 5).
        run: list[int] = []
        for raw_ln in block.splitlines():
            m = _NUMBERED_ITEM_RE.match(raw_ln)
            if m:
                run.append(int(m.group(1)))
            elif raw_ln.strip() == "" and run:
                continue
            elif raw_ln.startswith("### ") or raw_ln.startswith("---"):
                if len(run) >= 3 and run[0] == 1 and run != list(range(1, len(run) + 1)):
                    findings.append(
                        ContentValidationFinding(
                            code="SKIPPED_LIST_NUMBERING",
                            severity="warning",
                            target_id=tid,
                            message=f"Non-contiguous list numbering detected: {run}.",
                        )
                    )
                run = []
        if len(run) >= 3 and run[0] == 1 and run != list(range(1, len(run) + 1)):
            findings.append(
                ContentValidationFinding(
                    code="SKIPPED_LIST_NUMBERING",
                    severity="warning",
                    target_id=tid,
                    message=f"Non-contiguous list numbering detected: {run}.",
                )
            )

    return findings


def validate_training_content_and_prompt(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    training_content: TrainingContentPackage,
    slide_plan: SlidePlan,
    external_prompt: str,
    supporting_references_markdown: str | None = None,
) -> ContentValidationReport:
    """Perform deep semantic, numerical, relational, and GxP validation on Phase 2 artifacts."""
    findings: list[ContentValidationFinding] = []
    checks: list[str] = [
        "disposition_completeness",
        "essential_obligation_coverage",
        "protected_fact_integrity",
        "comparator_and_unit_fidelity",
        "prohibition_and_exception_preservation",
        "role_and_escalation_preservation",
        "procedure_sequence_ordering",
        "gamma_card_and_citation_presence",
        "unsupported_quantity_guard",
        "no_question_rule",
        "supporting_reference_relocation",
        "proposition_role_action_binding",
        "sequence_and_trigger_polarity",
        "exemption_scope_integrity",
        "per_segment_slide_verification",
    ]

    eligible_reqs = {
        req.req_id: req
        for reqs in eligibility.eligible_requirements_by_module.values()
        for req in reqs
    }
    understanding_by_id = {u.req_id: u for u in training_content.requirements_understanding}

    # 1. Every eligible requirement has an explicit understanding & disposition.
    covered_ids: set[str] = set()
    visible_tp_by_req: dict[str, list] = {}
    for tp in training_content.teaching_points:
        for rid in tp.source_requirement_ids:
            covered_ids.add(rid)
            visible_tp_by_req.setdefault(rid, []).append(tp)

    relocated_req_ids: set[str] = set()
    relocated_by_id: dict[str, object] = {}
    for item in training_content.relocated_references:
        relocated_by_id[item.source_id] = item
        if item.item_kind == "requirement":
            covered_ids.add(item.source_id)
            relocated_req_ids.add(item.source_id)

    for rid in eligible_reqs:
        if rid not in understanding_by_id:
            findings.append(
                ContentValidationFinding(
                    code="MISSING_UNDERSTANDING",
                    target_id=rid,
                    message=f"Eligible requirement '{rid}' has no RequirementUnderstanding record.",
                )
            )
        if rid not in covered_ids:
            findings.append(
                ContentValidationFinding(
                    code="SILENTLY_DROPPED_REQUIREMENT",
                    target_id=rid,
                    message=f"Eligible requirement '{rid}' was omitted from both teaching_points and relocated_references.",
                )
            )

    # Rebuild source evidence independently of the mutable teaching and plan copies.
    def unresolved(code, target, detail):
        findings.append(ContentValidationFinding(code=code, target_id=target, message=detail))

    mode = training_content.summarization_mode
    for point in training_content.teaching_points:
        ids = point.source_requirement_ids
        if (not ids or len(set(ids)) != len(ids)
                or point.original_statements != [eligible_reqs[r].statement for r in ids if r in eligible_reqs]):
            unresolved("INVALID_SOURCE_LINK", point.teaching_point_id, "Missing or changed source statement")

    for module, requirements in eligibility.eligible_requirements_by_module.items():
        for req in requirements:
            rid = req.req_id
            original = _understand_requirement(module, req, contextual_tiering=mode != "mode_a_baseline")
            points = visible_tp_by_req.get(rid, [])
            if not points:
                reference = relocated_by_id.get(rid)
                if (original.priority != "C" or not reference or reference.content != req.statement
                        or reference.citation != original.source_citation or not supporting_references_markdown
                        or req.statement.replace("|", "\\|") not in supporting_references_markdown):
                    unresolved("UNRESOLVED_DISPOSITION", rid, "Missing operational evidence or invalid reference")
                continue
            lines = [line for point in points for line in point.training_text]
            if not supported_wording(req, original, lines, mode):
                unresolved("UNRESOLVED_SOURCE_CLAIM", rid, f"{rid}: incomplete or unsupported wording")
            if any(point.module_id != module or point.topic != original.main_topic
                   or point.priority != original.priority or point.group_label != req.group_label
                   or point.verbatim_limits != req.verbatim_limits or point.exceptions != req.exceptions
                   or original.source_citation not in point.source_citations
                   or point.presentation_hint != req.presentation
                   or point.is_table_row != bool(table_fields(req))
                   or point.visual_asset_refs != req.visual_asset_ids for point in points):
                unresolved("SOURCE_CONTEXT_CHANGED", rid, f"{rid}: source context changed")
            facts = {(f.kind, f.text, f.source_field) for point in points for f in point.protected_facts}
            if any((f.kind, f.text, f.source_field) not in facts
                   for f in _extract_protected_facts(req, original.main_topic, original)):
                unresolved("MISSING_SOURCE_FACT", rid, f"{rid}: protected evidence missing")

    point_index = {p.teaching_point_id: p for p in training_content.teaching_points}
    planned = [p for slide in slide_plan.module_slides for p in slide.teaching_points]
    if (len(point_index) != len(training_content.teaching_points)
            or len(planned) != len(point_index)
            or {p.teaching_point_id: p for p in planned} != point_index
            or covered_ids - eligible_reqs.keys()):
        unresolved("PLAN_SOURCE_MISMATCH", "SlidePlan", "Invalid or incomplete teaching point mapping")

    # 2. Essential Priority A items MUST NOT be relocated to C-only.
    essential_ids = [u.req_id for u in training_content.requirements_understanding if u.priority == "A"]
    essential_covered = 0
    for eid in essential_ids:
        if eid in relocated_req_ids and eid not in visible_tp_by_req:
            findings.append(
                ContentValidationFinding(
                    code="ESSENTIAL_RELOCATED_TO_C",
                    target_id=eid,
                    message=f"Priority A essential requirement '{eid}' was improperly relocated out of training slides.",
                )
            )
        elif eid in visible_tp_by_req:
            essential_covered += 1

    # 3. Validate each TeachingPoint's protected facts, propositions & verbs against original requirement(s).
    facts_checked = 0
    facts_passed = 0
    props_checked = 0
    props_passed = 0
    for tp in training_content.teaching_points:
        combined_orig = " ".join(tp.original_statements)
        facts_checked += len(tp.protected_facts)
        ok, pf_failures = _verify_protected_facts_local(
            tp.training_text,
            tp.protected_facts,
            combined_orig,
            group_label=tp.group_label,
            extra_preserved_fields=[*tp.verbatim_limits, *tp.exceptions],
        )
        if ok:
            facts_passed += len(tp.protected_facts)
        else:
            failed_msgs = "; ".join(pf_failures)
            facts_passed += max(0, len(tp.protected_facts) - len(pf_failures))
            findings.append(
                ContentValidationFinding(
                    code="PROTECTED_FACT_VIOLATION",
                    target_id=tp.teaching_point_id,
                    message=f"{tp.teaching_point_id} ({', '.join(tp.source_requirement_ids)}): {failed_msgs}",
                )
            )

        props_checked += len(tp.propositions)
        ok_prop, prop_failures = verify_propositions(
            tp.propositions,
            "\n".join(tp.training_text),
            group_label=tp.group_label,
        )
        if ok_prop:
            props_passed += len(tp.propositions)
        else:
            props_passed += max(0, len(tp.propositions) - len(prop_failures))
            findings.append(
                ContentValidationFinding(
                    code="PROPOSITION_SEMANTIC_VIOLATION",
                    target_id=tp.teaching_point_id,
                    message=f"{tp.teaching_point_id} ({', '.join(tp.source_requirement_ids)}): {'; '.join(prop_failures)}",
                )
            )

        action_issues = _check_action_and_procedure_fidelity(
            tp.original_statements, tp.training_text, tp.topic
        )
        for issue in action_issues:
            findings.append(
                ContentValidationFinding(
                    code="MANDATORY_ACTION_LOST",
                    target_id=tp.teaching_point_id,
                    message=f"{tp.teaching_point_id}: {issue}",
                )
            )

    # 4. Validate procedure sequence monotonicity in SlidePlan.
    source_proc_order = [
        req.req_id
        for req in eligibility.eligible_requirements_by_module.get("M04", [])
    ]
    procedure_ids = set(source_proc_order)
    planned_proc_order: list[str] = []
    for slide in slide_plan.module_slides:
        if slide.slide_kind == "procedures":
            for tp in slide.teaching_points:
                planned_proc_order.extend(
                    rid for rid in tp.source_requirement_ids if rid in procedure_ids
                )
    if planned_proc_order:
        planned_ids = set(planned_proc_order)
        expected_subset = [rid for rid in source_proc_order if rid in planned_ids]
        # A single listed step can legitimately span adjacent points.
        planned_proc_order = [rid for i, rid in enumerate(planned_proc_order)
                              if not i or planned_proc_order[i-1] != rid]
        if planned_proc_order != expected_subset:
            findings.append(
                ContentValidationFinding(
                    code="PROCEDURE_ORDER_ALTERED",
                    target_id="SlidePlan.procedures",
                    message=(
                        f"Procedure sequence altered: expected {expected_subset}, got {planned_proc_order}."
                    ),
                )
            )

    # 5. Validate compiled Gamma prompt Section 3 contains all visible TeachingPoint facts, citations & slides.
    sec3_idx = external_prompt.find(SECTION_3_HEADER)
    if sec3_idx == -1:
        findings.append(
            ContentValidationFinding(
                code="MISSING_SECTION_3",
                target_id="external_prompt",
                message=f"External prompt is missing '{SECTION_3_HEADER}'.",
            )
        )
    else:
        sec3 = external_prompt[sec3_idx:]
        slide_blocks: dict[int, str] = {}
        for block in re.split(r"(?=^### Slide \d+\b)", sec3, flags=re.MULTILINE):
            header = re.match(r"### Slide (\d+)\b", block)
            if header:
                number = int(header.group(1))
                if number != len(slide_blocks) + 1:
                    unresolved("SLIDE_ORDER_CHANGED", "Section 3", "Duplicate or out-of-order slide")
                slide_blocks[number] = block

        if len(slide_blocks) != slide_plan.total_slides:
            findings.append(
                ContentValidationFinding(
                    code="SLIDE_COUNT_MISMATCH",
                    target_id="external_prompt",
                    message=f"Expected {slide_plan.total_slides} slide blocks, found {len(slide_blocks)}.",
                )
            )

        # Verify No-Question Rule on external Section 3.
        try:
            enforce_no_question_rule(sec3)
        except TraceabilityGateError as exc:
            findings.append(
                ContentValidationFinding(
                    code="NO_QUESTION_RULE_VIOLATION",
                    target_id="external_prompt",
                    message=str(exc),
                )
            )

        # Verify each slide's TeachingPoints at exact rendered-segment & proposition granularity.
        for slide in slide_plan.module_slides:
            block = slide_blocks.get(slide.slide_number, "")
            block_flat = normalized_text(block.replace("\\|", " ").replace("|", " "))
            expected = "\n".join(line.rstrip() for line in _format_phase2_teaching_block(slide).splitlines()
                                 if line.strip())
            if not rendered_equivalent(expected, learner_body(block), listed=slide.slide_kind == "procedures"):
                unresolved("UNRESOLVED_RENDERED_CLAIM", f"Slide {slide.slide_number}",
                           "Learner text missing, reordered or unsupported by verified teaching points")
            headers = next((markdown_cells(line) for line in block.splitlines() if line.startswith("|")), [])
            segments = segment_slide_block(slide, block)
            qty_prefixes = tuple(f"- **{lbl}:**" for lbl in CATEGORY_DISPLAY_LABELS.values())
            slide_lim_lines = [
                ln.strip()
                for ln in block.splitlines()
                if ln.strip().startswith(
                    ("- **Verbatim Limits:**", "- **Exceptions:**", "- **Explicit Exclusions:**", *qty_prefixes)
                )
            ]
            for tp in slide.teaching_points:
                for citation in tp.source_citations:
                    cit_flat = normalized_text(citation.replace("|", " "))
                    if cit_flat not in block_flat:
                        findings.append(
                            ContentValidationFinding(
                                code="MISSING_SLIDE_CITATION",
                                target_id=f"Slide {slide.slide_number}",
                                message=f"Citation '{citation}' missing from Slide {slide.slide_number}.",
                            )
                        )
                tp_seg = segments.get(tp.teaching_point_id, "")
                tp_seg_clean = tp_seg.replace("\\|", "|")
                if tp.is_table_row:
                    fields = row_evidence(tp_seg, headers, tp.group_label)
                    if not fields or any(not same_fields(parse_table_fields(eligible_reqs[rid].statement), fields)
                                         for rid in tp.source_requirement_ids if rid in eligible_reqs):
                        unresolved("ROW_ASSOCIATION_CHANGED", tp.teaching_point_id,
                                   "Rendered fields differ from the source row")
                    tp_seg_clean = "; ".join(f"{k}: {v}" for k, v in fields)
                local_limits = [value for value in (*tp.verbatim_limits, *tp.exceptions)
                                if any(value in line for line in slide_lim_lines)]
                ok_slide, pf_slide_failures = _verify_protected_facts_local(
                    [tp_seg_clean],
                    tp.protected_facts,
                    " ".join(tp.original_statements),
                    group_label="",
                    check_unsupported=False,
                    extra_preserved_fields=local_limits,
                )
                if not ok_slide:
                    findings.append(
                        ContentValidationFinding(
                            code="SLIDE_PROTECTED_FACT_MISSING",
                            target_id=f"Slide {slide.slide_number}/{tp.teaching_point_id}",
                            message="; ".join(pf_slide_failures),
                        )
                    )
                if training_content.summarization_mode != "mode_a_baseline":
                    ok_seg_prop, seg_prop_failures = verify_propositions(
                        tp.propositions,
                        tp_seg_clean,
                        group_label="",
                    )
                    if not ok_seg_prop:
                        findings.append(
                            ContentValidationFinding(
                                code="SLIDE_PROPOSITION_VIOLATION",
                                target_id=f"Slide {slide.slide_number}/{tp.teaching_point_id}",
                                message="; ".join(seg_prop_failures),
                            )
                        )

        # Verify no unsupported quantities slipped into Section 3.
        allowed_quantities = {
            quantity_key(m.group())
            for req in eligible_reqs.values()
            for txt in (req.statement, *req.verbatim_limits, *req.exceptions)
            for m in QUANTITY_RE.finditer(txt)
        }
        # Also allow version, effective date, and slide numbers from header/titles.
        allowed_quantities.update(
            quantity_key(m.group())
            for txt in (package.document_metadata.version, package.document_metadata.sop_id)
            for m in QUANTITY_RE.finditer(txt)
        )
        # Expand range endpoints cleanly (e.g. `8-12mm` -> `8mm`, `12mm`) without substring falsification like `0bar` in `500bar`.
        expanded_allowed = set(allowed_quantities)
        for aq in allowed_quantities:
            if "-" in aq:
                range_m = re.match(r"^([-−]?\d+(?:\.\d+)?)[-–—]([-−]?\d+(?:\.\d+)?)([a-z°%·]+)$", aq, re.I)
                if range_m:
                    expanded_allowed.add(f"{range_m.group(1)}{range_m.group(3)}")
                    expanded_allowed.add(f"{range_m.group(2)}{range_m.group(3)}")
        # Exclude clearly labeled annexure form criteria & fictional worked-example rows
        # (never operational slides) from the operational unsupported-quantity scan.
        sec3_scan_lines: list[str] = []
        skip_annex_subblock = False
        for raw_ln in sec3.splitlines():
            s = raw_ln.strip()
            if s.startswith("### Slide ") or s.startswith("---"):
                skip_annex_subblock = False
            elif s.startswith(("- **Worked Example (", "- **Mandatory Acceptance Criteria:**", "**Worked Example (")):
                skip_annex_subblock = True
                continue
            elif skip_annex_subblock:
                if s.startswith("- **[") or s.startswith("- **Form ") or (s.startswith("- **") and "Worked Example" not in s and not s.startswith("- Step ")):
                    skip_annex_subblock = False
                else:
                    continue
            sec3_scan_lines.append(raw_ln)
        sec3_quantities = {quantity_key(m.group()) for m in QUANTITY_RE.finditer("\n".join(sec3_scan_lines))}
        for sq in sec3_quantities:
            if sq not in expanded_allowed:
                findings.append(
                    ContentValidationFinding(
                        code="UNSUPPORTED_QUANTITY_DETECTED",
                        target_id="external_prompt",
                        message=f"Unsupported numerical expression '{sq}' appeared in Section 3.",
                    )
                )

    # 6. Verify relocated Category C items appear in supporting_references_markdown.
    relocated_verified = 0
    if supporting_references_markdown is not None:
        ref_norm = normalized_text(
            supporting_references_markdown.replace("\\|", " ").replace("|", " ")
        )
        for item in training_content.relocated_references:
            cit_flat = normalized_text(item.citation.replace("|", " "))
            if normalized_text(item.source_id) in ref_norm and cit_flat in ref_norm:
                relocated_verified += 1
            else:
                findings.append(
                    ContentValidationFinding(
                        code="MISSING_RELOCATED_REFERENCE",
                        target_id=item.source_id,
                        message=f"Relocated item '{item.source_id}' missing from supporting references artifact.",
                    )
                )

    # 7. Presentation integrity & generic slide-sequencing checks.
    findings.extend(validate_slide_presentation_integrity(slide_plan, external_prompt))
    findings.extend(validate_slide_sequencing(slide_plan))
    checks.extend([
        "mislabeled_limits_guard",
        "empty_component_guard",
        "list_numbering_continuity",
        "slide_title_relevance",
        "slide_sequencing_order",
    ])

    return ContentValidationReport(
        sop_id=package.document_metadata.sop_id,
        passed=not any(f.severity == "error" for f in findings),
        total_eligible_requirements=len(eligible_reqs),
        covered_requirements=len(covered_ids),
        essential_obligations_total=len(essential_ids),
        essential_obligations_covered=essential_covered,
        protected_facts_checked=facts_checked,
        protected_facts_passed=facts_passed,
        propositions_checked=props_checked,
        propositions_passed=props_passed,
        relocated_items_verified=relocated_verified,
        checks_performed=checks,
        findings=findings,
    )


def enforce_phase2_prompt_gate(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    training_content: TrainingContentPackage,
    slide_plan: SlidePlan,
    external_prompt: str,
    supporting_references_markdown: str | None = None,
) -> ContentValidationReport:
    """Enforce fail-closed Phase 2 semantic & protected-fact gate on the external prompt."""
    report = validate_training_content_and_prompt(
        package,
        eligibility,
        training_content,
        slide_plan,
        external_prompt,
        supporting_references_markdown=supporting_references_markdown,
    )
    if not report.passed:
        summary = "; ".join(f"[{f.code}] {f.message}" for f in report.findings[:5])
        raise TraceabilityGateError(f"Phase 2 training content validation failed closed: {summary}")
    return report


def to_gate_violations(report: ContentValidationReport) -> list[GateViolation]:
    """Convert ContentValidationFinding records into TraceabilityGateResult GateViolations."""
    return [GateViolation(code=f.code, message=f.message) for f in report.findings]
