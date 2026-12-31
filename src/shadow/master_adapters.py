"""Thin, offline adapters for the existing verified training services."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory

from src.assessment import shadow as assessment_shadow
from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine.eligibility import evaluate_eligibility
from src.validation.source_grounding_gate import SourceGroundingReport, validate_source_grounding
from src.prompt_engine.training_intelligence.contracts import Budget, Result
from src.prompt_engine.training_intelligence.design import _prepare, _verify_delivery, design_instruction
from src.prompt_engine.training_intelligence.design_contracts import InstructionalDesignPackage
from src.prompt_engine.training_intelligence.evidence_index import build
from src.prompt_engine.training_intelligence.handoff import build_handoff
from src.prompt_engine.training_intelligence.orchestrator import analyze
from src.prompt_engine.training_intelligence.presentation import (
    PresentationPlan, _validate_plan, compile_presentation, plan_presentation, validate_external_prompt,
)
from src.prompt_engine.training_intelligence.presentation_titles import correct_slide_titles
from src.prompt_engine.training_intelligence.reconciliation import INJECTION, dependencies
from src.prompt_engine.training_intelligence.wire import request_v2
from src.voice_generator.src.voice_engine.shadow_audio import synthesize_shadow, verify_audio
from src.voice_generator.src.voice_engine.shadow_narration import (
    Narration, NarrationOptions, ReviewNarration, narrate, verify_narration,
)
from .master_store import digest, encoded
from .narration_inputs import from_blueprint, from_plan, from_pptx, from_script


class ReviewRequired(ValueError):
    def __init__(self, code, evidence=()):
        super().__init__(code)
        self.code = code
        self.evidence = tuple(sorted(evidence))


@dataclass(frozen=True)
class Inputs:
    package: IntermediateJSONPackage | None = None
    pdf: bytes | None = None
    pptx: bytes | None = None
    blueprint: dict | None = None
    selection: dict | None = None
    instruction: dict | None = None
    presentation: dict | None = None
    first_stage: dict | None = None
    narration_json: dict | None = None


class _LocalSelection:
    """Preserve eligible source text in shadow mode using the existing indexed gate."""
    protocol = "2.1"

    def __call__(self, payload, limit):
        _, compact, decode = request_v2(payload, indexed=True)
        rows = []
        for target in compact["targets"]:
            text = target["parent_text"]
            if INJECTION.search(text):
                disposition = "REVIEW_REQUIRED"
            elif target["module"] == "annex":
                disposition = "SUPPORTING_REFERENCE"
            else:
                disposition = "TEACH_DIRECTLY"
            rows.append(dict(id=target["id"], span_id=target["span_id"], disposition=disposition))
        return decode({"items": rows}, {})


def _source(inputs, settings):
    package = inputs.package
    if inputs.first_stage is not None and (inputs.pdf is None or package is not None):
        raise ValueError("First-stage replay requires a PDF and no Intermediate JSON")
    if package is None and inputs.first_stage is None:
        raise ReviewRequired("offline_first_stage_replay_required")
    grounding = None
    if inputs.pdf is not None:
        from src.api.main import ingest_sop_pdf

        expected = (package.document_metadata.source_sha256 if package else inputs.first_stage["source_sha256"])
        if sha256(inputs.pdf).hexdigest() != expected:
            raise ValueError("PDF does not match the replayed classification and extraction")
        with TemporaryDirectory(prefix="shadow-sop-") as folder:
            path = Path(folder) / "source.pdf"
            path.write_bytes(inputs.pdf)
            parsed = ingest_sop_pdf(path, settings)
            if package is None:
                package = _replay_extraction(parsed, settings, inputs.first_stage)
            grounding = validate_source_grounding(parsed, package, strict=True, verify_claims=True,
                                                   verify_sequence=True, raise_on_strict=False)
        if not grounding.passed or grounding.status != "PASS":
            raise ReviewRequired("source_grounding_requires_review")
    return {"package": package.model_dump(mode="json"),
            "grounding": grounding.model_dump(mode="json") if grounding else None}


def _replay_extraction(parsed, settings, replay):
    from src.first_stage.classifier import classify_sop
    from src.first_stage.mapper import map_parsed_sop_to_package

    rows = iter(replay["calls"])

    def complete(*, response_model, messages, **options):
        entry = next(rows, None)
        request = {"schema": response_model.__name__, "messages": messages, "options": options}
        if not entry or entry["request_digest"] != digest(request):
            raise ValueError("First-stage replay diverged from the verified extraction request")
        return response_model.model_validate(entry["response"])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    classification = classify_sop(parsed, settings, llm_client=client)
    package = map_parsed_sop_to_package(parsed, classification, settings, llm_client=client)
    if next(rows, None) is not None:
        raise ValueError("First-stage replay has unused responses")
    return package


def _source_contract(value, inputs, settings):
    if inputs.package is None and inputs.first_stage is None:
        raise ReviewRequired("offline_first_stage_replay_required")
    package = IntermediateJSONPackage.model_validate(value["package"])
    if inputs.package is not None and package != inputs.package:
        raise ValueError("Source package differs from workspace input")
    if inputs.pdf is not None and package.document_metadata.source_sha256 != sha256(inputs.pdf).hexdigest():
        raise ValueError("Verified package is incompatible with the supplied PDF")
    evaluate_eligibility(package, settings)
    if bool(value["grounding"]) != (inputs.pdf is not None):
        raise ValueError("Source grounding is incompatible")
    grounding = SourceGroundingReport.model_validate(value["grounding"]) if value["grounding"] else None
    if grounding and (grounding.sop_id != package.document_metadata.sop_id
                      or not grounding.passed or grounding.status != "PASS"):
        raise ReviewRequired("source_grounding_requires_review")
    return package, grounding


def _check_source(package, settings, grounding):
    inventory = build(package, settings, grounding)
    active = {row.id: row for row in inventory.units if row.eligible}
    if any(INJECTION.search(row.original) for row in active.values()):
        raise ReviewRequired("untrusted_source_instruction")
    conflicts = {eid for edge in dependencies(active) if edge.kind == "conflict"
                 for eid in (edge.source, edge.target)}
    if conflicts:
        raise ReviewRequired("source_conflict", conflicts)


def _verified_selection(package, settings, selection, grounding):
    handoff = build_handoff(package, settings, selection, grounding=grounding)
    active = {row.id: row for row in selection.inventory.units if row.eligible}
    conflicts = {eid for edge in dependencies(active) if edge.kind == "conflict"
                 for eid in (edge.source, edge.target)}
    if conflicts:
        raise ReviewRequired("source_conflict", conflicts)
    if handoff.unresolved_ids or selection.inventory.inaccessible:
        raise ReviewRequired("unresolved_selection", handoff.unresolved_ids)
    if any(INJECTION.search(row.original) for row in active.values()):
        raise ReviewRequired("untrusted_source_instruction")
    if not handoff.units:
        raise ReviewRequired("no_verified_teaching")


def _params(request):
    branding = request.branding.profile.settings if request.branding else None
    logo = request.branding.logo if request.branding else None
    return branding, logo


def _narration(inputs, settings):
    from src.voice_generator.src.core.config import Settings as VoiceSettings
    from src.voice_generator.src.voice_engine.adapters.ppt_adapter import build_sop_voice_blueprint
    from src.voice_generator.src.voice_engine.blueprint import normalize_external_blueprint
    from src.voice_generator.src.voice_engine.contracts import ExternalSlideBlueprint
    from src.voice_generator.src.voice_engine.narrator import build_narration_for_external_blueprint
    from src.voice_generator.src.voice_engine.presentation import (
        PresentationPreviewOptions, preview_presentation, read_presentation,
    )

    if inputs.pptx is not None:
        source = read_presentation(BytesIO(inputs.pptx), "upload.pptx")
        preview = preview_presentation(source, PresentationPreviewOptions(narration_mode="deterministic"),
                                       VoiceSettings(llm_api_key="", llm_base_url=None))
        if not any(s.narration_status == "ready" for s in preview.slides) or any(
            s.narration_status not in {"ready", "skipped"} for s in preview.slides
        ):
            raise ReviewRequired("narration_source_review")
        return {"kind": "legacy_pptx_script", "status": "DRAFT_REVIEW_ONLY",
                "source_digest": source.source_sha256, "watermark": preview.watermark_banner,
                "scripts": [{"slide": s.slide_number, "script": s.script} for s in preview.slides if s.script]}
    ext = (ExternalSlideBlueprint.model_validate(inputs.blueprint) if inputs.blueprint is not None
           else build_sop_voice_blueprint(inputs.package, settings))
    if ext.allow_unapproved_draft_review and not settings.allow_unapproved_draft_review:
        raise ReviewRequired("narration_draft_not_authorized")
    normalized, issues, _ = normalize_external_blueprint(ext)
    drafts, errors, passed = build_narration_for_external_blueprint(ext, normalized)
    if not drafts or not passed or any(issue.severity == "error" for issue in (*issues, *errors)):
        raise ReviewRequired("narration_source_review")
    return {"kind": "legacy_blueprint_script", "status": "DRAFT_REVIEW_ONLY",
            "source_digest": ext.source_sha256, "watermark": "NOT APPROVED / INTERNAL REVIEW",
            "scripts": [{"slide": row.slide_number, "script": row.script_raw,
                         "citations": [c.model_dump(mode="json") for c in row.source_citations]}
                        for row in drafts]}


class Adapters:
    def __init__(self, inputs, request):
        self.inputs = inputs
        self.request = request
        # Explicit local settings avoid reading or forwarding ambient provider credentials.
        self.settings = Settings(_env_file=None, llm_api_key="", llm_base_url=None,
                                 ingestion_provider="pdf_reader",
                                 llm_model="gpt-5.6-luna", llm_provider="openai",
                                 llm_rate_limit_max_retries=0, llm_request_interval_seconds=0,
                                 allow_unapproved_draft_review=request.allow_draft,
                                 max_requirements_per_slide=request.max_per_slide)

    def _contracts(self, values):
        package, grounding = _source_contract(values["source"], self.inputs, self.settings)
        selection = Result.model_validate(values["selection"]) if "selection" in values else None
        design = (InstructionalDesignPackage.model_validate(values["instruction"])
                  if "instruction" in values else None)
        return package, grounding, selection, design

    def invoke(self, stage, values):
        if stage == "source":
            return _source(self.inputs, self.settings)
        if stage == "narration":
            if self.request.version=="1.0":
                return self._legacy_narration(values)
            try:
                return narrate(self._lesson(values),self.request.narration or NarrationOptions()).model_dump(mode="json")
            except ReviewNarration as exc:
                raise ReviewRequired(str(exc)) from exc
        if stage == "audio":
            return synthesize_shadow(Narration.model_validate(values["narration"]),self.request.audio)
        package, grounding, selection, design = self._contracts(values)
        if stage == "selection":
            result = analyze(package, self.settings, _LocalSelection(), grounding=grounding,
                             budget=Budget(repairs=0), conditional_controls=True, semantic_recovery=True)
            return result.model_dump(mode="json")
        if stage == "instruction":
            return design_instruction(package, self.settings, selection, grounding=grounding).model_dump(mode="json")
        if stage == "presentation":
            return plan_presentation(package, self.settings, selection, design, grounding=grounding,
                                     version="1.4").model_dump(mode="json")
        if stage in {"static", "interactive"}:
            plan = PresentationPlan.model_validate(values["presentation"])
            branding, logo = _params(self.request)
            # Branding applies at compilation, allowing the certified layout to be reused.
            from src.prompt_engine.branding_prompt import build_branding_prompt_section

            if branding:
                plan = plan.model_copy(update={"branding": build_branding_prompt_section(
                    branding, package.document_metadata, logo=logo, watermark_required=True).markdown})
            titles = correct_slide_titles(plan)
            prompt = compile_presentation(package, self.settings, selection, design, plan, grounding=grounding,
                                          branding=branding, logo=logo, interactive=stage=="interactive",
                                          title_plan=titles.plan)
            return {"prompt": prompt, "title_corrections": list(titles.events)}
        if stage == "assessment":
            if self.request.version == "1.2":
                prepared = self._assessment(package, grounding, selection, design)
                return assessment_shadow.assemble_draft(prepared, assessment_shadow.default_choices(prepared))
            from src.assessment.service import generate_assessment

            return generate_assessment(package, self.settings, count=self.request.assessment_count, mode="demo")
        raise ValueError("Unregistered capability")

    def verify(self, stage, value, values):
        if stage == "source":
            package, grounding = _source_contract(value, self.inputs, self.settings)
            _check_source(package, self.settings, grounding)
            return
        if stage == "narration":
            if self.request.version in {"1.1", "1.2"}:
                verify_narration(Narration.model_validate(value),self._lesson(values),
                                 self.request.narration or NarrationOptions())
            elif value != self._legacy_narration(values):
                raise ValueError("Saved narration differs from verified legacy source preview")
            return
        if stage == "audio":
            verify_audio(value,Narration.model_validate(values["narration"]),self.request.audio)
            return
        package, grounding, selection, design = self._contracts(values)
        if stage == "selection":
            _verified_selection(package, self.settings, Result.model_validate(value), grounding)
        elif stage == "instruction":
            design = InstructionalDesignPackage.model_validate(value)
            _, _, _, edges, unresolved, targets = _prepare(package, self.settings, selection, grounding)
            if unresolved:
                raise ReviewRequired("unresolved_instruction", unresolved)
            _verify_delivery(design, targets, edges)
            if (design.source_digest != selection.inventory.digest
                    or design.approval_status != package.review_status.approval_status):
                raise ValueError("Instructional source or approval mismatch")
        elif stage == "presentation":
            _validate_plan(package, self.settings, selection, design,
                           PresentationPlan.model_validate(value), grounding, None, None)
        elif stage == "assessment":
            if self.request.version == "1.2":
                assessment_shadow.verify_draft(self._assessment(package, grounding, selection, design), value)
                return
            from src.assessment.engine import validate
            from src.assessment.service import ANSWER_KEY_FIELDS, LEARNER_FIELDS

            evaluate_eligibility(package, self.settings)
            questions = value["quiz_package"]["questions"]
            report = validate(value["assessment_blueprint"], questions, "demo")
            # Rebuild the package-bound draft and compare all derived records on reuse.
            if (value["status"] != "DRAFT_REVIEW_ONLY" or report["structural_status"] != "PASS"
                    or not questions or value["learner_quiz"]["items"] != [
                        {field: q.get(field) for field in LEARNER_FIELDS} for q in questions]
                    or value["answer_key"]["items"] != [
                        {field: q.get(field) for field in ANSWER_KEY_FIELDS} for q in questions]
                    or value != self.invoke(stage, values)):
                raise ValueError("Assessment draft failed independent validation")
        elif stage in {"static", "interactive"}:
            from src.prompt_engine.branding_prompt import build_branding_prompt_section

            plan = PresentationPlan.model_validate(values["presentation"])
            branding, logo = _params(self.request)
            if branding:
                plan = plan.model_copy(update={"branding": build_branding_prompt_section(
                    branding, package.document_metadata, logo=logo, watermark_required=True).markdown})
            titles = correct_slide_titles(plan)
            validate_external_prompt(value["prompt"], package, self.settings, selection, design, plan,
                                     grounding=grounding, branding=branding, logo=logo,
                                     interactive=stage=="interactive", title_plan=titles.plan)
            if encoded(value["title_corrections"]) != encoded(titles.events):
                raise ValueError("Prompt correction record differs from the certified titles")

    def _assessment(self, package, grounding, selection, design):
        try:
            return assessment_shadow.prepare(
                package, self.settings, count=self.request.assessment_count, scope=self.request.assessment_scope,
                grounding=grounding, selection=selection, design=design,
            )
        except assessment_shadow.AssessmentReviewRequired as exc:
            raise ReviewRequired(str(exc), exc.evidence) from exc

    def _legacy_narration(self, values):
        if self.inputs.pptx is not None or self.inputs.blueprint is not None:
            return _narration(self.inputs,self.settings)
        package, _ = _source_contract(values["source"],self.inputs,self.settings)
        return _narration(Inputs(package=package),self.settings)

    def _lesson(self, values):
        if self.inputs.pptx is not None:
            return from_pptx(self.inputs.pptx)
        if self.inputs.blueprint is not None:
            return from_blueprint(self.inputs.blueprint,self.request.allow_draft)
        if self.inputs.narration_json is not None:
            return from_script(self.inputs.narration_json,self.request.allow_draft)
        package, _, _, design = self._contracts(values)
        return from_plan(package, PresentationPlan.model_validate(values["presentation"]), design)
