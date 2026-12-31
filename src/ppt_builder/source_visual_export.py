"""Command-line preservation of source visuals for an existing SOP package."""

import argparse
from pathlib import Path

from pydantic import TypeAdapter

from src.core.config import get_settings
from src.core.schemas import IntermediateJSONPackage
from src.core.source_visuals import VisualRegionReview
from src.ingestion.source_visuals import extract_source_visual_inventory
from src.ppt_builder import generate_pptx
from src.prompt_engine.eligibility import evaluate_eligibility


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path, help="Destination PPTX filename")
    parser.add_argument("--review", type=Path, help="Optional JSON list of visual-region corrections")
    parser.add_argument("--inventory-only", action="store_true", help="Extract assets for review before export")
    args = parser.parse_args()
    package = IntermediateJSONPackage.model_validate_json(args.package.read_bytes())
    settings = get_settings()
    evaluate_eligibility(package, settings)
    reviews = TypeAdapter(tuple[VisualRegionReview, ...]).validate_json(args.review.read_bytes()) if args.review else ()
    asset_root = args.output.parent / "visual_assets" / package.document_metadata.source_sha256
    inventory = extract_source_visual_inventory(args.pdf, package, asset_root, reviews)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    inventory_path = args.output.with_suffix(".visual-inventory.json")
    inventory_path.write_text(inventory.model_dump_json(indent=2), encoding="utf-8")
    print(f"Source visual inventory: {inventory_path} ({len(inventory.assets)} assets)")
    if args.inventory_only:
        return 0
    result = generate_pptx(package, args.output, settings, asset_root=asset_root, visual_inventory=inventory)
    report = result.visual_traceability
    assert report is not None
    report_path = args.output.with_suffix(".visual-report.json")
    report_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    layout = result.layout_report
    if layout is not None:
        args.output.with_suffix(".layout-report.json").write_text(layout.model_dump_json(indent=2), encoding="utf-8")
    final = result.final_validation
    if final is not None:
        args.output.with_suffix(".final-validation.json").write_text(final.model_dump_json(indent=2), encoding="utf-8")
    print(f"{args.output}: {result.slide_count} slides. Visual validation: {report.status}. Report: {report_path}")
    return 0 if report.validated and final and final.automated_checks_passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
