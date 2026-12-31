"""Shadow Presentation Planning Agent. No production route invokes this module."""
from collections import Counter
from hashlib import sha256
import json
import re
from time import perf_counter
from typing import Literal

from src.core.schemas import SourceCitation
from src.prompt_engine.branding_prompt import build_branding_prompt_section
from src.prompt_engine.compiler import format_page_citation
from src.validation.traceability_gate import enforce_no_question_rule
from .contracts import Frozen, Link
from .design import _prepare, _safe_text, _verify_delivery
from .design_contracts import DesignBudget, EvidenceDisposition, InstructionalPoint
from .presentation_topics import compatible, group_points, subject_title
from .lesson_blueprint import LessonBlueprint, LessonKnowledge, compact_lesson, lesson_candidates, section_topic
from .presentation_wire import BoundRequest, BoundResponse, PROTOCOL
from .presentation_titles import correct_slide_titles, validate_title_correction


Visual = Literal["text", "concept_cards", "action_walkthrough", "parameter_cards", "rule_exception",
                 "conditional_response", "warning", "responsibilities", "record_cards", "source_figure",
                 "independent_checks", "safety_and_response", "topic_cards"]
_TREATMENT = {
    "text": "Use a wide text column. Keep complete conditions beside the applicable instruction.",
    "concept_cards": "Use a concept card with the definition followed by its intact context.",
    "action_walkthrough": "Use source-listed action bands. Do not draw arrows or imply additional execution order.",
    "parameter_cards": "Use labeled parameter cards with each exact comparator, unit and applicability adjacent.",
    "rule_exception": "Use rule and exception bands. Keep the qualifying conditions visible with the rule.",
    "conditional_response": "Place the source trigger and its stated response together. Do not add branches or connectors.",
    "warning": "Use a warning band with the prohibition and any qualification visible together.",
    "responsibilities": "Use role-to-duty text rows using only the actors named in each source statement.",
    "record_cards": "Use a record card. Show only documented recording actions and named forms. Do not mock up form fields.",
    "source_figure": "Use the original cited figure only if supplied and matched to this requirement. Otherwise use the full text.",
    "independent_checks": "Place any definition above separate check cards. Give each check its own wording and citation. Use no arrows or numbered execution steps.",
    "safety_and_response": "Use separate safety panels for the scoped limit or prohibition and the source trigger with its response. Keep qualifications next to their own instructions. Do not connect the panels.",
    "topic_cards": "Give each source instruction its own aligned card. Keep technical values and named roles in their applicable cards. Do not imply order or shared conditions between cards.",
}
_STRATEGY = dict(concept_explanation="concept_cards", procedure="action_walkthrough",
                 technical_control="parameter_cards", rule_exception="rule_exception",
                 decision="conditional_response", safety="warning", responsibility="responsibilities",
                 form_walkthrough="record_cards")
_INTERNAL = re.compile(r"\b(?:M\d{2}(?:-REQ-[\w/-]+)?|(?:OBJ|UNIT|SLIDE|VIS)-[\w/-]+|S-[a-f0-9]{24})\b")
_TITLE_LIMIT = 75


class Slide(Frozen):
    id: str
    title: str
    purpose: str
    category: str
    objectives: tuple[str, ...]
    units: tuple[str, ...]
    points: tuple[InstructionalPoint, ...]
    visual: Visual
    layout: str
    emphasis: tuple[str, ...]
    relationships: tuple[Link, ...]
    citations: tuple[SourceCitation, ...]
    continuation: tuple[int, int] | None
    validation: Literal["verified"] = "verified"
    topic: str | None = None
    grouping_rationale: tuple[str, ...] = ()
    visible_words: int | None = None
    standalone_reason: str | None = None


class Choice(Frozen):
    block_id: str
    option_id: str


class Choices(Frozen):
    items: tuple[Choice, ...]


class PresentationPlan(Frozen):
    version: Literal["1.0", "1.1", "1.2", "1.3", "1.4"] = "1.1"
    mode: Literal["shadow"] = "shadow"
    source_digest: str
    instructional_digest: str
    sop_id: str
    revision: str
    watermark: str
    instructional_status: str
    branding: str
    slides: tuple[Slide, ...]
    evidence: tuple[EvidenceDisposition, ...]
    corrections: tuple[dict, ...]
    requests: tuple[dict, ...]
    knowledge: LessonKnowledge | None = None
    blueprint: LessonBlueprint | None = None


def _source_text(value):
    if not _safe_text(value) or _INTERNAL.search(value):
        raise ValueError("Unsafe or internal text in external presentation content")
    return value


def _literal(value):
    """Render source as quoted text without allowing source headings or HTML to become prompt structure."""
    return re.sub(r"([\\\x60*_<>&\[\]#!|])", r"\\\1", _source_text(value)).replace("\n", "\n> ")


def _handoff(package, settings, selection, design, grounding):
    handoff, units, spans, edges, unresolved, targets = _prepare(package, settings, selection, grounding)
    _verify_delivery(design, targets, edges)
    if (design.source_digest, design.sop_id, design.revision, design.approval_status,
        design.watermark, design.grounding) != (
        handoff.source_digest, package.document_metadata.sop_id, package.document_metadata.version,
        package.review_status.approval_status, handoff.watermark, handoff.grounding):
        raise ValueError("Presentation handoff does not match the validated SOP revision")
    coverage = {e.evidence_id: e for e in design.evidence_coverage}
    if len(coverage) != len(design.evidence_coverage) or coverage.keys() != units.keys():
        raise ValueError("Presentation handoff evidence accounting is incomplete")
    for key, source in units.items():
        row = coverage[key]
        if (row.parent_id, row.original, row.citation, row.protected, row.protected_facts,
            row.limits, row.exceptions, row.span_id) != (
                source.parent, source.text, source.citation, source.mandatory, source.facts,
                source.limits, source.exceptions, spans[key].id if key in spans else None):
            raise ValueError("Presentation evidence differs from verified source")
        if row.disposition != "teaching":
            expected = ("unresolved" if key in unresolved else "ineligible" if key in handoff.ineligible_ids
                        else "reference" if key in handoff.supporting_ids else "excluded" if key in handoff.excluded_ids
                        else "unresolved")
            if row.disposition != expected or row.unit_id is not None:
                raise ValueError("Presentation evidence disposition differs from verified source")
    return edges


def _visuals(points, strategy):
    wording = " ".join(point.original for point in points)
    kind = _STRATEGY[strategy]
    support = {
        "parameter_cards": any(p.limits or any(f[1] == "numerical_limit" for f in p.protected_facts) for p in points),
        "rule_exception": any(p.exceptions for p in points) or bool(re.search(r"\b(?:unless|except)\b", wording, re.I)),
        "conditional_response": bool(re.search(r"\b(?:if|when)\b[^.]+[,;]", wording, re.I)),
        "warning": bool(re.search(r"\b(?:never|do not|must not|shall not|prohibited)\b", wording, re.I)),
        "responsibilities": any(f[1] == "responsible_role" for p in points for f in p.protected_facts),
        "record_cards": bool(re.search(r"\b(?:record|log|register|form|sign|document)\b", wording, re.I)),
    }
    choices = [kind] if support.get(kind, True) else []
    if all(p.visual_ids for p in points):
        choices.append("source_figure")
    return (*choices, "text")


def _catalog(package, settings, design, edges, version="1.1"):
    groups = {r.req_id: r.group_label for m in package.modules for r in m.requirements}
    unit_map = {u.id: u for u in design.units}
    linked = {frozenset((e.source, e.target)) for e in edges if e.kind in {"definition", "exception"}}
    blocks = []
    prior = None
    for uid in design.learning_sequence:
        u = unit_map[uid]
        lead = u.points[0]
        heading = groups[lead.requirement_id].strip()
        named_group = bool(heading and not re.fullmatch(r"(?:section\s+)?[\d.]+", heading, re.I))
        key = (lead.module_id, heading if named_group else lead.citation.section, u.strategy)
        connected = prior and any(frozenset((a,b)) in linked
                                  for a in prior[1].points[-1].evidence_ids for b in lead.evidence_ids)
        if prior is None or (prior[0] != key and not connected):
            blocks.append([])
        blocks[-1].extend((u, p, o) for p,o in zip(u.points, u.objective_ids, strict=True))
        prior = key, u
    if version == "1.1":
        entries = [(unit_map[uid],point,objective) for uid in design.learning_sequence
                   for point,objective in zip(unit_map[uid].points,unit_map[uid].objective_ids,strict=True)]
        blocks, topics, linked = group_points(entries,groups,edges)
    limit = min(5, settings.max_requirements_per_slide)
    catalog = {}
    for i, block in enumerate(blocks, 1):
        strategy = block[0][0].strategy
        heading = groups[block[0][1].requirement_id].strip()
        if (not heading or re.fullmatch(r"(?:section\s+)?[\d.]+", heading, re.I)
                or len(heading) > _TITLE_LIMIT or not _safe_text(heading) or _INTERNAL.search(heading)):
            heading = strategy.replace("_", " ").capitalize()
        options = {}
        # The model chooses between intact consecutive chunks and certified visual treatments.
        for capacity in dict.fromkeys((limit, min(3,limit), 1)):
            chunks, current = [], []
            size = 0
            for line in block:
                point = line[1]
                weight = sum(len(s.split()) for s in (*point.lines,*point.limits,*point.exceptions))
                if current and (len(current) == capacity or size + weight > 135):
                    chunks.append(current)
                    current, size = [], 0
                current.append(line)
                size += weight
            if current:
                chunks.append(current)
            allowed = _visuals(tuple(line[1] for line in block), strategy)
            if version == "1.1":
                kinds = {topics[line[1].requirement_id].kind for line in block}
                if "preparation" in kinds and kinds <= {"preparation","concept_explanation"}:
                    allowed = ("independent_checks","text")
                elif kinds == {"warning","response"}:
                    allowed = ("safety_and_response","text")
                elif len(kinds)>1 and kinds <= {"procedure","measurement","responsibility","form_walkthrough"}:
                    allowed = ("topic_cards","text")
            for visual in allowed:
                for title in dict.fromkeys((heading, f"{heading} · {strategy.replace('_',' ')}")):
                    if len(title) > _TITLE_LIMIT:
                        continue
                    slides = []
                    for j, chunk in enumerate(chunks, 1):
                        points = tuple(v[1] for v in chunk)
                        family = visual if visual in _visuals(points,strategy) else "text"
                        evidence = {e for p in points for e in p.evidence_ids}
                        continuation = (j,len(chunks)) if len(chunks)>1 else None
                        actual_title = title
                        extra = {}
                        if version == "1.1":
                            kinds = {topics[p.requirement_id].kind for p in points}
                            if visual == "independent_checks" and "preparation" in kinds:
                                family = visual
                            if visual == "safety_and_response" and kinds == {"warning","response"}:
                                family = visual
                            if visual == "topic_cards" and len(kinds)>1:
                                family = visual
                            actual_title = subject_title(points,topics,groups[points[0].requirement_id].strip())
                            if not _safe_text(actual_title) or _INTERNAL.search(actual_title):
                                actual_title = "Source requirements"
                            if title != heading and " — " not in actual_title and len(actual_title)<48:
                                actual_title += f" — {strategy.replace('_',' ')}"
                            reasons = tuple(dict.fromkeys(reason for n,left in enumerate(points)
                                for right in points[n+1:] if (reason := compatible(
                                    left,right,topics[left.requirement_id],topics[right.requirement_id],groups,linked))))
                            words = sum(len(s.split()) for p in points for s in (*p.lines,*p.limits,*p.exceptions))
                            standalone = None
                            if len(points)==1:
                                standalone = ("Intact requirement exceeds the soft word target" if words>135 else
                                    "Critical or qualified safety instruction" if kinds & {"warning","isolated_warning"} else
                                    "Source figure requires space" if points[0].visual_ids else
                                    "Selected continuation or separate treatment" if continuation else
                                    "No compatible adjacent topic or verified prerequisite")
                            extra = dict(topic=actual_title, grouping_rationale=reasons, visible_words=words,
                                         standalone_reason=standalone)
                        slides.append(Slide(id=f"SLIDE-{i}-{j}", title=f"{actual_title} (Part {j} of {len(chunks)})" if continuation else actual_title,
                            purpose=actual_title if version=="1.1" else strategy.replace("_"," ").capitalize(), category=strategy,
                            objectives=tuple(v[2] for v in chunk), units=tuple(dict.fromkeys(v[0].id for v in chunk)),
                            points=points, visual=family, layout=_TREATMENT[family],
                            emphasis=tuple(dict.fromkeys(f[2] for p in points for f in p.protected_facts
                                                         if f[1] in {"numerical_limit","prohibition","escalation_trigger"})),
                            relationships=tuple(e for e in edges if e.source in evidence and e.target in evidence),
                            citations=tuple(SourceCitation.model_validate_json(s) for s in
                                            dict.fromkeys(p.citation.model_dump_json() for p in points)),
                            continuation=continuation, **extra))
                    choice = tuple(slides)
                    if choice not in options.values():
                        options[f"O{len(options)+1}"] = choice
        catalog[f"B{i}"] = options
    return catalog


def _choose(catalog, provider, budget, *, context=None, compact=False):
    selected = {key: next(iter(options)) for key,options in catalog.items()}
    requests, events = [], []
    if provider is None:
        return selected, (), ()
    bound = bool(context and context.get("protocol") == PROTOCOL)
    audited = bound or bool(context and context.get("protocol") == "1.3")
    spent_input = spent_output = repairs = 0

    def submit(payload):
        nonlocal spent_input, spent_output, repairs
        if context is not None:
            payload["lesson"] = context
        size = len(json.dumps(payload, ensure_ascii=False).encode()) + 3000
        repair = bool(payload["repair"])
        if (len(requests) >= budget.requests or spent_input + size > budget.estimated_input
                or spent_output + budget.output_per_call > budget.max_output
                or (repair and repairs >= budget.repair_requests)):
            return {}, "budget exhausted"
        spent_input += size
        spent_output += budget.output_per_call
        repairs += int(repair)
        record = dict(repair=repair, estimated_input=size, output_reserved=budget.output_per_call)
        if context is not None:
            record["scope"] = tuple(payload["blocks"])
            if audited:
                record["phase"] = context["phase"]
        requests.append(record)
        start = perf_counter()
        try:
            response = provider(payload,budget.output_per_call)
            if bound:
                contract = BoundRequest(payload)
                if not isinstance(response, BoundResponse) or response.request_id != contract.id:
                    return {}, "stale or invalid response contract"
                # Recheck the raw arguments independently of the provider's decoded result.
                verified = (contract.decode(response.raw_arguments) if response.raw_arguments is not None
                            else contract.failure("tool_response"))
                if response != verified:
                    return {}, "response differs from independent verification"
                record["structured_complete"] = verified.complete
                record["request_id"] = contract.id
                record["findings"] = verified.findings
                record["proposal"] = verified.accepted
                if repair and any(scope not in payload["blocks"] for scope, _ in verified.findings):
                    return {}, "out-of-scope repair response"
                return verified.accepted, None
            response = Choices.model_validate(response)
            if audited:
                record["raw_proposal"] = response.model_dump(mode="json")["items"]
            counts = Counter(item.block_id for item in response.items)
            expected = set(payload["blocks"])
            record["structured_complete"] = counts == Counter(expected)
            foreign = sorted(counts.keys() - expected)
            if foreign and (not audited or repair):
                return {}, "unrelated block in response"
            if audited:
                record["foreign_scopes"] = foreign
                record["duplicate_scopes"] = sorted(k for k in expected if counts[k] > 1)
                record["missing_scopes"] = sorted(expected - counts.keys())
            decoded = {r.block_id:r.option_id for r in response.items
                       if counts[r.block_id]==1 and r.block_id in expected}
            if context is not None:
                record["proposal"] = decoded
            return decoded, None
        except Exception as exc:
            record["error"] = type(exc).__name__
            return {}, "unusable provider response"
        finally:
            record["seconds"] = perf_counter()-start

    keys = [key for key, options in catalog.items() if not bound or len(options) > 1]
    for n in range(0,len(keys),budget.items_per_call):
        def options(key):
            if compact:
                return {i: [dict(title=s.title, visual=s.visual,
                                 members=[p.requirement_id for p in s.points],
                                 words=s.visible_words, rationale=s.grouping_rationale)
                            for s in slides] for i,slides in catalog[key].items()}
            return {i: [dict(title=s.title, purpose=s.purpose, visual=s.visual,
                             points=[p.lines for p in s.points], emphasis=s.emphasis)
                        for s in slides] for i,slides in catalog[key].items()}
        payload = {k: options(k) for k in keys[n:n+budget.items_per_call]}
        before = len(requests)
        proposals, error = submit(dict(blocks=payload,repair={}))
        record = requests[-1] if len(requests) > before else {}
        bad = {}
        valid = {}
        for key, choices in payload.items():
            if proposals.get(key) in choices:
                selected[key] = proposals[key]
                valid[key] = proposals[key]
            else:
                finding = error or "missing or unsupported option"
                if audited:
                    if key in record.get("duplicate_scopes", ()):
                        finding = "duplicate scope"
                    elif key in record.get("missing_scopes", ()):
                        finding = "missing scope"
                    elif key in proposals:
                        finding = "unsupported option"
                if bound:
                    finding = dict(record.get("findings", ())).get(key, finding)
                bad[key] = dict(finding=finding, allowed_fields=["option_id"])
        if audited and record:
            record["validation"] = dict(accepted=valid, rejected=bad,
                                        foreign=record.get("foreign_scopes", []))
        if not bad:
            continue
        repaired, failure = submit(dict(blocks={k:payload[k] for k in bad}, repair=bad))
        for key in bad:
            valid = repaired.get(key) in catalog[key]
            if valid:
                selected[key] = repaired[key]
            events.append(dict(block=key, before=proposals.get(key), correction=repaired.get(key),
                               finding=bad[key]["finding"], repair_failure=failure, accepted=selected[key],
                               mechanism="targeted_ai" if valid else "verified_fallback", revalidated=True))
    return selected, tuple(events), tuple(requests)


def _whole_catalog(package, settings, design, edges, version="1.2"):
    knowledge, variants, groups, topics, pairs = lesson_candidates(
        package,design,edges,min(5,settings.max_requirements_per_slide),section_topics=version in {"1.3", PROTOCOL})
    options, scores = {}, {}
    for chunks, cost in variants:
        slides = []
        for i,chunk in enumerate(chunks,1):
            points = tuple(row[1] for row in chunk)
            kinds = {topics[p.requirement_id].kind for p in points}
            strategy = chunk[0][0].strategy
            family = _visuals(points,strategy)[0]
            if {"warning","response"} == kinds:
                family = "safety_and_response"
            elif "preparation" in kinds and kinds <= {"preparation","concept_explanation"}:
                family = "independent_checks"
            elif len(points)>1 and kinds <= {"procedure","measurement","responsibility","form_walkthrough"}:
                family = "topic_cards"
            elif len(points)>1 and len(kinds)>1:
                family = "text"
            title = subject_title(points,topics,groups[points[0].requirement_id].strip())
            if len(points)>1 and family=="topic_cards":
                members={p.requirement_id for p in points}
                subjects={m.subject for m in knowledge.members if m.point.requirement_id in members}
                if len(subjects)==1 and "" not in subjects:
                    title=f"{next(iter(subjects)).capitalize()} checks and records"
            if not _safe_text(title) or _INTERNAL.search(title):
                title="Source instructions"
            sentences=tuple(dict.fromkeys(
                pairs[pair].witness for n,p in enumerate(points) for q in points[n+1:]
                if (pair := frozenset((p.requirement_id,q.requirement_id))) in pairs))
            if version in {"1.3", PROTOCOL} and any(s.startswith("same cited") for s in sentences):
                family = "topic_cards"
                title = section_topic(points[0])
                if len(title)>_TITLE_LIMIT or not _safe_text(title) or _INTERNAL.search(title):
                    title = "Source instructions"
            ids={e for p in points for e in p.evidence_ids}
            words=sum(len(s.split()) for p in points for s in (*p.lines,*p.limits,*p.exceptions))
            slides.append(Slide(id=f"SLIDE-{i}",title=title,purpose=title,category=strategy,
                objectives=tuple(row[2] for row in chunk),units=tuple(dict.fromkeys(row[0].id for row in chunk)),
                points=points, visual=family,layout=_TREATMENT[family],topic=title,
                emphasis=tuple(dict.fromkeys(f[2] for p in points for f in p.protected_facts
                    if f[1] in {"numerical_limit","prohibition","escalation_trigger"})),
                relationships=tuple(e for e in edges if e.source in ids and e.target in ids),
                citations=tuple(SourceCitation.model_validate_json(s) for s in
                                dict.fromkeys(p.citation.model_dump_json() for p in points)),
                continuation=None,grouping_rationale=sentences,visible_words=words,
                standalone_reason=("Intact requirement exceeds the soft word target" if words>135 else
                    "Separate safety condition or source visual" if kinds & {"warning","isolated_warning"} or points[0].visual_ids else
                    "No lower-cost certified group in this arrangement") if len(points)==1 else None))
        # Consecutive slides with the same source title form a continuation series.
        numbered=list(slides)
        start=0
        while start<len(numbered):
            end=start+1
            while end<len(numbered) and numbered[end].title==numbered[start].title:
                end+=1
            if end-start>1:
                for j in range(start,end):
                    number,count=j-start+1,end-start
                    numbered[j]=numbered[j].model_copy(update={
                        "title":f"{numbered[j].title} (Part {number} of {count})",
                        "continuation":(number,count)})
            start=end
        if tuple(numbered) not in options.values():
            key=f"O{len(options)+1}"
            options[key]=tuple(numbered)
            scores[key]=cost
    return options,scores,knowledge


def _blueprint(key, slides, scores):
    return LessonBlueprint(option_id=key,topics=tuple(s.topic for s in slides),
        membership=tuple(tuple(p.requirement_id for p in s.points) for s in slides),
        rationale=f"Certified whole-lesson partition with density and witness cost {scores[key]:.1f}.")


def _layouts(slides, version="1.2"):
    """Only the local visual treatment can be changed after the global partition."""
    options = {s.id:{"O1":(s,), **({"O2":(s.model_copy(update={"visual":"text","layout":_TREATMENT["text"]}),)}
                                 if s.visual!="text" else {})} for s in slides}
    if version in {"1.3", PROTOCOL}:
        for slide in slides:
            title = section_topic(slide.points[0])
            if (title and len(title)<=_TITLE_LIMIT and title!=slide.title and slide.continuation is None
                    and all(section_topic(point)==title for point in slide.points)
                    and _safe_text(title) and not _INTERNAL.search(title)):
                options[slide.id]["O3"] = (slide.model_copy(update={"title":title}),)
    return options


def _remaining(budget, requests):
    return budget.model_copy(update={
        "requests":budget.requests-len(requests),
        "estimated_input":budget.estimated_input-sum(r["estimated_input"] for r in requests),
        "max_output":budget.max_output-sum(r["output_reserved"] for r in requests),
        "repair_requests":budget.repair_requests-sum(r["repair"] for r in requests),
    })


def plan_presentation(package, settings, selection, design, *, grounding=None, provider=None,
                      budget=DesignBudget(), branding=None, logo=None, version="1.1"):
    edges = _handoff(package, settings, selection, design, grounding)
    if not design.units:
        raise ValueError("No verified instructional content is available")
    knowledge = blueprint = None
    if version in {"1.2", "1.3", PROTOCOL}:
        options,scores,knowledge = _whole_catalog(package,settings,design,edges,version)
        overview = compact_lesson(knowledge)
        global_context = dict(overview,phase="global_blueprint")
        if version in {"1.3", PROTOCOL}:
            overview["protocol"] = version
            if version == PROTOCOL:
                overview["source_fingerprint"] = design.source_digest
                overview["instructional_fingerprint"] = sha256(design.model_dump_json().encode()).hexdigest()
                global_context.update(overview)
            global_context.update(protocol=version, inventory=[
                dict(key=m.point.requirement_id,section=m.point.citation.section,unit=m.unit_id,
                     evidence=m.point.lines,limits=m.point.limits,exceptions=m.point.exceptions)
                for m in knowledge.members
            ])
            global_context["relationships"] = [e.model_dump(mode="json") for e in knowledge.relationships
                                               if e.kind in {"definition", "exception", "prerequisite",
                                                             "before", "after", "sequence", "concurrent"}]
        choice,events,requests = _choose({"LESSON":options},provider,budget,
                                         context=global_context,compact=True)
        key=choice["LESSON"]
        blueprint=_blueprint(key,options[key],scores)
        layouts=_layouts(options[key],version)
        chosen,fixes,calls=_choose(layouts,provider,_remaining(budget,requests),
            context=dict(overview,phase="topic_layout" if version in {"1.3", PROTOCOL} else "layout",
                         blueprint=key,topics=blueprint.topics[:40]))
        slides=tuple(layouts[k][v][0] for k,v in chosen.items())
        events+=fixes
        requests+=calls
    else:
        catalog = _catalog(package, settings, design, edges, version)
        choices, events, requests = _choose(catalog, provider, budget)
        slides=tuple(s for k,v in choices.items() for s in catalog[k][v])
    watermark = design.watermark or "INTERNAL REVIEW / SHADOW EVALUATION"
    brand = (build_branding_prompt_section(branding, package.document_metadata, logo=logo,
                                           watermark_required=True).markdown if branding is not None else "")
    return PresentationPlan(version=version, source_digest=design.source_digest,
        instructional_digest=sha256(design.model_dump_json().encode()).hexdigest(),
        sop_id=design.sop_id, revision=design.revision, watermark=watermark, instructional_status=design.status,
        branding=brand, slides=slides, evidence=design.evidence_coverage, corrections=events, requests=requests,
        knowledge=knowledge,blueprint=blueprint)


def _validate_plan(package, settings, selection, design, plan, grounding, branding, logo):
    edges = _handoff(package, settings, selection, design, grounding)
    expected = plan_presentation(package, settings, selection, design, grounding=grounding, branding=branding, logo=logo,
                                 version=plan.version)
    if plan.model_copy(update={"slides": expected.slides, "corrections": (), "requests": (),
                               "blueprint":expected.blueprint}) != expected:
        raise ValueError("Presentation plan metadata or branding differs from verified input")
    if plan.version in {"1.2", "1.3", PROTOCOL}:
        options,scores,_=_whole_catalog(package,settings,design,edges,plan.version)
        key=plan.blueprint.option_id if plan.blueprint else ""
        if key not in options or plan.blueprint!=_blueprint(key,options[key],scores):
            raise ValueError("Unsupported whole-lesson blueprint")
        catalog=_layouts(options[key],plan.version)
    else:
        if plan.blueprint is not None:
            raise ValueError("Legacy presentation cannot contain a lesson blueprint")
        catalog = _catalog(package, settings, design, edges, plan.version)
    rest = plan.slides
    for options in catalog.values():
        match = next((slides for slides in options.values() if rest[:len(slides)] == slides), None)
        if match is None:
            raise ValueError("Slide plan is not a certified complete arrangement")
        rest = rest[len(match):]
    if rest:
        raise ValueError("Unexpected additional slides")
    points = [point for slide in plan.slides for point in slide.points]
    expected_ids = Counter(p.requirement_id for u in design.units for p in u.points)
    if Counter(p.requirement_id for p in points) != expected_ids:
        raise ValueError("Slide plan loses or duplicates verified teaching")
    positions = {e: i for i,p in enumerate(points) for e in p.evidence_ids}
    if plan.version!="1.0" and any(e.kind=="definition" and e.source in positions and e.target in positions
                                   and positions[e.target] > positions[e.source] for e in edges):
        raise ValueError("Source definition appears after the dependent instruction")


def _render(package, plan, design, interactive):
    metadata = package.document_metadata
    lines = ["# PowerPoint training generation prompt", "",
             f"**Training purpose**  \n> {_literal(metadata.title)}",
             f"**Source revision**  \n> {_literal(plan.revision)}",
             f"**Watermark on every slide**  \n> {_literal(plan.watermark)}",
             f"Generate exactly {len(plan.slides)} slides in the order below.",
             "Use a readable corporate style, clear spacing and a consistent citation footer.",
             "Keep all written requirements, qualifiers, exceptions and values. Never infer new steps or draw unsupported relationships."]
    roles = tuple(dict.fromkeys(a for o in design.objectives for a in o.audience))
    if roles:
        lines.append("**Source-supported audience**  \n> " + _literal(", ".join(roles)))
    if plan.version=="1.1":
        lines.extend([f"**Document approval**  \n> {_literal(design.approval_status)}",
                      "Use consistent 16:9 dimensions. Keep layout and generator directions out of visible teaching.",
                      "**Course objectives for planning**"])
        lines.extend(f"> {_literal(o.verb)} — {_literal(o.focus)}" for o in design.objectives)
    if plan.version in {"1.2", "1.3", PROTOCOL}:
        lines.extend([f"**Document approval**  \n> {_literal(design.approval_status)}",
                      "Use consistent 16:9 dimensions. Slide numbers establish teaching order only. "
                      "Use each learning verb with its source content. Render only the specified teaching text and citations. "
                      "Keep generator directions out of the visible slide. Align content blocks with their citations."])
    if plan.branding:
        lines.extend(["", plan.branding])
    if interactive:
        lines.append("Use Previous, Next and Home navigation if supported. Keep all verified content visible in static mode. "
                     "Navigation only changes viewing order and has no scoring, response collection or simulated operational effects.")
    for i,slide in enumerate(plan.slides,1):
        if plan.version in {"1.2", "1.3", PROTOCOL}:
            verbs={o.id:o.verb for o in design.objectives}
            slides_verbs=", ".join(dict.fromkeys(verbs[o] for o in slide.objectives))
            lines.extend(["---", f"### Slide {i} — {_literal(slide.title)}",
                          f"**Learning focus**  \n> {_literal(slides_verbs)} the cited content.",
                          f"**Layout and visual treatment**  \n> {_literal(slide.layout)}",
                          "**Verified content**"])
        else:
            lines.extend(["","---","", f"### Slide {i} — {_literal(slide.title)}",
                      f"**Purpose**  \n> {_literal(slide.purpose)}",
                      f"**Layout and visual treatment**  \n> {_literal(slide.layout)}",
                      ("**Hierarchy**  \n> Use a brief title and align each teaching block with its own citation."
                       if plan.version=="1.1" else
                       "**Hierarchy**  \n> Put the title first, teaching wording in the main area, and citations in a clear footer."),
                      "**Verified content**"])
        for point in slide.points:
            for s in point.lines:
                lines.append(f"> {_literal(s)}")
            for field, items in (("Exact limits",point.limits),("Exceptions",point.exceptions)):
                for item in items:
                    lines.append(f"> {field}: {_literal(item)}")
            lines.extend([f"> Source: {_literal(point.citation.section)} · {format_page_citation(point.citation)}", ""])
        if slide.emphasis:
            lines.append("> Emphasize within the applicable wording: " + _literal(", ".join(slide.emphasis)))
        if interactive and slide.visual in {"concept_cards", "record_cards", "source_figure", "rule_exception"}:
            lines.append("Optional interaction: open a read-only detail panel with the same verified wording and citations. "
                         "Include a close control and keep this slide fully readable without the panel.")
    references = [e for e in plan.evidence if e.disposition=="reference"]
    if references:
        lines.extend(["", "## Supporting references for source lookup only", "Keep these as reference notes outside the required slide count."])
        for e in references:
            lines.append(f"> {_literal(e.original)} · {_literal(e.citation)}")
    return "\n\n".join(lines).strip()+"\n"


def validate_external_prompt(text, package, settings, selection, design, plan, *, grounding=None,
                             branding=None, logo=None, interactive=False, title_plan=None):
    _validate_plan(package,settings,selection,design,plan,grounding,branding,logo)
    if title_plan is not None:
        validate_title_correction(plan,title_plan)
        plan = title_plan
    enforce_no_question_rule(text)
    if _INTERNAL.search(text) or text != _render(package,plan,design,interactive):
        raise ValueError("External prompt differs from verified presentation instructions or exposes internal IDs")
    if plan.version != "1.0":
        sections = re.split(r"(?m)^### Slide \d+ — ",text)[1:]
        if len(sections)!=len(plan.slides):
            raise ValueError("External prompt slide count differs from plan")
        for section,slide in zip(sections,plan.slides,strict=True):
            visible = section.split("**Verified content**",1)[1].split("## Supporting references",1)[0]
            for point in slide.points:
                required = [f"> {_literal(line)}" for line in point.lines]
                required += [f"> {label}: {_literal(item)}" for label,items in
                             (("Exact limits",point.limits),("Exceptions",point.exceptions)) for item in items]
                required.append(f"> Source: {_literal(point.citation.section)} · {format_page_citation(point.citation)}")
                if any(line not in visible for line in required):
                    raise ValueError("Verified teaching or citation missing from final prompt")


def compile_presentation(package, settings, selection, design, plan, *, grounding=None,
                         branding=None, logo=None, interactive=False, optimize_titles=False, title_plan=None):
    _validate_plan(package,settings,selection,design,plan,grounding,branding,logo)
    if title_plan is None and optimize_titles:
        title_plan = correct_slide_titles(plan).plan
    output = _render(package,title_plan if title_plan is not None else plan,design,interactive)
    validate_external_prompt(output,package,settings,selection,design,plan,grounding=grounding,
                             branding=branding,logo=logo,interactive=interactive,title_plan=title_plan)
    return output
