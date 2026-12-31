"""Adapt structured slide evidence to the shared slide presenter and review workflow."""

from hashlib import sha256

from ..core.config import Settings
from .blueprint import DRAFT_WATERMARK_BANNER
from .contracts import ExternalSlideBlueprint, NarrationAuthorshipMode, PresenterStyle, SlideBlueprint, VoiceValidationIssue
from .narrator import AUDIBLE_DRAFT_NOTICE, NarrationDraft, VoiceGateError, _dedupe_citations
from .presentation import (
    PresentationPreviewOptions, PresentationSlide, PresentationSource, SlideEvidence,
    _ACTION_TITLE, _SOURCE_COLUMN, _clean, _is_document_detail, _open_review, _seal_review,
    check_reviewed_speech, iter_presentation_preview, normalize_presentation_speech, presentation_speech_contexts,
)


def _table_evidence(content) -> list[str] | None:
    if not isinstance(content, dict):
        return None
    headers = content.get("headers", content.get("columns"))
    rows = content.get("rows")
    if not (isinstance(headers, list) and all(isinstance(header, str) for header in headers)
            and isinstance(rows, list) and rows and all(isinstance(row, list) and len(row) == len(headers) for row in rows)):
        return None
    return ["; ".join(f"{header}: {value}" for header, value in zip(headers, row)
                      if value is not None and str(value).strip()
                      and (header.casefold() not in _SOURCE_COLUMN or _ACTION_TITLE.search(str(value))))
            for row in rows]


def _presenter_source(ext: ExternalSlideBlueprint, normalized: SlideBlueprint) -> PresentationSource:
    external = {slide.slide_id: {el.element_id: el for el in slide.elements} for slide in ext.slides}
    slides = []
    for slide in normalized.slides:
        evidence, audit = [], []
        for item in slide.elements:
            supplied = external[slide.slide_id][item.element_id]
            kind = {"visual": "visual", "table_row": "table"}.get(item.element_type, "text")
            if kind == "table":
                values = _table_evidence(supplied.content) or [item.text]
            elif kind == "text" and isinstance(supplied.content, list):
                values = supplied.content
            else:
                values = [item.text]
            for index, value in enumerate(values, start=1):
                text = _clean(str(value))
                if text and (_is_document_detail(text) or (item.element_type == "title" and text == slide.slide_title)):
                    audit.append(text)
                elif text or kind == "visual":
                    evidence.append(SlideEvidence(
                        evidence_id=f"{item.element_id}:{index}", kind=kind, text=text,
                        req_ids=item.req_ids, source_citations=item.source_citations,
                    ))
        slides.append(PresentationSlide(slide_number=slide.slide_number, title=slide.slide_title,
                                        evidence=evidence, audit_references=audit))
    return PresentationSource(filename=ext.title, source_sha256=sha256(ext.model_dump_json().encode()).hexdigest(),
                              dimensions=normalized.slide_size_emu, slides=slides)


def build_blueprint_presenter(
    ext: ExternalSlideBlueprint, normalized: SlideBlueprint, settings: Settings, *, slide_id: str | None,
    narration_mode: NarrationAuthorshipMode, allow_external_llm: bool, style: PresenterStyle,
    target_duration: int | None, edits: dict[str, str], reviews: dict[str, str], approved: bool,
) -> tuple[list[NarrationDraft], list[VoiceValidationIssue], bool]:
    source = _presenter_source(ext, normalized)
    by_number = {slide.slide_number: slide for slide in source.slides}
    targets = [slide for slide in normalized.slides if slide_id is None or slide.slide_id == slide_id]
    if not targets:
        raise ValueError(f"Slide ID '{slide_id}' was not found in the supplied SlideBlueprint.")
    drafts, issues = [], []
    eligible = True
    speech_contexts = presentation_speech_contexts(source, {}, settings.tts_pronunciation_locale)
    for slide in targets:
        current = by_number[slide.slide_number]
        context = speech_contexts[slide.slide_number]
        seg_id = f"seg-{slide.slide_number:03d}-01"
        edited = edits.get(seg_id)
        if edited is not None and normalized.watermark_banner == DRAFT_WATERMARK_BANNER:
            edited = edited.removeprefix(AUDIBLE_DRAFT_NOTICE).strip()
        if edited is not None and not edited.strip():
            raise VoiceGateError("Edited blueprint narration cannot be empty.")
        receipt = reviews.get(seg_id)
        plan = _open_review(source, current, "", receipt) if receipt else None
        if plan:
            check_reviewed_speech(plan, context)
        if plan and (plan.style != style or plan.target_duration_seconds != target_duration):
            raise VoiceGateError("Preview the blueprint scripts again after changing the narration profile.")
        if plan and ((narration_mode == "llm" and not plan.presenter_verified)
                     or (narration_mode == "deterministic" and plan.verification_status != "source_preserving")):
            raise VoiceGateError("Preview the blueprint script in the selected narration mode and pass its required checks.")
        if approved and plan and edited is not None and _clean(edited) != plan.full_spoken_script:
            raise VoiceGateError("Validate and approve the edited blueprint script before generating audio.")
        if not plan or (edited is not None and _clean(edited) != plan.full_spoken_script):
            # A confirmed request may omit a receipt only for a slide with no supported script.
            options = PresentationPreviewOptions(
                slide_number=slide.slide_number, style=style, target_duration_seconds=target_duration,
                narration_mode="deterministic" if approved else narration_mode,
                allow_external_llm=allow_external_llm, edited_script=edited or None,
            )
            preview = next(iter_presentation_preview(source, options, settings, speech_contexts=speech_contexts))
            issues.extend(issue.model_copy(update={"slide_id": slide.slide_id}) for issue in preview.issues)
            if any(issue.severity == "error" for issue in preview.issues):
                return drafts, issues, False
            if not preview.script:
                if preview.ai_status == "needs_revision":
                    eligible = False
                continue
            if approved:
                raise VoiceGateError("Preview and approve every supported blueprint slide before generating audio.")
            plan = preview.plan.model_copy(update={
                "slide_id": slide.slide_id, "source_basis": "blueprint_evidence",
                "source_review_status": "BLUEPRINT_GROUNDED_REVIEW_REQUIRED",
                "accuracy_status": "BLUEPRINT_GROUNDED_REVIEW_REQUIRED" if preview.plan.presenter_verified else preview.plan.accuracy_status,
            })
            if narration_mode == "deterministic" or plan.presenter_verified:
                receipt = _seal_review(source, current, "", plan)
            else:
                eligible = False
        raw = plan.full_spoken_script
        if not drafts and normalized.watermark_banner == DRAFT_WATERMARK_BANNER:
            raw = f"{AUDIBLE_DRAFT_NOTICE} {raw}"
        spoken, pronunciation = normalize_presentation_speech(raw, context)
        drafts.append(NarrationDraft(
            segment_id=seg_id, slide_id=slide.slide_id, slide_number=slide.slide_number, granularity="slide",
            target_element_id=None, script_raw=raw, script_spoken=spoken,
            req_ids=list(dict.fromkeys(req for el in slide.elements for req in el.req_ids)),
            source_citations=_dedupe_citations([ref for el in slide.elements for ref in el.source_citations]),
            pronunciation_entries=pronunciation, source_content_for_validation=raw,
            presenter_plan=plan, instructor_review=receipt, speech_context=context,
        ))
    return drafts, issues, eligible
