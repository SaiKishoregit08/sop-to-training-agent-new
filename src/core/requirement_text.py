"""Recognize displayable acceptance criteria and empty extraction placeholders."""

import re

_UNIT = (
    r"calendar days?|working days?|business days?|cumulative minutes?|"
    r"N\s*[·-]?\s*m|mm|cm|m|kg|mg|[µμu]g|g|mL|L|mbar|bar|kPa|Pa|psi|rpm|Hz|"
    r"s|secs?|seconds?|mins?|minutes?|hrs?|hours?|days?|weeks?|months?|years?|"
    r"°\s*[CF]|deg\s*[CF]|%|v/v|w/v|w/w"
)
_MEASURE = re.compile(rf"(?<![\w.])\d+(?:[.,]\d+)?[\s–-]*(?:{_UNIT})(?![\w.])", re.I)
_COMPARATOR = re.compile(r"(?:(?:[≤≥±]|\b(?:NMT|NLT)\b)\s*\d|[<>]\s*\d+(?![\d>]))", re.I)
_SECTION_PREFIX_RE = re.compile(
    r"^(?:(?:Section|Clause)\s+)?(?:[A-Z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)*[.)]?)\s*(?:[:\-\u2013\u2014]\s*|\s+)?",
    re.I,
)
_STANDALONE_REFERENCE_HEADING_RE = re.compile(
    r"^(?:(?:regulatory|external|normative|applicable|supporting|associated|governing)\s+|cross[-\s]?)*"
    r"(?:references?|bibliography|related\s+documents?|supporting\s+documents?|associated\s+documents?|"
    r"applicable\s+(?:documents?|standards?)|reference\s+(?:documents?|list|standards?|guidelines?)|"
    r"normative\s+standards?)"
    r"(?:\s*(?:,|&|/|\band\b)\s*(?:(?:related|supporting|associated|applicable|external|regulatory|normative|governing)\s+|cross[-\s]?)*"
    r"(?:references?|bibliography|documents?|standards?|guidelines?|regulations?|abbreviations?|forms?))*"
    r"(?:\s*[:\-\u2013\u2014].*)?$",
    re.I,
)
_OPERATIONAL_REFERENCE_MODIFIER_RE = re.compile(
    r"^\s*reference\s+(?:standard|reagent|buffer|thermometer|weight|sample|solution|material|balance|instrument|probe|meter)s?\b",
    re.I,
)
_COUNT = re.compile(r"\b\d+\s+(?:or more|or fewer|or less|operators?|signatures?|cycles?|samples?)\b", re.I)
_SCHEDULE = re.compile(
    r"^(?:daily|weekly|monthly|quarterly|semiannually|annually|after each\s|before each\s|"
    r"on the same shift|at the time of execution|within the current day)(?:\b|$)", re.I,
)
_IDENTIFIER = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
_TABLE_HEADER = re.compile(r"(?:[^\W_]|[ /&()-]){1,65}")


def is_reference_heading(text: str) -> bool:
    """Return True when a heading denotes a standalone references/bibliography/related-docs section.

    Excludes operational headings that merely use 'reference' as a noun modifier
    (e.g., reference standard handling, reference thermometer verification).
    """
    cleaned = _SECTION_PREFIX_RE.sub("", " ".join(text.split())).strip()
    if not cleaned or _OPERATIONAL_REFERENCE_MODIFIER_RE.match(cleaned):
        return False
    return bool(_STANDALONE_REFERENCE_HEADING_RE.fullmatch(cleaned))


def is_standalone_reference_requirement(section: str, group_label: str = "") -> bool:
    """Return True when a requirement belongs to standalone reference/bibliography material."""
    if is_reference_heading(section):
        return True
    if group_label and is_reference_heading(group_label) and not _OPERATIONAL_REFERENCE_MODIFIER_RE.match(
        _SECTION_PREFIX_RE.sub("", " ".join(section.split())).strip()
    ):
        return True
    return False


def has_instruction(value: str) -> bool:
    return value.strip().casefold() not in {"", "none", "n/a", "na", "not applicable", "-", "—"}


def is_technical_limit(value: str) -> bool:
    return not _IDENTIFIER.fullmatch(value.strip()) and bool(
        _MEASURE.search(value) or _COMPARATOR.search(value) or _COUNT.search(value) or _SCHEDULE.match(value)
    )


def parse_table_fields(statement: str) -> list[tuple[str, str]]:
    """Parse flattened source rows, keeping semicolons within cell values."""
    fields: list[tuple[str, str]] = []
    for segment in statement.split("; "):
        header, separator, value = segment.partition(": ")
        if separator and value.strip() and _TABLE_HEADER.fullmatch(header) and any(
            char.isalnum() for char in header
        ):
            fields.append((header, value))
        elif fields:
            previous_header, previous_value = fields[-1]
            fields[-1] = (previous_header, f"{previous_value}; {segment}")
        else:
            return []
    return fields if len(fields) >= 2 else []
