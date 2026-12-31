"""Scoped restoration for each agent and the integrated check that locates a faulty owner.

Every function rebuilds through the owning agent's existing validated compiler. Independently valid
decisions are kept. Only the affected scope returns to its source-derived value.
"""
from dataclasses import dataclass
import json
import re

from src.assessment import shadow as assessment_shadow
from src.core.schemas import IntermediateJSONPackage
from src.first_stage.claim_evidence import _BOUNDARY, _key, matches_split_clause
from src.first_stage.source_obligations import QUANTITY_RE, is_operational, section_key
from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.design import _check, _prepare, design_instruction
from src.prompt_engine.training_intelligence.design_contracts import (
    DesignBudget, DesignProposal, DesignResponses, InstructionalDesignPackage,
)
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.presentation import (
    PresentationPlan, _handoff, _layouts, _whole_catalog, plan_presentation,
)
from src.prompt_engine.training_intelligence.presentation_wire import PROTOCOL, BoundRequest
from src.prompt_engine.training_intelligence.protection import protection_provenance
from src.prompt_engine.training_intelligence.reconciliation import INJECTION, TEACH
from src.prompt_engine.training_intelligence.wire import request_v2
from src.voice_generator.src.voice_engine.shadow_narration import Narration, narrate


# Local rebuilding makes no requests. These values only satisfy the agents' budget contract.
_LOCAL = dict(estimated_input=10**9, max_output=10**9)
_ESCAPED = re.compile(r"\\([\\\x60*_<>&\[\]#!|])")
_SPLIT_RANGE = re.compile(r"_____\s*(?:to|and|[-\u2013\u2014])\s*[\d<>\u2264\u2265\u00b1]|\d[^\s.;,]*(?:\s\S{1,4})?\s*(?:to|and|[-\u2013\u2014])\s*_____")
# Every numeral, including values whose unit the extraction vocabulary does not know.
_NUMERAL = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*")
_BETWEEN = re.compile(r"\b(between)\s+([-\u2212]?\d+(?:\.\d+)?)\s*(\S{0,3})\s+(and)\s+([-\u2212]?\d+(?:\.\d+)?)", re.I)
_STANDING = re.compile(r"\b(?:keep|maintain|store|retain|archive|remain|stay)\b|\b(?:must|shall) (?:not |never )?(?:be|stay|remain|exceed)\b|"
                       r"\b(?:may|do) not exceed\b|\bnever exceed\b", re.I)
_UPPER = re.compile(r"\bexceed|\b(?:no|not) (?:longer|more) than\b|\bat most\b|\bmaximum\b", re.I)
_SHORT_TIME = re.compile(r"(?:seconds?|minutes?|hours?)$", re.I)
_DEFINITIONS = re.compile(r"\b(?:definitions?|glossary|abbreviations?|terminology)\b", re.I)


def contradictory_limits(package):
    """Find one standing rule that the source states with different values, for example two temperature ranges.

    Timed steps can repeat with other values, so a duration counts only as an upper limit or a retention time.
    """
    seen, found = {}, {}
    for module in package.modules:
        for row in module.requirements:
            if not row.eligibility.include_in_ppt or row.presentation == "table":
                continue
            for sentence in _BOUNDARY.split(row.statement):
                if not _STANDING.search(sentence):
                    continue
                values = []

                def hide(match):
                    value = "".join(match.group().casefold().split()).replace("\u2212", "-")
                    if not _SHORT_TIME.search(value) or _UPPER.search(sentence):
                        values.append(value)
                    return "#"

                rule = _BETWEEN.sub(lambda m: (values.append(f"{m[2]}..{m[5]}"), f"{m[1]} # {m[4]} #")[1], sentence)
                rule = _key(re.sub(r"^\d{1,3}\.\s+", "", QUANTITY_RE.sub(hide, rule)))
                if not values:
                    continue
                other = seen.setdefault(rule, (values, row.req_id))
                if other[0] != values:
                    found.update({other[1]: None, row.req_id: None})
    return tuple(found)


def whole_limits(row):
    """List each documented quantity completely. "20 °C" is not a limit of a sentence that says "-20 °C"."""
    whole = [match.group().strip() for match in QUANTITY_RE.finditer(row.statement)]
    return [limit for limit in row.verbatim_limits
            if limit in whole or not any(limit in value and limit != value for value in whole)]


def complete_extraction(package, inventory, parsed, faulty=()):
    """Apply the parser's authority to a model extraction. Return the package and what was restored.

    Document control and approval always come from the parsed cover. Source statements that the model
    dropped, excluded or got wrong return verbatim. Its other wording and grouping stay unchanged.
    Definitions are never requested from the model, so they are added from the source like table rows.
    """
    restored = []
    glossary = {section_key(chunk.section_number) for chunk in parsed.chunks if _DEFINITIONS.search(chunk.section_title)}
    for field in ("document_metadata", "review_status"):
        if getattr(package, field) != getattr(inventory, field):
            restored.append(field)
    working = {section_key(chunk.section_number) for chunk in parsed.chunks if is_operational(chunk)}
    modules = {module.module_id: [row.model_copy(update={"verbatim_limits": whole_limits(row)})
                                  for row in module.requirements if row.req_id not in faulty]
               for module in package.modules}
    order, covered, owners = {}, {}, {}
    source = [(module.module_id, row) for module in inventory.modules for row in module.requirements]
    source.sort(key=lambda item: (item[1].source.page, [section_key(c.section_number) for c in parsed.chunks].index(
        section_key(item[1].source.section)) if section_key(item[1].source.section) in working else len(parsed.chunks)))
    for index, (_, row) in enumerate(source):
        for sentence in _BOUNDARY.split(row.statement):
            order.setdefault((section_key(row.source.section), _key(sentence)), index)
    for module_id, rows in modules.items():
        for row in rows:
            section = section_key(row.source.section)
            owners.setdefault(section, module_id)
            if not row.eligibility.include_in_ppt:
                continue
            spoken = {_key(part) for text in (row.statement, f"{row.group_label}: {row.statement}", *row.exceptions)
                      for part in (text, *_BOUNDARY.split(text))}
            covered.setdefault(section, []).append((spoken, row))

    def present(section, sentence):
        return any(_key(sentence) in spoken or matches_split_clause(row.statement, row.exceptions, sentence)
                   for spoken, row in covered.get(section, ()))

    def position(row):
        section = section_key(row.source.section)
        return max((order.get((section, _key(part)), -1) for part in _BOUNDARY.split(row.statement)), default=-1)

    for index, (module_id, row) in enumerate(source):
        section = section_key(row.source.section)
        supporting = module_id == "M01" and section not in working
        if supporting and section not in glossary:
            continue  # The mapper leaves reference lists out by design.
        missing = [part for part in _BOUNDARY.split(row.statement) if part.strip() and not present(section, part)]
        if not missing:
            continue
        owner = owners.get(section, module_id)
        excluded = {_key(part) for part in missing}
        rows = [old for old in modules[owner] if old.eligibility.include_in_ppt or _key(old.statement) not in excluded]
        number = max((int(old.req_id.rsplit("-", 1)[1]) for old in modules[owner]), default=0) + 1
        statement = " ".join(missing)
        item = row.model_copy(update=dict(
            req_id=f"{owner}-REQ-{number:03d}", statement=statement,
            verbatim_limits=[limit for limit in row.verbatim_limits if limit in statement]))
        place = next((i for i, old in enumerate(rows) if position(old) > index), len(rows))
        modules[owner] = [*rows[:place], item, *rows[place:]]
        if not supporting:
            restored.append(item.req_id)
    if not restored and not faulty and all(modules[module.module_id] == module.requirements for module in package.modules):
        return package, ()
    value = package.model_copy(update=dict(
        document_metadata=inventory.document_metadata, review_status=inventory.review_status,
        modules=[module.model_copy(update={"requirements": modules[module.module_id]}) for module in package.modules]))
    return IntermediateJSONPackage.model_validate(value.model_dump(mode="json")), tuple(restored)


def _own_opening(wording, others):
    """The shortest opening, from three words up to half the statement, that no other statement shares."""
    words = wording.split()
    for size in range(3, len(words) // 2 + 2):
        opening = " ".join(words[:size])
        if size < len(words) and not any(other.casefold().startswith(opening.casefold()) for other in others):
            return opening
    return None


def learner_wording(prepared):
    """Write questions a learner can answer without internal IDs. Answers, options and citations stay the same.

    Questions about one topic each start from their own source words, or count the statements when these are alike.
    A blank is never placed inside a range.
    """
    plan, variants, context = prepared
    evidence = {item["question_id"]: context["evidence"][item["requirement_id"]] for item in plan["items"]}
    groups = {}
    for slot, row in evidence.items():
        # One run can cite the same section as "4.0" and as "4.0 — Storage Limits".
        groups.setdefault((" ".join(row["topic"].casefold().split()), section_key(row["citation"]["section"])), []).append(slot)
    for slots in groups.values():
        topic, section = evidence[slots[0]]["topic"], max((evidence[slot]["citation"]["section"] for slot in slots), key=len)
        for number, slot in enumerate(slots, 1):
            if (question := variants[slot].get("exact_limit")) and _SPLIT_RANGE.search(question.prompt):
                del variants[slot]["exact_limit"]
            wording = {"recall": f"State what the SOP says about {topic}.",
                       "explain": f"What does the SOP specify for {topic}? Include any conditions and exceptions."}
            if len(slots) > 1:
                cue = _own_opening(evidence[slot]["wording"], [evidence[other]["wording"] for other in slots if other != slot])
                if cue is None:
                    place = f"statement {number} of {len(slots)} about {topic} in section {section}"
                    wording = {"recall": f"State {place}.",
                               "explain": f"What does {place} specify? Include any conditions and exceptions."}
                else:
                    wording = {"recall": f"Complete this statement from section {section}: \u201c{cue} \u2026\u201d",
                               "explain": f"Complete this statement from section {section}, with any conditions and exceptions: "
                                          f"\u201c{cue} \u2026\u201d"}
            for name, text in wording.items():
                variants[slot][name] = variants[slot][name].model_copy(update={"prompt": text})
    return prepared


def local_disposition(target):
    if INJECTION.search(target["parent_text"]):
        return "REVIEW_REQUIRED"
    return "SUPPORTING_REFERENCE" if target["module"] == "annex" else "TEACH_DIRECTLY"


class RecordedSelection:
    """Repeat accepted dispositions and complete every other target from its source wording."""
    protocol = "2.1"

    def __init__(self, accepted=()):
        self.accepted = dict(accepted)

    def __call__(self, payload, limit):
        _, compact, decode = request_v2(payload, indexed=True)
        return decode({"items": [
            dict(id=target["id"], span_id=target["span_id"],
                 disposition=self.accepted.get(source["id"]) or local_disposition(target))
            for target, source in zip(compact["targets"], payload["targets"], strict=True)]}, {})


def omitted_duties(package, selection):
    """Independently identified duties that a proposal left out of teaching."""
    final = {row.id: row.final for row in selection.decisions}
    return tuple(row.evidence_id for row in protection_provenance(package, selection.inventory).records
                 if row.mandatory_teaching and final.get(row.evidence_id) not in TEACH)


def _changed(before, after):
    return tuple(sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key)))


def restore_selection(value, package, settings, grounding):
    try:
        prior = Result.model_validate(value)
    except ValueError:
        prior = None
    reference = analyze(package, settings, RecordedSelection(), grounding=grounding, budget=Budget(repairs=0),
                        conditional_controls=True, semantic_recovery=True)
    bound = {row.id: (row.parent, row.citation, row.mandatory, row.protected) for row in reference.decisions}
    accepted = {}
    if prior is not None and prior.inventory == reference.inventory:
        omitted = set(omitted_duties(package, prior))
        accepted = {row.id: row.final for row in prior.decisions
                    if row.final != "REVIEW_REQUIRED" and row.id not in omitted
                    and bound.get(row.id) == (row.parent, row.citation, row.mandatory, row.protected)
                    and (row.final in TEACH or not row.mandatory)}
    result = analyze(package, settings, RecordedSelection(accepted), grounding=grounding, budget=Budget(repairs=0),
                     conditional_controls=True, semantic_recovery=True) if accepted else reference
    before = {row.id: row.final for row in prior.decisions} if prior else {}
    return result.model_dump(mode="json"), _changed(before, {row.id: row.final for row in result.decisions})


def restore_instruction(value, package, settings, selection, grounding):
    targets = _prepare(package, settings, selection, grounding)[-1]
    accepted, before = {}, {}
    try:
        prior = InstructionalDesignPackage.model_validate(value)
    except ValueError:
        prior = None
    if prior is not None:
        verbs = {row.id: row.verb for row in prior.objectives}
        order = {key: index for index, key in enumerate(prior.learning_sequence)}
        for position, unit in enumerate(prior.units):
            for index, point in enumerate(unit.points):
                key = point.requirement_id
                before[key] = point.model_dump(mode="json")
                target = targets.get(key)
                if target is None or point.model_copy(update={"lines": target.point.lines}) != target.point:
                    continue
                proposal = DesignProposal(
                    requirement_id=key, evidence_ids=point.evidence_ids, objective=verbs.get(f"OBJ-{key}"),
                    strategy=unit.strategy if index == 0 else target.strategies[0], lines=point.lines,
                    join_previous=index > 0,
                    introduce_early=target.may_introduce_early and order.get(unit.id, position) < position)
                if not _check(target, proposal):
                    accepted[key] = proposal

    def recorded(payload, limit):
        return DesignResponses(items=tuple(accepted.get(row["requirement_id"]) or
                                           targets[row["requirement_id"]].fallback() for row in payload["targets"]))

    result = design_instruction(package, settings, selection, grounding=grounding, provider=recorded,
                                budget=DesignBudget(requests=len(targets) + 1, repair_requests=0,
                                                    items_per_call=12, **_LOCAL))
    # The recorded proposals are local. Keep only provider requests from the original artifact.
    result = result.model_copy(update={"requests": prior.requests if prior else (),
                                       "corrections": prior.corrections if prior else ()})
    after = {point.requirement_id: point.model_dump(mode="json") for unit in result.units for point in unit.points}
    return result.model_dump(mode="json"), _changed(before, after)


def _tokens(contract, choose):
    return contract.decode(json.dumps({"request_id": contract.id, "decisions": {
        scope: choose(scope, options) for scope, options in contract.options.items()}}))


def restore_presentation(value, package, settings, selection, design, grounding):
    try:
        prior = PresentationPlan.model_validate(value)
    except ValueError:
        prior = None
    edges = _handoff(package, settings, selection, design, grounding)
    catalog, _, _ = _whole_catalog(package, settings, design, edges, PROTOCOL)
    chosen = {}
    if prior is not None and prior.blueprint is not None and prior.blueprint.option_id in catalog:
        key = prior.blueprint.option_id
        chosen["LESSON"] = key
        given = {slide.id: slide for slide in prior.slides}
        for slide_id, options in _layouts(catalog[key], PROTOCOL).items():
            match = next((name for name, slides in options.items() if slides[0] == given.get(slide_id)), None)
            if match:
                chosen[slide_id] = match

    def recorded(payload, limit):
        return _tokens(BoundRequest(payload), lambda scope, options: (
            f"{scope}:{chosen[scope]}" if f"{scope}:{chosen.get(scope)}" in options else next(iter(options))))

    result = plan_presentation(package, settings, selection, design, grounding=grounding, version=PROTOCOL,
                               provider=recorded, budget=DesignBudget(requests=500, repair_requests=0,
                                                                      items_per_call=12, **_LOCAL))
    result = result.model_copy(update={"requests": prior.requests if prior else (),
                                       "corrections": prior.corrections if prior else ()})
    before = {slide.id: slide.model_dump(mode="json") for slide in prior.slides} if prior else {}
    return result.model_dump(mode="json"), _changed(
        before, {slide.id: slide.model_dump(mode="json") for slide in result.slides})


class RetainedNarration:
    """Repeat verified script choices for the same lesson. Unknown slides return to verified source wording."""
    def __init__(self, prior: Narration):
        self.choices = {row.slide_id: row.selected_option for row in prior.segments}

    def __call__(self, payload):
        contract = BoundRequest(payload)
        return contract.decode(json.dumps({"request_id": contract.id, "decisions": {
            scope: f"{scope}:{self.choices[scope]}" for scope, options in contract.options.items()
            if f"{scope}:{self.choices.get(scope)}" in options}}))


def restore_narration(value, lesson, options):
    reference = narrate(lesson, options)
    try:
        prior = Narration.model_validate(value)
    except ValueError:
        prior = None
    if prior is None:
        return reference.model_dump(mode="json"), tuple(row.slide_id for row in reference.segments)
    result = narrate(lesson, options, adviser=RetainedNarration(prior))
    # Keep the provider history. Local replays are not requests.
    result = result.model_copy(update={"requests": prior.requests, "findings": prior.findings})
    before = {row.slide_id: row.model_dump(mode="json") for row in prior.segments}
    return result.model_dump(mode="json"), _changed(
        before, {row.slide_id: row.model_dump(mode="json") for row in result.segments})


def restore_assessment(value, prepared):
    given = value.get("assessment_intelligence", {}) if isinstance(value, dict) else {}
    choices = assessment_shadow.default_choices(prepared)
    choices.update({slot: name for slot, name in (given.get("choices") or {}).items()
                    if slot in choices and name in prepared[1][slot]})
    events = [row for row in given.get("events") or [] if isinstance(row, dict)]
    prior = value if isinstance(value, dict) else {}
    result = assessment_shadow.restore_draft(prepared, prior, choices, events=events)
    fixed = result["assessment_intelligence"]["events"][len(events):]
    return result, tuple(sorted({row.get("scope") or row["artifact"] for row in fixed}))


def prompt_scope(before, after):
    """Slides whose rendered instructions differ. Zero is the shared heading."""
    left, right = (re.split(r"(?m)^### Slide \d+ ", text) for text in (before, after))
    size = max(len(left), len(right))
    left, right = (parts + [""] * (size - len(parts)) for parts in (left, right))
    return tuple(f"slide-{index}" if index else "heading" for index in range(size) if left[index] != right[index])


@dataclass(frozen=True)
class Inconsistency:
    owner: str
    detected_by: str
    code: str
    scope: tuple[str, ...] = ()


def _missing_facts(points, text):
    """Independent of the compiler: every cited quantity, numeral, limit and exception must be visible."""
    flat = " ".join(text.split())
    numerals = set(_NUMERAL.findall(flat))
    return tuple(key for key, wording, extra in points
                 if set(_NUMERAL.findall(wording)) - numerals
                 or any(" ".join(part.split()) not in flat
                        for part in (*(match.group() for match in QUANTITY_RE.finditer(wording)), *extra)))



def inspect(values, plan, verify):
    """Return the earliest inconsistency in dependency order, or none when all artifacts agree."""
    order = [cap.stage for cap in plan.stages if cap.stage in values]
    consumers = {stage: next((cap.stage for cap in plan.stages if stage in cap.dependencies and cap.stage in values), stage)
                 for stage in order}
    for stage in order:
        try:
            verify(stage)
        except (ValueError, KeyError, TypeError) as exc:
            return Inconsistency(stage, consumers[stage], getattr(exc, "code", "artifact_differs_from_verified_inputs"))
    if "source" not in values:
        return None
    source = {req["req_id"]: req for module in values["source"]["package"]["modules"] for req in module["requirements"]}
    if "instruction" in values:
        points = [point for unit in values["instruction"]["units"] for point in unit["points"]]
        wrong = tuple(point["requirement_id"] for point in points
                      if (row := source.get(point["requirement_id"])) is None
                      or (point["original"], point["limits"], point["exceptions"], point["citation"])
                      != (row["statement"], row["verbatim_limits"], row["exceptions"], row["source"]))
        if wrong:
            return Inconsistency("instruction", consumers["instruction"], "source_fact_changed", wrong)
    if "presentation" in values:
        points = [(point["requirement_id"], source[point["requirement_id"]]["statement"],
                   (*point["limits"], *point["exceptions"]))
                  for slide in values["presentation"]["slides"] for point in slide["points"]]
        for stage in ("static", "interactive"):
            if stage in values:
                text = _ESCAPED.sub(r"\1", values[stage]["prompt"])
                if missing := _missing_facts(points, re.sub(r"\n> ", " ", text)):
                    return Inconsistency(stage, stage, "source_fact_missing_from_prompt", missing)
        if "narration" in values and values["narration"]["lesson"]["grounding"] == "sop_plan":
            if missing := _missing_facts(points, " ".join(row["text"] for row in values["narration"]["segments"])):
                return Inconsistency("narration", "narration", "source_fact_missing_from_script", missing)
    if "assessment" in values:
        questions = values["assessment"]["quiz_package"]["questions"]
        learner = json.dumps(values["assessment"]["learner_quiz"], ensure_ascii=False)
        if any(field in learner for field in ('"correct_answers"', '"explanation"', '"evidence_quote"')):
            return Inconsistency("assessment", "assessment", "answer_key_in_learner_quiz")
        for stage in ("static", "interactive"):
            if stage in values and any(row["question"] in values[stage]["prompt"] for row in questions):
                return Inconsistency(stage, "assessment", "assessment_content_in_prompt")
    return None


def agent_repairs(stage, value):
    """Summarize repairs an agent completed itself, by mechanism."""
    if stage == "selection":
        rows = [({"targeted_ai": "scoped_ai", "source_fallback": "deterministic_restoration",
                  "deterministic": "agent_repair"}.get(row["mechanism"]), row["finding"]["code"], row["finding"]["evidence_id"])
                for row in value["corrections"] if row["revalidated"]]
    elif stage == "instruction":
        rows = [({"targeted_ai": "scoped_ai", "source_fallback": "verified_fallback"}.get(row["mechanism"]),
                 row["findings"][0], row["requirement_id"]) for row in value["corrections"] if row["revalidated"]]
    elif stage == "presentation":
        rows = [("scoped_ai" if row["mechanism"] == "targeted_ai" else "verified_fallback", row["finding"], row["block"])
                for row in value["corrections"]]
    elif stage == "narration":
        rows = [("scoped_ai" if row["code"] == "scoped_choice_recovered" else "verified_fallback", row["code"], key)
                for row in value["findings"] if row["code"] != "incomplete_initial" for key in row["slides"]]
    elif stage == "assessment":
        rows = [("scoped_ai" if row["mechanism"] == "scoped_repair" else "verified_fallback", row["mechanism"], row["scope"])
                for row in value["assessment_intelligence"]["events"]
                if row.get("mechanism") in {"scoped_repair", "source_fallback"}]
    else:
        rows = []
    grouped = {}
    for mechanism, code, scope in rows:
        if mechanism:
            entry = grouped.setdefault(mechanism, ([], []))
            entry[0].append(code)
            entry[1].append(scope)
    return tuple((mechanism, codes[0] if len(set(codes)) == 1 else "multiple_findings", tuple(dict.fromkeys(scopes)))
                 for mechanism, (codes, scopes) in grouped.items())
