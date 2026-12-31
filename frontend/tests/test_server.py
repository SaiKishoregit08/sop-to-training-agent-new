"""Browser fixture server. Real engine, synthetic inputs, and no external network calls."""

from functools import partial
import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

from fastapi import HTTPException
from fastapi.responses import Response
import pymupdf
from pptx import Presentation

from src.adapters.ppt_api_client import PPTGenerationResponse
from src.api import actual_ppt, main, workbench
from src.api.branding_settings import get_branding_store
from src.assessment import engine as assessment
from src.branding.repository import BrandingStore
from src.core.config import Settings, get_settings
from src.first_stage import classifier, mapper
from src.ppt_builder import instructional_designer, teaching_units
from src.ppt_builder.animation_com import AnimationUnavailable
from src.prompt_engine import interactive_designer, video_narrator
from src.shadow import master_adapters
from src.voice_generator.src.voice_engine.api import get_standalone_voice_provider, workbench_voice_app
from src.voice_generator.src.core.config import Settings as VoiceSettings, get_settings as get_voice_settings
from src.voice_generator.src.voice_engine import presentation
from src.voice_generator.src.voice_engine.contracts import PresenterCoverage
from src.voice_generator.src.voice_engine.presenter import SemanticReview
from src.voice_generator.src.voice_engine.providers import SynthesizedAudio
from tests.test_phase83_acceptance import cleaning_pdf, cleaning_completion
from tests.test_prompt_scope import LONG as chapters_pdf
from tests.test_training_designer import _replay_storyboard
from tests.test_powerpoint_voice import presenter_draft, voice_presentation_fixture


class MockPowerPointProvider:
    async def generate_presentation(self, request):
        assert request.total_slides > 0 and not request.fetch_images
        return PPTGenerationResponse(status="accepted", job_id="fixture-job",
                                     download_url="https://example.invalid/training.pptx",
                                     slides_requested=request.total_slides, provider_response={"fixture": True})


class FixtureVoiceProvider:
    provider_id = "kokoro_onnx"
    default_voice = "af_heart"
    license_spdx = "Test fixture"

    def available_voices(self):
        return ("af_heart", "am_michael")

    def synthesize(self, text, *, voice_id, speed):
        pcm = (b"\x01\x00\xff\xff" * 3000)
        return SynthesizedAudio(pcm, 24000, 250, voice_id)


def animation_unavailable(*args):
    raise AnimationUnavailable("Test fixture simulates a server without a desktop session.")


output = TemporaryDirectory(prefix="sop_workbench_browser_")
settings = Settings(_env_file=None, llm_api_key="fixture-only", ppt_api_key="fixture-only",
                    ppt_api_url="https://example.invalid", hybrid_workspace=str(Path(output.name) / "hybrid"))
workbench.app.dependency_overrides[get_settings] = lambda: settings
main.app.dependency_overrides[get_settings] = lambda: settings
main.app.dependency_overrides[main.get_output_dir] = lambda: Path(output.name)
main.app.dependency_overrides[get_branding_store] = lambda: BrandingStore(Path(output.name) / "branding.sqlite3")
main.app.dependency_overrides[main.get_ppt_client] = MockPowerPointProvider
workbench_voice_app.dependency_overrides[get_standalone_voice_provider] = FixtureVoiceProvider
workbench_voice_app.dependency_overrides[get_voice_settings] = lambda: VoiceSettings(
    _env_file=None, llm_api_key="fixture-only", llm_model="gpt-4o-mini", openai_model="gpt-5.6-luna",
)
fixture_source = presentation.read_presentation(BytesIO(voice_presentation_fixture()), "fixture.pptx")
fixture_scripts = {slide.slide_number: slide.script for slide in presentation.preview_presentation(
    fixture_source, presentation.PresentationPreviewOptions(), VoiceSettings(_env_file=None),
).slides}


def fixture_presenter(settings, prompt, payload, model):
    if model is presentation.PresenterQualityReview:
        findings = ["S1 repeats the topic instead of teaching the action."] if payload["script"].startswith("The transfer is the topic.") else []
        return model(findings=findings)
    if model is presentation.PresenterDraft:
        return presenter_draft(payload, (
            "As you complete the transfer, keep the container sealed and finish the move within 30 minutes. "
            "Then enter the temperature in the transfer log."
            if payload["title"] == "Cold transfer" else fixture_scripts[payload["slide_number"]].replace("2 to 8°C", "20 to 80°C")
        ))
    parts = ["finish the move within 30 minutes", "enter the temperature in the transfer log", "keep the container sealed"]
    return SemanticReview(findings=[], coverage=[
        PresenterCoverage(fact_id=fact["fact_id"], excerpts=[part])
        for fact, part in zip(payload["evidence"], parts, strict=True)
    ])


presentation.request_narration_json = fixture_presenter
for module in (classifier, mapper, instructional_designer, teaching_units, video_narrator, interactive_designer):
    module.create_instructor_client = lambda _settings: object()
classifier.call_structured_completion = cleaning_completion
mapper.call_structured_completion = cleaning_completion
instructional_designer.call_structured_completion = _replay_storyboard


def replay_teaching(client, *, settings, response_model, messages):
    payload = json.loads(messages[-1]["content"])
    return response_model(unit_id=payload["unit_id"], wording=payload["wording"])


teaching_units.call_structured_completion = replay_teaching
video_narrator.call_structured_completion = lambda client, *, settings, response_model, messages: response_model(
    avatar_and_layout="Presenter beside the source actions.", on_screen_points=[],
    spoken_narration="Follow the cited source actions.",
)
interactive_designer.call_structured_completion = lambda client, *, settings, response_model, messages: response_model(
    slides=[]
)
assessment.llm = lambda plan, llm_config: assessment.demo(plan)
assessment._call_llm_prompt = lambda prompt, config: []
workbench.request_rankings = lambda catalogs, settings: ({}, [{"attempted": True, "status": "fixture"}])
actual_ppt.animate_file = animation_unavailable


class FixturePiperProvider(FixtureVoiceProvider):
    provider_id = "piper_tts"


def paced(invoke):
    """Give each hybrid step a visible duration so a browser test can stop a run in progress."""
    def run(self, stage, values, **options):
        sleep(0.4)
        return invoke(self, stage, values, **options)
    return run


master_adapters.Adapters.invoke = paced(master_adapters.Adapters.invoke)
master_adapters.synthesize_shadow = partial(master_adapters.synthesize_shadow, provider=FixturePiperProvider())


standard_extraction = main.extract_uploaded_pdf


def extraction(content, filename, settings, strict_grounding=False, **options):
    """The longer chapter fixture has no recorded model replies, so it is read with the offline inventory."""
    if content != chapters_pdf:
        return standard_extraction(content, filename, settings, strict_grounding, **options)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "source.pdf"
        path.write_bytes(content)
        parsed = main.ingest_sop_pdf(path, settings, asset_directory=Path(folder) / "assets")
    package = main.extract_pdf_inventory(parsed, settings, verified_category="T05-01")
    return package, main.validate_source_grounding(parsed, package, strict=strict_grounding), ()


main.extract_uploaded_pdf = extraction


@workbench.app.get("/test-fixtures/{name}")
def fixture(name: str):
    if name == "chapters.pdf":
        return Response(chapters_pdf, media_type="application/pdf")
    if name in {"voice.pptx", "voice-single.pptx", "voice-phase1.pptx"}:
        data = voice_presentation_fixture(single_slide=name == "voice-single.pptx")
        if name == "voice-phase1.pptx":
            deck = Presentation(BytesIO(data))
            deck.slides.add_slide(deck.slide_layouts[6])
            buffer = BytesIO()
            deck.save(buffer)
            data = buffer.getvalue()
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation")
    if name == "approved.pdf":
        return Response(cleaning_pdf(), media_type="application/pdf")
    if name == "scan.pdf":
        with pymupdf.open() as doc:
            doc.new_page()
            return Response(doc.tobytes(), media_type="application/pdf")
    if name == "approved.json":
        return Response((workbench.ROOT / "templates/categories/t05_08_material.json").read_bytes(),
                        media_type="application/json")
    raise HTTPException(404)


# The default engine mount comes last and would otherwise capture fixture requests.
workbench.app.routes.insert(0, workbench.app.routes.pop())
app = workbench.app
