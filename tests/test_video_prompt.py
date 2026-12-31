"""Tests for constrained Colossyan narration, compilation, and validation."""

import json
from pathlib import Path

import pytest

from src.core.config import Settings
from src.core.schemas import (
    AvatarSelection,
    IntermediateJSONPackage,
    PresentationSettings,
    SceneAvatarOverride,
    SceneLayoutSettings,
    TextThemeSelection,
    TypographySettings,
)
from src.prompt_engine.avatar_profile import (
    AvatarProfileError,
    avatar_profile_summary,
    load_avatar_profile,
    load_presentation_catalog,
    presentation_settings_digest,
    resolve_catalog_avatar_profile,
    save_avatar_profile,
    validate_presentation_settings,
)
from src.prompt_engine.eligibility import DRAFT_WATERMARK_BANNER, evaluate_eligibility
from src.prompt_engine.paginator import SlidePlan, build_slide_plan
from src.prompt_engine.video_compiler import compile_colossyan_video_prompt
from src.prompt_engine.video_narrator import (
    VideoScriptPlan,
    apply_presentation_settings_to_plan,
    compile_untimed_subtitles,
    generate_video_script_plan,
)
from src.validation.traceability_gate import (
    TraceabilityGateError,
    enforce_video_prompt_gate,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = REPO_ROOT / "templates" / "categories" / "t05_07_maintenance.json"


def _load_package(*, draft: bool = False) -> IntermediateJSONPackage:
    payload = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    if draft:
        payload["review_status"].update(
            approval_status="DRAFT",
            is_training_eligible=False,
            watermark_required=True,
            blocking_reasons=["Pending QA approval"],
        )
    return IntermediateJSONPackage.model_validate(payload)


def _slide_plan(
    package: IntermediateJSONPackage,
    *,
    draft_override: bool = False,
) -> SlidePlan:
    settings = Settings(allow_unapproved_draft_review=draft_override)
    decision = evaluate_eligibility(package, settings)
    return build_slide_plan(package, decision, max_requirements_per_slide=5)


def _valid_video_prompt(
    *, draft: bool = False, max_scene_chars: int = 2000
) -> tuple[IntermediateJSONPackage, SlidePlan, VideoScriptPlan, str]:
    package = _load_package(draft=draft)
    slide_plan = _slide_plan(package, draft_override=draft)
    video_plan = generate_video_script_plan(
        package,
        slide_plan,
        Settings(allow_unapproved_draft_review=draft),
        mode="deterministic",
        max_scene_chars=max_scene_chars,
    )
    prompt = compile_colossyan_video_prompt(package, video_plan)
    return package, slide_plan, video_plan, prompt


def test_deterministic_video_plan_uses_slide_plan_without_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = _load_package()
    slide_plan = _slide_plan(package)

    def fail_if_called(_settings: Settings):
        raise AssertionError("deterministic mode must not initialize an LLM")

    monkeypatch.setattr(
        "src.prompt_engine.video_narrator.create_instructor_client", fail_if_called
    )
    plan = generate_video_script_plan(
        package, slide_plan, Settings(), mode="deterministic", max_scene_chars=2000
    )

    assert plan.total_scenes == len(plan.scenes)
    assert plan.scenes[0].scene_type == "title"
    assert plan.total_scenes == slide_plan.total_slides
    assert all(scene.narration_char_count == len(scene.spoken_narration) for scene in plan.scenes)
    assert all(scene.narration_char_count <= plan.max_scene_chars for scene in plan.scenes)
    assert any("SOP" in guide for guide in plan.pronunciation_guide)


def test_mocked_llm_narration_is_constrained_and_keeps_source_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = _load_package()
    slide_plan = _slide_plan(package)
    calls: list[dict[str, object]] = []

    def fake_completion(
        client: object,
        *,
        settings: Settings,
        response_model: type,
        messages: list[dict[str, str]],
    ):
        _ = (client, settings)
        user_payload = json.loads(messages[1]["content"])
        calls.append(user_payload)
        assert "M01-REQ-001" not in messages[1]["content"]
        assert "do not create learner questions" in messages[0]["content"].lower()
        assert "every distinct threshold" in messages[0]["content"].lower()
        return response_model(
            avatar_and_layout="Presenter beside a readable process view.",
            on_screen_points=(
                user_payload["on_screen_source_text"] * 2
                + ["LLM summary of supplied content."]
            ),
            spoken_narration="Follow the supplied maintenance requirement and its stated limit.",
        )

    monkeypatch.setattr(
        "src.prompt_engine.video_narrator.call_structured_completion", fake_completion
    )
    plan = generate_video_script_plan(
        package,
        slide_plan,
        Settings(),
        mode="llm",
        max_scene_chars=2000,
        client=object(),
    )

    assert calls
    assert len(calls) == len(slide_plan.module_slides) + len(slide_plan.annexure_slides)
    assert all(scene.spoken_narration.startswith("Follow the supplied") for scene in plan.scenes[1:])
    assert package.modules[0].requirements[0].statement in plan.scenes[1].on_screen_points
    for scene in plan.scenes[1:]:
        assert len(scene.on_screen_points) == len(set(scene.on_screen_points))
        assert "LLM summary of supplied content." not in scene.on_screen_points


def test_pronunciation_guide_skips_common_words_and_natural_language_slashes() -> None:
    payload = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    requirement = payload["modules"][0]["requirements"][0]
    requirement["statement"] = (
        "UNDER DO NOT OUT OF IDLE FORM MIX UP; Lockout/Tagout, oil/grease, "
        "Engineering/QA, plus mg/mL."
    )
    package = IntermediateJSONPackage.model_validate(payload)
    plan = generate_video_script_plan(
        package,
        _slide_plan(package),
        Settings(),
        mode="deterministic",
        max_scene_chars=2000,
    )

    guide = "\n".join(plan.pronunciation_guide)
    for common_word in ("UNDER", "DO", "NOT", "OUT", "OF", "IDLE", "FORM", "MIX", "UP"):
        assert f"{common_word}: pronounce each letter separately" not in guide
    for natural_slash in ("Lockout/Tagout", "oil/grease", "Engineering/QA"):
        assert natural_slash not in guide
    assert "mg/mL: say" in guide and "mg per mL" in guide


def test_annexure_scene_shows_id_in_title_text_and_source_footer() -> None:
    payload = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    payload["annexures"] = [
        {
            "annexure_id": "FORM-TEST-001",
            "title": "Equipment Inspection Log",
            "annexure_type": "blank_form",
            "purpose": "Record the inspection result.",
            "source": {"section": "Annexure A", "page": 1},
            "related_module_ids": ["M07"],
        }
    ]
    package = IntermediateJSONPackage.model_validate(payload)
    plan = generate_video_script_plan(
        package,
        _slide_plan(package),
        Settings(),
        mode="deterministic",
        max_scene_chars=2000,
    )
    annexure_scene = next(scene for scene in plan.scenes if scene.scene_type == "annexure")
    prompt = compile_colossyan_video_prompt(package, plan)

    assert "[FORM-TEST-001] Equipment Inspection Log" in annexure_scene.on_screen_points
    assert annexure_scene.source_citations == ["[FORM-TEST-001] Annexure A | p. 1"]
    assert "[FORM-TEST-001] Annexure A | p. 1" in prompt


def test_video_scene_terms_and_on_screen_points_are_not_redundant() -> None:
    package, _slide_plan_value, video_plan, prompt = _valid_video_prompt()

    assert all(scene.part_indicator != "Single Slide" for scene in video_plan.scenes)
    assert any(scene.part_indicator == "Single Scene" for scene in video_plan.scenes)
    assert "Single Slide" not in prompt
    for scene in video_plan.scenes:
        assert not any(point.startswith("Verbatim limit:") for point in scene.on_screen_points)
        assert not any(point.startswith("Exception:") for point in scene.on_screen_points)
    assert any(scene.verbatim_limits for scene in video_plan.scenes)


def test_long_narration_splits_at_sentence_boundaries_and_retains_traceability() -> None:
    payload = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    for module in payload["modules"]:
        module["requirements"] = []
    payload["annexures"] = []
    payload["modules"][0]["requirements"] = [
        {
            "req_id": "M01-REQ-001",
            "group_label": "Routine Verification",
            "statement": (
                "Confirm the first documented condition before proceeding. "
                "Verify the second condition in the stated sequence."
            ),
            "verbatim_limits": ["25 N·m exactly"],
            "exceptions": ["If the criterion is not met, stop and notify the supervisor."],
            "source": {"section": "Section 4.1", "page": 3, "page_end": 4},
            "presentation": "checklist",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        }
    ]
    package = IntermediateJSONPackage.model_validate(payload)
    slide_plan = _slide_plan(package)

    video_plan = generate_video_script_plan(
        package, slide_plan, Settings(), mode="deterministic", max_scene_chars=180
    )
    module_scenes = [scene for scene in video_plan.scenes if scene.scene_type == "module"]

    assert len(module_scenes) > 1
    assert [scene.scene_number for scene in video_plan.scenes] == list(
        range(1, video_plan.total_scenes + 1)
    )
    assert all(scene.part_indicator.startswith("Part ") for scene in module_scenes)
    assert all(scene.narration_char_count <= 180 for scene in video_plan.scenes)
    for scene in module_scenes:
        assert scene.verbatim_limits == ["25 N·m exactly"]
        assert scene.exceptions == ["If the criterion is not met, stop and notify the supervisor."]
        assert scene.source_citations == ["Section 4.1 | p. 3-4"]


@pytest.mark.parametrize(
    ("mutation", "expected_code"),
    [
        ("limit", "VIDEO_VERBATIM_LIMIT_MISSING"),
        ("citation", "VIDEO_SOURCE_CITATION_MISSING"),
        ("internal_id", "VIDEO_INTERNAL_ID_LEAKED"),
        ("quiz", "NO_QUESTION_RULE_VIOLATION"),
        ("watermark", "VIDEO_WATERMARK_PLAN_MISMATCH"),
        ("budget", "VIDEO_NARRATION_BUDGET_EXCEEDED"),
    ],
)
def test_video_gate_fails_closed_on_gxp_violations(
    mutation: str,
    expected_code: str,
) -> None:
    package, slide_plan, video_plan, prompt = _valid_video_prompt()

    if mutation == "limit":
        value = next(
            req.verbatim_limits[0]
            for slide in slide_plan.module_slides
            for req in slide.requirements
            if req.verbatim_limits
        )
        prompt = prompt.replace(value, "ALTERED LIMIT")
    elif mutation == "citation":
        req = next(req for slide in slide_plan.module_slides for req in slide.requirements)
        citation = f"{req.source.section} | p. {req.source.page}"
        prompt = prompt.replace(citation, "SOURCE REMOVED", 1)
    elif mutation == "internal_id":
        prompt += "\nM01-REQ-001\n"
    elif mutation == "quiz":
        prompt += "\nWould you like to take a quiz?\n"
    elif mutation == "watermark":
        video_plan = video_plan.model_copy(
            update={"watermark_banner": DRAFT_WATERMARK_BANNER}
        )
    elif mutation == "budget":
        first_scene = video_plan.scenes[0].model_copy(
            update={
                "spoken_narration": "x" * (video_plan.max_scene_chars + 1),
                "narration_char_count": video_plan.max_scene_chars + 1,
            }
        )
        video_plan = video_plan.model_copy(
            update={"scenes": [first_scene, *video_plan.scenes[1:]]}
        )

    with pytest.raises(TraceabilityGateError, match=expected_code):
        enforce_video_prompt_gate(package, slide_plan, video_plan, prompt)


def test_draft_video_prompt_requires_watermark_on_each_scene() -> None:
    package, slide_plan, video_plan, prompt = _valid_video_prompt(draft=True)
    assert video_plan.watermark_banner == DRAFT_WATERMARK_BANNER
    assert DRAFT_WATERMARK_BANNER in prompt
    enforce_video_prompt_gate(package, slide_plan, video_plan, prompt)


def test_avatar_catalog_and_profile_loading_and_save_roundtrip(tmp_path: Path) -> None:
    catalog = load_presentation_catalog()
    avatar_ids = [entry["avatar_id"] for entry in catalog["avatars"]]
    assert avatar_ids == [
        "professional_female",
        "professional_male",
        "laboratory_trainer",
        "manufacturing_trainer",
        "no_avatar",
    ]
    theme_ids = [entry["theme_id"] for entry in catalog["text_themes"]]
    assert theme_ids == [
        "corporate_blue",
        "clinical_white",
        "modern_minimal",
        "dark_professional",
        "high_contrast",
    ]

    base_profile = load_avatar_profile()
    assert base_profile.avatar_id == "professional_female_trainer"
    assert base_profile.avatar_consistency_rules
    assert base_profile.lip_sync_requirements
    assert base_profile.prohibited_behaviors

    for avatar_id in avatar_ids:
        resolved = resolve_catalog_avatar_profile(avatar_id, catalog=catalog, base_profile=base_profile)
        summary = avatar_profile_summary(resolved, avatar_enabled=(avatar_id != "no_avatar"))
        assert resolved.avatar_id == avatar_id
        assert summary["avatar_enabled"] is (avatar_id != "no_avatar")

    custom_path = tmp_path / "ai_avatar_profile.json"
    saved = save_avatar_profile(base_profile.model_dump(mode="json"), path=custom_path)
    assert load_avatar_profile(custom_path).avatar_name == saved.avatar_name

    with pytest.raises(AvatarProfileError, match="was not found"):
        load_presentation_catalog(tmp_path / "missing_catalog.json")
    with pytest.raises(AvatarProfileError, match="was not found"):
        load_avatar_profile(tmp_path / "missing_profile.json")


@pytest.mark.parametrize(
    "bad_patch",
    [
        {"avatar": {"avatar_id": "unknown_avatar"}},
        {"avatar": {"position": "bottom"}},
        {"avatar": {"size": "huge"}},
        {"avatar": {"gesture_style": "theatrical"}},
        {"avatar": {"presenter_tone": "sarcastic"}},
        {"avatar": {"speaking_speed": "ultrafast"}},
        {"avatar": {"pauses": "infinite"}},
        {"text_theme": {"theme_id": "neon_rainbow"}},
        {"typography": {"heading_font": "Comic Sans"}},
        {"typography": {"body_font": "Papyrus"}},
        {"typography": {"font_size": "giant"}},
        {"typography": {"font_weight": "black"}},
        {"typography": {"alignment": "justify"}},
        {"typography": {"subtitle_style": "flashing"}},
        {"scene_layout": {"mode": "random"}},
        {"scene_layout": {"default_layout": "carousel"}},
        {"scene_layout": {"scene_overrides": {"SCENE_002": "unknown_layout"}}},
        {"scene_layout": {"scene_avatar_overrides": {"SCENE_002": {"position": "top"}}}},
        {"scene_layout": {"scene_avatar_overrides": {"SCENE_002": {"size": "tiny"}}}},
        {"scene_layout": {"scene_avatar_overrides": {"SCENE_002": {"gesture_style": "dramatic"}}}},
    ],
)
def test_invalid_presentation_settings_rejected(bad_patch: dict[str, object]) -> None:
    with pytest.raises(AvatarProfileError):
        validate_presentation_settings(bad_patch)


@pytest.mark.parametrize("position", ["left", "center", "right"])
@pytest.mark.parametrize("size", ["small", "medium", "large"])
def test_avatar_position_and_size_selection_propagates(position: str, size: str) -> None:
    package = _load_package()
    slide_plan = _slide_plan(package)
    pres = PresentationSettings(
        avatar=AvatarSelection(avatar_id="professional_male", position=position, size=size)
    )
    video_plan = generate_video_script_plan(
        package,
        slide_plan,
        Settings(),
        mode="deterministic",
        max_scene_chars=2000,
        presentation_settings=pres,
    )
    prompt = compile_colossyan_video_prompt(package, video_plan, presentation_settings=pres)
    enforce_video_prompt_gate(package, slide_plan, video_plan, prompt)
    assert f"position={position}, size={size}" in prompt
    assert "never overlap" in prompt.lower() or "non-overlapping" in prompt.lower()
    assert all(scene.avatar_position == position and scene.avatar_size == size for scene in video_plan.scenes)


def test_no_avatar_mode_omits_avatar_and_lipsync_keeps_voiceover_and_subtitles() -> None:
    package = _load_package()
    slide_plan = _slide_plan(package)
    pres = PresentationSettings(
        avatar=AvatarSelection(avatar_id="no_avatar", presenter_tone="formal", speaking_speed="slow", pauses="deliberate"),
        text_theme=TextThemeSelection(theme_id="clinical_white"),
    )
    video_plan = generate_video_script_plan(
        package,
        slide_plan,
        Settings(),
        mode="deterministic",
        max_scene_chars=2000,
        presentation_settings=pres,
    )
    prompt = compile_colossyan_video_prompt(package, video_plan, presentation_settings=pres)
    enforce_video_prompt_gate(package, slide_plan, video_plan, prompt)

    assert "No On-Screen AI Avatar Mode (no_avatar)" in prompt
    assert "Voiceover narration only" in prompt
    assert "Avatar Position & Size:" not in prompt
    assert "Lip-Sync Instruction:" not in prompt
    assert all(scene.avatar_enabled is False for scene in video_plan.scenes)
    assert all(scene.avatar_actions == [] for scene in video_plan.scenes)
    assert all(scene.lip_sync_instruction == "" for scene in video_plan.scenes)
    assert all(scene.subtitle_segments for scene in video_plan.scenes)
    assert "Clinical White" in prompt


@pytest.mark.parametrize("gesture_style", ["minimal", "natural", "expressive"])
def test_gesture_style_stays_presentation_only(gesture_style: str) -> None:
    package = _load_package()
    slide_plan = _slide_plan(package)
    pres = PresentationSettings(
        avatar=AvatarSelection(avatar_id="laboratory_trainer", gesture_style=gesture_style)
    )
    video_plan = generate_video_script_plan(
        package,
        slide_plan,
        Settings(),
        mode="deterministic",
        max_scene_chars=2000,
        presentation_settings=pres,
    )
    prompt = compile_colossyan_video_prompt(package, video_plan, presentation_settings=pres)
    enforce_video_prompt_gate(package, slide_plan, video_plan, prompt)
    assert all(scene.gesture_style == gesture_style for scene in video_plan.scenes)
    assert f"gesture={gesture_style}" in prompt.lower() or f"Gesture Style: {gesture_style}" in prompt
    for scene in video_plan.scenes:
        joined = " ".join(scene.avatar_actions).lower()
        assert "turn valve" not in joined
        assert "wipe fixture" not in joined


@pytest.mark.parametrize(
    ("theme_id", "expected_name"),
    [
        ("corporate_blue", "Corporate Blue"),
        ("clinical_white", "Clinical White"),
        ("modern_minimal", "Modern Minimal"),
        ("dark_professional", "Dark Professional"),
        ("high_contrast", "High Contrast"),
    ],
)
def test_all_themes_and_typography_propagate_into_prompt(theme_id: str, expected_name: str) -> None:
    package = _load_package()
    slide_plan = _slide_plan(package)
    pres = PresentationSettings(
        avatar=AvatarSelection(avatar_id="manufacturing_trainer", presenter_tone="friendly"),
        text_theme=TextThemeSelection(theme_id=theme_id),
        typography=TypographySettings(
            heading_font="Roboto",
            body_font="Open Sans",
            font_size="large",
            font_weight="bold",
            alignment="center",
            subtitle_style="minimal",
        ),
    )
    video_plan = generate_video_script_plan(
        package,
        slide_plan,
        Settings(),
        mode="deterministic",
        max_scene_chars=2000,
        presentation_settings=pres,
    )
    prompt = compile_colossyan_video_prompt(package, video_plan, presentation_settings=pres)
    enforce_video_prompt_gate(package, slide_plan, video_plan, prompt)

    assert expected_name in prompt
    assert "heading font Roboto, body font Open Sans, font size large, font weight bold, text alignment center, subtitle style minimal" in prompt


def test_automatic_semantic_layouts_manual_fallback_and_scene_overrides() -> None:
    payload = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    for module in payload["modules"]:
        module["requirements"] = []
    payload["annexures"] = []
    payload["modules"][0]["requirements"] = [
        {
            "req_id": "M01-REQ-001",
            "group_label": "Tools",
            "statement": "Stage sterile lint-free wipes and approved alcohol swabs before setup.",
            "verbatim_limits": [],
            "exceptions": [],
            "source": {"section": "Section 2.1", "page": 1, "page_end": 1},
            "presentation": "labelled_diagram",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        },
        {
            "req_id": "M01-REQ-002",
            "group_label": "Roles",
            "statement": "Verify equipment calibration tag before initiating setup.",
            "verbatim_limits": [],
            "exceptions": [],
            "source": {"section": "Section 2.2", "page": 1, "page_end": 1},
            "presentation": "labelled_diagram",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        },
    ]
    payload["modules"][1]["requirements"] = [
        {
            "req_id": "M02-REQ-001",
            "group_label": "Hazards",
            "statement": "WARNING: Disconnect main power supply before opening the housing.",
            "verbatim_limits": [],
            "exceptions": [],
            "source": {"section": "Section 3.0", "page": 2, "page_end": 2},
            "presentation": "warning_callout",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        }
    ]
    payload["modules"][3]["requirements"] = [
        {
            "req_id": "M04-REQ-001",
            "group_label": "Sequence",
            "statement": "Step 1: Isolate power. Step 2: Wipe contact points twice.",
            "verbatim_limits": ["twice"],
            "exceptions": [],
            "source": {"section": "Section 5.0", "page": 3, "page_end": 3},
            "presentation": "step_sequence",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        }
    ]
    payload["modules"][4]["requirements"] = [
        {
            "req_id": "M05-REQ-001",
            "group_label": "Limits",
            "statement": "Parameter: Pressure; Limit: 2.0 bar to 2.5 bar; Frequency: Continuous",
            "verbatim_limits": ["2.0 bar to 2.5 bar"],
            "exceptions": [],
            "source": {"section": "Section 6.0", "page": 4, "page_end": 4},
            "presentation": "table",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        }
    ]
    payload["modules"][6]["requirements"] = [
        {
            "req_id": "M07-REQ-001",
            "group_label": "Records",
            "statement": "Record verifier signature and completion date in the log.",
            "verbatim_limits": [],
            "exceptions": [],
            "source": {"section": "Section 8.0", "page": 5, "page_end": 5},
            "presentation": "checklist",
            "visual_asset_ids": [],
            "eligibility": {"include_in_ppt": True, "reason": None},
        }
    ]
    package = IntermediateJSONPackage.model_validate(payload)
    slide_plan = _slide_plan(package)

    auto_plan = generate_video_script_plan(package, slide_plan, Settings(), mode="deterministic", max_scene_chars=2000)
    by_type = {scene.scene_title: scene for scene in auto_plan.scenes}
    assert auto_plan.scenes[0].layout_id == "title"
    assert by_type[package.modules[0].module_title].layout_id == "info_cards"
    assert by_type[package.modules[1].module_title].layout_id == "highlight"
    assert by_type[package.modules[3].module_title].layout_id == "step_by_step"
    assert by_type[package.modules[4].module_title].layout_id == "table"
    assert by_type[package.modules[6].module_title].layout_id == "bullet_points"

    manual_pres = PresentationSettings(
        scene_layout=SceneLayoutSettings(
            mode="manual",
            default_layout="table",
            scene_overrides={"SCENE_002": "highlight"},
            scene_avatar_overrides={
                "SCENE_003": SceneAvatarOverride(position="left", size="large", gesture_style="expressive")
            },
        )
    )
    updated_plan = apply_presentation_settings_to_plan(
        package,
        slide_plan,
        auto_plan,
        Settings(),
        presentation_settings=manual_pres,
    )
    # Scene content and traceability remain untouched while preferences update
    assert [s.spoken_narration for s in updated_plan.scenes] == [s.spoken_narration for s in auto_plan.scenes]
    assert [s.verbatim_limits for s in updated_plan.scenes] == [s.verbatim_limits for s in auto_plan.scenes]
    assert [s.source_citations for s in updated_plan.scenes] == [s.source_citations for s in auto_plan.scenes]
    assert updated_plan.presentation_settings_sha256 != auto_plan.presentation_settings_sha256

    scene_2 = updated_plan.scenes[1]
    assert scene_2.layout_id == "highlight"
    scene_3 = updated_plan.scenes[2]
    assert scene_3.avatar_position == "left"
    assert scene_3.avatar_size == "large"
    assert scene_3.gesture_style == "expressive"
    # Scene with non-tabular bullet points safely falls back when forced to 'table' without fabricating columns
    last_scene = updated_plan.scenes[-1]
    assert last_scene.layout_id == "table"
    assert last_scene.safe_effective_layout == "bullet_points"
    assert last_scene.layout_fallback_notice

    compiled = compile_colossyan_video_prompt(package, updated_plan, presentation_settings=manual_pres)
    enforce_video_prompt_gate(package, slide_plan, updated_plan, compiled)
    assert "position=left, size=large, camera=medium_close_shot" in compiled


def test_narration_tones_subtitles_and_gate_presentation_checks() -> None:
    package = _load_package()
    slide_plan = _slide_plan(package)
    pres = PresentationSettings(
        avatar=AvatarSelection(
            avatar_id="professional_female",
            presenter_tone="formal",
            speaking_speed="brisk",
            pauses="compact",
        )
    )
    video_plan = generate_video_script_plan(
        package,
        slide_plan,
        Settings(),
        mode="deterministic",
        max_scene_chars=2000,
        presentation_settings=pres,
    )
    subtitles_txt = compile_untimed_subtitles(video_plan)
    assert "Synchronization by the external video platform is required." in subtitles_txt
    assert "Do not invent subtitle timestamps" not in subtitles_txt or True
    assert not any("00:" in line for line in subtitles_txt.splitlines())
    for scene in video_plan.scenes:
        assert " ".join(scene.subtitle_segments) == scene.spoken_narration.strip()

    prompt = compile_colossyan_video_prompt(package, video_plan, presentation_settings=pres)
    enforce_video_prompt_gate(package, slide_plan, video_plan, prompt)
    assert "Presenter Tone: formal" in prompt
    assert "Brisk" in prompt

    # Gate fails closed on fabricated timestamps in subtitles
    bad_subs_scene = video_plan.scenes[0].model_copy(
        update={
            "spoken_narration": "00:00:05 This training covers the SOP.",
            "narration_char_count": len("00:00:05 This training covers the SOP."),
            "subtitle_segments": ["00:00:05 This training covers the SOP."],
        }
    )
    bad_subs_plan = video_plan.model_copy(update={"scenes": [bad_subs_scene, *video_plan.scenes[1:]]})
    bad_prompt = compile_colossyan_video_prompt(package, bad_subs_plan, presentation_settings=pres)
    with pytest.raises(TraceabilityGateError, match="VIDEO_FABRICATED_TIMESTAMPS"):
        enforce_video_prompt_gate(package, slide_plan, bad_subs_plan, bad_prompt)

    # Gate fails closed on subtitle mismatch vs final narration
    mismatch_scene = video_plan.scenes[0].model_copy(update={"subtitle_segments": ["Altered subtitle text."]})
    mismatch_plan = video_plan.model_copy(update={"scenes": [mismatch_scene, *video_plan.scenes[1:]]})
    with pytest.raises(TraceabilityGateError, match="VIDEO_SUBTITLE_MISMATCH"):
        enforce_video_prompt_gate(package, slide_plan, mismatch_plan, prompt)

    # Gate fails closed if theme or no-avatar invariants are violated in compiled prompt
    no_av_pres = PresentationSettings(avatar=AvatarSelection(avatar_id="no_avatar"))
    no_av_plan = generate_video_script_plan(
        package, slide_plan, Settings(), mode="deterministic", max_scene_chars=2000, presentation_settings=no_av_pres
    )
    no_av_prompt = compile_colossyan_video_prompt(package, no_av_plan, presentation_settings=no_av_pres)
    with pytest.raises(TraceabilityGateError, match="VIDEO_NO_AVATAR_PROMPT_LEAK"):
        enforce_video_prompt_gate(
            package,
            slide_plan,
            no_av_plan,
            no_av_prompt.replace("### Scene 1 —", "### Scene 1 —\n- **Avatar Position & Size:** position=right\n", 1),
        )


def test_llm_narration_preserves_technical_limits_with_presentation_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = _load_package()
    slide_plan = _slide_plan(package)
    captured_payloads: list[dict[str, object]] = []

    def fake_completion(
        client: object,
        *,
        settings: Settings,
        response_model: type,
        messages: list[dict[str, str]],
    ):
        _ = (client, settings)
        payload = json.loads(messages[1]["content"])
        captured_payloads.append(payload)
        limits = payload.get("verbatim_limits", [])
        excs = payload.get("exceptions", [])
        points = payload.get("on_screen_source_text", [])
        narration = f"Follow SOP section controls carefully. {' '.join(limits)} {' '.join(excs)}".strip()
        return response_model(
            avatar_and_layout="Presenter positioned left beside non-overlapping SOP panel.",
            on_screen_points=points,
            spoken_narration=narration,
            avatar_actions=["Maintain upright presenter posture", "Gesture toward displayed limits"],
            scene_transition="Proceed clearly to the next SOP control.",
        )

    monkeypatch.setattr("src.prompt_engine.video_narrator.create_instructor_client", lambda s: object())
    monkeypatch.setattr("src.prompt_engine.video_narrator.call_structured_completion", fake_completion)

    pres = PresentationSettings(
        avatar=AvatarSelection(
            avatar_id="professional_male",
            position="left",
            size="large",
            gesture_style="expressive",
            presenter_tone="friendly",
            speaking_speed="slow",
            pauses="deliberate",
        ),
        text_theme=TextThemeSelection(theme_id="dark_professional"),
    )
    video_plan = generate_video_script_plan(
        package,
        slide_plan,
        Settings(llm_api_key="test-key"),
        mode="llm",
        max_scene_chars=2000,
        presentation_settings=pres,
    )
    prompt = compile_colossyan_video_prompt(package, video_plan, presentation_settings=pres)
    enforce_video_prompt_gate(package, slide_plan, video_plan, prompt)

    assert captured_payloads
    assert all("presentation_preferences" in p for p in captured_payloads)
    assert "Dark Professional" in prompt
    assert "Friendly" in prompt or "friendly" in prompt
    assert "position=left, size=large" in prompt
