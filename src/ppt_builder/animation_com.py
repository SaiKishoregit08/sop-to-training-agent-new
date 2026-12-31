"""Opt-in desktop command for native PowerPoint animation on Windows."""

import argparse
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from src.ppt_builder.animation_metadata import read_deck_state, verify_deck_preserved
from src.ppt_builder.animation_policy import AnimationOptions, Effect, is_managed_name, slide_effects

_EFFECT = {"appear": 1, "fade": 10}
_TRIGGER = {"click": 1, "with_previous": 2}
_FADE_TRANSITION = 3849  # ppEffectFadeSmoothly
_MsoTrue, _MsoFalse = -1, 0


class AnimationUnavailable(RuntimeError):
    """Windows desktop PowerPoint could not be used."""


@contextmanager
def _powerpoint():
    if sys.platform != "win32":
        raise AnimationUnavailable("The animation command requires Windows desktop PowerPoint.")

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.CloseDesktop.argtypes = (wintypes.HANDLE,)
    desktop = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
    if not desktop:
        raise AnimationUnavailable("Open the animation command from a signed-in Windows desktop.")
    user32.CloseDesktop(desktop)
    try:
        import pythoncom
        from win32com.client import Dispatch
    except ImportError as exc:
        raise AnimationUnavailable("Install the optional pywin32 animation dependency.") from exc

    pythoncom.CoInitialize()
    try:
        try:
            application = Dispatch("PowerPoint.Application")
            application.Visible = _MsoTrue
        except pythoncom.com_error as exc:
            raise AnimationUnavailable(f"Unable to open the PowerPoint desktop application: {exc}") from exc
        yield application
    finally:
        pythoncom.CoUninitialize()


@contextmanager
def _presentation(application, path: Path, *, read_only: bool = False):
    security = application.AutomationSecurity
    application.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
    presentation = None
    try:
        try:
            presentation = application.Presentations.Open(
                str(path), _MsoTrue if read_only else _MsoFalse, _MsoFalse, _MsoTrue,
            )
        finally:
            application.AutomationSecurity = security
        yield presentation
    finally:
        if presentation is not None:
            try:
                # Discard only unsaved edits to the request-local copy.
                presentation.Saved = _MsoTrue
            finally:
                presentation.Close()


def _apply_effects(slide, effects: tuple[Effect, ...], options: AnimationOptions) -> None:
    timeline = slide.TimeLine
    if timeline.InteractiveSequences.Count:
        raise ValueError("Unexpected interactive animations on a generated slide.")
    sequence = timeline.MainSequence
    existing = [sequence.Item(i) for i in range(1, sequence.Count + 1)]
    if any(not is_managed_name(effect.Shape.Name) for effect in existing):
        raise ValueError("Unexpected animation on a non-managed shape.")
    for effect in reversed(existing):
        effect.Delete()
    for item in effects:
        shape = slide.Shapes.Item(item.shape)
        effect = sequence.AddEffect(shape, _EFFECT[item.preset], 0, _TRIGGER[item.trigger])
        if item.seconds:
            effect.Timing.Duration = item.seconds

    transition = slide.SlideShowTransition
    transition.EntryEffect = _FADE_TRANSITION if options.transition_seconds else 0
    if options.transition_seconds:
        transition.Duration = options.transition_seconds
    transition.AdvanceOnClick = _MsoTrue
    transition.AdvanceOnTime = _MsoFalse


def _verify_effects(slide, effects: tuple[Effect, ...], options: AnimationOptions) -> None:
    sequence = slide.TimeLine.MainSequence
    if sequence.Count != len(effects) or slide.TimeLine.InteractiveSequences.Count:
        raise ValueError("PowerPoint saved an unexpected number of effects.")
    for index, item in enumerate(effects, start=1):
        effect = sequence.Item(index)
        timing = effect.Timing
        if (effect.Shape.Name != item.shape or effect.EffectType != _EFFECT[item.preset]
                or timing.TriggerType != _TRIGGER[item.trigger] or effect.Exit != _MsoFalse
                or effect.EffectInformation.AfterEffect != 0
                or (item.seconds and abs(timing.Duration - item.seconds) > 0.025)):
            raise ValueError(f"PowerPoint saved an unexpected effect for {item.shape}.")
    transition = slide.SlideShowTransition
    if (transition.AdvanceOnTime != _MsoFalse or transition.AdvanceOnClick != _MsoTrue
            or transition.EntryEffect != (_FADE_TRANSITION if options.transition_seconds else 0)
            or (options.transition_seconds and abs(transition.Duration - options.transition_seconds) > 0.025)):
        raise ValueError("PowerPoint saved an unexpected slide transition.")


def _verify_saved_plan(application, path: Path, plan: tuple[tuple[Effect, ...], ...], options: AnimationOptions) -> None:
    with _presentation(application, path, read_only=True) as presentation:
        if presentation.Slides.Count != len(plan):
            raise ValueError("PowerPoint reopened a different number of slides.")
        for number, effects in enumerate(plan, start=1):
            try:
                _verify_effects(presentation.Slides.Item(number), effects, options)
            except ValueError as exc:
                raise ValueError(f"Slide {number}. {exc}") from exc


def _verify_existing(path: Path, plan: tuple[tuple[Effect, ...], ...], options: AnimationOptions) -> None:
    with _powerpoint() as application:
        _verify_saved_plan(application, path, plan, options)


def _round_trip(path: Path, plan: tuple[tuple[Effect, ...], ...], options: AnimationOptions) -> None:
    with _powerpoint() as application:
        with _presentation(application, path) as presentation:
            if presentation.Slides.Count != len(plan):
                raise ValueError("PowerPoint opened a different number of slides.")
            for number, effects in enumerate(plan, start=1):
                _apply_effects(presentation.Slides.Item(number), effects, options)
            presentation.Save()
        _verify_saved_plan(application, path, plan, options)


def animate_file(
    static: Path, validation: Path, output: Path, options: AnimationOptions,
) -> Path:
    """Animate a report-bound export in a temporary copy and publish only after readback."""
    static, validation, output = static.resolve(), validation.resolve(), output.resolve()
    report_path = output.with_suffix(".validation.json")
    if static.suffix.lower() != ".pptx" or output.suffix.lower() != ".pptx":
        raise ValueError("Use .pptx files for both input and output.")
    if output.exists() or report_path.exists():
        raise FileExistsError("Choose a new output filename to preserve existing decks and reports.")
    original = static.read_bytes()
    report = json.loads(validation.read_text(encoding="utf-8-sig"))
    source = report.get("grounding") or {}
    digest = sha256(original).hexdigest()
    if report.get("pptx_sha256") != digest:
        raise ValueError("The validation report must match the input PPTX SHA-256.")
    if (report.get("automated_checks_passed") is not True
            or report.get("validation_status") not in {"PASS", "REVIEW REQUIRED"}
            or source.get("status") == "FAIL"):
        raise ValueError("The input PPTX has a blocking validation finding.")
    original_state = read_deck_state(original)
    if not original_state.slides or not any(
        shape.name == "Cover_Title" for shape in original_state.slides[0].shapes
    ):
        raise ValueError("Generate a Phase 6 static deck and matching validation report first.")
    plan = tuple(slide_effects(slide, options) for slide in original_state.slides)
    options_data = asdict(options)
    effects_data = [[asdict(effect) for effect in effects] for effects in plan]
    prior_animation = report.get("animation") or {}
    # PowerPoint can keep a brief lock on its sidecar after closing the copy.
    # Validate the saved candidate independently of Windows temp cleanup.
    with TemporaryDirectory(prefix="sop_animation_", ignore_cleanup_errors=True) as workdir:
        candidate = Path(workdir) / "training.pptx"
        candidate.write_bytes(original)
        if (prior_animation.get("native_effects_verified") is True
                and prior_animation.get("options") == options_data
                and prior_animation.get("effects_by_slide") == effects_data):
            _verify_existing(candidate, plan, options)
        else:
            _round_trip(candidate, plan, options)
        animated = candidate.read_bytes()
        verify_deck_preserved(original_state, read_deck_state(animated))
        updated_report = {
            **report,
            "pptx_sha256": sha256(animated).hexdigest(),
            "animation": {
                "input_pptx_sha256": digest,
                "static_pptx_sha256": prior_animation.get("static_pptx_sha256", digest),
                "options": options_data,
                "effects_by_slide": effects_data,
                "native_effects_verified": True,
                "content_preserved": True,
                "playback_review_required": True,
            },
        }
        # Exclusive creation also protects artifacts if another run used the same filename.
        with output.open("xb") as stream:
            try:
                stream.write(animated)
            except BaseException:
                stream.close()
                output.unlink()
                raise
        try:
            with report_path.open("x", encoding="utf-8") as stream:
                json.dump(updated_report, stream, ensure_ascii=False, indent=2)
        except BaseException:
            output.unlink()
            raise
    return report_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("static_pptx", type=Path)
    parser.add_argument("validation_report", type=Path)
    parser.add_argument("animated_pptx", type=Path)
    parser.add_argument("--fade-seconds", type=float, default=0.25)
    parser.add_argument("--emphasis-seconds", type=float, default=0.35)
    parser.add_argument("--transition-seconds", type=float, default=0.30)
    parser.add_argument("--animate-tables", action="store_true")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.exit(2, "Run this command in an interactive Windows desktop terminal. Use the static PPTX.\n")
    try:
        report = animate_file(
            args.static_pptx, args.validation_report, args.animated_pptx,
            AnimationOptions(args.fade_seconds, args.emphasis_seconds, args.transition_seconds, args.animate_tables),
        )
    except Exception as exc:
        parser.exit(2, f"Animation failed. Use the static PPTX. {exc}\n")
    print(f"Animated PowerPoint saved to {args.animated_pptx}\nValidation report saved to {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
