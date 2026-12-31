"""Build review-only grouped lessons after the rendered prototype gate."""

from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import json
import re

import pymupdf
from pptx import Presentation

from samples.redesign_visual_training import _contact_sheets, write_json
from samples.visual_lesson_run import _load, digest
from src.core.config import Settings
from src.ppt_builder.grouped_lessons import compose_grouped_lessons, render_grouped_lessons
from src.ppt_builder.training_redesign import REVIEW
from src.validation.grouped_lessons import audit_grouped_lessons
from src.validation.pptx_render import inspect_rendered_deck


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "output" / "grouped_lesson_evidence"
FINAL = ROOT / "output" / "visual_training_grouped_lessons"
GATE = ("grouped_action_flows", "operation_and_failure", "inspection_lesson", "limit_and_precaution", "qualified_rule")


def _source_files(source, category, earlier, earlier_crosswalk, latest, latest_crosswalk, work, settings):
    context, grounding, early_pdf, earlier, early_walk = _load(source, category, earlier, earlier_crosswalk, work, settings)
    latest = Path(latest)
    walk_file = Path(latest_crosswalk)
    new_pdf = walk_file.parent / "RENDERED.pdf"
    current = json.loads((walk_file.parent.parent / "VISUAL_REVIEW.json").read_text(encoding="utf-8"))
    audited = json.loads((walk_file.parent / "AUDIT.json").read_text(encoding="utf-8"))
    meta = context[0].document_metadata
    checked = current[meta.sop_id]
    later_walk = json.loads(walk_file.read_text(encoding="utf-8"))
    if (checked["pptx_sha256"] != digest(latest) or checked["rendered_sha256"] != digest(new_pdf)
            or checked["previous_pptx_sha256"] != digest(earlier)
            or audited["findings"] or later_walk != audited["crosswalk"]
            or {k["requirement_id"] for k in later_walk} != {k["requirement_id"] for k in early_walk}):
        raise ValueError("Baseline decks, previews and previous coverage do not match their reviewed evidence.")
    prior = ((Path(earlier), Path(early_pdf), early_walk), (latest, new_pdf, later_walk))
    return context, grounding, prior


def _seal(cases):
    files = ("src/ppt_builder/grouped_lessons.py", "src/validation/grouped_lessons.py", "samples/grouped_lesson_run.py")
    return {"implementation": {p: digest(ROOT / p) for p in files},
            "sources": {c[0].document_metadata.sop_id: {"source": c[0].document_metadata.source_sha256,
                     "baseline_decks": [digest(ppt) for ppt, _, _ in prior],
                     "baseline_previews": [digest(pdf) for _, pdf, _ in prior]} for c, _, prior in cases}}


def _prototypes(plans):
    candidates = {key: [] for key in GATE}
    for context, lessons in plans:
        for lesson in lessons:
            patterns = [block.treatment for block in lesson.blocks]
            count = sum(len(bl.page.rows) for bl in lesson.blocks)
            matches = (
                patterns.count("action_flow") >= 2,
                "response_branch" in patterns and lesson.page.kind == "procedure" and
                patterns[0] in {"action_flow", "stage"},
                patterns.count("check") >= 3,
                "scoped_limit" in patterns and len(patterns) > 1,
                "qualified_rule" in patterns,
            )
            for match, key in zip(matches, GATE, strict=True):
                if match:
                    certified = sum(len(panel.links) for panel in lesson.visuals)
                    candidates[key].append((count, certified, context, lesson))
    if any(not pool for pool in candidates.values()):
        raise ValueError("The source evidence did not produce all five grouped prototype treatments.")
    return [max(pool, key=lambda entry: entry[:2])[2:] for pool in candidates.values()]


def _render(folder, entries, cases, settings, *, complete):
    folder.mkdir(parents=True, exist_ok=False)
    content = render_grouped_lessons(entries)
    (folder / "CANDIDATE.pptx").write_bytes(content)
    status, issues, _ = inspect_rendered_deck(content, folder / "office", settings.pptx_render_executable)
    pdf = folder / "RENDERED.pdf"
    copyfile(folder / "office" / "training.pdf", pdf)
    groundings = {c[0].document_metadata.sop_id: ground for c, ground, _ in cases}
    audit = audit_grouped_lessons(content, entries, groundings, pdf, complete=complete)
    if status != "passed":
        audit["status"] = "FAILED"
        audit["findings"].extend(i.model_dump(mode="json") for i in issues)
    write_json(folder / "AUDIT.json", audit)
    with pymupdf.open(pdf) as preview:
        _contact_sheets(preview, folder, "VISUAL")
    print(folder.name, len(entries), audit["patterns"], audit["findings"], flush=True)
    return audit


def _comparisons(folder, audit, cases):
    prior = {}
    for context, _, sources in cases:
        views = []
        for ppt, pdf, walk in sources:
            images = {sha256(s.image.blob).hexdigest(): n
                      for n, slide in enumerate(Presentation(ppt).slides, 1)
                      for s in slide.shapes if s.shape_type.name == "PICTURE"}
            views.append((pymupdf.open(pdf), {r["requirement_id"]: r["slide"] for r in walk}, images))
        prior[context[0].document_metadata.sop_id] = views
    index = []
    try:
        with pymupdf.open(folder / "RENDERED.pdf") as after, pymupdf.open() as before_after:
            for info in audit["slides"]:
                n, sop = info["slide"], info["sop_id"]
                options = []
                for pdf, mapping, artwork in prior[sop]:
                    scores = Counter(mapping[r["requirement_id"]] for r in audit["crosswalk"]
                                     if r["slide"] == n and r["sop_id"] == sop)
                    ranked = [i for i, _ in scores.most_common()]
                    image = artwork.get(info["reference_artwork_sha256"])
                    if not ranked and image:
                        ranked = [image]
                    if not ranked and info["kind"] == "form_checks":
                        term = info["title"].split("·")[-1].strip()
                        ranked = [i for i, p in enumerate(pdf, 1) if "Apply checklist criteria" in p.get_text() and term in p.get_text()]
                    options.append((pdf, ranked))
                reps = max((len(ranked) for _, ranked in options), default=1)
                for k in range(max(1, reps)):
                    page = before_after.new_page(width=1560, height=363)
                    page.insert_text((20, 23), f"{sop}  /  Grouped lesson {n}  /  Source match {k+1} of {max(1,reps)}", fontsize=15)
                    for col, (pdf, ranked) in enumerate(options):
                        index_n = ranked[k] if k < len(ranked) else None
                        x = 20 + col*515
                        label = "22-slide revision" if col == 0 else "Most recent revision"
                        page.insert_text((x, 49), f"{label} - slide {index_n}" if index_n else f"{label} - all matched slides shown", fontsize=13)
                        if index_n:
                            page.show_pdf_page(pymupdf.Rect(x, 57, x+500, 338), pdf, index_n-1)
                    page.insert_text((1050, 49), f"Grouped lesson - slide {n}", fontsize=13)
                    page.show_pdf_page(pymupdf.Rect(1050, 57, 1550, 338), after, n-1)
                index.append({"sop_id": sop, "new_slide": n, "earlier_slides": options[0][1], "latest_slides": options[1][1]})
            before_after.save(folder / "BEFORE_AFTER.pdf", deflate=True)
    finally:
        for sources in prior.values():
            for pdf, _, _ in sources:
                pdf.close()
    write_json(folder / "COMPARISON_INDEX.json", index)


def _prototype_bind(folder):
    return {name: digest(folder/name) for name in ("CANDIDATE.pptx", "RENDERED.pdf", "AUDIT.json", "BEFORE_AFTER.pdf")}


def _against_baselines(folder, baseline):
    density = []
    with pymupdf.open(folder / "RENDERED.pdf") as published:
        for label, pdf in (*baseline, ("grouped", published)):
            for n, page in enumerate(pdf, 1):
                blocks = [line for b in page.get_text("dict")["blocks"] for line in b.get("lines", ())
                          if 112 <= line["bbox"][1] <= 484]
                bottom = max((line["bbox"][3] for line in blocks), default=112)
                density.append({"version": label, "slide": n, "last_body_text_y": round(bottom,1),
                                "body_vertical_use": round((bottom-112)/372, 3),
                                "body_words": sum(len(" ".join(x["text"] for x in line["spans"]).split()) for line in blocks)})
    write_json(folder / "RENDERED_DENSITY.json", density)


def run(mode, location, inputs):
    settings = Settings(_env_file=None, ingestion_provider="pdf_reader", allow_unapproved_draft_review=False)
    with TemporaryDirectory(prefix="grouped_lesson_") as temp:
        cases = [_source_files(Path(src), category, Path(old), Path(old_walk), Path(new), Path(new_walk),
                               Path(temp)/str(i), settings)
                 for i, (src, category, old, old_walk, new, new_walk) in enumerate(inputs)]
        plans = [(c, compose_grouped_lessons(c[1], c[2])) for c, _, _ in cases]
        if mode == "prototype":
            folder = location / "prototype"
            audit = _render(folder, _prototypes(plans), cases, settings, complete=False)
            if audit["findings"]:
                raise ValueError("The grouped prototype failed independent readback.")
            _comparisons(folder, audit, cases)
            write_json(folder/"SEAL.json", _seal(cases))
            return
        folder = location/"prototype"
        gate = json.loads((folder/"VISUAL_GATE.json").read_text(encoding="utf-8"))
        if (gate["pass"] != list(GATE) or gate["open_failures"] or gate["artifacts"] != _prototype_bind(folder)
                or _seal(cases) != json.loads((folder/"SEAL.json").read_text(encoding="utf-8"))):
            raise ValueError("The five prototypes have not passed the rendered visual gate for this build.")
        for (context, lessons), case in zip(plans, cases, strict=True):
            folder = location/"full"/context[0].document_metadata.sop_id
            audit = _render(folder, [(context, lesson) for lesson in lessons], [case], settings, complete=True)
            if audit["findings"]:
                raise ValueError("The grouped presentation failed independent readback.")
            _comparisons(folder, audit, [case])
            views = [pymupdf.open(pdf) for _,pdf,_ in case[2]]
            try:
                _against_baselines(folder, list(zip(("earlier", "latest"), views, strict=True)))
            finally:
                for view in views:
                    view.close()
            write_json(folder/"REQUIREMENT_TO_LESSON.json", audit["crosswalk"])
            write_json(folder/"SOURCE_GROUNDING.json", case[1].model_dump(mode="json"))
            write_json(folder/"ARTWORK_INDEX.json", context[1].artwork_index)
            artwork = folder/"SOURCE_ARTWORK"
            artwork.mkdir()
            for key, data in context[4].items():
                suffix = ".png" if data.startswith(b"\x89PNG") else ".jpg" if data.startswith(b"\xff\xd8") else ".bin"
                (artwork/f"{key}{suffix}").write_bytes(data)


def publish(location):
    full = location/"full"
    reviewed = json.loads((full/"VISUAL_REVIEW.json").read_text(encoding="utf-8"))
    folders = sorted(p for p in full.iterdir() if p.is_dir())
    if FINAL.exists() or not folders or set(reviewed) != {p.name for p in folders}:
        raise ValueError("The complete reviewed run requires an unused output folder.")
    with TemporaryDirectory(prefix=".grouped_review_", dir=FINAL.parent) as temp:
        output = Path(temp)/"review"
        output.mkdir()
        for folder in folders:
            review = reviewed[folder.name]
            audit = json.loads((folder/"AUDIT.json").read_text(encoding="utf-8"))
            if (review["open_failures"] or review["artifacts"] != _prototype_bind(folder)
                    or review["slides_reviewed"] != len(audit["slides"]) or audit["status"] != REVIEW):
                raise ValueError(f"{folder.name} has not passed the complete rendered review.")
            copyfile(folder/"CANDIDATE.pptx", output/f"{folder.name}_VISUAL_TRAINING.pptx")
        output.rename(FINAL)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prototype", "full", "publish"))
    parser.add_argument("--run", required=True)
    parser.add_argument("--input", action="append", nargs=6,
                        metavar=("PDF", "CATEGORY", "EARLIER_PPTX", "EARLIER_CROSSWALK", "LATEST_PPTX", "LATEST_CROSSWALK"))
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", args.run):
        parser.error("Use a safe run name.")
    where = EVIDENCE/args.run
    if args.mode == "publish":
        publish(where)
    elif args.input:
        run(args.mode, where, args.input)
    else:
        parser.error("Provide source SOPs and both versions of prior review evidence.")
