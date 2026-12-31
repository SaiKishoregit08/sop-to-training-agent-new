"""Generate and verify the source-faithful ENG form teaching pilot offline."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pymupdf
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Inches

from samples.phase10a_eng047 import load_pilot_source
from samples.phase10c_visual_training import production_hashes
from samples.phase10e_validation import Pilot, load_pilots, render_preview
from src.core.config import Settings
from src.core.form_regions import ExtractedFormRegion, FormRowRequest, VerifiedFormRegion
from src.core.schemas import IntermediateJSONPackage
from src.core.source_visuals import SourceVisualInventory
from src.first_stage import pdf_inventory
from src.first_stage.classifier import load_category_template
from src.ingestion.form_regions import FormRegionError, extract_form_regions
from src.ingestion.parser import parse_sop_pdf_with_pdf_reader
from src.ingestion.source_visuals import extract_source_visual_inventory
from src.ppt_builder.form_walkthrough import render_form_walkthrough
from src.validation.form_walkthrough import validate_form_walkthrough

_SAMPLES = Path(__file__).resolve().parent
_OUTPUT = _SAMPLES / "output/phase10e1_pilot"
_BASE = _SAMPLES / "output/phase10d_pilot"
_ENG_SOURCE = ("FORM-ENG-047-A", "SRC-P006-ANNEXURE-01", 6, "TBL-006")


@dataclass(frozen=True)
class FormsPilot:
    baseline: Pilot
    trusted: tuple[tuple[ExtractedFormRegion, ...], ...]
    crosswalk: tuple[VerifiedFormRegion, ...]
    content: bytes


def _row(source, row: int) -> FormRowRequest:
    form, asset, page, table = source
    return FormRowRequest(form_id=form, original_asset_id=asset, page=page, table_id=table, row=row)


def load_forms_pilot() -> FormsPilot:
    baseline = load_pilots()["ENG"]
    evidence = load_pilot_source()
    package = evidence.package
    source = _SAMPLES / "input_sops" / package.document_metadata.source_filename
    requests = tuple(_row(_ENG_SOURCE, n) for n in (2, 8, 7))
    extracted = extract_form_regions(source, package, baseline.source.original_visuals, requests)
    for item in extracted:
        v = item.verified
        bound = [r for r in baseline.source.spec.source_references if r.annexure_row
                 and (r.annexure_row.annexure_id, r.annexure_row.page, r.annexure_row.table_id, r.annexure_row.row)
                 == (v.request.form_id, v.request.page, v.request.table_id, v.request.row)]
        if len(bound) != 1 or bound[0].original_statement != v.criterion or bound[0].citation != v.source:
            raise ValueError("The enlargement does not match the already verified Phase 10B annexure evidence.")
    content = render_form_walkthrough(baseline.content, (extracted[:2], extracted[2:]))
    trusted = extract_form_regions(source, package, baseline.source.original_visuals, requests)
    return FormsPilot(baseline, (trusted[:2], trusted[2:]), tuple(item.verified for item in extracted), content)


MUTATIONS = {
    "wrong_source_page": "source_page", "wrong_table_row": "source_row", "incorrect_crop_coordinates": "source_coordinates",
    "missing_row_label": "form_label", "changed_technical_value": "form_label", "lost_applicable_condition": "form_label",
    "cropped_out_exception": "excerpt_crop", "modified_image_bytes": "excerpt_bytes",
    "unverified_enlargement_source": "unverified_source", "mismatched_form_identifier": "source_form",
    "misleading_annotation": "misleading_highlight", "unsupported_added_text": "unsupported_form_object",
    "missing_complete_original": "missing_complete_form", "missing_citation": "form_citation",
    "hidden_checklist_value": "hidden_form_content", "unreadably_small_zoom": "excerpt_unreadable", "changed_review_status": "review_status",
}


def _shape(deck, name):
    return next(shape for slide in deck.slides for shape in slide.shapes if shape.name == name)


def mutate(pilot: FormsPilot, case: str) -> tuple[bytes, tuple[VerifiedFormRegion, ...]]:
    first, *rest = pilot.crosswalk
    if case in {"wrong_source_page", "wrong_table_row", "mismatched_form_identifier"}:
        updates = {"wrong_source_page": {"page": 5}, "wrong_table_row": {"row": 3},
                   "mismatched_form_identifier": {"form_id": "FORM-ENG-047-B"}}
        request = first.request.model_copy(update=updates[case])
        return pilot.content, (first.model_copy(update={"request": request}), *rest)
    if case == "incorrect_crop_coordinates":
        x0, y0, x1, y1 = first.excerpt.bbox
        excerpt = first.excerpt.model_copy(update={"bbox": (x0, y0 + 10, x1, y1)})
        return pilot.content, (first.model_copy(update={"excerpt": excerpt}), *rest)
    if case == "unverified_enlargement_source":
        return pilot.content, (first.model_copy(update={"source_sha256": "0" * 64}), *rest)
    deck = Presentation(BytesIO(pilot.content))
    if case in {"missing_row_label", "missing_complete_original", "missing_citation"}:
        key = {"missing_row_label": "Form: row 2 activity", "missing_complete_original": "Original:" + _ENG_SOURCE[1],
               "missing_citation": "Form: source"}[case]
        shape = _shape(deck, key)
        shape._element.getparent().remove(shape._element)
    elif case in {"changed_technical_value", "lost_applicable_condition"}:
        run = _shape(deck, "Form: row 7 criterion").text_frame.paragraphs[0].runs[0]
        run.text = run.text.replace("65", "75") if case == "changed_technical_value" else run.text.replace("; no abnormal noise", "")
    elif case in {"cropped_out_exception", "modified_image_bytes", "unreadably_small_zoom"}:
        shape = _shape(deck, "Form: row 7 source pixels")
        if case == "cropped_out_exception":
            shape.crop_bottom = 0.5
        elif case == "unreadably_small_zoom":
            shape.width //= 3
            shape.height //= 3
        else:
            with Image.open(BytesIO(shape.image.blob)) as image:
                modified = image.convert("RGB")
                modified.putpixel((10, 10), (250, 3, 2))
                data = BytesIO()
                modified.save(data, "PNG")
            _, rid = shape.part.get_or_add_image_part(BytesIO(data.getvalue()))
            shape._pic.blipFill.blip.rEmbed = rid
    elif case == "misleading_annotation":
        _shape(deck, "Form: locate row 7").top -= Inches(0.4)
    elif case == "unsupported_added_text":
        deck.slides[-1].shapes.add_textbox(Inches(1), Inches(5.5), Inches(9), Inches(0.8)).text = "Repairs are optional."
    elif case == "hidden_checklist_value":
        _shape(deck, "Form: row 7 criterion")._element.xpath("./*/p:cNvPr")[0].set("hidden", "1")
    elif case == "changed_review_status":
        deck.core_properties.subject = "APPROVED"
    else:
        raise KeyError(case)
    result = BytesIO()
    deck.save(result)
    return result.getvalue(), pilot.crosswalk


def generalization() -> dict:
    run = _SAMPLES / "output/actual_ppt/SOP-WH-082/runs/58b46e8bbc1440b0ba77f03ef50b9941"
    package = IntermediateJSONPackage.model_validate_json((run / "SOURCE_INVENTORY.json").read_bytes())
    trace = json.loads((run / "TRACEABILITY_REPORT.json").read_bytes())
    verified = {item["asset_id"] for item in trace["visuals"]["placements"] if item["status"] == "verified"}
    inventory = SourceVisualInventory(sop_id=trace["sop_id"], source_sha256=trace["source_sha256"],
                                      assets=[a for a in trace["source_visual_inventory"] if a["asset_id"] in verified])
    source = _SAMPLES / "input_sops" / package.document_metadata.source_filename
    request = _row(("FORM-WH-082-A", "SRC-P006-ANNEXURE-01", 6, "TBL-006"), 1)
    try:
        extract_form_regions(source, package, inventory, (request,))
    except FormRegionError as exc:
        return {"form": request.form_id, "source": package.document_metadata.source_filename,
                "page": request.page, "table_id": request.table_id, "status": "held for complete-source fallback",
                "reason": str(exc), "coordinates": "none inferred"}
    raise ValueError("A blank form header continuation must not become an operational teaching row.")


def synthetic_form() -> dict:
    from tests.test_instructional_pptx import synthetic_pdf

    with TemporaryDirectory(prefix="form_fixture_") as directory:
        root = Path(directory)
        pdf = root / "fixture.pdf"
        pdf.write_bytes(synthetic_pdf())
        parsed = parse_sop_pdf_with_pdf_reader(pdf, root / "assets", separate_reviewed_figure_text=True)
        with patch.object(pdf_inventory, "classify_sop", return_value=load_category_template("T05-07").classification):
            package = pdf_inventory.extract_pdf_inventory(parsed, Settings(_env_file=None))
        inventory = extract_source_visual_inventory(pdf, package, root / "visuals")
        request = _row(("FORM-TEST-72A", "SRC-P002-ANNEXURE-01", 2, "TBL-001"), 1)
        automatic, = extract_form_regions(pdf, package, inventory, (request,))
        # Check an explicit coordinate override against the verified grid in the existing fixture.
        reviewed = request.model_copy(update={"reviewed_row_bbox": (42, 98, 537, 121)})
        reproduced, = extract_form_regions(pdf, package, inventory, (reviewed,))
    if reproduced.row_png != automatic.row_png or reproduced.header_png != automatic.header_png:
        raise ValueError("The reviewed source rectangle and automatic grid produced different pixels.")
    return {"form": request.form_id, "status": "verified extraction from synthetic form fixture",
            "source": automatic.verified.model_dump(mode="json"),
            "reviewed_coordinate_check": reproduced.verified.coordinates}


def _json(name: str, payload) -> None:
    (_OUTPUT / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _sheet(inputs: list[tuple[Path, str]], path: Path) -> None:
    columns = 2 if len(inputs) == 4 else min(3, len(inputs))
    sheet = Image.new("RGB", (columns * 492 + 12, ((len(inputs) + columns - 1) // columns) * 310 + 36), "#e8eef2")
    draw = ImageDraw.Draw(sheet)
    draw.text((12, 9), "ENG-047 / Phase 10E.1 form readability review", fill="#102a43")
    for i, (image_file, caption) in enumerate(inputs):
        x, y = 12 + i % columns * 492, 28 + i // columns * 310
        with Image.open(image_file) as image:
            image.thumbnail((480, 270))
            sheet.paste(image, (x, y))
        draw.text((x, y + 277), caption, fill="#102a43")
    sheet.save(path)


def _previews(pdf: bytes) -> bytes:
    (_OUTPUT / "ENG_FORMS_REVIEW.pdf").write_bytes(pdf)
    folder = _OUTPUT / "ENG_slides"
    folder.mkdir(exist_ok=True)
    slides = []
    with pymupdf.open(stream=pdf, filetype="pdf") as rendered, pymupdf.open() as base_view:
        base_view.insert_pdf(rendered, from_page=0, to_page=10)
        original = base_view.tobytes()
        for n, page in enumerate(rendered, 1):
            output = folder / f"{n:02d}.png"
            scale = 1440 / page.rect.width
            page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).save(output)
            slides.append((output, f"Slide {n:02d}" + {11: " · complete original", 12: " · rows 2 and 8", 13: " · row 7"}.get(n, "")))
    _sheet(slides, _OUTPUT / "ENG_FORMS_CONTACT_SHEET.png")
    _sheet([(_BASE / "ENG_slides/11.png", "Phase 10E · original reference"), *slides[10:]],
           _OUTPUT / "ENG_FORMS_BEFORE_AFTER_CONTACT_SHEET.png")
    return original


def main() -> None:
    previous = {file: sha256(file.read_bytes()).hexdigest()
                for phase in ("phase10d_pilot", "phase10e_validation") for file in (_SAMPLES / "output" / phase).rglob("*")
                if file.is_file()}
    primary = production_hashes()
    pilot = load_forms_pilot()
    _OUTPUT.mkdir(parents=True, exist_ok=True)
    destination = _OUTPUT / "ENG_VISUAL_TRAINING_FORMS_IMPROVED.pptx"
    destination.write_bytes(pilot.content)
    saved = destination.read_bytes()
    pdf, status = render_preview(saved)
    if pdf is None or status != "passed":
        raise ValueError(f"The exact saved form pilot did not render successfully. {status}")
    checked = validate_form_walkthrough(saved, pilot.baseline.content, pilot.trusted, pilot.crosswalk, pdf)
    baseline_pdf = _previews(pdf)
    saved_baseline = pilot.baseline.assess(checked.baseline_view, baseline_pdf)
    if not checked.report.passed or not saved_baseline.fidelity.automated_checks_passed:
        raise ValueError(f"Form walkthrough or preserved Phase 10D readback failed. {checked.report.findings} "
                         f"{saved_baseline.fidelity.diagnostics}")
    if any((f.code, f.slide, f.severity) != ("original_artwork_small", 11, "HIGH") for f in saved_baseline.findings
           if f.severity in {"HIGH", "BLOCKER"}):
        raise ValueError("An unrelated high-severity baseline finding blocks the pilot.")

    mutation_rows = []
    for case, expected in MUTATIONS.items():
        data, claimed = mutate(pilot, case)
        report = validate_form_walkthrough(data, pilot.baseline.content, pilot.trusted, claimed).report
        issue = next((finding for finding in report.findings if finding.code == expected), None)
        if report.passed or issue is None:
            raise ValueError(f"Missed expected form mutation {case}: {report.findings}")
        mutation_rows.append(f"| {case.replace('_', ' ')} | `{expected}` | {issue.correction} |")
    (_OUTPUT / "NEGATIVE_MUTATION_RESULTS.md").write_text(
        f"# Phase 10E.1 unsafe form mutations\n\nAll {len(mutation_rows)} cases were held.\n\n"
        "| Mutation | Finding | Correction |\n| --- | --- | --- |\n" + "\n".join(mutation_rows) + "\n", encoding="utf-8")
    fixtures = [synthetic_form(), generalization()]
    row_slides = {row: result["slide"] for result in checked.report.rows for row in result["rows"]}
    _json("SOURCE_REGION_CROSSWALK.json", [{**v.model_dump(mode="json"), "teaching_slide": row_slides[v.request.row]}
                                           for v in pilot.crosswalk])
    _json("ARTWORK_ENLARGEMENT_VALIDATION.json", {
        "improved_pptx_sha256": sha256(saved).hexdigest(), "walkthrough": checked.report.model_dump(mode="json"),
        "preserved_visual_quality": saved_baseline.model_dump(mode="json"), "additional_fixtures": fixtures,
        "review_status": "REVIEW REQUIRED", "prior_automated_teaching_view_high": "remediated by verified supplement",
        "complete_original_projection_limitation": "open; complete source reference or handout",
        "new_high_or_blocker_findings": 0, "human_projection": "not_assessed",
        "held_negative_mutations": len(mutation_rows), "original_production_sha256": primary,
    })
    if any(sha256(file.read_bytes()).hexdigest() != digest for file, digest in previous.items()) or primary != production_hashes():
        raise AssertionError("A previous pilot artifact or original production deck changed.")


if __name__ == "__main__":
    main()
