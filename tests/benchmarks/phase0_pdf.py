"""Bounded offline extraction in a fresh process per document."""

import json
import subprocess
import sys
from collections import Counter, defaultdict
from contextlib import ExitStack
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import pymupdf

from src.core.config import Settings
from src.first_stage import pdf_inventory
from src.first_stage.classifier import load_category_template
from src.ingestion import parser, source_visuals
from src.validation.source_grounding_gate import validate_source_grounding
from tests.benchmarks.phase0_fixtures import SIZES, make_pdf


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf8")


def profile(pdf, folder):
    current = 0
    calls, seconds = defaultdict(Counter), defaultdict(Counter)
    starts = {}
    visuals = []
    with ExitStack() as stack:
        def observe(owner, name):
            original = getattr(owner, name)

            def timed(*args, **kwargs):
                nonlocal current
                label = name
                page = 0
                if name in ("find_tables", "get_text"):
                    page = args[0].number + 1
                    label += "." + (kwargs.get("vertical_strategy", "default") if name == "find_tables"
                                    else str(args[1] if len(args) > 1 else kwargs.get("option", "text")))
                    if label == "get_text.dict" and page not in starts:
                        starts[page] = perf_counter()
                        current = page
                elif name in ("collect_page_visuals", "_extract_strict_table_rows"):
                    page = current
                calls[page][label] += 1
                start = perf_counter()
                try:
                    return original(*args, **kwargs)
                finally:
                    seconds[page][label] += perf_counter() - start
                    if name == "extract_blocks_with_pdf_reader":
                        starts["end"] = perf_counter()
            stack.enter_context(patch.object(owner, name, timed))

        for name in ("check_pdf_quality", "chunk_parsed_blocks", "extract_blocks_with_pdf_reader",
                     "_extract_strict_table_rows"):
            observe(parser, name)
        observe(source_visuals, "collect_page_visuals")
        observe(pymupdf, "open")
        observe(pymupdf.Page, "get_text")
        observe(pymupdf.Page, "find_tables")
        start = perf_counter()
        doc = parser.parse_sop_pdf_with_pdf_reader(
            pdf, folder / "embedded", source_visuals=visuals, source_visual_directory=folder / "original")
        elapsed = perf_counter() - start
    save(folder / "parsed.json", doc.model_dump(mode="json"))
    save(folder / "visuals.json", [v.model_dump(mode="json") for v in visuals])
    pages = doc.quality_report.total_pages
    result = dict(status="parsed", file=pdf.name, sha256=doc.quality_report.source_sha256,
                  pages=pages, seconds=elapsed, calls=calls, inclusive_seconds=seconds,
                  page_window_seconds={i: starts.get(i+1, starts["end"])-starts[i]
                                       for i in range(1, pages+1) if i in starts},
                  characters=len(doc.front_matter_markdown)+sum(len(c.content_markdown) for c in doc.chunks),
                  chunks=len(doc.chunks), sections=len({(c.section_number, c.section_title) for c in doc.chunks}),
                  tables=sum(len(c.tables) for c in doc.chunks), visuals=len(visuals),
                  embedded=len(doc.visual_asset_manifest), warnings=[w.code for w in doc.warnings])
    if not result["characters"]:
        result["status"] = "no text"
    if pdf.parent.name == "input_sops":
        code = pdf.stem.split("(")[1].rstrip(")")
        with patch.object(pdf_inventory, "classify_sop", return_value=load_category_template(code).classification):
            package = pdf_inventory.extract_pdf_inventory(doc, Settings(_env_file=None, llm_api_key=""))
        save(folder / "inventory.json", package.model_dump(mode="json"))
        report = validate_source_grounding(doc, package, verify_claims=True, verify_sequence=True)
        result["offline_grounding"] = report.status
        save(folder / "grounding.json", report.model_dump(mode="json"))
    save(folder / "metrics.json", result)


def run(root, stage):
    files = list(Path("samples/input_sops").glob("SOP_*.pdf"))
    for kind in ("text", "plain", "tables", "columns", "diagram", "headers", "scan", "scale"):
        for pages in SIZES if kind == "scale" else (3,):
            pdf = root / "generic-fixtures" / f"{kind}-{pages}.pdf"
            if not pdf.exists():
                make_pdf(pdf, pages, kind)
            files.append(pdf)
    data = {}
    for pdf in files:
        folder = root / stage / pdf.stem
        folder.mkdir(exist_ok=True)
        if not (folder / "metrics.json").exists():
            try:
                subprocess.run([sys.executable, "-B", "-m", "tests.benchmarks.phase0_pdf",
                                str(pdf), str(folder), "worker"], timeout=180, check=True)
            except subprocess.TimeoutExpired:
                data[pdf.stem] = dict(status="timeout", timeout_seconds=180)
                continue
            except subprocess.CalledProcessError:
                data[pdf.stem] = dict(status="incomplete")
                continue
        data[pdf.stem] = json.loads((folder / "metrics.json").read_text("utf8"))
    save(root / "performance" / f"{stage}-pdf.json", data)


if __name__ == "__main__":
    if len(sys.argv) == 4:
        profile(Path(sys.argv[1]), Path(sys.argv[2]))
    else:
        run(Path(sys.argv[1]), sys.argv[2])
