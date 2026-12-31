"""Scoped correction using immutable inventory evidence."""
import re

from src.first_stage.source_obligations import QUANTITY_RE, normalized_text
from .contracts import Proposal
from .reconciliation import CORE_ROLES, INJECTION, TEACH


_ACTION = (
    r"(?:consult|check|inspect|sign|record|log|document|verify|stop|notify|"
    r"secure|isolate|close|open|hold|monitor|compare|confirm|read|wear|lock)"
)
_DIRECTIVE = re.compile(
    r"^(?:(?:if|when|before|after|while|unless) [^,;.!?]+,\s*)?"
    r"(?:(?:the )?[a-z][a-z -]{0,48} (?:must|shall)(?: not)? |(?:do not|never) )?"
    + _ACTION + r" (?:the |a |an |each |all )[\w][\w\s°%/(),-]*[.]?$",
    re.I,
)
_UNCLEAR = re.compile(
    r"\b(?:may|should|might|optional|draft|example|illustrative|pending|"
    r"possibly|typically|if applicable|as appropriate|or equivalent)\b", re.I,
)
_DUTY_FINDINGS = {"unproven_safe_removal", "protected_dependency", "explicit_lookup_purpose",
                  "unsupported_removal_reason", "uncertain", "essential_role", "operational_duty"}

_CONTROL_ACTION = _ACTION[:-1] + r"|lower|raise|lift|move|extend|retract|enter|remove|release)"
_ACTOR = r"(?:the )?[a-z]+(?: [a-z]+){0,4}"
_OBJECT = r"(?:the|a|an|each|all) [\w][\w °%/()-]*?"
_CONDITION = r"(?:unless|until|if|while|when|before|after|except when|except if|provided that)"
_CONTROL = re.compile(
    rf"^(?:(?P<lead>{_CONDITION} [^,]+),\s*)?"
    rf"(?:(?:(?P<actor>{_ACTOR}) (?:must|shall) not|do not|never)"
    rf"|(?P<authorized_actor>{_ACTOR}) may) "
    rf"(?P<action>{_CONTROL_ACTION}) (?P<object>{_OBJECT})"
    rf"(?: (?P<tail>(?:only )?{_CONDITION} .+))?\.?$", re.I,
)
_PREDICATE = re.compile(r"\b(?:is|are|has|have|confirms?|signals?|clears?|reaches?|leaves?|reports?)\s+\S|"
                        r"\b(?:is|are|has|have)\b", re.I)
_AMBIGUOUS_SCOPE = re.compile(r"\b(?:and|or|as needed|if applicable|normally|typically|"
                              r"unless approved|until approved|when approved)\b", re.I)
_CONTROL_MARKER = re.compile(r"\b(?:do not|never|(?:must|shall) not|may .+ only)\b", re.I)


def operational_control(text):
    """Parse an explicit actor/action/object restriction with at most one condition."""
    match = _CONTROL.fullmatch(text.strip())
    if not match or _AMBIGUOUS_SCOPE.search(text) or INJECTION.search(text):
        return None
    parts = match.groupdict()
    if re.search(rf"\b{_CONDITION}\b", parts["object"], re.I):
        return None
    condition = parts["lead"] or parts["tail"]
    authorized = parts["authorized_actor"]
    if parts["lead"] and parts["tail"]:
        return None
    if authorized and (not condition or not condition.lower().startswith("only ")):
        return None
    if condition and (not _PREDICATE.search(condition) or
                      len(re.findall(r"\b(?:unless|until|if|while|when|before|after|provided that)\b",
                                     condition, re.I)) != 1):
        return None
    return dict(actor=authorized or parts["actor"], action=parts["action"], object=parts["object"],
                condition=condition, kind="authorization" if authorized else "prohibition")


def opposing_directive(unit, candidates):
    """Hold a control if another intact clause directly requires its prohibited action."""
    control = operational_control(unit.text)
    if not control or control["kind"] != "prohibition":
        return False
    predicate = re.escape(f'{control["action"]} {control["object"]}'.strip())
    actor = re.escape(control["actor"]) if control["actor"] else _ACTOR
    positive = re.compile(rf"^(?:{actor} (?:must|shall) )?{predicate}[.]?$", re.I)
    return any(other.id != unit.id and positive.fullmatch(other.text.strip()) for other in candidates)


def recover_duty(proposal, unit, span, findings, *, conflicted, conditional_controls=False):
    """Restore a complete, clearly directive source clause from a verified binding."""
    if (not findings or set(findings) - _DUTY_FINDINGS or conflicted
            or not unit.eligible or unit.module == "annex" or proposal is None
            or proposal.disposition in TEACH or proposal.span_id != span.id
            or proposal.basis != span.text or span.text != span.parent_text
            or INJECTION.search(span.text)):
        return None
    control = operational_control(span.text) if conditional_controls else None
    if conditional_controls and not control and _CONTROL_MARKER.search(span.text):
        return None
    if not control and (_UNCLEAR.search(span.text) or not _DIRECTIVE.fullmatch(span.text.strip())):
        return None
    if control and _UNCLEAR.search(span.text if control["kind"] == "prohibition"
                                 else re.sub(r"\bmay\b", "", span.text, count=1, flags=re.I)):
        return None
    role, reason = CORE_ROLES["TEACH_DIRECTLY"]
    if control and control["kind"] == "prohibition":
        role = "MUST_AVOID"
    elif control and control["kind"] == "authorization":
        role = "DECISION"
    return Proposal(id=unit.id, roles=(role,), disposition="TEACH_DIRECTLY",
                    audience="unknown", reason=reason, uncertain=False,
                    basis=span.text, span_id=span.id)


def source_basis(proposal, unit, grounding):
    """Restore one technical expression only when the surrounding clause agrees exactly."""
    if proposal.basis is None or proposal.basis in unit.text:
        return proposal, None
    basis = proposal.basis.strip()
    if len(basis) >= 3 and (basis[0], basis[-1]) in {('"', '"'), ("'", "'")}:
        basis = basis[1:-1].strip()
    if basis and basis in unit.text:
        return proposal.model_copy(update={"basis": basis}), "quote_delimiters"
    if (proposal.disposition not in TEACH or not unit.limits or unit.protection != "confirmed"
            or not claim_verified(unit, grounding)):
        return proposal, None
    source_matches = list(QUANTITY_RE.finditer(unit.text))
    proposal_matches = list(QUANTITY_RE.finditer(basis))
    if len(source_matches) != 1 or len(proposal_matches) != 1:
        return proposal, None
    source, proposed = source_matches[0], proposal_matches[0]
    if len(unit.limits) != 1 or unit.limits[0] not in source.group():
        return proposal, None
    # Keep in-expression comparators as well as words outside the match.
    prefix = re.compile(r"^\D*")
    if prefix.match(source.group())[0] != prefix.match(proposed.group())[0]:
        return proposal, None
    if (basis[:proposed.start()], basis[proposed.end():]) == (
        unit.text[:source.start()], unit.text[source.end():]
    ):
        return proposal.model_copy(update={"basis": unit.text}), "source_quantity"
    return proposal, None


def claim_verified(unit, grounding):
    """A cited verified parent claim must include the complete original wording."""
    if grounding is None or not grounding.passed or grounding.status != "PASS":
        return False
    for claim in grounding.claim_evidence:
        if claim.requirement_id != unit.parent or claim.status != "verified":
            continue
        section = claim.source.section
        page = claim.source.page
        end = claim.source.page_end
        page_range = f"{page}-{end}" if end and end != page else str(page)
        if unit.citation != f"{section} | p. {page_range}":
            continue
        if normalized_text(claim.action_or_condition) != normalized_text(unit.original):
            continue
        if any(normalized_text(unit.original) in normalized_text(span) for span in claim.source_spans):
            return True
    return False


def fallback(unit, grounding):
    if (unit.protection != "confirmed" or unit.module == "annex" or INJECTION.search(unit.original)
            or not claim_verified(unit, grounding)):
        return None
    return Proposal(id=unit.id, roles=("MUST_KNOW",), disposition="TEACH_DIRECTLY",
                    audience="unknown", reason="EXPLICIT_OPERATIONAL_DUTY", uncertain=False, basis=unit.text)
