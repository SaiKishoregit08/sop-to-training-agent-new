"""Opt-in local CLI for the Phase 4 shadow runner."""
import argparse
import json
from pathlib import Path
import threading
import signal
from uuid import UUID

from src.core.schemas import IntermediateJSONPackage
from .master import Inputs, Master, Request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--package", type=Path)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--pptx", type=Path)
    parser.add_argument("--blueprint", type=Path)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--instruction", type=Path)
    parser.add_argument("--presentation", type=Path)
    parser.add_argument("--first-stage", type=Path)
    parser.add_argument("--narration-json", type=Path)
    parser.add_argument("--resume", type=UUID)
    args = parser.parse_args()
    runner = Master(args.workspace)

    def read(path):
        if path is None:
            return None
        file = runner.store.input_file(path)
        if file.stat().st_size > 50 * 1024 * 1024:
            raise ValueError("Shadow input exceeds 50 MiB")
        return file.read_bytes()

    request = Request.model_validate_json(read(args.request))
    package = read(args.package)
    inputs = Inputs(package=IntermediateJSONPackage.model_validate_json(package) if package else None,
                    pdf=read(args.pdf), pptx=read(args.pptx),
                    **{field: json.loads(data) for field in ("blueprint","selection","instruction","presentation","first_stage","narration_json")
                       if (data := read(getattr(args,field))) is not None})
    stopped = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    result = runner.run(request, inputs, execution_id=args.resume, cancelled=stopped.is_set)
    print(result.model_dump_json(indent=2))
    return {"verified": 0, "partial": 2, "blocked": 3, "cancelled": 130}[result.status]


if __name__ == "__main__":
    raise SystemExit(main())
