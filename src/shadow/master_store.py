"""Atomic, workspace-local storage for shadow executions."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return sha256(encoded(value)).hexdigest()


class Store:
    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve(strict=True)
        self.root = self.contained(self.workspace / ".training-shadow-v4")
        self.root.mkdir(exist_ok=True)

    def contained(self, path):
        # Windows can keep the extended prefix when the folder appears while the path is being resolved.
        resolved = Path(str(path.resolve()).removeprefix("\\\\?\\"))
        if not resolved.is_relative_to(self.workspace) or resolved != path.absolute():
            raise ValueError("Shadow path must be inside the workspace without path aliases")
        return resolved

    def run(self, run_id: UUID):
        if not isinstance(run_id, UUID):
            raise ValueError("Execution identifier must be a UUID")
        return self.contained(self.root / run_id.hex)

    def input_file(self, relative: Path):
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Input path must be relative to this workspace")
        path = self.contained(self.workspace / relative)
        if path.is_relative_to(self.root) or not path.is_file():
            raise ValueError("Expected a workspace input file outside the execution store")
        return path

    @contextmanager
    def lock(self, run_id):
        directory = self.run(run_id)
        directory.mkdir(exist_ok=True)
        target = self.contained(directory / "execution.lock")
        with target.open("a+b") as handle:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def _write(self, path, value):
        target = self.contained(path)
        temp = None
        try:
            with NamedTemporaryFile(dir=target.parent, delete=False) as handle:
                temp = Path(handle.name)
                handle.write(encoded(value))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, target)
        finally:
            if temp and temp.exists():
                temp.unlink()

    def read(self, run_id):
        files = self._checkpoints(run_id)
        file = self.contained(files[-1] if files else self.run(run_id) / "execution.json")
        return json.loads(file.read_bytes()) if file.exists() else None

    def _checkpoints(self, run_id):
        return sorted(file for file in self.run(run_id).glob("checkpoint-*.json")
                      if re.fullmatch(r"checkpoint-\d{12}\.json", file.name))

    def save(self, run_id, value):
        files = self._checkpoints(run_id)
        next_number = int(files[-1].stem.rsplit("-",1)[1]) + 1 if files else 1
        self._write(self.run(run_id) / f"checkpoint-{next_number:012d}.json", value)

    def save_artifact(self, run_id, value):
        key = digest(value)
        target = self.contained(self.run(run_id) / f"{key}.json")
        if target.exists():
            try:
                self.artifact(run_id,key)
            except ValueError:
                # Preserve the corrupt bytes for audit and publish a verified copy.
                target = target.with_name(f"{key[:16]}-{uuid4().hex[:16]}.json")
            else:
                return key
        self._write(target, value)
        return key

    def artifact(self, run_id, key):
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("Invalid artifact digest")
        folder = self.run(run_id)
        files = [folder / f"{key}.json", *sorted(folder.glob(f"{key[:16]}-*.json"))]
        for file in files:
            path = self.contained(file)
            try:
                value = json.loads(path.read_bytes())
                if digest(value) == key:
                    return value
            except (OSError, ValueError):
                continue
        raise ValueError("Artifact integrity check failed")
