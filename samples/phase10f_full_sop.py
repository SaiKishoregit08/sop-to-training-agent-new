"""Exercise the real upload route with offline category replays for Phase 10F."""

from argparse import ArgumentParser
from io import BytesIO
import json
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from zipfile import ZipFile

import pymupdf
from fastapi.testclient import TestClient

from samples.phase10c_visual_training import production_hashes
from src.api import main as api
from src.core.config import Settings, get_settings
from src.first_stage import pdf_inventory
from src.first_stage.classifier import load_category_template
from src.ingestion.parser import collect_annexure_criteria
from src.ingestion.source_visuals import bind_source_visuals
from src.ppt_builder.full_visual_training import build_full_visual_training
from src.validation.source_grounding_gate import validate_source_grounding

_SAMPLES = Path(__file__).resolve().parent
_OUT = _SAMPLES / "output"
_PILOT = _OUT / "phase10f_pilot"
_CONTROLS = {
    "SOP-ENG-047": "3a379e063d78468fbe7fb14637734c21",
    "SOP-WH-082": "58b46e8bbc1440b0ba77f03ef50b9941",
}


def _json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _claim_map(inventory: dict) -> dict:
    return {row["req_id"]: {key: row[key] for key in (
        "group_label", "statement", "verbatim_limits", "exceptions", "source", "presentation", "eligibility",
    )} for module in inventory["modules"] for row in module["requirements"]}


def acceptance() -> None:
    from tests.test_actual_ppt import _multipart_steps
    from tests.test_phase83_acceptance import cleaning_pdf

    production = production_hashes()
    originals = [(p.name, p.read_bytes(), p.stem.rsplit("(", 1)[1][:-1]) for p in sorted((_SAMPLES / "input_sops").glob("*.pdf"))]
    fixtures = (*originals, ("SOP-TEST-833.pdf", cleaning_pdf(), "T05-02"),
                ("SOP-TEST-904.pdf", _multipart_steps(), "T05-01"))
    _PILOT.mkdir(parents=True, exist_ok=True)
    summary = {}
    with patch.dict(api.app.dependency_overrides, {get_settings: lambda: Settings(_env_file=None), api.get_output_dir: lambda: _OUT}):
        with TestClient(api.app) as client:
            for filename, source, category in fixtures:
                fixed = load_category_template(category).classification
                with patch.object(pdf_inventory, "classify_sop", return_value=fixed):
                    response = client.post("/api/v1/sops/generate-pptx-from-pdf", params={"presentation_mode": "visual_training"},
                                           files={"file": (filename, source, "application/pdf")})
                response.raise_for_status()
                with ZipFile(BytesIO(response.content)) as bundle:
                    names = set(bundle.namelist())
                    report = json.loads(bundle.read("FINAL_VALIDATION_REPORT.json"))
                    run = json.loads(bundle.read("CURRENT_RUN.json"))
                    sop = report["sop_id"]
                    fresh = json.loads(bundle.read("SOURCE_INVENTORY.json")) if "SOURCE_INVENTORY.json" in names else None
                    entry = {"source_file": filename, "record": run, "result": report,
                             "category_replay": category, "provider_calls": 0}
                    if (
                        sop in _CONTROLS and fresh is not None
                    ):
                        control = _OUT / "actual_ppt" / sop / "runs" / _CONTROLS[sop]
                        baseline = json.loads((control / "SOURCE_INVENTORY.json").read_bytes())
                        earlier, later = _claim_map(baseline), _claim_map(fresh)
                        differences = {"archived_count": len(earlier), "fresh_count": len(later),
                                       "missing": sorted(earlier.keys() - later.keys()),
                                       "added": sorted(later.keys() - earlier.keys()),
                                       "changed": sorted(key for key in earlier.keys() & later.keys() if earlier[key] != later[key]),
                                       "source_hash_matches": baseline["document_metadata"]["source_sha256"] ==
                                                              fresh["document_metadata"]["source_sha256"]}
                        old = json.loads((control / "VALIDATION_REPORT.json").read_bytes())
                        words = (old.get("presentation_density") or {}).get("main_slide_words", [])
                        entry["phase9"] = {"reconciliation": differences, "main": old["main_slide_count"],
                                           "supporting": old["slide_count"] - old["main_slide_count"],
                                           "mean_words": round(sum(words)/len(words), 1) if words else None,
                                           "median_words": median(words) if words else None,
                                           "tables": old["editable_technical_tables"], "rows": old["editable_technical_rows"]}
                    if "STAGE_TIMINGS.json" in names:
                        entry["timings_seconds"] = json.loads(bundle.read("STAGE_TIMINGS.json"))
                    summary[sop] = entry
                    print(sop, run["status"], report["slide_count"], flush=True)
    if production_hashes() != production:
        raise AssertionError("A Phase 9 primary deck changed.")
    _json(_PILOT / "END_TO_END_RESULTS.json", {"runs": summary, "production_sha256": production,
                                                "classification": "offline category replay; fresh PDF extraction"})


def _long_pdf(path: Path, pages: int) -> None:
    """Reproduce the audit's bounded synthetic page and clause stress pattern."""
    with pymupdf.open() as pdf:
        cover = pdf.new_page()
        for i, line in enumerate((
            f"SOP-TEST-{pages:03d}: Verify Inert Training Fixtures", "Version: 1.0", "Department: Engineering",
            "Approval Status: APPROVED", "Approved By: Fixture Quality Assurance", "Approval Date: 2026-01-01",
            "Effective Date: 2026-01-02", "1.0 Purpose", "This procedure covers inspection of inert training fixtures.",
        )):
            cover.insert_text((42, 45 + i * 21), line, fontsize=11)
        for section in range(2, pages + 1):
            page = pdf.new_page()
            page.insert_text((42, 50), f"{section}.0 Fixture Inspection", fontsize=13)
            page.insert_text((42, 80), f"1. Verify placement: Inspect fixture {section} for visible damage.", fontsize=11)
            page.insert_text((42, 108), f"2. Record inspection: Record the inspection of fixture {section} in the log.", fontsize=11)
        pdf.save(path)


def _peak_working_set_mib() -> float | None:
    if os.name != "nt":
        import resource
        import sys

        size = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(size / (1024**2 if sys.platform == "darwin" else 1024), 1)
    import ctypes
    from ctypes import wintypes

    class Memory(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD), *((name, ctypes.c_size_t) for name in (
            "peak", "working", "peak_paged", "paged", "peak_non_paged", "non_paged", "pagefile", "peak_pagefile",
        ))]

    counters = Memory()
    counters.size = ctypes.sizeof(counters)
    process = ctypes.windll.kernel32.GetCurrentProcess
    process.restype = wintypes.HANDLE
    query = ctypes.windll.psapi.GetProcessMemoryInfo
    query.argtypes = (wintypes.HANDLE, ctypes.POINTER(Memory), wintypes.DWORD)
    return round(counters.peak / 1024**2, 1) if query(process(), ctypes.byref(counters), counters.size) else None


def scale() -> None:
    results = []
    settings = Settings(_env_file=None)
    with TemporaryDirectory(prefix="visual_scale_") as scratch:
        root = Path(scratch)
        for pages in (10, 30, 60, 120):
            source = root / f"scale_{pages}.pdf"
            _long_pdf(source, pages)
            images = []
            started = perf_counter()
            parsed = api.ingest_sop_pdf(source, settings, asset_directory=root, source_visuals=images,
                                        separate_reviewed_figure_text=True)
            with patch.object(pdf_inventory, "classify_sop", return_value=load_category_template("T05-07").classification):
                package = pdf_inventory.extract_pdf_inventory(parsed, settings)
            parse_seconds = perf_counter() - started
            started = perf_counter()
            grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                                  verify_claims=True, verify_sequence=True)
            verify_seconds = perf_counter() - started
            result = {"pages": pages, "sha256": package.document_metadata.source_sha256,
                      "extraction_seconds": round(parse_seconds, 2), "grounding_seconds": round(verify_seconds, 2),
                      "claims": len(grounding.claim_evidence), "grounding": grounding.status}
            if grounding.passed:
                started = perf_counter()
                inventory = bind_source_visuals(package, parsed.quality_report.source_sha256, images)
                built = build_full_visual_training(package, grounding, settings, inventory,
                                                   collect_annexure_criteria(parsed, package.annexures), {})
                result.update(static_slides=len(built.resolved.pages), units=len(built.baseline.units),
                              composition_and_readback_seconds=round(perf_counter() - started, 2),
                              saved_pptx_bytes=len(built.rendered.content), saved_object_pass=built.rendered.report.automated_checks_passed)
            else:
                result["issues"] = [issue.code for issue in grounding.issues]
            result["cumulative_process_peak_working_set_mib"] = _peak_working_set_mib()
            results.append(result)
            print(result, flush=True)
    _PILOT.mkdir(parents=True, exist_ok=True)
    _json(_PILOT / "LARGE_SOP_BENCHMARK.json", {"results": results, "kind": "synthetic local fixture",
                                                "rendered": False, "memory": "cumulative process high-water mark",
                                                "scope": "ingestion through saved static PPTX readback"})


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--scale", action="store_true")
    arguments = parser.parse_args()
    scale() if arguments.scale else acceptance()
