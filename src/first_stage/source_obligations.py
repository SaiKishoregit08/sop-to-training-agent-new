"""Read bounded source clauses from the parser's page and section evidence."""

from dataclasses import dataclass
import re
import unicodedata

from src.ingestion.parser import SectionChunk

_UNITS = (
    r"CFU(?:\s*(?:/|per\s+)(?:glove|plate|m³|m3|cm²|cm2|swab|sample))?|ACPH|"
    r"m³/hr?|m³/min|µL/min|L/min|mL/min|mL/hr?|L/hr?|"
    r"mg/mL|µg/mL|ug/mL|g/L|mg/L|mg/kg|µg/kg|ug/kg|"
    r"m³|m3|cm²|cm2|m²|m2|µm|μm|um|"
    r"kg|mg|µg|ug|g|mm|cm|m|mL|L|°\s*[CF]|N[·-]?m|kPa|Pa|psi|bar|mbar|hPa|MPa|mmHg|ppm|ppb|Hz|rpm|seconds?|"
    r"(?:cumulative\s+)?minutes?|hours?|(?:(?:calendar|business|working)\s+)?days?|weeks?|months?|years?|"
    r"wash\s+cycles?|cycles?|passes?|"
    r"%(?:\s*(?:v/v|w/v|w/w))?(?:\s*RH)?"
)
_NUMBER = r"[-−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[-−]?\d+(?:[.,]\d+)?"
_CONDITION = r"<=|>=|≤|≥|<|>|±|\+/-|NMT|NLT|no\s+more\s+than|not\s+exceeding|over|under|exceeding|(?:greater|more|less)\s+than|at\s+least|at\s+most|minimum(?:\s+of)?|maximum(?:\s+of)?"
QUANTITY_RE = re.compile(
    rf"\bClass\s+\d+\b|(?<![\w.])(?:(?:{_CONDITION})\s*)?(?:{_NUMBER})"
    rf"(?:\s*(?:[–—-]|to)\s*(?:{_NUMBER}))?\s*(?:-\s*)?(?:{_UNITS})(?![A-Za-z0-9])"
    rf"|(?<![\w.])(?:NMT|NLT)\s+(?:{_NUMBER})(?:\s*(?:per\s*(?:m³|m3|plate|glove)))?(?![\w,.])", re.I,
)
_STEP = re.compile(r"(?<!\S)(\d{1,3})\.\s+([A-Z][^:]{2,85}):\s+")
_PAGE = re.compile(r"^\[Page\s+(\d+)\]$", re.M)
_FOOTER = re.compile(
    r"^(?:Page\s+\d+\s+of\s+\d+|(?:Controlled\s+)?SOP-\S+.*\[(?:APPROVED|DRAFT|SUPERSEDED|PENDING_APPROVAL)\](?:\s+Page\s+\d+\s+of\s+\d+)?)$",
    re.I,
)
_TRAILING_FOOTER = re.compile(
    r"\s+(?:Controlled\s+)?SOP-[A-Z0-9_-]+.*?\[(?:APPROVED|DRAFT|SUPERSEDED|PENDING_APPROVAL)\]\s*(?:Page\s+\d+\s+of\s+\d+)?\s*$",
    re.I,
)
_EMBEDDED_IMAGE = re.compile(r"^\[Visual Asset: [A-Z]+-\d+\] Embedded image [A-Z]+-\d+$", re.I)
_BINDING = re.compile(r"\b(?:must|shall|prohibited|never|required|restricted)\b", re.I)
_EXPLICIT_REQUIREMENT = re.compile(r"\brequires?\b", re.I)
_SENTENCE_END = re.compile(r"(?<!\b[A-Za-z]\.)(?<!\betc\.)(?<=[.!?])\s+(?=[A-Z])")
_IMPERATIVE = re.compile(
    r"^(?:place|switch|wear|handle|obtain|apply|verify|inspect|confirm|check|record|ensure|"
    r"maintain|use|keep|allow|remove|open|close|move|set|stop|hold|notify|retire|replace|clean|retain)\b", re.I,
)
_NON_OPERATIONAL = re.compile(
    r"\b(?:bibliography|glossary|terminology|abbreviations?|definitions?|"
    r"table of contents|front matter|document control|revision history)\b|"
    r"\breference\s+(?:documents?|list|regulations?|standards?)\b|\breferences\b",
    re.I,
)
_EXACT_REFERENCE_TITLE = re.compile(
    r"^(?:(?:section|clause)\s+)?(?:[A-Z]?\d+(?:\.\d+)*[.)]?\s*)?reference(?:s)?(?:\s*[:\-\u2013\u2014].*)?$",
    re.I,
)
_SECTION_NUMBER = re.compile(r"^(?:(?:section|clause)\s+)?([a-z]\.\d+(?:\.\d+)*|\d+(?:\.\d+)+)(?![\d.])", re.I)
_SYNTHETIC_SECTION = re.compile(r"^SEC-\d+\b", re.I)
_NUMBERED_START = re.compile(r"(?<!\S)\d{1,3}(?:\.\d{1,3})*[.)]\s+(?=[A-Z])")


@dataclass(frozen=True)
class SourceObligation:
    section: str
    page: int
    label: str
    text: str
    is_step: bool


def section_key(text: str) -> str:
    match = _SECTION_NUMBER.match(text.strip())
    return match[1].casefold() if match else normalized_text(text)


def section_citation_keys(chunk: SectionChunk) -> set[str]:
    """Return accepted spellings of this chunk's source citation."""
    number = " ".join(chunk.section_number.casefold().split())
    title = " ".join(chunk.section_title.casefold().split())
    keys = {title} if title else set()
    if number and not _SYNTHETIC_SECTION.match(number):
        keys.add(number)
        if number != "front_matter":
            keys.update((f"section {number}", f"clause {number}"))
        if title:
            keys.update(f"{number}{separator}{title}" for separator in (" ", ": ", " - ", " — ", " – "))
    return keys


def normalized_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(value.translate(str.maketrans({"–": "-", "—": "-", "−": "-", "’": "'"})).split())


def quantity_key(text: str) -> str:
    value = normalized_text(text)
    for pattern, replacement in (
        (r"^(?:not exceeding|no more than|at most|maximum(?: of)?)\s+", "<="),
        (r"^(?:over|exceeding|greater than|more than)\s+", ">"),
        (r"^(?:under|less than)\s+", "<"),
        (r"^(?:at least|minimum(?: of)?)\s+", ">="),
    ):
        value = re.sub(pattern, replacement, value)
    value = re.sub(r"\s+to\s+", "-", value)
    return re.sub(r"\s+", "", value.replace("≥", ">=").replace("≤", "<=").replace("+/-", "±"))


def quantities(text: str) -> set[str]:
    return {quantity_key(match.group()) for match in QUANTITY_RE.finditer(text)}


def page_texts(chunk: SectionChunk, *, require_proven_page: bool = False):
    """Yield source text with PDF whitespace repaired and control artifacts removed."""
    text = chunk.content_markdown
    markers = list(_PAGE.finditer(text))
    if require_proven_page and not markers and chunk.page_start != chunk.page_end:
        return
    sections = (
        [(int(match[1]), text[match.end():markers[i + 1].start() if i + 1 < len(markers) else len(text)])
         for i, match in enumerate(markers)]
        if markers else [(chunk.page_start, text)]
    )
    for page, body in sections:
        lines = [line.strip() for line in body.splitlines()
                 if line.strip() and not line.lstrip().startswith(("#", "|"))
                 and not _FOOTER.fullmatch(line.strip()) and not _EMBEDDED_IMAGE.fullmatch(line.strip())]
        prose = re.sub(r"(?<=\w)-\n(?=[a-z])", "-", "\n".join(lines))
        prose = re.sub(r"(\b[A-Z]{2,}(?:-[A-Z0-9]+)+-)\n(?=\d+(?:-[A-Z0-9]+)*\b)", r"\1", prose)
        prose = _TRAILING_FOOTER.sub("", prose.replace("\n", " ")).strip()
        yield page, prose


def continuous_page_texts(chunk: SectionChunk) -> list[tuple[int, int, str]]:
    """Keep an explicitly continuous sentence attached to both PDF pages."""
    blocks: list[tuple[int, int, str]] = []
    for page, text in page_texts(chunk, require_proven_page=True):
        if not text:
            continue
        if blocks and blocks[-1][1] == page - 1 and not blocks[-1][2].endswith((".", "!", "?", ":")) and (
            re.match(r"[a-z(]", text)
        ):
            start, _, previous = blocks.pop()
            next_step = _NUMBERED_START.search(text)
            continuation = text[:next_step.start()].rstrip() if next_step else text
            separator = "" if previous.endswith("-") else " "
            blocks.append((start, page, previous + separator + continuation))
            text = text[next_step.start():] if next_step else ""
        if text:
            blocks.append((page, page, text))
    return blocks


def is_operational(chunk: SectionChunk) -> bool:
    title = chunk.section_title.strip()
    is_ref_title = bool(_NON_OPERATIONAL.search(title) or _EXACT_REFERENCE_TITLE.fullmatch(title))
    return (not chunk.is_likely_annexure and chunk.section_number.upper() != "FRONT_MATTER"
            and not is_ref_title)


def definition_entries(chunk: SectionChunk):
    """Yield labeled definition-table rows with their exact PDF page."""
    if chunk.is_likely_annexure or not re.search(r"\b(?:definitions|abbreviations|glossary|terminology)\b",
                                                 chunk.section_title, re.I):
        return
    for table in chunk.tables:
        if (len(table.headers) == 2 and re.search(r"\b(?:term|abbreviation)\b", table.headers[0], re.I)
                and re.search(r"\b(?:definition|meaning)\b", table.headers[1], re.I)):
            for row in table.rows:
                if len(row) == 2 and all(row):
                    yield table.page, row[0], row[1]


def numbered_source_steps(text: str) -> list[tuple[str, str]]:
    steps = list(_STEP.finditer(text))
    return [(match[2], text[match.end():steps[index + 1].start() if index + 1 < len(steps) else len(text)].strip())
            for index, match in enumerate(steps)]


def source_obligations(chunk: SectionChunk) -> list[SourceObligation]:
    if not is_operational(chunk) or not _SECTION_NUMBER.match(chunk.section_number):
        return []
    result = []
    citation = f"{chunk.section_number} — {chunk.section_title}"
    for page, text in page_texts(chunk):
        steps = numbered_source_steps(text)
        for label, body in steps:
            # Only copy complete, bounded steps. The following page may hold the rest.
            if body.endswith(".") and len(body) <= 700 and (
                _IMPERATIVE.match(body) or _BINDING.search(body) or _EXPLICIT_REQUIREMENT.search(body)
                or any(key.startswith(("<", ">", "±")) for key in quantities(body))
            ):
                result.append(SourceObligation(citation, page, label, body, True))
        if not steps and chunk.tables:
            # Table rows have a separate check. A binding lead-in or qualifier
            # still applies to the rows, including on continuation pages.
            for sentence in _SENTENCE_END.split(text):
                if sentence.endswith(".") and len(sentence) <= 600 and (
                    _BINDING.search(sentence) or _EXPLICIT_REQUIREMENT.search(sentence)
                ):
                    result.append(SourceObligation(citation, page, chunk.section_title, sentence, False))
        elif not steps and text.endswith(".") and len(text) <= 600 and chunk.page_start == chunk.page_end:
            if _BINDING.search(text) or (quantities(text) and _IMPERATIVE.match(text)):
                result.append(SourceObligation(citation, page, chunk.section_title, text, False))
            else:
                for sentence in _SENTENCE_END.split(text):
                    if sentence.endswith(".") and _EXPLICIT_REQUIREMENT.search(sentence):
                        result.append(SourceObligation(citation, page, chunk.section_title, sentence, False))
    return result


def obligation_similarity(source: str, requirement: str) -> float:
    """Find strong wording matches without treating lexical overlap as proof of coverage."""
    def words(value: str) -> set[str]:
        return {word for word in re.findall(r"[a-z0-9]+", normalized_text(value)) if len(word) > 2}

    left, right = words(source), words(requirement)
    return len(left & right) / max(len(left), len(right), 1)
