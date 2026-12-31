"""Opt-in source-to-teaching sidecar for a strictly grounded SOP inventory."""

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Any, Literal

from pydantic import Field

from src.core.config import Settings
from src.core.instructional_evidence import AnnexureCriterion
from src.core.requirement_text import has_instruction, parse_table_fields
from src.core.schemas import IntermediateJSONPackage, RequirementItem, SourceCitation, StrictContractModel
from src.first_stage.classifier import (
    LLMProviderError, LLMRateLimitError, call_structured_completion, create_instructor_client,
)
from src.first_stage.source_obligations import QUANTITY_RE, normalized_text, quantity_key
from src.ppt_builder.composition import compose_lessons, conditional_parts, table_fields
from src.ppt_builder.instructional_designer import package_digest, source_categories
from src.ppt_builder.operational_wording import TeachingClause, teaching_clauses
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.semantic_propositions import _canonical_actions_in, extract_propositions, verify_propositions
from src.prompt_engine.training_content import _extract_protected_facts, _understand_requirement, _verify_protected_facts_local
from src.validation.source_grounding_gate import SourceGroundingReport
from src.validation.traceability_gate import TraceabilityGateError, enforce_no_question_rule


class TeachingUnitError(ValueError):
    """The source, scope or verified teaching contract is inconsistent."""


class AnnexureRow(StrictContractModel):
    annexure_id: str
    page: int = Field(ge=1)
    table_id: str
    row: int = Field(ge=1)

    @property
    def evidence_id(self) -> str:
        return f"form:{self.annexure_id}:{self.page}:{self.table_id}:{self.row}"


class ActivityScope(StrictContractModel):
    sequence: tuple[str, ...] = ()
    references: tuple[str, ...] = ()
    annexure_rows: tuple[AnnexureRow, ...] = ()


class TeachingEvidence(StrictContractModel):
    evidence_id: str
    source_kind: Literal["sop_body", "annexure"]
    citation: SourceCitation
    label: str
    original_statement: str
    source_spans: tuple[str, ...] = Field(min_length=1)
    requirement_id: str | None = None
    annexure_row: AnnexureRow | None = None
    verbatim_limits: tuple[str, ...] = ()
    exceptions: tuple[str, ...] = ()


FacetKind = Literal[
    "action", "prerequisite", "condition", "response", "criterion", "monitoring", "role",
    "record", "prohibition", "quantity", "exception", "technical_row", "source_clause", "reference",
]


class ProtectedFacet(StrictContractModel):
    facet_id: str
    evidence_id: str
    kind: FacetKind
    field: Literal["original_statement", "label", "verbatim_limits", "exceptions"]
    field_index: int | None = Field(default=None, ge=0)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    source_text: str
    values: tuple[str, ...] = ()
    unit: str | None = None
    comparator: str | None = None
    parent_id: str | None = None
    governed_by: tuple[str, ...] = ()


class TeachingLine(StrictContractModel):
    evidence_id: str
    facet_ids: tuple[str, ...] = Field(min_length=1)
    text: str = Field(min_length=1)


class TeachingUnit(StrictContractModel):
    unit_id: str
    sop_id: str
    source_sha256: str
    concept: str
    learning_objective: str
    source_requirement_ids: tuple[str, ...]
    action_sequence: tuple[str, ...]
    evidence: tuple[TeachingEvidence, ...]
    protected_facets: tuple[ProtectedFacet, ...]
    wording: tuple[TeachingLine, ...]
    fallback_wording: tuple[TeachingLine, ...]
    verification: Literal["verified_transformation", "verified_source", "source_fallback"]
    review_findings: tuple[str, ...] = ()


class TeachingUnitPlan(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    review_status: Literal["REVIEW REQUIRED"] = "REVIEW REQUIRED"
    sop_id: str
    source_sha256: str
    package_sha256: str
    watermark: str
    scope: tuple[ActivityScope, ...]
    outside_scope_requirement_ids: tuple[str, ...]
    units: tuple[TeachingUnit, ...] = Field(min_length=1)


class TeachingProposal(StrictContractModel):
    unit_id: str
    wording: tuple[TeachingLine, ...]


class TeachingProposalBatch(StrictContractModel):
    proposals: tuple[TeachingProposal, ...] = ()


class TransformationDecision(StrictContractModel):
    unit_id: str
    outcome: Literal["accepted", "rejected", "missing", "verified_default"]
    proposed_wording: tuple[TeachingLine, ...] | None
    reason: str


class TeachingTransformation(StrictContractModel):
    plan: TeachingUnitPlan
    decisions: tuple[TransformationDecision, ...]
    diagnostics: tuple[str, ...] = ()


@dataclass
class _EvidenceParts:
    evidence: TeachingEvidence
    facets: list[ProtectedFacet]
    wording: list[TeachingLine]
    fallback: list[TeachingLine]
    finding: str | None = None


_MEASURE = re.compile(
    r"(?P<comparator>[^0-9]*?)"
    r"(?P<first>[-−]?\d+(?:[.,]\d+)?)(?:\s*(?:[–—-]|to)\s*(?P<last>[-−]?\d+(?:[.,]\d+)?))?"
    r"[-\s]*(?P<unit>[^\d]+)$"
)
_CONTEXT_COMPARATOR = re.compile(r"\b(?:exceeds?|within|below|above|under|over)\s*$", re.I)
_NOTIFICATION = re.compile(r"\bnotify (?P<roles>[^,;.!?]+?)(?= to perform\b|[.;!?]|$)", re.I)
_JOINT_SIGNOFF = re.compile(r"\bjoint handover sign-off with (?P<roles>[^,;.!?]+)", re.I)
_FORM_ID = re.compile(r"\bFORM[-_][A-Z0-9]+(?:[-_][A-Z0-9]+)*\b", re.I)
_PROHIBITION = re.compile(r"\b(?:never|do not|must not|shall not|prohibited)\b", re.I)
_BEFORE = re.compile(r"\b(?:prior to|before)\s+[^,;.!?]+", re.I)
_REQUIRED_LIMIT = re.compile(r"\bmust remain\s+")


def _facet(
    evidence: TeachingEvidence, kind: FacetKind, start: int, end: int, *,
    field: Literal["original_statement", "label", "verbatim_limits", "exceptions"] = "original_statement",
    index: int | None = None, parent: str | None = None, governed_by: tuple[str, ...] = (),
    values: tuple[str, ...] = (), unit: str | None = None, comparator: str | None = None,
) -> ProtectedFacet:
    value = getattr(evidence, field)
    text = value if index is None else value[index]
    index_key = "" if index is None else f":{index}"
    return ProtectedFacet(
        facet_id=f"{evidence.evidence_id}:{field}{index_key}:{kind}:{start}-{end}",
        evidence_id=evidence.evidence_id, kind=kind, field=field, field_index=index,
        start=start, end=end, source_text=text[start:end], parent_id=parent,
        governed_by=governed_by, values=values, unit=unit, comparator=comparator,
    )


def _quantity_facets(
    evidence: TeachingEvidence, parent: ProtectedFacet,
) -> list[ProtectedFacet]:
    facets = []
    for witness in QUANTITY_RE.finditer(parent.source_text):
        measurement = _MEASURE.fullmatch(witness.group())
        context = _CONTEXT_COMPARATOR.search(parent.source_text[:witness.start()])
        comparator = (measurement["comparator"].strip() if measurement else "") or (
            context.group().strip() if context else None
        )
        facets.append(_facet(
            evidence, "quantity", parent.start + (context.start() if context else witness.start()),
            parent.start + witness.end(), field=parent.field, index=parent.field_index, parent=parent.facet_id,
            governed_by=parent.governed_by,
            values=tuple(value for value in measurement.group("first", "last") if value) if measurement else (),
            unit=measurement["unit"].strip() if measurement else None, comparator=comparator,
        ))
    return facets


def _line(evidence: TeachingEvidence, facets: list[ProtectedFacet], text: str) -> TeachingLine:
    return TeachingLine(evidence_id=evidence.evidence_id, facet_ids=tuple(f.facet_id for f in facets), text=text)


def _requirement_parts(
    evidence: TeachingEvidence, req: RequirementItem, lesson_kind: str, *, full_document: bool = False,
) -> _EvidenceParts:
    clauses = _teaching_boundaries(req, full_document)
    source = req.statement
    original_kind: FacetKind = {
        "equipment_table": "technical_row", "parameter_table": "technical_row", "records": "record",
        "definitions": "reference", "references": "reference",
    }.get(lesson_kind, "source_clause")
    facets: list[ProtectedFacet] = []
    wording: list[TeachingLine] = []
    fallback: list[TeachingLine] = []
    if lesson_kind == "roles" and any(
        normalized_text(evidence.label) in normalized_text(span) for span in evidence.source_spans
    ):
        role = _facet(evidence, "role", 0, len(evidence.label), field="label")
        facets.append(role)
        label_line = _line(evidence, [role], evidence.label)
        wording.append(label_line)
        fallback.append(label_line)

    # The governing clause remains visible alongside its dependent lines.
    governors = tuple(_facet(evidence, part.kind, part.start, part.end).facet_id for part in clauses
                      if part.kind in {"condition", "prerequisite"})
    roots = [_facet(evidence, part.kind, part.start, part.end,
                    governed_by=() if part.kind in {"condition", "prerequisite"} else governors)
             for part in clauses] if clauses else [_facet(evidence, original_kind, 0, len(source))]
    original_facets = []
    for index, root in enumerate(roots):
        if root.kind == "monitoring":
            root = root.model_copy(update={"governed_by": (roots[index - 1].facet_id,)})
        children = [root, *_quantity_facets(evidence, root)]
        for pattern, kind in (
            (_NOTIFICATION, "role"), (_JOINT_SIGNOFF, "role"), (_FORM_ID, "record"), (_PROHIBITION, "prohibition"),
            (_BEFORE, "prerequisite"), (_REQUIRED_LIMIT, "criterion"),
        ):
            if pattern is _BEFORE and root.kind in {"condition", "prerequisite", "monitoring"}:
                continue
            for match in pattern.finditer(root.source_text):
                start, end = match.span("roles") if kind == "role" else match.span()
                if pattern is _REQUIRED_LIMIT:
                    limit = QUANTITY_RE.match(root.source_text, end)
                    if not limit:
                        continue
                    end = limit.end()
                elif pattern is _PROHIBITION:
                    start, end = 0, len(root.source_text)
                children.append(_facet(
                    evidence, kind, root.start + start, root.start + end, parent=root.facet_id,
                    governed_by=root.governed_by,
                ))
        children = list({facet.facet_id: facet for facet in children}.values())
        original_facets.extend(children)
        if clauses:
            wording.append(_line(evidence, children, clauses[index].text))
    facets.extend(original_facets)
    original_line = _line(evidence, original_facets, source)
    fallback.append(original_line)
    if not clauses:
        wording.append(original_line)
    for field, kind in (("verbatim_limits", "criterion"), ("exceptions", "exception")):
        for index, detail in enumerate(getattr(evidence, field)):
            if not has_instruction(detail):
                continue
            protected = _facet(evidence, kind, 0, len(detail), field=field, index=index)
            detail_facets = [protected, *_quantity_facets(evidence, protected)]
            facets.extend(detail_facets)
            # Preserve the source field itself even when its display is shared with the statement.
            for variant in (wording, fallback):
                display = next((i for i, line in enumerate(variant) if detail in line.text), None)
                if display is None:
                    variant.append(_line(evidence, detail_facets, detail))
                else:
                    line = variant[display]
                    variant[display] = line.model_copy(update={
                        "facet_ids": (*line.facet_ids, *(f.facet_id for f in detail_facets)),
                    })
    finding = None
    if not clauses and original_kind == "source_clause" and lesson_kind not in {"scope", "definitions", "references"}:
        finding = f"{req.req_id}: kept the complete source clause because no controlled decomposition matched."
    return _EvidenceParts(evidence, facets, wording, fallback, finding)


def _teaching_boundaries(req: RequirementItem, full_document: bool = False) -> tuple[TeachingClause, ...]:
    """Preserve both complete sides of an explicitly documented decision."""
    clauses = teaching_clauses(req)
    if clauses or not full_document or req.presentation != "decision_flowchart" or table_fields(req):
        return clauses
    text = req.statement
    if not re.match(r"^(?:If|When|Unless)\b", text, re.I) or not (parts := conditional_parts(text)):
        return ()
    guard, response = parts
    return (TeachingClause("condition", 0, len(guard), guard.rstrip(" ,")),
            TeachingClause("response", len(guard), len(text), response[0].upper() + response[1:]))


def _annexure_parts(criterion: AnnexureCriterion, row: AnnexureRow) -> _EvidenceParts:
    evidence = TeachingEvidence(
        evidence_id=row.evidence_id, source_kind="annexure",
        citation=SourceCitation(section=criterion.section, page=row.page), label=criterion.activity,
        original_statement=criterion.criterion, source_spans=(criterion.activity, criterion.criterion),
        annexure_row=row,
    )
    label = _facet(evidence, "source_clause", 0, len(evidence.label), field="label")
    acceptance = _facet(evidence, "criterion", 0, len(evidence.original_statement))
    facets = [label, acceptance, *_quantity_facets(evidence, acceptance)]
    line = _line(evidence, facets, f"Original annexure checklist ({criterion.citation}) — "
                 f"{criterion.activity}: {criterion.criterion}")
    return _EvidenceParts(evidence, facets, [line], [line])


def prepare_teaching_units(
    package: IntermediateJSONPackage, grounding: SourceGroundingReport, settings: Settings, *,
    scope: tuple[ActivityScope, ...], annexure_criteria: tuple[AnnexureCriterion, ...] = (),
) -> TeachingUnitPlan:
    """Derive verified text options from an eligible inventory and its strict source gate."""
    metadata = package.document_metadata
    eligibility = evaluate_eligibility(package, settings)
    requirements = {
        req.req_id: req for group in eligibility.eligible_requirements_by_module.values() for req in group
    }
    claims = {claim.requirement_id: claim for claim in grounding.claim_evidence}
    if (not grounding.passed or grounding.status != "PASS" or not grounding.strict_mode or grounding.issues
            or grounding.sop_id != metadata.sop_id or len(claims) != len(grounding.claim_evidence)
            or claims.keys() != requirements.keys()
            or grounding.extracted_requirements_count != sum(len(module.requirements) for module in package.modules)):
        raise TeachingUnitError("The teaching sidecar requires complete, unique claims from strict source PASS.")
    for key, req in requirements.items():
        claim = claims[key]
        if (claim.status != "verified" or claim.source != req.source or claim.action_or_condition != req.statement
                or claim.group_label != req.group_label or not any(span.strip() for span in claim.source_spans)):
            raise TeachingUnitError(f"{key} has no matching verified source claim.")
    essential = frozenset(key for key, value in source_categories(package).items() if value == "A")
    lessons = compose_lessons(eligibility, essential_ids=essential)
    lesson_entries = [(req.req_id, lesson.kind) for lesson in lessons for entry in lesson.entries
                      for req in (entry.primary, *entry.aliases)]
    lesson_titles = {lesson.kind: lesson.title for lesson in lessons}
    order = {key: index for index, (key, _) in enumerate(lesson_entries)}
    kinds = dict(lesson_entries)
    full_document = {key for activity in scope for key in (*activity.sequence, *activity.references)} == requirements.keys()
    scoped_sequence = [key for activity in scope for key in activity.sequence]
    sequence_ids = set(scoped_sequence)
    if (len(scoped_sequence) != len(sequence_ids) or any(key not in order for key in scoped_sequence)
            or scoped_sequence != sorted(scoped_sequence, key=order.__getitem__)):
        raise TeachingUnitError("The requested sequence duplicates, changes or exceeds verified lesson order.")
    annexures = {item.annexure_id: item for item in package.annexures}
    rows = {(row.annexure_id, row.page, row.table_id, row.row): row for row in annexure_criteria}
    if len(rows) != len(annexure_criteria):
        raise TeachingUnitError("Annexure evidence contains duplicate row locations.")
    units = []
    included: set[str] = set()
    for activity in scope:
        ids = (*activity.sequence, *activity.references)
        if not ids or len(ids) != len(set(ids)) or any(key not in requirements for key in ids):
            raise TeachingUnitError("A teaching activity must reference unique eligible requirement IDs.")
        if any(kinds[key] in {"readiness", "procedure", "decision"} and key not in sequence_ids
               for key in activity.references):
            raise TeachingUnitError("Ordered source operations cannot be represented exclusively as references.")
        parts = []
        for key in ids:
            req = requirements[key]
            claim = claims[key]
            evidence = TeachingEvidence(
                evidence_id=f"requirement:{key}", requirement_id=key, source_kind="sop_body",
                citation=req.source.model_copy(deep=True), label=req.group_label, original_statement=req.statement,
                verbatim_limits=tuple(req.verbatim_limits), exceptions=tuple(req.exceptions),
                source_spans=tuple(claim.source_spans),
            )
            parts.append(_requirement_parts(evidence, req, kinds[key], full_document=full_document))
        seen_rows = set()
        for row in activity.annexure_rows:
            location = (row.annexure_id, row.page, row.table_id, row.row)
            criterion, annexure = rows.get(location), annexures.get(row.annexure_id)
            if (location in seen_rows or criterion is None or annexure is None
                    or not annexure.source.page <= row.page <= (annexure.source.page_end or annexure.source.page)
                    or criterion.section != annexure.source.section
                    or not (criterion.activity.strip() and criterion.criterion.strip())):
                raise TeachingUnitError(f"No unique, cited original checklist row for {row.evidence_id}.")
            seen_rows.add(location)
            parts.append(_annexure_parts(criterion, row))
        identity = json.dumps([metadata.source_sha256, activity.model_dump(mode="json")], sort_keys=True)
        label = requirements[ids[0]].group_label
        if full_document and len(ids) > 1 and len({requirements[key].source.section for key in ids}) == 1:
            label = requirements[ids[0]].source.section
        elif full_document and len(ids) > 1 and len({kinds[key] for key in ids}) == 1:
            label = lesson_titles[kinds[ids[0]]]
        wording = tuple(line for part in parts for line in part.wording)
        fallback = tuple(line for part in parts for line in part.fallback)
        objective = f"Follow the documented sequence for {label}." if activity.sequence else (
            f"Use the documented requirements for {label}."
        )
        try:
            enforce_no_question_rule("\n".join([label, objective, *(line.text for line in (*wording, *fallback))]))
        except TraceabilityGateError as exc:
            raise TeachingUnitError("The selected teaching scope violates the No-Question Rule.") from exc
        units.append(TeachingUnit(
            unit_id="TU-" + sha256(identity.encode()).hexdigest()[:20],
            sop_id=metadata.sop_id, source_sha256=metadata.source_sha256,
            concept=label, learning_objective=objective, source_requirement_ids=ids,
            action_sequence=tuple(f"requirement:{key}" for key in activity.sequence),
            evidence=tuple(part.evidence for part in parts),
            protected_facets=tuple(facet for part in parts for facet in part.facets),
            wording=wording, fallback_wording=fallback,
            verification="verified_transformation" if wording != fallback else "verified_source",
            review_findings=tuple(part.finding for part in parts if part.finding),
        ))
        included.update(ids)
    if not units or len({unit.unit_id for unit in units}) != len(units):
        raise TeachingUnitError("A teaching plan needs unique activities and at least one teaching unit.")
    return TeachingUnitPlan(
        sop_id=metadata.sop_id, source_sha256=metadata.source_sha256, package_sha256=package_digest(package),
        watermark=eligibility.watermark_banner, scope=scope,
        outside_scope_requirement_ids=tuple(key for key in requirements if key not in included),
        units=tuple(units),
    )


_TEMPORAL_REL_RE = re.compile(r"\b(?:before|prior\s+to|until|after|unless)\b", re.I)
_RESTRICTIVE_RE = re.compile(r"\b(?:only|never|unless|must\s+not|shall\s+not|do\s+not|prohibited|exempt)\b", re.I)
_UNIT_WORD_RE = re.compile(r"[a-z0-9-]+")
_UNIT_STOPWORDS = frozenset(
    "a an and are as at be by for from has have in into is it its of on or per that the this to with".split()
)


def _unit_content_tokens(text: str) -> list[str]:
    norm = normalized_text(text)
    for long_form, short_form in (
        ("standard operating procedure", "sop"),
        ("certificate of analysis", "coa"),
        ("quality control laboratories", "qc labs"),
        ("quality control", "qc"),
        ("preventive maintenance", "pm"),
        ("for example", "e.g."),
    ):
        norm = norm.replace(long_form, short_form)
    return [t for t in _UNIT_WORD_RE.findall(norm) if len(t) > 2 and t not in _UNIT_STOPWORDS]


def _verify_line_paraphrase(
    line: TeachingLine,
    expected: TeachingLine,
    evidence: TeachingEvidence,
    facet_map: dict[str, ProtectedFacet],
) -> tuple[bool, str]:
    if not line.text.strip():
        return False, f"Empty wording line for {line.evidence_id}."
    try:
        enforce_no_question_rule(line.text)
    except TraceabilityGateError:
        return False, f"Prohibited question or assessment wording in {line.evidence_id}."
    if evidence.source_kind == "annexure":
        return False, f"Original annexure checklist wording for {line.evidence_id} must remain intact."

    cand_norm = normalized_text(line.text)
    exp_norm = normalized_text(expected.text)
    orig_table = parse_table_fields(evidence.original_statement)
    if orig_table and expected.text == evidence.original_statement:
        cand_table = parse_table_fields(line.text)
        if not cand_table or [k for k, _ in cand_table] != [k for k, _ in orig_table]:
            return False, f"Technical table structure changed for {line.evidence_id}."

    # Validate temporal and restrictive polarity consistency per line.
    exp_temporals = {m.group().casefold() for m in _TEMPORAL_REL_RE.finditer(exp_norm)}
    cand_temporals = {m.group().casefold() for m in _TEMPORAL_REL_RE.finditer(cand_norm)}
    if exp_temporals != cand_temporals:
        return False, f"Temporal or conditional relation changed for {line.evidence_id}."

    exp_restricts = {m.group().casefold() for m in _RESTRICTIVE_RE.finditer(exp_norm)}
    cand_restricts = {m.group().casefold() for m in _RESTRICTIVE_RE.finditer(cand_norm)}
    if not cand_restricts <= exp_restricts:
        return False, f"Unsupported restrictive qualifier introduced in {line.evidence_id}."

    # Validate every bound ProtectedFacet attached to this line.
    cand_q_keys = {quantity_key(m.group()) for m in QUANTITY_RE.finditer(line.text)}
    for fid in line.facet_ids:
        facet = facet_map[fid]
        if facet.kind == "quantity":
            exp_q = quantity_key(facet.source_text)
            if exp_q not in cand_q_keys and re.sub(r"\s+", "", exp_q) not in re.sub(r"\s+", "", cand_norm):
                return False, f"Protected quantity '{facet.source_text}' altered or missing in {line.evidence_id}."
            if facet.unit and normalized_text(facet.unit) not in cand_norm:
                return False, f"Protected unit '{facet.unit}' missing in {line.evidence_id}."
            if facet.comparator in {"≤", "<", "≥", ">", "±"} and facet.comparator not in line.text:
                alt = {"≤": "<=", "≥": ">="}.get(facet.comparator)
                if not alt or alt not in line.text:
                    return False, f"Protected comparator '{facet.comparator}' changed in {line.evidence_id}."
        elif facet.kind == "prohibition":
            if not _PROHIBITION.search(line.text):
                return False, f"Prohibition weakened or removed in {line.evidence_id}."
        elif facet.kind == "role":
            role_tokens = [tok for tok in _unit_content_tokens(facet.source_text)]
            if role_tokens and not all(tok in cand_norm for tok in role_tokens):
                return False, f"Responsible role '{facet.source_text}' missing or altered in {line.evidence_id}."
        elif facet.kind == "record":
            for form_id in _FORM_ID.findall(facet.source_text):
                if form_id.casefold() not in cand_norm:
                    return False, f"Required form '{form_id}' missing in {line.evidence_id}."
        elif facet.kind == "exception":
            exc_tokens = _unit_content_tokens(facet.source_text)
            if exc_tokens and sum(1 for t in exc_tokens if t in cand_norm) < max(1, int(len(exc_tokens) * 0.7)):
                return False, f"Required exception altered or omitted in {line.evidence_id}."

    # Preserve canonical action verbs and reject vague/invented substitutions.
    exp_actions = set(_canonical_actions_in(expected.text))
    cand_actions = set(_canonical_actions_in(line.text))
    if exp_actions and not exp_actions <= cand_actions:
        return False, f"Mandatory operational action missing in {line.evidence_id}."

    exp_toks = set(_unit_content_tokens(expected.text))
    cand_toks = set(_unit_content_tokens(line.text))
    if exp_toks and cand_toks:
        precision = len(exp_toks & cand_toks) / len(cand_toks)
        recall = len(exp_toks & cand_toks) / len(exp_toks)
        if precision < 0.65 or recall < 0.45:
            return False, f"Unverified paraphrase or unsupported content in {line.evidence_id}."

    return True, ""


def _verify_unit_proposal_semantics(
    unit: TeachingUnit,
    proposal: TeachingProposal,
    matching_option: tuple[TeachingLine, ...],
) -> tuple[bool, str]:
    evidence_map = {item.evidence_id: item for item in unit.evidence}
    facet_map = {facet.facet_id: facet for facet in unit.protected_facets}
    for line, expected in zip(proposal.wording, matching_option, strict=True):
        if line.text == expected.text:
            continue
        ev = evidence_map[line.evidence_id]
        ok_line, reason = _verify_line_paraphrase(line, expected, ev, facet_map)
        if not ok_line:
            return False, reason

    # Whole-requirement proposition & protected-fact verification per SOP requirement.
    lines_by_ev: dict[str, list[str]] = {}
    for line in proposal.wording:
        lines_by_ev.setdefault(line.evidence_id, []).append(line.text)
    for ev_id, texts in lines_by_ev.items():
        ev = evidence_map[ev_id]
        if ev.source_kind != "sop_body" or not ev.requirement_id:
            continue
        req = RequirementItem(
            req_id=ev.requirement_id,
            group_label=ev.label,
            statement=ev.original_statement,
            verbatim_limits=list(ev.verbatim_limits),
            exceptions=list(ev.exceptions),
            source=ev.citation,
            presentation="table" if parse_table_fields(ev.original_statement) else "step_sequence",
            visual_asset_ids=[],
            eligibility={"include_in_ppt": True, "reason": None},
        )
        understanding = _understand_requirement("M04" if ev_id in unit.action_sequence else "M01", req)
        facts = _extract_protected_facts(req, understanding.main_topic, understanding)
        ok_pf, pf_errs = _verify_protected_facts_local(
            texts,
            facts,
            ev.original_statement,
            group_label=ev.label,
            extra_preserved_fields=[*ev.verbatim_limits, *ev.exceptions],
        )
        if not ok_pf:
            return False, f"Protected SOP fact check failed for {ev.requirement_id}: {pf_errs[0]}"
        props = extract_propositions(req, understanding.main_topic)
        ok_prop, prop_errs = verify_propositions(props, "\n".join(texts), group_label=ev.label)
        if not ok_prop:
            return False, f"Semantic proposition check failed for {ev.requirement_id}: {prop_errs[0]}"

    return True, "Paraphrased wording verified against protected facts and semantic propositions."


def _use_fallback(unit: TeachingUnit, reason: str) -> TeachingUnit:
    return unit.model_copy(update={
        "wording": unit.fallback_wording, "verification": "source_fallback",
        "review_findings": (*unit.review_findings, reason),
    })


def _rejection_reason(unit: TeachingUnit, proposal: TeachingProposal) -> str:
    covered = {facet.facet_id for facet in unit.protected_facets}
    supplied = [key for line in proposal.wording for key in line.facet_ids]
    if set(supplied) != covered or len(supplied) != len(covered):
        return "Protected source facets are missing, duplicated or outside this unit."
    mapping = tuple((line.evidence_id, line.facet_ids) for line in proposal.wording)
    matching_option = next((option for option in (unit.wording, unit.fallback_wording)
                            if mapping == tuple((line.evidence_id, line.facet_ids) for line in option)), None)
    if matching_option is None:
        return "Source attribution, condition scope or ordered facet mapping changed."
    ok, reason = _verify_unit_proposal_semantics(unit, proposal, matching_option)
    if ok:
        return ""
    return reason


def apply_teaching_proposals(
    baseline: TeachingUnitPlan, batch: TeachingProposalBatch | None = None,
) -> TeachingTransformation:
    """Compare untrusted proposals against a baseline rebuilt from trusted source inputs."""
    if batch is None:
        return TeachingTransformation(plan=baseline, decisions=tuple(
            TransformationDecision(unit_id=unit.unit_id, outcome="verified_default", proposed_wording=None,
                                   reason="Used the deterministic source-proven wording.")
            for unit in baseline.units
        ))
    proposals = {proposal.unit_id: proposal for proposal in batch.proposals}
    malformed = len(proposals) != len(batch.proposals) or not proposals.keys() <= {
        unit.unit_id for unit in baseline.units
    }
    units = []
    decisions = []
    for unit in baseline.units:
        proposal = proposals.get(unit.unit_id)
        wording = proposal.wording if proposal else None
        if malformed:
            outcome, reason = "rejected", "The proposal batch contains duplicate or out-of-scope teaching-unit IDs."
            current = _use_fallback(unit, reason)
        elif proposal is None:
            outcome, reason = "missing", "The response omitted this teaching unit."
            current = _use_fallback(unit, reason)
        elif wording == unit.wording or wording == unit.fallback_wording:
            outcome, reason = "accepted", "Wording and ordered source-facet mappings match a source-proven option."
            current = unit if wording == unit.wording else _use_fallback(unit, "Source wording selected.")
        else:
            rejection = _rejection_reason(unit, proposal)
            if not rejection:
                outcome = "accepted"
                reason = "Paraphrased wording verified against protected facts and semantic propositions."
                current = unit.model_copy(update={
                    "wording": tuple(proposal.wording),
                    "verification": "verified_transformation",
                })
            else:
                outcome, reason = "rejected", rejection
                current = _use_fallback(unit, reason)
        units.append(current)
        decisions.append(TransformationDecision(
            unit_id=unit.unit_id, outcome=outcome, proposed_wording=wording, reason=reason,
        ))
    return TeachingTransformation(plan=baseline.model_copy(update={"units": tuple(units)}),
                                  decisions=tuple(decisions))


def validate_teaching_units(plan: TeachingUnitPlan, baseline: TeachingUnitPlan) -> None:
    """Validate saved sidecar coverage, provenance and wording against a freshly derived baseline."""
    if plan.model_dump(exclude={"units"}) != baseline.model_dump(exclude={"units"}):
        raise TeachingUnitError("Teaching scope, source or review policy changed.")
    if tuple(unit.unit_id for unit in plan.units) != tuple(unit.unit_id for unit in baseline.units):
        raise TeachingUnitError("Teaching units are missing, duplicated, reordered or out of scope.")
    for unit, expected in zip(plan.units, baseline.units, strict=True):
        fields = {"wording", "verification", "review_findings"}
        if unit.model_dump(exclude=fields) != expected.model_dump(exclude=fields):
            raise TeachingUnitError(f"{unit.unit_id}: source evidence, protected facets or sequence changed.")
        expected_wording = expected.fallback_wording if unit.verification == "source_fallback" else expected.wording
        if unit.wording != expected_wording:
            if unit.verification != "verified_transformation":
                raise TeachingUnitError(f"{unit.unit_id}: wording or protected-facet visibility changed.")
            rejection = _rejection_reason(expected, TeachingProposal(unit_id=unit.unit_id, wording=unit.wording))
            if rejection:
                raise TeachingUnitError(f"{unit.unit_id}: {rejection}")
        elif unit.verification != "source_fallback" and unit.verification != expected.verification:
            raise TeachingUnitError(f"{unit.unit_id}: wording or protected-facet visibility changed.")
        findings = expected.review_findings
        if unit.verification == "source_fallback":
            if unit.review_findings[:-1] != findings or not unit.review_findings or not unit.review_findings[-1].strip():
                raise TeachingUnitError(f"{unit.unit_id}: the reason for source fallback is missing.")
        elif unit.review_findings != findings:
            raise TeachingUnitError(f"{unit.unit_id}: source review findings changed.")


def suggest_teaching_units(
    baseline: TeachingUnitPlan, settings: Settings, *, client: Any = None,
) -> TeachingTransformation:
    """Explicitly request bounded candidates from the configured provider, or inject a replay."""
    diagnostics = []
    candidates = []
    try:
        provider = client if client is not None else create_instructor_client(settings)
    except (LLMProviderError, LLMRateLimitError, ValueError):
        provider = None
        diagnostics.append("The configured teaching suggestion provider is unavailable.")
    if provider is not None:
        for unit in baseline.units:
            payload = json.dumps({
                "unit_id": unit.unit_id,
                "action_sequence": unit.action_sequence,
                "evidence": [{
                    "evidence_id": item.evidence_id, "source_kind": item.source_kind,
                    "citation": item.citation.model_dump(mode="json"), "label": item.label,
                    "original_statement": item.original_statement,
                } for item in unit.evidence],
                "protected_meaning": [(
                    facet.kind, facet.source_text,
                ) for facet in unit.protected_facets if facet.kind not in {"source_clause", "technical_row"}],
                "wording": [item.model_dump(mode="json") for item in unit.wording],
                "fallback_wording": [item.model_dump(mode="json") for item in unit.fallback_wording],
            }, ensure_ascii=False, separators=(",", ":"))
            if len(payload) > 14000:
                diagnostics.append(f"{unit.unit_id}: source options exceeded the provider request budget.")
                continue
            try:
                response = call_structured_completion(
                    provider, settings=settings, response_model=TeachingProposal,
                    messages=[
                        {"role": "system", "content": (
                            "Propose concise employee teaching content. Return the supplied unit_id and ordered "
                            "wording lines with their exact evidence_id and facet_ids. Select the supplied "
                            "wording or fallback_wording, or suggest a concise version with the same protected "
                            "actions, roles, conditions, exact technical values, exclusions, and order. "
                            "Keep annexure criteria attributed to their form. Do not add instructions or questions. "
                            "Unverified language will be discarded."
                        )},
                        {"role": "user", "content": payload},
                    ],
                )
            except (LLMProviderError, LLMRateLimitError, ValueError):
                diagnostics.append(f"{unit.unit_id}: the structured teaching suggestion failed.")
                continue
            if response.unit_id != unit.unit_id:
                diagnostics.append(f"{unit.unit_id}: the response referred to a different teaching unit.")
                continue
            candidates.append(response)
    result = apply_teaching_proposals(baseline, TeachingProposalBatch(proposals=tuple(candidates)))
    return result.model_copy(update={"diagnostics": tuple(diagnostics)})

