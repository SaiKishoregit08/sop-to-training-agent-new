"""Read-only definition audit and fresh interpreter probes for the Phase 0 benchmark."""

import ast
import hashlib
import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

MODULES = (
    "src.prompt_engine.training_content", "src.prompt_engine.semantic_propositions",
    "src.prompt_engine.paginator", "src.ppt_builder",
    "src.ppt_builder.instructional_designer", "src.api.main",
)
ORDERS = [(m,) for m in MODULES] + [MODULES, MODULES[::-1], (MODULES[1], MODULES[0], MODULES[4])]


def probe(order):
    code = "; ".join("import " + name for name in order)
    result = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=90)
    return dict(order=order, exit=result.returncode, traceback=result.stderr.strip() if result.returncode else "")


def duplicates(path):
    source = path.read_text(encoding="utf-8-sig")
    groups = defaultdict(list)
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if any(ast.unparse(d) in ("overload", "typing.overload") for d in node.decorator_list):
                continue
            groups[node.name].append(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    groups[target.id].append(node)
    return {name: [dict(line=n.lineno, end=n.end_lineno,
                        arguments=ast.unparse(n.args) if hasattr(n, "args") else None,
                        ast_sha256=hashlib.sha256(ast.dump(n).encode()).hexdigest()) for n in nodes]
            for name, nodes in groups.items() if len(nodes) > 1}


def initialize(root):
    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    tracked = set(map(Path, git("ls-files", "-z").rstrip("\0").split("\0")))
    protected = {p for name in ("samples", "output", "inuput") for p in Path(name).rglob("*") if p.is_file()}
    hashes = {}
    for path in sorted(tracked | protected):
        with path.open("rb") as stream:
            hashes[path.as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = dict(commit=git("rev-parse", "HEAD"), branch=git("branch", "--show-current"),
                    tracked=len(tracked), protected=len(protected), sha256=hashes)
    root.mkdir(parents=True)
    for name in ("baseline", "after", "comparisons", "performance", "generic-fixtures", "regression", "reports"):
        (root / name).mkdir()
    (root / "PROTECTED_FILES_MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")


if __name__ == "__main__":
    destination = Path(sys.argv[1])
    if sys.argv[2:] == ["init"]:
        initialize(destination)
        sys.exit()
    for name, data in [
        ("definitions", {p.name: duplicates(p) for p in Path("src/prompt_engine").glob("*.py")}),
        ("imports", [probe(order) for order in ORDERS]),
    ]:
        with (destination / f"{name}.json").open("x", encoding="utf8") as out:
            json.dump(data, out, indent=2)
