"""Conservative local evidence matching. Unknown rewrites stay unresolved.

The tuples below are internal, ordered clause signatures. They do not add fields
to the package, grant eligibility, or infer chronology from presentation order.
"""
from __future__ import annotations

import re
from collections import Counter

from src.core.requirement_text import parse_table_fields


_SENTENCES = re.compile(r"(?<=[.!?;])\s+|\n+")
_PASSIVE = re.compile(
    r"(.+?)\s+(must|shall|may|should)\s+be\s+([\w-]+)\s+by\s+(.+)", re.I
)
_VERBS = {
    "signed": "sign", "approved": "approve", "reviewed": "review", "verified": "verify",
    "recorded": "record", "entered": "enter", "logged": "log", "inspected": "inspect",
    "retained": "retain", "checked": "check", "completed": "complete", "closed": "close",
    "opened": "open", "archived": "archive", "countersigned": "countersign",
}
_ALIASES = {
    "confirm": "verify", "check": "verify", "log": "record", "enter": "record",
    "halt": "stop", "counter-sign": "countersign",
}
_RELATION = re.compile(
    r"\b(before|after|until|while|whenever|when|unless|if|once|upon|provided that)\b", re.I
)
_OPERATOR = re.compile(
    r"^(?:please\s+)?(?:(?:must|shall|may|should|never)\s+)?([\w-]+)\b", re.I
)
_COORDINATE = re.compile(r"\s+and\s+(?=(?:sign|record|log|enter|verify|confirm|check|review|"
                         r"countersign|counter-sign|notify|retain|archive|inspect|stop|halt)\b)", re.I)
_EXPLICIT = re.compile(r"\b(?:then|first|last|next|subsequently|simultaneously|concurrently|"
                       r"before|after|until|during|while|once|prior to|following)\b", re.I)


def _phrase(text: str) -> str:
    text = text.strip(" \t.,:;")
    if (match := _PASSIVE.fullmatch(text)) and match[3].lower() in _VERBS:
        text = f"{match[4]} {match[2]} {_VERBS[match[3].lower()]} {match[1]}"
    text = re.sub(r"\bshall\b", "must", text, flags=re.I)
    text = re.sub(r"^(?:do not|never)\s+", "never ", text, flags=re.I)
    text = re.sub(r"^please\s+", "", text, flags=re.I)
    text = re.sub(r"\bthe\s+", "", text, flags=re.I)
    # Alias only a predicate, never a noun inside a label, record or identifier.
    head = re.search(r"\b(?:must|may|should)\s+([\w-]+)", text, re.I) or _OPERATOR.match(text)
    if head and head[1].lower() in _ALIASES:
        word = head[1].lower()
        # Movement and physical access are not documentation synonyms.
        if word != "enter" or re.search(r"\b(?:in|into|on)\b", text[head.end():], re.I):
            text = text[:head.start(1)] + _ALIASES[word] + text[head.end(1):]
    # Preserve case on codes, units and inner terms. Keep punctuation in identifiers,
    # ranges and decimals. A sentence-initial capital is presentation only.
    if re.match(r"^[A-Z][a-z]+(?:\s|$)", text):
        text = text[0].lower() + text[1:]
    return " ".join(text.split())


def _unit(text: str) -> tuple[str, ...]:
    text = re.sub(r"\bprior to\b", "before", text, flags=re.I)
    if match := _RELATION.search(text):
        if match.start() == 0:
            parts = re.split(r"[:,]\s+", text[match.end():], maxsplit=1)
            if len(parts) == 2:
                return match[1].lower(), _phrase(parts[0]), _phrase(parts[1])
        else:
            return match[1].lower(), _phrase(text[match.end():]), _phrase(text[:match.start()])
    return ("assertion", _phrase(text))


def clauses(text: str) -> tuple[tuple[str, ...], ...]:
    """Keep each guard and its consequence in one unit. Never sort their words."""
    text = re.sub(r":\s*\n\s*", ": ", text)
    units = []
    for sentence in _SENTENCES.split(text.strip()):
        sentence = re.sub(r"^(?:[-*]|\d+[.)])\s+", "", sentence.strip()).rstrip(".;")
        if not sentence:
            continue
        if _RELATION.search(sentence) or re.search(r"\b(?:not|never|may|or)\b", sentence, re.I):
            units.append(_unit(sentence))
        else:
            units.extend(_unit(part) for part in _COORDINATE.split(sentence))
    return tuple(units)


def equivalent(source: str, rendered: str, *, listed: bool = True) -> bool:
    """Require support in both directions, including repeated obligations."""
    if source.strip() == rendered.strip():
        return True
    fields = parse_table_fields(source)
    if fields:
        return same_fields(fields, parse_table_fields(rendered))
    left, right = clauses(source), clauses(rendered)
    if not left or not right:
        return False
    if listed or _EXPLICIT.search(source) or _EXPLICIT.search(rendered):
        return left == right
    return Counter(left) == Counter(right)


def same_fields(source: list[tuple[str, str]], candidate: list[tuple[str, str]]) -> bool:
    """Bind each value to its own field and row, including repeated columns."""
    def fields(row):
        return [(key.strip(), " ".join(value.rstrip(".").split())) for key, value in row]

    a, b = fields(source), fields(candidate)
    if len({key for key, _ in a}) != len(a):
        return a == b
    return Counter(a) == Counter(b)


def markdown_cells(row: str) -> list[str]:
    return [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", row.strip()[1:-1])]


def row_evidence(segment: str, headers: list[str], group: str) -> list[tuple[str, str]]:
    """Reconstruct structured evidence from a native row or a labelled bullet."""
    if segment.strip().startswith("|"):
        cells = markdown_cells(segment)
        if len(headers) != len(cells):
            return []
        if len(cells) == 3 and cells[0] == group and (fields := parse_table_fields(cells[1])):
            return fields
        return list(zip(headers[:-1], cells[:-1]))
    line = segment.strip().splitlines()[0] if segment.strip() else ""
    return parse_table_fields(line.split(":** ", 1)[-1].strip())


def learner_body(block: str) -> str:
    """Exclude compiler metadata, retaining labelled learner text and evidence."""
    return "\n".join(line.rstrip() for line in block.splitlines()[1:]
                     if line.strip() and line.strip() != "---" and not line.startswith((
                         "- **Layout:**", "- **Visual Guidance:**", "- **Part:**", "- **Watermark:**",
                         "- **Visual Assets:**", "- **Footer Citation:**")))


def _payload(line):
    if line.startswith("|"):
        cells = markdown_cells(line)
        if len(cells) == 3:
            return (cells[0], cells[2]), cells[1]
        return (line,), ""
    if ":**" in line:
        label, text = line.split(":**", 1)
        if label.endswith(("Source citation", "Verbatim Limits", "Exceptions", "Explicit Exclusions")):
            return (line,), ""
        return (label,), text.strip()
    return (), line.removeprefix("- ").strip()


def rendered_equivalent(expected: str, body: str, *, listed: bool) -> bool:
    """Account for every learner line, including additions outside known segments."""
    if body == expected:
        return True

    def groups(block):
        result = []
        for line in block.splitlines():
            label, text = _payload(line.strip())
            if not label and result and result[-1][0] and not result[-1][0][0].startswith("|"):
                result[-1][1].append(text)
            else:
                result.append((label, [text]))
        return result
    left, right = groups(expected), groups(body)
    return len(left) == len(right) and all(
        a == b and equivalent("\n".join(x), "\n".join(y), listed=listed)
        for (a, x), (b, y) in zip(left, right)
    )


_BINDING = re.compile(
    r"\b(?:shall|must|mandatory|required|never|prohibited|do not)\b|"
    r"^(?:record|document|enter|retain|log|complete|sign|counter-?sign|send|submit|verify|approve|review)\b", re.I
)


def is_binding(text: str) -> bool:
    return any(_BINDING.search(s.strip()) for s in _SENTENCES.split(text))


def predicate_position(span, match):
    """Disambiguate an action cue using clause boundaries and surrounding syntax."""
    before = span[:match.start()].rstrip()
    if re.search(r"(?:^|[.!?;]\s+)(?:[-*\u2022]|\d+[.)])$", before):
        before = ""
    after = span[match.end():].lstrip()
    modal = re.search(r"\b(?:must|shall|may|should|never|to|then|immediately|not)$", before, re.I)
    if re.search(r"\b(?:must|shall|should|may) be$", before, re.I):
        return True
    if not after or after[0] in ":.,;":
        return bool(modal)
    if re.match(r"(?:is|was|are|has|status|time|duration|interval|period|rate|limit|means)\b", after, re.I):
        return False
    return bool(not before or modal or re.search(
        r"(?:[.;,:]|\b(?:and|or))$", before, re.I
    ))


def escalation_terms(req, pattern):
    """Use value spans only. Labels, bare statuses and descriptions are not commands."""
    fields = parse_table_fields(req.statement) if req.presentation == "table" else []
    spans = [value for _, value in fields] if fields else [req.statement]
    for span in spans:
        for match in pattern.finditer(span):
            term = match.group()
            if (" " in term or "/" in term or predicate_position(span, match)
                    or re.search(r"\b(?:place|put|keep)\b[^.;]*\bon\s*$", span[:match.start()], re.I)):
                yield term


def background_supported(source, candidate):
    """Allow existing opt-in summaries of purpose only within source vocabulary."""
    def terms(text):
        text = re.sub(r"\b(?:lab|laboratories)\b", "laboratory", text.lower())
        text = re.sub(r"\bmfg\b", "manufacturing", text)
        text = re.sub(r"\b(?:minimize|reduce)\w*\b", "reduce", text)
        text = re.sub(r"\b(\w+) operates\b", r"operate \1", text)
        text = re.sub(r"\b(?:operates?|operating)\b", "operate", text)
        text = re.sub(r"\bstandardiz(?:e|ed|ing)\b", "standardize", text)
        text = re.sub(r"\bprevents\b", "prevent", text)
        text = re.sub(r"^purpose:\s*", "", text)
        text = re.sub(r"\b(?:checks|inspections)\b", "checks", text)
        return [word for word in re.findall(r"[\w-]+", text)
                if word not in {"and", "the", "on", "of", "for", "to", "in", "a", "an"}]
    # Require a monotone match; vocabulary overlap cannot license swapping operands.
    if _RELATION.search(source) or re.search(r"\b(?:no|not|only|except|may|unless|without)\b", source, re.I):
        return False
    evidence = iter(terms(source))
    target = terms(candidate)
    return (bool(target) and all(word in evidence for word in target)
            and not is_binding(candidate) and not _RELATION.search(candidate)
            and re.findall(r"\d+", source) == re.findall(r"\d+", candidate))
