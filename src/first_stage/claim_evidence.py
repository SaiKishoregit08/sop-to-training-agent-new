"""Verify extracted requirements against bounded, page-local source evidence."""

import re
from collections import defaultdict
from typing import Literal

from src.core.requirement_text import has_instruction, parse_table_fields
from src.core.schemas import IntermediateJSONPackage, SourceCitation, StrictContractModel
from src.first_stage.source_obligations import (
    QUANTITY_RE, continuous_page_texts, normalized_text, obligation_similarity, page_texts, section_key,
)
from src.ingestion.parser import ParsedSOPDocument

_BOUNDARY = re.compile(
    # A temperature unit ends a sentence. Other single letters can be initials.
    r"(?:(?<=°[CF]\.)|(?<!\b[A-Za-z0-9]\.))(?<!\bvs\.)(?<=[.!?])\s+(?=[A-Z\d])|\s+(?=(?:[-•●]\s|\d{1,3}\.\s))"
)
_LABEL = re.compile(r"^(?:[-•●]\s+|\d{1,3}\.\s+)?([^:!?]{2,90}):\s+")
_CLAUSE_LABEL = re.compile(r"\b(?:if|unless|when|before|after|until|except|upon|only|not)\b", re.I)
_SEPARATE_DOCUMENT = re.compile(
    r"\b(?:separate|standalone|external)\s+(?:(?:approved|controlled|equipment|maintenance|inventory|reference)\s+){0,4}"
    r"(?:inventory|list|register|document|manual|form|procedure|schedule)\b|"
    r"\b(?:inventory|list|register|document|manual|form|procedure|schedule)\b.{0,44}"
    r"\b(?:provided|maintained|issued|controlled|published|listed)\s+separately\b", re.I,
)
_POLARITY = re.compile(r"\b(?:do not|must not|shall not|never)\s+", re.I)
_INLINE_DOCUMENT = re.compile(r"\b(?:listed|shown|specified|defined|given)\s+below\b|\b(?:table|list)\s+below\b", re.I)
_ROLE_SECTION = re.compile(r"\b(?:roles|responsibilities|role assignments)\b", re.I)
_ROLE_SUFFIX = re.compile(r"\s+(?:duties|responsibilities)$", re.I)
_SCOPE_TITLE = re.compile(r"\b(?:scope|applicability)\b", re.I)
_EXCLUSIONS = re.compile(r"^Exclusions?\s*:\s*", re.I)
_ACTION_LABEL = re.compile(
    r"^(?:apply|attach|check|close|confirm|inspect|open|perform|quarantine|record|release|remove|set|verify|wear)\b"
    r"|\b(?:must|shall|never|required to)\b", re.I,
)


class ClaimEvidence(StrictContractModel):
    requirement_id: str
    source: SourceCitation
    action_or_condition: str
    group_label: str
    source_spans: list[str]
    status: Literal["verified", "review", "contradicted"]
    reason: str


def _key(text: str) -> str:
    cleaned = re.sub(r"(?:^|\s)[•●]\s+", " ", normalized_text(text))
    return " ".join(cleaned.translate(str.maketrans({"“": '"', "”": '"'})).split()).rstrip(".")


def _measures(text: str) -> tuple[str, ...]:
    return tuple("".join(match.group().split()).replace("–", "-").replace("−", "-")
                 for match in QUANTITY_RE.finditer(text))


def _excerpt(value: str, text: str) -> bool:
    return bool(re.search(rf"(?<!\w)(?<!\d\.){re.escape(_key(value))}(?!\w|\.\d)", _key(text)))


def _preserved_detail(value: str, span: str) -> bool:
    # A stored limit can quote part of a longer expression, such as 70%
    # within 70% v/v. Its complete qualifier remains in the source clause.
    normalized = " ".join(span.split()).replace("–", "-").replace("−", "-")
    return _excerpt(value, span) and all(
        re.search(rf"(?<!\w)(?<!\d\.){re.escape(match.group().replace('–', '-').replace('−', '-'))}(?!\w|\.\d)", normalized)
        for match in QUANTITY_RE.finditer(" ".join(value.split()))
    )


def _spans(text: str):
    parts = [re.sub(r"^[-•●]\s+", "", part.strip()) for part in _BOUNDARY.split(text) if part.strip()]
    for index, part in enumerate(parts):
        if not part:
            continue
        # The parser retains short role and numbered step labels in prose.
        label = _LABEL.match(part)
        numbered_step = re.match(r"^\d{1,3}\.\s+", part)
        if label and (numbered_step or not (_CLAUSE_LABEL.search(label[1]) or _measures(label[1]))):
            body = part[label.end():]
        elif numbered_step:
            body = part[numbered_step.end():]
        else:
            body = part
        if body != part:
            yield body
        combined = [part, body] if body != part else [part]
        yield from combined
        for following in parts[index + 1:index + 5]:
            if _LABEL.match(following) or combined[0].endswith((":", ";")):
                break
            combined = [span + " " + following for span in combined]
            yield from combined


def _row_text(row: tuple[tuple[str, str], ...]) -> str:
    return "; ".join(f"{label}: {value}" for label, value in row)


def matches_prose_claim(statement: str, details: list[str], text: str) -> bool:
    """Check a complete prose claim and its attached details against local source text."""
    return any(
        _key(span) == _key(statement) and all(_preserved_detail(detail, span) for detail in details)
        for span in _spans(text)
    )


def matches_split_clause(statement: str, exceptions: list[str], span: str) -> bool:
    """Protect an explicitly attached condition when extraction stores it separately."""
    return any(_key(span) == _key(statement.rstrip(".") + separator + exception)
               for exception in exceptions if has_instruction(exception) for separator in ("; ", ", "))


def audit_source_claims(
    parsed: ParsedSOPDocument, package: IntermediateJSONPackage,
) -> list[ClaimEvidence]:
    """Prove complete wording or same-row cells. Similarity cannot approve a claim."""
    prose = defaultdict(list)
    tables = defaultdict(list)
    continuous = defaultdict(list)
    roles = defaultdict(set)
    heading_sections = defaultdict(set)
    scope = set()
    for chunk in parsed.chunks:
        section = section_key(chunk.section_number)
        heading_sections[_key(chunk.section_title)].add(section)
        heading_sections[_key(f"{chunk.section_number} {chunk.section_title}")].add(section)
        for table in chunk.tables:
            for row in table.rows:
                fields = tuple(
                    ((table.headers[index].strip() if index < len(table.headers) else "") or f"Column {index+1}", value)
                    for index, value in enumerate(row) if value.strip()
                )
                if fields:
                    # Some layout providers retain a multipage table on its first page.
                    # A row must still be backed on the page cited by the requirement.
                    tables[section, table.page].append(fields)
        if chunk.is_likely_annexure:
            continue
        for page, last, text in continuous_page_texts(chunk):
            if page != last:
                continuous[section, page, last].extend(_spans(text))
        for page, text in page_texts(chunk, require_proven_page=True):
            spans = tuple(_spans(text))
            prose[section, page].extend(spans)
            if re.search(r"\b(?:references?|bibliography|related\s+documents|supporting\s+documents)\b", chunk.section_title, re.I):
                prose[section, page].append(text)
            if _SCOPE_TITLE.search(chunk.section_title):
                scope.add((section, page))
            if _ROLE_SECTION.search(chunk.section_title):
                for span in spans:
                    if label := _LABEL.match(span):
                        roles[section, page].add((_key(label[1]), _key(span[label.end():])))

    report = []
    for module in package.modules:
        for req in module.requirements:
            if not req.eligibility.include_in_ppt:
                continue
            source = req.source
            section = section_key(source.section)
            matches_by_heading = heading_sections.get(_key(source.section), set())
            if len(matches_by_heading) == 1:
                section = next(iter(matches_by_heading))
            keys = [(section, page) for page in range(source.page, (source.page_end or source.page) + 1)]
            local_prose = [span for key in keys for span in prose[key]]
            if source.page_end and source.page_end != source.page:
                local_prose.extend(continuous[section, source.page, source.page_end])
            local_rows = [row for key in keys for row in tables[key]]
            fields = parse_table_fields(req.statement) if req.presentation == "table" else []
            alternatives = [*local_prose, *map(_row_text, local_rows)]
            matches = [span for span in alternatives if _key(span) == _key(req.statement)]
            if not matches and fields:
                matches = [_row_text(row) for row in local_rows
                           if [(_key(a), _key(b)) for a, b in fields] == [(_key(a), _key(b)) for a, b in row]]
            if not matches:
                matches = [f"{row[0][1]}: {row[1][1]}" for row in local_rows if len(row) == 2
                           and _key(row[0][1]) == _key(req.group_label) and _key(row[1][1]) == _key(req.statement)]
            details = [v for v in (*req.verbatim_limits, *req.exceptions) if has_instruction(v)]
            supporting = [s for k in keys if k in scope for s in prose[k] if _EXCLUSIONS.match(s)]
            matching = [span for span in matches if _measures(req.statement) == _measures(span)]
            evidence = next((span for span in matching if all(_preserved_detail(v, span) for v in details)), None)
            if not evidence and req.exceptions and supporting:
                for span in matching:
                    companion = next((s for s in supporting
                                      if all(_preserved_detail(v, f"{span} {s}") for v in details)), None)
                    if companion:
                        evidence = f"{span} {companion}"
                        break
            if not evidence:
                evidence = next((span for span in local_prose if matches_split_clause(req.statement, req.exceptions, span)
                                 and all(_preserved_detail(v, span) for v in details)), None)
            role_sources = {role for key in keys for role in roles[key]}
            if role_sources:
                role_label = _key(_ROLE_SUFFIX.sub("", req.group_label))
                role_span = next((span for span in local_prose if (label := _LABEL.match(span))
                    and any(_key(label[1]) == actor and _key(span[label.end():]) == body
                            and ((_key(req.statement) == body and role_label == actor)
                                 or (_key(req.statement) in (f"{actor}: {body}", f"{actor} {body}")
                                     and (role_label in {actor, "role", "responsibilities"}
                                          or actor.endswith(f" ({role_label})")))
                            ) for actor, body in role_sources)
                    and all(_preserved_detail(v, span) for v in details)), None)
                evidence = role_span
            label_is_claim = bool(_ACTION_LABEL.search(req.group_label) or _measures(req.group_label)
                                  or _SEPARATE_DOCUMENT.search(req.group_label))
            label_unverified = label_is_claim and bool(evidence) and not any(
                _key(req.group_label) in _key(span) for span in (evidence, *local_prose)
            )
            if label_unverified:
                evidence = None
            status = "verified" if evidence else "review"
            reason = "complete_source_span" if evidence else (
                "unverified_training_label" if label_unverified else "equivalence_unverified"
            )
            if not evidence:
                claim = " ".join((req.group_label, req.statement, *details))
                if _SEPARATE_DOCUMENT.search(claim) and any(_INLINE_DOCUMENT.search(span) for span in local_prose) and not any(
                    _SEPARATE_DOCUMENT.search(span) for span in alternatives
                ):
                    status, reason = "contradicted", "unsupported_separate_document"
                elif any(
                    _measures(req.statement) != _measures(span)
                    and _key(QUANTITY_RE.sub(" <value> ", req.statement)) == _key(QUANTITY_RE.sub(" <value> ", span))
                    or bool(_POLARITY.search(req.statement)) != bool(_POLARITY.search(span))
                    and _key(_POLARITY.sub("", req.statement)) == _key(_POLARITY.sub("", span))
                    for span in alternatives
                ):
                    status, reason = "contradicted", "altered_quantity_or_prohibition"
            candidates = sorted(alternatives, key=lambda span: obligation_similarity(req.statement, span), reverse=True
                                )[:3] if not evidence and not matches else matches[:3]
            report.append(ClaimEvidence(requirement_id=req.req_id, source=source, action_or_condition=req.statement,
                                        group_label=req.group_label,
                                        source_spans=[evidence] if evidence else candidates,
                                        status=status, reason=reason))
    return report
