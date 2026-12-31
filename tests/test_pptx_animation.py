"""Exercise animation selection, saved-file checks and desktop fallback."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
import pytest

from src.core.config import Settings
from tests.pdf_samples import source_package, source_pdf
from src.ingestion.source_visuals import extract_source_visual_inventory
from src.ppt_builder import build_powerpoint
from src.ppt_builder import animation_com
from src.ppt_builder.animation_metadata import read_deck_state
from src.ppt_builder.animation_policy import AnimationOptions, Effect, slide_effects


@pytest.fixture(scope="module")
def static_deck(tmp_path_factory):
    package = source_package()
    assets = tmp_path_factory.mktemp("animation-source-visuals")
    pdf = source_pdf("SOP-ENG-047")
    result = build_powerpoint(package, Settings(_env_file=None), asset_root=assets,
                              visual_inventory=extract_source_visual_inventory(pdf, package, assets))
    assert result.final_validation.automated_checks_passed
    return result.content


@pytest.fixture
def input_deck(static_deck, tmp_path):
    source, report, output = (tmp_path / name for name in ("static.pptx", "validation.json", "animated.pptx"))
    source.write_bytes(static_deck)
    report.write_text(json.dumps({
        "automated_checks_passed": True, "pptx_sha256": sha256(static_deck).hexdigest(),
        "validation_status": "REVIEW REQUIRED", "approval": "SME_QA_REVIEW_REQUIRED",
        "grounding": {"status": "REVIEW REQUIRED", "issues": [{"message": "Confirm source wording."}]},
    }), encoding="utf-8")
    return source, report, output


def test_policy_uses_semantic_order_and_protects_source_images(static_deck):
    deck = read_deck_state(static_deck)
    options = AnimationOptions(fade_seconds=0.4)
    effects = [slide_effects(slide, options) for slide in deck.slides]
    assert effects[0] == (Effect("Cover_Title", "fade", "with_previous", 0.4),)
    assert sum(any(item.shape == "Section_Title" for item in page) for page in effects) == sum(
        any(shape.name == "Section_Title" for shape in page.shapes) for page in deck.slides
    )
    assert any(item.shape == "Section_Title" for page in effects for item in page)
    flow = next([item for item in page if item.shape.startswith("Flow_")]
                for page in effects if any(item.shape == "Flow_Connector_01" for item in page))
    assert [item.shape for item in flow[:3]] == ["Flow_Node_01", "Flow_Node_02", "Flow_Connector_01"]
    assert [item.trigger for item in flow[:3]] == ["click", "click", "with_previous"]
    for slide, page in zip(deck.slides, effects, strict=True):
        if any(shape.kind == MSO_SHAPE_TYPE.PICTURE for shape in slide.shapes):
            assert page == ()
        assert not any(item.shape.startswith("Critical_Warning") for item in page)
    table = next(slide for slide in deck.slides if any(s.name == "Technical_Table" for s in slide.shapes))
    assert all(effect.shape != "Technical_Table" for effect in slide_effects(table, options))
    assert any(effect.shape == "Technical_Table" for effect in slide_effects(table, AnimationOptions(animate_tables=True)))


class Sequence:
    def __init__(self):
        self.effects = []

    @property
    def Count(self):
        return len(self.effects)

    def Item(self, index):
        return self.effects[index - 1]

    def AddEffect(self, shape, effect_id, level, trigger):
        assert level == 0
        effect = SimpleNamespace(
            Shape=shape, EffectType=effect_id, Timing=SimpleNamespace(TriggerType=trigger), Exit=0,
            EffectInformation=SimpleNamespace(AfterEffect=0),
        )
        effect.Delete = lambda: self.effects.remove(effect)
        self.effects.append(effect)
        return effect


def test_repeated_com_application_replaces_managed_effects():
    sequence = Sequence()
    slide = SimpleNamespace(
        TimeLine=SimpleNamespace(MainSequence=sequence, InteractiveSequences=SimpleNamespace(Count=0)),
        Shapes=SimpleNamespace(Item=lambda name: SimpleNamespace(Name=name)),
        SlideShowTransition=SimpleNamespace(),
    )
    options = AnimationOptions()
    plan = (Effect("Flow_Node_01", "fade", "click", 0.25), Effect("Flow_Node_02", "fade", "click", 0.25),
            Effect("Flow_Connector_01", "appear", "with_previous", 0))
    for _ in range(2):
        animation_com._apply_effects(slide, plan, options)
        animation_com._verify_effects(slide, plan, options)
    assert sequence.Count == len(plan)
    assert slide.SlideShowTransition.AdvanceOnTime == 0


@pytest.mark.parametrize("error", [animation_com.AnimationUnavailable("PowerPoint missing"), OSError("COM error")])
def test_desktop_failure_leaves_static_fallback(input_deck, monkeypatch, error):
    source, report, output = input_deck

    def fail(path, plan, options):
        path.write_bytes(b"partial save")
        raise error

    monkeypatch.setattr(animation_com, "_round_trip", fail)
    digest = sha256(source.read_bytes()).hexdigest()
    with pytest.raises(type(error), match=str(error)):
        animation_com.animate_file(source, report, output, AnimationOptions())
    assert not output.exists() and not output.with_suffix(".validation.json").exists()
    assert sha256(source.read_bytes()).hexdigest() == digest


@pytest.mark.parametrize("damage", ["text", "citation", "image", "notes"])
def test_readback_rejects_modified_powerpoint_content(input_deck, monkeypatch, damage):
    source, report, output = input_deck

    def process(path, plan, options):
        edited = Presentation(BytesIO(path.read_bytes()))
        if damage == "notes":
            notes = next(slide.notes_slide.notes_text_frame for slide in edited.slides if slide.has_notes_slide)
            notes.text += "\nChanged"
        else:
            shapes = [shape for slide in edited.slides for shape in slide.shapes]
            if damage == "image":
                shot = next(shape for shape in shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE)
                shot.part.related_part(shot._pic.blip_rId)._blob += b"changed"
            elif damage == "citation":
                next(shape for shape in shapes if shape.name == "Chrome: visual citation").text = "Different source"
            else:
                step = next(shape for shape in shapes if shape.name.startswith("Flow_Node_"))
                step.text += "\n25 kg"
        edited.save(path)

    monkeypatch.setattr(animation_com, "_round_trip", process)
    with pytest.raises(ValueError, match="PowerPoint changed"):
        animation_com.animate_file(source, report, output, AnimationOptions())
    assert not output.exists()


def test_animation_reopens_and_preserves_review_findings(input_deck, monkeypatch):
    source, report, output = input_deck

    def save_copy(path, plan, options):
        Presentation(BytesIO(path.read_bytes())).save(path)

    monkeypatch.setattr(animation_com, "_round_trip", save_copy)
    saved_report = animation_com.animate_file(source, report, output, AnimationOptions())
    data = json.loads(saved_report.read_bytes())
    assert data["grounding"] == json.loads(report.read_bytes())["grounding"]
    assert data["validation_status"] == "REVIEW REQUIRED"
    assert data["approval"] == "SME_QA_REVIEW_REQUIRED"
    assert data["animation"]["playback_review_required"]
    assert data["pptx_sha256"] == sha256(output.read_bytes()).hexdigest()
    assert len(Presentation(output).slides) == len(Presentation(source).slides)
    with pytest.raises(FileExistsError):
        animation_com.animate_file(source, report, output, AnimationOptions())
    verified = []
    monkeypatch.setattr(animation_com, "_verify_existing", lambda path, plan, options: verified.append(plan))
    repeated = output.with_name("repeated.pptx")
    animation_com.animate_file(output, saved_report, repeated, AnimationOptions())
    assert verified and repeated.read_bytes() == output.read_bytes()


def test_report_mismatch_is_rejected_before_com(input_deck):
    source, report, output = input_deck
    source.write_bytes(b"unverified file")
    with pytest.raises(ValueError, match="SHA-256"):
        animation_com.animate_file(source, report, output, AnimationOptions())
    assert not output.exists()
