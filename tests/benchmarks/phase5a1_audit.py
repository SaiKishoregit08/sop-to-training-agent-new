"""Freeze the evidence and keep a local, redacted audit of the prior run."""
from pathlib import Path
import json

from tests.benchmarks.narration_readiness import ROOT, build_identity, digest, write

OUT = ROOT / "phase5a1"


def audit():
    prior = ROOT / "phase5a"
    matrix = {
        "workflow_and_guards": ("Already implemented and verified", "See the Phase 5A regression and audio transcripts."),
        "decision_semantics": ("Confirmed defect", "Connector prose is mandatory source wording. The holdout repair changed action objects and introduced an unsupported step."),
        "conditional_scope": ("Partially implemented", "The existing gate targets one small set of technical reference words. The repair gives the model feedback but does not restore a known source span."),
        "bounded_repairs": ("Already implemented and verified", "Candidate and provider budgets exist. The two held cases require targeted strategies."),
        "visual_resolution": ("Partially implemented", "Native data, descriptions and decorative flags work. The caption exception can let a bare figure label suppress an unresolved image."),
        "visual_ocr": ("Missing functionality", "Local OCR can support the audit. Its output alone cannot certify visual relationships or instruction completeness."),
        "external_vision": ("Unable to verify", "No declared vision capability or permission to send company images."),
        "delivery": ("Partially implemented", "Several verified drafts add headings or repeat the relationship in an opening."),
        "semantic_repetition": ("Implemented but insufficiently tested", "Localized delivery findings can trigger removal after the coverage gate. Qualifiers and intentional reinforcement require separate tests."),
        "fifteen_domains": ("Missing functionality", "The previous release evaluated three synthetic decks."),
        "layout_invariance": ("Partially implemented", "Prior coverage includes paragraphs, panels and native tables."),
        "negative_mutations": ("Partially implemented", "Prior tests cover many source changes. Branch semantics, explicit scope and visual classifications need additional cases."),
        "company_decks": ("Implemented but insufficiently tested", "The three exact decks were uploaded locally. Twelve slides still need visual investigation."),
        "timing_and_cost": ("Already implemented and verified", "Phase 5A captures stage tokens and transport attempts. Add median and per-slide comparisons."),
    }
    manifests = json.loads((prior / "run-manifest.json").read_text(encoding="utf-8"))
    assert manifests["frozen-live/pilot"]["build"] == build_identity()
    audited = ["run-manifest.json", "phase4-audit.json", "side-by-side.md", "matched-scripts-and-coverage.json",
               "cost-timing-and-errors.json", "company-local-upload.json"]
    write(OUT / "PHASE5A_GAP_MATRIX.json", {
        "build": build_identity(), "gaps": {key: {"status": status, "evidence": note} for key, (status, note) in matrix.items()},
        "prior_evidence_sha256": {name: digest((prior / name).read_bytes()) for name in audited},
        "reserved": {path.name: digest(path.read_bytes()) for path in sorted((OUT / "fixtures").glob("*.pptx"))},
    })


if __name__ == "__main__":
    audit()
