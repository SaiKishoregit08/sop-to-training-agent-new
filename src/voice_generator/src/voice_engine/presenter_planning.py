"""Build an evidence-bound teaching plan from source relationships."""

from collections import defaultdict
from decimal import Decimal
from itertools import groupby
import re

from .contracts import (
    PresenterClaim, PresenterFact, PresenterObservation, PresenterRelationMember, PresenterSlideContext, PresenterStyle, PresenterTeachingPoint,
    PresenterTeachingRelation, PresenterWritingPlan,
)
from .presentation_context import topic_terms
from .presenter import _ACTIONS, _MANDATE, _NUMBER, _RECIPIENT, _ROLE_ACTION, _UNIT_RE, _decimal, _unit, instruction_values, required_technical_terms
from .slide_understanding import SlideUnderstanding, row_subject
from .visual_evidence import NativeConnection

_PROTECTED = {"technical_limits", "safety", "decision", "responsibilities", "procedure"}
_CONDITION = re.compile(r"\b(?:if|unless|provided that|otherwise|except)\b[^.;]*", re.I)
_TIMING = re.compile(r"\b(?:within|before|after|until|during|at least|no more than)\b[^,.;]*", re.I)
_ACTION = re.compile(r"^(?:\d+[.)]\s*)?(?:(?P<actor>(?:the|a|an)\s+[\w /-]{2,50}?)\s+)?"
                     r"(?P<action>must\b[^.;]*|shall\b[^.;]*|may\b[^.;]*|do not\b[^.;]*)", re.I)
_IMPERATIVE = re.compile(r"^(?:\d+[.)]\s*)?(?P<verb>" + "|".join(_ACTIONS.values()) + r")\b\s*(?P<object>.*)", re.I)
_EXPRESSION = re.compile(rf"(?<!\w)(?:[<>≤≥±]\s*)?[+−-]?\d+(?:[.,]\d+)*(?:\s*(?:{_UNIT_RE})(?!\w))?", re.I)
_PERIOD = re.compile(r"^(?:Q([1-4])|((?:19|20)\d{2})|(January|February|March|April|May|June|July|August|"
                     r"September|October|November|December))$", re.I)
_MONTHS = "January February March April May June July August September October November December".casefold().split()
_PERIOD_NAME = (r"(?:early[- ]season|mid[- ]season|late[- ]season|spring|summer|autumn|fall|winter|Q[1-4]|"
                r"(?:19|20)\d{2}|" + "|".join(_MONTHS) + r")")
_OBSERVATION = re.compile(
    rf"^(?:the\s+)?(?:(?P<leading>{_PERIOD_NAME})\s+)?(?P<subject>[a-z][\w -]*?)\s+(?:was|were|is|totaled|stood at)\s+"
    rf"(?P<value>(?P<currency>[$€£₹])?\s*(?P<number>{_NUMBER})(?:\s+(?P<unit>dollars?|euros?|pounds?|rupees?|{_UNIT_RE})|(?P<percent>%))?)"
    rf"(?:\s+(?:in|for|during)\s+(?P<trailing>{_PERIOD_NAME}))?[.]?$", re.I,
)
_EXPLICIT_CONDITION = re.compile(r"^(?P<trigger>(?:if|when|whenever|unless|provided that|except when)\s+[^,;]+?)"
                                 r"(?:,\s*|\s+then\s+)(?P<response>\S.*)$", re.I)
_POSTPOSED_CONDITION = re.compile(r"^(?P<response>[^;!?]+?)\s+(?P<trigger>(?:if|when|unless|provided that)\s+[^;!?]+)$", re.I)
_RESPONSE_BOUNDARY = re.compile(r"[,;]?\s+(?:and|then)\s+(?=(?:call|contact|send|file|place|return|collect|use|"
                                + "|".join(_ACTIONS.values()) + r")\b)", re.I)
_INDEPENDENT_CLAUSE = re.compile(r";\s+(?:(?:the|a|an)\s+)?[\w-]+(?:\s+[\w-]+){0,4}\s+"
                                 r"(?:must|shall|records?|checks?|signs?|retains?|verifies|approves|keeps)\b", re.I)
_FORMATTED_VALUE = re.compile(rf"^(?:(?P<currency>[$€£₹])\s*)?(?P<number>{_NUMBER})(?:\s*(?P<unit>{_UNIT_RE}))?$", re.I)


def relevant_neighbor(outline: list[PresenterSlideContext | None], index: int, offset: int, terms: str) -> PresenterSlideContext | None:
    position = index + offset
    if 0 <= position < len(outline):
        neighbor = outline[position]
        if neighbor and topic_terms(neighbor.topic) & topic_terms(terms):
            return neighbor
    return None


def _slide_purposes(structure: SlideUnderstanding, facts: list[PresenterFact], roles: list[str]) -> list[str]:
    topic = structure.topic or ""
    dispositions = dict.fromkeys(roles)
    facets = {facet for fact in facts for facet in fact.facets}
    text = " ".join(fact.text for fact in facts)
    hints = (
        ("scope", r"\b(?:applicability|scope|exclude[sd]?|does not cover)\b"),
        ("definition", r"\b(?:definitions?|glossary|terminology|means|refers to)\b"),
        ("warning", r"\b(?:warning|hazard|danger|unsafe|safety|caution|never|do not)\b"),
        ("responsibility", r"\b(?:roles?|responsibilit\w+|ownership|assigned to)\b"),
        ("comparison", r"\b(?:comparison|versus|whereas|trade-offs?)\b"),
        ("data", r"\b(?:KPI|performance indicators?|trend analysis)\b"),
        ("recap", r"\b(?:summary|recap|takeaways)\b"),
    )
    for role, pattern in hints:
        if re.search(pattern, f"{topic} {text}", re.I):
            dispositions[role] = None
    if "introduction" in facets:
        dispositions["orientation"] = None
    if structure.procedural_steps:
        dispositions["procedure"] = None
    if any(re.search(r"\b(?:if|unless|provided that)\b[^.;]+(?:[,;]|\bthen\b)", fact.text, re.I)
           for fact in facts) or any("condition" in table.column_roles and "action" in table.column_roles for table in structure.tables):
        dispositions["decision"] = None
    if "technical_limits" in facets or any("limit" in table.column_roles for table in structure.tables):
        dispositions["specification"] = None
    if structure.tables:
        dispositions["table"] = None
    substantive = {"decision", "specification", "warning", "responsibility", "comparison", "data", "reference", "procedure", "scope"}
    if len(substantive & dispositions.keys()) > 1:
        dispositions["mixed"] = None
    return list(dispositions or {"explanation": None})


def _legacy_purpose(purposes: list[str]) -> str:
    for key, label in (("recap", "recap"), ("procedure", "procedure"), ("definition", "definition"),
                       ("responsibility", "responsibility"), ("decision", "decision"), ("warning", "decision"),
                       ("data", "comparison"), ("comparison", "comparison"), ("table", "comparison"),
                       ("orientation", "orientation"), ("opening", "orientation")):
        if key in purposes:
            return label
    return "explanation"


def _claims(structure: SlideUnderstanding, facts: list[PresenterFact], repeats: dict[str, str],
            unclassified: dict[str, str]) -> list[PresenterClaim]:
    claims = []
    for fact in facts:
        if fact.role != "instruction":
            disposition = "metadata"
        elif fact.fact_id in repeats:
            disposition = "verified_repetition"
        elif (fact.req_ids or set(fact.facets) & _PROTECTED or fact.kind in {"table", "chart", "diagram"}
              or instruction_values(fact.text) or required_technical_terms(fact.text)):
            disposition = "protected_detail"
        elif _MANDATE.search(fact.text) or _IMPERATIVE.match(fact.text):
            disposition = "required_instruction"
        elif "introduction" in fact.facets or "definition" in fact.facets:
            disposition = "core_message"
        else:
            disposition = "supporting_explanation"
        parts = structure.prose_segments.get(fact.fact_id) or [fact.text]
        cursor = 0
        for index, part in enumerate(parts, 1):
            start = fact.text.find(part, cursor)
            if start < 0:
                raise ValueError("The teaching claim has no source span")
            cursor = start + len(part)
            action = _ACTION.search(part)
            imperative = _IMPERATIVE.match(part)
            role = _ROLE_ACTION.match(part)
            condition = _CONDITION.search(part)
            recipient = _RECIPIENT.search(part)
            timing = _TIMING.search(part)
            obligation = _MANDATE.search(part)
            claims.append(PresenterClaim(
                claim_id=f"{fact.fact_id}:claim-{index}", evidence_id=fact.fact_id, text=part, start=start, end=cursor,
                disposition=disposition, subject=fact.subject_label or (role["role"] if role else None),
                action=action["action"] if action else imperative["verb"] if imperative else None,
                object_text=imperative["object"].rstrip(".") if imperative and imperative["object"] else None,
                condition=condition[0] if condition else None, recipient=recipient[1] if recipient else None,
                timing=timing[0] if timing else None, obligation=obligation[0] if obligation else None,
                exception=condition[0] if condition and condition[0].casefold().startswith(("except", "unless")) else None,
                supporting_evidence_ids=[repeats[fact.fact_id]] if fact.fact_id in repeats else [],
                protected_terms=required_technical_terms(part),
                technical_expressions=[expression[0] for expression in _EXPRESSION.finditer(part)],
            ))
    for evidence_id, text in unclassified.items():
        claims.append(PresenterClaim(
            claim_id=f"{evidence_id}:claim-1", evidence_id=evidence_id, text=text, start=0, end=len(text),
            disposition="unresolved" if evidence_id in structure.unresolved_visual_ids else "visual_reference",
        ))
    return claims


def _conditional_relation(claim: PresenterClaim):
    match = _EXPLICIT_CONDITION.match(claim.text) or _POSTPOSED_CONDITION.match(claim.text)
    if not match:
        return None
    trigger = PresenterRelationMember(claim_id=claim.claim_id, role="condition", start=claim.start + match.start("trigger"),
                                      end=claim.start + match.end("trigger"))
    response = _INDEPENDENT_CLAUSE.split(match["response"], maxsplit=1)[0]
    offset = claim.start + match.start("response")
    members = [trigger]
    start = 0
    for boundary in _RESPONSE_BOUNDARY.finditer(response):
        members.append(PresenterRelationMember(claim_id=claim.claim_id, role="response", start=offset + start,
                                               end=offset + boundary.start()))
        start = boundary.end()
    end = offset + len(response)
    members.append(PresenterRelationMember(claim_id=claim.claim_id, role="response", start=offset + start, end=end))
    return PresenterTeachingRelation(kind="conditional_outcome", evidence_ids=[claim.evidence_id],
                                     explanation=claim.text[:max(end, trigger.end) - claim.start],
                                     members=members)


def _observation(value: str):
    match = _OBSERVATION.fullmatch(value)
    if not match or not (period := match["leading"] or match["trailing"]) or (match["leading"] and match["trailing"]):
        return None
    unit = (match["currency"] or match["percent"] or match["unit"] or "").casefold()
    unit = {"dollar": "$", "dollars": "$", "euro": "€", "euros": "€", "pounds": "£", "rupee": "₹", "rupees": "₹"}.get(unit, _unit(unit)) or unit
    if not unit:
        return None
    return match["subject"], unit, period, match["value"].strip(), _decimal(match["number"])


def _value_comparisons(claims: list[PresenterClaim], by_id: dict[str, PresenterFact], enabled: bool):
    if not enabled:
        return
    observed = defaultdict(list)
    for claim in claims:
        fact = by_id.get(claim.evidence_id)
        if fact and fact.kind in {"text", "notes"} and (data := _observation(claim.text)):
            observed[data[0].casefold(), data[1]].append((claim, data))
    for (_, unit), observations in observed.items():
        if len(observations) != 2:
            continue
        (first, (subject, _, period_a, value_a, a)), (second, (_, _, period_b, value_b, b)) = observations
        if period_a.casefold() == period_b.casefold():
            continue
        direction = "higher" if b > a else "lower" if b < a else "equal"
        yield PresenterTeachingRelation(
            kind="value_comparison", evidence_ids=list(dict.fromkeys([first.evidence_id, second.evidence_id])),
            subject=subject, unit=unit, direction=direction,
            observations=[PresenterObservation(period=period_a, value=value_a), PresenterObservation(period=period_b, value=value_b)],
            members=[PresenterRelationMember(claim_id=claim.claim_id, role="observation") for claim in (first, second)],
            explanation=f"Compare {subject} in {period_a} ({value_a}) and {period_b} ({value_b}). The value in {period_b} is {direction}.",
        )


def _table_member(claim: PresenterClaim, label: str, value: str, role: str) -> PresenterRelationMember | None:
    text = f"{label}: {value}"
    start = claim.text.find(text)
    if start == -1:
        return None
    return PresenterRelationMember(claim_id=claim.claim_id, role=role,
                                   start=claim.start + start, end=claim.start + start + len(text))


def _table_value_comparisons(facts: list[PresenterFact], claims_by_evidence):
    # An explicit slide comparison can be made within a row. Different metrics never share a comparison.
    comparable = [fact for fact in facts if fact.subject_label and len(fact.table_period_values) == 2]
    if len(comparable) != 1:
        return
    fact, = comparable
    (period_a, value_a), (period_b, value_b) = fact.table_period_values.items()
    a, b = _FORMATTED_VALUE.fullmatch(value_a), _FORMATTED_VALUE.fullmatch(value_b)
    if not a or not b:
        return
    unit = a["currency"] or _unit(a["unit"])
    if not unit or unit != (b["currency"] or _unit(b["unit"])):
        return
    claim, = claims_by_evidence[fact.fact_id]
    members = [_table_member(claim, period, value, "observation") for period, value in fact.table_period_values.items()]
    if any(member is None for member in members):
        return
    former, latter = _decimal(a["number"]), _decimal(b["number"])
    direction = "higher" if latter > former else "lower" if latter < former else "equal"
    yield PresenterTeachingRelation(
        kind="value_comparison", evidence_ids=[fact.fact_id], subject=fact.subject_label, unit=unit, direction=direction,
        observations=[PresenterObservation(period=period_a, value=value_a), PresenterObservation(period=period_b, value=value_b)],
        members=members,
        explanation=f"Compare {fact.subject_label} in {period_a} ({value_a}) and {period_b} ({value_b}). The value in {period_b} is {direction}.",
    )


def _table_conditions(structure: SlideUnderstanding, by_id: dict[str, PresenterFact], claims_by_evidence):
    for table in structure.tables:
        for row in table.rows:
            if row.evidence_id not in by_id or any(cell.covered for cell in row.cells):
                continue
            claim, = claims_by_evidence[row.evidence_id]
            roles = {}
            for cell in row.cells:
                if not cell.text or cell.column > len(table.headers) or cell.column in row.source_columns:
                    continue
                header = table.headers[cell.column - 1]
                role = table.column_roles[cell.column - 1]
                member_role = {"condition": "condition", "action": "response"}.get(role)
                if header.casefold() == "requirement":
                    member_role = "response"
                if member_role and (member := _table_member(claim, header, cell.text, member_role)):
                    roles.setdefault(member_role, []).append(member)
            if {"condition", "response"} <= roles.keys():
                yield PresenterTeachingRelation(kind="conditional_outcome", evidence_ids=[row.evidence_id], explanation=claim.text,
                                                members=[*roles["condition"], *roles["response"]])


def _table_plans(structure: SlideUnderstanding, by_id: dict[str, PresenterFact]):
    for table in structure.tables:
        signatures = defaultdict(list)
        for row in table.rows:
            key = row.evidence_id
            if key not in by_id:
                continue
            subject = row_subject(table, row)
            fields = tuple((table.headers[cell.column - 1], cell.text.strip()) for cell in row.cells
                           if cell.column != 1 and cell.column not in row.source_columns and cell.text.strip()
                           and cell.column <= len(table.headers))
            if subject and fields and not any(cell.covered for cell in row.cells) and table.header_status != "unresolved":
                signature = tuple((column.casefold(), value.casefold()) for column, value in fields)
                signatures[signature].append((key, subject, fields))
            else:
                signatures[(key,)].append((key, subject, fields))
        for rows in signatures.values():
            ids = [row[0] for row in rows]
            subjects = ", ".join(row[1] or "" for row in rows)
            fields = "; ".join(f"{header}: {value}" for header, value in rows[0][2])
            if len(rows) > 1:
                point = f"{subjects} share {fields}. Keep each other table control with its own subject."
                relation = "shared_requirement"
            else:
                point = f"{subjects} — {fields.rstrip('.')}." if subjects and fields else by_id[ids[0]].text
                relation = "table_comparison"
            yield PresenterTeachingPoint(teaching_point=point, evidence_ids=ids), PresenterTeachingRelation(
                kind=relation, evidence_ids=ids, explanation=point,
            )


def _chart_plans(facts: list[PresenterFact]):
    series = defaultdict(list)
    for fact in facts:
        if fact.chart_series_id:
            series[fact.chart_series_id].append(fact)
    for points in series.values():
        first, last = points[0], points[-1]
        ids = [point.fact_id for point in points]
        if len(points) == 1:
            statement = first.text
        elif _ordered_periods(points):
            comparisons = []
            for left, right in zip(points, points[1:]):
                a, b = Decimal(left.chart_raw_value), Decimal(right.chart_raw_value)
                movement = "rose" if b > a else "fell" if b < a else "held"
                comparisons.append(f"{left.chart_value} in {left.chart_period} to {right.chart_value} in {right.chart_period} ({movement})")
            statement = f"{first.subject_label}: " + "; ".join(comparisons) + "."
        else:
            statement = f"Compare {first.subject_label} by category, including {first.chart_period} ({first.chart_value}) and {last.chart_period} ({last.chart_value})."
        yield PresenterTeachingPoint(teaching_point=statement, evidence_ids=ids), PresenterTeachingRelation(
            kind="chart_comparison", evidence_ids=ids, explanation=statement, subject=first.subject_label,
            observations=[PresenterObservation(period=point.chart_period, value=point.chart_value) for point in points],
        )


def _ordered_periods(points: list[PresenterFact]) -> bool:
    periods = [_PERIOD.fullmatch(point.chart_period or "") for point in points]
    if any(period is None for period in periods) or len({period.lastindex for period in periods}) != 1:
        return False
    ranks = [int(period[1] or period[2]) if not period[3] else _MONTHS.index(period[3].casefold()) for period in periods]
    return all(left < right for left, right in zip(ranks, ranks[1:]))


def _teaching_role(fact: PresenterFact) -> str:
    for role in ("decision", "safety", "technical_limits", "definition", "responsibilities", "procedure", "introduction"):
        if role in fact.facets:
            return role
    return fact.kind


def build_presenter_writing_plan(
    structure: SlideUnderstanding, facts: list[PresenterFact], *, objective: str, style: PresenterStyle,
    target_duration_seconds: int | None, previous: PresenterSlideContext | None, following: PresenterSlideContext | None,
    metadata: list[PresenterFact] | None = None, unclassified: dict[str, str] | None = None,
    deck_roles: list[str] | None = None, previously_introduced: list[str] | None = None, section: str | None = None,
    connections: list[NativeConnection] | None = None,
) -> PresenterWritingPlan:
    by_id = {fact.fact_id: fact for fact in facts}
    purposes = _slide_purposes(structure, facts, deck_roles or [])
    repeats = {secondary: primary for relation in structure.relationships if relation.kind == "display_repeat"
               for primary, secondary in [relation.evidence_ids] if {primary, secondary} <= by_id.keys()}
    claims = _claims(structure, [*facts, *(metadata or [])], repeats, unclassified or {})
    claims_by_evidence = defaultdict(list)
    for claim in claims:
        claims_by_evidence[claim.evidence_id].append(claim)
    connection_by_id = {connection.evidence_id: connection for connection in connections or []}
    emphasis = list(dict.fromkeys(claim.evidence_id for claim in claims if claim.disposition in {"required_instruction", "protected_detail"}))
    groups, relationships, used = [], [], set()
    for group, relation in [*_table_plans(structure, by_id), *_chart_plans(facts)]:
        groups.append(group)
        relationships.append(relation)
        used.update(group.evidence_ids)
    for group in structure.groups:
        ids = [key for key in group.evidence_ids if key in by_id and key not in used and key not in repeats]
        if not ids:
            continue
        if group.kind == "steps":
            statement = " ".join(by_id[key].text for key in ids)
            relationships.append(PresenterTeachingRelation(kind="explicit_sequence", evidence_ids=ids, explanation=statement))
            groups.append(PresenterTeachingPoint(teaching_point=statement, evidence_ids=ids))
        else:
            for _, related in groupby(ids, key=lambda key: _teaching_role(by_id[key])):
                related_ids = list(related)
                statement = " ".join(by_id[key].text for key in related_ids)
                groups.append(PresenterTeachingPoint(teaching_point=statement, evidence_ids=related_ids))
        used.update(ids)
    for key, fact in by_id.items():
        if key not in used and key not in repeats:
            groups.append(PresenterTeachingPoint(teaching_point=fact.text, evidence_ids=[key]))
        if fact.kind == "diagram":
            connection = connection_by_id.get(key)
            statement = fact.text
            if connection and connection.condition:
                statement = f"{connection.source_label} · {connection.connection_label} → {connection.target_label}. {fact.text}"
                for point in groups:
                    if point.evidence_ids == [key]:
                        point.teaching_point = fact.text
            elif connection and connection.direction == "forward":
                cue = f"For the {connection.connection_label} outcome" if connection.connection_label else "Follow the source-directed sequence"
                statement = f"{cue}: {connection.source_label} → {connection.target_label}. Explain the outcome in ordinary language."
                for point in groups:
                    if point.evidence_ids == [key]:
                        point.teaching_point = statement
            relationships.append(PresenterTeachingRelation(
                kind="native_connection", evidence_ids=[key], explanation=statement,
            ))
        if fact.kind in {"text", "notes"}:
            relationships.extend(relation for claim in claims_by_evidence[key] if (relation := _conditional_relation(claim)))
    relationships.extend(_value_comparisons(claims, by_id, "comparison" in purposes))
    if "comparison" in purposes:
        relationships.extend(_table_value_comparisons(facts, claims_by_evidence))
    relationships.extend(_table_conditions(structure, by_id, claims_by_evidence))
    for duplicate, primary in repeats.items():
        group = next((item for item in groups if primary in item.evidence_ids), None)
        if group is None:
            groups.append(PresenterTeachingPoint(teaching_point=by_id[duplicate].text, evidence_ids=[duplicate]))
            continue
        if duplicate not in group.evidence_ids:
            group.evidence_ids.append(duplicate)
        relationships.append(PresenterTeachingRelation(kind="verified_repeat", evidence_ids=[primary, duplicate],
                                                      explanation=by_id[primary].text))
    for relation in relationships:
        if not relation.members:
            role = {"explicit_sequence": "step", "chart_comparison": "observation"}.get(relation.kind, "evidence")
            relation.members = [PresenterRelationMember(claim_id=claim.claim_id, role=role)
                                for key in relation.evidence_ids for claim in claims_by_evidence[key]]
    order = {key: index for index, key in enumerate(structure.reading_order)}
    groups.sort(key=lambda item: min(order.get(key, len(order)) for key in item.evidence_ids))
    if set(by_id) != {key for group in groups for key in group.evidence_ids}:
        raise ValueError("The local teaching plan omitted a required source fact")
    focus = next((group for group in groups if any(key in emphasis for key in group.evidence_ids)), groups[0] if groups else None)
    protected_clauses = sum(claim.disposition == "protected_detail" for claim in claims)
    connections = sum(relation.kind in {"conditional_outcome", "chart_comparison", "explicit_sequence"} for relation in relationships)
    words = 7 + 8 * len(groups) + 4 * protected_clauses + 5 * connections
    suggested = round(words * {"brief": .75, "presenter": 1, "detailed": 1.25}[style])
    if target_duration_seconds:
        suggested = min(suggested, round(target_duration_seconds * 130 / 60))
    return PresenterWritingPlan(
        objective=objective, key_message=focus.teaching_point if focus else structure.key_message,
        purpose=_legacy_purpose(purposes), slide_purposes=purposes, teaching_points=groups,
        claims=claims, relationships=relationships,
        mandatory_fact_ids=list(by_id), emphasis_fact_ids=emphasis,
        previous_context=previous, next_context=following, previously_introduced=previously_introduced or [],
        section_title=section, focus_evidence_ids=focus.evidence_ids if focus else [],
        review_state=structure.review_state, unresolved_evidence_ids=list(dict.fromkeys([
            *structure.unresolved_visual_ids, *structure.unresolved_relationship_ids,
        ])), suggested_words=suggested,
    )
