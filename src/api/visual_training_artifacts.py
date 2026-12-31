"""Assemble full visual review evidence and publish it in the isolated pilot namespace."""

from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
from time import perf_counter
from uuid import uuid4

import pymupdf
from PIL import Image, ImageDraw
from pptx import Presentation

from src.api.actual_ppt import _publication_lock, _replace_file, bundle_files
from src.core.config import Settings
from src.core.form_regions import FormRowRequest
from src.core.requirement_text import is_technical_limit
from src.ingestion.form_regions import FormRegionError, extract_form_regions
from src.ppt_builder.adaptive_visual_layout import _parameter_fonts
from src.ppt_builder.form_walkthrough import FormLayoutError, render_form_walkthrough
from src.ppt_builder.full_visual_training import build_full_visual_training
from src.ppt_builder.instructional_designer import source_categories
from src.ppt_builder.teaching_units import TeachingUnitError
from src.ppt_builder.visual_deck_layout import VisualLayoutError
from src.validation.form_walkthrough import validate_form_walkthrough
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.traceability_gate import TraceabilityGateError
from src.validation.visual_quality import assess_visual_training
from src.validation.visual_spec import VisualSpecRejected

VALIDATION = "FINAL_VALIDATION_REPORT.json"
DECK = "ACTUAL_PPT.pptx"


def _json(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _report(sop: str, name: str, source_hash: str | None = None) -> dict:
    return {"sop_id": sop, "version": "", "source_filename": name, "source_sha256": source_hash,
            "presentation_mode": "visual_training", "status": "failed", "validation_status": "REVIEW REQUIRED",
            "approval": "SME_QA_REVIEW_REQUIRED", "animation_status": "DEFERRED", "requirements": 0,
            "verified_requirements": 0, "source_visuals": 0, "slide_count": 0, "main_slide_count": 0,
            "supporting_slide_count": 0, "automated_checks_passed": False, "pptx_sha256": None,
            "grounding": None, "render_status": "not_run", "issues": []}


def _issue(code: str, message: str, severity: str = "error", slide: int | None = None) -> dict:
    return {"code": code, "message": message, "severity": severity, "slide": slide}


def blocked_visual_review(sop: str, filename: str, code: str, message: str,
                          source_sha256: str | None = None) -> dict[str, bytes]:
    report = _report(sop, filename, source_sha256)
    report["issues"].append(_issue(code, message))
    return {VALIDATION: _json(report), "SOURCE_COVERAGE_REPORT.json": _json({
        "sop_id": sop, "source_sha256": source_sha256, "status": "blocked", "issues": report["issues"],
    })}


def _coverage(parsed, package, grounding) -> dict:
    reqs = [r for module in package.modules for r in module.requirements]
    sections = []
    for chunk in parsed.chunks:
        section = chunk.section_number
        included = [r.req_id for r in reqs if chunk.page_start <= r.source.page <= chunk.page_end and (
            r.source.section == section or r.source.section.startswith(section + " ")
        )]
        annexures = [a.annexure_id for a in package.annexures if chunk.is_likely_annexure and
                     chunk.page_start <= a.source.page <= chunk.page_end and a.annexure_id.casefold() in
                     f"{section} {chunk.section_title} {chunk.content_markdown}".casefold()]
        sections.append({"section": section, "heading": chunk.section_title,
                         "pages": [chunk.page_start, chunk.page_end], "requirements": included, "annexures": annexures,
                         "disposition": "indexed" if included or annexures else "see independent source-grounding findings"})
    return {**grounding.model_dump(mode="json"), "source_sha256": package.document_metadata.source_sha256,
            "source_filename": package.document_metadata.source_filename,
            "pages": package.document_metadata.total_pages, "document_sections": sections,
            "excluded_requirements": [{"id": r.req_id, "reason": r.eligibility.reason} for r in reqs if not r.eligibility.include_in_ppt]}


def _form_groups(pdf_path: Path, package, inventory, plan, criteria) -> tuple[tuple, list[dict]]:
    verified = {(r.annexure_id, r.page, r.table_id, r.row) for unit in plan.scope for r in unit.annexure_rows}
    transformed = {(row.annexure_id, row.page, row.table_id, row.row) for unit in plan.units
                   if unit.verification == "verified_transformation" for evidence in unit.evidence
                   if (row := evidence.annexure_row) is not None}
    groups, dispositions = [], []
    for asset in inventory.assets:
        for form_id in asset.annexure_ids:
            applicable = [row for row in criteria if row.annexure_id == form_id and row.page == asset.page]
            directly_linked = [row for row in applicable if (row.annexure_id, row.page, row.table_id, row.row) in verified]
            if not directly_linked:
                dispositions.append({"form_id": form_id, "status": "complete original", "reason": "No uniquely linked teaching row."})
                continue
            phase_rows = [row for row in applicable if re.match(r"^(?:pre|post)[ -]", row.activity, re.I)
                          and any((set(re.findall(r"\w+", row.activity.casefold())) - {"pre", "post", "pm"}) &
                                  set(re.findall(r"\w+", linked.activity.casefold())) for linked in directly_linked)]
            # Boundary rows are useful together. Prefer one remaining row with a measurable control.
            ranked = sorted(directly_linked, key=lambda row: (
                (row.annexure_id, row.page, row.table_id, row.row) not in transformed,
                not is_technical_limit(row.criterion), row.row,
            ))
            chosen = list(dict.fromkeys((*phase_rows[:2], *ranked)))[:3]
            slots = []
            for row in chosen:
                request = FormRowRequest(form_id=form_id, original_asset_id=asset.asset_id, page=row.page,
                                         table_id=row.table_id, row=row.row)
                try:
                    slots.append(extract_form_regions(pdf_path, package, inventory, (request,))[0])
                except FormRegionError as exc:
                    dispositions.append({"form_id": form_id, "row": row.row, "status": "complete original", "reason": str(exc)})
            for i in range(0, len(slots), 2):
                pair = slots[i:i + 2]
                if len(pair) == 2 and pair[0].verified.request.table_id != pair[1].verified.request.table_id:
                    groups.extend((item,) for item in pair)
                else:
                    groups.append(tuple(pair))
    return tuple(groups), dispositions


def _previews(pdf: bytes, prefix_pages: int) -> tuple[bytes, dict[str, bytes]]:
    files = {"RENDERED_DECK.pdf": pdf}
    with pymupdf.open(stream=pdf, filetype="pdf") as rendered, pymupdf.open() as prefix:
        prefix.insert_pdf(rendered, from_page=0, to_page=prefix_pages - 1)
        for first in range(0, len(rendered), 18):
            count = min(18, len(rendered) - first)
            sheet = Image.new("RGB", (1110, ((count+2)//3)*230+28), "#e9eef2")
            draw = ImageDraw.Draw(sheet)
            for offset in range(count):
                page = rendered[first + offset]
                n = first + offset + 1
                full_scale = 1440 / page.rect.width
                raw = page.get_pixmap(matrix=pymupdf.Matrix(full_scale, full_scale), alpha=False)
                files[f"slides/{n:03d}.png"] = raw.tobytes("png")
                tile = Image.frombytes("RGB", (raw.width, raw.height), raw.samples)
                tile.thumbnail((350, 200))
                x, y = 12 + offset % 3 * 367, 14 + offset // 3 * 230
                sheet.paste(tile, (x, y))
                draw.text((x, y + 204), f"{n:03d} / REVIEW REQUIRED", fill="#102a43")
            output = BytesIO()
            sheet.save(output, "PNG")
            files[f"CONTACT_SHEET_{first//18+1:02d}.png"] = output.getvalue()
        return prefix.tobytes(), files


def _crosswalk(package, training, quality) -> list[dict]:
    refs = {ref.requirement_id: ref for ref in training.spec.source_references if ref.requirement_id}
    verified = {cid: page for page in quality.slides for cid in page.verified_component_ids}
    cards = defaultdict(list)
    for placement in quality.fidelity.components:
        page = verified.get(placement.component_id)
        if page is not None and placement.slide == page.slide:
            for evidence in placement.evidence:
                cards[evidence.unit_id, evidence.evidence_id].append((placement, page, evidence))
    originals = defaultdict(list)
    asset_slides = {image.asset_id: image.slide for image in quality.fidelity.originals}
    for image in training.spec.original_visual_references:
        for evidence in image.evidence:
            if image.asset_id in asset_slides:
                originals[evidence.unit_id, evidence.evidence_id].append(asset_slides[image.asset_id])
    output = []
    kinds = source_categories(package)
    for module in package.modules:
        for req in module.requirements:
            ref = refs.get(req.req_id)
            key = (ref.unit_id, ref.evidence_id) if ref else None
            placements = cards.get(key, ())
            actual = {facet for _, _, evidence in placements for facet in evidence.facet_ids}
            wanted = {facet.facet_id for facet in ref.protected_facets} if ref else set()
            main = {facet for _, page, evidence in placements
                    if training.resolved.pages[page.slide - 1].geometry.placement == "main"
                    for facet in evidence.facet_ids}
            passed = bool(wanted and wanted <= (main if kinds.get(req.req_id) == "A" else actual))
            output.append({"sop_id": package.document_metadata.sop_id, "source": req.source.model_dump(mode="json"),
                           "requirement_id": req.req_id, "content_class": kinds.get(req.req_id),
                           "teaching_unit_id": ref.unit_id if ref else None,
                           "protected_facets": [facet.model_dump(mode="json") for facet in ref.protected_facets] if ref else [],
                           "visible_placements": [{"component": item.component_id, "slide": page.slide,
                                                   "role": training.resolved.pages[page.slide - 1].geometry.placement,
                                                   "form": page.representation, "native_shape_id": item.native_shape_id,
                                                   "protected_facet_ids": list(evidence.facet_ids),
                                                   "text": page.visible_component_text[item.component_id]}
                                                  for item, page, evidence in placements],
                           "supporting_artwork_slides": originals.get(key, []),
                           "verification": "verified" if passed else "held" if req.eligibility.include_in_ppt else "excluded"})
    return output


def make_visual_review(parsed, package, grounding, inventory, criteria, pdf_path: Path, workdir: Path,
                       settings: Settings, *, ai_requested: bool, stage_times: dict,
                       summarization_mode=None) -> dict[str, bytes]:
    """Build a current run from the common extraction and evidence path."""
    meta = package.document_metadata
    report = _report(meta.sop_id, meta.source_filename, meta.source_sha256)
    report.update(version=meta.version, requirements=grounding.extracted_requirements_count,
                  grounding=grounding.model_dump(mode="json"), source_pages=meta.total_pages)
    artifacts = {"SOURCE_COVERAGE_REPORT.json": _coverage(parsed, package, grounding),
                 "SOURCE_INVENTORY.json": package.model_dump(mode="json", exclude={"visual_asset_manifest": {"__all__": {"file_ref"}}})}
    files = {}
    stage = "SOURCE_COVERAGE"
    started = perf_counter()
    try:
        if not grounding.passed or grounding.status != "PASS" or not grounding.strict_mode:
            raise TeachingUnitError("Mandatory source grounding did not pass. Review the source evidence before export.")
        stage = "TEACHING_OR_LAYOUT"
        artwork = {a.asset_id: Path(a.file_ref).read_bytes() for a in inventory.assets if a.file_ref}
        training = build_full_visual_training(package, grounding, settings, inventory, criteria, artwork,
                                              ai_requested=ai_requested, summarization_mode=summarization_mode,
                                              artifacts=artifacts)
        stage_times["teaching_storyboard_composition"] = round(perf_counter() - started, 3)
        stage = "FORM_SOURCE_AND_LAYOUT"
        plan = training.transformation.plan
        original = training.rendered.content
        groups, form_status = _form_groups(pdf_path, package, inventory, plan, criteria)
        artifacts["FORM_VALIDATION.json"] = {"dispositions": form_status, "walkthrough": None}
        content = original
        if groups:
            try:
                content = render_form_walkthrough(original, groups)
                # Repeat the ingestion proof independently before checking the saved drawing and source index.
                trusted = tuple(extract_form_regions(pdf_path, package, inventory, tuple(r.verified.request for r in group))
                                for group in groups)
            except (FormLayoutError, FormRegionError) as exc:
                form_status.append({"status": "complete original", "reason": str(exc)})
                groups = ()
                content = original
        stage = "RENDER_AND_SAVED_READBACK"
        render_start = perf_counter()
        render_dir = workdir / "visual_render"
        status, render_issues, _ = inspect_rendered_deck(content, render_dir, settings.pptx_render_executable)
        report["render_status"] = status
        pdf_path_preview = render_dir / "training.pdf"
        pdf = pdf_path_preview.read_bytes() if pdf_path_preview.is_file() else None
        base_pdf = None
        if pdf:
            base_pdf, previews = _previews(pdf, len(training.resolved.pages))
            files.update(previews)
        report["issues"].extend(_issue(issue.code, issue.message, issue.severity, issue.slide) for issue in render_issues)
        baseline_content = content
        if groups:
            crosswalk = tuple(r.verified for group in groups for r in group)
            checked = validate_form_walkthrough(content, original, trusted, crosswalk, pdf)
            artifacts["FORM_VALIDATION.json"]["walkthrough"] = checked.report.model_dump(mode="json")
            artifacts["FORM_SOURCE_REGION_CROSSWALK.json"] = [r.model_dump(mode="json") for r in crosswalk]
            if not checked.report.passed:
                raise VisualLayoutError("A form supplement failed saved-deck verification. See FORM_VALIDATION.json.")
            baseline_content = checked.baseline_view
        quality = assess_visual_training(baseline_content, training.spec, plan, training.baseline, inventory=inventory,
                                         resolved_plan=training.resolved, rendered_pdf=base_pdf)
        stage_times["render_and_saved_readback"] = round(perf_counter() - render_start, 3)
        artifacts["INSTRUCTIONAL_QUALITY_REPORT.json"] = quality.model_dump(mode="json")
        artifacts["SAVED_PPTX_OBJECT_VALIDATION.json"] = quality.fidelity.model_dump(mode="json")
        artifacts["READABILITY_REPORT.json"] = {"classroom_projection": "not_assessed", "render_status": status,
                                                "slides": [{"slide": s.slide, "title": s.title, "metrics": s.measurements,
                                                            "findings": [f.model_dump(mode="json") for f in s.findings]}
                                                           for s in quality.slides],
                                                "forms": artifacts["FORM_VALIDATION.json"]}
        links = _crosswalk(package, training, quality)
        artifacts["SOURCE_TO_FINAL_SLIDE_CROSSWALK.json"] = links
        held = [row["requirement_id"] for row in links if row["verification"] == "held"]
        high = [finding for finding in quality.findings if finding.severity == "HIGH"]
        critical = [finding for finding in quality.findings if finding.severity == "BLOCKER"
                    or finding.severity == "HIGH" and finding.domain != "artwork"]
        report["issues"].extend(_issue(f.code, f.message, "error" if f in critical else "review", f.slide)
                                for f in quality.findings)
        if held:
            report["issues"].append(_issue("VISIBLE_REQUIREMENT_COVERAGE",
                                           "Missing visible protected meaning or main placement: " + ", ".join(held)))
        if not quality.fidelity.automated_checks_passed or critical or held or status == "failed":
            raise VisualLayoutError("Independent visible source, topology or rendered output checks held the deck.")
        source_plan = training.resolved.pages
        main = sum(page.geometry.placement == "main" for page in source_plan)
        slides = len(Presentation(BytesIO(content)).slides)
        density = [quality.slides[i].measurements["body_words"] for i, p in enumerate(source_plan) if p.geometry.placement == "main"]
        stats = Counter(unit.verification for unit in plan.units)
        fallback_units = sum(unit.verification == "source_fallback" or bool(unit.review_findings) for unit in plan.units)
        report.update(status="manual_review_required", automated_checks_passed=True, pptx_sha256=sha256(content).hexdigest(),
                      slide_count=slides, main_slide_count=main, supporting_slide_count=slides-main,
                      verified_requirements=sum(row["verification"] == "verified" for row in links),
                      source_visuals=len(quality.fidelity.originals), teaching_units=len(plan.units),
                      teaching_wording=dict(stats), units_with_source_text_fallback=fallback_units,
                      visual_components=len(quality.fidelity.components), native_connectors=len(quality.fidelity.connectors),
                      native_diagrams=len({edge.slide for edge in quality.fidelity.connectors}),
                      editable_technical_tables=sum(bool(s.measurements.get("editable_technical_rows")) for s in quality.slides),
                      editable_technical_rows=sum(s.measurements.get("editable_technical_rows", 0) for s in quality.slides),
                      prominent_technical_components=sum(bool(_parameter_fonts(card)) for p in source_plan for card in p.geometry.cards),
                      instructional_density={"main_slide_words": density},
                      sparse_main_slides=sum(p.quality.sparse for p in source_plan if p.geometry.placement == "main"),
                      crowded_main_slides=sum(p.quality.crowded for p in source_plan if p.geometry.placement == "main"),
                      instructional_acceptance="review_incomplete", high_findings=len(high))
        files[DECK] = content
    except (TeachingUnitError, VisualSpecRejected, VisualLayoutError, FormLayoutError, FormRegionError,
            TraceabilityGateError, OSError) as exc:
        report["issues"].append(_issue(stage, str(exc)))
        if isinstance(exc, VisualSpecRejected):
            artifacts["HELD_VISUAL_DIAGNOSTICS.json"] = [item.model_dump(mode="json") for item in exc.diagnostics]
    artifacts["STAGE_TIMINGS.json"] = stage_times
    artifacts[VALIDATION] = report
    files.update({name: _json(value) for name, value in artifacts.items()})
    return files


def publish_visual_review(files: dict[str, bytes], stem: str, output: Path) -> bytes:
    """Record each attempt and make the latest alias available only for a validated current run."""
    root = output.resolve() / "phase10f_pilot"
    if root.resolve() != root:
        raise ValueError("The visual pilot root must be a separate publication directory.")
    folder = (root / stem).resolve()
    if folder.parent != root:
        raise ValueError("Invalid visual training output location.")
    report = json.loads(files[VALIDATION])
    current = dict(files)
    deck = current.pop(DECK, None)
    eligible = bool(deck and report["automated_checks_passed"] and report["validation_status"] == "REVIEW REQUIRED"
                    and (report.get("grounding") or {}).get("status") == "PASS"
                    and sha256(deck).hexdigest() == report["pptx_sha256"])
    run_id = uuid4().hex
    run = folder / "runs" / run_id
    run.mkdir(parents=True)
    manifest = {"run_id": run_id, "presentation_mode": "visual_training", "source_sha256": report.get("source_sha256"),
                "run_directory": str(run), "status": "blocked", "primary_path": None, "run_pptx_path": None,
                "animation_status": "DEFERRED", "review_status": "REVIEW REQUIRED"}
    if eligible:
        current[DECK] = deck
    for name, value in current.items():
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name:
            raise ValueError("Invalid visual training artifact path.")
        target = run.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(value)
    manifest["artifact_sha256"] = {name: sha256(value).hexdigest() for name, value in current.items()}
    with _publication_lock(folder):
        alias = folder / DECK
        try:
            if eligible:
                _replace_file(alias, deck)
                manifest.update(status="published", primary_path=str(alias), run_pptx_path=str(run / DECK))
            else:
                alias.unlink(missing_ok=True)
            _replace_file(folder / "CURRENT_RUN.json", _json(manifest))
        except OSError:
            manifest.update(status="publication_failed", primary_path=None, run_pptx_path=None)
            try:
                alias.unlink(missing_ok=True)
                _replace_file(folder / "CURRENT_RUN.json", _json(manifest))
            except OSError:
                manifest["current_alias_update_failed"] = True
    if manifest["status"] != "published":
        current.pop(DECK, None)
    current["CURRENT_RUN.json"] = _json(manifest)
    (run / "CURRENT_RUN.json").write_bytes(current["CURRENT_RUN.json"])
    return bundle_files(current)
