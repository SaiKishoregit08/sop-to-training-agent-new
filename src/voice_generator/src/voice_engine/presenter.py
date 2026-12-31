"""Source-based checks for presenter narration, independent of the narration writer."""

from collections import Counter
from decimal import Decimal
import re
from typing import Literal

from pydantic import Field, ValidationInfo, field_validator

from ..core.schemas import StrictContractModel
from .contracts import PresenterCoverage, PresenterFact
from .narrator import VoiceGateError, enforce_no_question_rule


class ReviewDetail(StrictContractModel):
    kind: Literal["missing_claim", "changed_fact", "unsupported_relationship", "mechanical_delivery", "repetition",
                  "missing_comparison", "unclear_reference", "style"]
    problem: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    claim_ids: list[str] = Field(default_factory=list)
    passage_ids: list[str] = Field(default_factory=list)


class SemanticReview(StrictContractModel):
    findings: list[str]
    coverage: list[PresenterCoverage] = Field(default_factory=list)
    details: list[ReviewDetail] = Field(default_factory=list)

    @field_validator("coverage", mode="before")
    @classmethod
    def discard_proof_for_rejected_drafts(cls, value: object, info: ValidationInfo) -> object:
        # A rejection can cite a missing fact without a corresponding passage.
        if info.data.get("findings"):
            return []
        if isinstance(value, list):
            return [item for item in value if not isinstance(item, dict) or item.get("excerpts") != []]
        return value


class PresenterQualityReview(StrictContractModel):
    findings: list[str]
    details: list[ReviewDetail] = Field(default_factory=list)


class PresenterCoverageError(VoiceGateError):
    def __init__(self, fact_ids: list[str], message: str, *, coverage: dict[str, list[str]] | None = None) -> None:
        super().__init__(message)
        self.fact_ids = fact_ids
        self.coverage = coverage or {}


# Written inequalities and their spoken equivalents share a canonical representation.
_COMPARISONS = (
    (r"greater than or equal to|at least|no less than|not less than|(?:a )?minimum of|at or above|(?:reaches?|equals?) or exceeds?|NLT|≥|>=", "≥"),
    (r"less than or equal to|at most|no more than|not more than|no later than|no longer than|"
     r"up to|within|must not exceed|not exceeding|(?:a )?maximum of|at or below|NMT|≤|<=", "≤"),
    (r"greater than|more than|above|exceeds?|surpasses?|go(?:es)? over", ">"),
    (r"less than|below|under", "<"),
    (r"plus or minus|\+/-|±", "±"),
)
_UNITS = (
    ("°c", r"°\s*c|degrees?\s+celsius"),
    ("°f", r"°\s*f|degrees?\s+fahrenheit"),
    ("min", r"minutes?|mins?"),
    ("h", r"hours?|hrs?|h"),
    ("s", r"seconds?|secs?|s"),
    ("days", r"days?"),
    ("weeks", r"weeks?"),
    ("months", r"months?"),
    ("years", r"years?"),
    ("kg", r"kilograms?|kg"),
    ("mg", r"milligrams?|mg"),
    ("g", r"grams?|g"),
    ("ml", r"millilit[er]{2}s?|ml"),
    ("l", r"lit[er]{2}s?|l"),
    ("nm", r"newton[ -]?met[er]{2}s?|n\s*[·⋅-]?\s*m"),
    ("mm", r"millimet[er]{2}s?|mm"),
    ("cm", r"centimet[er]{2}s?|cm"),
    ("m", r"met[er]{2}s?|m"),
    ("%", r"percent|per\s+cent|%"),
    ("bar", r"bars?"),
    ("kpa", r"kilopascals?|kpa"),
    ("psi", r"psi|p s i"),
    ("rpm", r"rpm|r p m"),
    ("units", r"units?"),
)
_UNIT_LOOKUP = {key: re.compile(rf"(?:{pattern})$", re.I) for key, pattern in _UNITS}
_UNIT_RE = "|".join(pattern for _, pattern in _UNITS)
_GROUPED_NUMBER = r"\d{1,3}(?:,\d{3})+(?![\d,])(?:\.\d+)?"
_NUMBER = rf"[+\-−]?(?:{_GROUPED_NUMBER}|\d+(?:[.,]\d+)?)"
_NUMBER_TOKEN = re.compile(rf"(?<![\w.]){_NUMBER}")
_SMALL_NUMBERS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
    range(20), strict=True,
))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10), strict=True))
_WORD_NUMBER = (rf"(?:{'|'.join(_TENS)})(?:[ -](?:{'|'.join(list(_SMALL_NUMBERS)[1:10])}))?"
                rf"|(?:{'|'.join(_SMALL_NUMBERS)})")
_WORD_MEASUREMENT = re.compile(rf"\b(?P<number>{_WORD_NUMBER})\b(?=\s*-?\s*(?:{_UNIT_RE})(?!\w))", re.I)
_WORD_RANGE_START = re.compile(
    rf"\b(?P<number>{_WORD_NUMBER})\b(?=\s+(?:to|and)\s+(?:{_WORD_NUMBER}|{_NUMBER})\s*(?:{_UNIT_RE})(?!\w))", re.I,
)
_VALUE = re.compile(
    rf"(?<![\w.-])(?P<op>[<>≤≥±])?\s*(?P<number>{_NUMBER})"
    rf"(?:\s*[- ]?\s*(?P<unit>{_UNIT_RE})(?![\w]))?", re.I,
)
_RANGE = re.compile(
    rf"(?<![\w.-])(?P<between>between\s+)?(?P<low>{_NUMBER})(?:\s*(?P<unit1>{_UNIT_RE})(?![\w]))?"
    rf"\s*(?(between)and\b|(?:to\b|[–—-]))\s*(?P<high>{_NUMBER})\s*(?P<unit2>{_UNIT_RE})(?![\w])",
    re.I,
)
_IDENTIFIER = re.compile(r"\b[A-Z]{2,}[A-Z0-9]*(?:-[A-Z0-9]+)+\b")
_PROTOCOL_GROUP = re.compile(r"\b[A-Z]{2,}(?:/[A-Z]{2,})+\b")
_DEFINED_ACRONYM = re.compile(r"\(([A-Z]{2,}[A-Z0-9]*)\)|^([A-Z]{2,}[A-Z0-9]*)\s+(?i:means|stands for|refers to|is defined as)\b")
_ACRONYM = re.compile(r"(?<![\w/-])[A-Z]{2,6}[0-9]{0,3}(?![\w/-])")
_ORDINARY_CAPITALS = {
    "AFTER", "ALL", "AM", "AND", "AS", "AT", "BEFORE", "BY", "CAUTION", "DO", "FOR", "FROM", "ID", "IF", "IN",
    "IS", "MUST", "NEVER", "NO", "NOT", "NOTE", "OF", "OFF", "ON", "ONLY", "OR", "PM", "SOP", "STEP", "THE",
    "THEN", "TO", "USE", "WARNING", "WHEN", "WITH",
}
_CLASSIFICATION = re.compile(r"\b(?i:class|grade|category)\s+(?:[A-Z](?:[0-9]+)?|[IVX]{2,}|[0-9]+[A-Z]?|[A-Z][a-z]+)\b")
_CHANGE_FROM = re.compile(r"\b(?:(rose|increased|grew)|(fell|decreased|declined|dropped)|changed|moved)\s+from\s*$", re.I)
_PERIOD_LABEL = re.compile(r"\b(?:quarter|period|phase|year|month|week)\s+$", re.I)
_SEPARATE_PROCEDURE = (
    r"\b(?:(?:handled|regulated|controlled|covered|governed|managed) separately|"
    r"separately (?:handled|regulated|controlled|covered|governed|managed)|"
    r"(?:under|by|follows?|has) (?:its own|a separate) (?:SOP|procedure))\b"
)
_LOGIC = {
    "prohibition": r"\b(?:never|do not|don't|must not|mustn't|shall not|cannot|can't|prohibited|not permitted)\b",
    "before": r"\b(?:before|prior to|in advance of)\b",
    "after": r"\b(?:after|following|once)\b",
    "concurrent": r"\b(?:during|while|simultaneously|at the same time)\b",
    "condition": r"\b(?:if|when|provided that|in the event of)\b",
    "exception": r"\b(?:unless|except|except when|other than)\b",
    "exclusion": r"\b(?:out of (?:the )?scope|exclud(?:e|es|ed)|"
    r"outside\s+(?:(?:the|this)\s+)?(?:scope|procedure|SOP)|not (?:covered|governed|included)|"
    rf"does not (?:cover|govern|apply))\b|\b(?:covers?|includes?|applies to)\b[^.;]+\bbut not\b|{_SEPARATE_PROCEDURE}",
    "separate procedure": _SEPARATE_PROCEDURE,
    "exclusive": r"\b(?:only|solely|exclusively)\b",
    "deadline": r"\b(?:by|no later than|on or before)\s+(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|[\d:]+|noon|midnight)\b",
}
_FORM_RECORD = re.compile(
    r"\b[A-Z][\w-]*(?:(?:\s+(?:of|for|and|the))?\s+[A-Z][\w-]*){0,4}"
    r"\s+(?i:logbook|log|checklist|form|register|record sheet)\b",
)
_RECORD_LEAD = re.compile(r"^(?:use|record|open|complete|fill|sign|submit|check|review|update|file)\s+", re.I)
_ROLE_ACTION = re.compile(
    r"^(?:the\s+)?(?P<role>[\w()/-]+(?:\s+[\w()/-]+){0,6})\s+"
    r"(?:must|shall|is responsible for|performs|records|verifies|approves|checks|inspects|"
    r"reviews|maintains|executes|receives|notifies|controls|ensures|obtains)\b", re.I,
)
_NON_ACTOR_SUBJECT = re.compile(r"\b(?:steps?|actions?|instructions?|requirements?)\b(?:\s+(?:above|below))?$", re.I)
_RECIPIENT = re.compile(
    r"\b(?:notify|inform|alert|report to)\s+(?:the\s+)?([^.;,]+?)"
    r"(?=\s+(?:within|before|after|for|of|immediately|to|when|whenever|if|unless|while|provided that)\b|[.;,]|$)", re.I,
)
_PASSIVE_RECIPIENT = re.compile(
    r"(?:^|[.!?;,]\s+)(?:then\s+)?(?P<roles>[^.;,]+?)\s+(?:must|shall|should|will)\s+be\s+(?:notified|informed|alerted)\b", re.I,
)
_CLOCK_TIME = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?:\s*([ap])\.?m\.?)?(?![\d:])", re.I)
_MANDATE = re.compile(r"\b(?:must|shall|required to|has to|have to|is responsible for)\b", re.I)
_DISCRETIONARY = re.compile(r"\b(?:may|should|optional|if desired|at (?:your|their) discretion)\b", re.I)
_CONTROLLED_STATE = re.compile(r"\b(?:must|shall|is required to)\s+(?:stay|remain|be)\b|^\s*(?:stay|remain)\b", re.I)
_TIME_LINK = re.compile(r"\b(before|prior to|after|following|once|while|during|then|next)\b", re.I)
_RESTRICTED_PROHIBITION = re.compile(r"\b(?:do not|don't|must not|shall not|cannot|can't)\b[^.;!?]*\bwithout\b", re.I)
_EXCLUSIVE_PERMISSION = re.compile(
    r"\bonly (?:after|once|when|if|with)\b[^.;!?]*\b(?:may|can)\b|"
    r"\b(?:may|can)\b[^.;!?]*\bonly (?:after|once|when|if|with)\b", re.I,
)
_ORDERED_STEP = re.compile(r"^(?:Step\s+)?(\d+)[.):]\s+", re.I)
_CONDITION_SUBJECT = re.compile(
    r"\b(?:if|when|unless|provided that)\s+(?:(?:the|a|an)\s+)?(?P<subject>[\w-]+(?:\s+[\w-]+){0,4}?)\s+"
    r"(?:has not|have not|had not|does not|do not|is not|are not|cannot|can't|hasn't|haven't|doesn't|isn't|aren't)\b",
    re.I,
)
_CONDITION_STATE = re.compile(
    r"\b(?P<guard>if|when|unless|provided that)\s+(?:(?:the|a|an)\s+)?"
    r"(?P<subject>[\w-]+(?:\s+[\w-]+){0,4}?)\s+(?P<verb>is|are|has|have|does|do)\s+"
    r"(?P<negation>not\s+)?(?P<state>[^,;.!?]+?)(?=\s+then\b|[,;.!?]|$)", re.I,
)
_ACTIONS = {
    "inspect": r"inspect\w*|examine\w*",
    "verify": r"verif\w*|confirm\w*|check\w*|make sure",
    "record": r"record\w*|log\w*|document\w*|enter\w*|writ(?:e|es|ing) down|not(?:e|es|ing) down",
    "stop": r"stop\w*|halt\w*|cease\w*",
    "transfer": r"transfer\w*|mov\w*",
    "notify": r"notif\w*|inform\w*|alert\w*",
    "quarantine": r"quarantin\w*",
    "retain": r"retain\w*|keep\w*|preserv\w*|maintain\w*|hold\w*",
    "approve": r"approv\w*|authoriz\w*",
    "wear": r"wear\w*|put on",
    "clean": r"clean\w*",
    "disinfect": r"disinfect\w*",
    "seal": r"seal\w*",
    "dispose": r"dispos\w*|discard\w*",
    "sign": r"sign\w*",
    "isolate": r"isolat\w*",
}


def _plain(text: str) -> str:
    return " ".join(text.casefold().replace("’", "'").split())

def required_technical_terms(text: str) -> list[str]:
    """Return exact source names with clear evidence that the wording identifies something."""
    terms = list(_IDENTIFIER.findall(text))
    terms.extend(code for group in _PROTOCOL_GROUP.findall(text) for code in group.split("/"))
    terms.extend(match[1] or match[2] for match in _DEFINED_ACRONYM.finditer(text))
    # Mixed-case prose can identify equipment or methods by a standalone acronym.
    # All-cap headings and abbreviations used directly as units are not evidence of a name.
    if re.search(r"[a-z]{2}", text):
        terms.extend(match[0] for match in _ACRONYM.finditer(text)
                     if match[0] not in _ORDINARY_CAPITALS and not _unit(match[0])
                     and not re.search(r"\d\s*$", text[:match.start()]))
    terms.extend(_CLASSIFICATION.findall(text))
    terms.extend(re.sub(r"^the\s+", "", _RECORD_LEAD.sub("", match.group()), flags=re.I)
                 for match in _FORM_RECORD.finditer(text))
    return list(dict.fromkeys(term for term in terms if term not in {"NMT", "NLT"}))


def missing_technical_terms(terms: list[str], spoken: str) -> list[str]:
    """Match complete names, allowing case changes for named records and classifications."""
    spoken = " ".join(spoken.split())
    missing = []
    for term in terms:
        boundary = r"[\w-]" if "-" in term else r"\w"
        if not re.search(rf"(?<!{boundary}){re.escape(' '.join(term.split()))}(?!{boundary})",
                         spoken, 0 if term.isupper() else re.I):
            missing.append(term)
    return missing



def _unit(text: str | None) -> str:
    return next((name for name, pattern in _UNIT_LOOKUP.items() if pattern.fullmatch(text or "")), "")


def _decimal(text: str) -> Decimal:
    value = text.replace("−", "-")
    if re.fullmatch(_GROUPED_NUMBER, value.lstrip("+-")):
        return Decimal(value.replace(",", ""))
    return Decimal(value.replace(",", "."))


def _normalize_spoken_numbers(text: str) -> str:
    def as_digits(match: re.Match) -> str:
        if match.re is _WORD_RANGE_START and _PERIOD_LABEL.search(match.string[:match.start()]):
            return match[0]
        words = match["number"].casefold().replace("-", " ").split()
        return str(sum(_SMALL_NUMBERS.get(word, _TENS.get(word, 0)) for word in words))

    # Interpret number words in quantitative contexts, not idioms such as "one can".
    return _WORD_MEASUREMENT.sub(as_digits, _WORD_RANGE_START.sub(as_digits, text))


def instruction_values(text: str) -> set[Decimal]:
    """Compare number values without treating display step labels as quantities."""
    text = re.sub(r"(?:(?<=^)|(?<=[.!?]\s))(?:Step\s+)?\d+[.):]\s+", "", text, flags=re.I)
    return {_decimal(match.group()) for match in _NUMBER_TOKEN.finditer(_normalize_spoken_numbers(_CLOCK_TIME.sub(" ", text)))}


def measurements(text: str) -> Counter[tuple]:
    """Extract bounded values with units, normalized comparisons, and interval direction."""
    text = _normalize_spoken_numbers(_IDENTIFIER.sub(" ", _CLOCK_TIME.sub(" ", text)))
    text = re.sub(r"\blimit\s+[^.;!?\n]+?\s+to\s*(?=[+\-−]?\d)", "≤", text, flags=re.I)
    text = re.sub(rf"({_NUMBER}\s*(?:{_UNIT_RE})(?![\w]))\s+or\s+(less|lower|below|more|higher|above)\b",
                  lambda match: ("≤" if match[2].casefold() in {"less", "lower", "below"} else "≥") + match[1],
                  text, flags=re.I)
    for pattern, symbol in _COMPARISONS:
        text = re.sub(rf"(?<!\w)(?:{pattern})\s*(?=[+\-−]?\d)", symbol, text, flags=re.I)
    result: Counter[tuple] = Counter()

    def use_range(match: re.Match) -> str:
        low, high = _decimal(match["low"]), _decimal(match["high"])
        unit2 = _unit(match["unit2"])
        unit1 = _unit(match["unit1"])
        change = _CHANGE_FROM.search(match.string[:match.start()])
        if unit1 == unit2 and change and low != high and not (change[1] and low > high or change[2] and low < high):
            result[("value", "", low, unit1)] += 1
            result[("value", "", high, unit2)] += 1
        else:
            result[("range", low, high, unit1 or unit2, unit2)] += 1
        return " "

    text = _RANGE.sub(use_range, text)
    for match in _VALUE.finditer(text):
        if match["unit"] or match["op"]:
            result[("value", match["op"] or "", _decimal(match["number"]), _unit(match["unit"]))] += 1
    return result


def _logic(text: str) -> set[str]:
    return {name for name, pattern in _LOGIC.items() if re.search(pattern, text, re.I)}


def _connector_signature(text: str) -> tuple[int, int]:
    text = re.sub(r"\bor\s+(?:less|lower|below|more|higher|above)\b", "", text, flags=re.I)
    return len(re.findall(r"\band\b", text, re.I)), len(re.findall(r"\bor\b", text, re.I))


def _action_set(text: str, *, check_is_inspection: bool = False) -> set[str]:
    actions = {key for key, pattern in _ACTIONS.items() if re.search(rf"\b(?:{pattern})\b", text, re.I)}
    if "retain" not in actions and _CONTROLLED_STATE.search(text) and measurements(text):
        actions.add("retain")
    if check_is_inspection and re.search(r"\bcheck\w*\b", text, re.I):
        actions.add("inspect")
    return actions


def _time_links(text: str, *, check_is_inspection: bool = False) -> set[tuple[str, str, str]]:
    def actions(clause):
        result = _action_set(clause, check_is_inspection=check_is_inspection)
        for name, pattern in {
            "close": r"\b(?:clos(?:e|es|ed|ing)|end(?:s|ed|ing)?)\s+(?:the|a|an|it)\b",
            "open": r"\bopen(?:s|ed|ing)?\s+(?:the|a|an|it)\b",
            "submit": r"\bsubmit(?:s|ted|ting)?\b",
        }.items():
            if re.search(pattern, clause, re.I):
                result.add(name)
        return result

    result = set()
    previous_actions: set[str] = set()
    for clause in re.split(r"(?<=[.!?])\s+|;\s*", text):
        match = _TIME_LINK.search(clause)
        if match:
            first, second = clause[:match.start()], clause[match.end():]
            timing = match.group().casefold()
            if not first.strip() and "," in second and timing not in {"then", "next"}:
                second, first = second.split(",", 1)
            left = actions(first)
            right = actions(second)
            if timing in {"then", "next"} and not first.strip():
                left = previous_actions
            elif timing in {"after", "following", "once"}:
                left, right = right, left
            relation = "concurrent" if timing in {"while", "during"} else "before"
            for one in left:
                for two in right:
                    if one != two:
                        a, b = sorted((one, two)) if relation == "concurrent" else (one, two)
                        result.add((a, relation, b))
        previous_actions = actions(clause)
    return result


def _recipients(text: str) -> set[str]:
    text = re.sub(r"\b(?:as well as|in addition to)\b", "and", text, flags=re.I)
    groups = [match[1] for pattern in (_RECIPIENT, _PASSIVE_RECIPIENT) for match in pattern.finditer(text)]
    return {
        re.sub(r"^(?:(?:the|a|an|both|either)\s+)+", "", _plain(name))
        for roles in groups for name in re.split(r"\s+(?:and|or)\s+", roles, flags=re.I)
    }


def _condition_states(text: str) -> set[tuple[str, str, str, bool]]:
    return {(_plain(match["subject"]), _plain(match["verb"]), _plain(match["state"]),
             bool(match["negation"]) != (match["guard"].casefold() == "unless"))
            for match in _CONDITION_STATE.finditer(text)}


def _clock_times(text: str) -> set[tuple[int, int]]:
    return {((int(hour) % 12 + (12 if marker.casefold() == "p" else 0)) if marker else int(hour), int(minute))
            for hour, minute, marker in _CLOCK_TIME.findall(text)}


def fact_changes(source: str, spoken: str) -> list[str]:
    changes = []
    if measurements(source) - measurements(spoken):
        changes.append("a value, unit, bound or comparison changed")
    source_logic, spoken_logic = _logic(source), _logic(spoken)
    if "exclusion" in source_logic and re.search(r"\b(?:not|never)\s+excluded\b|\b(?:does|do) not exclude\b", spoken, re.I):
        changes.append("an exclusion was reversed")
    lost_logic = source_logic - spoken_logic
    shared_restriction = _RESTRICTED_PROHIBITION.search(source) and _EXCLUSIVE_PERMISSION.search(spoken)
    if shared_restriction:
        # A conditional permission can express the same prohibition. The accuracy review binds its action and prerequisite.
        lost_logic.discard("prohibition")
    source_states, spoken_states = _condition_states(source), _condition_states(spoken)
    conditional = {"condition", "exception"}
    if (len(source_states) == len(spoken_states) == 1 and source_states == spoken_states
            and len(source_logic & conditional) == len(spoken_logic & conditional) == 1):
        lost_logic -= conditional
    direction = {"before", "after"}
    source_actions = _action_set(source)
    check_is_inspection = "inspect" in source_actions and "verify" not in source_actions
    source_links = _time_links(source)
    spoken_links = _time_links(spoken, check_is_inspection=check_is_inspection)
    if len(source_logic & direction) == 1 and source_links and source_links <= spoken_links:
        lost_logic -= direction
    if lost_logic:
        changes.append(f"a condition, exception, prohibition or time relationship was lost (keep {', '.join(sorted(lost_logic))})")
    days = r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|noon|midnight)\b"
    if set(re.findall(days, source.casefold(), re.I)) - set(re.findall(days, spoken.casefold(), re.I)):
        changes.append("a named deadline changed")
    if _clock_times(source) - _clock_times(spoken):
        changes.append("a clock time changed")
    if any((subject, verb, state, not negated) in spoken_states for subject, verb, state, negated in source_states):
        changes.append("a triggering condition was reversed")
    if "prohibition" not in source_logic and "prohibition" in spoken_logic:
        changes.append("an unsupported prohibition was added")
    discretionary = _DISCRETIONARY.search(_EXCLUSIVE_PERMISSION.sub("", spoken) if shared_restriction else spoken)
    if _MANDATE.search(source) and not _DISCRETIONARY.search(source) and discretionary:
        changes.append("a required action became optional")
    if _DISCRETIONARY.search(source) and not _MANDATE.search(source) and _MANDATE.search(spoken):
        changes.append("an optional action became mandatory")
    source_and, source_or = _connector_signature(source)
    spoken_and, spoken_or = _connector_signature(spoken)
    unconditional_exclusion = (
        "exclusion" in source_logic & spoken_logic
        and not (source_logic | spoken_logic) & {"condition", "exception", "prohibition", "exclusive"}
    )
    # An unconditional scope exclusion can list the same excluded items with "and" or "or".
    if not unconditional_exclusion and (
        (source_or and not spoken_or) or (source_and and spoken_or > source_or and spoken_and < source_and)
    ):
        changes.append("the AND/OR relationship changed")
    spoken_actions = _action_set(spoken, check_is_inspection=check_is_inspection)
    if _PASSIVE_RECIPIENT.search(spoken):
        spoken_actions.add("notify")
    missing_actions = source_actions - spoken_actions
    if missing_actions:
        changes.append(f"a required action or record was omitted (keep {', '.join(sorted(missing_actions))})")
    if source_links - spoken_links:
        changes.append("two actions changed order or concurrency")
    if missing_terms := missing_technical_terms(required_technical_terms(source), spoken):
        changes.append(f"a required technical name, identifier or record is missing or changed (keep {', '.join(missing_terms)})")
    role = _ROLE_ACTION.match(source)
    if role and not _NON_ACTOR_SUBJECT.search(role["role"]) and _plain(role["role"]) not in _plain(spoken):
        changes.append("the responsible role changed")
    missing_recipients = _recipients(source) - _recipients(spoken)
    if missing_recipients:
        changes.append(f"a required recipient changed (keep {', '.join(sorted(missing_recipients))})")
    if any(not re.search(rf"\b{re.escape(_plain(match['subject']))}\b", _plain(spoken))
           for match in _CONDITION_SUBJECT.finditer(source)):
        changes.append("the subject of a triggering condition changed")
    return changes


def _supported_measurements(text: str) -> set[tuple]:
    values = set(measurements(text))
    bounds = [value for value in values if value[0] == "value" and value[1] in {"≤", "≥"}]
    if len(bounds) != 1:
        return values
    bound = bounds[0]
    comparison, pattern = (
        (">", r"\b(?:exceeds?|go(?:es)? over|(?:is |goes )?above)\s+(?:the|that)\s+(?:limit|maximum|bound)\b")
        if bound[1] == "≤" else
        ("<", r"\b(?:falls? below|drops? below|is below)\s+(?:the|that)\s+(?:limit|minimum|bound)\b")
    )
    trigger = re.search(rf"\b(?:if|when|whenever)\s+(?:the\s+)?(?P<subject>[\w-]+(?:\s+[\w-]+){{0,4}}?)\s+{pattern}", text, re.I)
    if trigger:
        preceding = re.split(r"(?<=[.!?])\s+", text[:trigger.start()].strip())[-1]
        if not re.search(rf"\b{re.escape(trigger['subject'])}\b", preceding, re.I) or bound not in measurements(preceding):
            return values
        # A response that explicitly refers to this single bound can repeat it in the condition.
        values.add((bound[0], comparison, *bound[2:]))
    return values


_CHART_SPLIT = re.compile(
    r";|,(?!\d|\s*(?:with|at|of)\s+[$€£₹]?\s*[+−-]?\d)|\b(?:and|while|versus|then|to|compared with)\b", re.I,
)
_CHART_TREND = re.compile(
    r"\b(?:(?P<up>rose|rises?|rising|grew|increas\w+|climb\w+|went up)|fell|fall\w*|declin\w+|"
    r"decreas\w+|dropp?\w*|dipp?\w*|went down)\b", re.I,
)
_STATIC_CHART_RANK = re.compile(
    r"\b(?:(?P<high>highest)|(?P<low>lowest)|(?P<middle>falls?\s+(?:somewhere\s+)?between))\b", re.I,
)
_QUARTER = re.compile(r"q([1-4])|quarter\s+(one|two|three|four|[1-4])", re.I)
_CALENDAR_LABEL = re.compile(
    r"\b(?:q[1-4]|quarter\b|(?:fy\s*)?20\d{2}|week\s+\d+|"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b", re.I,
)


def _mentions_label(label: str, text: str) -> bool:
    label = _plain(label)
    aliases = [r"[\s\-‐‑]+".join(re.escape(part) for part in re.split(r"[\s\-‐‑]+", label))]
    if match := _QUARTER.fullmatch(label):
        cardinals = ("one", "two", "three", "four")
        ordinals = ("first", "second", "third", "fourth")
        token = match[1] or match[2]
        number = int(token) if token.isdigit() else cardinals.index(token) + 1
        aliases.extend([f"q{number}", rf"quarter\s+(?:{number}|{cardinals[number - 1]})",
                        rf"{ordinals[number - 1]}\s+quarter"])
    return bool(re.search(rf"(?<!\w)(?:{'|'.join(aliases)})(?:s)?(?!\w)", _plain(text), re.I))


def _table_subject_passages(subject: str, excerpts: list[str], competing_labels: set[str]) -> list[str]:
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(excerpts))
    relevant = []
    active_subject = False
    for sentence in sentences:
        parts = [sentence]
        if competing_labels:
            labels = "|".join(re.escape(label) for label in sorted(competing_labels, key=len, reverse=True))
            boundary = re.compile(rf"(?:;\s*|,\s*|\b(?:while|whereas|and)\s+)(?=(?:the\s+)?(?:{labels})\b)", re.I)
            start = 0
            parts = []
            for candidate in boundary.finditer(sentence):
                if instruction_values(sentence[start:candidate.start()]):
                    parts.append(sentence[start:candidate.start()])
                    start = candidate.end()
            parts.append(sentence[start:])
        for part in parts:
            if _mentions_label(subject, part):
                relevant.append(part)
                active_subject = True
            elif active_subject and re.match(r"^(?:it|that\s+(?:amount|value|result|total))\b", part, re.I):
                relevant.append(part)
            else:
                active_subject = False
    return relevant


def _check_native_association(fact: PresenterFact, excerpts: list[str], competing_labels: set[str] | None = None) -> bool:
    spoken = " ".join(excerpts)
    if fact.kind == "table" and fact.subject_label:
        if not _mentions_label(fact.subject_label, spoken):
            return False
        if fact.table_period_values:
            passages = _table_subject_passages(fact.subject_label, excerpts, competing_labels or set())
            return all(_check_period_value(period, value, passages) for period, value in fact.table_period_values.items())
        label_values = instruction_values(fact.subject_label)
        expected = instruction_values(fact.text) - label_values
        if not expected:
            return True
        return any(_mentions_label(fact.subject_label, clause) and instruction_values(clause) - label_values == expected
                   for excerpt in excerpts for clause in [excerpt, *_CHART_SPLIT.split(excerpt)])
    if not fact.chart_period or not fact.chart_value:
        return True
    return _check_period_value(fact.chart_period, fact.chart_value, excerpts,
                               fact.subject_label if fact.chart_series_required else None)


def _check_period_value(period: str, value: str, excerpts: list[str], subject: str | None = None) -> bool:
    expected_measure = measurements(value)
    expected_number = instruction_values(value)
    for excerpt in (sentence for passage in excerpts for sentence in re.split(r"(?<=[.!?])\s+", passage)):
        for chunk in [*_CHART_SPLIT.split(excerpt), excerpt]:
            if not _mentions_label(period, chunk):
                continue
            if subject and not _mentions_label(subject, chunk):
                continue
            numbers = instruction_values(chunk)
            # Quarter markers also contain digits; unit-bearing values have independent signatures.
            if expected_measure and not expected_measure <= measurements(chunk):
                continue
            if not expected_number <= numbers:
                continue
            if chunk == excerpt:
                measure_signatures = set(measurements(chunk))
                if expected_measure and measure_signatures - set(expected_measure):
                    continue
                if not expected_measure:
                    period_numbers = instruction_values(period)
                    if numbers - expected_number - period_numbers:
                        continue
            return True
    return False


def _check_chart_trends(facts: list[PresenterFact], script: str) -> None:
    chart_facts = [fact for fact in facts if fact.chart_series_id and fact.chart_raw_value is not None]
    if not chart_facts:
        return
    if re.search(r"\bpercentage[ -]points?\b", script, re.I) and not any(
        re.search(r"\bpercentage[ -]points?\b", fact.text, re.I) for fact in facts
    ):
        raise VoiceGateError("The narration added an unsupported percentage-point calculation.")
    last_point = None

    def observed_points(passage: str) -> list[PresenterFact]:
        mentioned = {}
        for segment in _CHART_SPLIT.split(passage):
            matches = [fact for fact in chart_facts if _check_native_association(fact, [segment])]
            if len(matches) == 1:
                mentioned[matches[0].fact_id] = matches[0]
        if not mentioned:
            matches = [fact for fact in chart_facts if _check_native_association(fact, [passage])]
            if len(matches) == 1:
                return matches
        return list(mentioned.values())

    temporal_periods = {fact.chart_period for fact in chart_facts if _CALENDAR_LABEL.search(fact.chart_period or "")}

    def between_periods(text, match):
        tail = re.split(r";|,\s|\b(?:while|whereas|then)\b", text[match.end():], maxsplit=1, flags=re.I)[0]
        return sum(_mentions_label(label, tail) for label in temporal_periods) >= 2

    for sentence in re.split(r"(?<=[.!?])\s+", script):
        # A category can fall between other values without moving across an axis.
        static_spans = [match.span() for match in _STATIC_CHART_RANK.finditer(sentence)
                        if match["middle"] and not between_periods(sentence, match)]
        if len({fact.chart_series_id for fact in chart_facts}) == 1:
            values = [Decimal(fact.chart_raw_value) for fact in chart_facts]
            low, high = min(values), max(values)
            for clause in re.split(r";|\b(?:while|whereas)\b", sentence, flags=re.I):
                rank = _STATIC_CHART_RANK.search(clause)
                rank_points = observed_points(clause) if rank else []
                if (len(rank_points) != 1 or rank["middle"] and between_periods(clause, rank)
                        or re.search(r"\b(?:among|of the first|of the last)\b", clause, re.I)):
                    continue
                value = Decimal(rank_points[0].chart_raw_value)
                if (rank["high"] and value != high or rank["low"] and value != low
                        or rank["middle"] and not low < value < high):
                    raise VoiceGateError("The stated chart rank does not match the category values.")
        trends = [trend for trend in _CHART_TREND.finditer(sentence)
                  if not any(start <= trend.start() < end for start, end in static_spans)]
        if not trends:
            points = observed_points(sentence)
            last_point = points[0] if len(points) == 1 else None
            continue
        for index, trend in enumerate(trends):
            start = trend.start() if index else 0
            stop = trends[index + 1].start() if index + 1 < len(trends) else len(sentence)
            points = observed_points(sentence[start:stop])
            lead = sentence[start:trend.start()]
            connected = (index or re.search(r"\b(?:then|it|that rate)\b", lead, re.I)
                         or (last_point and _mentions_label(last_point.chart_period, lead)))
            if len(points) == 1 and last_point and connected:
                points.insert(0, last_point)
            if len(points) < 2 or len({fact.chart_series_id for fact in points}) != 1:
                raise VoiceGateError("A chart trend must name its supported periods and values from one series.")
            for left, right in zip(points, points[1:]):
                a, b = Decimal(left.chart_raw_value), Decimal(right.chart_raw_value)
                if left.chart_point_order >= right.chart_point_order or (b <= a if trend["up"] else b >= a):
                    raise VoiceGateError("The narration reversed or overstated a chart trend.")
            last_point = points[-1]


def _check_reference_sequence(facts: list[PresenterFact], script: str) -> None:
    """Reject a chronological link between separate named record instructions without a source link."""
    sentences = re.split(r"(?<=[.!?])\s+", script)
    for earlier, later in zip(sentences, sentences[1:]):
        lead = re.match(r"^(?:then|next),?\s+", later, re.I)
        if not lead or not _RECORD_LEAD.match(later[lead.end():]):
            continue
        first = {_plain(name) for name in _FORM_RECORD.findall(earlier)}
        second = {_plain(name) for name in _FORM_RECORD.findall(later)}
        if not first or not second or first & second:
            continue
        first_sources = [fact for fact in facts if any(_mentions_label(name, fact.text) for name in first)]
        second_sources = [fact for fact in facts if any(_mentions_label(name, fact.text) for name in second)]
        if not first_sources or not second_sources:
            continue
        if any(fact in second_sources and (_TIME_LINK.search(fact.text) or fact.kind == "diagram")
               for fact in first_sources):
            continue
        first_steps = [int(match[1]) for fact in first_sources if (match := _ORDERED_STEP.match(fact.text))]
        second_steps = [int(match[1]) for fact in second_sources if (match := _ORDERED_STEP.match(fact.text))]
        if first_steps and second_steps and max(first_steps) < min(second_steps):
            continue
        raise VoiceGateError("The source does not put these named records in this order. Explain each record's supported use without adding a step dependency.")


def verify_fact_coverage(facts: list[PresenterFact], script: str, review: SemanticReview) -> None:
    """Check independent review results against raw facts and exact excerpts inside the script."""
    enforce_no_question_rule(script)
    if review.findings:
        details = " ".join(" ".join(finding.split()) for finding in review.findings if finding.strip())[:1600]
        raise VoiceGateError(f"The independent source review found an unsupported or missing instruction. {details}".strip())
    coverage = {item.fact_id: item.excerpts for item in review.coverage}
    if len(coverage) != len(review.coverage) or coverage.keys() != {fact.fact_id for fact in facts}:
        raise VoiceGateError("The independent review did not cover every source fact exactly once.")
    allowed = set().union(*(_supported_measurements(fact.text) for fact in facts))
    if set(measurements(script)) - allowed:
        raise VoiceGateError("The script introduced a measurement or changed its comparison.")
    if _clock_times(script) - set().union(*(_clock_times(fact.text) for fact in facts)):
        raise VoiceGateError("The script introduced an unsupported clock time.")
    _check_chart_trends(facts, script)
    _check_reference_sequence(facts, script)
    script_text = _plain(script)
    table_labels = {fact.subject_label for fact in facts if fact.kind == "table" and fact.subject_label}
    step_positions = []
    for fact in facts:
        excerpts = [_plain(part) for part in coverage[fact.fact_id]]
        if any(not part or part not in script_text for part in excerpts):
            raise PresenterCoverageError([fact.fact_id], f"Review evidence for {fact.fact_id} is absent from the actual script.", coverage=coverage)
        ordered = sorted(coverage[fact.fact_id], key=lambda excerpt: script_text.index(_plain(excerpt)))
        if not _check_native_association(fact, ordered, table_labels - {fact.subject_label}):
            raise PresenterCoverageError(
                [fact.fact_id], f"{fact.fact_id}: keep the native row subject or chart period and value together.",
                coverage=coverage,
            )
        changes = fact_changes(fact.text, " ".join(ordered))
        if changes:
            raise PresenterCoverageError([fact.fact_id], f"{fact.fact_id}: {'; '.join(changes)}.", coverage=coverage)
        if step := _ORDERED_STEP.match(fact.text):
            step_positions.append((int(step[1]), min(script_text.index(part) for part in excerpts), fact.fact_id))
    if len({number for number, _, _ in step_positions}) == len(step_positions):
        steps = sorted(step_positions)
        for (_, left, earlier_id), (_, right, later_id) in zip(steps, steps[1:]):
            if left >= right:
                raise PresenterCoverageError([earlier_id, later_id],
                                             f"{earlier_id}, {later_id}: cited passages do not establish the order of the explicitly numbered steps. "
                                             "Cite the specific passage for each action in the actual wording.", coverage=coverage)
