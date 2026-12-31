"""Produce a constrained, source-verifiable direct PowerPoint teaching plan."""

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Literal

from pydantic import Field

from src.core.config import Settings
from src.core.requirement_text import has_instruction, is_technical_limit, parse_table_fields
from src.core.schemas import IntermediateJSONPackage, RequirementItem, StrictContractModel
from src.first_stage.classifier import (
    LLMProviderError, LLMRateLimitError, LLMResponseValidationError,
    call_structured_completion, create_instructor_client,
)
from src.first_stage.source_obligations import normalized_text
from src.ppt_builder.composition import Lesson, conditional_parts, table_fields
from src.ppt_builder.layouts import LayoutKind, select_layout
from src.ppt_builder.operational_wording import compact_operational_points
from src.prompt_engine.compiler import format_page_citation
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.semantic_propositions import _canonical_actions_in, extract_propositions, verify_propositions
from src.prompt_engine.training_content import (
    SummarizationMode,
    TrainingContentPackage,
    _extract_protected_facts,
    _understand_requirement,
    _verify_protected_facts_local,
    prepare_training_content,
)
from src.validation.traceability_gate import TraceabilityGateError, enforce_no_question_rule

TrainingMode = Literal["concise", "balanced", "comprehensive"]
ContentCategory = Literal["A", "B", "C"]
_BACKGROUND = re.compile(r"^(?:purpose|background|introduction|overview|objective)s?\s*$", re.I)
_REFERENCE = re.compile(r"^(?:definitions?(?: and abbreviations)?|abbreviations|glossary|terminology|references?|bibliography|related documents)\s*$", re.I)
_BINDING = re.compile(
    r"\b(?:must|shall|required?|never|always|only|except|unless|if|until|prohibited|mandatory|"
    r"comply|ensure|verify|notify|escalate|quarantine|retain|recording|prior to|"
    r"responsib\w*|whichever)\b",
    re.I,
)
_EXPLANATORY = re.compile(
    r"^(?:this (?:standard operating procedure(?: \(SOP\))?|SOP|procedure|document) "
    r"(?:establishes|defines|describes|provides|outlines|sets out|governs|covers)|"
    r"the (?:purpose|objective) of this|adherence (?:ensures|supports|helps)|"
    r"compliance (?:prevents|supports|helps)|this (?:helps|supports))\b",
    re.I,
)
_SENTENCE_BOUNDARY = re.compile(r"(?<!\b[A-Za-z]\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<=[.!?])\s+(?=[A-Z])")
_CLAUSE_BOUNDARY = re.compile(r"(?<=[;])\s+(?=[A-Za-z])")
_ACTION_BOUNDARY = re.compile(
    r"(?<=,)\s+(?=(?:and\s+)?(?:affix|apply|attach|bleed|check|close|confirm|count|drain|"
    r"inspect|label|log|open|place|record|remove|restore|retain|seal|switch|test|transfer|verify|wipe)\b)",
    re.I,
)
_COMPOUND_PROHIBITION = re.compile(r"\b(?:never|do not|must not|shall not|prohibited)\b", re.I)
_BACKGROUND_PREFIX = re.compile(
    r"^(?:This (?:Standard Operating Procedure(?: \(SOP\))?|SOP|procedure|document) "
    r"(?:establishes standardized rules for|sets out the requirements for|describes|covers|outlines|defines))\s+", re.I,
)
_REQUEST_LIMIT = 14000
_OBJECTIVES = {
    "scope": "Recognize the scope of the work.",
    "roles": "Identify who performs and verifies the work.",
    "equipment": "Use the specified equipment and materials.",
    "equipment_table": "Identify the specified equipment and controls.",
    "safety": "Apply the documented safety precautions.",
    "readiness": "Complete the required readiness checks.",
    "procedure": "Follow the documented sequence and its prerequisites.",
    "parameters": "Apply the documented acceptance criteria.",
    "parameter_table": "Apply the documented limits and responses.",
    "decision": "Match the source condition to the required response.",
    "control": "Respond to documented exceptions and deviations.",
    "records": "Complete the required records.",
    "definitions": "Refer to the source terminology.",
    "references": "Locate the source references.",
}


class TeachingSection(StrictContractModel):
    kind: Literal["action", "context", "criterion", "condition", "response", "role", "record", "warning", "reference"]
    text: str


class TeachingPoint(StrictContractModel):
    source: RequirementItem
    alias_ids: tuple[str, ...] = ()
    category: ContentCategory
    text: tuple[str, ...] = Field(min_length=1)
    citation: str
    sections: tuple[TeachingSection, ...] = ()


class TrainingTopic(StrictContractModel):
    topic_id: int
    kind: str
    title: str
    learning_objective: str
    placement: Literal["main", "supporting"]
    layout: LayoutKind
    animation: Literal["ordered_reveal", "static"]
    teaching_points: tuple[TeachingPoint, ...]


class TrainingSlidePlan(StrictContractModel):
    schema_version: Literal["1.0", "1.1", "1.2"] = "1.2"
    sop_id: str
    source_sha256: str
    package_sha256: str
    mode: TrainingMode
    topics: tuple[TrainingTopic, ...]
    suggested_main_slides: int | None = None
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True)
class StoryboardAudit:
    provider_invocations: int = 0
    responses: int = 0
    proposed_topics: int = 0
    validated_topics: int = 0
    rejected_topics: int = 0
    applied_topic_ids: tuple[int, ...] = ()
    teaching_text_changes: int = 0
    fallback_topics: int = 0
    error: str | None = None


class _PointProposal(StrictContractModel):
    requirement_id: str
    text: list[str] = Field(min_length=1, max_length=16)


class _TopicProposal(StrictContractModel):
    topic_id: int
    title: str
    learning_objective: str
    layout: LayoutKind
    teaching_points: list[_PointProposal]


class _StoryboardProposal(StrictContractModel):
    topics: list[_TopicProposal]
    suggested_main_slides: int | None = Field(default=None, ge=1)


def _normalized(text: str) -> str:
    return " ".join(text.split())


def _heading(section: str) -> str:
    return re.sub(r"^(?:section\s+)?\d+(?:\.\d+)*\s*[:—–-]?\s*", "", section, flags=re.I)


def classify_content(module_id: str, req: RequirementItem) -> ContentCategory:
    """Default to essential. Keep glossary definitions and bibliography references properly typed."""
    text = req.statement
    sec_head = _heading(req.source.section)
    if module_id == "M01" and _REFERENCE.fullmatch(sec_head):
        return "C"
    if module_id == "M01" and re.search(r"\b(?:definitions?|abbreviations?|glossary|terminology)\b", sec_head, re.I):
        # A definition only becomes an essential mandate if it directs personnel with must/shall/never/prohibited.
        if re.search(r"\b(?:must|shall|never|prohibited|do\s+not)\b", text, re.I) or is_technical_limit(text):
            return "A"
        return "B"
    if module_id != "M01" or table_fields(req) or any(
        has_instruction(value) for value in (*req.verbatim_limits, *req.exceptions)
    ) or _BINDING.search(text) or is_technical_limit(text):
        return "A"
    if (_BACKGROUND.fullmatch(sec_head) and not re.search(r"\d|[<>≤≥±]", text)
            and _sentences(text) and all(_EXPLANATORY.match(sentence) for sentence in _sentences(text))):
        return "B"
    return "A"


def source_categories(package: IntermediateJSONPackage) -> dict[str, ContentCategory]:
    return {req.req_id: classify_content(module.module_id, req) for module in package.modules
            for req in module.requirements if req.eligibility.include_in_ppt}


def _sentences(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in _SENTENCE_BOUNDARY.split(text) if part.strip())


def _ordered_sentences(choices: tuple[str, ...], text: str) -> bool:
    sentences = iter(map(_normalized, _sentences(text)))
    return bool(choices) and all(_normalized(part) in sentences for part in choices)


def _background_options(text: str) -> tuple[tuple[str, ...], ...]:
    """Strip document framing while retaining the entire substantive phrase."""
    sentences = _sentences(text)
    short = []
    for sentence in sentences:
        body = _BACKGROUND_PREFIX.sub("", sentence, count=1)
        short.append(body[0].upper() + body[1:])
    return tuple(dict.fromkeys((tuple(short), tuple(short[:1])))) if tuple(short) != sentences else ()


def teaching_sections(point: TeachingPoint, lesson_kind: str) -> tuple[TeachingSection, ...]:
    """Type visible content without inventing or discarding text."""
    text = " ".join(point.text)
    if lesson_kind == "decision":
        colon_idx = next(
            (idx for idx, part in enumerate(point.text[:-1]) if part.rstrip().endswith(":")),
            None,
        )
        if colon_idx is not None:
            return (
                TeachingSection(kind="condition", text=" ".join(p.rstrip() for p in point.text[: colon_idx + 1])),
                TeachingSection(kind="response", text=" ".join(p.rstrip() for p in point.text[colon_idx + 1 :])),
            )
        if boundary := conditional_parts(text):
            return (TeachingSection(kind="condition", text=boundary[0].rstrip()),
                    TeachingSection(kind="response", text=boundary[1]))
    kind = {
        "scope": "context", "roles": "role", "records": "record",
        "parameters": "criterion", "parameter_table": "criterion", "equipment_table": "criterion",
        "definitions": "reference", "references": "reference",
    }.get(lesson_kind, "action")
    if lesson_kind in {"safety", "control"}:
        kind = "condition" if re.search(r"\b(?:before|prior to|until)\b", text, re.I) and not re.search(
            r"\b(?:never|do not|must not|shall not)\b", text, re.I) else "warning"
    return tuple(TeachingSection(kind=kind, text=part) for part in point.text)


_RESTRICTIVE_TRIGGERS = re.compile(
    r"\b(?:only|never|unless|must\s+not|shall\s+not|do\s+not|prohibited|exempt)\b",
    re.I,
)
_CONTENT_WORD_RE = re.compile(r"[a-z0-9-]+")
_VERIFY_STOPWORDS = frozenset(
    "a an and are as at be by for from has have in into is it its of on or per that the this to with".split()
)


def _content_tokens(text: str) -> list[str]:
    return [
        tok for tok in _CONTENT_WORD_RE.findall(normalized_text(text))
        if len(tok) > 2 and tok not in _VERIFY_STOPWORDS
    ]


def _verify_condensed_teaching_point(point: TeachingPoint, req: RequirementItem) -> bool:
    """Validate paraphrased/condensed points via protected facts and semantic propositions."""
    joined = " ".join(point.text).strip()
    if not joined:
        return False
    try:
        enforce_no_question_rule(joined)
    except TraceabilityGateError:
        return False

    orig_table = table_fields(req)
    if orig_table:
        if len(point.text) != 1:
            return False
        cand_table = parse_table_fields(point.text[0])
        if not cand_table or [k for k, _ in cand_table] != [k for k, _ in orig_table]:
            return False

    orig_restricts = {m.group().casefold() for m in _RESTRICTIVE_TRIGGERS.finditer(req.statement)}
    cand_restricts = {m.group().casefold() for m in _RESTRICTIVE_TRIGGERS.finditer(joined)}
    if not cand_restricts <= orig_restricts:
        return False

    # Preserve step ordering and completeness across multi-bullet outputs.
    compact = compact_operational_points(req)
    if compact and set(point.text) < set(compact):
        return False
    if len(point.text) > 1:
        if compact and len(point.text) == len(compact) and set(point.text) == set(compact) and point.text != compact:
            return False
        norm_stmt = normalized_text(req.statement)
        prev_pos = -1
        for line in point.text:
            tokens = [t for t in _content_tokens(line) if t in norm_stmt]
            if not tokens:
                continue
            pos = norm_stmt.find(tokens[0])
            if pos >= 0:
                if pos < prev_pos:
                    return False
                prev_pos = pos

    orig_actions = set(_canonical_actions_in(req.statement))
    cand_actions = set(_canonical_actions_in(joined))
    if orig_actions and not orig_actions <= cand_actions:
        return False

    understanding = _understand_requirement("M04" if req.presentation == "step_sequence" else "M01", req)
    facts = _extract_protected_facts(req, understanding.main_topic, understanding)
    ok_pf, _ = _verify_protected_facts_local(
        list(point.text),
        facts,
        req.statement,
        group_label=req.group_label,
        extra_preserved_fields=[*req.verbatim_limits, *req.exceptions],
    )
    if not ok_pf:
        return False
    props = extract_propositions(req, understanding.main_topic)
    ok_prop, _ = verify_propositions(props, "\n".join(point.text), group_label=req.group_label)
    if not ok_prop:
        return False

    orig_toks = set(_content_tokens(req.statement))
    cand_toks = set(_content_tokens(joined))
    if not orig_toks or not cand_toks:
        return True
    precision = len(orig_toks & cand_toks) / len(cand_toks)
    recall = len(orig_toks & cand_toks) / len(orig_toks)
    return precision >= 0.65 and recall >= 0.45


def verify_point(point: TeachingPoint, req: RequirementItem, category: ContentCategory, mode: TrainingMode,
                 *, allow_compact: bool = True, allow_background_rewrite: bool = True) -> bool:
    if point.source != req or point.category != category or point.citation != (
        f"{req.source.section} | {format_page_citation(req.source)}"
    ) or any(not part.strip() for part in point.text):
        return False
    full = _normalized(" ".join(point.text)) == _normalized(req.statement)
    if full:
        return True
    if table_fields(req):
        if mode != "comprehensive" and allow_compact and allow_background_rewrite:
            return _verify_condensed_teaching_point(point, req)
        return False
    if category == "B" and mode != "comprehensive":
        if _ordered_sentences(point.text, req.statement) or (
            allow_background_rewrite and point.text in _background_options(req.statement)
        ):
            return True
        if allow_compact and allow_background_rewrite:
            return _verify_condensed_teaching_point(point, req)
        return False
    if category == "A" and mode != "comprehensive" and allow_compact:
        compact = compact_operational_points(req, extended=allow_background_rewrite)
        if compact and _normalized(" ".join(point.text)) == _normalized(" ".join(compact)):
            return True
        if allow_background_rewrite:
            return _verify_condensed_teaching_point(point, req)
    return False


def _source_point(req: RequirementItem, aliases: tuple[RequirementItem, ...],
                  category: ContentCategory, mode: TrainingMode) -> TeachingPoint:
    text = (req.statement,)
    if category == "B" and mode != "comprehensive":
        sentences = _sentences(req.statement)
        if len(sentences) > 1 and sentences[0].endswith("."):
            text = sentences[:1]
    elif category == "A" and not table_fields(req) and req.presentation in {"step_sequence", "checklist"}:
        text = tuple(part.strip() for part in _CLAUSE_BOUNDARY.split(req.statement) if part.strip())
        if mode != "comprehensive" and (compact := compact_operational_points(req)):
            text = compact
        if mode != "comprehensive" and req.presentation == "step_sequence" and not _COMPOUND_PROHIBITION.search(
            req.statement
        ):
            text = tuple(line for part in text for line in _ACTION_BOUNDARY.split(part))
    return TeachingPoint(
        source=req, alias_ids=tuple(alias.req_id for alias in aliases), category=category, text=text,
        citation=f"{req.source.section} | {format_page_citation(req.source)}",
    )


def _options(lesson: Lesson) -> tuple[set[str], set[str], set[LayoutKind]]:
    title_options = {lesson.title}
    labels = {entry.primary.group_label for entry in lesson.entries}
    if len(labels) == 1:
        label = next(iter(labels))
        if 3 <= len(label) <= 65 and not re.search(r"[?\n]|\b(?:quiz|poll|assessment|knowledge check)\b", label, re.I):
            title_options.add(label)
    objective_options = {_OBJECTIVES[lesson.kind]}
    if lesson.kind == "procedure":
        objective_options.add("Perform the documented actions in sequence.")
        title_options.add("Perform the documented steps")
    base = select_layout(lesson).kind
    layouts = {base, "procedure"} if base == "flow" else {base}
    return title_options, objective_options, layouts


def _apply_proposal(topic: TrainingTopic, lesson: Lesson, draft: _TopicProposal,
                    mode: TrainingMode) -> TrainingTopic | None:
    titles, objectives, layouts = _options(lesson)
    if draft.title not in titles or draft.learning_objective not in objectives or draft.layout not in layouts:
        return None
    points_by_id = {item.requirement_id: item for item in draft.teaching_points}
    if len(points_by_id) != len(draft.teaching_points) or not points_by_id.keys() <= {
        item.source.req_id for item in topic.teaching_points
    }:
        return None
    points = []
    for point in topic.teaching_points:
        proposal = points_by_id.get(point.source.req_id)
        candidate = point.model_copy(update={"text": tuple(proposal.text)}) if proposal else point
        if not verify_point(candidate, point.source, point.category, mode):
            return None
        if proposal and len(candidate.text) > max(len(point.text), len(point.source.statement) // 16, 1):
            return None
        if mode != "comprehensive":
            before_words = len(" ".join(point.text).split())
            after_words = len(" ".join(candidate.text).split())
            if after_words > before_words or (after_words == before_words and len(candidate.text) < len(point.text)):
                candidate = point
        points.append(candidate.model_copy(update={"sections": teaching_sections(candidate, lesson.kind)}))
    return topic.model_copy(update={
        "title": draft.title, "learning_objective": draft.learning_objective, "layout": draft.layout,
        "animation": "ordered_reveal" if draft.layout in {"procedure", "flow"} else "static",
        "teaching_points": tuple(points),
    })


def _provider_payload(topic: TrainingTopic, lesson: Lesson) -> dict:
    titles, objectives, layouts = _options(lesson)
    return {
        "topic_id": topic.topic_id,
        "title_options": sorted(titles), "objective_options": sorted(objectives), "layout_options": sorted(layouts),
        "requirements": [
            {"id": point.source.req_id, "category": point.category, "statement": point.source.statement,
             "citation": point.citation, "verbatim_limits": point.source.verbatim_limits,
             "exceptions": point.source.exceptions, "verified_teaching_option": point.text,
             "verified_background_options": _background_options(point.source.statement) if point.category == "B" else ()}
            for point in topic.teaching_points
        ],
    }


def package_digest(package: IntermediateJSONPackage) -> str:
    return sha256(package.model_dump_json().encode("utf-8")).hexdigest()


def design_training(
    package: IntermediateJSONPackage, lessons: tuple[Lesson, ...], settings: Settings,
    *, mode: TrainingMode, use_ai: bool = False,
    training_content: TrainingContentPackage | None = None,
    summarization_mode: SummarizationMode | None = None,
    return_training_content: bool = False,
) -> tuple[TrainingSlidePlan, StoryboardAudit] | tuple[TrainingSlidePlan, StoryboardAudit, TrainingContentPackage | None]:
    categories = source_categories(package)
    resolved_tc = training_content
    if resolved_tc is None and mode != "comprehensive":
        tc_mode: SummarizationMode = summarization_mode or ("mode_b_deterministic")
        eligibility = evaluate_eligibility(package, settings)
        resolved_tc = prepare_training_content(
            package, eligibility, settings,
            summarization_mode=tc_mode,
            use_llm=(tc_mode == "mode_c_hybrid_llm"),
        )
    tp_by_req = {
        rid: tp
        for tp in (resolved_tc.teaching_points if resolved_tc else ())
        for rid in tp.source_requirement_ids
    }
    relocated_req_ids = {
        item.source_id
        for item in (resolved_tc.relocated_references if resolved_tc else ())
        if item.item_kind == "requirement"
    }

    def _initial_point(req: RequirementItem, aliases: tuple[RequirementItem, ...], lesson_kind: str) -> TeachingPoint:
        category = categories[req.req_id]
        base = _source_point(req, aliases, category, mode)
        if mode == "comprehensive":
            return base
        tp = tp_by_req.get(req.req_id)
        if tp is not None and tp.validation_status != "verified_verbatim_fallback" and tp.training_text:
            compact = compact_operational_points(req)
            base_words = len(" ".join(base.text).split())
            tp_words = len(" ".join(tp.training_text).split())
            if not (compact and base_words <= tp_words):
                text_lines = list(tp.training_text)
                if lesson_kind == "decision" and len(text_lines) >= 2:
                    colon_idx = next(
                        (idx for idx, part in enumerate(text_lines[:-1]) if part.rstrip().endswith(":")),
                        None,
                    )
                    if colon_idx is not None:
                        first_resp = text_lines[colon_idx + 1]
                        if (
                            first_resp
                            and first_resp[0].isupper()
                            and not re.match(r"^(?:QA|EHS|QC|PM|LOTO|CAPA|QMS|Engineering)\b", first_resp)
                            and (len(first_resp) == 1 or first_resp[1].islower())
                        ):
                            text_lines[colon_idx + 1] = first_resp[0].lower() + first_resp[1:]
                candidate = base.model_copy(update={"text": tuple(text_lines)})
                if verify_point(candidate, req, category, mode):
                    return candidate
        return base

    topics = []
    for number, lesson in enumerate(lessons, 1):
        layout = select_layout(lesson).kind
        points = tuple(_initial_point(entry.primary, entry.aliases, lesson.kind) for entry in lesson.entries)
        is_supporting = all(
            point.category == "C" or (point.category == "B" and point.source.req_id in relocated_req_ids)
            for point in points
        )
        topics.append(TrainingTopic(
            topic_id=number, kind=lesson.kind, title=lesson.title, learning_objective=_OBJECTIVES[lesson.kind],
            placement="supporting" if is_supporting else "main",
            layout=layout, animation="ordered_reveal" if layout in {"procedure", "flow"} else "static",
            teaching_points=tuple(point.model_copy(update={"sections": teaching_sections(point, lesson.kind)})
                                  for point in points),
        ))
    diagnostics = []
    suggested_slides = None
    invocations = responses = proposed = validated = rejected = text_changes = 0
    applied = []
    error = None
    if resolved_tc is not None and resolved_tc.telemetry.get("llm_invocations", 0) > 0:
        invocations = int(resolved_tc.telemetry.get("llm_invocations", 0))
        responses = int(resolved_tc.telemetry.get("llm_accepted", 0))
        proposed = int(resolved_tc.telemetry.get("llm_candidates", 0))
        validated = int(resolved_tc.telemetry.get("llm_accepted", 0))
        rejected = int(resolved_tc.telemetry.get("llm_rejected_fallback", 0))
        text_changes = sum(1 for tp in resolved_tc.teaching_points if tp.llm_refined)
    if use_ai and summarization_mode != "mode_c_hybrid_llm":
        drafts = []
        batch = []
        size = 0
        failed = False
        try:
            client = create_instructor_client(settings)
            for topic, lesson in zip(topics, lessons, strict=True):
                payload = _provider_payload(topic, lesson)
                item_size = len(json.dumps(payload, ensure_ascii=False))
                if item_size > _REQUEST_LIMIT:
                    diagnostics.append(f"Topic {topic.topic_id}: used the deterministic plan for a large source topic.")
                    continue
                if batch and size + item_size > _REQUEST_LIMIT:
                    invocations += 1
                    drafts.append(_request_storyboard(client, settings, mode, batch))
                    responses += 1
                    batch, size = [], 0
                batch.append(payload)
                size += item_size
            if batch:
                invocations += 1
                drafts.append(_request_storyboard(client, settings, mode, batch))
                responses += 1
        except (LLMProviderError, LLMRateLimitError, ValueError) as exc:
            failed = True
            if isinstance(exc, LLMResponseValidationError):
                error = "provider_response_validation"
            elif isinstance(exc, LLMRateLimitError):
                error = "provider_rate_limit"
            elif not invocations:
                error = "provider_configuration"
            else:
                error = "provider_request_failed"
            diagnostics.append("AI storyboard was unavailable or invalid. Used verified deterministic teaching content.")
        if not failed:
            proposals = [item for draft in drafts for item in draft.topics]
            ids = [item.topic_id for item in proposals]
            proposed = len(ids)
            if len(ids) != len(set(ids)) or any(not 1 <= topic_id <= len(topics) for topic_id in ids):
                rejected = proposed
                diagnostics.append("AI storyboard had invalid topic references. Used verified deterministic teaching content.")
            else:
                for proposal in proposals:
                    index = proposal.topic_id - 1
                    accepted = _apply_proposal(topics[index], lessons[index], proposal, mode)
                    if accepted is None:
                        rejected += 1
                        diagnostics.append(f"Topic {proposal.topic_id}: rejected unsupported storyboard advice.")
                    else:
                        validated += 1
                        original = topics[index]
                        changed = accepted.teaching_points != original.teaching_points
                        if changed:
                            text_changes += 1
                        if changed or accepted.title != original.title or accepted.layout != original.layout:
                            applied.append(accepted.topic_id)
                        topics[index] = accepted
                if len(drafts) == 1:
                    suggested_slides = drafts[0].suggested_main_slides
    plan = TrainingSlidePlan(
        sop_id=package.document_metadata.sop_id, source_sha256=package.document_metadata.source_sha256,
        package_sha256=package_digest(package), mode=mode, topics=tuple(topics),
        suggested_main_slides=suggested_slides, diagnostics=tuple(diagnostics),
    )
    audit = StoryboardAudit(invocations, responses, proposed, validated, rejected, tuple(applied), text_changes,
                            len(topics) - len(applied) if use_ai else 0, error)
    if return_training_content:
        return plan, audit, resolved_tc
    return plan, audit


def _request_storyboard(client, settings: Settings, mode: TrainingMode, topics: list[dict]) -> _StoryboardProposal:
    return call_structured_completion(
        client, settings=settings, response_model=_StoryboardProposal,
        messages=[
            {"role": "system", "content": (
                "Design an employee training storyboard. Choose only the supplied titles, objectives and layouts. "
                "Preserve topic and requirement associations. For essential and supporting text, any teaching points "
                "must rejoin to the complete source statement in its original order, with only whitespace edits, "
                "or exactly use the supplied verified teaching option. Prefer its shorter wording where available. "
                "For nonbinding background, prefer a supplied verified_background_options entry or select whole "
                "source sentences in original order. In comprehensive mode keep the full source. Use the fact-bearing "
                "phrase instead of repeating that the SOP exists. Preserve all "
                "qualifiers, values, units, actions and citations. Technical table statements must remain a single full "
                "point. Do not invent text, questions, assessments, or sequencing. Omit point proposals when the source "
                "wording is already clear. Suggest a slide count as an advisory estimate only."
            )},
            {"role": "user", "content": json.dumps({"mode": mode, "topics": topics}, ensure_ascii=False)},
        ],
    )
