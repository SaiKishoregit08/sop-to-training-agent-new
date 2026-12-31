"""Stage an isolated redesign and compare its rendered slides with a prior complete deck."""

from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from shutil import copyfile
from tempfile import TemporaryDirectory
from uuid import uuid4

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
import pymupdf

from src.api.main import ingest_sop_pdf
from src.core.config import Settings, get_settings
from src.first_stage.pdf_inventory import extract_pdf_inventory
from src.first_stage.training_heading_evidence import training_headings
from src.ingestion.parser import collect_annexure_criteria
from src.ingestion.source_visuals import bind_source_visuals
from src.ppt_builder.training_redesign import REVIEW, plan_redesign, render_redesign
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import validate_source_grounding
from src.validation.training_redesign import audit_redesign

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "output" / "visual_training_redesign_evidence"
DESTINATION = ROOT / "output" / "visual_training_redesign"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build(source, category, work, settings):
    visuals = []
    parsed = ingest_sop_pdf(source, settings, asset_directory=work / "assets",
                            source_visuals=visuals, separate_reviewed_figure_text=True)
    package = extract_pdf_inventory(parsed, settings, verified_category=category)
    if package.document_metadata.source_sha256 != sha256(source.read_bytes()).hexdigest():
        raise ValueError("The extracted training package differs from the supplied PDF revision.")
    grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                          verify_claims=True, verify_sequence=True)
    inventory = bind_source_visuals(package, package.document_metadata.source_sha256, visuals)
    criteria = collect_annexure_criteria(parsed, package.annexures)
    plan = plan_redesign(package, grounding, settings, inventory, criteria, training_headings(parsed, package))
    artwork = {asset.asset_id: Path(asset.file_ref).read_bytes() for asset in inventory.assets
               if asset.asset_id in plan.artwork_index}
    content = render_redesign(package, plan, artwork, criteria)
    return package, grounding, plan, criteria, artwork, content


def _contact_sheets(pdf, folder, prefix):
    for first in range(0, len(pdf), 9):
        count = min(9, len(pdf) - first)
        sheet = Image.new("RGB", (1328, 270 * ((count + 2) // 3) + 12), "#e5ebf0")
        draw = ImageDraw.Draw(sheet)
        for i in range(count):
            page = pdf[first + i]
            zoom = 430 / page.rect.width
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            x, y = 10 + 440 * (i % 3), 10 + 270 * (i // 3)
            sheet.paste(Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples), (x, y))
            draw.text((x + 2, y + 248), f"{prefix}  {first + i + 1:02}", fill="#102a43")
        sheet.save(folder / f"{prefix}_{first // 9 + 1:02}.png")


def _compare(before_pdf, after_pdf, audit, prior_crosswalk, previous_deck, folder):
    before_rows = {row["requirement_id"]: {p["slide"] for p in row.get("visible_placements", ())}
                   for row in prior_crosswalk}
    paired = []
    originals = {}
    prior_titles = {}
    for index, slide in enumerate(previous_deck.slides, 1):
        for shape in slide.shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                originals.setdefault(sha256(shape.image.blob).hexdigest(), []).append(index)
            if shape.name in {"Chrome: visual title", "Form: title", "Training title"} and shape.has_text_frame:
                prior_titles[index] = shape.text
    with pymupdf.open(before_pdf) as old, pymupdf.open(after_pdf) as new, pymupdf.open() as comparison:
        for i, summary in enumerate(audit["slides"], 1):
            same_source = Counter(
                number for row in audit["crosswalk"] if row["slide"] == i
                for number in before_rows.get(row["requirement_id"], ())
            )
            strongest = sorted(same_source, key=lambda number: (-same_source[number], number))
            if not strongest:
                strongest = originals.get(summary["source_artwork_sha256"], ())
            if not strongest and summary["layout"] == "form_checks":
                form_id = summary["title"].split("·")[-1].strip()
                strongest = [number for number, title in prior_titles.items()
                             if form_id in title and "walkthrough" in title.casefold()]
            match = strongest[0] if strongest else None
            page = comparison.new_page(width=1330, height=462)
            page.insert_text((24, 26), f"Training redesign / Slide {i:02} / {REVIEW}", fontsize=16)
            page.insert_text((24, 53), (f"Previous complete deck / Slide {match:02}" if match else
                          "Previous deck / No matched requirement page"), fontsize=13)
            page.insert_text((672, 53), f"Redesign / {summary['title']}", fontsize=13)
            if match:
                page.show_pdf_page(pymupdf.Rect(24, 65, 649, 417), old, match - 1)
            page.show_pdf_page(pymupdf.Rect(672, 65, 1297, 417), new, i - 1)
            page.insert_text((24, 442), f"Other previous source placements: {', '.join(map(str, strongest[1:])) or 'None'}",
                             fontsize=11)
            paired.append({"new_slide": i, "previous_slide": match, "other_previous_slides": strongest[1:]})
        comparison.save(folder / "BEFORE_AFTER.pdf", deflate=True, garbage=4)
        _contact_sheets(old, folder, "PREVIOUS")
        _contact_sheets(new, folder, "REDESIGN")
        write_json(folder / "COMPARISON_INDEX.json", paired)
        write_json(folder / "RENDERED_DENSITY.json", {"previous": _density(old), "redesign": _density(new)})
        return len(old), len(new)


def _density(document):
    rows = []
    for number, page in enumerate(document, 1):
        area = pymupdf.Rect(0, page.rect.height * .18, page.rect.width, page.rect.height * .91)
        blocks = [entry[4].strip() for entry in page.get_text("blocks", clip=area)
                  if entry[6] == 0 and entry[4].strip()]
        rows.append({"slide": number, "body_words": sum(len(text.split()) for text in blocks),
                     "rendered_blocks_35_words": sum(len(text.split()) >= 35 for text in blocks)})
    return rows


def stage(inputs, location):
    location.mkdir(parents=True, exist_ok=False)
    collected = []
    local = Settings(_env_file=None, ingestion_provider="pdf_reader", allow_unapproved_draft_review=False)
    for source, category, previous, witness in inputs:
        settings = (get_settings().model_copy(update={"allow_unapproved_draft_review": False,
                                                     "ingestion_provider": "pdf_reader"})
                    if category == "auto" else local)
        with TemporaryDirectory(prefix="sop_training_redesign_") as temporary:
            work = Path(temporary)
            package, grounding, plan, criteria, artwork, content = build(
                Path(source), None if category == "auto" else category, work, settings,
            )
            meta = package.document_metadata
            if not re.fullmatch(r"[A-Za-z0-9_-]+", meta.sop_id):
                raise ValueError("The validated SOP ID is not safe for an artifact filename.")
            folder = location / meta.sop_id
            folder.mkdir()
            write_json(folder / "SOURCE_GROUNDING.json", grounding.model_dump(mode="json"))
            write_json(folder / "TEACHING_UNITS.json", plan.certificate.model_dump(mode="json"))
            write_json(folder / "VERIFIED_SOURCE_HEADINGS.json", plan.headings)
            print(f"{meta.sop_id}: {len(plan.pages)} planned slides", flush=True)
            status, issues, _ = inspect_rendered_deck(content, work / "new", settings.pptx_render_executable)
            write_json(folder / "LIBREOFFICE.json", {"status": status, "issues": [issue.model_dump(mode="json") for issue in issues]})
            preview = work / "new" / "training.pdf"
            if not preview.is_file():
                raise ValueError(f"{meta.sop_id}: no LibreOffice preview was produced.")
            audit = audit_redesign(content, plan, package, grounding, criteria, artwork, preview)
            crosswalk = audit.pop("crosswalk")
            if status != "passed":
                audit["status"] = "NOT ACHIEVED"
                audit["findings"].append({"code": "LIBREOFFICE", "message": "Rendered text or slide checks failed."})
            audit["render_status"] = status
            audit["original_source_artwork"] = plan.artwork_index
            write_json(folder / "ACCEPTANCE.json", audit)
            write_json(folder / "SOURCE_TO_TRAINING_CROSSWALK.json", crosswalk)
            write_json(folder / "FORM_CRITERIA.json", [{"form": c.annexure_id, "page": c.page, "table": c.table_id,
                                                      "row": c.row, "activity": c.activity, "criterion": c.criterion}
                                                     for c in criteria])
            assets = folder / "ORIGINAL_SOURCE_ARTWORK"
            assets.mkdir()
            for identifier, blob in artwork.items():
                suffix = ".png" if blob.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg" if blob.startswith(b"\xff\xd8") else ".bin"
                (assets / f"{identifier}{suffix}").write_bytes(blob)
            copyfile(preview, folder / "REDESIGN_RENDERED.pdf")
            old_bytes = Path(previous).read_bytes()
            prior = json.loads(Path(witness).read_text(encoding="utf-8"))
            old = Presentation(BytesIO(old_bytes))
            bindings = {word for slide in old.slides if slide.has_notes_slide
                        for word in slide.notes_slide.notes_text_frame.text.split()
                        if re.fullmatch(r"[a-f0-9]{64}", word)}
            if (old.core_properties.subject != REVIEW or meta.source_sha256 not in bindings
                    or any(row.get("sop_id") != meta.sop_id for row in prior)
                    or {row["requirement_id"] for row in prior} != {
                        requirement.req_id for module in package.modules for requirement in module.requirements
                        if requirement.eligibility.include_in_ppt
                    }
                    or any(not 1 <= spot["slide"] <= len(old.slides) for row in prior
                           for spot in row["visible_placements"])):
                raise ValueError("Prior deck and comparison crosswalk must refer to the same full SOP revision.")
            status, issues, _ = inspect_rendered_deck(old_bytes, work / "old", settings.pptx_render_executable)
            if status != "passed":
                raise ValueError(f"Prior full-deck comparison failed render validation: {issues}")
            old_pdf = work / "old" / "training.pdf"
            copyfile(old_pdf, folder / "PREVIOUS_RENDERED.pdf")
            old_count, new_count = _compare(old_pdf, preview, dict(audit, crosswalk=crosswalk), prior, old, folder)
            name = f"{meta.sop_id}_VISUAL_TRAINING.pptx"
            (folder / name).write_bytes(content)
            collected.append({"sop_id": meta.sop_id, "file": name, "previous_slide_count": old_count,
                              "redesign_slide_count": new_count, "pptx_sha256": sha256(content).hexdigest(),
                              "previous_pptx_sha256": sha256(old_bytes).hexdigest(),
                              "status": audit["status"], "findings": len(audit["findings"])})
            print(collected[-1], flush=True)
    write_json(location / "SUMMARY.json", collected)
    return collected


def publish(location):
    """Copy the exact visually checked bytes only after both redesigns clear the gate."""
    location = location.resolve()
    if location.parent != EVIDENCE.resolve():
        raise ValueError("Publication requires a staged redesign evidence run.")
    summary = json.loads((location / "SUMMARY.json").read_text(encoding="utf-8"))
    visual = json.loads((location / "VISUAL_REVIEW.json").read_text(encoding="utf-8"))
    if len(summary) != 2 or len({entry["sop_id"] for entry in summary}) != 2:
        raise ValueError("Both redesigned presentations must be accepted together.")
    target = {}
    for entry in summary:
        if (not re.fullmatch(r"[A-Za-z0-9_-]+", entry["sop_id"])
                or entry["file"] != f"{entry['sop_id']}_VISUAL_TRAINING.pptx"):
            raise ValueError("Invalid artifact name in publication evidence.")
        folder = location / entry["sop_id"]
        candidate = folder / entry["file"]
        result = json.loads((folder / "ACCEPTANCE.json").read_text(encoding="utf-8"))
        witness = visual[entry["sop_id"]]
        data = candidate.read_bytes()
        preview_digest = sha256((folder / "REDESIGN_RENDERED.pdf").read_bytes()).hexdigest()
        if (result["findings"] or result["render_status"] != "passed" or result["review_status"] != REVIEW
                or witness["open_gate_failures"] or witness["pptx_sha256"] != sha256(data).hexdigest()
                or witness["pptx_sha256"] != result["pptx_sha256"]
                or witness["rendered_pdf_sha256"] != preview_digest
                or sorted(witness["visual_slides_checked"]) != list(range(1, result["slide_count"] + 1))
                or set(witness["checks_passed"]) != set(range(1, 11))):
            raise ValueError(f"Training-quality gate withheld {entry['sop_id']}.")
        target[entry["file"]] = data
    if DESTINATION.exists():
        raise FileExistsError("The redesign directory already exists. Existing decks are preserved.")
    with TemporaryDirectory(dir=DESTINATION.parent, prefix=".redesign_publication_") as temporary:
        prepared = Path(temporary) / "checked"
        prepared.mkdir()
        for name, content in target.items():
            (prepared / name).write_bytes(content)
        prepared.rename(DESTINATION)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--input", nargs=4, action="append", metavar=("SOURCE_PDF", "CATEGORY", "PREVIOUS_PPTX", "PREVIOUS_CROSSWALK"))
    cli.add_argument("--publish", type=Path)
    cli.add_argument("--run-id", default=uuid4().hex)
    args = cli.parse_args()
    if args.input and not args.publish:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.run_id):
            cli.error("The run ID must be one directory name.")
        EVIDENCE.mkdir(exist_ok=True)
        print(stage(args.input, EVIDENCE / args.run_id), flush=True)
    elif args.publish and not args.input:
        publish(args.publish)
    else:
        cli.error("Supply inputs for staging or an independently reviewed evidence run for publication.")
