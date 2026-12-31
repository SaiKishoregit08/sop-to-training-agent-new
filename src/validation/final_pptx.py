"""Audit the serialized PowerPoint that will actually be delivered."""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import re
from typing import Literal
from zipfile import BadZipFile

from lxml.etree import XMLSyntaxError
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.exc import PackageNotFoundError
from pptx.util import Inches

from src.core.requirement_text import is_technical_limit, parse_table_fields
from src.core.schemas import IntermediateJSONPackage, StrictContractModel
from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder.composition import requirement_values
from src.ppt_builder.instructional_designer import (
    TrainingSlidePlan, package_digest, source_categories, teaching_sections, verify_point,
)
from src.ppt_builder.validation import ShapeEvidence, validate_layout
from src.ppt_builder.visuals import VisualTraceabilityReport, verify_placement
from src.prompt_engine.compiler import format_page_citation
from src.prompt_engine.eligibility import DRAFT_WATERMARK_BANNER
from src.validation.traceability_gate import TraceabilityGateError, enforce_no_question_rule


class DeckIssue(StrictContractModel):
    code: str
    message: str
    severity: Literal["error", "review"] = "error"
    slide: int | None = None


class RequirementPlacement(StrictContractModel):
    requirement_id: str
    source: str
    slides: list[int]
    verified: bool
    primary_requirement_id: str | None = None


class FinalDeckReport(StrictContractModel):
    status: Literal["passed", "manual_review_required", "failed"]
    automated_checks_passed: bool
    approval: Literal["SME_QA_REVIEW_REQUIRED"] = "SME_QA_REVIEW_REQUIRED"
    slide_count: int
    requirements: list[RequirementPlacement]
    issues: list[DeckIssue]


@dataclass(frozen=True)
class ExpectedShape:
    slide: int
    shape_id: int
    name: str
    position: tuple[int, int, int, int]
    cells: tuple[tuple[str, ...], ...]
    audits: tuple[str, ...]


@dataclass(frozen=True)
class DeckExpectations:
    slides: int
    shapes: tuple[ExpectedShape, ...]
    connectors: dict[int, tuple[tuple[int, int, int, int, int], ...]]
    pictures: dict[int, tuple[tuple[int, str, tuple[int, int, int, int]], ...]]
    watermark: str
    training_plan: TrainingSlidePlan | None = None
    main_slides: int = 0


def _position(shape) -> tuple[int, int, int, int]:
    return shape.left, shape.top, shape.width, shape.height


def _connectors(slide) -> tuple[tuple[int, int, int, int, int], ...]:
    return tuple(
        (shape.shape_id, *_position(shape)) for shape in slide.shapes
        if shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and (
            (shape.name.startswith("Flow_Connector_") and shape.auto_shape_type == MSO_SHAPE.DOWN_ARROW)
            or (shape.name.startswith("Decoration: decision direction ") and shape.auto_shape_type == MSO_SHAPE.CHEVRON)
        )
    )


def _pictures(slide) -> tuple[tuple[int, str, tuple[int, int, int, int]], ...]:
    return tuple(
        (shape.shape_id, sha256(shape.image.blob).hexdigest(), _position(shape)) for shape in slide.shapes
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
    )


def capture_deck_expectations(deck, evidence: list[ShapeEvidence], watermark: str, *,
                              training_plan: TrainingSlidePlan | None = None, main_slides: int = 0) -> DeckExpectations:
    slide_numbers = {slide.slide_id: i for i, slide in enumerate(deck.slides, 1)}
    if training_plan:
        tracked = {(item.slide.slide_id, item.shape.shape_id) for item in evidence}
        evidence = [*evidence, *(ShapeEvidence(slide, shape, ((shape.text_frame.text,),))
                                 for slide in deck.slides for shape in slide.shapes
                                 if shape.has_text_frame and shape.text_frame.text
                                 and (slide.slide_id, shape.shape_id) not in tracked)]
    return DeckExpectations(
        slides=len(deck.slides),
        shapes=tuple(
            ExpectedShape(slide_numbers[item.slide.slide_id], item.shape.shape_id, item.shape.name,
                          _position(item.shape), item.cells, item.audits)
            for item in evidence
        ),
        connectors={i: _connectors(slide) for i, slide in enumerate(deck.slides, 1)},
        pictures={i: _pictures(slide) for i, slide in enumerate(deck.slides, 1)},
        watermark=watermark,
        training_plan=training_plan, main_slides=main_slides,
    )


def validate_saved_deck(
    pptx: bytes,
    package: IntermediateJSONPackage,
    expected: DeckExpectations,
    *,
    inventory: SourceVisualInventory | None = None,
    visual_report: VisualTraceabilityReport | None = None,
    visual_warnings: tuple[str, ...] = (),
) -> FinalDeckReport:
    issues: list[DeckIssue] = []
    requirements: list[RequirementPlacement] = []

    def add(code: str, message: str, slide: int | None = None, *, review: bool = False) -> None:
        issues.append(DeckIssue(code=code, message=message, slide=slide,
                                severity="review" if review else "error"))

    try:
        deck = Presentation(BytesIO(pptx))
    except (BadZipFile, KeyError, ValueError, OSError, XMLSyntaxError, PackageNotFoundError):
        add("PPTX_UNREADABLE", "The saved PowerPoint file could not be reopened.")
        return FinalDeckReport(status="failed", automated_checks_passed=False,
                               slide_count=0, requirements=[], issues=issues)

    if len(deck.slides) != expected.slides:
        add("SLIDE_COUNT_CHANGED", "The saved slide count differs from the rendered plan.")
    training_plan = expected.training_plan
    approved_points = {}
    categories = {}
    if training_plan is not None:
        categories = source_categories(package)
        source = {req.req_id: req for module in package.modules for req in module.requirements
                  if req.eligibility.include_in_ppt}
        if (training_plan.package_sha256 != package_digest(package)
                or training_plan.source_sha256 != package.document_metadata.source_sha256
                or training_plan.sop_id != package.document_metadata.sop_id):
            add("TRAINING_PLAN_SOURCE_MISMATCH", "Training plan belongs to a different source package.")
        for topic in training_plan.topics:
            for point in topic.teaching_points:
                primary = source.get(point.source.req_id)
                if primary is None or not verify_point(
                    point, primary, categories[primary.req_id], training_plan.mode,
                    allow_compact=training_plan.schema_version != "1.0",
                    allow_background_rewrite=training_plan.schema_version == "1.2",
                ) or (training_plan.schema_version == "1.2" and point.sections != teaching_sections(point, topic.kind)):
                    add("UNSUPPORTED_TEACHING_POINT", f"Unsupported presentation text for {point.source.req_id}.")
                    continue
                for req_id in (primary.req_id, *point.alias_ids):
                    req = source.get(req_id)
                    if (req is None or req_id in approved_points or categories[req_id] != point.category
                            or req.statement != primary.statement or req.source != primary.source
                            or (point.category == "A" and topic.placement != "main")):
                        add("INVALID_TEACHING_COVERAGE", f"Invalid training placement or source mapping for {req_id}.")
                        continue
                    approved_points[req_id] = point
        if source.keys() != approved_points.keys():
            add("TRAINING_INVENTORY_INCOMPLETE", "The training plan does not cover the eligible source inventory.")
    tracked_shapes = {(item.slide, item.shape_id) for item in expected.shapes}
    shapes = {}
    notes = {}
    table_rows: set[tuple[str, ...]] = set()
    for number, slide in enumerate(deck.slides, 1):
        shapes[number] = {shape.shape_id: shape for shape in slide.shapes}
        notes[number] = set(slide.notes_slide.notes_text_frame.text.splitlines()) if (
            slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None
        ) else set()
        if _connectors(slide) != expected.connectors.get(number, ()):
            add("FLOW_ORDER_CHANGED", "Editable flowchart connectors differ from the approved step layout.", number)
        if _pictures(slide) != expected.pictures.get(number, ()):
            add("PICTURE_CHANGED", "An expected picture is missing, replaced, or duplicated.", number)
        visible = [
            shape.text_frame.text for shape in slide.shapes if shape.has_text_frame
        ] + [cell.text for shape in slide.shapes if shape.has_table for cell in shape.table.iter_cells()]
        for shape in slide.shapes:
            if training_plan and (shape.has_table or (shape.has_text_frame and shape.text_frame.text)) and (
                number, shape.shape_id
            ) not in tracked_shapes:
                add("UNPLANNED_LEARNER_CONTENT", "The saved slide contains an extra editable text block.", number)
            if shape.has_table and sum(len(cell.text) for cell in shape.table.iter_cells()) > 1250:
                add("DENSE_TABLE", "Review the technical table at the intended display size.", number, review=True)
            if shape.has_table and shape.name == "Technical_Table":
                for index, row in enumerate(shape.table.rows):
                    key = tuple(cell.text for cell in row.cells)
                    if index and key in table_rows:
                        add("DUPLICATE_TRAINING_TABLE_ROW", "An identical cited source row reappears.", number,
                            review=True)
                    if index:
                        table_rows.add(key)
            if shape.name.startswith(("Procedure_Step_", "Flow_Node_")) and re.search(
                r"^Source: .*?\b(?:responsibilities|role assignments)\b", shape.text, re.I | re.M
            ):
                add("ROLE_IN_PROCEDURE", "A role definition appears as a numbered procedure step.", number)
        for text in visible:
            for value in re.findall(r"^Limit:[ \t]*(.*)$", text, flags=re.M):
                if not is_technical_limit(value):
                    add("INVALID_LIMIT_LABEL", "A limit label has no verified type of acceptance criterion.", number)
        if (DRAFT_WATERMARK_BANNER in visible) != bool(expected.watermark):
            add("WATERMARK_MISMATCH", "The saved slide has an incorrect draft watermark.", number)
        try:
            enforce_no_question_rule("\n".join(visible))
        except TraceabilityGateError:
            add("NO_QUESTION_RULE", "The saved slide contains prohibited assessment text.", number)

    actual_evidence = []
    fragments: dict[str, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
    links: dict[str, set[int]] = defaultdict(set)
    primary_ids: dict[str, str] = {}
    changed_audits: set[str] = set()
    for item in expected.shapes:
        audit_lines = {audit for entry in item.audits for audit in entry.splitlines()}
        shape = shapes.get(item.slide, {}).get(item.shape_id)
        if shape is None or not (shape.has_table or shape.has_text_frame):
            add("EDITABLE_CONTENT_MISSING", "A planned editable element is missing.", item.slide)
            changed_audits.update(audit_lines)
            continue
        if shape.name != item.name or _position(shape) != item.position:
            add("CONTENT_POSITION_CHANGED", "A planned content block moved or changed type.", item.slide)
            changed_audits.update(audit_lines)
        actual_evidence.append(ShapeEvidence(deck.slides[item.slide - 1], shape, item.cells))
        actual = tuple(tuple(cell.text for cell in row.cells) for row in shape.table.rows) if (
            shape.has_table
        ) else ((shape.text_frame.text,),)
        for audit_row, cells in zip(item.audits, actual):
            if item.name == "Decision_Table":
                # The original conditional clause crosses two editable cells.
                # Check both cells' exact mapping separately below.
                cells = ("".join(cells[:2]), cells[2])
            row_ids = audit_row.splitlines()
            for audit in row_ids:
                if not audit or audit.startswith("Recap:"):
                    continue
                if audit not in notes[item.slide]:
                    changed_audits.add(audit)
                    continue
                if audit != row_ids[0]:
                    primary_ids[audit] = row_ids[0].split(" | ", 1)[0]
                links[audit].add(item.slide)
                for column, text in enumerate(cells):
                    fragments[audit][column].append(text)
        if item.cells != actual:
            changed_audits.update(audit_lines)

    def includes(audit: str, values: list[str]) -> bool:
        columns = [" ".join("".join(pieces).split()) for pieces in fragments[audit].values()]
        return bool(links[audit]) and audit not in changed_audits and all(
            any(" ".join(value.split()) in column for column in columns) for value in values
        )

    for module in package.modules:
        for req in module.requirements:
            if not req.eligibility.include_in_ppt:
                continue
            citation = f"{req.source.section} | {format_page_citation(req.source)}"
            audit = f"{req.req_id} | {citation}"
            values = requirement_values(req)
            if point := approved_points.get(req.req_id):
                orig_fields = parse_table_fields(req.statement) if req.presentation == "table" else []
                cand_fields = (
                    parse_table_fields(" ".join(point.text))
                    if orig_fields and len(point.text) == 1
                    else []
                )
                if orig_fields and cand_fields and [k for k, _ in orig_fields] == [k for k, _ in cand_fields]:
                    values = [val for _, val in cand_fields if val.strip()]
                elif point.category == "B":
                    values = [*point.text, *values[1:]]
                elif point.category == "A" and values[0] == req.statement:
                    values = [" ".join(point.text), *values[1:]]
            verified = includes(audit, [*values, citation])
            if categories.get(req.req_id) == "A" and any(page > expected.main_slides for page in links[audit]):
                verified = False
                add("ESSENTIAL_CONTENT_IN_SUPPORT", f"Essential requirement {req.req_id} appears in supporting slides.")
            requirements.append(RequirementPlacement(requirement_id=req.req_id, source=citation,
                                                       slides=sorted(links[audit]), verified=verified,
                                                       primary_requirement_id=primary_ids.get(audit)))
            if not verified:
                add("REQUIREMENT_NOT_VERIFIED", f"Requirement {req.req_id} or its citation changed or is missing.")
    for item in package.annexures:
        citation = f"{item.source.section} | {format_page_citation(item.source)}"
        audit = f"Annexure: {item.annexure_id} | {citation}"
        if not includes(audit, [item.annexure_id, item.title, item.purpose, citation]):
            add("ANNEXURE_NOT_VERIFIED", f"Annexure {item.annexure_id} or its citation changed or is missing.")

    layout = validate_layout(deck, actual_evidence, set())
    for issue in layout.issues:
        add(issue.code, issue.element, issue.slide, review=issue.severity == "review"
            and issue.code != "ESTIMATED_TEXT_OVERFLOW")

    if inventory is None or visual_report is None or not inventory.assets:
        add("SOURCE_VISUAL_INVENTORY_UNAVAILABLE", "Confirm source visuals directly against the SOP.", review=True)
    if visual_report is not None:
        placements = {item.asset_id: item for item in visual_report.placements}
        for asset in (inventory.assets if inventory else []):
            placement = placements.get(asset.asset_id)
            number = placement.ppt_slide if placement else None
            matches = [
                shape for shape in shapes.get(number, {}).values() if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
                and sha256(shape.image.blob).hexdigest() == asset.sha256
            ]
            if not placement or placement.status != "verified" or len(matches) != 1:
                add("SOURCE_VISUAL_NOT_VERIFIED", f"Source visual {asset.asset_id} is missing or unresolved.",
                    number, review=not asset.mandatory)
                continue
            source = f"{asset.section} | p. {asset.page}"
            if not any(shape.name == "Chrome: visual citation" and shape.has_text_frame
                       and source in shape.text_frame.text for shape in shapes[number].values()):
                add("VISUAL_CITATION_MISSING", f"Source citation changed for {asset.asset_id}.", number)
            _, issue = verify_placement(matches[0], matches[0].image, deck.slide_width, deck.slide_height)
            if issue:
                add("SOURCE_VISUAL_PLACEMENT", issue, number, review=not asset.mandatory)
            if asset.kind == "annexure" and min(matches[0].width, matches[0].height) < Inches(2.5):
                add("SMALL_FORM_PLACEMENT", f"Use the full-size copy of {asset.asset_id} for form fields.",
                    number, review=True)
        for placement in visual_report.placements:
            if placement.status == "missing":
                add("MANDATORY_VISUAL_MISSING", placement.issue or placement.asset_id)
    for warning in visual_warnings:
        add("VISUAL_WARNING", warning, review=True)
    if any(expected.pictures.values()):
        add("SOURCE_LABEL_READABILITY", "Inspect original visual labels and form fields at display size.", review=True)

    failed = any(issue.severity == "error" for issue in issues)
    return FinalDeckReport(status="failed" if failed else "manual_review_required" if issues else "passed",
                           automated_checks_passed=not failed, slide_count=len(deck.slides),
                           requirements=requirements, issues=issues)
