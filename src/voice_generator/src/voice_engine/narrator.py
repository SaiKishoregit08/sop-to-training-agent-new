"""Instructor-style narration generation, optional LLM authoring, and edit revalidation."""

from __future__ import annotations

from collections import Counter, defaultdict
from contextvars import ContextVar
from dataclasses import dataclass, replace
import json
import os
import re
from time import perf_counter
from threading import Event
from typing import Any, TypeVar
from urllib.parse import urlsplit

from ..core.config import Settings
from ..core.schemas import IntermediateJSONPackage, RequirementItem, SourceCitation, StrictContractModel
from .blueprint import (
    DRAFT_WATERMARK_BANNER,
    VoiceEligibilityError,
    flatten_external_content,
)
from .contracts import (
    BlueprintElement,
    BlueprintSlide,
    ExternalBlueprintElement,
    ExternalSlideBlueprint,
    NarrationAuthorshipMode,
    NarrationGranularity,
    NarrationInputRequest,
    PlainTextVoiceRequest,
    PresenterNarrationPlan,
    PresenterStyle,
    PronunciationEntry,
    SlideBlueprint,
    VoiceValidationIssue,
)
from .pronunciation import normalize_for_tts
from .speech_preparation import SpeechContext, build_speech_contexts

_PROHIBITED_QUESTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("quiz keyword", re.compile(r"\bquiz(?:zes)?\b", re.IGNORECASE)),
    ("knowledge check", re.compile(r"\bknowledge\s+check(?:s)?\b", re.IGNORECASE)),
    ("poll keyword", re.compile(r"\bpoll(?:s|ing)?\b", re.IGNORECASE)),
    ("multiple choice", re.compile(r"\bmultiple[\s-]+choice\b", re.IGNORECASE)),
    ("reflection question", re.compile(r"\breflection\s+question(?:s)?\b", re.IGNORECASE)),
    ("q&a test", re.compile(r"\bq\s*&\s*a\s+test(?:s)?\b", re.IGNORECASE)),
    ("assessment slide", re.compile(r"\bassessment\s+slide(?:s)?\b", re.IGNORECASE)),
    ("assessment content", re.compile(r"\bassessment\s+content\b|\banswer\s+key\b", re.IGNORECASE)),
    ("check your understanding", re.compile(r"\bcheck\s+your\s+understanding\b", re.IGNORECASE)),
    ("true/false prompt", re.compile(r"\btrue\s*(?:/|or)\s*false\b", re.IGNORECASE)),
)


class VoiceGateError(ValueError):
    """Raised when voice narration violates the GxP No-Question Rule or edit integrity gate."""


class VoiceNarrationProviderError(RuntimeError):
    """Raised when the authorized narration provider cannot return a usable script."""

    code = "PROVIDER_FAILURE"


class VoiceNarrationConfigurationError(VoiceNarrationProviderError):
    code = "PROVIDER_CONFIGURATION"


class VoiceNarrationTimeoutError(VoiceNarrationProviderError):
    code = "PROVIDER_TIMEOUT"


class VoiceNarrationRateLimitError(VoiceNarrationProviderError):
    code = "PROVIDER_RATE_LIMIT"


class VoiceNarrationServiceError(VoiceNarrationProviderError):
    code = "PROVIDER_UNAVAILABLE"


class VoiceNarrationRequestError(VoiceNarrationProviderError):
    code = "PROVIDER_REQUEST_REJECTED"


class VoiceNarrationBudgetError(VoiceNarrationTimeoutError):
    code = "SLIDE_TIME_BUDGET"


class VoiceNarrationCancelled(VoiceNarrationProviderError):
    code = "NARRATION_CANCELLED"


class VoiceNarrationResponseError(VoiceNarrationProviderError):
    """The provider replied but its response did not conform to the requested schema."""

    code = "INVALID_STRUCTURED_RESPONSE"


# Only successful responses with provider-reported usage contribute to the slide total.
narration_token_usage: ContextVar[list[int] | None] = ContextVar("narration_token_usage", default=None)
narration_stage_usage: ContextVar[list[tuple[str, int | None, int | None]] | None] = ContextVar(
    "narration_stage_usage", default=None,
)
narration_http_budget: ContextVar[tuple[float, list[int]] | None] = ContextVar("narration_http_budget", default=None)
narration_cancellation: ContextVar[Event | None] = ContextVar("narration_cancellation", default=None)


def check_narration_cancellation() -> None:
    if (cancelled := narration_cancellation.get()) is not None and cancelled.is_set():
        raise VoiceNarrationCancelled("Narration generation was cancelled.")


def validate_narration_provider(settings: Settings) -> None:
    if settings.llm_provider.lower() == "azure" and not settings.llm_base_url:
        raise VoiceNarrationConfigurationError("Set LLM_BASE_URL to the Azure narration endpoint.")
    if settings.llm_base_url:
        try:
            endpoint = urlsplit(settings.llm_base_url)
            if endpoint.scheme in {"https", "http"} and endpoint.hostname:
                return
        except ValueError:
            pass
        raise VoiceNarrationConfigurationError("Check the configured narration provider URL.")


AUDIBLE_DRAFT_NOTICE = "Notice: This SOP training material is not approved and is for internal review only."


def enforce_no_question_rule(text: str) -> None:
    """Reject quiz, poll, knowledge-check, or interrogative learner assessment patterns."""
    for label, pattern in _PROHIBITED_QUESTION_PATTERNS:
        if pattern.search(text):
            raise VoiceGateError(
                f"No-Question Rule violation: prohibited {label} detected in voice narration."
            )
    if "?" in text:
        raise VoiceGateError(
            "No-Question Rule violation: interrogative '?' detected in voice narration."
        )

_NUMERIC_TOKEN_RE = re.compile(
    r"[+\-−±]?\d+(?:\.\d+)?(?:\s*(?:%|°\s*[CFK]|"
    r"(?:mmHg|kPa|MPa|psi|mbar|bar|µg|mcg|mg|kg|g|mL|L|mm|cm|"
    r"rpm|minutes?|seconds?|hours?|days?|min|sec|hrs?)\b))?",
    re.IGNORECASE,
)

_INSTRUCTOR_SYSTEM_PROMPT = """You are a senior GxP pharmaceutical trainer writing clear, instructor-style spoken narration for one training slide element.
Use ONLY the supplied content, limits, exceptions, and source references.
Never add facts, equipment, steps, or visual details that were not supplied.
Preserve every number, decimal, range, tolerance, measurement unit, safety precaution, and exception verbatim.
Never ask questions, quizzes, polls, or knowledge checks.
Return concise, natural spoken trainer narration."""


class _LLMInstructorNarration(StrictContractModel):
    spoken_script: str


NarrationResponse = TypeVar("NarrationResponse", bound=StrictContractModel)


@dataclass(frozen=True)
class NarrationDraft:
    """Unsynthesized narration segment ready for TTS synthesis."""

    segment_id: str
    slide_id: str
    slide_number: int
    granularity: NarrationGranularity
    target_element_id: str | None
    script_raw: str
    script_spoken: str
    req_ids: list[str]
    source_citations: list[SourceCitation]
    pronunciation_entries: list[PronunciationEntry]
    source_content_for_validation: str = ""
    presenter_plan: PresenterNarrationPlan | None = None
    instructor_review: str | None = None
    speech_context: SpeechContext = SpeechContext()


def _ensure_sentence(text: str) -> str:
    cleaned = " ".join(text.split()).strip()
    if not cleaned:
        return ""
    return cleaned if cleaned[-1] in ".!?" else f"{cleaned}."


def _requirement_lookup(package: IntermediateJSONPackage) -> dict[str, RequirementItem]:
    return {
        req.req_id: req
        for module in package.modules
        for req in module.requirements
    }


def _dedupe_citations(citations: list[SourceCitation]) -> list[SourceCitation]:
    seen: set[tuple[str, int, int | None]] = set()
    unique: list[SourceCitation] = []
    for item in citations:
        key = (item.section, item.page, item.page_end)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _extract_numeric_tokens(text: str) -> list[str]:
    return [m.group(0).strip() for m in _NUMERIC_TOKEN_RE.finditer(text) if any(ch.isdigit() for ch in m.group(0))]


def revalidate_edited_narration(
    original_raw: str,
    edited_raw: str,
    *,
    is_sop_training: bool = True,
    segment_id: str | None = None,
) -> tuple[bool, list[VoiceValidationIssue]]:
    """Revalidate user-edited narration for No-Question Rule and numeric/limit preservation."""
    issues: list[VoiceValidationIssue] = []
    cleaned = " ".join(edited_raw.split()).strip()
    if not cleaned:
        issues.append(
            VoiceValidationIssue(
                code="EMPTY_EDITED_NARRATION",
                severity="error",
                segment_id=segment_id,
                message="Edited narration text cannot be empty.",
            )
        )
        return False, issues

    try:
        enforce_no_question_rule(cleaned)
    except VoiceGateError as exc:
        issues.append(
            VoiceValidationIssue(
                code="NO_QUESTION_RULE_VIOLATION",
                severity="error",
                segment_id=segment_id,
                message=str(exc),
            )
        )
        return False, issues

    if AUDIBLE_DRAFT_NOTICE in original_raw and AUDIBLE_DRAFT_NOTICE not in cleaned:
        return False, [VoiceValidationIssue(
            code="DRAFT_NOTICE_REMOVED",
            severity="error",
            segment_id=segment_id,
            message="Keep the audible internal-review notice in draft narration.",
        )]
    if is_sop_training and original_raw.strip():
        required_nums = Counter(_extract_numeric_tokens(original_raw))
        edited_nums = Counter(_extract_numeric_tokens(cleaned))
        if required_nums != edited_nums:
            issues.append(
                VoiceValidationIssue(
                    code="EDITED_NUMERIC_DRIFT",
                    severity="error",
                    segment_id=segment_id,
                    message=(
                        "Edited SOP narration must retain the same numeric values and units."
                    ),
                )
            )
            return False, issues
    return True, issues


def _instructor_phrase_for_external_element(
    el: ExternalBlueprintElement,
    step_index: int,
    watermark: str,
    ext: ExternalSlideBlueprint,
) -> str:
    etype = el.element_type
    body = flatten_external_content(el.content)
    draft_prefix = (
        f"{AUDIBLE_DRAFT_NOTICE} "
        if watermark == DRAFT_WATERMARK_BANNER
        else ""
    )

    if etype == "title":
        intro = f"Welcome to this training on {ext.title}."
        if body and body.lower() not in intro.lower():
            intro = f"{intro} {_ensure_sentence(body)}"
        return f"{draft_prefix}{intro}".strip()

    if etype in ("image", "diagram", "visual"):
        desc = (el.visual_description or el.caption or "").strip()
        if desc and body and desc not in body:
            combined = f"{desc}. {body}"
        else:
            combined = desc or body
        return _ensure_sentence(combined)

    if not body:
        return ""

    if etype in ("safety_warning", "warning"):
        return f"Safety precaution: {_ensure_sentence(body)} Follow all stated safeguards before proceeding."
    if etype == "checklist":
        return f"Before proceeding, complete this readiness check: {_ensure_sentence(body)}"
    if etype in ("procedure_step", "flow_step"):
        return f"Step {step_index}: {_ensure_sentence(body)}"
    if etype == "flowchart":
        return f"Follow this process decision flow: {_ensure_sentence(body)}"
    if etype in ("table", "table_row"):
        return f"Specification entry: {_ensure_sentence(body)}"
    if etype == "timeline_sla":
        return f"Required timing schedule: {_ensure_sentence(body)}"
    if etype in ("bullet", "bullets"):
        return f"Key training point: {_ensure_sentence(body)}"
    if etype == "annexure":
        return f"Reference form: {_ensure_sentence(body)}"
    if etype == "recap":
        return f"Key recap: {_ensure_sentence(body)}"
    return _ensure_sentence(body)


def _llm_rewrite_instructor_script(
    raw_fallback: str,
    slide_title: str,
    element_type: str,
    source_refs: list[str],
    settings: Settings,
) -> str:
    payload = {
        "slide_title": slide_title,
        "element_type": element_type,
        "source_content": raw_fallback,
        "source_references": source_refs,
    }
    rewritten = request_instructor_script(settings, _INSTRUCTOR_SYSTEM_PROMPT, payload)
    ok, _ = revalidate_edited_narration(raw_fallback, rewritten, is_sop_training=True)
    return rewritten if ok else raw_fallback


def request_instructor_script(settings: Settings, instructions: str, payload: dict[str, Any]) -> str:
    """Request one structured spoken script from the configured provider."""
    draft = request_narration_json(
        settings, instructions + ' Return JSON with a "spoken_script" field.', payload, _LLMInstructorNarration,
    )
    return " ".join(draft.spoken_script.split()).strip()


def request_narration_json(
    settings: Settings, instructions: str, payload: dict[str, Any], response_model: type[NarrationResponse],
) -> NarrationResponse:
    """Request and validate one JSON response using the configured narration model."""
    from openai import APIConnectionError, APIStatusError, APITimeoutError, AzureOpenAI, DefaultHttpxClient, OpenAI, OpenAIError
    from pydantic import ValidationError

    validate_narration_provider(settings)
    check_narration_cancellation()
    transport = {}
    timeout = 60
    if budget := narration_http_budget.get():
        deadline, attempts = budget
        remaining = deadline - perf_counter()
        if remaining <= 5:
            raise VoiceNarrationBudgetError("The slide reached its narration time budget.")

        def record_attempt(request):
            check_narration_cancellation()
            if perf_counter() >= deadline:
                raise VoiceNarrationBudgetError("The slide reached its narration time budget.")
            attempts.append(1)

        timeout = min(60, (remaining - 5) / 3)
        transport = {"http_client": DefaultHttpxClient(event_hooks={"request": [record_attempt]}), "max_retries": 2}
    if settings.llm_provider.lower() == "azure":
        client = AzureOpenAI(
            api_key=settings.llm_api_key,
            azure_endpoint=settings.llm_base_url,
            api_version=os.getenv("LLM_API_VERSION", "2024-10-21"),
            timeout=timeout, **transport,
        )
    else:
        client = OpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url, timeout=timeout, **transport)
    try:
        with client:
            reply = client.chat.completions.create(
                model=settings.narration_model,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": f"{instructions}\nReturn an object matching this JSON Schema exactly. "
                                                   f"{json.dumps(response_model.model_json_schema(), ensure_ascii=False)}"},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
            )
        if (usage := narration_token_usage.get()) is not None and (reported := getattr(reply, "usage", None)) is not None:
            usage.append(reported.total_tokens)
            if (stage_usage := narration_stage_usage.get()) is not None:
                stage_usage.append((response_model.__name__, getattr(reported, "prompt_tokens", None),
                                    getattr(reported, "completion_tokens", None)))
        choice = reply.choices[0]
        if choice.finish_reason == "length":
            raise VoiceNarrationResponseError("The narration model reached its output token limit before completing the response.")
        return response_model.model_validate_json(choice.message.content or "")
    except APITimeoutError as exc:
        raise VoiceNarrationTimeoutError("The narration model timed out.") from exc
    except APIConnectionError as exc:
        check_narration_cancellation()
        raise VoiceNarrationServiceError("The server could not reach the configured narration model.") from exc
    except APIStatusError as exc:
        message = {
            401: "The narration provider rejected the credentials. Check LLM_API_KEY.",
            403: "The narration provider denied access to this model.",
            404: "The narration provider could not find the configured model. Check the model ID and LLM_BASE_URL.",
            429: "The narration provider rate-limited the request. Try again after the limit resets.",
        }.get(exc.status_code, "The narration provider could not complete the request.")
        if exc.status_code in {401, 403, 404}:
            error = VoiceNarrationConfigurationError
        elif exc.status_code == 429:
            error = VoiceNarrationRateLimitError
        elif exc.status_code >= 500:
            error = VoiceNarrationServiceError
        else:
            error = VoiceNarrationRequestError
        raise error(message) from exc
    except (ValidationError, IndexError) as exc:
        raise VoiceNarrationResponseError("The narration model returned an invalid structured response.") from exc
    except OpenAIError as exc:
        raise VoiceNarrationProviderError("The configured narration model did not return a usable script.") from exc


def build_narration_for_plain_text(request: PlainTextVoiceRequest, *, locale: str | None = None) -> list[NarrationDraft]:
    """Mode A — Prepare demonstration narration draft from plain text."""
    raw = " ".join(request.text.split()).strip()
    enforce_no_question_rule(raw)
    context = SpeechContext(locale)
    spoken, entries = normalize_for_tts(raw, context)
    enforce_no_question_rule(spoken)
    return [
        NarrationDraft(
            segment_id="seg-001-01",
            slide_id="demo-slide-001",
            slide_number=1,
            granularity="slide",
            target_element_id=None,
            script_raw=raw,
            script_spoken=spoken,
            req_ids=[],
            source_citations=[],
            pronunciation_entries=entries,
            speech_context=context,
            source_content_for_validation=raw,
        )
    ]


def build_narration_for_input_segments(request: NarrationInputRequest, *, locale: str | None = None) -> list[NarrationDraft]:
    """Mode B — Build ordered narration drafts from structured Narration JSON segments."""
    if request.is_training_sop:
        status = request.approval_status or "UNKNOWN"
        if status != "APPROVED" and not request.allow_unapproved_draft_review:
            raise VoiceEligibilityError(
                f"SOP Narration JSON blocked (fail-closed): approval_status is '{status}'."
            )

    ordered = sorted(
        request.segments,
        key=lambda seg: (seg.slide_id or "", seg.reading_order, seg.segment_id),
    )
    slide_index_map: dict[str, int] = {}
    slide_texts: dict[int, list[str]] = defaultdict(list)
    for seg in ordered:
        sid = seg.slide_id or "slide-001"
        number = slide_index_map.setdefault(sid, len(slide_index_map) + 1)
        slide_texts[number].append(seg.text)
    speech_contexts = build_speech_contexts(slide_texts, locale)
    drafts: list[NarrationDraft] = []

    for seg in ordered:
        sid = seg.slide_id or "slide-001"
        context = speech_contexts[slide_index_map[sid]]
        raw = " ".join(seg.text.split()).strip()
        if (
            request.is_training_sop
            and request.approval_status != "APPROVED"
            and request.allow_unapproved_draft_review
            and len(drafts) == 0
        ):
            raw = f"{AUDIBLE_DRAFT_NOTICE} {raw}"
        enforce_no_question_rule(raw)
        spoken, entries = normalize_for_tts(raw, context)
        enforce_no_question_rule(spoken)
        drafts.append(
            NarrationDraft(
                segment_id=seg.segment_id,
                slide_id=sid,
                slide_number=slide_index_map[sid],
                granularity="element" if seg.element_id else "slide",
                target_element_id=seg.element_id,
                script_raw=raw,
                script_spoken=spoken,
                req_ids=list(dict.fromkeys(seg.req_ids)),
                source_citations=[ref.to_source_citation() for ref in seg.source_refs],
                pronunciation_entries=entries,
                speech_context=context,
                source_content_for_validation=raw,
            )
        )
    return drafts


def build_narration_for_external_blueprint(
    ext: ExternalSlideBlueprint,
    normalized: SlideBlueprint,
    *,
    granularity: NarrationGranularity = "element",
    narration_mode: NarrationAuthorshipMode = "deterministic",
    allow_external_llm: bool = False,
    settings: Settings | None = None,
    slide_id: str | None = None,
    edited_scripts: dict[str, str] | None = None,
    presenter_style: PresenterStyle = "presenter",
    target_duration_seconds: int | None = None,
    instructor_reviews: dict[str, str] | None = None,
    review_confirmed: bool = False,
) -> tuple[list[NarrationDraft], list[VoiceValidationIssue], bool]:
    """Mode C — Generate instructor-style narration drafts from an ExternalSlideBlueprint."""
    if granularity == "slide":
        from .blueprint_presenter import build_blueprint_presenter

        return build_blueprint_presenter(
            ext, normalized, settings or Settings(), slide_id=slide_id, narration_mode=narration_mode,
            allow_external_llm=allow_external_llm, style=presenter_style, target_duration=target_duration_seconds,
            edits=edited_scripts or {}, reviews=instructor_reviews or {}, approved=review_confirmed,
        )
    if narration_mode == "llm":
        if not allow_external_llm:
            raise ValueError(
                "External LLM narration requires explicit allow_external_llm=True authorization."
            )
        if settings is None or not settings.llm_api_key.strip():
            raise ValueError("LLM narration mode requires a configured LLM_API_KEY.")

    ext_slides_by_id = {s.slide_id: s for s in ext.slides}
    edits = edited_scripts or {}
    drafts: list[NarrationDraft] = []
    issues: list[VoiceValidationIssue] = []
    revalidated_ok = True

    target_slides = [
        s for s in normalized.slides if slide_id is None or s.slide_id == slide_id
    ]
    if slide_id is not None and not target_slides:
        raise ValueError(f"Slide ID '{slide_id}' was not found in the supplied SlideBlueprint.")

    speech_contexts = build_speech_contexts({
        slide.slide_number: [slide.slide_title, *(element.text for element in slide.elements)]
        for slide in normalized.slides
    }, settings.tts_pronunciation_locale if settings is not None else None)
    for norm_slide in target_slides:
        context = speech_contexts[norm_slide.slide_number]
        ext_slide = ext_slides_by_id[norm_slide.slide_id]
        ext_els = {el.element_id: el for el in ext_slide.elements}

        for idx, norm_el in enumerate(norm_slide.elements, start=1):
            ext_el = ext_els[norm_el.element_id]
            seg_id = f"seg-{norm_slide.slide_number:03d}-{idx:02d}"
            base_raw = _instructor_phrase_for_external_element(ext_el, idx, normalized.watermark_banner, ext)
            if not base_raw:
                continue
            if idx == 1 and (ext_slide.slide_role or "").lower() != "title":
                slide_intro = _ensure_sentence(norm_slide.slide_title.split(" (Part ", 1)[0])
                if slide_intro and not base_raw.startswith(slide_intro):
                    base_raw = f"{slide_intro} {base_raw}"

            if narration_mode == "llm" and settings is not None:
                refs = [
                    ref.section or ref.citation or f"p. {ref.page}"
                    for ref in ext_el.source_refs
                ]
                base_raw = _llm_rewrite_instructor_script(
                    base_raw, norm_slide.slide_title, ext_el.element_type, refs, settings
                )

            final_raw = base_raw
            if seg_id in edits:
                candidate = edits[seg_id]
                ok, edit_issues = revalidate_edited_narration(
                    base_raw,
                    candidate,
                    is_sop_training=ext.is_training_sop,
                    segment_id=seg_id,
                )
                issues.extend(edit_issues)
                if not ok:
                    revalidated_ok = False
                else:
                    final_raw = " ".join(candidate.split()).strip()

            enforce_no_question_rule(final_raw)
            spoken, entries = normalize_for_tts(final_raw, context)
            enforce_no_question_rule(spoken)
            drafts.append(
                NarrationDraft(
                    segment_id=seg_id,
                    slide_id=norm_slide.slide_id,
                    slide_number=norm_slide.slide_number,
                    granularity="element",
                    target_element_id=norm_el.element_id,
                    script_raw=final_raw,
                    script_spoken=spoken,
                    req_ids=list(dict.fromkeys(norm_el.req_ids)),
                    source_citations=_dedupe_citations(list(norm_el.source_citations)),
                    pronunciation_entries=entries,
                    speech_context=context,
                    source_content_for_validation=base_raw,
                )
            )

    if drafts and normalized.watermark_banner == DRAFT_WATERMARK_BANNER and not any(
        AUDIBLE_DRAFT_NOTICE in draft.script_raw for draft in drafts
    ):
        first = drafts[0]
        raw = f"{AUDIBLE_DRAFT_NOTICE} {first.script_raw}"
        spoken, entries = normalize_for_tts(raw, first.speech_context)
        drafts[0] = replace(first, script_raw=raw, script_spoken=spoken, pronunciation_entries=entries)
    return drafts, issues, revalidated_ok


def _element_raw_script(
    slide: BlueprintSlide,
    element: BlueprintElement,
    req_lookup: dict[str, RequirementItem],
    package: IntermediateJSONPackage,
    watermark_banner: str,
) -> str:
    if slide.lesson_kind == "title":
        meta = package.document_metadata
        parts = [f"Welcome to this training on {meta.title}, version {meta.version}, SOP ID {meta.sop_id}."]
        if meta.effective_date:
            parts.append(f"Its effective date is {meta.effective_date}.")
        if watermark_banner == DRAFT_WATERMARK_BANNER:
            parts.insert(0, "Notice: This SOP training package is not approved and is for internal review only.")
        return " ".join(parts)

    if slide.lesson_kind == "objectives":
        return _ensure_sentence(element.text)

    if slide.lesson_kind == "annexure":
        raw_line = element.text.split("Source:", 1)[0].strip()
        return f"Reference form: {_ensure_sentence(raw_line)}"

    if element.req_ids and element.req_ids[0] in req_lookup:
        req = req_lookup[element.req_ids[0]]
        stmt = _ensure_sentence(req.statement)
        if slide.lesson_kind == "safety":
            prefix = "Safety precaution: "
        elif slide.lesson_kind == "readiness":
            prefix = "Before starting, verify: "
        elif slide.lesson_kind == "procedure":
            prefix = "Procedure action: "
        elif slide.lesson_kind == "control":
            prefix = "Control and escalation rule: "
        else:
            prefix = ""
        parts = [f"{prefix}{stmt}" if prefix and not stmt.startswith(prefix) else stmt]
        missing_limits = [lim for lim in req.verbatim_limits if lim and lim not in req.statement]
        if missing_limits:
            parts.append("Required limits: " + "; ".join(missing_limits) + ".")
        missing_exceptions = [exc for exc in req.exceptions if exc and exc not in req.statement]
        if missing_exceptions:
            parts.append("Stated exceptions: " + "; ".join(missing_exceptions) + ".")
        return " ".join(parts)

    return _ensure_sentence(element.text.split("Source:", 1)[0])


def build_narration_segments(
    package: IntermediateJSONPackage,
    blueprint: SlideBlueprint,
    *,
    granularity: NarrationGranularity = "element",
) -> list[NarrationDraft]:
    """Build slide-level or element-level narration drafts from a normalized SOP SlideBlueprint."""
    if granularity not in ("slide", "element"):
        raise ValueError("granularity must be 'slide' or 'element'.")

    req_lookup = _requirement_lookup(package)
    drafts: list[NarrationDraft] = []

    for slide in blueprint.slides:
        if granularity == "element":
            for idx, element in enumerate(slide.elements, start=1):
                raw = _element_raw_script(
                    slide, element, req_lookup, package, blueprint.watermark_banner
                )
                if idx == 1 and slide.lesson_kind not in {"title"}:
                    intro = _ensure_sentence(slide.slide_title.split(" (Part ", 1)[0])
                    if intro and not raw.startswith(intro):
                        raw = f"{intro} {raw}"
                enforce_no_question_rule(raw)
                spoken, entries = normalize_for_tts(raw)
                enforce_no_question_rule(spoken)
                drafts.append(
                    NarrationDraft(
                        segment_id=f"seg-{slide.slide_number:03d}-{idx:02d}",
                        slide_id=slide.slide_id,
                        slide_number=slide.slide_number,
                        granularity="element",
                        target_element_id=element.element_id,
                        script_raw=raw,
                        script_spoken=spoken,
                        req_ids=list(dict.fromkeys(element.req_ids)),
                        source_citations=_dedupe_citations(list(element.source_citations)),
                        pronunciation_entries=entries,
                        source_content_for_validation=raw,
                    )
                )
        else:
            raw_parts: list[str] = []
            req_ids: list[str] = []
            citations: list[SourceCitation] = []
            if slide.lesson_kind != "title":
                raw_parts.append(_ensure_sentence(slide.slide_title.split(" (Part ", 1)[0]))
            for element in slide.elements:
                raw_parts.append(
                    _element_raw_script(
                        slide, element, req_lookup, package, blueprint.watermark_banner
                    )
                )
                req_ids.extend(element.req_ids)
                citations.extend(element.source_citations)
            raw = " ".join(part for part in raw_parts if part).strip()
            enforce_no_question_rule(raw)
            spoken, entries = normalize_for_tts(raw)
            enforce_no_question_rule(spoken)
            drafts.append(
                NarrationDraft(
                    segment_id=f"seg-{slide.slide_number:03d}-01",
                    slide_id=slide.slide_id,
                    slide_number=slide.slide_number,
                    granularity="slide",
                    target_element_id=None,
                    script_raw=raw,
                    script_spoken=spoken,
                    req_ids=list(dict.fromkeys(req_ids)),
                    source_citations=_dedupe_citations(citations),
                    pronunciation_entries=entries,
                    source_content_for_validation=raw,
                )
            )
    return drafts
