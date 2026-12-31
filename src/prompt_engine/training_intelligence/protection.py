"""Versioned shadow evidence retention and teaching provenance."""
import re
from typing import Literal

from src.prompt_engine.training_content import _understand_requirement
from .contracts import Frozen
from .correction import _DIRECTIVE, _UNCLEAR, operational_control, opposing_directive
from .evidence_index import protection_signals
from .reconciliation import INJECTION, dependencies


State = Literal["operational_instruction", "essential_explanation", "protected_candidate",
                "contested", "mandatory_consultation", "optional_reference",
                "administrative", "unresolved"]


class ProtectionRecord(Frozen):
    evidence_id: str
    parent_id: str
    citation: str
    wording: str
    legacy_reasons: tuple[str, ...]
    legacy_protection: Literal["confirmed", "contested", "unmarked"]
    state: State
    reason: str
    retain: bool
    mandatory_teaching: bool
    supporting_reference: bool
    may_exclude_from_teaching: bool
    requires_review: bool


class ProtectionProvenance(Frozen):
    version: Literal["1.0"] = "1.0"
    source_digest: str
    records: tuple[ProtectionRecord, ...]


_OPTIONAL = re.compile(r"^[\w -]+ may (?:consult|refer to|read) [\w -]+ for "
                       r"(?:examples|illustrations|further reading)[.]?$", re.I)
_ADMIN = re.compile(r"^(?:(?:document|former|archived|prior) )?(?:typesetting credits?|typesetter initials|"
                    r"archive catalogue entry|edition history|printing credits?)[.]?$", re.I)
_CONSULT = re.compile(r"\b(?:must|shall) (?:consult|refer to|read)\b|^(?:consult|refer to|read)\b", re.I)
_DEFINITION = re.compile(r"^[^.!?]+ (?:means|is defined as) .+[.]?$", re.I)
_TASK = re.compile(r"\b(?:must|shall) (?:report|perform|record|check|inspect|verify|document)\b", re.I)


def classify_source(unit, *, conflict=False, needed_definition=False):
    text = unit.text.strip()
    if not unit.eligible or conflict or INJECTION.search(text):
        return "unresolved", "Source conflict, ineligible evidence, or untrusted instruction."
    if _OPTIONAL.fullmatch(text) and not (unit.fields or unit.limits or unit.exceptions or unit.visuals):
        return "optional_reference", "Permissive lookup with explicit illustrative purpose."
    if _ADMIN.fullmatch(text) and not (unit.fields or unit.limits or unit.exceptions or unit.visuals):
        return "administrative", "Document administration wording without an operational predicate."
    if unit.original == unit.text:
        if operational_control(text):
            return "operational_instruction", "Explicit bound action and object with prohibition or restricted authorization."
        if not _UNCLEAR.search(text) and (_DIRECTIVE.fullmatch(text) or _TASK.search(text)):
            if _CONSULT.search(text):
                return "mandatory_consultation", "Explicit directive to consult a named source."
            return "operational_instruction", "Explicit action directive supported by the complete wording."
        if needed_definition and _DEFINITION.fullmatch(text):
            return "essential_explanation", "Definition linked to an independently identified operational instruction."
    if unit.protection == "contested":
        return "contested", "Retention heuristic applies and an operational duty remains unverified."
    if unit.mandatory:
        return "protected_candidate", "Retain legacy protection pending independent instructional evidence."
    return "unresolved", "The source lacks a conclusive role under the bounded rules."


def protection_provenance(package, inventory):
    """Derive independent source reasons without interpreting a model proposal."""
    if package.model_dump_json() != inventory.source_json:
        raise ValueError("Protection provenance requires the original validated source")
    requirements = {r.req_id: (m.module_id, r) for m in package.modules for r in m.requirements}
    units = {u.id: u for u in inventory.units if u.eligible}
    edges = dependencies(units)
    conflicts = {k for edge in edges if edge.kind == "conflict" for k in (edge.source, edge.target)}
    mandatory = {"operational_instruction", "mandatory_consultation", "essential_explanation"}
    conflicts.update(u.id for u in units.values() if opposing_directive(u, units.values()))
    initial = {u.id: classify_source(u, conflict=u.id in conflicts) for u in inventory.units}
    definitions = {e.target for e in edges if e.kind == "definition" and initial[e.source][0] in mandatory}
    priorities = {key: _understand_requirement(module, req).priority
                  for key, (module, req) in requirements.items()}
    rows = []
    for unit in inventory.units:
        state, reason = (classify_source(unit, conflict=unit.id in conflicts, needed_definition=True)
                         if unit.id in definitions else initial[unit.id])
        legacy = ("binding_annexure_purpose",) if unit.module == "annex" and unit.mandatory else ()
        if unit.parent in requirements:
            module, req = requirements[unit.parent]
            legacy = protection_signals(module, req, priorities[unit.parent], unit.signals, unit.fields, unit.facts)
        rows.append(ProtectionRecord(
            evidence_id=unit.id, parent_id=unit.parent, citation=unit.citation, wording=unit.text,
            legacy_protection=unit.protection, legacy_reasons=legacy, state=state, reason=reason,
            retain=True, mandatory_teaching=state in mandatory,
            supporting_reference=state == "optional_reference",
            may_exclude_from_teaching=state == "administrative" and not unit.mandatory,
            requires_review=state in {"unresolved", "protected_candidate", "contested"}
            or (unit.mandatory and state in {"administrative", "optional_reference"}),
        ))
    return ProtectionProvenance(source_digest=inventory.digest, records=tuple(rows))
