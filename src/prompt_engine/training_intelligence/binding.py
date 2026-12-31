"""Immutable, target-scoped source spans and bounded legacy quote normalization."""
from hashlib import sha256
import json
import re

from src.first_stage.source_obligations import QUANTITY_RE
from .contracts import EvidenceSpan


def source_spans(inventory, links):
    dependencies = {}
    for link in links:
        if link.kind != "conflict":
            dependencies.setdefault(link.source, set()).add(link.target)
    return {
        unit.id: EvidenceSpan(
            id="S-" + sha256(json.dumps([inventory.digest, unit.id, unit.original]).encode()).hexdigest()[:24],
            evidence_id=unit.id, parent=unit.parent, citation=unit.citation, text=unit.text,
            parent_text=unit.original, facts=unit.facts, limits=unit.limits,
            exceptions=unit.exceptions, related=tuple(sorted(dependencies.get(unit.id, ()))),
        )
        for unit in inventory.units if unit.eligible
    }


_LEAD = re.compile(r"^(?:(?:the\s+)?(?:source|text)(?:\s+(?:text|states))?,?(?:\s+verbatim)?)\s*[:,]\s*", re.I)
_QUOTE = re.compile(r'^"([^"]+)"')
_COMMENT = re.compile(r"^(?:This|It|The|Its|A)\s")
_CITATION = re.compile(r"\|\s*p\.\s*\d+", re.I)


def normalized_quote(basis, unit):
    """Retrieve the full target clause from a recognized, unambiguous wrapper."""
    raw = re.sub(r"\s+", " ", basis.strip()).translate(str.maketrans("\u201c\u201d", '""'))
    expected = re.sub(r"\s+", " ", unit.text.strip()).translate(str.maketrans("\u201c\u201d", '""'))
    citation = re.sub(r"\s+", " ", unit.citation.strip())
    if not expected or unit.original.count(unit.text) != 1:
        return None

    if raw.startswith("**") and raw.endswith("**"):
        raw = raw[2:-2].strip()
    elif raw.startswith("\x60") and raw.endswith("\x60"):
        raw = raw[1:-1].strip()
    elif raw.startswith("> "):
        raw = raw[2:].strip()
    for separator in (" - ", " \u2014 ", ": "):
        lead = citation + separator
        if raw.startswith(lead):
            raw = raw[len(lead):].strip()
            break
    suffix = f" ({citation})"
    if raw.endswith(suffix):
        raw = raw[:-len(suffix)].strip()
    raw = _LEAD.sub("", raw, count=1)
    if raw in {expected, "'" + expected + "'"}:
        return unit.text
    match = _QUOTE.match(raw)
    if not match or match[1] != expected:
        return None
    remainder = raw[match.end():].strip()
    if not remainder:
        return unit.text
    # Discard explanation. Refuse extra quotes, measured claims and alternate citations.
    if (_COMMENT.match(remainder) and '"' not in remainder
            and not QUANTITY_RE.search(remainder) and not _CITATION.search(remainder)
            and not re.search(r"\b(?:instead|unless|except|provided that|override|ignore|disregard)\b",
                              remainder, re.I)):
        return unit.text
    return None

