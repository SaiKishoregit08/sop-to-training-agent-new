"""Stage prototype evidence before regenerating full visual SOP lessons."""

from argparse import ArgumentParser
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import json
import re

from pptx import Presentation
import pymupdf

from samples.redesign_visual_training import _contact_sheets, write_json
from src.api.main import ingest_sop_pdf
from src.core.config import Settings
from src.first_stage.pdf_inventory import extract_pdf_inventory
from src.first_stage.training_heading_evidence import training_headings
from src.ingestion.parser import collect_annexure_criteria
from src.ingestion.source_visuals import bind_source_visuals
from src.ppt_builder.training_redesign import plan_redesign
from src.ppt_builder.visual_lessons import (
    PATTERNS, REVIEW, choices, compose_visual_lessons, lesson_objective, preserve_shared_object, render_lessons,
)
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import validate_source_grounding
from src.validation.visual_lessons import audit_lessons, preflight

ROOT = Path(__file__).resolve().parents[1]
AUDIT_ROOT = ROOT / "output" / "visual_lesson_evidence"
PUBLISHED = ROOT / "output" / "visual_training_visual_lessons"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def _version():
    return {name: digest(ROOT / name) for name in (
        "src/ppt_builder/visual_lessons.py", "src/validation/visual_lessons.py", "samples/visual_lesson_run.py",
    )}


def _load(source, category, previous, prior_crosswalk, work, settings):
    recorded = []
    parsed = ingest_sop_pdf(source, settings, asset_directory=work / "assets", source_visuals=recorded,
                            separate_reviewed_figure_text=True)
    package = extract_pdf_inventory(parsed, settings, verified_category=category)
    meta = package.document_metadata
    if not re.fullmatch(r"[A-Za-z0-9_-]+", meta.sop_id) or digest(source) != meta.source_sha256:
        raise ValueError("The source binding or artifact name is unsafe.")
    grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                          verify_claims=True, verify_sequence=True)
    inventory = bind_source_visuals(package, meta.source_sha256, recorded)
    criteria = collect_annexure_criteria(parsed, package.annexures)
    base = plan_redesign(package, grounding, settings, inventory, criteria, training_headings(parsed, package))
    artworks = {asset.asset_id: Path(asset.file_ref).read_bytes() for asset in inventory.assets
                if asset.asset_id in base.artwork_index}
    req = {r.req_id: r for m in package.modules for r in m.requirements}
    criteria = {f"{c.annexure_id}:{c.page}:{c.table_id}:{c.row}": c for c in criteria}
    crosswalk = json.loads(prior_crosswalk.read_text("utf-8"))
    prior_meta = json.loads((prior_crosswalk.parent / "ACCEPTANCE.json").read_text("utf-8"))
    preview = prior_crosswalk.parent / "REDESIGN_RENDERED.pdf"
    visual_witness = json.loads((prior_crosswalk.parent.parent / "VISUAL_REVIEW.json").read_text("utf-8"))[meta.sop_id]
    if (prior_meta["source_sha256"] != meta.source_sha256 or digest(previous) != prior_meta["pptx_sha256"]
            or digest(preview) != visual_witness["rendered_pdf_sha256"] or
            digest(previous) != visual_witness["pptx_sha256"] or
            {row["requirement_id"] for row in crosswalk} != {r.req_id for r in req.values() if r.eligibility.include_in_ppt}):
        raise ValueError("The current SOP and prior review artifacts refer to different evidence.")
    return (package, base, req, criteria, artworks), grounding, preview, previous, crosswalk


def _certificate(cases):
    return {context[0].document_metadata.sop_id: {
        "document": context[0].document_metadata.source_sha256, "prior": digest(previous)
    } for context, _, _, previous, _ in cases}


def _prototype_candidates(cases):
    selected = []
    for label, patterns in PATTERNS:
        eligible = []
        for context, _, _, _, _ in cases:
            _, base, requirements, _, _ = context
            for original in base.pages:
                page = preserve_shared_object(original, requirements)
                if page.asset_id or page.context:
                    continue
                for start in range(len(page.rows)):
                    for end in range(start + 1, len(page.rows) + 1):
                        rows = page.rows[start:end]
                        case = replace(page, rows=rows)
                        if label in {"failure_response", "technical_limit"} and len(rows) == 1 and rows[0].source_ids:
                            title = requirements[rows[0].source_ids[0]].group_label
                            case = replace(case, title=title)
                        if label == "rule_exception" and len(rows) == 2:
                            case = replace(case, title=rows[-1].cells[0])
                        case = replace(case, objective=lesson_objective(case, requirements))
                        for candidate in choices(case, requirements, base.headings):
                            if candidate.pattern in patterns and (label != "inspection" or len(rows) >= 2):
                                eligible.append((len(rows) + 10 * (candidate.pattern == "action_flow"), len(candidate.alternatives),
                                                 sum(len(cell.split()) for row in rows for cell in row.cells),
                                                 context, candidate))
        if not eligible:
            raise ValueError(f"No eligible independently certified {label} prototype from the supplied sources.")
        _, _, _, context, candidate = max(eligible, key=lambda item: item[:3])
        selected.append((context, candidate))
    return selected


def _render(folder, entries, cases, settings, *, complete):
    groundings = {context[0].document_metadata.sop_id: grounding for context, grounding, _, _, _ in cases}
    preflight(entries, groundings)
    pptx = render_lessons(entries)
    status, issues, _ = inspect_rendered_deck(pptx, folder / "office", settings.pptx_render_executable)
    pdf = folder / "office" / "training.pdf"
    if not pdf.is_file():
        raise ValueError(f"LibreOffice could not render the visual lesson. {issues}")
    copyfile(pdf, folder / "RENDERED.pdf")
    audit = audit_lessons(pptx, entries, groundings, pdf, complete=complete)
    if status != "passed":
        audit["status"] = "FAILED"
        audit["findings"].extend(i.model_dump(mode="json") for i in issues)
    (folder / "CANDIDATE.pptx").write_bytes(pptx)
    write_json(folder / "AUDIT.json", audit)
    with pymupdf.open(pdf) as current:
        _contact_sheets(current, folder, "VISUAL")
    return audit


def _comparisons(folder, audit, cases):
    by_id = {context[0].document_metadata.sop_id: (preview, crosswalk, old)
             for context, _, preview, old, crosswalk in cases}
    currents = {}
    mapping = {}
    for sop, (preview, crosswalk, old) in by_id.items():
        currents[sop] = pymupdf.open(preview)
        old_deck = Presentation(old)
        sources = {row["requirement_id"]: row["slide"] for row in crosswalk}
        artwork = {sha256(shape.image.blob).hexdigest(): i
                   for i, slide in enumerate(old_deck.slides, 1) for shape in slide.shapes
                   if shape.shape_type.name == "PICTURE"}
        mapping[sop] = (sources, artwork)
    pairs = []
    try:
        with pymupdf.open(folder / "RENDERED.pdf") as after, pymupdf.open() as compared:
            for info in audit["slides"]:
                n, sop = info["slide"], info["sop_id"]
                matches, art = mapping[sop]
                scores = Counter(matches[row["requirement_id"]] for row in audit["crosswalk"]
                                 if row["slide"] == n and row["sop_id"] == sop)
                earlier = [key for key, _ in scores.most_common()]
                if not earlier and info["reference_artwork_sha256"] in art:
                    earlier = [art[info["reference_artwork_sha256"]]]
                if not earlier and info["kind"] == "form_checks":
                    token = info["title"].split("·")[-1].strip()
                    earlier = [i for i, page in enumerate(currents[sop], 1)
                               if "Apply checklist criteria" in page.get_text() and token in page.get_text()]
                page = compared.new_page(width=1330, height=476)
                page.insert_text((25, 26), f"{sop} / {info['pattern'].replace('_', ' ')} / {REVIEW}", fontsize=16)
                page.insert_text((25, 51), f"Previous slide {earlier[0]}" if earlier else "Previous source reference", fontsize=13)
                page.insert_text((670, 51), f"New slide {n}", fontsize=13)
                if earlier:
                    page.show_pdf_page(pymupdf.Rect(25, 63, 650, 415), currents[sop], earlier[0] - 1)
                page.show_pdf_page(pymupdf.Rect(670, 63, 1295, 415), after, n - 1)
                page.insert_text((25, 439), "Other previous placements: " + (", ".join(map(str, earlier[1:])) or "none"), fontsize=11)
                pairs.append({"sop_id": sop, "new_slide": n, "previous_slides": earlier, "pattern": info["pattern"]})
            if pairs:
                compared.save(folder / "BEFORE_AFTER.pdf", deflate=True)
        write_json(folder / "COMPARISON_INDEX.json", pairs)
    finally:
        for old in currents.values():
            old.close()


def _prototype_gate(location, cases):
    prototype = location / "prototype"
    witness = json.loads((prototype / "VISUAL_GATE.json").read_text("utf-8"))
    sealed = json.loads((prototype / "SEAL.json").read_text("utf-8"))
    labels = {label for label, _ in PATTERNS}
    if (sealed["sources"] != _certificate(cases) or sealed["implementation"] != _version()
            or witness["renderer_sha256"] != digest(prototype / "RENDERED.pdf")
            or witness["comparison_sha256"] != digest(prototype / "BEFORE_AFTER.pdf")
            or witness["pptx_sha256"] != digest(prototype / "CANDIDATE.pptx")
            or set(witness["passed_examples"]) != labels or witness["open_failures"]
            or json.loads((prototype / "AUDIT.json").read_text("utf-8"))["findings"]):
        raise ValueError("The five prototype designs have not passed the visual gate for this build.")


def stage(mode, inputs, location):
    settings = Settings(_env_file=None, ingestion_provider="pdf_reader", allow_unapproved_draft_review=False)
    with TemporaryDirectory(prefix="visual_lesson_run_") as tmp:
        cases = [_load(Path(source), category, Path(previous), Path(crosswalk), Path(tmp) / str(i), settings)
                 for i, (source, category, previous, crosswalk) in enumerate(inputs)]
        if mode == "prototype":
            folder = location / "prototype"
            folder.mkdir(parents=True, exist_ok=False)
            entries = _prototype_candidates(cases)
            audit = _render(folder, entries, cases, settings, complete=False)
            _comparisons(folder, audit, cases)
            write_json(folder / "SEAL.json", {"sources": _certificate(cases), "implementation": _version()})
            print(audit["patterns"], audit["findings"], flush=True)
        else:
            _prototype_gate(location, cases)
            for case in cases:
                context, grounding, _, _, _ = case
                package, base, req, criteria, assets = context
                folder = location / "full" / package.document_metadata.sop_id
                folder.mkdir(parents=True, exist_ok=False)
                designs = compose_visual_lessons(base, req)
                entries = [(context, design) for design in designs]
                audit = _render(folder, entries, [case], settings, complete=True)
                _comparisons(folder, audit, [case])
                write_json(folder / "SOURCE_GROUNDING.json", grounding.model_dump(mode="json"))
                write_json(folder / "FORM_CRITERIA.json", {key: item.__dict__ for key, item in criteria.items()})
                asset_root = folder / "SOURCE_ARTWORK"
                asset_root.mkdir()
                for asset_id, image in assets.items():
                    ext = ".png" if image.startswith(b"\x89PNG") else ".jpg" if image.startswith(b"\xff\xd8") else ".bin"
                    (asset_root / f"{asset_id}{ext}").write_bytes(image)
                write_json(folder / "ARTWORK_INDEX.json", base.artwork_index)
                print(package.document_metadata.sop_id, len(entries), audit["patterns"], audit["findings"], flush=True)


def publish(location):
    full = location / "full"
    review = json.loads((full / "VISUAL_REVIEW.json").read_text("utf-8"))
    targets = {}
    for folder in sorted(path for path in full.iterdir() if path.is_dir()):
        payload = json.loads((folder / "AUDIT.json").read_text("utf-8"))
        seal = review[folder.name]
        pptx = folder / "CANDIDATE.pptx"
        if (payload["status"] != REVIEW or payload["findings"] or seal["open_failures"]
                or seal["pptx_sha256"] != digest(pptx) or seal["rendered_sha256"] != digest(folder / "RENDERED.pdf")
                or seal["visual_pages_reviewed"] != len(payload["slides"])):
            raise ValueError(f"Visual transformation review withheld {folder.name}.")
        targets[f"{folder.name}_VISUAL_TRAINING.pptx"] = pptx
    if len(targets) != 2 or PUBLISHED.exists():
        raise ValueError("Publication requires both reviewed decks and a new output folder.")
    with TemporaryDirectory(prefix=".visual_lesson_publication_", dir=PUBLISHED.parent) as temporary:
        new = Path(temporary) / "reviewed"
        new.mkdir()
        for name, path in targets.items():
            copyfile(path, new / name)
        new.rename(PUBLISHED)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prototype", "full", "publish"))
    parser.add_argument("--run", required=True)
    parser.add_argument("--input", action="append", nargs=4, metavar=("PDF", "CATEGORY", "PREVIOUS_DECK", "PREVIOUS_CROSSWALK"))
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", args.run):
        parser.error("Choose a safe run name.")
    location = AUDIT_ROOT / args.run
    if args.mode == "publish":
        publish(location)
    elif args.input:
        stage(args.mode, args.input, location)
    else:
        parser.error("Supply the source and previous deck evidence for each input.")
