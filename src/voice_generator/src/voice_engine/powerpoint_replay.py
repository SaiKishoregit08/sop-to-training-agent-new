"""Present a narrated deck in Windows PowerPoint with automatic backward replay."""

from argparse import ArgumentParser
from os.path import normcase
from pathlib import Path
import sys
from time import monotonic, sleep


NARRATION_SHAPE = "Narration (Internal Review)"
POLL_SECONDS = 0.05
TRANSITION_SETTLE_SECONDS = 0.15
REPLAY_WINDOW_SECONDS = 2.0


def _watch_slide_show(show, narration_shapes, com_error) -> None:
    previous_number = None
    replay_after = replay_until = None
    unavailable_since = None
    while True:
        try:
            view = show.View
            slide = view.Slide
            number = slide.SlideIndex
            shape_id = narration_shapes.get(slide.SlideID)
        except (AttributeError, com_error):
            now = monotonic()
            if unavailable_since is None:
                unavailable_since = now
            elif now - unavailable_since >= 1:
                return
            sleep(POLL_SECONDS)
            continue
        unavailable_since = None

        now = monotonic()
        if number != previous_number:
            replay_after = replay_until = None
            if previous_number is not None and number < previous_number and shape_id is not None:
                replay_after = now + TRANSITION_SETTLE_SECONDS
                replay_until = now + REPLAY_WINDOW_SECONDS
            previous_number = number

        if replay_until is not None and replay_after <= now <= replay_until:
            try:
                player = view.Player(shape_id)
                if player.State != 0:  # ppPlaying
                    player.CurrentPosition = 0
                    player.Play()
                else:
                    replay_after = replay_until = None
            except com_error:
                pass  # The media player can be unavailable during a slide transition.
        sleep(POLL_SECONDS)


def _present(path: Path) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Automatic backward replay requires Windows desktop PowerPoint.")
    try:
        from pythoncom import com_error
        from win32com.client import Dispatch
    except ImportError as exc:
        raise RuntimeError("Install the project's Windows animation dependency (pywin32) to use PowerPoint replay.") from exc

    presentation = None
    opened_here = False
    filename = normcase(str(path))
    try:
        app = Dispatch("PowerPoint.Application")
        presentation = next((item for item in app.Presentations if normcase(item.FullName) == filename), None)
        if presentation is None:
            security = app.AutomationSecurity
            try:
                app.AutomationSecurity = 3  # Force-disable macros while opening a PowerPoint file.
                presentation = app.Presentations.Open(str(path), -1, 0, 0)
                opened_here = True
            finally:
                app.AutomationSecurity = security
        narration_shapes = {}
        for slide in presentation.Slides:
            try:
                narration_shapes[slide.SlideID] = slide.Shapes.Item(NARRATION_SHAPE).Id
            except com_error:
                continue  # A skipped slide has no embedded narration.
        if not narration_shapes:
            raise RuntimeError("Choose a narrated PowerPoint downloaded from the Workbench.")
        show = next((item for item in app.SlideShowWindows if normcase(item.Presentation.FullName) == filename), None)
        if show is None:
            show = presentation.SlideShowSettings.Run()
        print("PowerPoint replay is active. End the slide show to close the launcher.", flush=True)
        _watch_slide_show(show, narration_shapes, com_error)
    except com_error as exc:
        raise RuntimeError(f"PowerPoint could not present this narrated deck: {exc.strerror}") from exc
    finally:
        if opened_here:
            try:
                presentation.Close()
            except com_error:
                pass  # A hidden read-only deck can close automatically with its slide show.


def _choose_file() -> str:
    from tkinter import Tk, filedialog

    root = Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return filedialog.askopenfilename(parent=root, title="Choose a narrated PowerPoint",
                                          initialdir=Path.home() / "Downloads",
                                          filetypes=[("PowerPoint presentation", "*.pptx")])
    finally:
        root.destroy()


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("powerpoint", nargs="?", help="Path to a narrated PowerPoint downloaded from the Workbench")
    args = parser.parse_args()
    try:
        if sys.platform != "win32":
            raise RuntimeError("Automatic backward replay requires Windows desktop PowerPoint.")
        filename = args.powerpoint or _choose_file()
        if not filename:
            return 0
        path = Path(filename).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() != ".pptx":
            raise ValueError("Choose an existing narrated .pptx file.")
        _present(path)
    except (OSError, RuntimeError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
