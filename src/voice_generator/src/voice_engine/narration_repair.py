"""Candidate-bound findings and conservative PowerPoint narration repairs."""

from dataclasses import dataclass
from hashlib import sha256
import re
from typing import Literal

from pydantic import Field

from ..core.schemas import StrictContractModel
from .contracts import PresenterClaim, PresenterFact, PresenterTeachingRelation
from .narrator import VoiceGateError, VoiceNarrationResponseError
from .presenter import (
    SemanticReview, _action_set, _check_period_value, _mentions_label, _ORDERED_STEP, _plain, _time_links,
    instruction_values, verify_fact_coverage,
)
from .visual_evidence import NativeConnection


class RepairFinding(StrictContractModel):
    stage: str
    kind: str
    severity: Literal["source_blocker", "delivery_blocker", "retryable", "blocked", "preference"]
    claim_ids: list[str] = Field(default_factory=list)
    passage_ids: list[str] = Field(default_factory=list)
    source_spans: list[dict] = Field(default_factory=list)
    problem: str
    repair_objective: str


@dataclass(frozen=True)
class Candidate:
    number: int
    script: str
    digest: str
    passages: tuple[str, ...]

    @classmethod
    def create(cls, number: int, script: str):
        return cls(number, script, sha256(script.encode()).hexdigest(), tuple(re.split(r"(?<=[.!?])\s+", script)))

    @property
    def key(self) -> str:
        return f"C{self.number}-{self.digest[:12]}"

    def ids(self) -> dict[str, str]:
        return {f"S{index}": f"{self.key}:S{index}" for index in range(1, len(self.passages) + 1)}

    def passage_map(self) -> dict[str, str]:
        return dict(zip(self.ids(), self.passages, strict=True))


class RepairIssue(VoiceGateError):
    def __init__(self, message: str, kind: str, *, fact_ids=(), claim_ids=(), passages=(), objective: str = "", replacements=None):
        super().__init__(message)
        self.kind = kind
        self.fact_ids = tuple(fact_ids)
        self.claim_ids = tuple(claim_ids)
        self.passages = tuple(passages)
        self.objective = objective or message
        self.replacements = replacements or {}


def cited_aliases(text: str, candidate: Candidate) -> list[str]:
    ids = candidate.ids()
    aliases = {**{alias: alias for alias in ids}, **{key: alias for alias, key in ids.items()}}
    found = re.findall(r"(?<![:\w])(?:C\d+-[\da-f]+:)?S\d+\b", text)
    return list(dict.fromkeys(aliases[key] for key in found if key in aliases))


def assemble_scoped_patch(candidate: Candidate, edits: dict[str, str]) -> str:
    """Apply only authorized text, removing an unchanged boundary sentence echoed in a replacement."""
    keys = tuple(candidate.ids().values())
    result = []
    for index, (key, original) in enumerate(zip(keys, candidate.passages, strict=True)):
        if key not in edits:
            result.append(original)
            continue
        replacement = list(Candidate.create(0, edits[key].strip()).passages)
        if index and keys[index - 1] not in edits and replacement[0] == candidate.passages[index - 1]:
            replacement.pop(0)
        if (replacement and index + 1 < len(keys) and keys[index + 1] not in edits
                and replacement[-1] == candidate.passages[index + 1]):
            replacement.pop()
        result.extend(replacement)
    return " ".join(part for part in result if part)


def adapted_finding(error, stage: str, candidate: Candidate | None, claims: list[PresenterClaim], code: str) -> RepairFinding:
    problem = str(error)
    if code.startswith("PROVIDER_") or code in {"SLIDE_TIME_BUDGET", "INVALID_STRUCTURED_RESPONSE"}:
        severity, kind = "retryable" if code != "PROVIDER_CONFIGURATION" else "blocked", code.casefold()
    else:
        severity = "delivery_blocker" if stage == "presenter_quality" else "source_blocker"
        kind = getattr(error, "kind", "delivery" if severity == "delivery_blocker" else "source_accuracy")
    named_facts = set(getattr(error, "fact_ids", ()))
    named_claims = set(getattr(error, "claim_ids", ()))
    affected = [claim for claim in claims if claim.claim_id in named_claims or claim.evidence_id in named_facts
                or claim.evidence_id in problem]
    slots = candidate.ids() if candidate else {}
    aliases = getattr(error, "passages", ()) or (cited_aliases(problem, candidate) if candidate else [])
    passage_ids = list(dict.fromkeys(slots[alias] for alias in aliases if alias in slots))
    return RepairFinding(
        stage=stage, kind=kind, severity=severity, claim_ids=[claim.claim_id for claim in affected], passage_ids=passage_ids,
        source_spans=[{"claim_id": claim.claim_id, "evidence_id": claim.evidence_id,
                       "start": claim.start, "end": claim.end} for claim in affected],
        problem=problem, repair_objective=getattr(error, "objective", problem),
    )


def review_details(review, candidate: Candidate, claims: list[PresenterClaim]):
    claim_ids = {claim.claim_id for claim in claims}
    ids = candidate.ids()
    aliases = {**{key: key for key in ids}, **{value: key for key, value in ids.items()}}
    for detail in review.details:
        if set(detail.claim_ids) - claim_ids or set(detail.passage_ids) - aliases.keys():
            raise VoiceNarrationResponseError("The reviewer cited a claim or passage outside the candidate under review.")
        yield detail, [aliases[key] for key in detail.passage_ids]


def exact_step_citations(facts: list[PresenterFact], candidate: Candidate, review: SemanticReview, ids: list[str]):
    """Narrow proof only when a source step is reproduced as one unique action sentence."""
    if review.findings or not ids:
        return None
    exact = {}
    for fact in facts:
        marker = _ORDERED_STEP.match(fact.text)
        if not marker:
            continue
        action = _plain(fact.text[marker.end():]).rstrip(".")
        matches = [passage for passage in candidate.passages if _plain(re.sub(
            r"^(?:first|second|third|then|next|finally|last),?\s+", "", passage, flags=re.I
        )).rstrip(".") == action]
        if len(matches) == 1:
            exact[fact.fact_id] = matches
    if not set(ids) <= exact.keys() or not exact.keys() <= {item.fact_id for item in review.coverage}:
        return None
    narrowed = review.model_copy(update={"coverage": [item.model_copy(update={"excerpts": exact[item.fact_id]})
                                                       if item.fact_id in exact else item for item in review.coverage]})
    try:
        verify_fact_coverage(facts, candidate.script, narrowed)
    except VoiceGateError:
        return None
    return narrowed


_REPETITION = re.compile(r"\b(?:redundan\w*|repeat\w*|restat\w*|duplicat\w*)\b", re.I)
_RELATIVE = re.compile(r"\b(?P<higher>high(?:er|est)|larger|greater|more|rose|increas\w*|grew|exceed\w*)\b|"
                       r"\b(?P<lower>lower|less|small(?:er|est)|fell|decreas\w*|declin\w*)\b|"
                       r"\b(?P<equal>equal|same|unchanged|tied)\b", re.I)
_CAUSE = re.compile(r"\b(?:because|because of|due to|as a result of|driven by)\b", re.I)
_CURRENCIES = {"$": r"\$|\bdollars?\b", "€": r"€|\beuros?\b", "£": r"£|\bpounds?(?: sterling)?\b", "₹": r"₹|\brupees?\b"}
_THEN_ACTION = re.compile(r"^(?:then|next|after that),?\s+(?P<action>\S+)", re.I)
_INLINE_THEN = re.compile(r"\b(?:and\s+)?then\s+", re.I)
_DESCRIPTION = re.compile(r"^(?:the\s+)?(?P<subject>[\w -]{2,55}?)\s+(?:records|contains|lists|tracks|shows|displays)\b", re.I)
_FORCE = re.compile(r"^(?:(?:then|next),?\s+)?(?:use|update|record|log|enter|fill|check)\b|\b(?:must|shall|required to)\s+(?:use|update|record|log|enter|fill|check)\b", re.I)
_CONDITION = re.compile(r"^(?:if|when|whenever|unless|provided that|except when)\s+(?P<test>[^,;]+?)(?:,\s*|;\s*|\s+then\s+)"
                        r"(?P<response>.+)", re.I)
_TRAILING_CONDITION = re.compile(r"^(?P<response>.+?)\s+(?P<trigger>(?:if|when|whenever|unless|provided that|except when)\s+.+)$", re.I)
_REFERENCE = re.compile(
    r"^(?:the|a|an|that)\s+(?:(?:specified|stated|applicable|relevant)\s+)?"
    r"(?P<noun>limit|threshold|bound|requirement|criterion|condition|rule|deadline|restriction|exception|control|"
    r"policy|permission|approval|standard|check)\b", re.I,
)
_QUANTIFIER = re.compile(r"\b(?:either|both|any|all|each|every|neither|one or more|at least one|exactly one|one of)\b", re.I)
_TRIGGER_PREFIX = re.compile(r"^(?:if|when|whenever|unless|provided that|except when)\s+", re.I)


def _scope(trigger: str):
    test = _TRIGGER_PREFIX.sub("", trigger)
    operators = tuple(re.findall(r"\b(?:and|or)\b", test.casefold()))
    quantities = tuple(word.casefold() for word in _QUANTIFIER.findall(test))
    if match := _REFERENCE.match(test):
        return "reference", match["noun"].casefold(), operators, quantities
    if quantities:
        return "quantifier", quantities, operators
    return None


def source_conditions(relations: list[PresenterTeachingRelation], claims: list[PresenterClaim]):
    by_id = {claim.claim_id: claim for claim in claims}
    for relation in relations:
        if relation.kind != "conditional_outcome":
            continue
        parts = []
        for member in relation.members:
            if (claim := by_id.get(member.claim_id)) and member.start is not None and member.end is not None:
                parts.append((member.role, claim.text[member.start - claim.start:member.end - claim.start]))
        tests = [text for role, text in parts if role == "condition"]
        if len(tests) != 1:
            continue
        trigger = re.sub(r"^[^:]+:\s*(?=(?:if|when|unless)\b)", "", tests[0], flags=re.I)
        if not _TRIGGER_PREFIX.match(trigger):
            continue
        yield relation, trigger.rstrip("."), " ".join(text for role, text in parts if role == "response")


def unspecified_conditions(relations, claims) -> list[str]:
    if sum(bool(claim.technical_expressions) for claim in claims) < 2:
        return []
    return [trigger for _, trigger, _ in source_conditions(relations, claims)
            if (scope := _scope(trigger)) and scope[0] == "reference"]


def condition_findings(candidate: Candidate, relations: list[PresenterTeachingRelation],
                       claims: list[PresenterClaim]) -> None:
    """Protect explicit scope and preserve a source's unresolved reference when recovering a draft."""
    scoped = list(source_conditions(relations, claims))
    for index, passage in enumerate(candidate.passages, 1):
        leading = _CONDITION.match(passage)
        trailing = _TRAILING_CONDITION.match(passage) if not leading else None
        if not (match := leading or trailing):
            continue
        spoken = passage[:leading.end("test")] if leading else trailing["trigger"].rstrip(".")
        response = match["response"]
        response_actions = _action_set(response)
        related = [(relation, trigger, actions) for relation, trigger, actions in scoped
                   if _action_set(actions) & response_actions
                   or actions and _plain(actions).strip(" .") in _plain(response)]
        if len(related) != 1:
            continue
        relation, original, actions = related[0]
        required = _scope(original)
        actual = _scope(spoken)
        if required == actual or not (required or actual and actual[0] == "quantifier"):
            continue
        slot = f"S{index}"
        exact = (f"{original}, {response}" if leading else
                 f"{response} {original[:1].lower()}{original[1:]}{'.' if passage.endswith('.') else ''}")
        raise RepairIssue(
            "The spoken condition changed the source scope. Keep the source trigger and its dependent actions.",
            "changed_condition", fact_ids=relation.evidence_ids, passages=[slot],
            claim_ids=[member.claim_id for member in relation.members],
            replacements={slot: exact},
        )
_CLAUSE_BOUNDARY = re.compile(
    r"[;,.!?]\s+|\s+\b(?:and|but|while|means|shows that|before|after)\b\s+", re.I,
)
_AUXILIARY = r"is|are|was|were|has|have|had|been|be|already|still|now|currently|not|yet|must|shall|will"
_STATE = re.compile(
    rf"^(?:(?P<subject>(?!(?:{_AUXILIARY})\b)[\w -]+?)\s+)?"
    rf"(?P<aux>(?:(?:{_AUXILIARY})\s+)*)"
    r"(?P<verb>wait(?:s|ing|ed)?(?:\s+for|\s+to)?|await(?:s|ing|ed)?|pending|"
    r"approv(?:e[sd]?)|reject(?:s|ed)?|assign(?:s|ed)?|complet(?:e[sd]?)|clos(?:e[sd]?)|"
    r"confirm(?:s|ed)?|record(?:s|ed)?|inspect(?:s|ed)?|submit(?:s|ted)?|releas(?:e[sd]?))"
    r"\b(?:\s+(?P<object>[^.!?;,]+))?$", re.I,
)
_PASSIVE_ACTOR = re.compile(r"^by\s+(.+)$", re.I)
_COPULA = re.compile(r"\b(?:is|are|was|were|be|been)\b", re.I)
_MODAL = re.compile(r"\b(?:must|shall|will)\b", re.I)
_PRONOUNS = {"it", "they", "he", "she", "this", "that"}
_PENDING_RESULTS = {"approved": "approval", "inspected": "inspection", "released": "release"}
_ACTION_FORMS = {
    "approve": "approved", "reject": "rejected", "assign": "assigned", "complete": "completed",
    "close": "closed", "confirm": "confirmed", "record": "recorded", "inspect": "inspected",
    "submit": "submitted", "release": "released",
}


def _entity(text: str | None) -> str:
    return re.sub(r"^(?:the|a|an)\s+", "", _plain(text or "")).strip(" .,:;")


def _same_entity(left: str, right: str) -> bool:
    return bool(left and right and (left == right or left.endswith(" " + right) or right.endswith(" " + left)))


def _event_states(text: str, previous_subject: str = ""):
    """Read explicit clauses about waiting and completed work without guessing an unstated actor."""
    subject = previous_subject
    for clause in _CLAUSE_BOUNDARY.split(text.rstrip(".!?")):
        clause = clause.strip(" ,:;")
        clause = re.sub(r"^(?:then|next|and|but|while|means|shows that|before|after)\s+", "", clause, flags=re.I)
        match = _STATE.fullmatch(clause)
        if not match:
            if re.search(r"\b(?:is|are|was|were|has|have|had)\b", clause, re.I):
                subject = ""
            continue
        noun = _entity(match["subject"])
        subject = noun if noun and noun not in _PRONOUNS else subject
        if not subject:
            continue
        verb = match["verb"].casefold()
        target = _entity(match["object"])
        aux = match["aux"]
        if verb.startswith(("wait", "await")) or verb == "pending":
            if not re.search(r"\b(?:not|yet)\b", aux):
                pending_for = re.match(r"for\s+(.+)$", target) if verb == "pending" else None
                yield ("waiting", _entity(pending_for[1]), subject, False, "pending") if pending_for else (
                    "waiting", subject, target, False, "pending",
                )
        elif _COPULA.search(aux) and verb in _ACTION_FORMS.values():
            actor = _PASSIVE_ACTOR.match(target)
            yield (verb, _entity(actor[1]) if actor else "", subject, bool(re.search(r"\bnot\b", aux)),
                   "prospective" if _MODAL.search(aux) else "complete")
        elif target:
            state = "prospective" if _MODAL.search(aux) else "complete" if verb in _ACTION_FORMS.values() else "present"
            yield (_ACTION_FORMS.get(verb.removesuffix("s"), verb), subject, target,
                   bool(re.search(r"\bnot\b", aux)), state)


def _check_event_roles(candidate: Candidate, coverage: dict, claims: list[PresenterClaim]) -> None:
    """Compare explicit state and role changes against the exact source and cited spoken clauses."""
    source_states = [(claim, event) for claim in claims if claim.evidence_id in coverage
                     for event in _event_states(claim.text)]
    if not source_states:
        return
    known_actors = {actor for _, (_, actor, _, _, _) in source_states if actor}
    for index, passage in enumerate(candidate.passages):
        previous = candidate.passages[index - 1] if index else ""
        prior_subjects = {actor or target for _, actor, target, _, _ in _event_states(previous)}
        spoken = list(_event_states(passage, next(iter(prior_subjects)) if len(prior_subjects) == 1 else ""))
        for verb, actor, target, negated, state in spoken:
            def conflicts(source):
                required, owner, item, forbidden, required_state = source
                if required == verb == "waiting":
                    # Only bind a reversal when the changed subject is identifiable from the source.
                    return not _same_entity(actor, owner) and bool(
                        _same_entity(owner, target)
                        or item and re.search(rf"(?<!\w){re.escape(actor)}(?!\w)", item)
                    )
                if required == "waiting" and not negated and state == "complete" and verb in _PENDING_RESULTS:
                    return _same_entity(owner, target) and _PENDING_RESULTS[verb] in item.split()
                if required == verb and _same_entity(item, target):
                    return ({required_state, state} == {"prospective", "complete"} or forbidden != negated or bool(
                        owner and actor and not _same_entity(owner, actor)
                        and (actor in known_actors or _same_entity(actor, item))
                    ))
                return (required == verb and owner and actor and _same_entity(owner, target)
                        and _same_entity(item, actor))

            if any(event == (verb, actor, target, negated, state) for _, event in source_states):
                continue
            for claim, event in source_states:
                cited = any(_plain(passage) in _plain(excerpt) or _plain(excerpt) in _plain(passage)
                            for excerpt in coverage[claim.evidence_id])
                if cited and conflicts(event):
                    raise RepairIssue(
                        "The spoken clause changes who is waiting, who acted, or which work is complete. Restore the source roles and state.",
                        "changed_fact", fact_ids=[claim.evidence_id], claim_ids=[claim.claim_id],
                        passages=[f"S{index + 1}"],
                    )


_DIAGRAM_MECHANICS = re.compile(
    r"\b(?:connector|arrow)\b.{0,45}\b(?:points?|leads?|links?|connects?|labeled|labelled)\b|"
    r"\b(?:check|inspect|follow|read|trace|select)\b.{0,45}\b(?:connector|arrow|path)\b", re.I,
)


def check_decision_wording(candidate: Candidate, facts: list[PresenterFact], branches: list[NativeConnection]) -> None:
    """Catch explicit branch swaps and recover source-only decisions without interpreting coordinates."""
    if not branches:
        return
    branch_ids = {edge.evidence_id for edge in branches}
    all_branches = {fact.fact_id for fact in facts} == branch_ids
    preserve = {}
    findings = []
    for index, passage in enumerate(candidate.passages, 1):
        slot = f"S{index}"
        if _DIAGRAM_MECHANICS.search(passage) and not any(_DIAGRAM_MECHANICS.search(fact.text) for fact in facts):
            findings.append(slot)
            continue
        timing = re.search(r"\b(before|after|then|while|during)\b", passage, re.I)
        if timing:
            for edge in branches:
                if edge.relation not in {"sequence", "concurrent"}:
                    continue
                wording = _plain(passage)
                origin = wording.find(_plain(edge.source_label).rstrip("."))
                target = wording.find(_plain(edge.target_label).rstrip("."))
                if min(origin, target) < 0:
                    continue
                marker = timing[0].casefold()
                concurrent = marker in {"while", "during"}
                if concurrent != (edge.relation == "concurrent"):
                    findings.append(slot)
                elif not concurrent:
                    origin_first = origin < target
                    # Leading “after” and infix “before” both list the prerequisite first.
                    listed_first = marker == "then" or (marker == "after") == (timing.start() == 0)
                    if origin_first != listed_first:
                        findings.append(slot)
        if not (condition := _CONDITION.match(passage)):
            continue
        matched = [edge for edge in branches if edge.relation == "decision" and edge.connection_label
                   and _mentions_label(edge.connection_label, condition["test"])]
        if len(matched) != 1:
            continue
        edge = matched[0]
        if re.search(rf"\b(?:not|never)\s+{re.escape(edge.connection_label)}\b", condition["test"], re.I):
            findings.append(slot)
        elif _mentions_label(edge.target_label.rstrip("."), condition["response"]):
            preserve[edge.evidence_id] = passage
        elif any(other.target_shape_id != edge.target_shape_id
                 and _mentions_label(other.target_label.rstrip("."), condition["response"]) for other in branches):
            findings.append(slot)
        else:
            action, _, target = edge.target_label.partition(" ")
            spoken_action, _, spoken_target = condition["response"].strip().partition(" ")
            if (target and spoken_target and action.casefold() == spoken_action.casefold()
                    and _entity(target) != _entity(spoken_target)
                    and not _same_entity(_entity(target), _entity(spoken_target))):
                findings.append(slot)
    if findings:
        replacements = {}
        if all_branches:
            replacements = {slot: "" for slot in candidate.ids()}
            repairs = " ".join(preserve.get(edge.evidence_id, edge.instruction()) for edge in branches)
            replacements["S1"] = repairs
        raise RepairIssue(
            "State the supported conditions and their original actions and objects. Remove any unsupported diagram navigation.",
            "decision_meaning", fact_ids=sorted(branch_ids - {None}), passages=findings, replacements=replacements,
        )

def _action(text: str) -> bool:
    return bool(_action_set(text) or _imperative(text))


def _imperative(text: str) -> bool:
    return bool(re.match(r"^(?:first,?\s+)?(?:use|review|send|return|file|collect|open|close|submit|identify|match|"
                         r"inspect|verify|confirm|record|check|stop|move|notify|inform|retain|keep|approve|sign|clean)\b", text, re.I))


def source_relationships(facts: list[PresenterFact], candidate: Candidate, review: SemanticReview,
                         relations: list[PresenterTeachingRelation], claims: list[PresenterClaim]) -> None:
    """Check high-confidence cross-passage dependencies and scoped conditions after review."""
    coverage = {item.fact_id: item.excerpts for item in review.coverage}
    condition_findings(candidate, relations, claims)
    _check_event_roles(candidate, coverage, claims)
    if (any(relation.kind in {"value_comparison", "chart_comparison"} for relation in relations)
            and _CAUSE.search(candidate.script) and not any(_CAUSE.search(fact.text) for fact in facts)):
        raise RepairIssue("Remove the unsupported cause. Explain the observed values and their relationship.", "unsupported_cause")
    for fact in facts:
        match = _DESCRIPTION.match(fact.text)
        if match and fact.kind in {"text", "notes"} and not any(
            other is not fact and _mentions_label(match["subject"], other.text) and _FORCE.search(other.text) for other in facts
        ):
            for passage in coverage.get(fact.fact_id, []):
                if any(_mentions_label(match["subject"], part) and _FORCE.search(part) for part in Candidate.create(0, passage).passages):
                    raise RepairIssue(
                        "A description became a new instruction. Explain what the subject does without directing the listener to do it.",
                        "changed_obligation", fact_ids=[fact.fact_id],
                    )

    def cited_by(passage: str) -> set[str]:
        normalized = _plain(passage)
        return {key for key, excerpts in coverage.items()
                if any(_plain(part) in normalized or normalized in _plain(part) for part in excerpts)}

    for index, passage in enumerate(candidate.passages, 1):
        marker = _INLINE_THEN.search(passage)
        if not marker or not _imperative(passage[:marker.start()]) or not _imperative(passage[marker.end():]):
            continue
        supported = cited_by(passage)
        # A standalone procedural cue needs actual ordering evidence. An unclaimed introduction cannot
        # turn a table's labels or adjacent actions into a new step sequence.
        if any(item.kind in {"explicit_sequence", "native_connection"} and set(item.evidence_ids) & supported
               for item in relations):
            continue
        if any(fact.fact_id in supported and _time_links(fact.text) for fact in facts):
            continue
        raise RepairIssue("This sentence introduces an action sequence that the slide does not require. Explain the relationship without prescribing a new step.",
                          "unsupported_sequence", fact_ids=sorted(supported), passages=[f"S{index}"])

    for index, (left, right) in enumerate(zip(candidate.passages, candidate.passages[1:]), 1):
        transition = _THEN_ACTION.match(right)
        if not transition or not _action(left) or not _action(right[transition.start("action"):]):
            continue
        before, after = cited_by(left), cited_by(right)
        if not before or not after:
            continue
        if any(item.kind == "explicit_sequence"
               and any(key in before and set(item.evidence_ids[position + 1:]) & after
                       for position, key in enumerate(item.evidence_ids)) for item in relations):
            continue
        if any(item.kind == "native_connection" and set(item.evidence_ids) & (before | after) for item in relations):
            continue
        left_actions, right_actions = _action_set(left), _action_set(right)
        relevant = [fact for fact in facts if fact.fact_id in before | after]
        if any(
            any(kind == "before" and start in left_actions and end in right_actions for start, kind, end in _time_links(fact.text))
            or _THEN_ACTION.match(fact.text) for fact in relevant
        ):
            continue
        if before == after and len(relevant) == 1 and not re.search(r"[.!?]\s+", relevant[0].text):
            # A within-sentence source link may be expressed across two spoken sentences.
            continue
        raise RepairIssue("The source does not order these actions. Present each duty independently.", "unsupported_sequence",
                          fact_ids=sorted(before | after), passages=[f"S{index}", f"S{index + 1}"])



def comparison_findings(candidate: Candidate, relations: list[PresenterTeachingRelation], *, delivery: bool) -> None:
    for relation in relations:
        if relation.kind != "value_comparison":
            continue
        claim_ids = [member.claim_id for member in relation.members]
        passages = list(candidate.passages)
        first, second = relation.observations
        if relation.unit in _CURRENCIES:
            related = " ".join(passage for passage in passages if any(
                _check_period_value(item.period, item.value, [passage]) for item in relation.observations
            ))
            currencies = {unit for unit, pattern in _CURRENCIES.items() if re.search(pattern, related, re.I)}
            if not related:
                currencies = {relation.unit}
            if currencies != {relation.unit}:
                raise RepairIssue("Keep the comparison in the original currency without introducing a different unit.",
                                  "comparison_unit", claim_ids=claim_ids, fact_ids=relation.evidence_ids)
        for observation in relation.observations:
            if not _check_period_value(observation.period, observation.value, passages):
                raise RepairIssue("Keep each comparison value with its source period.", "comparison_association",
                                  claim_ids=claim_ids, fact_ids=relation.evidence_ids)
        found = False
        for index, passage in enumerate(passages, 1):
            match = _RELATIVE.search(passage)
            if not match or not (_mentions_label(first.period, passage) or _mentions_label(second.period, passage)):
                continue
            movement = re.search(r"\bfrom\s+(.+?)\s+to\b", passage[match.end():], re.I)
            former = _mentions_label(first.period, passage[:match.start()])
            latter = _mentions_label(second.period, passage[:match.start()])
            if movement:
                former, latter = _mentions_label(second.period, movement[1]), _mentions_label(first.period, movement[1])
            elif former and latter:
                before = passage[:match.start()].casefold()
                former = before.rfind(first.period.casefold()) > before.rfind(second.period.casefold())
                latter = not former
            elif former == latter:
                lead = re.split(r"\b(?:than|versus|compared (?:with|to))\b", passage[match.end():], maxsplit=1, flags=re.I)[0]
                former, latter = _mentions_label(first.period, lead), _mentions_label(second.period, lead)
            if former == latter:
                continue
            expected = relation.direction
            if former:
                expected = {"higher": "lower", "lower": "higher", "equal": "equal"}[expected]
            if match.lastgroup != expected:
                raise RepairIssue("The stated comparison reverses the source values.", "comparison_direction",
                                  claim_ids=claim_ids, passages=[f"S{index}"])
            found = True
        if delivery and not found:
            target = [f"S{index}" for index, passage in enumerate(passages, 1)
                      if any(_mentions_label(observation.period, passage) for observation in relation.observations)]
            raise RepairIssue("State the source-supported comparison directly so the listener need not infer it from two values.",
                              "missing_comparison", claim_ids=claim_ids, passages=target)


def removable_tail(candidate: Candidate, review: SemanticReview | None, facts: list[PresenterFact],
                   finding: RepairFinding, purpose: str) -> str | None:
    """Permit a removal proposal only when the retained proof still covers every source fact."""
    if (not review or len(candidate.passages) < 3 or purpose == "recap"
            or (finding.kind != "repetition" and not _REPETITION.search(finding.problem))):
        return None
    *kept, tail = candidate.passages
    last_id = list(candidate.ids().values())[-1]
    exact = any(_plain(tail).rstrip(".") == _plain(part).rstrip(".") for part in kept)
    if not exact and last_id not in finding.passage_ids:
        return None
    if re.search(r"\b(?:never|if|when|unless|except|safety|warning|next|before|after|only|within|either|both|at least)\b",
                 tail, re.I):
        return None
    remaining = " ".join(kept)
    if instruction_values(candidate.script) != instruction_values(remaining):
        return None
    citations = [item.model_copy(update={"excerpts": [part for part in item.excerpts if _plain(part) in _plain(remaining)]})
                 for item in review.coverage]
    if any(not item.excerpts for item in citations):
        return None
    try:
        verify_fact_coverage(facts, remaining, SemanticReview(findings=[], coverage=citations))
    except VoiceGateError:
        return None
    return remaining
