"""Derive short forms without changing the binding parts of a requirement."""

from dataclasses import dataclass
import re
from typing import Literal

from src.core.requirement_text import has_instruction
from src.core.schemas import RequirementItem
from src.ppt_builder.composition import conditional_parts, table_fields

_VERBS = (
    "affix|attach|check|clean|close|confirm|count|drain|inspect|install|label|measure|open|"
    "place|reconcile|record|remove|repeat|replace|restore|tighten|verify|wipe"
)
_IMPERATIVE = re.compile(rf"^(?:{_VERBS})\b", re.I)
_NEXT_ACTION = re.compile(
    rf"(?<!\S)and +(?=(?:{_VERBS})\s+(?:the|each|all|any|a|an)\b|"
    r"drain\s+(?:liquid|fluid|condensate|water)\b)", re.I,
)
_DEPENDENCY = re.compile(
    r'["“”]|\b(?:if|unless|where|when|whenever|until|only|never|before|after|prior to|otherwise|'
    r'wait|then|or|nor|may|should|shall|must|not|except|avoid|without|'
    r'together|jointly|simultaneously|combined)\b', re.I,
)
_SHARED_TAIL = re.compile(r"\b(?:for|using|at|with|in|during|within|to|against|above|below)\b", re.I)
_PLAIN_PHRASES = (
    (re.compile(r"\bin order to\b", re.I), "to"),
    (re.compile(r"\bby means of\b", re.I), "using"),
    (re.compile(r"\bwith the use of\b", re.I), "using"),
    (re.compile(r"\bin accordance with\b(?=\s+(?:the|applicable)\b)", re.I), "per"),
)
_ADDITIONAL_PHRASES = (
    (re.compile(r"\bwith the aid of\b", re.I), "using"),
    (re.compile(r"\bfor the purpose of\b", re.I), "for"),
)


def compact_operational_points(req: RequirementItem, *, extended: bool = True) -> tuple[str, ...] | None:
    """Return the one shorter candidate the verifier can independently reproduce.

    Splitting a conjunction is limited to positive imperative clauses. Authoritative
    limit and exception strings must survive verbatim. Other requirements keep
    their original statement.
    """
    source = req.statement
    phrases = (*_PLAIN_PHRASES, *_ADDITIONAL_PHRASES) if extended else _PLAIN_PHRASES
    if (req.presentation not in {"checklist", "step_sequence"} or table_fields(req)
            or re.search(r'["“”]', source)):
        return None
    if conditional_parts(source) or _DEPENDENCY.search(source) or any(has_instruction(value) for value in req.exceptions):
        if not extended:
            return None
        # Shorten connective wording only. Keep dependencies in their original clause.
        short = source
        for pattern, replacement in phrases:
            short = pattern.sub(replacement, short)
        protected = [value for value in (*req.verbatim_limits, *req.exceptions) if value in source]
        return (short,) if short != source and all(value in short for value in protected) else None
    clauses = re.split(r";\s+", source.strip())
    if not clauses or not all(_IMPERATIVE.match(clause) for clause in clauses):
        return None
    rewritten = []
    for clause in clauses:
        for pattern, replacement in phrases:
            clause = pattern.sub(replacement, clause)
        actions = _NEXT_ACTION.split(clause)
        if any(_SHARED_TAIL.search(action) for action in actions[1:]):
            actions = [clause]
        for action in actions:
            action = action.strip().rstrip(",")
            if not action:
                return None
            action = action[0].upper() + action[1:]
            rewritten.append(action if action.endswith((".", "!")) else f"{action}.")
    compact = " ".join(rewritten)
    if len(compact.split()) >= len(source.split()):
        return None
    normalized_source, normalized_compact = " ".join(source.split()), " ".join(compact.split())
    if any(
        (value := " ".join(limit.split())) in normalized_source and value not in normalized_compact
        for limit in req.verbatim_limits if has_instruction(limit)
    ):
        return None
    return tuple(rewritten)

# Phase 10A uses a separate, ordered teaching representation. These rules match
# complete clause forms. Unrecognized prose remains a single exact source block.
_TRIAL = re.compile(
    r"(?P<verify>Verify [^,;.!?]+), (?P<remove>remove [^,;.!?]+), "
    r"(?P<restore>restore [^,;.!?]+), and "
    r"(?P<run>execute (?P<trial>an? [^,;.!?]+) trial run) "
    r"(?P<monitor>while monitoring (?P<checks>[^;!?]+))\."
)
_REASSEMBLY = re.compile(
    r"(?P<first>Reinstall [^,;.!?]+), (?P<second>remove [^,;.!?]+), "
    r"and (?P<last>perform [^,;.!?]+ before [^,;.!?]+)\."
)
_NOTIFY_WHEN = re.compile(
    r"(?P<response>Notify (?P<recipient>[^,;.!?]+?) to perform (?P<work>[^,;.!?]+?) "
    r"in accordance with (?P<document>the applicable [^,;.!?]+?)) "
    r"(?P<condition>whenever [^,;.!?]+)\."
)
_HANDOVER = re.compile(
    r"(?P<gate>Upon [^,;.!?]+), (?P<first>remove [^,;.!?]+), "
    r"(?P<second>affix [^,;.!?]+), and (?P<last>complete [^,;.!?]+)\."
)
_DECISION = re.compile(
    r"If [^,;.!?]+(?:, or if [^,;.!?]+)?, "
    r"(?P<response>(?:immediately )?(?:abort|halt|hold|notify|reject|stop)\b[^;!?]+)\."
)

TeachingClauseKind = Literal["action", "prerequisite", "condition", "response", "criterion", "monitoring"]


@dataclass(frozen=True)
class TeachingClause:
    """A protected span and its one source-reproducible reading."""

    kind: TeachingClauseKind
    start: int
    end: int
    text: str


def _sentence(text: str) -> str:
    return text[0].upper() + text[1:].rstrip(".") + "."


def _clause(match: re.Match[str], name: str, kind: TeachingClauseKind, text: str | None = None) -> TeachingClause:
    start, end = match.span(name)
    return TeachingClause(kind, start, end, text if text is not None else _sentence(match[name]))


def teaching_clauses(req: RequirementItem) -> tuple[TeachingClause, ...]:
    """Return only the controlled patterns supported by the Phase 10A sidecar."""
    if req.presentation not in {"checklist", "step_sequence", "decision_flowchart"} or table_fields(req):
        return ()
    source = req.statement
    if match := _TRIAL.fullmatch(source):
        return (
            _clause(match, "verify", "action"),
            _clause(match, "remove", "action"),
            _clause(match, "restore", "action"),
            _clause(match, "run", "action", f"Run {match['trial']} trial."),
            _clause(match, "monitor", "monitoring", f"Monitor during trial: {match['checks']}."),
        )
    if match := _REASSEMBLY.fullmatch(source):
        return tuple(_clause(match, name, "action") for name in ("first", "second", "last"))
    if match := _NOTIFY_WHEN.fullmatch(source):
        return (
            _clause(match, "condition", "condition", match["condition"][0].upper() + match["condition"][1:]),
            _clause(match, "response", "response",
                    f"Notify {match['recipient']} to perform {match['work']} per {match['document']}."),
        )
    if match := _HANDOVER.fullmatch(source):
        return (
            _clause(match, "gate", "prerequisite", match["gate"]),
            *(_clause(match, name, "action") for name in ("first", "second", "last")),
        )
    if (match := _DECISION.fullmatch(source)) and (parts := conditional_parts(source)) and (
        len(parts[0]) == match.start("response")
    ):
        condition, response = parts
        return (
            TeachingClause("condition", 0, len(condition), condition.rstrip(" ,")),
            TeachingClause("response", len(condition), len(source), _sentence(response)),
        )
    return ()

