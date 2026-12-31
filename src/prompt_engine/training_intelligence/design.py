"""Explicit shadow entry point from verified training selection to instructional design."""
from collections import Counter
from dataclasses import dataclass, replace
import json
import re
from time import perf_counter

from src.first_stage.source_obligations import QUANTITY_RE
from src.prompt_engine.training_content import (
    _transform_mode_b, _understand_requirement, supported_wording,
)
from src.validation.traceability_gate import TraceabilityGateError, enforce_no_question_rule
from .binding import source_spans
from .design_contracts import (
    DesignBudget, DesignCorrection, DesignProposal, DesignResponses, DesignUnit,
    EvidenceDisposition, InstructionalDesignPackage, InstructionalPoint, LearningObjective,
)
from .handoff import build_handoff
from .reconciliation import INJECTION, actor, dependencies


_FIELDS = ("evidence_ids", "objective", "strategy", "lines", "join_previous", "introduce_early")
_FOUNDATION = re.compile(r"\b(?:means|is defined as|applies to|covers)\b", re.I)
_DUTY = re.compile(r"\b(?:must|shall|never|do not|before|after|until|only|record|verify)\b", re.I)
_EARLY_FOUNDATION = re.compile(r"[^.;!?]+ (?:means|is defined as|applies to|covers) [^.;!?]+[.]?", re.I)
_RECORD_ACTION = re.compile(r"^(?:[\w -]+ (?:must|shall) )?(?:record|log|document|sign|enter)\s", re.I)
_RECORD_RETENTION = re.compile(r"^(?:[\w -]+ (?:must|shall) )?(?:retain|archive|keep)\b[^.!?]*"
                               r"\b(?:records?|reports?|registers?|logs?|forms?)\b", re.I)
_LABELS = {
    "concept_explanation": "Concept and scope", "procedure": "Procedure",
    "rule_exception": "Rules and exceptions", "decision": "Operational decisions",
    "technical_control": "Technical controls", "form_walkthrough": "Records and forms",
    "responsibility": "Responsibilities", "safety": "Safety controls",
}


@dataclass(frozen=True)
class _Target:
    point: InstructionalPoint
    requirement: object
    understanding: object
    objectives: tuple[str, ...]
    strategies: tuple[str, ...]
    audience: tuple[str, ...]
    join_previous: str | None
    may_introduce_early: bool
    concise: tuple[str, ...]

    def fallback(self):
        return DesignProposal(requirement_id=self.point.requirement_id, evidence_ids=self.point.evidence_ids,
                              objective=self.objectives[0], strategy=self.strategies[0],
                              lines=self.concise, join_previous=False, introduce_early=False)

    def payload(self):
        return {
            "requirement_id": self.point.requirement_id, "evidence_ids": self.point.evidence_ids,
            "span_ids": self.point.span_ids, "source": self.point.original, "citation": self.point.citation.model_dump(),
            "limits": self.point.limits, "exceptions": self.point.exceptions,
            "protected_facts": self.point.protected_facts, "audience": self.audience,
            "objective_options": self.objectives, "strategy_options": self.strategies,
            "verified_concise_option": self.concise, "join_previous": self.join_previous,
            "can_introduce_early": self.may_introduce_early,
        }


def _safe_text(text):
    if INJECTION.search(text):
        return False
    try:
        enforce_no_question_rule(text)
    except TraceabilityGateError:
        return False
    return True


def _wording(target, lines):
    if not lines or any(not line.strip() or not _safe_text(line) for line in lines):
        return False
    candidate = " ".join(lines)
    exact = candidate == target.point.original
    if exact:
        return True
    # Keep complete wording for obligations with attached facts or qualifiers that
    # would otherwise require a second independent proof about their scope.
    if target.point.limits or target.point.exceptions or target.point.protected_facts:
        return False
    if QUANTITY_RE.findall(candidate) != QUANTITY_RE.findall(target.point.original):
        return False
    return supported_wording(target.requirement, target.understanding, lines, "mode_b_deterministic")


def _choices(u, point):
    text = point.original
    if point.exceptions or re.search(r"\b(?:unless|except|exempt)\b", text, re.I):
        return ("Distinguish", "Avoid") if re.search(r"\b(?:not|never)\b", text, re.I) else ("Distinguish", "Respond"), ("rule_exception", "decision")
    if re.search(r"\b(?:do not|never|must not|shall not|prohibited)\b", text, re.I):
        return ("Avoid", "Recognize"), ("safety", "procedure")
    if _RECORD_ACTION.search(text) or _RECORD_RETENTION.search(text):
        return ("Document", "Perform"), ("form_walkthrough", "procedure")
    if u.escalation_requirements or re.search(r"^(?:if|when) .+,", text, re.I):
        return ("Respond", "Recognize"), ("decision", "procedure")
    if _FOUNDATION.search(text) and not _DUTY.search(text):
        return ("Understand", "Know", "Recognize"), ("concept_explanation",)
    if point.limits or u.numerical_parameters:
        return ("Recognize", "Perform"), ("technical_control", "procedure")
    if u.documentation_requirements:
        return ("Document", "Recognize"), ("form_walkthrough", "procedure")
    if u.operational_action or _DUTY.search(text):
        return ("Perform", "Recognize"), ("procedure", "responsibility") if u.responsible_role else ("procedure",)
    return ("Recognize", "Understand"), ("concept_explanation",)


def _prepare(package, settings, selection, grounding):
    handoff = build_handoff(package, settings, selection, grounding=grounding)
    inventory = selection.inventory
    units = {u.id: u for u in inventory.units}
    indexed = {key: unit for key, unit in units.items() if unit.eligible}
    edges = dependencies(indexed)
    spans = source_spans(inventory, edges)
    approved_links = tuple(sorted(set(selection.understanding.relationships) & edges, key=str))
    conflicts = {key for edge in edges if edge.kind == "conflict" for key in (edge.source, edge.target)}
    reqs = {req.req_id: (module.module_id, req) for module in package.modules for req in module.requirements}
    selected = {row.requirement_id: row for row in handoff.units}
    unresolved = set(handoff.unresolved_ids) | conflicts
    for row in handoff.units:
        if not _safe_text(row.wording) or unresolved.intersection(row.evidence_ids):
            unresolved.update(row.evidence_ids)
            selected.pop(row.requirement_id, None)
    # Hold a selected requirement when its verified essential dependency is unresolved.
    while True:
        held = {units[e.source].parent for e in approved_links if e.kind in {"definition", "exception"}
                and e.target in unresolved and units[e.source].parent in selected}
        if not held:
            break
        for key in held:
            unresolved.update(selected.pop(key).evidence_ids)
    targets = {}
    previous = None
    links = {frozenset((units[e.source].parent, units[e.target].parent))
             for e in approved_links if e.kind in {"definition", "exception"}}
    for key, row in selected.items():
        mid, req = reqs[key]
        u = _understand_requirement(mid, req)
        facts = tuple(dict.fromkeys(fact for eid in row.evidence_ids for fact in units[eid].facts))
        point = InstructionalPoint(requirement_id=key, module_id=mid, evidence_ids=row.evidence_ids,
                                   span_ids=tuple(spans[e].id for e in row.evidence_ids), citation=row.source,
                                   original=row.wording, lines=(row.wording,), limits=row.limits,
                                   exceptions=row.exceptions, protected_facts=facts, visual_ids=row.visual_ids)
        objectives, strategies = _choices(u, point)
        audience = tuple(role for role in u.responsible_role
                         if any(actor(role, units[e]) for e in row.evidence_ids))
        target = _Target(point, req, u, objectives, strategies, audience,
                         previous if frozenset((previous, key)) in links else None,
                         bool(_EARLY_FOUNDATION.fullmatch(row.wording) and not _DUTY.search(row.wording)
                              and not u.operational_action and not row.limits and not row.exceptions),
                         (row.wording,))
        concise = tuple(_transform_mode_b(req, u)[0])
        if len(" ".join(concise)) < len(row.wording) and _wording(target, concise):
            target = replace(target, concise=concise)
        targets[key] = target
        previous = key
    return handoff, units, spans, approved_links, unresolved, targets


def _check(target, proposal):
    return {
        field: message for field, invalid, message in (
            ("evidence_ids", proposal.evidence_ids != target.point.evidence_ids, "invalid source binding"),
            ("objective", proposal.objective not in target.objectives, "unsupported objective for source"),
            ("strategy", proposal.strategy not in target.strategies, "unsupported teaching strategy"),
            ("lines", not _wording(target, proposal.lines), "unsupported wording or changed protected meaning"),
            ("join_previous", proposal.join_previous is None or
             (proposal.join_previous and not target.join_previous), "no verified grouping relationship"),
            ("introduce_early", proposal.introduce_early is None or
             (proposal.introduce_early and not target.may_introduce_early), "unsupported change to learning order"),
        ) if invalid
    }


def _propose(targets, provider, budget):
    corrections, requests = [], []
    input_left, output_left = budget.estimated_input, budget.max_output
    repairs = 0

    def call(payload, repair=False):
        nonlocal input_left, output_left, repairs
        estimate = len(json.dumps(payload, ensure_ascii=False).encode()) + 3000
        limit = budget.output_per_call
        if (len(requests) >= budget.requests or estimate > input_left or limit > output_left
                or (repair and repairs >= budget.repair_requests)):
            return None, "request budget exhausted"
        input_left -= estimate
        output_left -= limit
        repairs += int(repair)
        started = perf_counter()
        evidence = [item["requirement_id"] for item in payload["targets"]]
        record = dict(repair=repair, estimated_input=estimate, reserved_output=limit, ids=evidence)
        requests.append(record)
        try:
            value = DesignResponses.model_validate(provider(payload, limit))
        except Exception as exc:
            record["failure"] = type(exc).__name__
            return None, "provider response unavailable or malformed"
        finally:
            record["seconds"] = perf_counter() - started
        counts = Counter(row.requirement_id for row in value.items)
        record["complete"] = counts == Counter(evidence)
        if counts.keys() - set(evidence):
            return None, "response contained an unrelated requirement"
        return {row.requirement_id: row for row in value.items if counts[row.requirement_id] == 1}, None

    accepted = {}
    keys = list(targets)
    for offset in range(0, len(keys), budget.items_per_call):
        group = keys[offset:offset + budget.items_per_call]
        if provider is None:
            accepted.update({key: targets[key].fallback() for key in group})
            continue
        raw, failure = call({"targets": [targets[key].payload() for key in group], "repair": {}})
        drafts = {key: (raw or {}).get(key, DesignProposal(requirement_id=key)) for key in group}
        issues = {key: _check(targets[key], drafts[key]) for key in group}
        # Supplied source binding is recoverable locally. The other advisory fields get one scoped attempt.
        for key, findings in issues.items():
            if "evidence_ids" in findings:
                reason = findings.pop("evidence_ids")
                drafts[key] = drafts[key].model_copy(update={"evidence_ids": targets[key].point.evidence_ids})
                corrections.append(DesignCorrection(requirement_id=key, fields=("evidence_ids",),
                                                     findings=(reason,), mechanism="source_fallback",
                                                     revalidated="evidence_ids" not in _check(targets[key], drafts[key])))
        affected = [key for key in group if issues[key]]
        repaired, repair_failure = None, None
        if affected:
            repair = {key: {"allowed_fields": list(issues[key]), "findings": issues[key],
                            "previous": drafts[key].model_dump(mode="json")} for key in affected}
            repaired, repair_failure = call({"targets": [targets[key].payload() for key in affected],
                                             "repair": repair}, repair=True)
        for key in group:
            draft, target, pending = drafts[key], targets[key], issues[key]
            if pending:
                proposal = (repaired or {}).get(key)
                if proposal:
                    values = proposal.model_dump(exclude_unset=True, exclude={"requirement_id"})
                    if any(field not in pending and val != getattr(draft, field) for field, val in values.items()):
                        corrections.append(DesignCorrection(requirement_id=key, fields=tuple(values),
                                                             findings=("attempted change outside repair scope",),
                                                             mechanism="rejected_scope", revalidated=False))
                    else:
                        revised = draft.model_copy(update={f: v for f, v in values.items() if f in pending})
                        remaining = _check(target, revised)
                        fixed = tuple(field for field in pending if field not in remaining)
                        if fixed:
                            corrections.append(DesignCorrection(requirement_id=key, fields=fixed,
                                                                 findings=tuple(pending[f] for f in fixed),
                                                                 mechanism="targeted_ai", revalidated=True))
                        draft, pending = revised, remaining
                if repair_failure:
                    corrections.append(DesignCorrection(requirement_id=key, fields=tuple(pending),
                                                         findings=(repair_failure,), mechanism="repair_denied",
                                                         revalidated=False))
                if pending:
                    fallback = target.fallback()
                    draft = draft.model_copy(update={field: getattr(fallback, field) for field in pending})
                    corrections.append(DesignCorrection(requirement_id=key, fields=tuple(pending),
                                                         findings=tuple(pending.values()) + ((failure,) if failure else ()),
                                                         mechanism="source_fallback", revalidated=not _check(target, draft)))
            if _check(target, draft):
                raise ValueError(f"Instructional candidate cannot be verified: {key}")
            accepted[key] = draft
    return accepted, tuple(corrections), tuple(requests)


def design_instruction(package, settings, selection, *, grounding=None, provider=None, budget=DesignBudget()):
    """Compose a shadow package. Only an explicitly supplied provider may receive proposals."""
    handoff, inventory, spans, edges, unresolved, targets = _prepare(package, settings, selection, grounding)
    approved, corrections, requests = _propose(targets, provider, budget)
    groups, objectives, unit_by_evidence = [], [], {}
    for key, target in targets.items():
        item = approved[key]
        if not item.join_previous:
            groups.append([])
        groups[-1].append(key)
        pt = target.point
        objectives.append(LearningObjective(id=f"OBJ-{key}", verb=item.objective, focus=pt.original,
                                            audience=target.audience, evidence_ids=pt.evidence_ids))
    ids = {key: f"UNIT-{group[0]}" for group in groups for key in group}
    for key, target in targets.items():
        unit_by_evidence.update({e: ids[key] for e in target.point.evidence_ids})
    required_by = {uid: set() for uid in ids.values()}
    for edge in edges:
        left, right = unit_by_evidence.get(edge.source), unit_by_evidence.get(edge.target)
        if edge.kind == "definition" and left and right and left != right:
            required_by[left].add(right)
    units = []
    for group in groups:
        head = group[0]
        strategy = approved[head].strategy
        points = tuple(targets[key].point.model_copy(update={"lines": approved[key].lines}) for key in group)
        units.append(DesignUnit(id=ids[head], title=f"{_LABELS[strategy]} · {points[0].citation.section}",
                                strategy=strategy, objective_ids=tuple(f"OBJ-{key}" for key in group),
                                points=points, dependency_ids=tuple(sorted(required_by[ids[head]]))))
    # Explicit definition prerequisites govern delivery. An early suggestion can only
    # move a standalone source foundation, never an operational action.
    early = {ids[g[0]] for g in groups if len(g) == 1 and approved[g[0]].introduce_early}
    pending = [u.id for u in units if u.id in early] + [u.id for u in units if u.id not in early]
    order = []
    emitted, visiting = set(), set()

    def schedule(key):
        if key in emitted:
            return
        if key in visiting:
            raise ValueError("Instructional dependency cycle requires source review")
        visiting.add(key)
        for dep in sorted(required_by[key]):
            schedule(dep)
        visiting.remove(key)
        emitted.add(key)
        order.append(key)

    for key in pending:
        schedule(key)
    choices = {d.id: d for d in selection.decisions}
    coverage = []
    for key, source in inventory.items():
        if key in unit_by_evidence:
            state = "teaching"
        elif key in unresolved:
            state = "unresolved"
        elif key in handoff.ineligible_ids:
            state = "ineligible"
        elif key in handoff.supporting_ids:
            state = "reference"
        elif key in handoff.excluded_ids:
            state = "excluded"
        else:
            state = "unresolved"
        coverage.append(EvidenceDisposition(evidence_id=key, parent_id=source.parent, citation=source.citation,
                                            span_id=spans[key].id if key in spans else None, original=source.text,
                                            protected=source.mandatory, protected_facts=source.facts,
                                            limits=source.limits, exceptions=source.exceptions, disposition=state,
                                            findings=choices[key].findings if key in choices else (),
                                            unit_id=unit_by_evidence.get(key)))
    if {r.evidence_id for r in coverage if r.disposition == "teaching"} != set(unit_by_evidence):
        raise ValueError("Instructional evidence coverage mismatch")
    status = "review_required" if (not units or handoff.watermark or handoff.grounding != "PASS"
                                   or any(r.disposition == "unresolved" for r in coverage)
                                   or selection.inventory.inaccessible) else "verified"
    result = InstructionalDesignPackage(
        source_digest=handoff.source_digest, sop_id=package.document_metadata.sop_id,
        revision=package.document_metadata.version, approval_status=package.review_status.approval_status,
        watermark=handoff.watermark, grounding=handoff.grounding, objectives=tuple(objectives), units=tuple(units),
        learning_sequence=tuple(order), operational_relationships=edges, evidence_coverage=tuple(coverage),
        annexure_ids=handoff.annexure_ids, corrections=corrections, requests=requests, status=status,
    )
    _verify_delivery(result, targets, edges)
    return result


def _verify_delivery(result, targets, edges):
    """Recheck the final package against source-derived permissions, never the draft."""
    objective_map = {o.id: o for o in result.objectives}
    points = [point for unit in result.units for point in unit.points]
    if [p.requirement_id for p in points] != list(targets) or len(objective_map) != len(points):
        raise ValueError("Instructional delivery has missing, duplicate or reordered requirements")
    ids = {u.id for u in result.units}
    if len(ids) != len(result.units) or len(result.learning_sequence) != len(ids) or set(result.learning_sequence) != ids:
        raise ValueError("Invalid instructional unit sequence")
    positions = {key: position for position, key in enumerate(result.learning_sequence)}
    expected_coverage = {}
    for unit in result.units:
        if not unit.points or len(unit.points) != len(unit.objective_ids):
            raise ValueError("Instructional unit is incomplete")
        head = targets[unit.points[0].requirement_id]
        if unit.strategy not in head.strategies or not _safe_text(unit.title):
            raise ValueError("Unsupported instructional unit strategy")
        if any(dep not in ids or positions[dep] >= positions[unit.id] for dep in unit.dependency_ids):
            raise ValueError("Invalid instructional prerequisite order")
        for index, (point, objective_id) in enumerate(zip(unit.points, unit.objective_ids, strict=True)):
            target = targets[point.requirement_id]
            objective = objective_map.get(objective_id)
            if target.point != point.model_copy(update={"lines": target.point.lines}) or not _wording(target, point.lines):
                raise ValueError("Instructional point changed source identity or meaning")
            if (objective is None or objective.id != f"OBJ-{point.requirement_id}"
                    or objective.evidence_ids != point.evidence_ids or objective.focus != point.original
                    or objective.verb not in target.objectives or objective.audience != target.audience):
                raise ValueError("Instructional objective lacks verified source support")
            if index and target.join_previous != unit.points[index - 1].requirement_id:
                raise ValueError("Instructional grouping lacks a verified relationship")
            expected_coverage.update({e: unit.id for e in point.evidence_ids})
    expected_dependencies = {u.id: set() for u in result.units}
    for edge in edges:
        first, second = expected_coverage.get(edge.source), expected_coverage.get(edge.target)
        if edge.kind == "definition" and first and second and first != second:
            expected_dependencies[first].add(second)
    if any(set(unit.dependency_ids) != expected_dependencies[unit.id] for unit in result.units):
        raise ValueError("Instructional prerequisites differ from accepted source relationships")
    stable = [u.id for u in result.units
              if len(u.points) != 1 or not targets[u.points[0].requirement_id].may_introduce_early]
    if [key for key in result.learning_sequence if key in stable] != stable:
        raise ValueError("Operational units were reordered")
    covered = {r.evidence_id: r.unit_id for r in result.evidence_coverage if r.disposition == "teaching"}
    if covered != expected_coverage or result.operational_relationships != edges:
        raise ValueError("Instructional coverage or relationships differ from verified evidence")
