"""Plan the instructional sequence before laying out PowerPoint pages."""

from collections import defaultdict
from dataclasses import dataclass, replace
import re

from src.core.instructional_evidence import AnnexureCriterion
from src.core.numerical_semantics import classify_quantity
from src.core.requirement_text import (
    has_instruction,
    is_standalone_reference_requirement,
    is_technical_limit,
    parse_table_fields,
)
from src.core.schemas import RequirementItem
from src.prompt_engine.eligibility import EligibilityDecision

_ROLE = re.compile(r"\b(?:responsibilities|roles|role assignments)\b", re.I)
_DEFINITION = re.compile(r"\b(?:definitions|abbreviations|glossary|terminology)\b", re.I)
_REFERENCE = re.compile(r"\b(?:references|bibliography|related documents)\b", re.I)
_CONTROL = re.compile(r"\b(?:escalation|deviation|breakdowns?)\b", re.I)
_CONDITION = re.compile(r"^(?:if|when|unless|whenever|upon|only after|after|before|provided that)\b", re.I)
_DEPENDENCY = re.compile(r"^(?:upon|only after|after|provided that)\b", re.I)
_RESPONSE = re.compile(
    r"(?:,|\bthen) +(?=(?:(?:immediately|promptly|first) +)?(?:"
    r"abort|affix|apply|cease|check|close|complete|confirm|contact|discard|document|do not|drain|"
    r"escalate|halt|hold|initiate|isolate|keep|label|log|move|notify|open|perform|place|"
    r"quarantine|record|reject|release|remove|repeat|report|retain|return|rinse|"
    r"segregate|send|sign|stop|suspend|tag|transfer|verify|wait|wear)\b"
    r"|(?:[A-Za-z][\w/-]* +){1,5}(?:must|shall)\b)", re.I,
)
_FAILURE = re.compile(r"\b(?:abort|halt|stop|hold|quarantine|reject|fail\w*|exceed\w*|out of)\b", re.I)
_ARRIVAL = re.compile(r"\bupon arrival (?:at|in) (?:the )?([^.!?,;]{4,65})(?=[.!?,;]|$)", re.I)
_STOP_WORDS = set("a an all and any are as at be before by for from has in is it of on or the to during "
                  "each if when after before with within without upon only every should must shall".split())


@dataclass(frozen=True)
class Instruction:
    primary: RequirementItem
    aliases: tuple[RequirementItem, ...]
    criteria: tuple[AnnexureCriterion, ...] = ()


@dataclass(frozen=True)
class Lesson:
    kind: str
    title: str
    entries: tuple[Instruction, ...]


def table_fields(req: RequirementItem) -> list[tuple[str, str]]:
    return parse_table_fields(req.statement) if req.presentation == "table" else []


def display_details(req: RequirementItem) -> list[str]:
    """Keep details outside the main text using semantically accurate numeric labels."""
    detail = []
    fields = (
        (
            classify_quantity(
                value, req.statement, group_label=req.group_label, section=req.source.section
            ).display_label
            if is_technical_limit(value)
            else "Detail",
            value,
        )
        for value in req.verbatim_limits
    )
    for label, value in [*fields, *(("Exception", value) for value in req.exceptions)]:
        if has_instruction(value) and value not in req.statement:
            item = f"{label}: {value}"
            if item not in detail:
                detail.append(item)
    return detail


def requirement_values(req: RequirementItem) -> list[str]:
    """Require every value when displaying a structured statement in native cells."""
    fields = table_fields(req)
    return [
        *([value for _, value in fields] if fields else [req.statement]),
        *(value for value in [*req.verbatim_limits, *req.exceptions] if has_instruction(value)),
    ]


def conditional_parts(text: str) -> tuple[str, str] | None:
    """Split an explicit condition at a response boundary without changing its text."""
    start = 0
    if not _CONDITION.match(text):
        # A complete source sentence may set the context for an explicit branch.
        # Keep it in the first cell and search only the branch for the boundary.
        lead = re.search(r"(?<=[.!?]) +(?=(?:if|unless|when)\b)", text, re.I)
        if lead is None:
            exemption = re.search(r"\bis exempt from\b", text, re.I)
            return (text[:exemption.start()], text[exemption.start():]) if exemption else None
        start = lead.end()
    for match in _RESPONSE.finditer(text, start):
        action = text[match.end():]
        if action and not re.match(r"(?:if|or|and|which|that)\b", action, re.I):
            return text[:match.end()], action
    return None


def _terms(text: str) -> list[str]:
    tokens = [token.removesuffix("s") if len(token) > 4 and token.endswith("s") else token
              for token in re.findall(r"[^\W\d_]+", text.casefold())]
    return tokens


def _phrases(text: str) -> set[tuple[str, str]]:
    tokens = _terms(text)
    return {(left, right) for left, right in zip(tokens, tokens[1:])
            if left not in _STOP_WORDS and right not in _STOP_WORDS and min(len(left), len(right)) > 1}


def _link_criteria(lessons: tuple[Lesson, ...], criteria: tuple[AnnexureCriterion, ...]) -> tuple[Lesson, ...]:
    linked: dict[str, list[AnnexureCriterion]] = defaultdict(list)
    operations = [(lesson.kind, entry) for lesson in lessons if lesson.kind in {"readiness", "procedure"}
                  for entry in lesson.entries]
    for criterion in criteria:
        phase = re.match(r"\s*(pre|post)[\s-]", criterion.activity, re.I)
        phase_name = phase[1].casefold() if phase else ""
        cue = _phrases(criterion.activity)
        activities = [set(_terms(part)) - _STOP_WORDS for part in re.split(r"\s+(?:&|and)\s+", criterion.activity, flags=re.I)]
        matches = []
        for kind, entry in operations:
            req = entry.primary
            if phase_name == "pre" and kind != "readiness":
                continue
            if phase_name == "post" and (kind != "procedure" or not re.search(
                r"\b(?:post[-\s]|after\b)|\breassembl\w+", req.group_label + " " + req.statement, re.I
            )):
                continue
            action_cues = cue & _phrases(req.statement)
            action_terms = set(_terms(req.statement)) | set(_terms(req.group_label))
            if len(activities) > 1 and any(not activity & action_terms for activity in activities):
                continue
            common_terms = (set(_terms(criterion.activity)) & set(_terms(req.statement))) - _STOP_WORDS
            if not action_cues and len(common_terms) < 2:
                continue
            strength = 2 * len(action_cues) + len(cue & _phrases(req.group_label))
            if strength:
                matches.append((strength, req.req_id))
        best = max((strength for strength, _ in matches), default=0)
        anchors = [req_id for strength, req_id in matches if strength == best]
        if len(anchors) == 1 and (len(matches) == 1 or best > 1):
            linked[anchors[0]].append(criterion)
    return tuple(replace(lesson, entries=tuple(
        replace(entry, criteria=tuple(linked[entry.primary.req_id])) if entry.primary.req_id in linked else entry
        for entry in lesson.entries
    )) for lesson in lessons)


def _sequence_controls(lessons: tuple[Lesson, ...]) -> tuple[Lesson, ...]:
    """Insert a source decision after its uniquely corroborated operation, before the gated step."""
    controls = [entry for lesson in lessons if lesson.kind == "control" for entry in lesson.entries]
    operations = [entry for lesson in lessons if lesson.kind == "procedure" for entry in lesson.entries]
    anchored: dict[str, list[Instruction]] = defaultdict(list)
    for entry in controls:
        parts = conditional_parts(entry.primary.statement)
        if parts is None or not _FAILURE.search(entry.primary.statement):
            continue
        condition_cues = _phrases(parts[0])
        anchors = set()
        for i, dependent in enumerate(operations):
            text = dependent.primary.statement
            gate = conditional_parts(text)
            if gate is None or not _DEPENDENCY.match(text):
                continue
            shared = condition_cues & _phrases(gate[0])
            if not shared:
                continue
            anchors.update(previous.primary.req_id for previous in operations[:i]
                           if shared & _phrases(previous.primary.statement))
        if not anchors and (arrival := _ARRIVAL.search(parts[0])):
            # An explicit arrival checkpoint can follow a unique transport step
            # that names the same destination and another shared evidence cue.
            destination = " ".join(arrival[1].casefold().split())
            other_cues = condition_cues - _phrases(destination)
            for operation in operations:
                statement = " ".join(operation.primary.statement.casefold().split())
                if (re.search(rf"\b(?:to|into) (?:the )?{re.escape(destination)}\b", statement)
                        and other_cues & _phrases(statement)):
                    anchors.add(operation.primary.req_id)
        if len(anchors) == 1:
            anchored[anchors.pop()].append(entry)
    moved = {entry.primary.req_id for entries in anchored.values() for entry in entries}
    result = []
    for lesson in lessons:
        if lesson.kind == "procedure":
            pending = []
            for entry in lesson.entries:
                pending.append(entry)
                responses = anchored.get(entry.primary.req_id)
                if responses:
                    result.append(replace(lesson, entries=tuple(pending)))
                    result.append(Lesson("decision", "Check the condition before proceeding", tuple(responses)))
                    pending = []
            if pending:
                result.append(replace(lesson, entries=tuple(pending)))
        elif lesson.kind == "control":
            pending = []
            for entry in lesson.entries:
                if entry.primary.req_id in moved:
                    continue
                kind = "decision" if conditional_parts(entry.primary.statement) else "control"
                if pending and pending[-1][0] == kind:
                    pending[-1][1].append(entry)
                else:
                    pending.append((kind, [entry]))
            result.extend(Lesson(kind, lesson.title, tuple(entries)) for kind, entries in pending)
        else:
            result.append(lesson)
    return tuple(result)


def _lesson_kind(module_id: str, requirement: RequirementItem) -> str:
    section = requirement.source.section
    label = requirement.group_label
    if _DEFINITION.search(section):
        return "definitions"
    if is_standalone_reference_requirement(section, label) or _REFERENCE.search(section):
        return "references"
    if _ROLE.search(section) or _ROLE.search(label):
        return "roles"
    if module_id == "M01" and re.search(r"\b(?:purpose|scope|applicability)\b", section, re.I):
        return "scope"
    if table_fields(requirement):
        return "equipment_table" if module_id == "M01" else "parameter_table"
    if _CONTROL.search(section) or module_id == "M06":
        return "control"
    return {
        "M01": "equipment", "M02": "safety", "M03": "readiness", "M04": "procedure",
        "M05": "parameters", "M07": "records",
    }[module_id]


_LESSON_TITLES = {
    "scope": "Purpose, scope and exclusions",
    "roles": "Roles and responsibilities",
    "definitions": "Supporting definitions",
    "equipment": "Approved equipment, materials and zones",
    "equipment_table": "Approved equipment, materials and controls",
    "safety": "Work safely",
    "readiness": "Get ready for the work",
    "procedure": "Carry out the procedure",
    "parameters": "Apply the acceptance criteria",
    "parameter_table": "Acceptance criteria and response",
    "control": "Respond to exceptions and deviations",
    "records": "Complete required records",
    "references": "Supporting references",
}


def _strip_leading_section(section: str) -> str:
    return re.sub(r"^(?:section\s+)?\d+(?:\.\d+)*\s*[:—–-]?\s*", "", " ".join(section.split()), flags=re.I).strip()


def compose_lessons(
    eligibility: EligibilityDecision, annexure_criteria: tuple[AnnexureCriterion, ...] = (),
    *, essential_ids: frozenset[str] = frozenset(),
) -> tuple[Lesson, ...]:
    """Group similar teaching material and share a placement only on exact evidence."""
    groups: dict[tuple[str, tuple[str, ...]], dict[tuple, list[RequirementItem]]] = defaultdict(dict)
    for module_id, requirements in eligibility.eligible_requirements_by_module.items():
        for req in requirements:
            kind = _lesson_kind(module_id, req)
            if kind == "definitions" and req.req_id in essential_ids and re.search(
                r"\b(?:must|shall|never|prohibited|do\s+not)\b", req.statement, re.I
            ):
                kind = "control"
            headers = tuple(header for header, _ in table_fields(req)) if kind.endswith("_table") else ()
            # Preserve different actions, conditions, citations and measurement text.
            # An alias can safely share the row only when its full evidence is shown there.
            key = (req.source.section, req.source.page, req.source.page_end, req.statement,
                   tuple(sorted(display_details(req))))
            matches = groups[kind, headers].setdefault(key, [])
            matches.append(req)
    built = []
    for kind, title in _LESSON_TITLES.items():
        for (group_kind, _), entries in groups.items():
            if group_kind != kind:
                continue
            instructions = tuple(Instruction(matches[0], tuple(matches[1:])) for matches in entries.values())
            resolved_title = title
            if kind in {"control", "procedure", "equipment", "equipment_table", "parameter_table"}:
                sec_names = list(dict.fromkeys(_strip_leading_section(i.primary.source.section) for i in instructions if _strip_leading_section(i.primary.source.section)))
                if len(sec_names) == 1 and len(sec_names[0]) <= 80:
                    resolved_title = sec_names[0]
            built.append(Lesson(kind, resolved_title, instructions))
    lessons = tuple(built)
    return _sequence_controls(_link_criteria(lessons, annexure_criteria))
