"""Source-bound whole-lesson narration for the experimental shadow adapter."""
from hashlib import sha256
from itertools import groupby
import json
import re
from types import SimpleNamespace
from typing import Literal

from pydantic import Field, model_validator

from src.core.schemas import SourceCitation
from src.prompt_engine.training_intelligence.contracts import Frozen
from src.prompt_engine.training_intelligence.correction import opposing_directive
from src.prompt_engine.training_intelligence.presentation_wire import BoundRequest, BoundResponse
from src.prompt_engine.training_intelligence.reconciliation import INJECTION
from .contracts import PronunciationEntry
from .narrator import enforce_no_question_rule
from .speech_preparation import build_speech_contexts, normalize_for_tts, verify_spoken_script


Grounding = Literal["sop_plan", "deck", "blueprint", "provided_script"]
NOTICE = "This training narration is for internal review only."
_TAG = re.compile(r"<\s*/?\s*[A-Za-z][^>]*>")
_INTERNAL = re.compile(r"\b(?:M\d{2}-REQ-[\w/-]+|(?:OBJ|UNIT|SLIDE|VIS)-[\w/-]+)\b", re.I)
_FRONTABLE = re.compile(
    r"^(?P<action>(?:Do not|Keep|Record|Inspect|Check|Verify|Monitor) [^,;.!?]+?) "
    r"(?P<relation>while|before|after|when) (?P<condition>[^,;.!?]+)\.?$", re.I
)
_COMPOUND = re.compile(r"\b(?:and|or|unless|except|if|only|until|while|before|after|when)\b", re.I)


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


class Teaching(Frozen):
    text: str = Field(min_length=1)
    citations: tuple[SourceCitation, ...] = ()
    requirement_ids: tuple[str, ...] = ()
    limits: tuple[str, ...] = ()
    exceptions: tuple[str, ...] = ()
    protected: tuple[str, ...] = ()


class SlideEvidence(Frozen):
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$")
    number: int = Field(ge=1)
    title: str
    focus: str = ""
    teaching: tuple[Teaching, ...] = Field(min_length=1)
    supplementary: tuple[str, ...] = ()


class Lesson(Frozen):
    version: Literal["1.0"] = "1.0"
    grounding: Grounding
    source_digest: str
    presentation_digest: str
    revision: str = ""
    approval: str
    title: str
    slides: tuple[SlideEvidence, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_order(self):
        numbers = [slide.number for slide in self.slides]
        if numbers != sorted(set(numbers)) or len({s.id for s in self.slides}) != len(numbers):
            raise ValueError("Narration requires unique slides in verified order")
        return self


class NarrationOptions(Frozen):
    target_seconds: int | None = Field(None, ge=10, le=900)
    locale: Literal["en-US", "en-GB"] | None = None
    speed: float = Field(1.0, ge=0.8, le=1.2)
    edits: dict[str, str] = Field(default_factory=dict)


class Segment(Frozen):
    slide_id: str
    number: int
    focus: str
    strategy: str
    selected_option: str
    text: str
    spoken: str
    script_digest: str
    speech_digest: str
    estimated_seconds: float
    timing_conflict: bool
    transition: str = ""
    pronunciation: tuple[PronunciationEntry, ...]
    requirement_ids: tuple[str, ...]
    citations: tuple[SourceCitation, ...]


class Narration(Frozen):
    version: Literal["1.0"] = "1.0"
    status: Literal["DRAFT_REVIEW_ONLY"] = "DRAFT_REVIEW_ONLY"
    lesson: Lesson
    options: NarrationOptions
    segments: tuple[Segment, ...]
    findings: tuple[dict, ...] = ()
    requests: tuple[dict, ...] = ()


class ReviewNarration(ValueError):
    pass


def _safe(text):
    if INJECTION.search(text) or _TAG.search(text) or _INTERNAL.search(text):
        raise ReviewNarration("unsafe_narration_source")
    enforce_no_question_rule(text)


def _sentence(text):
    clean = " ".join(text.split())
    return clean if clean.endswith((".", "!", "?")) else clean + "."


def _verbatim(point):
    wording = _sentence(point.text)
    # If a required qualifier is stored separately, speak it intact.
    extra = [_sentence(x) for x in (*point.limits,*point.exceptions)
             if not re.search(rf"(?<!\w){re.escape(' '.join(x.split()).rstrip('.'))}(?!\w)",wording,re.I)]
    return " ".join(dict.fromkeys([wording, *extra]))


def _front(text):
    match = _FRONTABLE.fullmatch(text)
    if not match or _COMPOUND.search(match["action"]) or _COMPOUND.search(match["condition"]):
        return text
    if " not " in match["condition"].lower() or re.search(r"\b(?:must|shall|may)\b",match["condition"],re.I):
        return text
    clause = match["action"]
    return f'{match["relation"].capitalize()} {match["condition"]}, {clause[0].lower()}{clause[1:]}.'


def _paired_checks(points):
    def shared(text):
        match = _FRONTABLE.fullmatch(text)
        if (match and match["relation"].lower() == "before"
                and re.match(r"^(?:Check|Inspect|Verify)\b",match["action"],re.I)
                and _front(text) != text):
            return match["condition"]
        return None

    for context, group in groupby(points, shared):
        same = list(group)
        if context and len(same)==2:
            actions = [_FRONTABLE.fullmatch(text)["action"] for text in same]
            spoken = [action[0].lower()+action[1:] for action in actions]
            yield f"Before {context}, {spoken[0]} and {spoken[1]}."
        else:
            yield from (_front(text) for text in same)


def certified_options(slide, *, include_notice=False):
    """Finite alternatives preserve complete clauses and their established teaching order."""
    points = tuple(dict.fromkeys(_verbatim(point) for point in slide.teaching))
    for text in points:
        _safe(text)
    original = " ".join(points)
    natural = " ".join(_paired_checks(points))
    choices = {"A": natural}
    if natural != original:
        choices["B"] = original
    # A neutral teaching transition reflects the content type without adding operational order.
    if any(p.limits for p in slide.teaching):
        choices["C"] = "Keep the stated limits and their conditions together. " + natural
    elif len(points) > 1:
        choices["C"] = "Consider each of these requirements in its stated context. " + natural
    if include_notice:
        return {key: f"{NOTICE} {text}" for key,text in choices.items()}
    return choices


def _prepare(lesson, options):
    if set(options.edits) - {slide.id for slide in lesson.slides}:
        raise ReviewNarration("foreign_edit_scope")
    source = [SimpleNamespace(id=str(i),text=point.text)
              for i,point in enumerate(p for s in lesson.slides for p in s.teaching)]
    if any(opposing_directive(unit,source) for unit in source):
        raise ReviewNarration("contradictory_narration_evidence")
    catalog, used_bridges = {}, set()
    for i,slide in enumerate(lesson.slides):
        variants = certified_options(slide,include_notice=i==0)
        # Offer a contextual bridge at a change in instructional focus. Avoid
        # repeated generic lead-ins across the deck.
        if "C" in variants:
            bridge = variants["C"].removeprefix(f"{NOTICE} ").split(". ",1)[0]
            if bridge in used_bridges:
                variants.pop("C")
            else:
                used_bridges.add(bridge)
        if slide.id in options.edits:
            edit = " ".join(options.edits[slide.id].split())
            permitted = set(variants.values())
            if i==0 and not edit.startswith(NOTICE):
                edit = f"{NOTICE} {edit}"
            if edit not in permitted:
                raise ReviewNarration("edited_script_requires_source_review")
            variants = {"EDIT":edit}
        catalog[slide.id] = variants
    contexts = build_speech_contexts({s.number:[p.text for p in s.teaching] for s in lesson.slides}, options.locale)
    return catalog, contexts


def narrate(lesson, options=NarrationOptions(), *, adviser=None, batch_size=4, repair_slots=0):
    if not 1 <= batch_size <= 8 or not 0 <= repair_slots <= 3:
        raise ValueError("Invalid narration request grouping")
    catalog, contexts = _prepare(lesson,options)
    choices = {key:next(iter(variants)) for key,variants in catalog.items()}
    findings, requests = [], []
    eligible = [slide for slide in lesson.slides if len(catalog[slide.id])>1]
    active = {s.id:s for s in lesson.slides}
    # No remote provider is constructed by this engine. The caller owns transport limits.
    def ask(slides, repair):
        payload = {
            "lesson": {"protocol":"1.4","phase":"narration_repair" if repair else "narration_draft",
                       "purpose":"Select concise, source-faithful spoken wording without adding an operational step.",
                       "source_fingerprint":lesson.source_digest,"deck_fingerprint":lesson.presentation_digest,
                       "outline":[s.focus or s.title for s in lesson.slides]},
            "blocks": {s.id:{key:[{"title":s.title,"script":text}] for key,text in catalog[s.id].items()}
                       for s in slides},
            "repair": repair,
        }
        contract = BoundRequest(payload)
        try:
            response = adviser(payload)
            if not isinstance(response,BoundResponse) or response.raw_arguments is None:
                response = contract.failure("tool_response")
            elif response != contract.decode(response.raw_arguments):
                response = contract.failure("stale_request")
        except Exception:
            response = contract.failure("tool_response")
        requests.append(dict(id=contract.id,repair=bool(repair),scopes=list(contract.options),
                             raw=response.raw_arguments,accepted=response.accepted,findings=response.findings,
                             complete=response.complete))
        return response

    if adviser:
        for i in range(0,len(eligible),batch_size):
            group = eligible[i:i+batch_size]
            response = ask(group,{})
            choices.update(response.accepted)
            missing = [s.id for s in group if s.id not in response.accepted]
            if not response.complete:
                findings.append(dict(code="incomplete_initial",slides=[s.id for s in group],
                                     findings=response.findings))
            if missing and repair_slots:
                repair_slots -= 1
                repair = {key:{"finding":"missing_or_invalid_narration","allowed_fields":["script_choice"]}
                          for key in missing}
                fixed = ask([active[key] for key in missing],repair)
                if fixed.complete:
                    choices.update(fixed.accepted)
                    findings.append(dict(code="scoped_choice_recovered",slides=missing))
                    continue
            if missing:
                findings.append(dict(code="verified_source_fallback",slides=missing))
    segments = tuple(_segment(slide,choices[slide.id],catalog[slide.id],contexts[slide.number],options)
                     for slide in lesson.slides)
    result = Narration(lesson=lesson,options=options,segments=segments,findings=tuple(findings),requests=tuple(requests))
    verify_narration(result,lesson,options)
    return result


def _segment(slide, choice, catalog, context, options):
    text = catalog[choice]
    spoken, pronunciation = normalize_for_tts(text,context)
    _safe(spoken)
    if not verify_spoken_script(text,spoken,pronunciation,context):
        raise ReviewNarration("speech_normalization_mismatch")
    duration = round(len(spoken.split())*60/(140*options.speed) + 0.25*spoken.count("."),2)
    references = {ref.model_dump_json():ref for point in slide.teaching for ref in point.citations}
    script = text.removeprefix(f"{NOTICE} ")
    transition = script.split(". ",1)[0]+"." if choice=="C" else ""
    return Segment(slide_id=slide.id,number=slide.number,focus=slide.focus or slide.title,
                   strategy="technical_control" if any(p.limits for p in slide.teaching) else "source_instruction",
                   selected_option=choice,text=text,spoken=spoken,script_digest=fingerprint(text),
                   speech_digest=fingerprint(spoken),estimated_seconds=duration,
                   timing_conflict=options.target_seconds is not None and duration>options.target_seconds,
                   transition=transition,pronunciation=tuple(pronunciation),
                   requirement_ids=tuple(dict.fromkeys(k for point in slide.teaching for k in point.requirement_ids)),
                   citations=tuple(references.values()))


def verify_narration(result, lesson, options):
    if result.lesson != lesson or result.options != options:
        raise ReviewNarration("narration_source_or_options_changed")
    catalog, contexts = _prepare(lesson,options)
    for slide,segment in zip(lesson.slides,result.segments,strict=True):
        if segment.selected_option not in catalog[slide.id]:
            raise ReviewNarration("unauthorized_narration_choice")
        expected = _segment(slide,segment.selected_option,catalog[slide.id],contexts[slide.number],options)
        if segment != expected:
            raise ReviewNarration("narration_or_speech_changed")
    if sum(segment.text.startswith(NOTICE) for segment in result.segments)!=1:
        raise ReviewNarration("shadow_narration_notice_missing_or_repeated")
