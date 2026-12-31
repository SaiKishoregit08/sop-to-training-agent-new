"""Source-bound navigation titles for an already certified shadow plan."""
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import re

from src.validation.traceability_gate import enforce_no_question_rule
from .design import _safe_text
from .design_contracts import DesignBudget
from .lesson_blueprint import section_topic
from .presentation_wire import BoundRequest, BoundResponse, PROTOCOL


TITLE_LIMIT = 75
_GENERIC = re.compile(
    r"(?:procedure|safety|important information|instructions|equipment|operation|documentation|overview|"
    r"(?:source )?instructions|requirements|general|synthetic source item\s+\d+|"
    r"(?:requirements in )?section\s+[\d.]+|slide\s+\d+)", re.I,
)
_INTERNAL = re.compile(r"\b(?:M\d{2}(?:-REQ-[\w/-]+)?|(?:OBJ|UNIT|SLIDE|VIS)-[\w/-]+|S-[a-f0-9]{24})\b")
_CONTINUATION = re.compile(r" \(Part \d+ of \d+\)$", re.I)
_NAVIGATION_WORDS = {"topic", "overview", "guide", "the", "of", "to"}
_TITLE_FORMS = {"checks": "check", "inspections": "inspection", "verifications": "verification",
                "requirements": "requirement", "restrictions": "restriction"}
_OBJECT = re.compile(
    r"(?:^|,\s*|\b(?:shall|must|may)\s+)(?:do not\s+)?"
    r"(?:inspect|verify|check|consult|record|log|attach|fit|connect|watch|observe|retain|use|"
    r"monitor|close|open|label|show|count|review|confirm|move|transfer|release|keep|mark) "
    r"(?P<subject>(?:(?!\b(?:if|when|before|after|until|while|unless|and|or|below|above|between|in|on|at|"
    r"with|to|without|within|during)\b)[\w’-]+(?:\s+|(?=[,.;]|$))){1,8})", re.I,
)
_ROLE = re.compile(r"^\s*(?P<role>(?:The )?[\w-]+(?: [\w-]+){0,6}) (?:shall|must|may)\b", re.I)


@dataclass(frozen=True)
class TitleCandidate:
    title: str
    method: str
    evidence: str


@dataclass(frozen=True)
class TitleCorrection:
    plan: object
    events: tuple[dict, ...]
    before_digest: str
    after_digest: str
    adviser_requests: int = 0


def _key(text):
    words = re.findall(r"\w+", _CONTINUATION.sub("", text).casefold())
    return " ".join(_TITLE_FORMS.get(word, word) for word in words if word not in _NAVIGATION_WORDS)


def _focus(slide):
    return slide.category, tuple(
        (p.original, p.lines, p.limits, p.exceptions, tuple((fact[1], fact[2]) for fact in p.protected_facts))
        for p in slide.points
    )


def _intentional(slide, others):
    return all(_focus(other) == _focus(slide) for other in others)


def _safe(title):
    if not title or len(title) > TITLE_LIMIT or not _safe_text(title) or _INTERNAL.search(title):
        return False
    if any(character in title for character in "\r\n"):
        return False
    try:
        enforce_no_question_rule(title)
    except ValueError:
        return False
    return True


def _generic(slide):
    title = _CONTINUATION.sub("", slide.title)
    return bool(_GENERIC.fullmatch(title))


def _candidates(slide):
    candidates = {}
    for point in slide.points:
        wording = " ".join(point.original.split())
        sentence = wording.rstrip(".")
        # Framing a verbatim subject as a topic does not change its action or qualifier.
        subject = _OBJECT.search(wording)
        role = _ROLE.match(wording)
        options = []
        if len(slide.points) == 1:
            options.append((sentence, "verbatim_instruction"))
        for match, group in ((subject, "subject"), (role, "role")):
            if match:
                label = match[group].strip()
                if label.casefold() not in {"it", "them", "this", "that", "the", "a", "an"}:
                    options.append((f"Topic: {label}", "source_subject"))
        heading = section_topic(point)
        if heading:
            options.append((heading, "source_heading"))
        for title, method in options:
            if _safe(title) and not _GENERIC.fullmatch(title):
                candidates.setdefault(title, TitleCandidate(title, method, wording))
    return tuple(candidates.values())


def _findings(slide, peers, *, certified=True):
    # The certified continuation suffix identifies a real split, even when it
    # makes the full heading slightly longer than the topic text limit.
    if slide.continuation and certified and _CONTINUATION.search(slide.title):
        topic = _CONTINUATION.sub("", slide.title)
        if _safe(topic) and not _GENERIC.fullmatch(topic):
            return ()
    findings = []
    if not certified or not _safe(slide.title):
        findings.append("unsafe_or_uncertified_title")
    if _generic(slide):
        findings.append("generic_title")
    # Verified continuation labels are already usable navigation.
    if slide.continuation and _CONTINUATION.search(slide.title):
        return tuple(findings)
    if peers and not _intentional(slide, peers):
        findings.append("repeated_title" if any(slide.title == other.title for other in peers)
                        else "near_duplicate_title")
    return tuple(findings)


def protected_digest(plan):
    """Cover all presentation fields except the learner-visible title."""
    protected = plan.model_copy(update={
        "slides": tuple(slide.model_copy(update={"title": ""}) for slide in plan.slides),
    })
    return sha256(protected.model_dump_json().encode()).hexdigest()


def _matches(slide, titles):
    return [peer for peer in titles.get(_key(slide.title), ()) if peer.id != slide.id]


def _index(slides):
    titles = {}
    for slide in slides:
        titles.setdefault(_key(slide.title), []).append(slide)
    return titles


def correct_slide_titles(plan, *, proposed_titles=None, adviser=None, budget=DesignBudget(requests=0)):
    """Correct title defects using bounded choices after plan certification."""
    proposals = proposed_titles or {}
    if set(proposals) - {slide.id for slide in plan.slides}:
        raise ValueError("Title correction includes a foreign slide")
    initial = tuple(s.model_copy(update={"title": proposals[s.id] or ""}) if s.id in proposals else s
                    for s in plan.slides)
    before = _index(initial)
    prior = _index(plan.slides)
    accepted, events, unresolved = [], [], {}
    fixed = {}
    for slide, original in zip(initial, plan.slides, strict=True):
        choices = _candidates(original)
        cert = slide.title == original.title or any(slide.title == c.title for c in choices)
        findings = _findings(slide, _matches(slide, before), certified=cert)
        if not findings:
            fixed[slide.id] = slide

    occupied = _index(fixed.values())
    for pos, (slide, original) in enumerate(zip(initial, plan.slides, strict=True)):
        choices = _candidates(original)
        cert = slide.title == original.title or any(slide.title == c.title for c in choices)
        findings = _findings(slide, _matches(slide, before), certified=cert)
        if not findings:
            accepted.append(slide)
            continue
        if slide.title != original.title and not _findings(original, _matches(original, prior)):
            choices = (TitleCandidate(original.title, "prior_certified", original.points[0].original), *choices)
        available = []
        for candidate in choices:
            changed = original.model_copy(update={"title": candidate.title})
            if not _findings(changed, _matches(changed, occupied)):
                available.append(candidate)
        distinct_headings = {c.title for c in available if c.method == "source_heading"}
        if available and not (len(distinct_headings) > 1 and all(c.method == "source_heading" for c in available)):
            picked = available[0]
            final = original.model_copy(update={"title": picked.title})
            method, evidence = picked.method, picked.evidence
        else:
            final = original
            method, evidence = "verified_fallback", original.points[0].original
            unresolved[original.id] = tuple(c for c in available if c.title != original.title)
        occupied.setdefault(_key(final.title), []).append(final)
        accepted.append(final)
        events.append(dict(slide=original.id, original_title=slide.title, corrected_title=final.title,
                           findings=findings, method=method, evidence=evidence,
                           neighbors=[s.title for s in initial[max(0,pos-1):pos+2] if s.id!=slide.id]))

    calls = 0
    # Optional request-bound arbitration is restricted to unresolved title scopes.
    # The local fallback remains available when no qualifying option exists or consent is absent.
    if adviser is not None:
        for pos, slide in enumerate(tuple(accepted)):
            if calls >= min(budget.requests, budget.repair_requests):
                break
            titles = _index(accepted)
            options = [c for c in unresolved.get(slide.id, ())
                       if not _matches(slide.model_copy(update={"title": c.title}), titles)]
            if len(options) < 2:
                continue
            lookup = {f"T{i}": option for i,option in enumerate(options,1)}
            payload = {"lesson": {"protocol": PROTOCOL, "phase": "title_repair",
                                  "source_fingerprint": plan.source_digest},
                       "blocks": {slide.id: {key: [{"title": c.title, "verified_source": c.evidence}]
                                             for key,c in lookup.items()}},
                       "repair": {slide.id: {"finding": "unresolved navigation title",
                                             "allowed_fields": ["title"]}},
                       "current_title": slide.title,
                       "verified_teaching": [point.original for point in slide.points],
                       "instructional_topic": slide.topic,
                       "neighboring_titles": [s.title for s in accepted[max(0,pos-1):pos+2] if s.id!=slide.id]}
            estimate = len(str(payload).encode())+3000
            if (estimate > budget.estimated_input or (calls+1)*budget.output_per_call > budget.max_output):
                break
            budget = budget.model_copy(update={"estimated_input":budget.estimated_input-estimate})
            calls += 1
            request = BoundRequest(payload)
            try:
                response = adviser(payload,budget.output_per_call)
            except Exception:
                events.append(dict(slide=slide.id, original_title=slide.title, corrected_title=slide.title,
                                   method="adviser_fallback", evidence="No usable scoped response"))
                continue
            if (isinstance(response, BoundResponse) and response.raw_arguments is not None
                    and response == request.decode(response.raw_arguments) and response.complete):
                picked = lookup[response.accepted[slide.id]]
                accepted[pos] = slide.model_copy(update={"title": picked.title})
                events.append(dict(slide=slide.id, original_title=slide.title, corrected_title=picked.title,
                                   method="scoped_adviser", evidence=picked.evidence))
            else:
                events.append(dict(slide=slide.id, original_title=slide.title, corrected_title=slide.title,
                                   method="adviser_fallback", evidence="Incomplete or out-of-scope title decision"))

    result = plan.model_copy(update={"slides": tuple(accepted)})
    titles = _index(result.slides)
    for slide in result.slides:
        peers = _matches(slide, titles)
        if peers and slide.continuation and _CONTINUATION.search(slide.title):
            events.append(dict(slide=slide.id, original_title=slide.title, corrected_title=slide.title,
                               method="verified_continuation", evidence="Certified parts of a shared instructional topic"))
        elif peers and _intentional(slide,peers):
            events.append(dict(slide=slide.id, original_title=slide.title, corrected_title=slide.title,
                               method="intentional_repetition", evidence="Identical verified teaching focus"))
        elif peers and not (slide.continuation and _CONTINUATION.search(slide.title)):
            events.append(dict(slide=slide.id, original_title=slide.title, corrected_title=slide.title,
                               method="unresolved_repetition", evidence="No approved title sufficiently distinguishes this scope"))
    original_digest, final_digest = protected_digest(plan), protected_digest(result)
    if original_digest != final_digest:
        raise ValueError("Title correction changed protected presentation fields")
    return TitleCorrection(result, tuple(events), original_digest, final_digest, calls)


def validate_title_correction(original, result):
    if protected_digest(original) != protected_digest(result):
        raise ValueError("Title correction changed protected presentation fields")
    for before, after in zip(original.slides, result.slides, strict=True):
        if before.title != after.title and not any(c.title == after.title for c in _candidates(before)):
            raise ValueError("Title correction used uncertified slide wording")
    baseline = correct_slide_titles(original)
    for corrected, expected in zip(result.slides, baseline.plan.slides, strict=True):
        if corrected.title == expected.title:
            continue
        unresolved = any(event["slide"] == corrected.id and event["method"] == "verified_fallback"
                         for event in baseline.events)
        if not unresolved or _findings(corrected, _matches(corrected, _index(result.slides))):
            raise ValueError("Title correction changed an accepted or uniquely resolvable title")


def title_counts(plan):
    titles = [slide.title for slide in plan.slides]
    exact = Counter(titles)
    indexed = _index(plan.slides)
    return dict(total=len(titles), unique=len(exact), exact_duplicates=len(titles)-len(exact),
                adjacent_duplicates=sum(a==b for a,b in zip(titles,titles[1:])),
                near_duplicate_variants=sum(
                    len({s.title for s in slides})-1
                    for slides in indexed.values()
                    if len(slides)>1 and not any(s.continuation for s in slides)
                ),
                generic=sum(
                    _generic(slide) or (
                        not slide.continuation and len(indexed[_key(slide.title)]) > 1
                        and not _intentional(slide, indexed[_key(slide.title)])
                        and _key(slide.title) in {_key(section_topic(p)) for p in slide.points}
                    )
                    for slide in plan.slides
                ))
