"""One-time, offline full-SOP review export from the two pinned originals."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import pymupdf
from pptx import Presentation

from samples.phase10f_full_sop import _claim_map
from samples.phase10g0_poc import CONTROL, OUTPUT, file_sha, save_json
from samples.phase10g02_pilot import inputs_for_pilot
from samples.phase10g03_corrections import _snapshot
from src.api.main import ingest_sop_pdf
from src.api.visual_training_artifacts import DECK, VALIDATION, _previews, make_visual_review
from src.core.config import Settings
from src.first_stage import pdf_inventory
from src.first_stage.classifier import load_category_template
from src.ingestion.parser import collect_annexure_criteria
from src.ingestion.source_visuals import bind_source_visuals
from src.ppt_builder.evidence_candidates import EvidenceCatalog, EvidenceSelection, build_catalog
from src.ppt_builder.evidence_visual_rendering import EvidenceComposition, render_evidence_deck, validate_evidence_deck
from src.ppt_builder.semantic_decomposition import certify_inputs
from src.ppt_builder.teaching_units import TeachingUnitPlan
from src.ppt_builder.visual_design_corrections import correction_for, render_corrections, validate_corrections
from src.ppt_builder.visual_design_director import DirectorCatalog, VisualRanking, build_director_catalog, ranking_issues
from src.ppt_builder.visual_director_rendering import DirectedSlide, render_directed_deck, validate_directed_deck
from src.prompt_engine.eligibility import evaluate_eligibility
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import validate_source_grounding
from src.validation.visual_readability import measure_slide


ROOT = OUTPUT.parent.parent
DELIVERY = ROOT / "output"
TARGET = "final_sop_training"
SOURCES = (
    ("SOP-ENG-047", "T05-07", "SOP_ENG_047(T05-07).pdf"),
    ("SOP-WH-082", "T05-08", "SOP_WH_082(T05-08).pdf"),
)
# Published engineering comparisons or targeted corrections. The baseline owns all other pages.
LAYOUTS = {
    "eng-trial-new": ("correction", "T15", "Concurrent trial monitoring in the same editable block, with no sequence arrow."),
    "wh-lift": ("correction", "T04", "Both complete, differently scoped 20 kg bounds receive dedicated callouts."),
    "wh-exception": ("correction", "T07", "Full-width restricted dispatch and a distinct paragraph inside its complete qualification."),
    "wh-receipt-unseen": ("correction", "T08", "Four source-specific action cues keep the entire receipt and timing visible."),
    "wh-excursion-unseen": ("10G0.3", None, "The independently certified trigger connects to both responses while arrival review stays separate."),
    "wh-damage": ("10G0.2", None, "Five separated obligations and a certified complete-response connector preserve the trigger and log timing."),
}
G02 = OUTPUT / "phase10g02_pilot" / "runs" / "0632962e51324d42a89064aeaf3f7d56"
G03 = OUTPUT / "phase10g03_pilot" / "runs" / "886d8df5b1b041378165c14567d5a061"
CORRECTION = OUTPUT / "phase10g03_corrections" / "runs" / "dc546f7700d6416f8b77d5f966f12e2d"


class ReplacementHold(ValueError):
    def __init__(self, page, reason):
        self.page = page
        super().__init__(reason)


def _json(path):
    return json.loads(path.read_bytes())


def _verified_json(run, name, *, manifest="CURRENT_RUN.json", values="artifacts"):
    digest = _json(run / manifest)[values][name]
    raw = (run / name).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"Published source or design evidence failed its pinned SHA-256: {name}.")
    return json.loads(raw)


def _protected():
    files = _snapshot()
    for path in (OUTPUT / "phase10g03_corrections").rglob("*"):
        if path.is_file() and not path.name.startswith(("~$", ".")):
            files[path.relative_to(ROOT).as_posix()] = file_sha(path)
    for rel in ("src/api/main.py", "src/ppt_builder/full_visual_training.py", "src/validation/source_grounding_gate.py",
                "src/validation/visual_spec.py", "src/validation/visual_pptx.py"):
        files[rel] = file_sha(ROOT / rel)
    return files


def _fresh_baseline(sop, category, pdf, workdir, settings):
    pinned = OUTPUT / "phase10f_pilot" / sop / "runs" / CONTROL[sop]
    old = _verified_json(pinned, "SOURCE_INVENTORY.json", values="artifact_sha256")
    sha = old["document_metadata"]["source_sha256"]
    if not pdf.is_file() or file_sha(pdf) != sha:
        raise ValueError(f"{sop} original missing or different from the verified source revision: {pdf}")
    started = perf_counter()
    captured = []
    parsed = ingest_sop_pdf(pdf, settings, asset_directory=workdir / "assets",
                            source_visuals=captured, separate_reviewed_figure_text=True)
    classification = load_category_template(category).classification
    with patch.object(pdf_inventory, "classify_sop", return_value=classification):
        package = pdf_inventory.extract_pdf_inventory(parsed, settings)
    evaluate_eligibility(package, settings)
    meta = package.document_metadata
    current = package.model_dump(mode="json")
    if (current["review_status"]["approval_status"] != "APPROVED" or meta.sop_id != sop
            or meta.source_sha256 != sha or meta.total_pages != old["document_metadata"]["total_pages"]
            or _claim_map(old) != _claim_map(current) or old["annexures"] != current["annexures"]):
        raise ValueError(f"{sop} fresh full-document inventory differs from verified source evidence.")
    duration = perf_counter() - started
    grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                         verify_claims=True, verify_sequence=True)
    if (not grounding.passed or grounding.status != "PASS" or not grounding.strict_mode
            or any(c.status != "verified" for c in grounding.claim_evidence)
            or {c.requirement_id for c in grounding.claim_evidence} != set(_claim_map(current))):
        raise ValueError(f"{sop} held by mandatory strict source grounding: {grounding.model_dump_json()}")
    art = bind_source_visuals(package, sha, captured)
    files = make_visual_review(parsed, package, grounding, art,
                               collect_annexure_criteria(parsed, package.annexures), pdf, workdir, settings,
                               ai_requested=False, stage_times={"ingestion_and_inventory": round(duration, 3)})
    report = json.loads(files[VALIDATION])
    if (DECK not in files or not report["automated_checks_passed"] or report["render_status"] != "passed"
            or report["verified_requirements"] != len(_claim_map(current))):
        raise ValueError(f"{sop} baseline did not pass saved and LibreOffice validation: {report['issues']}")
    for name in (VALIDATION, "SOURCE_COVERAGE_REPORT.json", "FORM_VALIDATION.json",
                 "SOURCE_TO_FINAL_SLIDE_CROSSWALK.json", "SAVED_PPTX_OBJECT_VALIDATION.json"):
        (workdir / name).write_bytes(files[name])
    return files, report, grounding


def _design(case, phase, topic, plan, grounding):
    reqs = tuple(s.requirement_id for s in case.statements)
    fresh = certify_inputs(plan, grounding, case_id=case.case_id, title=case.title, requirement_ids=reqs)
    if fresh != case:
        raise ValueError(f"{case.case_id} current original did not reproduce the earlier source certificates.")
    if phase == "correction":
        rows = _verified_json(CORRECTION, "LOCAL_RANKING_AND_COMPARISON.json", manifest="MANIFEST.json")
        prior = next(r for r in rows if r["topic"] == topic)
        if prior["case_id"] != case.case_id or prior["selected"] != "reviewed-" + topic:
            raise ValueError(f"{case.case_id} does not match the reviewed correction.")
        catalog = build_catalog(fresh)
        item = correction_for(topic, catalog)
        content = render_corrections((item,))
        check = validate_corrections(content, (item,))
    elif phase == "10G0.2":
        catalog = build_catalog(fresh)
        rows = _verified_json(G02, "CANDIDATE_SEMANTIC_CONTRACT.json")
        trusted = next(r for r in rows if r["inputs"]["case_id"] == case.case_id)
        if EvidenceCatalog.model_validate(trusted) != catalog:
            raise ValueError("The accepted Phase 10G0.2 candidate catalog changed.")
        accepted = _verified_json(G02, "ACCEPTED_AI_PROPOSALS.json")
        proposals = _verified_json(G02, "AI_PROPOSALS_AND_DECISIONS.json")
        recorded = next(r for r in proposals if r["case_id"] == case.case_id)
        if not any(r["case_id"] == case.case_id and r["response_id"] == recorded["response_id"] for r in accepted):
            raise ValueError("Requested evidence selection has no accepted live record.")
        selection = EvidenceSelection.model_validate(recorded["proposal"])
        item = EvidenceComposition(catalog, selection)
        content = render_evidence_deck((item,))
        check = validate_evidence_deck(content, (item,))
    else:
        catalog = build_director_catalog(fresh)
        rows = _verified_json(G03, "ELIGIBLE_CANDIDATES.json")
        trusted = next(r for r in rows if r["evidence"]["inputs"]["case_id"] == case.case_id)
        if DirectorCatalog.model_validate(trusted) != catalog:
            raise ValueError("The approved Phase 10G0.3 candidate catalog changed.")
        proposal = VisualRanking.model_validate(_verified_json(G03, "AI_RANKINGS.json")[case.case_id])
        decision = _verified_json(G03, "RANKING_DECISIONS.json")[case.case_id]
        accepted = _verified_json(G03, "ACCEPTED_CANDIDATES.json")
        if (ranking_issues(catalog, proposal) or decision["origin"] != "live_ranked"
                or proposal.ranking[0].candidate_id != decision["selected"] or decision["selected"] not in accepted):
            raise ValueError("The Phase 10G0.3 top rank was not independently accepted.")
        selected = next(c for c in catalog.candidates if c.candidate_id == decision["selected"])
        item = DirectedSlide(catalog, selected)
        content = render_directed_deck((item,))
        check = validate_directed_deck(content, (item,))
    if not check["passed"]:
        raise ValueError(f"{case.case_id} could not reproduce the verified native treatment: {check['errors']}")
    return content


def _verify_target(slide, placements, reqs, fidelity, page):
    if placements != reqs or any(sh.has_table or sh.shape_type.name == "PICTURE" for sh in slide.shapes):
        raise ValueError("The incumbent page also holds a neighboring requirement, original visual or native table.")
    if not slide.has_notes_slide or "Original annexure" in slide.notes_slide.notes_text_frame.text:
        raise ValueError("The page contains separate annexure evidence.")
    if any(any(not row["evidence_id"].startswith("requirement:") for row in item["evidence"])
           for item in fidelity["components"] if item["slide"] == page):
        raise ValueError("The incumbent page contains independently certified supporting evidence.")


def _install(slide, candidate, number):
    source = candidate.slides[0]
    tree = source.shapes._spTree
    if any("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}" in name
           for element in tree.iter() for name in element.attrib):
        raise ValueError("A candidate needs an external slide part and cannot safely replace this native page.")
    footer = next(sh for sh in source.shapes if sh.name == "Chrome: footer")
    footer.text_frame.paragraphs[0].runs[0].text = f"SOP TRAINING  /  {number:02d}"
    existing = slide.shapes._spTree
    existing.getparent().replace(existing, deepcopy(tree))
    slide.notes_slide.notes_text_frame.text = source.notes_slide.notes_text_frame.text
    return source


def _signature(slide):
    """Native geometry, shape topology and editable text, plus actual embedded asset bytes."""
    return (
        tuple(sh._element.xml for sh in slide.shapes),
        tuple(sha256(sh.image.blob).hexdigest() for sh in slide.shapes if sh.shape_type.name == "PICTURE"),
        slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else None,
        slide._element.get("show"),
    )


def _verify_final(content, baseline, replaced, workdir, settings):
    final = Presentation(BytesIO(content))
    if (final.core_properties.subject != "REVIEW REQUIRED" or len(final.slides) != len(baseline.slides)
            or (final.slide_width, final.slide_height) != (baseline.slide_width, baseline.slide_height)):
        raise ValueError("Final saved PowerPoint identity, review mark or page count changed.")
    for n, slide in enumerate(final.slides, 1):
        expected = replaced.get(n, baseline.slides[n-1])
        if _signature(slide) != _signature(expected):
            reason = f"Slide {n} no longer matches its verified editable content and notes."
            if n in replaced:
                raise ReplacementHold(n, reason)
            raise ValueError(reason)
        if not any(sh.has_text_frame and "REVIEW REQUIRED" in sh.text for sh in slide.shapes):
            raise ValueError(f"Slide {n} lost its visible review mark.")
    directory = workdir / "final_render"
    status, issues, _ = inspect_rendered_deck(content, directory, settings.pptx_render_executable)
    if status != "passed":
        affected = {issue.slide for issue in issues}
        if affected and affected <= replaced.keys():
            raise ReplacementHold(min(affected), f"LibreOffice could not verify the replacement text: {issues}")
        raise ValueError(f"LibreOffice failed to verify all saved slide text: {issues}")
    pdf = (directory / "training.pdf").read_bytes()
    canvas = pymupdf.Rect(0, 0, final.slide_width.pt, final.slide_height.pt)
    with pymupdf.open(stream=pdf) as preview, pymupdf.open(workdir / "visual_render" / "training.pdf") as original:
        for n, slide in enumerate(final.slides, 1):
            actual = preview[n-1]
            if n not in replaced:
                if actual.get_pixmap().samples != original[n-1].get_pixmap().samples:
                    raise ValueError(f"The rendered Phase 10F fallback unexpectedly changed on slide {n}.")
                continue
            critical = {s.name for s in slide.shapes if s.name.endswith(("/text/body", "/text/source", "/text/value", "/focus"))}
            _, labels, findings = measure_slide(slide, n, canvas, {}, critical, actual)
            failures = [f.code for f in findings if f.severity in {"HIGH", "BLOCKER"}]
            if not critical or min((min(label.fonts, default=0) for label in labels if label.critical), default=0) < 18 or failures:
                raise ReplacementHold(n, f"A replacement failed readability on slide {n}: {failures}")
    _, previews = _previews(pdf, len(final.slides))
    for name, contents in previews.items():
        path = workdir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    return final


def prepare(workspace):
    before = _protected()
    workspace.mkdir(parents=True, exist_ok=False)
    settings = Settings(_env_file=None, llm_api_key="", ingestion_provider="pdf_reader", allow_unapproved_draft_review=False)
    case_inputs, _, _ = inputs_for_pilot()
    summaries = []
    for sop, category, name in SOURCES:
        workdir = workspace / sop
        workdir.mkdir()
        path = OUTPUT.parent / "input_sops" / name
        files, report, grounding = _fresh_baseline(sop, category, path, workdir, settings)
        print(f"{sop}: all {report['source_pages']} source pages and {report['verified_requirements']} requirements verified.",
              flush=True)
        fidelity = json.loads(files["SAVED_PPTX_OBJECT_VALIDATION.json"])
        crosswalk = json.loads(files["SOURCE_TO_FINAL_SLIDE_CROSSWALK.json"])
        plan = TeachingUnitPlan.model_validate_json(files["TEACHING_UNIT_PLAN.json"])
        original = Presentation(BytesIO(files[DECK]))
        placements = defaultdict(set)
        for row in crosswalk:
            for placement in row["visible_placements"]:
                placements[placement["slide"]].add(row["requirement_id"])
        pending = {}
        decisions = []
        for case in (c for c in case_inputs if c.sop_id == sop and c.case_id in LAYOUTS):
            phase, topic, reason = LAYOUTS[case.case_id]
            reqs = {s.requirement_id for s in case.statements}
            pages = [n for n, ids in placements.items() if ids == reqs and any(
                p["slide"] == n and p["role"] == "main" for r in crosswalk for p in r["visible_placements"])]
            page = min(pages) if pages else None
            try:
                if page is None or page in pending:
                    raise ValueError("No dedicated, unmodified main page was available for the full source set.")
                _verify_target(original.slides[page-1], placements[page], reqs, fidelity, page)
                content = _design(case, phase, topic, plan, grounding)
            except ValueError as exc:
                if case.case_id == "eng-trial-new":
                    raise ValueError("The safe LOTO monitoring correction could not be integrated.") from exc
                decisions.append({"case": case.case_id, "section": case.statements[0].citation.section,
                                  "disposition": "Phase 10F fallback", "reason": str(exc)})
                continue
            pending[page] = content
            decisions.append({"case": case.case_id, "section": case.statements[0].citation.section, "page": page,
                              "source_requirements": sorted(reqs), "disposition": phase, "reason": reason})
        while True:
            deck = Presentation(BytesIO(files[DECK]))
            new = {page: _install(deck.slides[page-1], Presentation(BytesIO(data)), page)
                   for page, data in pending.items()}
            stream = BytesIO()
            deck.save(stream)
            content = stream.getvalue()
            try:
                scheduled = _verify_final(content, original, new, workdir, settings)
            except ReplacementHold as exc:
                decision = next(row for row in decisions if row.get("page") == exc.page)
                if decision["case"] == "eng-trial-new":
                    raise ValueError("The saved full deck could not preserve the concurrent monitoring correction.") from exc
                decision.update(disposition="Phase 10F fallback", reason=str(exc))
                del pending[exc.page]
            else:
                break
        # Certified candidates cover the same requirements as their removed pages. The other native
        # shapes, artwork and page evidence match the completely validated baseline exactly.
        filename = f"{sop}_TRAINING_REVIEW.pptx"
        (workdir / filename).write_bytes(content)
        summary = {
            "sop": sop, "source_path": str(path), "source_sha256": report["source_sha256"],
            "source_pages": report["source_pages"], "slides": len(scheduled.slides), "main_slides": report["main_slide_count"],
            "requirements": report["verified_requirements"], "protected_facets": sum(len(r["protected_facets"]) for r in crosswalk),
            "original_visuals": report["source_visuals"], "annexures": report["grounding"]["extracted_annexures_count"],
            "editable_technical_tables": report["editable_technical_tables"],
            "editable_technical_rows": report["editable_technical_rows"],
            "artwork_review_findings": [x for x in report["issues"] if x["code"] == "original_artwork_small"],
            "retained_phase10f_slides": len(scheduled.slides) - len(new), "choices": decisions,
            "phase10f_fallback_sections": [
                {"section": section, "pages": sorted(pages)}
                for section, pages in _fallback_sections(crosswalk, new).items()],
            "filename": filename, "sha256": sha256(content).hexdigest(),
        }
        summaries.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    if _protected() != before:
        raise ValueError("Existing production, pilot or application files changed during generation.")
    save_json(workspace, "VERIFIED_EXPORT.json", {"sources": summaries, "protected_file_count": len(before), "protected": before})


def _fallback_sections(crosswalk, replacements):
    sections = defaultdict(set)
    for row in crosswalk:
        for where in row["visible_placements"]:
            if where["slide"] not in replacements:
                sections[row["source"]["section"]].add(where["slide"])
    return sections


def publish(workspace):
    verified = _json(workspace / "VERIFIED_EXPORT.json")
    if _protected() != verified["protected"]:
        raise ValueError("A protected production, pilot or application file changed before publication.")
    if [r["sop"] for r in verified["sources"]] != [sop for sop, _, _ in SOURCES]:
        raise ValueError("Both complete verified SOPs are required.")
    DELIVERY.mkdir(exist_ok=True)
    target = DELIVERY / TARGET
    version = 2
    while target.exists():
        target = DELIVERY / f"{TARGET}_{version:02d}"
        version += 1
    with TemporaryDirectory(prefix=".sop_training_", dir=DELIVERY) as temp:
        stage = Path(temp)
        for item in verified["sources"]:
            source = workspace / item["sop"] / item["filename"]
            data = source.read_bytes()
            if sha256(data).hexdigest() != item["sha256"] or file_sha(Path(item["source_path"])) != item["source_sha256"]:
                raise ValueError("The reviewed PowerPoint or original source changed before publication.")
            (stage / item["filename"]).write_bytes(data)
        stage.rename(target)
    print(target)
    return target


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=("prepare", "publish"))
    cli.add_argument("workspace", type=Path)
    args = cli.parse_args()
    (prepare if args.stage == "prepare" else publish)(args.workspace.resolve())
