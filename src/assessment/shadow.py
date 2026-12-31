"""Opt-in assessment planning and certified question selection for shadow runs."""
from collections import Counter
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json
import re
from typing import Literal

from src.core.schemas import SourceCitation
from src.prompt_engine.training_intelligence.contracts import Frozen
from src.prompt_engine.training_intelligence.correction import opposing_directive
from src.prompt_engine.training_intelligence.evidence_index import build
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.presentation_wire import BoundRequest, PROTOCOL
from src.prompt_engine.training_intelligence.protection import classify_source
from src.prompt_engine.training_intelligence.reconciliation import INJECTION, dependencies

from .classifier import normalize_text
from .engine import assemble, demo, normalize, validate
from .planner import plan_assessment
from .semantic_validator import full_requirement_evidence_text
from .service import project_review_artifacts


Scope = Literal["sop_knowledge", "training_selection", "instructional_design"]
STATUS = "DRAFT_REVIEW_ONLY"
CONDITION = re.compile(r"^((?:If|When|While) [^,;.?!]+), ([^;.?!]+)\.$", re.I)
RESPONSE = re.compile(
    r"^((?:stop|hold|pause|close|secure|check|inspect|verify) [^,]+?) and "
    r"((?:notify|report|record|document|inform|label) [^,]+)$", re.I,
)
UNSAFE_SPLIT = re.compile(r"\b(?:only|unless|except|until|without|not|never|or|either)\b", re.I)
NUMERAL = re.compile(r"(?<![\w.,])\d+(?:\.\d+)?(?![\d.,])")


class AssessmentReviewRequired(ValueError):
    def __init__(self, reason, evidence=()):
        super().__init__(reason)
        self.evidence = tuple(sorted(evidence))


class Evidence(Frozen):
    requirement_id: str
    topic: str
    module: str
    wording: str
    citation: SourceCitation
    limits: tuple[str, ...]
    exceptions: tuple[str, ...]
    facts: tuple[tuple[str, str, str], ...]
    fields: tuple[tuple[str, str, str], ...]
    evidence_ids: tuple[str, ...]
    objective_ids: tuple[str, ...]
    disposition: Scope


class Question(Frozen):
    prompt: str
    kind: Literal["short_answer", "single_choice", "scenario"]
    cognitive_level: Literal["Remember", "Understand", "Apply"]
    difficulty: Literal["easy", "moderate"]
    options: tuple[str, ...] = ()
    answer: str
    rationale: str
    distractor_basis: tuple[str, ...] = ()


def fingerprint(value):
    serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return sha256(serialized.encode("utf-8")).hexdigest()


def _source_evidence(package, settings, scope, grounding, selection, design):
    inventory = build(package, settings, grounding)
    units = {u.id: u for u in inventory.units if u.module != "annex"}
    edges = dependencies(units)
    blocked = {key for link in edges if link.kind == "conflict" for key in (link.source, link.target)}
    blocked.update(u.id for u in units.values()
                   if INJECTION.search(u.original) or opposing_directive(u, units.values()))
    if blocked or inventory.inaccessible or (grounding is not None and inventory.grounding != "PASS"):
        raise AssessmentReviewRequired("assessment_source_review", blocked)
    taught = None
    objectives = ()
    if scope != "sop_knowledge":
        if selection is None:
            raise AssessmentReviewRequired("verified_selection_required")
        handoff = build_handoff(package, settings, selection, grounding=grounding)
        if not handoff.units or handoff.unresolved_ids:
            raise AssessmentReviewRequired("unresolved_training_scope", handoff.unresolved_ids)
        taught = {row.requirement_id for row in handoff.units}
    if scope == "instructional_design":
        from src.prompt_engine.training_intelligence.design import _prepare, _verify_delivery

        if (design is None or design.status != "verified" or design.source_digest != inventory.digest
                or design.approval_status != package.review_status.approval_status
                or (design.sop_id, design.revision) != (
                    package.document_metadata.sop_id, package.document_metadata.version)):
            raise AssessmentReviewRequired("incompatible_instructional_design")
        _, _, _, links, unresolved, targets = _prepare(package, settings, selection, grounding)
        if unresolved:
            raise AssessmentReviewRequired("unresolved_instructional_design", unresolved)
        _verify_delivery(design, targets, links)
        objectives = design.objectives
        taught &= {point.requirement_id for unit in design.units for point in unit.points}

    by_parent = {}
    for unit in units.values():
        by_parent.setdefault(unit.parent, []).append(unit)
    evidence, excluded = {}, {}
    for module in package.modules:
        for req in module.requirements:
            rid = req.req_id
            if taught is not None and rid not in taught:
                excluded[rid] = "outside_verified_training_scope"
                continue
            parts = by_parent.get(rid, [])
            states = {classify_source(unit)[0] for unit in parts}
            if states and states <= {"administrative", "optional_reference"}:
                excluded[rid] = "administrative_or_optional_reference"
                continue
            ids = tuple(unit.id for unit in parts)
            evidence[rid] = Evidence(
                requirement_id=rid, topic=req.group_label, module=module.module_id, wording=req.statement.strip(),
                citation=req.source, limits=tuple(req.verbatim_limits), exceptions=tuple(req.exceptions),
                facts=tuple(dict.fromkeys(fact for unit in parts for fact in unit.facts)),
                fields=tuple(dict.fromkeys(field for unit in parts for field in unit.fields)),
                evidence_ids=ids, objective_ids=tuple(obj.id for obj in objectives if set(obj.evidence_ids) & set(ids)),
                disposition=scope,
            )
    if not evidence:
        raise AssessmentReviewRequired("no_assessable_evidence")
    return inventory, evidence, excluded, objectives, edges


def _complete_rule(evidence):
    return "\n".join((evidence.wording, *dict.fromkeys(
        value for value in (*evidence.limits, *evidence.exceptions) if value not in evidence.wording)))


def _rotate(options, question_id):
    offset = int(fingerprint(question_id), 16) % len(options)
    return options[offset:] + options[:offset]


def _variants(item, fallback, evidence):
    rule = _complete_rule(evidence)
    full_rule, _ = full_requirement_evidence_text(item["evidence"])
    result = {"recall": Question(
        prompt=f"State the complete requirement for {evidence.topic} in {evidence.citation.section} "
               f"(page {evidence.citation.page}, item {item['question_id']}).",
        kind="short_answer", cognitive_level="Remember", difficulty="easy", answer=full_rule, rationale=rule,
    )}
    if fallback["correct_answers"] == [rule] and "_____" not in fallback["question"]:
        result["recall"] = result["recall"].model_copy(update={"prompt": fallback["question"]})

    conditional = CONDITION.fullmatch(evidence.wording)
    if (conditional and rule == evidence.wording and not evidence.exceptions
            and not UNSAFE_SPLIT.search(conditional[2])):
        trigger, action = conditional.groups()
        response = RESPONSE.fullmatch(action)
        if response and normalize_text(response[1]) != normalize_text(response[2]):
            result["response"] = Question(
                prompt=f"{trigger}, which complete response does the SOP require?",
                kind="scenario", cognitive_level="Apply", difficulty="moderate",
                options=_rotate((action, *response.groups()), item["question_id"]),
                answer=action, rationale=rule,
                distractor_basis=("The first action alone omits the second required action.",
                                  "The second action alone omits the first required action."),
            )

    # Test the exact documented expression. Alternatives make no claims about other conditions.
    for limit in evidence.limits:
        comparator = re.sub(r"\bat or (?:below|above)\b", "", limit, flags=re.I)
        if (rule != evidence.wording or evidence.wording.count(limit) != 1 or evidence.exceptions
                or re.search(r"\b(?:to|through|between|and|or|except|unless)\b", comparator, re.I)):
            continue
        numbers = list(NUMERAL.finditer(limit))
        if len(numbers) != 1:
            continue
        number = numbers[0]
        value = Decimal(number[0])
        step = Decimal(1).scaleb(value.as_tuple().exponent)
        replacements = [limit[:number.start()] + format(value + step * delta, "f") + limit[number.end():]
                        for delta in (-1, 1, 2) if value + step * delta >= 0]
        if len(replacements) < 2 or len({normalize_text(x) for x in (limit, *replacements)}) != len(replacements) + 1:
            continue
        result["exact_limit"] = Question(
            prompt="Which expression exactly completes the documented requirement? "
                   + evidence.wording.replace(limit, "_____"),
            kind="single_choice", cognitive_level="Understand", difficulty="easy",
            options=_rotate((limit, *replacements), item["question_id"]),
            answer=limit, rationale=rule,
            distractor_basis=tuple("Changes the documented numerical threshold." for _ in replacements),
        )
        break
    result["explain"] = result["recall"].model_copy(update={
        "prompt": f"What does the SOP specify for {evidence.topic} under {evidence.citation.section} "
                  f"(page {evidence.citation.page}, item {item['question_id']})? Include any conditions and exceptions.",
    })
    return result


def prepare(package, settings, *, count=None, scope="sop_knowledge", grounding=None, selection=None, design=None):
    """Reuse assessment policy and freeze source-bound question candidates."""
    meta, classification, review, rows = normalize(package.model_dump(mode="json"))
    if scope not in ("sop_knowledge", "training_selection", "instructional_design"):
        raise ValueError("Unknown assessment scope")
    inventory, evidence, excluded, objectives, edges = _source_evidence(
        package, settings, scope, grounding, selection, design)
    # Deduplicate identical assessment intent even when the same rule has multiple citations.
    distinct = {}
    for row in rows:
        rid = row["req_id"]
        if rid not in evidence:
            continue
        e = evidence[rid]
        key = " ".join(_complete_rule(e).casefold().split())
        if key in distinct:
            excluded[rid] = f"duplicate_of:{distinct[key]['req_id']}"
        else:
            distinct[key] = row
    plan = plan_assessment(meta, classification, review, list(distinct.values()), count,
                           package.model_dump(mode="json")["warnings"],
                           package.model_dump(mode="json")["annexures"])
    if not plan["items"]:
        raise AssessmentReviewRequired("no_feasible_assessment_slots")
    variants = {item["question_id"]: _variants(item, fallback, evidence[item["requirement_id"]])
                for item, fallback in zip(plan["items"], demo(plan), strict=True)}
    identity = fingerprint({
        "package": package.model_dump(mode="json"), "inventory": inventory.digest, "scope": scope,
        "count": count, "selection": selection.model_dump(mode="json") if scope != "sop_knowledge" else None,
        "design": design.model_dump(mode="json") if scope == "instructional_design" else None,
    })
    return plan, variants, {
        "version": "1.0", "scope": scope, "source_fingerprint": identity,
        "source_approval": review["approval_status"], "requested_count": count,
        "grounding": inventory.grounding,
        "sop_id": meta["sop_id"], "revision": meta["version"],
        "evidence": {key: value.model_dump(mode="json") for key, value in evidence.items()},
        "objectives": [obj.model_dump(mode="json") for obj in objectives],
        "relationships": [edge.model_dump(mode="json") for edge in edges if edge.kind != "conflict"],
        "excluded": excluded,
        "review": "SME and QA review required. Written responses do not establish practical competency.",
    }


def decision_payload(prepared, *, phase, slots=None, findings=None, blueprint_choices=None):
    plan, variants, context = prepared
    blocks = {}
    for item in plan["items"]:
        slot = item["question_id"]
        if slots is not None and slot not in slots:
            continue
        blocks[slot] = {
            name: [{"source": context["evidence"][item["requirement_id"]],
                    "objective": [objective for objective in context["objectives"]
                                  if objective["id"] in context["evidence"][item["requirement_id"]]["objective_ids"]]
                    or item["objective"],
                    **({"planned_strategy": blueprint_choices[slot]} if blueprint_choices else {}),
                    "proposal": ({key: value for key, value in question.model_dump(mode="json").items()
                                  if key in {"kind", "cognitive_level", "difficulty"}}
                                 if phase == "assessment_blueprint" else question.model_dump(mode="json"))}]
            for name, question in variants[slot].items()
        }
    return {"lesson": {"protocol": PROTOCOL, "phase": phase, "mode": "shadow",
                       "source_fingerprint": context["source_fingerprint"]},
            "blocks": blocks, "repair": findings or {}}


def decode_decisions(payload, arguments):
    return BoundRequest(payload).decode(arguments)


def default_choices(prepared):
    return {slot: next((name for name in ("response", "exact_limit") if name in options), "recall")
            for slot, options in prepared[1].items()}


def assemble_draft(prepared, choices, *, events=()):
    plan, variants, context = deepcopy(prepared)
    if set(choices) != set(variants) or any(name not in variants[slot] for slot, name in choices.items()):
        raise ValueError("Invalid assessment decision scope")
    questions = []
    assessed = set()
    objectives = set()
    for item in plan["items"]:
        slot = item["question_id"]
        e = context["evidence"][item["requirement_id"]]
        chosen = variants[slot][choices[slot]]
        assessed.add(item["requirement_id"])
        objectives.update(e["objective_ids"])
        item["bloom_level"] = chosen.cognitive_level
        item["difficulty"] = chosen.difficulty
        item["suggested_type"] = chosen.kind
        if not e["objective_ids"]:
            item["objective"] = (
                {"response": "Select the complete response under the documented condition for ",
                 "exact_limit": "Identify the applicable documented numerical expression for "}.get(
                     choices[slot], "State the cited rule, including its qualifiers, for ") + e["topic"]
            )
        questions.append(dict(
            question_id=slot, question_type=chosen.kind, question=chosen.prompt, options=list(chosen.options),
            correct_answers=[chosen.answer], evidence_quote=e["wording"], explanation=chosen.rationale,
        ))
    report = validate(plan, questions, "shadow")
    if report["structural_status"] != "PASS":
        raise ValueError("Assessment failed existing validation: " + "; ".join(report["errors"]))
    result = assemble(plan, questions, report, "shadow")
    project_review_artifacts(result)
    context.update(
        choices=choices, events=list(events), question_count=len(questions),
        uncovered_requirements=sorted(context["evidence"].keys() - assessed - context["excluded"].keys()),
        uncovered_objectives=sorted({obj["id"] for obj in context["objectives"]} - objectives),
        topic_counts=dict(Counter(context["evidence"][i["requirement_id"]]["topic"] for i in plan["items"])),
        cognitive_counts=dict(Counter(q["bloom_level"] for q in questions)),
        difficulty_counts=dict(Counter(q["difficulty"] for q in questions)),
        question_type_counts=dict(Counter(q["question_type"] for q in questions)),
        safety_uncovered=sorted(rid for rid in context["evidence"].keys() - assessed
                               if context["evidence"][rid]["module"] == "M02" and rid not in context["excluded"]),
        count_shortfall=0 if context["requested_count"] is None else context["requested_count"] - len(questions),
        intended_difficulty_only=True,
        status=STATUS,
    )
    result["assessment_intelligence"] = context
    return result


def recover_choices(prepared, response, *, repair=None):
    """Keep independently valid decisions and restrict repairs to unresolved slots."""
    defaults = default_choices(prepared)
    accepted = {slot: name for slot, name in response.accepted.items()
                if slot in defaults and name in prepared[1][slot]}
    missing = set(defaults) - set(accepted)
    events = [{"scope": scope, "finding": finding} for scope, finding in response.findings]
    if repair is not None and missing:
        available = {slot: [finding for scope, finding in response.findings if scope in ("", slot)]
                     or ["missing_scope"] for slot in sorted(missing)}
        payload = decision_payload(prepared, phase="assessment_repair", slots=missing, findings=available)
        try:
            fixed = repair(payload)
        except PermissionError:
            fixed = None
            events.extend({"scope": slot, "finding": "repair_budget_denied"} for slot in sorted(missing))
        if fixed is not None:
            for slot, name in fixed.accepted.items():
                if slot in missing and name in prepared[1][slot]:
                    accepted[slot] = name
                    events.append({"scope": slot, "mechanism": "scoped_repair"})
            events.extend({"scope": scope, "finding": finding} for scope, finding in fixed.findings)
    for slot in sorted(set(defaults) - set(accepted)):
        accepted[slot] = defaults[slot]
        events.append({"scope": slot, "mechanism": "source_fallback"})
    return accepted, events


def verify_draft(prepared, result):
    """Check saved artifacts against a fresh source-bound compilation of the accepted choices."""
    context = result["assessment_intelligence"]
    expected = assemble_draft(prepared, context["choices"], events=context["events"])
    if expected != result:
        raise ValueError("Assessment draft differs from its source-bound blueprint or learner and answer projections")


def restore_draft(prepared, result, choices, *, events=()):
    """Restore compiled fields from independently accepted decisions and audit affected slots."""
    rebuilt = assemble_draft(prepared, choices, events=events)
    repairs = []
    for artifact, container in (("quiz_package", "questions"), ("answer_key", "items"), ("learner_quiz", "items")):
        prior = result.get(artifact, {}).get(container, [])
        expected = rebuilt[artifact][container]
        before = {item.get("question_id"): item for item in prior}
        after = {item["question_id"]: item for item in expected}
        for slot in sorted(set(after) | (set(before) - {None})):
            if before.get(slot) != after.get(slot):
                repairs.append({"scope": slot, "artifact": artifact, "mechanism": "restore_verified_projection"})
        if [item.get("question_id") for item in prior] != list(after):
            repairs.append({"artifact": artifact, "mechanism": "restore_item_order_and_count"})
    for artifact, expected in rebuilt.items():
        if artifact == "assessment_intelligence":
            if ({key: value for key, value in result.get(artifact, {}).items() if key != "events"}
                    != {key: value for key, value in expected.items() if key != "events"}):
                repairs.append({"artifact": artifact, "mechanism": "restore_verified_metadata"})
            continue
        if artifact in {"quiz_package", "answer_key", "learner_quiz"}:
            field = "questions" if artifact == "quiz_package" else "items"
            expected = {key: value for key, value in expected.items() if key != field}
            prior = {key: value for key, value in result.get(artifact, {}).items() if key != field}
        else:
            prior = result.get(artifact)
        if prior != expected:
            repairs.append({"artifact": artifact, "mechanism": "restore_verified_metadata"})
    rebuilt["assessment_intelligence"]["events"].extend(repairs)
    verify_draft(prepared, rebuilt)
    return rebuilt
