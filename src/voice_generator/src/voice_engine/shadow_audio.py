"""Verified shadow narration handoff to the established local WAV pipeline."""
from base64 import b64decode, b64encode
from hashlib import sha256
from io import BytesIO
from typing import Literal
import wave

from pydantic import Field

from src.prompt_engine.training_intelligence.contracts import Frozen
from ..core.config import Settings
from ..core.schemas import SourceCitation
from .contracts import BlueprintSlide, SlideBlueprint, SlideDimensions, VoiceValidationReport
from .narrator import NarrationDraft
from .service import synthesize_from_internal_blueprint
from .shadow_narration import Narration, build_speech_contexts, fingerprint, verify_narration


class AudioOptions(Frozen):
    provider: Literal["kokoro_onnx","piper_tts"] = "piper_tts"
    voice: str | None = Field(None,pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$")
    max_segments: int = Field(24,ge=1,le=60)
    max_characters: int = Field(16000,ge=1,le=30000)


def _decode(value):
    data = b64decode(value["wav"],validate=True)
    if not data or sha256(data).hexdigest() != value["audio_digest"]:
        raise ValueError("Audio digest differs")
    with wave.open(BytesIO(data),"rb") as reader:
        frames = reader.getnframes()
        rate = reader.getframerate()
        if (reader.getnchannels()!=1 or reader.getsampwidth()!=2 or frames<=0 or rate<8000
                or len(reader.readframes(frames+1))!=frames*2):
            raise ValueError("Invalid PCM WAV")
    if round(frames*1000/rate) != value["measured_ms"] or rate!=value["sample_rate"]:
        raise ValueError("Audio duration or sample rate differs")
    return data


def _wav(data, duration, sample_rate):
    return dict(wav=b64encode(data).decode("ascii"),audio_digest=sha256(data).hexdigest(),
                measured_ms=duration,sample_rate=sample_rate)


def _within_limits(narration, audio):
    if (len(narration.segments)>audio.max_segments
            or sum(len(s.spoken) for s in narration.segments)>audio.max_characters):
        raise ValueError("Local audio resource reservation denied")


def synthesize_shadow(narration:Narration, audio:AudioOptions, *, provider=None):
    verify_narration(narration,narration.lesson,narration.options)
    _within_limits(narration,audio)
    if provider is not None and provider.provider_id != audio.provider:
        raise ValueError("Local provider does not match authorized engine")
    lesson = narration.lesson
    contexts = build_speech_contexts({s.number:[p.text for p in s.teaching] for s in lesson.slides},
                                     narration.options.locale)
    identity = fingerprint(lesson.model_dump(mode="json"))
    drafts = [NarrationDraft(segment_id=f"narration-{s.number}",slide_id=s.slide_id,slide_number=s.number,
                             granularity="slide",target_element_id=None,script_raw=s.text,script_spoken=s.spoken,
                             # The voice package keeps its own copy of the citation contract.
                             req_ids=list(s.requirement_ids),source_citations=[
                                 SourceCitation.model_validate(c.model_dump()) for c in s.citations],
                             pronunciation_entries=list(s.pronunciation),speech_context=contexts[s.number])
              for s in narration.segments]
    blueprint = SlideBlueprint(blueprint_id=identity,sop_id="SHADOW-NARRATION",
        version="1.0",source_sha256=lesson.source_digest,watermark_banner="NOT APPROVED / INTERNAL REVIEW",
        slide_size_emu=SlideDimensions(width_emu=12192000,height_emu=6858000),
        slides=[BlueprintSlide(slide_id=s.id,slide_number=s.number,slide_title=s.title,lesson_kind="shadow_narration",
                               part_indicator="Single Slide",elements=[]) for s in lesson.slides])
    config = Settings(_env_file=None,llm_api_key="",tts_provider=audio.provider,tts_model_dir=None,
                      tts_inter_segment_pause_ms=250,tts_voice=None,tts_speed=narration.options.speed)
    result = synthesize_from_internal_blueprint(
        blueprint=blueprint,drafts=drafts,settings=config,presentation_id=identity,
        voice_id=audio.voice,speed=narration.options.speed,provider_id=audio.provider,provider=provider,
        include_mp3=False,validation_report=VoiceValidationReport(
            validation_status="PASS",is_sop_training_validated=False,no_question_rule_passed=True,
            eligibility_passed=False,source_traceability_complete=all(s.citations for s in narration.segments)),
    )
    segments = [
        dict(slide_id=source.slide_id,script_digest=source.script_digest,speech_digest=source.speech_digest,
             synthesis_status=manifest.generation_status,voice=manifest.voice_id,
             start_ms=manifest.start_ms,end_ms=manifest.end_ms,
             **_wav(result.segment_wav_bytes[manifest.segment_id],manifest.duration_ms,manifest.sample_rate_hz))
        for source,manifest in zip(narration.segments,result.narration_manifest.segments,strict=True)
    ]
    combined = _wav(result.combined_wav_bytes,result.timing_manifest.total_duration_ms,segments[0]["sample_rate"])
    manifest = dict(version="1.0",status="DRAFT_REVIEW_ONLY",audio_status="completed",
                    narration_digest=fingerprint(narration.model_dump(mode="json")),source_digest=lesson.source_digest,
                    presentation_digest=lesson.presentation_digest,provider=audio.provider,voice=segments[0]["voice"],
                    options=audio.model_dump(mode="json"),speed=narration.options.speed,pause_ms=250,
                    segments=segments,combined=combined)
    verify_audio(manifest,narration,audio)
    return manifest


def verify_audio(result, narration, audio):
    verify_narration(narration,narration.lesson,narration.options)
    _within_limits(narration,audio)
    if (result["narration_digest"]!=fingerprint(narration.model_dump(mode="json"))
            or result["source_digest"]!=narration.lesson.source_digest
            or result["presentation_digest"]!=narration.lesson.presentation_digest
            or result["options"]!=audio.model_dump(mode="json") or result["provider"]!=audio.provider
            or result["speed"]!=narration.options.speed or result["pause_ms"]!=250
            or (audio.voice is not None and result["voice"]!=audio.voice)
            or result["status"]!="DRAFT_REVIEW_ONLY" or result["audio_status"]!="completed"):
        raise ValueError("Audio is stale or incompatible with verified narration")
    tracks = []
    clock = 0
    for source, clip in zip(narration.segments,result["segments"],strict=True):
        if ((source.slide_id,source.script_digest,source.speech_digest)
                != (clip["slide_id"],clip["script_digest"],clip["speech_digest"])
                or clip["voice"]!=result["voice"] or clip["start_ms"]!=clock
                or clip["end_ms"]-clip["start_ms"]!=clip["measured_ms"]):
            raise ValueError("Audio slide, script or timing association changed")
        clock = clip["end_ms"] + result["pause_ms"]
        data = _decode(clip)
        with wave.open(BytesIO(data),"rb") as reader:
            tracks.append(reader.readframes(reader.getnframes()))
    data = _decode(result["combined"])
    rate = result["combined"]["sample_rate"]
    if any(clip["sample_rate"]!=rate for clip in result["segments"]):
        raise ValueError("Audio sample rates differ")
    with wave.open(BytesIO(data),"rb") as reader:
        if reader.readframes(reader.getnframes()) != (b"\0\0"*(rate*250//1000)).join(tracks):
            raise ValueError("Combined narration differs from the ordered verified audio segments")
