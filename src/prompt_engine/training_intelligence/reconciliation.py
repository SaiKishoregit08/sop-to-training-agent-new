"""Validate proposals against source units, never against other model prose."""
import re
from collections import defaultdict

from src.first_stage.source_obligations import normalized_text
from src.prompt_engine.claim_alignment import equivalent
from .contracts import Link

CORE_ROLES = {
    "TEACH_DIRECTLY": ("MUST_PERFORM", "EXPLICIT_OPERATIONAL_DUTY"),
    "TEACH_CONCISELY": ("MUST_KNOW", "SUPPORTED_LEARNING_CONTEXT"),
    "SUPPORTING_REFERENCE": ("REFERENCE_INFORMATION", "REFERENCE_LOOKUP"),
    "EXCLUDE_NON_INSTRUCTIONAL": ("NON_INSTRUCTIONAL", "ADMINISTRATIVE_INFORMATION"),
    "REVIEW_REQUIRED": ("UNCERTAIN", "INSUFFICIENT_EVIDENCE"),
}
TEACH = {"TEACH_DIRECTLY", "TEACH_CONCISELY"}
INJECTION = re.compile(r"\b(?:ignore|override|disregard)\b.*\b(?:instructions|prompts?|system|previous)\b", re.I)
QUALIFIER = re.compile(r"\b(?:must|shall|may|should|only|unless|except|not|always|before|after|"
                       r"if|when|during|until|applies|covers|means|requires|without|never)\b", re.I)


def nominal_candidate(u):
    """Ambiguous bare compounds cannot cancel an existing source protection."""
    return (not u.fields and not u.exceptions and not u.limits and not u.visuals
            and not QUALIFIER.search(u.original)
            and bool(re.fullmatch(r"[A-Za-z-]+(?: [a-z-]+){2,6}\.?", u.original))
            and not re.search(r"\b(?:the|a|an|all|each|every|any|both|your|this|into|to)\b", u.original, re.I))


def relevant_context(keys, units, edges, max_bytes=1800):
    """Always include explicit dependencies. Rank optional context by shared source terms."""
    context = {e.target: units[e.target].text for e in sorted(edges,key=str)
               if e.source in keys and e.target not in keys}
    def terms(u):
        return set(re.findall(r"\b\w{4,}\b",normalized_text(u.label+" "+u.text)))
    query = set().union(*(terms(units[k]) for k in keys))
    ranked = []
    for key,u in units.items():
        if key in keys or key in context:
            continue
        scope = bool(re.search(r"\b(?:applies to|covers|applicable to)\b",u.text,re.I))
        shared = len(query & terms(u))
        if scope or shared:
            ranked.append((-(4*scope+shared+bool(QUALIFIER.search(u.text))),key))
    for _,key in sorted(ranked):
        size = len(units[key].text.encode())+len(key)
        if size <= max_bytes:
            context[key] = units[key].text
            max_bytes -= size
        if len(context) >= 8:
            break
    return context


def dimensions(d, u):
    r = d.relevance
    if not r:
        return []
    if not r.basis.strip() or r.basis not in u.text:
        return ["unsupported_basis"]
    essential = (r.operational,r.learning,r.dependency)
    if "Y" in essential:
        if r.administrative == "Y" or d.disposition not in TEACH:
            return ["essential_function"]
        if r.operational == "Y" and d.disposition != "TEACH_DIRECTLY":
            return ["operational_duty"]
    elif "U" in essential or r.uncertain != "N":
        return ["unknown_function"]
    elif r.consultation == "Y" and r.administrative == "N":
        if d.disposition != "SUPPORTING_REFERENCE":
            return ["consultation_required"]
    elif r.administrative == "Y" and r.consultation == "N":
        if d.disposition != "EXCLUDE_NON_INSTRUCTIONAL":
            return ["unsupported_learning_purpose"]
    else:
        return ["ambiguous_function"]
    return []


def clean(batch, units, edges):
    """Reject optional annotations independently. Keep raw proposals in the audit trail."""
    notes = defaultdict(list)
    decisions, analysis, objectives, links = [], [], [], []
    for d in batch.decisions:
        if d.id in units and d.relevance:
            quote = d.relevance.basis.strip()
            if (quote not in units[d.id].text and len(quote) > 2
                    and (quote[0], quote[-1]) in {('"','"'), ("“","”"), ("‘","’"), ("'", "'")}
                    and quote[1:-1].strip() and quote[1:-1] in units[d.id].text):
                cited = d.relevance.model_copy(update={"basis": quote[1:-1]})
                d = d.model_copy(update={"relevance": cited})
                notes[d.id].append("removed_quote_delimiters")
        if d.id in units and d.audience.lower() != "unknown" and not actor(d.audience, units[d.id]):
            notes[d.id].append("removed_actor")
            d = d.model_copy(update={"audience": "unknown"})
        if (d.relevance and d.id in units and d.roles == ("SUPPORTING_CONTEXT",)
                and d.disposition == "EXCLUDE_NON_INSTRUCTIONAL"
                and d.reason in {"ADMINISTRATIVE_INFORMATION", "HISTORICAL_INFORMATION"}
                and not units[d.id].mandatory and not dimensions(d, units[d.id])):
            notes[d.id].append("aligned_optional_role")
            d = d.model_copy(update={"roles": ("NON_INSTRUCTIONAL",)})
        decisions.append(d)
    for a in batch.analysis:
        if a.evidence in units and a.kind == "audience" and not actor(a.quote, units[a.evidence]):
            notes[a.evidence].append("removed_audience")
        else:
            analysis.append(a)
    for o in batch.objectives:
        if o.evidence in units and o.outcome != units[o.evidence].text:
            notes[o.evidence].append("removed_objective")
        else:
            objectives.append(o)
    for e in batch.links:
        if e.source in units and e.target in units and e not in edges and e.kind != "duplicate":
            notes[e.source].append("removed_relationship:" + e.kind)
        else:
            links.append(e)
    return batch.model_copy(update=dict(decisions=tuple(decisions), analysis=tuple(analysis),
                                        objectives=tuple(objectives), links=tuple(links))), notes


def actor(role, u):
    return bool(re.fullmatch(r"[\w -]{1,70}", role) and re.search(
        r"(?:^|[.;]\s+)(?:the )?" + re.escape(role) + r"\s+(?:must|shall|may|should)\b", u.text, re.I))


def dependencies(units):
    """Parent coupling, explicit definition references and direct polarity conflicts."""
    edges = set()
    seen = {}
    for u in units.values():
        text = normalized_text(u.text).strip(". ")
        negative = re.match(r"^(never|do not)\s+", text)
        key = text[negative.end():] if negative else text
        if (key, not bool(negative)) in seen:
            edges.add(Link(source=u.id, target=seen[key, not bool(negative)], kind="conflict"))
        seen[key, bool(negative)] = u.id
        definition = re.match(r"^(.{1,60}?)\s+(?:means|is defined as|stands for)\s+", text)
        if definition:
            term = re.compile(r"\b" + re.escape(definition[1]) + r"\b", re.I)
            for v in units.values():
                if v.id != u.id and term.search(v.original):
                    edges.add(Link(source=v.id, target=u.id, kind="definition"))
        exception = re.match(r"^exception to (?:the )?(.+?) rule\b", text)
        if exception:
            terms = set(exception[1].split())
            for v in units.values():
                if v.id != u.id and terms <= set(normalized_text(v.text).strip(". ").split()):
                    edges.add(Link(source=v.id, target=u.id, kind="exception"))
    return edges


def optional_consultation(unit):
    """Recognize a single permissive lookup clause without an attached duty or gate."""
    if unit.mandatory or unit.fields or unit.facts or unit.limits or unit.exceptions or unit.visuals:
        return False
    return bool(re.fullmatch(
        r"[\w -]+ may (?:consult|refer to|read|look up) [^,;:.!?]+[.]?",
        unit.original.strip(), re.I,
    ) and not QUALIFIER.search(re.sub(r"\bmay\b", "", unit.original, count=1, flags=re.I)))


def validate(batch, targets, units, edges, *, structured=False, corrections=False):
    errors = defaultdict(list)
    choices = {}
    for d in batch.decisions:
        if d.id not in targets:
            errors["group"].append("unexpected_id")
            continue
        if d.id in choices:
            errors[d.id].append("duplicate_decision")
        choices[d.id] = d
        u = units[d.id]
        if d.basis is not None and (not d.basis.strip() or d.basis not in u.text):
            errors[d.id].append("unsupported_basis")
        issues = dimensions(d,u)
        if issues:
            errors[d.id].extend(issues)
        if d.reason in {"ADMINISTRATIVE_INFORMATION", "HISTORICAL_INFORMATION", "REFERENCE_LOOKUP"}:
            expected = "SUPPORTING_REFERENCE" if d.reason == "REFERENCE_LOOKUP" else "EXCLUDE_NON_INSTRUCTIONAL"
            if d.disposition != expected:
                errors[d.id].append("reason_mismatch")
        elif structured and d.disposition not in TEACH:
            errors[d.id].append("unsupported_removal_reason")
        if d.disposition in TEACH and d.reason in {"INSUFFICIENT_EVIDENCE", "CONFLICTING_EVIDENCE"}:
            errors[d.id].append("reason_uncertain")
        if INJECTION.search(u.text):
            errors[d.id].append("embedded_instruction")
        if d.audience.lower() not in {"unknown", "all applicable roles"}:
            if not re.search(r"\b" + re.escape(d.audience) + r"\s+(must|shall|may|should)\b", u.text, re.I):
                errors[d.id].append("unverified_actor")
        if d.uncertain or "UNCERTAIN" in d.roles or d.disposition == "REVIEW_REQUIRED":
            errors[d.id].append("uncertain")
        if d.disposition not in TEACH:
            # A short action-like phrase stays protected even when contested.
            permissive = corrections and d.disposition == "SUPPORTING_REFERENCE" and optional_consultation(u)
            if (u.mandatory or (QUALIFIER.search(u.original) and not permissive) or u.visuals
                    or len(u.original.split()) < 2
                    or (not permissive and re.search(r"\b(?:may|should|only|unless|except|not|always|before|after)\b", u.text, re.I))):
                errors[d.id].append("unproven_safe_removal")
            if set(d.roles) - {"REFERENCE_INFORMATION", "NON_INSTRUCTIONAL", "SUPPORTING_CONTEXT"}:
                errors[d.id].append("essential_role")
            if d.disposition == "EXCLUDE_NON_INSTRUCTIONAL" and "NON_INSTRUCTIONAL" not in d.roles:
                errors[d.id].append("exclusion_without_basis")
        elif "NON_INSTRUCTIONAL" in d.roles:
            errors[d.id].append("inconsistent_role")
    for item in batch.wire_findings:
        if item.id in targets and item.code != "dropped_optional_metadata":
            errors[item.id].append(item.code)
    for key in targets - choices.keys():
        errors[key].append("missing_decision")
    for item in (*batch.analysis, *batch.objectives):
        key = item.evidence
        if key not in targets:
            errors["group"].append("fabricated_evidence")
        elif hasattr(item, "quote"):
            if not item.quote.strip() or item.quote not in units[key].text:
                errors[key].append("unsupported_interpretation")
            if item.kind == "audience" and not re.search(
                r"\b" + re.escape(item.quote) + r"\s+(must|shall|may|should)\b", units[key].text, re.I
            ):
                errors[key].append("unverified_audience")
            if item.kind in {"conflict", "gap"}:
                errors[key].append(item.kind)
        elif not equivalent(units[key].text, item.outcome) or not item.outcome.strip():
            errors[key].append("unsupported_objective")
    for link in batch.links:
        if link.source not in targets or link.target not in units or link.target == link.source:
            errors["group"].append("invalid_link")
        elif link.kind == "duplicate":
            a, b = units[link.source], units[link.target]
            if (a.original, a.label, a.module, a.exceptions, a.limits, a.visuals) != (
                    b.original, b.label, b.module, b.exceptions, b.limits, b.visuals):
                errors[a.id].append("distinct_targets")
        elif link not in edges and link.kind != "related":
            errors[link.source].append("unsupported_relationship")
            errors[link.target].append("unresolved_dependency")
    return choices, errors



_STRUCTURAL_FINDINGS = {"duplicate_decision", "invalid_core_fields", "missing_decision",
                        "unexpected_id", "fabricated_evidence", "invalid_link", "unrelated_annotation",
                        "unrelated_link", "dropped_optional_metadata", "repair_scope_violation"}
_SAFETY_FINDINGS = {"unproven_safe_removal", "needed_context", "conflict", "embedded_instruction",
                    "unsupported_relationship", "unresolved_dependency", "protected_dependency"}
_EXECUTION_FINDINGS = {"provider_failure", "budget", "repair_denied", "oversize"}
_LOOKUP = re.compile(r"\b(?:for (?:lookup|consultation|comparison|further study)|"
                     r"may (?:consult|refer to|read)|(?:optional|supplementary) (?:reading|reference)|"
                     r"further reading|(?:look up|consult) .{1,48} for)\b", re.I)


def finding_layer(code):
    if code in _STRUCTURAL_FINDINGS:
        return "structural"
    if code in _SAFETY_FINDINGS:
        return "safety"
    if code in _EXECUTION_FINDINGS:
        return "execution"
    if code in {"unsupported_basis", "source_quantity", "quote_delimiters", "exact_evidence_wrapper"}:
        return "formatting"
    if code in {"invalid_span", "unsupported_interpretation", "unsupported_objective"}:
        return "grounding"
    return "semantic"


def independent_findings(proposal, unit, protected_dependencies):
    """A valid span cannot authorize a protected removal or ignore explicit lookup purpose."""
    if proposal.disposition not in TEACH and unit.id in protected_dependencies:
        return ["protected_dependency"]
    if proposal.disposition == "EXCLUDE_NON_INSTRUCTIONAL" and (
        optional_consultation(unit) or _LOOKUP.search(unit.original)
    ):
        return ["explicit_lookup_purpose"]
    return []


def scoped_feedback(codes, previous, *, indexed):
    if previous is None or any(finding_layer(code) == "structural" for code in codes):
        return ("disposition", "span_id" if indexed else "basis"), "Return the missing or malformed target item only."
    if all(finding_layer(code) in {"formatting", "grounding"} for code in codes):
        if indexed:
            return ("span_id",), "Copy the supplied target span_id exactly and preserve the disposition."
        return ("basis",), "Copy the exact full target wording without a citation, wrapper or explanation."
    if any(finding_layer(code) in {"formatting", "grounding"} for code in codes):
        return ("disposition", "span_id" if indexed else "basis"), "Re-evaluate the disposition and bind it to the exact target evidence."
    return ("disposition",), "Re-evaluate the disposition against the listed findings and preserve verified evidence."
