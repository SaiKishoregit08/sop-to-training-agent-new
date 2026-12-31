"""Build request-local downloadable artifacts from a final deck report."""

from dataclasses import asdict
import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage
from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder import PowerPointResult
from src.ppt_builder.builder import TRAINING_WORD_TARGETS
from src.ppt_builder.instructional_designer import StoryboardAudit
from src.prompt_engine.compiler import format_page_citation
from src.validation.final_pptx import DeckIssue, FinalDeckReport, RequirementPlacement
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import SourceGroundingReport


def make_pptx_bundle(
    result: PowerPointResult | None,
    package: IntermediateJSONPackage,
    stem: str,
    workdir: Path,
    settings: Settings,
    *,
    preview: bool,
    grounding: SourceGroundingReport | None = None,
    inventory: SourceVisualInventory | None = None,
    storyboard_requested: bool = False,
    include_source_inventory: bool = False,
) -> bytes:
    withheld = result is None
    if result is None:
        result = PowerPointResult(
            content=b"", slide_count=0, visual_warnings=(),
            final_validation=FinalDeckReport(
                status="manual_review_required", automated_checks_passed=False, slide_count=0, issues=[],
                requirements=[
                    RequirementPlacement(requirement_id=req.req_id, verified=False, slides=[],
                                         source=f"{req.source.section} | {format_page_citation(req.source)}")
                    for module in package.modules for req in module.requirements if req.eligibility.include_in_ppt
                ],
            ),
        )
    final = result.final_validation
    if final is None:
        raise RuntimeError("Direct PowerPoint generation did not return a saved-file validation report.")
    issues = list(final.issues)
    training_plan = result.training_plan
    density = None
    technical_tables = technical_rows = 0
    storyboard = None
    if training_plan is not None:
        issues.extend(DeckIssue(code="STORYBOARD_REVIEW", severity="review", message=message)
                      for message in training_plan.diagnostics)
        audit = result.storyboard_audit
        if not storyboard_requested:
            outcome = "not_requested"
        elif grounding is None or grounding.status != "PASS":
            outcome = "source_review"
        elif audit.error:
            outcome = audit.error
        elif audit.applied_topic_ids:
            outcome = "partially_applied" if audit.fallback_topics else "applied"
        elif audit.validated_topics:
            outcome = "validated_no_change"
        elif audit.rejected_topics:
            outcome = "rejected"
        else:
            outcome = "no_applicable_proposals"
        storyboard = {**asdict(audit), "requested": storyboard_requested, "outcome": outcome}
        target = TRAINING_WORD_TARGETS[training_plan.mode]
        density = {"word_target": target, "main_slide_words": []}
        if final.automated_checks_passed:
            deck = Presentation(BytesIO(result.content))
            technical = [shape.table for slide in deck.slides for shape in slide.shapes
                         if shape.has_table and shape.name == "Technical_Table"]
            technical_tables = len(technical)
            technical_rows = sum(len(table.rows) - 1 for table in technical)
            for number, slide in enumerate(deck.slides, 1):
                if number > result.main_slide_count:
                    break
                text = [
                    shape.text_frame.text for shape in slide.shapes
                    if shape.has_text_frame and not shape.name.startswith("Chrome:")
                ] + [cell.text for shape in slide.shapes if shape.has_table for cell in shape.table.iter_cells()]
                words = sum(len(value.split()) for value in text)
                density["main_slide_words"].append(words)
                if words > target:
                    issues.append(DeckIssue(
                        code="PRESENTATION_DENSITY_REVIEW", severity="review", slide=number,
                        message=f"Review readability at display size. This slide has {words} words against a {target}-word target.",
                    ))
    if withheld and storyboard_requested:
        storyboard = {**asdict(StoryboardAudit()), "requested": True, "outcome": "source_review"}
    if storyboard_requested and (grounding is None or grounding.status != "PASS"):
        issues.append(DeckIssue(
            code="STORYBOARD_SOURCE_REVIEW", severity="review",
            message="Used deterministic teaching content pending source grounding.",
        ))
    if any(not slides for _, slides in result.annexure_criteria):
        issues.append(DeckIssue(
            code="ANNEXURE_CRITERIA_PLACEMENT_REVIEW", severity="review",
            message="Confirm when to teach the checklist criteria retained only in the original form.",
        ))
    source_review_blocks_export = withheld
    if grounding is None:
        issues.append(DeckIssue(
            code="SOURCE_GROUNDING_NOT_CHECKED", severity="review",
            message="Source completeness requires the original SOP PDF. Only the supplied JSON was checked.",
        ))
    elif grounding.status != "PASS":
        source_failed = grounding.status == "FAIL"
        source_review_blocks_export |= grounding.strict_mode and not source_failed
        issues.append(DeckIssue(
            code="SOURCE_GROUNDING_FAILED" if source_failed else "SOURCE_GROUNDING_REVIEW",
            severity="error" if source_failed else "review",
            message=f"Review {len(grounding.issues)} source grounding findings before release.",
        ))
    render_status = "not_requested"
    preview_image = None
    can_preview = not any(issue.severity == "error" for issue in issues)
    if preview and can_preview and not source_review_blocks_export:
        render_status, render_issues, preview_image = inspect_rendered_deck(
            result.content, workdir / "render", settings.pptx_render_executable,
        )
        issues.extend(render_issues)
    elif can_preview and not source_review_blocks_export:
        issues.append(DeckIssue(code="RENDER_REVIEW_PENDING", severity="review",
                                message="Check text fit in the presentation application before release."))
    failed = any(issue.severity == "error" for issue in issues)
    export_pptx = not failed and not source_review_blocks_export
    review_required = bool(issues or include_source_inventory)
    status = "failed" if failed else "manual_review_required" if review_required else "passed"
    visual = result.visual_traceability
    report = {
        "sop_id": package.document_metadata.sop_id,
        "version": package.document_metadata.version,
        "source_filename": package.document_metadata.source_filename,
        "requirements": sum(len(module.requirements) for module in package.modules),
        "verified_requirements": sum(item.verified for item in final.requirements),
        "source_visuals": sum(item.status != "missing" for item in visual.placements) if visual else len(
            package.visual_asset_manifest
        ),
        "slide_count": final.slide_count,
        "main_slide_count": result.main_slide_count,
        "supporting_slide_count": final.slide_count - result.main_slide_count,
        "editable_technical_tables": technical_tables,
        "editable_technical_rows": technical_rows,
        "status": status,
        "validation_status": "FAIL" if failed else "REVIEW REQUIRED" if review_required else "PASS",
        "automated_checks_passed": final.automated_checks_passed and not failed,
        "approval": final.approval,
        "watermark": result.expectations.watermark if result.expectations else "",
        "render_status": render_status,
        "pptx_sha256": sha256(result.content).hexdigest() if export_pptx else None,
        "issues": [issue.model_dump(mode="json") for issue in issues],
        "grounding": grounding.model_dump(mode="json") if grounding else None,
        "storyboard": storyboard,
        "presentation_density": density,
    }
    trace = {
        "sop_id": package.document_metadata.sop_id,
        "source_sha256": package.document_metadata.source_sha256,
        "requirements": [item.model_dump(mode="json") for item in final.requirements],
        "visuals": visual.model_dump(mode="json") if visual is not None else None,
        "source_visual_inventory": [
            asset.model_dump(mode="json", exclude={"file_ref"}) for asset in inventory.assets
        ] if inventory is not None else None,
        "annexure_criteria": [
            {**asdict(criterion), "slides": slides} for criterion, slides in result.annexure_criteria
        ],
    }
    if training_plan is not None:
        visible_points = {req_id: (topic.topic_id, point.text, point.sections) for topic in training_plan.topics
                          for point in topic.teaching_points for req_id in (point.source.req_id, *point.alias_ids)}
        trace["instructional_coverage"] = [
            {
                "requirement_id": req.req_id, "topic": visible_points[req.req_id][0],
                "authoritative_statement": req.statement, "teaching_points": visible_points[req.req_id][1],
                "teaching_sections": [item.model_dump(mode="json") for item in visible_points[req.req_id][2]],
                "verbatim_limits": req.verbatim_limits, "exceptions": req.exceptions,
            }
            for module in package.modules for req in module.requirements if req.req_id in visible_points
        ]
    visible_text = {entry["requirement_id"]: entry["teaching_points"]
                    for entry in trace.get("instructional_coverage", [])}
    if grounding and grounding.claim_evidence:
        trace["claim_evidence"] = [
            {**claim.model_dump(mode="json"), "learner_facing_wording": visible_text.get(claim.requirement_id)}
            for claim in grounding.claim_evidence
        ]
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(f"{stem}_VALIDATION.json", json.dumps(report, ensure_ascii=False, indent=2))
        archive.writestr(f"{stem}_TRACEABILITY.json", json.dumps(trace, ensure_ascii=False, indent=2))
        if include_source_inventory:
            archive.writestr("SOURCE_INVENTORY.json", package.model_dump_json(indent=2))
        if training_plan is not None:
            archive.writestr(f"{stem}_TRAINING_PLAN.json", training_plan.model_dump_json(indent=2))
        if getattr(result, "training_content", None) is not None:
            archive.writestr(f"{stem}_FINALIZED_TRAINING_CONTENT.json", result.training_content.model_dump_json(indent=2))
        if export_pptx:
            archive.writestr(f"{stem}_TRAINING.pptx", result.content)
            if training_plan is not None:
                references = [f"# {package.document_metadata.sop_id} source references"]
                for module in package.modules:
                    for req in module.requirements:
                        if req.eligibility.include_in_ppt:
                            references.extend((
                                f"## {req.req_id} · {req.group_label}", req.statement,
                                *req.verbatim_limits, *req.exceptions,
                                f"Source · {req.source.section} | {format_page_citation(req.source)}",
                            ))
                archive.writestr(f"{stem}_TRAINING_REFERENCES.md", "\n\n".join(references) + "\n")
            if visual is not None:
                forms = [item for item in visual.placements if (
                    item.kind == "annexure" and item.status == "verified" and item.ppt_slide
                )]
                if forms:
                    deck = Presentation(BytesIO(result.content))
                    for form in forms:
                        image = next(
                            shape.image for shape in deck.slides[form.ppt_slide - 1].shapes
                            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
                        )
                        archive.writestr(f"{stem}_FORM_{form.asset_id}.{image.ext}", image.blob)
        if preview_image:
            archive.writestr(f"{stem}_PREVIEW.png", preview_image)
    return output.getvalue()
