"""Standalone Voice Engine orchestration across Modes A, B, and C with caching and regeneration."""

from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
import json
from math import ceil
from pathlib import Path
import re
import time
from zipfile import ZIP_DEFLATED, ZipFile

from ..core.config import Settings
from .audio import (
    encode_mp3_bytes,
    encode_wav_bytes,
    pcm_duration_ms,
    sha256_bytes,
    silence_pcm,
)
from .blueprint import DRAFT_WATERMARK_BANNER, normalize_external_blueprint
from .cache import GLOBAL_AUDIO_CACHE, AudioSegmentCache
from .contracts import (
    PresenterNarrationPlan,
    AudioTimingManifest,
    BlueprintElement,
    BlueprintSlide,
    BlueprintVoiceRequest,
    NarrationInputRequest,
    NarrationManifest,
    NarrationSegment,
    PlainTextVoiceRequest,
    PronunciationEntry,
    SegmentTiming,
    SlideBlueprint,
    SlideDimensions,
    SlideTiming,
    VoiceInputMode,
    VoiceValidationIssue,
    VoiceValidationReport,
)
from .narrator import (
    NarrationDraft,
    VoiceGateError,
    build_narration_for_external_blueprint,
    build_narration_for_input_segments,
    build_narration_for_plain_text,
    enforce_no_question_rule,
    revalidate_edited_narration,
)
from .pronunciation import normalize_for_tts
from .speech_preparation import SPEECH_VERSION, SpeechContext, verify_spoken_script
from .providers import TTSProvider, create_tts_provider


def _sanitize_stem(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", value.strip())
    return cleaned or "VOICE_OUTPUT"


@dataclass(frozen=True)
class VoiceGenerationResult:
    """Complete standalone Voice Engine output containing contracts and rendered audio bytes."""

    blueprint: SlideBlueprint
    narration_manifest: NarrationManifest
    timing_manifest: AudioTimingManifest
    combined_wav_bytes: bytes
    combined_mp3_bytes: bytes | None
    segment_wav_bytes: dict[str, bytes]
    segment_mp3_bytes: dict[str, bytes]
    segment_pcm_bytes: dict[str, bytes]
    saved_files: tuple[str, ...] = ()
    segment_speeds: dict[str, float] = field(default_factory=dict)
    is_training_sop: bool = False
    speech_preparation_version: str = SPEECH_VERSION
    speech_contexts: dict[str, SpeechContext] = field(default_factory=dict)


def _merge_lexicon(entries: list[PronunciationEntry]) -> list[PronunciationEntry]:
    seen: set[str] = set()
    merged: list[PronunciationEntry] = []
    for item in entries:
        key = f"{item.category}:{item.token}"
        if key not in seen:
            seen.add(key)
            merged.append(item)
    return merged


def _assemble_audio_and_manifests(
    *,
    blueprint: SlideBlueprint,
    drafts: list[NarrationDraft],
    settings: Settings,
    presentation_id: str,
    input_mode: VoiceInputMode,
    content_notice: str,
    validation_report: VoiceValidationReport,
    is_training_sop: bool = False,
    provider_id: str | None = None,
    voice_id: str | None = None,
    speed: float | None = None,
    include_mp3: bool = True,
    output_dir: Path | None = None,
    provider: TTSProvider | None = None,
    cache: AudioSegmentCache = GLOBAL_AUDIO_CACHE,
    pcm_overrides: dict[str, tuple[bytes, NarrationSegment, float]] | None = None,
    regenerated_segment_id: str | None = None,
    presenter_plans: list[PresenterNarrationPlan] | None = None,
) -> VoiceGenerationResult:
    t_start = time.perf_counter()
    active_provider = provider or create_tts_provider(settings, provider_id=provider_id)  # type: ignore[arg-type]
    configured_voice = settings.tts_voice if active_provider.provider_id == settings.tts_provider else None
    chosen_voice = voice_id or configured_voice or active_provider.default_voice
    chosen_speed = settings.tts_speed if speed is None else speed

    safe_stem = _sanitize_stem(blueprint.sop_id or presentation_id)
    saved_files: list[str] = []
    if output_dir is not None:
        segments_dir = output_dir / "segments"
        segments_dir.mkdir(parents=True, exist_ok=True)
    else:
        segments_dir = None

    segments: list[NarrationSegment] = []
    segment_timings: list[SegmentTiming] = []
    combined_pcm_parts: list[bytes] = []
    segment_wav_bytes: dict[str, bytes] = {}
    segment_mp3_bytes: dict[str, bytes] = {}
    segment_pcm_bytes: dict[str, bytes] = {}
    segment_speeds: dict[str, float] = {}
    all_lexicon: list[PronunciationEntry] = []

    cursor_ms = 0
    sample_rate_hz: int | None = None
    pause_bytes: bytes = b""
    pause_ms = settings.tts_inter_segment_pause_ms
    overrides = pcm_overrides or {}

    for draft in drafts:
        enforce_no_question_rule(draft.script_raw)
        enforce_no_question_rule(draft.script_spoken)
        if not verify_spoken_script(draft.script_raw, draft.script_spoken, draft.pronunciation_entries, draft.speech_context):
            raise VoiceGateError("Prepared speech failed verification. Preview the script and generate the audio again.")

    for idx, draft in enumerate(drafts):
        if draft.segment_id in overrides:
            pcm_int16, original_segment, segment_speed = overrides[draft.segment_id]
            sr = original_segment.sample_rate_hz
            segment_voice = original_segment.voice_id
            status = "cached"
        else:
            segment_voice = chosen_voice
            segment_speed = chosen_speed
            cache_key = cache.make_key(
                active_provider.provider_id, chosen_voice, chosen_speed, draft.script_spoken,
                speech_version=SPEECH_VERSION, locale=draft.speech_context.locale,
            )
            cached_audio = None if draft.segment_id == regenerated_segment_id else cache.get(cache_key)
            if cached_audio is not None:
                pcm_int16 = cached_audio.pcm_int16
                sr = cached_audio.sample_rate_hz
                status = "cached"
            else:
                synthesized = active_provider.synthesize(
                    draft.script_spoken,
                    voice_id=chosen_voice,
                    speed=chosen_speed,
                )
                pcm_int16 = synthesized.pcm_int16
                sr = synthesized.sample_rate_hz
                cache.put(cache_key, synthesized)
                status = "regenerated" if draft.segment_id == regenerated_segment_id else "generated"

        if sample_rate_hz is None:
            sample_rate_hz = sr
            pause_bytes = silence_pcm(pause_ms, sample_rate_hz)
        elif sr != sample_rate_hz:
            raise ValueError("Use voices with the same sample rate for combined narration.")

        wav_data = encode_wav_bytes(pcm_int16, sr)
        mp3_data = encode_mp3_bytes(wav_data) if include_mp3 else None
        digest = sha256_bytes(wav_data)

        segment_filename = draft.segment_id + ("_INTERNAL_REVIEW" if input_mode == "powerpoint" else "")
        seg_wav_rel = f"segments/{segment_filename}.wav"
        seg_mp3_rel = f"segments/{segment_filename}.mp3" if mp3_data is not None else None
        segment_wav_bytes[draft.segment_id] = wav_data
        segment_pcm_bytes[draft.segment_id] = pcm_int16
        segment_speeds[draft.segment_id] = segment_speed
        if mp3_data is not None:
            segment_mp3_bytes[draft.segment_id] = mp3_data

        if output_dir is not None and segments_dir is not None:
            wav_file = output_dir / seg_wav_rel
            wav_file.write_bytes(wav_data)
            saved_files.append(str(wav_file))
            if mp3_data is not None and seg_mp3_rel is not None:
                mp3_file = output_dir / seg_mp3_rel
                mp3_file.write_bytes(mp3_data)
                saved_files.append(str(mp3_file))

        start_ms = cursor_ms
        actual_dur_ms = pcm_duration_ms(pcm_int16, sr)
        end_ms = start_ms + actual_dur_ms

        combined_pcm_parts.append(pcm_int16)
        if idx < len(drafts) - 1 and pause_bytes:
            combined_pcm_parts.append(pause_bytes)
            cursor_ms = end_ms + pcm_duration_ms(pause_bytes, sample_rate_hz)
        else:
            cursor_ms = end_ms

        all_lexicon.extend(draft.pronunciation_entries)
        segments.append(
            NarrationSegment(
                segment_id=draft.segment_id,
                slide_id=draft.slide_id,
                slide_number=draft.slide_number,
                granularity=draft.granularity,
                target_element_id=draft.target_element_id,
                script_raw=draft.script_raw,
                script_spoken=draft.script_spoken,
                pronunciation_entries=draft.pronunciation_entries,
                req_ids=draft.req_ids,
                source_citations=draft.source_citations,
                audio_asset_id=draft.segment_id,
                audio_wav_path=seg_wav_rel,
                audio_mp3_path=seg_mp3_rel,
                audio_sha256=digest,
                sample_rate_hz=sr,
                duration_ms=actual_dur_ms,
                start_ms=start_ms,
                end_ms=end_ms,
                slide_start_ms=0,
                slide_end_ms=0,
                voice_id=segment_voice,
                provider_id=active_provider.provider_id,
                generation_status=status,  # type: ignore[arg-type]
            )
        )
        segment_timings.append(
            SegmentTiming(
                segment_id=draft.segment_id,
                slide_id=draft.slide_id,
                target_element_id=draft.target_element_id,
                start_ms=start_ms,
                end_ms=end_ms,
                slide_start_ms=0,
                slide_end_ms=0,
                duration_ms=actual_dur_ms,
                word_timings=[],
            )
        )

    # Compute slide-relative timestamps accurately from presentation-relative windows.
    slide_first_start: dict[str, int] = {}
    for seg in segments:
        if seg.slide_id not in slide_first_start:
            slide_first_start[seg.slide_id] = seg.start_ms
    for idx, seg in enumerate(segments):
        base = slide_first_start[seg.slide_id]
        s_start = seg.start_ms - base
        s_end = seg.end_ms - base
        segments[idx] = seg.model_copy(update={"slide_start_ms": s_start, "slide_end_ms": s_end})
        segment_timings[idx] = segment_timings[idx].model_copy(
            update={"slide_start_ms": s_start, "slide_end_ms": s_end}
        )

    final_sr = sample_rate_hz or 24000
    combined_pcm = b"".join(combined_pcm_parts)
    combined_wav_bytes = encode_wav_bytes(combined_pcm, final_sr)
    combined_mp3_bytes = encode_mp3_bytes(combined_wav_bytes) if include_mp3 else None
    total_duration_ms = pcm_duration_ms(combined_pcm, final_sr)
    generation_time_ms = max(1, round((time.perf_counter() - t_start) * 1000))

    combined_wav_rel = f"{safe_stem}_FULL_NARRATION.wav"
    combined_mp3_rel = f"{safe_stem}_FULL_NARRATION.mp3" if combined_mp3_bytes is not None else None

    slide_timings: list[SlideTiming] = []
    for slide in blueprint.slides:
        slide_segs = [seg for seg in segments if seg.slide_id == slide.slide_id]
        if not slide_segs:
            continue
        s_start = slide_segs[0].start_ms
        s_end = slide_segs[-1].end_ms
        slide_timings.append(
            SlideTiming(
                slide_id=slide.slide_id,
                slide_number=slide.slide_number,
                start_ms=s_start,
                end_ms=s_end,
                duration_ms=max(0, s_end - s_start),
                segment_ids=[seg.segment_id for seg in slide_segs],
            )
        )

    if presenter_plans:
        missed_targets = [
            VoiceValidationIssue(
                code="AUDIO_TARGET_DURATION_EXCEEDED", severity="warning", slide_id=plan.slide_id,
                message=f"Slide {plan.slide_number} took {(timing.duration_ms / 1000):.1f} seconds "
                        f"to preserve the lesson. Target was {plan.target_duration_seconds} seconds.",
            )
            for plan in presenter_plans if plan.target_duration_seconds is not None
            for timing in slide_timings if timing.slide_id == plan.slide_id
            and timing.duration_ms > plan.target_duration_seconds * 1000
        ]
        prior_issues = [issue for issue in validation_report.issues if issue.code != "AUDIO_TARGET_DURATION_EXCEEDED"]
        validation_report = validation_report.model_copy(update={"issues": [*prior_issues, *missed_targets]})
    narration_manifest = NarrationManifest(
        schema_version="1.0.0",
        presentation_id=presentation_id,
        input_mode=input_mode,
        sop_id=blueprint.sop_id,
        version=blueprint.version,
        source_sha256=blueprint.source_sha256,
        blueprint_id=blueprint.blueprint_id,
        provider_id=active_provider.provider_id,
        voice_id=chosen_voice,
        license_spdx=active_provider.license_spdx,
        watermark_banner=blueprint.watermark_banner,
        content_notice=content_notice,
        no_question_rule_passed=True,
        pronunciation_lexicon_applied=_merge_lexicon(all_lexicon),
        total_duration_ms=total_duration_ms,
        generation_time_ms=generation_time_ms,
        combined_wav_path=combined_wav_rel,
        combined_mp3_path=combined_mp3_rel,
        validation_report=validation_report,
        presenter_plans=presenter_plans or [],
        segments=segments,
    )
    timing_manifest = AudioTimingManifest(
        schema_version="1.0.0",
        presentation_id=presentation_id,
        sop_id=blueprint.sop_id,
        blueprint_id=blueprint.blueprint_id,
        provider_id=active_provider.provider_id,
        sample_rate_hz=final_sr,
        total_duration_ms=total_duration_ms,
        generation_time_ms=generation_time_ms,
        slide_timings=slide_timings,
        segment_timings=segment_timings,
        sync_events=[],
    )

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        for filename, content in (
            (f"{safe_stem}_SLIDE_BLUEPRINT.json", blueprint.model_dump_json(indent=2).encode("utf-8")),
            (f"{safe_stem}_NARRATION_MANIFEST.json", narration_manifest.model_dump_json(indent=2).encode("utf-8")),
            (f"{safe_stem}_AUDIO_TIMING_MANIFEST.json", timing_manifest.model_dump_json(indent=2).encode("utf-8")),
            (combined_wav_rel, combined_wav_bytes),
        ):
            target = output_dir / filename
            target.write_bytes(content)
            saved_files.append(str(target))
        if combined_mp3_bytes is not None and combined_mp3_rel is not None:
            target = output_dir / combined_mp3_rel
            target.write_bytes(combined_mp3_bytes)
            saved_files.append(str(target))

    return VoiceGenerationResult(
        blueprint=blueprint,
        narration_manifest=narration_manifest,
        timing_manifest=timing_manifest,
        combined_wav_bytes=combined_wav_bytes,
        combined_mp3_bytes=combined_mp3_bytes,
        segment_wav_bytes=segment_wav_bytes,
        segment_mp3_bytes=segment_mp3_bytes,
        segment_pcm_bytes=segment_pcm_bytes,
        saved_files=tuple(saved_files),
        segment_speeds=segment_speeds,
        speech_contexts={draft.segment_id: draft.speech_context for draft in drafts},
        is_training_sop=is_training_sop,
    )


def synthesize_plain_text(
    request: PlainTextVoiceRequest,
    settings: Settings,
    *,
    output_dir: Path | None = None,
    provider: TTSProvider | None = None,
) -> VoiceGenerationResult:
    """Mode A — Standalone plain text demonstration voice generation."""
    drafts = build_narration_for_plain_text(request, locale=settings.tts_pronunciation_locale)
    blueprint = SlideBlueprint(
        schema_version="1.0.0",
        blueprint_id="DEMO-TEXT:1.0:plain",
        sop_id="DEMO-TEXT",
        version="1.0",
        source_sha256="",
        watermark_banner="DEMONSTRATION AUDIO ONLY — NOT VALIDATED SOP TRAINING",
        slide_size_emu=SlideDimensions(width_emu=12192000, height_emu=6858000),
        slides=[
            BlueprintSlide(
                slide_id="demo-slide-001",
                slide_number=1,
                slide_title=request.title,
                lesson_kind="demo",
                module_id=None,
                part_indicator="Single Slide",
                elements=[
                    BlueprintElement(
                        element_id="demo-slide-001:el-01",
                        ppt_shape_name="Demo_Text",
                        element_type="title",
                        reading_order=1,
                        text=request.text,
                        req_ids=[],
                        source_citations=[],
                    )
                ],
            )
        ],
    )
    report = VoiceValidationReport(
        validation_status="DEMO_AUDIO_ONLY",
        is_sop_training_validated=False,
        no_question_rule_passed=True,
        eligibility_passed=False,
        source_traceability_complete=False,
        limitations=[
            "Plain-text demonstration audio is intended for technical voice testing only and is not validated SOP training."
        ],
    )
    return _assemble_audio_and_manifests(
        blueprint=blueprint,
        drafts=drafts,
        settings=settings,
        presentation_id="DEMO-TEXT",
        input_mode="plain_text",
        content_notice="DEMONSTRATION AUDIO ONLY — NOT VALIDATED SOP TRAINING",
        validation_report=report,
        provider_id=request.provider_id,
        voice_id=request.voice_id,
        speed=request.speed,
        include_mp3=request.include_mp3,
        output_dir=output_dir,
        provider=provider,
    )


def synthesize_narration_json(
    request: NarrationInputRequest,
    settings: Settings,
    *,
    output_dir: Path | None = None,
    provider: TTSProvider | None = None,
) -> VoiceGenerationResult:
    """Mode B — Generate segment audio, combined track, and timing from Narration JSON."""
    drafts = build_narration_for_input_segments(request, locale=settings.tts_pronunciation_locale)
    slides_map: dict[str, BlueprintSlide] = {}
    for draft in drafts:
        if draft.slide_id not in slides_map:
            slides_map[draft.slide_id] = BlueprintSlide(
                slide_id=draft.slide_id,
                slide_number=draft.slide_number,
                slide_title=f"{request.title} ({draft.slide_id})",
                lesson_kind="narration_json",
                module_id=None,
                part_indicator="Single Slide",
                elements=[],
            )
        slides_map[draft.slide_id].elements.append(
            BlueprintElement(
                element_id=draft.target_element_id or f"{draft.slide_id}:{draft.segment_id}",
                ppt_shape_name=draft.segment_id,
                element_type="requirement",
                reading_order=len(slides_map[draft.slide_id].elements) + 1,
                text=draft.script_raw,
                req_ids=draft.req_ids,
                source_citations=draft.source_citations,
            )
        )

    watermark = (
        "NOT APPROVED / INTERNAL REVIEW"
        if (request.is_training_sop and request.approval_status != "APPROVED" and request.allow_unapproved_draft_review)
        else ""
    )
    sop_id = request.sop_id or request.presentation_id
    blueprint = SlideBlueprint(
        schema_version=request.schema_version,
        blueprint_id=f"{request.presentation_id}:1.0:narration",
        sop_id=sop_id,
        version="1.0",
        source_sha256="",
        watermark_banner=watermark,
        slide_size_emu=SlideDimensions(width_emu=12192000, height_emu=6858000),
        slides=list(slides_map.values()),
    )
    missing_refs = [
        VoiceValidationIssue(
            code="MISSING_SOURCE_REFERENCE",
            severity="warning",
            slide_id=d.slide_id,
            segment_id=d.segment_id,
            message=f"Segment '{d.segment_id}' has no source_refs.",
        )
        for d in drafts
        if not d.source_citations
    ]
    report = VoiceValidationReport(
        validation_status="PASS_WITH_WARNINGS" if missing_refs else "PASS",
        is_sop_training_validated=bool(request.is_training_sop and request.approval_status == "APPROVED" and not missing_refs),
        no_question_rule_passed=True,
        eligibility_passed=(not request.is_training_sop) or request.approval_status == "APPROVED",
        source_traceability_complete=not missing_refs,
        issues=missing_refs,
        limitations=[issue.message for issue in missing_refs] if request.is_training_sop else [],
    )
    return _assemble_audio_and_manifests(
        blueprint=blueprint,
        drafts=drafts,
        settings=settings,
        presentation_id=request.presentation_id,
        input_mode="narration_json",
        content_notice=watermark,
        validation_report=report,
        is_training_sop=request.is_training_sop,
        provider_id=request.provider_id,
        voice_id=request.voice_id,
        speed=request.speed,
        include_mp3=request.include_mp3,
        output_dir=output_dir,
        provider=provider,
    )


def synthesize_slide_blueprint(
    request: BlueprintVoiceRequest,
    settings: Settings,
    *,
    output_dir: Path | None = None,
    provider: TTSProvider | None = None,
) -> VoiceGenerationResult:
    """Mode C — Validate external SlideBlueprint, generate instructor narration, and synthesize audio."""
    normalized, bp_issues, limitations = normalize_external_blueprint(request.blueprint)
    drafts, edit_issues, revalidated_ok = build_narration_for_external_blueprint(
        request.blueprint,
        normalized,
        granularity=request.granularity,
        narration_mode=request.narration_mode,
        allow_external_llm=request.allow_external_llm,
        settings=settings,
        slide_id=request.slide_id,
        edited_scripts=request.edited_scripts,
        presenter_style=request.presenter_style, target_duration_seconds=request.target_duration_seconds,
        instructor_reviews=request.instructor_reviews, review_confirmed=request.review_confirmed,
    )
    all_issues = [*bp_issues, *edit_issues]
    if not revalidated_ok:
        error_msg = next(
            (i.message for i in edit_issues if i.severity == "error"),
            "Edited SOP narration failed revalidation.",
        )
        raise VoiceGateError(error_msg)
    if not drafts:
        raise VoiceGateError("No blueprint slides contain a supported script for audio generation.")

    unsupported_visuals = sum(1 for i in all_issues if i.code == "UNSUPPORTED_OR_UNDESCRIBED_VISUAL")
    missing_sources = any(i.code == "MISSING_SOURCE_REFERENCE" for i in all_issues)
    status = "PASS_WITH_WARNINGS" if all_issues else "PASS"
    report = VoiceValidationReport(
        validation_status=status,
        is_sop_training_validated=bool(
            request.blueprint.is_training_sop
            and request.granularity == "element"
            and request.blueprint.approval_status == "APPROVED"
            and normalized.watermark_banner != DRAFT_WATERMARK_BANNER
            and not missing_sources
            and revalidated_ok
        ),
        no_question_rule_passed=True,
        eligibility_passed=(not request.blueprint.is_training_sop) or request.blueprint.approval_status == "APPROVED",
        source_traceability_complete=not missing_sources,
        edited_narration_revalidated=revalidated_ok,
        unsupported_visual_count=unsupported_visuals,
        issues=all_issues,
        limitations=limitations,
    )
    return _assemble_audio_and_manifests(
        blueprint=normalized,
        drafts=drafts,
        settings=settings,
        presentation_id=request.blueprint.presentation_id,
        input_mode="slide_blueprint",
        content_notice=normalized.watermark_banner,
        validation_report=report,
        is_training_sop=request.blueprint.is_training_sop,
        presenter_plans=[draft.presenter_plan for draft in drafts if draft.presenter_plan],
        provider_id=request.provider_id,
        voice_id=request.voice_id,
        speed=request.speed,
        include_mp3=request.include_mp3,
        output_dir=output_dir,
        provider=provider,
    )


def synthesize_from_internal_blueprint(
    *,
    blueprint: SlideBlueprint,
    drafts: list[NarrationDraft],
    settings: Settings,
    presentation_id: str,
    input_mode: VoiceInputMode = "sop_package",
    voice_id: str | None = None,
    speed: float | None = None,
    include_mp3: bool = True,
    output_dir: Path | None = None,
    provider: TTSProvider | None = None,
    provider_id: str | None = None,
    validation_report: VoiceValidationReport | None = None,
    presenter_plans: list[PresenterNarrationPlan] | None = None,
) -> VoiceGenerationResult:
    """Shared internal synthesis path used by adapters (e.g. SOP IntermediateJSON adapter)."""
    report = validation_report or VoiceValidationReport(
        validation_status="PASS",
        is_sop_training_validated=blueprint.watermark_banner == "",
        no_question_rule_passed=True,
        eligibility_passed=blueprint.watermark_banner == "",
        source_traceability_complete=True,
    )
    return _assemble_audio_and_manifests(
        blueprint=blueprint,
        drafts=drafts,
        settings=settings,
        presentation_id=presentation_id,
        input_mode=input_mode,
        content_notice=blueprint.watermark_banner,
        validation_report=report,
        is_training_sop=True,
        provider_id=provider_id,
        presenter_plans=presenter_plans,
        voice_id=voice_id,
        speed=speed,
        include_mp3=include_mp3,
        output_dir=output_dir,
        provider=provider,
    )


def regenerate_job_segment(
    previous: VoiceGenerationResult,
    segment_id: str,
    settings: Settings,
    *,
    new_script: str | None = None,
    voice_id: str | None = None,
    speed: float | None = None,
    include_mp3: bool = True,
    output_dir: Path | None = None,
    provider: TTSProvider | None = None,
) -> VoiceGenerationResult:
    """Regenerate one narration segment and recompute combined audio and timings."""
    manifest = previous.narration_manifest
    target = next((seg for seg in manifest.segments if seg.segment_id == segment_id), None)
    if target is None:
        raise ValueError(f"Segment '{segment_id}' was not found.")
    if previous.speech_preparation_version != SPEECH_VERSION or not previous.speech_contexts:
        raise VoiceGateError("Speech preparation has changed. Generate audio again from the reviewed scripts.")

    is_sop = previous.is_training_sop
    plans = manifest.presenter_plans
    validate_pptx = None
    if manifest.input_mode == "powerpoint" or plans:
        from .presentation import validate_presentation_script

        validate_pptx = validate_presentation_script
    presenter_reviewed = any(plan.slide_id == target.slide_id and (
                                 plan.verification_status == "independently_reviewed" or plan.manual_review_findings)
                             for plan in plans)
    drafts: list[NarrationDraft] = []
    pcm_overrides: dict[str, tuple[bytes, NarrationSegment, float]] = {}

    for seg in manifest.segments:
        context = previous.speech_contexts[seg.segment_id]
        raw_text, spoken, entries = seg.script_raw, seg.script_spoken, seg.pronunciation_entries
        if seg.segment_id == segment_id:
            candidate = " ".join(new_script.split()) if new_script is not None else raw_text
            changed = candidate != " ".join(raw_text.split())
            if presenter_reviewed and changed:
                raise VoiceGateError("Review the edited presenter script against its source before generating new audio.")
            if changed:
                if validate_pptx is not None:
                    validate_pptx(raw_text, candidate)
                else:
                    ok, issues = revalidate_edited_narration(raw_text, candidate, is_sop_training=is_sop, segment_id=segment_id)
                    if not ok:
                        raise VoiceGateError(issues[0].message)
                raw_text = candidate
                spoken, entries = normalize_for_tts(raw_text, context)
        elif seg.segment_id in previous.segment_pcm_bytes:
            pcm_overrides[seg.segment_id] = (
                previous.segment_pcm_bytes[seg.segment_id], seg,
                previous.segment_speeds.get(seg.segment_id, settings.tts_speed),
            )

        drafts.append(
            NarrationDraft(
                segment_id=seg.segment_id,
                slide_id=seg.slide_id,
                slide_number=seg.slide_number,
                granularity=seg.granularity,
                target_element_id=seg.target_element_id,
                script_raw=raw_text,
                script_spoken=spoken,
                req_ids=list(seg.req_ids),
                source_citations=list(seg.source_citations),
                pronunciation_entries=entries,
                source_content_for_validation=raw_text,
                speech_context=context,
            )
        )

    if plans and new_script is not None and " ".join(new_script.split()) != " ".join(target.script_raw.split()):
        # Source-readback clips permit bounded edits. Independently reviewed text is bound above.
        from .presentation import REVIEW_NOTICE

        combined = " ".join(draft.script_raw.removeprefix(REVIEW_NOTICE).lstrip()
                            for draft in drafts if draft.slide_id == target.slide_id)
        spoken, _ = normalize_for_tts(combined, previous.speech_contexts[segment_id])
        plans = [
            plan.model_copy(update={
                "presenter_intro": "", "spoken_explanation": combined, "critical_point_emphasis": "",
                "slide_transition": "", "full_spoken_script": combined, "fact_coverage": [],
                "script_spoken": spoken, "estimated_duration_seconds": ceil(len(spoken.split()) * 60 / 130),
            }) if plan.slide_id == target.slide_id else plan
            for plan in plans
        ]
    return _assemble_audio_and_manifests(
        blueprint=previous.blueprint,
        drafts=drafts,
        settings=settings,
        presentation_id=manifest.presentation_id or previous.blueprint.blueprint_id,
        input_mode=manifest.input_mode,
        content_notice=manifest.content_notice,
        is_training_sop=is_sop,
        validation_report=manifest.validation_report
        or VoiceValidationReport(
            validation_status="PASS",
            is_sop_training_validated=is_sop,
            no_question_rule_passed=True,
            eligibility_passed=True,
            source_traceability_complete=True,
        ),
        provider_id=manifest.provider_id if manifest.provider_id in {"kokoro_onnx", "piper_tts"} else None,  # type: ignore[arg-type]
        voice_id=voice_id or target.voice_id,
        speed=previous.segment_speeds.get(segment_id, settings.tts_speed) if speed is None else speed,
        include_mp3=include_mp3,
        output_dir=output_dir,
        provider=provider,
        pcm_overrides=pcm_overrides,
        regenerated_segment_id=segment_id,
        presenter_plans=plans,
    )


def generate_voice_package(
    package,
    settings: Settings,
    *,
    granularity: str = "element",
    voice_id: str | None = None,
    speed: float | None = None,
    include_mp3: bool = True,
    output_dir: Path | None = None,
    provider: TTSProvider | None = None,
) -> VoiceGenerationResult:
    """Backward-compatible wrapper delegating SOP IntermediateJSONPackage via the optional PPT adapter."""
    from .adapters.ppt_adapter import generate_sop_voice_package

    return generate_sop_voice_package(
        package,
        settings,
        granularity=granularity,  # type: ignore[arg-type]
        voice_id=voice_id,
        speed=speed,
        include_mp3=include_mp3,
        output_dir=output_dir,
        provider=provider,
    )


def build_voice_bundle_zip(result: VoiceGenerationResult) -> bytes:
    """Package SlideBlueprint, manifests, and WAV/MP3 audio into an in-memory ZIP."""
    safe_stem = _sanitize_stem(result.blueprint.sop_id or result.narration_manifest.presentation_id)
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            f"{safe_stem}_SLIDE_BLUEPRINT.json",
            result.blueprint.model_dump_json(indent=2),
        )
        archive.writestr(
            f"{safe_stem}_NARRATION_MANIFEST.json",
            result.narration_manifest.model_dump_json(indent=2),
        )
        archive.writestr(
            f"{safe_stem}_AUDIO_TIMING_MANIFEST.json",
            result.timing_manifest.model_dump_json(indent=2),
        )
        if result.narration_manifest.combined_wav_path:
            archive.writestr(
                result.narration_manifest.combined_wav_path,
                result.combined_wav_bytes,
            )
        if result.narration_manifest.combined_mp3_path and result.combined_mp3_bytes is not None:
            archive.writestr(
                result.narration_manifest.combined_mp3_path,
                result.combined_mp3_bytes,
            )
        for segment in result.narration_manifest.segments:
            if segment.audio_wav_path:
                archive.writestr(segment.audio_wav_path, result.segment_wav_bytes[segment.segment_id])
            if segment.audio_mp3_path:
                archive.writestr(segment.audio_mp3_path, result.segment_mp3_bytes[segment.segment_id])
        if result.narration_manifest.presenter_plans:
            archive.writestr(f"{safe_stem}_PRESENTER_NARRATION_PLANS.json", json.dumps([
                plan.model_dump(mode="json") for plan in result.narration_manifest.presenter_plans
            ], indent=2, ensure_ascii=False))
    return buffer.getvalue()
