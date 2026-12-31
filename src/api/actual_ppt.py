"""Publish validated PDF training decks and retain an immutable run record."""

from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from src.ppt_builder.animation_com import AnimationUnavailable, animate_file
from src.ppt_builder.animation_policy import AnimationOptions

RUN_REPORT = "ACTUAL_PPT_RUN.json"


def bundle_files(files: dict[str, bytes]) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for name, contents in files.items():
            archive.writestr(name, contents)
    return buffer.getvalue()


def _json(data: dict | None) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def failed_extraction_bundle(stem: str, filename: str, code: str, message: str | None = None,
                             *, grounding: dict | None = None) -> bytes:
    report = {
        "sop_id": stem, "version": "", "source_filename": filename, "requirements": 0,
        "verified_requirements": 0, "source_visuals": 0, "slide_count": 0, "main_slide_count": 0,
        "status": "failed", "validation_status": "FAIL", "approval": "SME_QA_REVIEW_REQUIRED",
        "automated_checks_passed": False, "pptx_sha256": None, "render_status": "not_requested",
        "grounding": grounding, "issues": [{
            "code": code, "message": message or "The PDF could not pass document control or source extraction.",
            "severity": "error", "slide": None,
        }],
    }
    return bundle_files({
        f"{stem}_VALIDATION.json": _json(report),
        f"{stem}_TRACEABILITY.json": _json({"sop_id": stem, "requirements": []}),
    })


@contextmanager
def _publication_lock(folder: Path):
    # The static alias and its manifest have one publisher across API workers.
    with (folder / ".publication.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _replace_file(target: Path, contents: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        staged = Path(stream.name)
        stream.write(contents)
    try:
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)


def publish_actual_ppt(bundle: bytes, stem: str, output: Path, *, mode: str, animate: bool) -> bytes:
    """Copy verified bytes to the current path and retain all attempt diagnostics by run."""
    root = (output / "actual_ppt").resolve()
    folder = (root / stem).resolve()
    if folder.parent != root:
        raise ValueError("Invalid actual PowerPoint output location.")
    run_id = uuid4().hex
    run = folder / "runs" / run_id
    run.mkdir(parents=True)
    with ZipFile(BytesIO(bundle)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    report = json.loads(files[f"{stem}_VALIDATION.json"])
    report["training_mode"] = mode
    saved_names = {
        f"{stem}_VALIDATION.json": "VALIDATION_REPORT.json",
        f"{stem}_TRACEABILITY.json": "TRACEABILITY_REPORT.json",
        f"{stem}_TRAINING_PLAN.json": "TRAINING_SLIDE_PLAN.json",
    }
    files[f"{stem}_VALIDATION.json"] = _json(report)
    files["SOURCE_GROUNDING_REPORT.json"] = _json(report.get("grounding"))
    for name, contents in files.items():
        if name != f"{stem}_TRAINING.pptx" and Path(name).name == name:
            (run / saved_names.get(name, name)).write_bytes(contents)

    deck = files.pop(f"{stem}_TRAINING.pptx", None)
    valid = bool(deck and report["automated_checks_passed"]
                 and report["validation_status"] in {"PASS", "REVIEW REQUIRED"}
                 and (report.get("grounding") or {}).get("status") == "PASS"
                 and sha256(deck).hexdigest() == report["pptx_sha256"])
    publication = {
        "run_id": run_id, "status": "blocked", "run_directory": str(run), "primary_path": None,
        "run_pptx_path": None, "animated_path": None, "animation_status": "not_requested",
    }
    if valid:
        static = run / "ACTUAL_PPT.pptx"
        static.write_bytes(deck)
        animated = run / "ACTUAL_PPT_ANIMATED.pptx"
        if animate:
            try:
                animation_report = animate_file(static, run / "VALIDATION_REPORT.json", animated, AnimationOptions())
                files["ANIMATION_VALIDATION_REPORT.json"] = animation_report.read_bytes()
                publication["animation_status"] = "verified"
            except (AnimationUnavailable, OSError, RuntimeError, ValueError) as exc:
                publication["animation_status"] = "unavailable"
                publication["animation_failure"] = type(exc).__name__
        try:
            with _publication_lock(folder):
                _replace_file(folder / static.name, deck)
                publication.update(status="published", primary_path=str(folder / static.name),
                                   run_pptx_path=str(static))
                # Animation lives in the immutable run even when refreshing the current alias fails.
                if publication["animation_status"] == "verified":
                    files[animated.name] = animated.read_bytes()
                    publication["animated_path"] = str(animated)
                    try:
                        _replace_file(folder / animated.name, files[animated.name])
                    except OSError:
                        publication["animation_status"] = "verified_in_run"
                elif (folder / animated.name).is_file():
                    try:
                        (folder / animated.name).unlink()
                    except OSError:
                        publication["animation_status"] = "previous_alias_in_use"
                _replace_file(folder / "CURRENT_RUN.json", _json(publication))
        except OSError:
            if publication["status"] != "published":
                publication["status"] = "publication_failed"
            else:
                publication["manifest_update_failed"] = True
        if publication["status"] == "published":
            files[static.name] = deck
    files[RUN_REPORT] = _json(publication)
    (run / RUN_REPORT).write_bytes(files[RUN_REPORT])
    return bundle_files(files)
