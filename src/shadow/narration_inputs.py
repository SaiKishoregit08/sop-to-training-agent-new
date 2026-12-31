"""Adapt the existing evidence boundaries to the Phase 5 narration sidecar."""
from io import BytesIO

from src.prompt_engine.training_intelligence.design_contracts import InstructionalDesignPackage
from src.prompt_engine.training_intelligence.presentation import PresentationPlan
from src.prompt_engine.training_intelligence.reconciliation import INJECTION
from src.voice_generator.src.core.config import Settings
from src.voice_generator.src.voice_engine.blueprint import normalize_external_blueprint
from src.voice_generator.src.voice_engine.contracts import ExternalSlideBlueprint, NarrationInputRequest
from src.voice_generator.src.voice_engine.narrator import build_narration_for_input_segments
from src.voice_generator.src.voice_engine.presentation import (
    PresentationPreviewOptions, preview_presentation, read_presentation,
)
from src.voice_generator.src.voice_engine.shadow_narration import (
    Lesson, ReviewNarration, SlideEvidence, Teaching, fingerprint,
)


def from_plan(package, plan:PresentationPlan, design:InstructionalDesignPackage):
    objectives = {item.id:item for item in design.objectives}
    slides = []
    for i,slide in enumerate(plan.slides,1):
        focus = "; ".join(dict.fromkeys(objectives[key].focus for key in slide.objectives))
        points = tuple(Teaching(text=p.original,citations=(p.citation,),requirement_ids=(p.requirement_id,),
                                limits=p.limits,exceptions=p.exceptions,
                                protected=tuple(f[2] for f in p.protected_facts)) for p in slide.points)
        slides.append(SlideEvidence(id=slide.id,number=i,title=slide.title,focus=focus,teaching=points))
    return Lesson(grounding="sop_plan",source_digest=plan.source_digest,
                  presentation_digest=fingerprint([s.model_dump(mode="json") for s in plan.slides]),
                  revision=plan.revision,approval=design.approval_status,title=package.document_metadata.title,
                  slides=tuple(slides))


def from_pptx(data):
    deck = read_presentation(BytesIO(data),"shadow.pptx")
    view = preview_presentation(deck,PresentationPreviewOptions(narration_mode="deterministic"),
                                Settings(_env_file=None,llm_api_key="",llm_base_url=None))
    slides = []
    for actual, checked in zip(deck.slides,view.slides,strict=True):
        if any(INJECTION.search(row.text) for row in actual.evidence) or INJECTION.search(actual.source_notes or ""):
            raise ReviewNarration("unsafe_deck_instruction")
        if checked.narration_status == "skipped":
            continue
        if checked.narration_status != "ready" or checked.needs_description or actual.extraction_failed:
            raise ReviewNarration("deck_visual_or_source_requires_review")
        points = tuple(Teaching(text=row.text,citations=tuple(row.source_citations),
                                requirement_ids=tuple(row.req_ids))
                       for row in actual.evidence if row.kind in {"text","table","chart","diagram"} and row.text.strip())
        if not points:
            raise ReviewNarration("no_visible_deck_evidence")
        slides.append(SlideEvidence(id=f"deck-{actual.slide_number}",number=actual.slide_number,
                                    title=actual.title or "",teaching=points,
                                    supplementary=(actual.source_notes,) if actual.source_notes else ()))
    return Lesson(grounding="deck",source_digest=deck.source_sha256,presentation_digest=deck.source_sha256,
                  approval="UNKNOWN",title=next((s.title for s in slides if s.title),""),slides=tuple(slides))


def from_blueprint(payload, allow_draft):
    ext = ExternalSlideBlueprint.model_validate(payload)
    if ext.allow_unapproved_draft_review and not allow_draft:
        raise ReviewNarration("blueprint_draft_permission_required")
    blueprint, issues, _ = normalize_external_blueprint(ext)
    if any(issue.severity=="error" or issue.code in {"UNSUPPORTED_OR_UNDESCRIBED_VISUAL", "MISSING_SOURCE_REFERENCE"}
           for issue in issues):
        raise ReviewNarration("blueprint_source_requires_review")
    slides = []
    for slide in blueprint.slides:
        content = tuple(Teaching(text=e.text,requirement_ids=tuple(e.req_ids),citations=tuple(e.source_citations))
                        for e in slide.elements if e.text.strip())
        if content:
            slides.append(SlideEvidence(id=f"blueprint-{slide.slide_number}",number=slide.slide_number,
                                        title=slide.slide_title,teaching=content))
    key = fingerprint(ext.model_dump(mode="json"))
    return Lesson(grounding="blueprint",source_digest=ext.source_sha256 or key,presentation_digest=key,
                  revision=ext.version or "",approval=ext.approval_status or "UNKNOWN",title=ext.title,slides=tuple(slides))


def from_script(payload, allow_draft):
    request = NarrationInputRequest.model_validate(payload)
    if request.is_training_sop and (request.approval_status != "APPROVED" and not allow_draft):
        raise ReviewNarration("script_draft_permission_required")
    drafts = build_narration_for_input_segments(request)
    teaching = {}
    for item in drafts:
        # Supplied script is the user's authored content, not an SOP evidence certification.
        teaching.setdefault(item.slide_number,[]).append(Teaching(text=item.script_raw))
    slides = tuple(SlideEvidence(id=f"script-{number}",number=number,title="",
                                 teaching=tuple(items)) for number,items in sorted(teaching.items()))
    key = fingerprint(request.model_dump(mode="json"))
    return Lesson(grounding="provided_script",source_digest=key,presentation_digest=key,
                  approval="UNVERIFIED",title=request.title,slides=slides)
