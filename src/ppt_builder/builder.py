"""Build a direct PowerPoint from a validated package and the shared slide planner."""

from __future__ import annotations

from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path
import re
from typing import TYPE_CHECKING

from PIL import Image as PillowImage
from pptx import Presentation
from pptx.parts.image import Image
from pptx.util import Inches

from src.core.config import Settings
from src.core.instructional_evidence import AnnexureCriterion, AnnexureFormSpec
from src.core.requirement_text import is_technical_limit, parse_table_fields
from src.core.schemas import IntermediateJSONPackage, SourceCitation, VisualAsset
from src.core.source_visuals import SourceVisual, SourceVisualInventory
from src.ppt_builder.composition import (
    Instruction, compose_lessons, conditional_parts, display_details, table_fields,
)
from src.ppt_builder.instructional_designer import (
    StoryboardAudit, TeachingPoint, TrainingMode, TrainingSlidePlan, design_training, source_categories,
)
from src.prompt_engine.training_content import SummarizationMode, TrainingContentPackage
from src.ppt_builder.layouts import (
    BODY_HEIGHT, CONTENT_WIDTH, TABLE_HEADER_HEIGHT, TRACK_WIDTH, Layout, Row,
    paginate_rows, row_height, row_word_count, select_layout,
)
from src.ppt_builder.rendering import render_pages, render_visual
from src.ppt_builder.styles import SLIDE_HEIGHT, SLIDE_WIDTH
from src.ppt_builder.validation import LayoutReport, ShapeEvidence, validate_layout
from src.ppt_builder.visuals import (
    MIN_EFFECTIVE_DPI,
    VisualPlacement,
    VisualTraceabilityReport,
    plan_visuals,
    verify_image,
    verify_placement,
)
from src.prompt_engine.compiler import format_page_citation
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.paginator import build_slide_plan
from src.validation.traceability_gate import TraceabilityGateError, enforce_no_question_rule

if TYPE_CHECKING:
    from src.validation.final_pptx import DeckExpectations, FinalDeckReport


PPTX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
TRAINING_WORD_TARGETS = {"concise": 105, "balanced": 120, "comprehensive": 145}
_RESPONSE_BREAK = re.compile(
    r"(?<=[,;]) +(?=(?:and +)?(?:abort|affix|contact|halt|hold|initiate|move|notify|quarantine|record|retain|tag|log)\b)",
    re.I,
)


@dataclass(frozen=True)
class PowerPointResult:
    content: bytes
    slide_count: int
    visual_warnings: tuple[str, ...]
    visual_traceability: VisualTraceabilityReport | None = None
    layout_report: LayoutReport | None = None
    final_validation: FinalDeckReport | None = None
    expectations: DeckExpectations | None = None
    main_slide_count: int = 0
    annexure_criteria: tuple[tuple[AnnexureCriterion, tuple[int, ...]], ...] = ()
    training_plan: TrainingSlidePlan | None = None
    storyboard_audit: StoryboardAudit = StoryboardAudit()
    training_content: TrainingContentPackage | None = None


def _citation(source: SourceCitation) -> str:
    return f"{source.section} | {format_page_citation(source)}"


def _requirement_row(instruction: Instruction, layout: Layout, step: int | None,
                     point: TeachingPoint | None = None) -> Row:
    req = instruction.primary
    label = f"{step}. {req.group_label}" if step is not None else req.group_label
    boundary = conditional_parts(req.statement)
    sections = point.sections if point else ()
    statement = "\n".join(section.text for section in sections) if sections else (
        "\n".join(point.text) if point else req.statement
    )
    content = f"{label}\n{statement}"
    details = display_details(req)
    source = _citation(req.source)
    if layout.kind == "roles":
        cells = (label, "\n".join((statement, *details, f"Source: {source}")))
    elif layout.kind == "decision":
        if boundary is None:
            raise TraceabilityGateError("A planned source decision has no explicit response boundary.")
        condition, response = boundary
        if tuple(part.kind for part in sections) == ("condition", "response"):
            condition, response = sections[0].text + " ", sections[1].text
            if len(response.split()) > 26:
                response = _RESPONSE_BREAK.sub("\n", response)
        cells = (condition, "\n".join((response, *details)), source)
    elif layout.kind == "table":
        fields = (
            parse_table_fields(" ".join(point.text))
            if point and len(point.text) == 1 and parse_table_fields(" ".join(point.text))
            else None
        ) or table_fields(req)
        orig_fields = table_fields(req)
        if not orig_fields or [k for k, _ in fields] != [k for k, _ in orig_fields]:
            fields = orig_fields
        if len(fields) == 2:
            cells = (fields[0][1], "\n".join((fields[1][1], *details)), source)
        else:
            aliases = {
                "required frequency": "Frequency",
                "permitted grace window / acceptance limit": "Grace / acceptance",
                "mandatory quantitative limit": "Acceptance",
                "applicable material / zone": "Applies to",
            } if point else {}
            criteria = fields[1][1] if len(fields) == 3 else "\n".join(
                f"{aliases.get(name.casefold(), name)}: {value}" for name, value in fields[1:-1]
            )
            cells = (fields[0][1], "\n".join((criteria, *details)), fields[-1][1], source)
    else:
        if layout.kind in {"procedure", "flow"} and boundary and statement == req.statement:
            content = f"{label}\n{boundary[0].rstrip()}\n{boundary[1]}"
        if layout.kind == "safety":
            if re.search(r"\b(?:never|must not|do not|shall not)\b", req.statement, re.I):
                content = f"Prohibition · {content}"
            elif any(section.kind == "condition" for section in sections) or (
                not sections and re.search(r"\b(?:before|prior to|until)\b", req.statement, re.I)
            ):
                content = f"Prerequisite · {content}"
        cells = ("\n".join((content, *details, f"Source: {source}")),)
    audit = "\n".join(f"{item.req_id} | {_citation(item.source)}" for item in (req, *instruction.aliases))
    highlights = tuple(value for value in req.verbatim_limits if is_technical_limit(value))
    if layout.kind in {"procedure", "flow"} and boundary:
        highlights = (boundary[0].rstrip(), *highlights)
    bullets = tuple(range(1, len(point.text) + 1)) if (
        point and len(point.text) > 1 and layout.kind in {"procedure", "flow", "checklist"}
    ) else ()
    row = Row(cells, audit, emphasis=True, highlights=highlights, bullet_lines=bullets)
    for criterion in instruction.criteria:
        extra_highlights = (criterion.criterion,) if is_technical_limit(criterion.criterion) else ()
        candidate = replace(row, cells=(f"{row.cells[0]}\n{criterion.display}",),
                            highlights=(*row.highlights, *extra_highlights))
        if row_height(candidate, layout) <= BODY_HEIGHT:
            row = candidate
    return row


def _load_image(asset: VisualAsset | SourceVisual, asset_root: Path | None) -> tuple[Image | None, str]:
    if not asset.file_ref:
        return None, "No image file was recorded in the package."
    if asset_root is None:
        return None, "No local visual asset directory was configured."
    try:
        reference = Path(asset.file_ref)
        root = asset_root.resolve()
        paths = [reference] if reference.is_absolute() else [root / reference, reference]
        for candidate in paths:
            path = candidate.resolve()
            if not path.is_relative_to(root) or not path.is_file():
                continue
            with path.open("rb") as stream:
                image = Image.from_file(stream)
            # Resolve metadata before embedding so unsupported formats become reportable warnings.
            _ = image.ext
            if min(image.size) > 0:
                return image, ""
        return None, "Image file is missing or outside the configured visual asset directory."
    except (OSError, ValueError, RuntimeError, SyntaxError, PillowImage.DecompressionBombError):
        return None, "Image file could not be read or is unsupported by PowerPoint."


def build_powerpoint(
    package: IntermediateJSONPackage,
    settings: Settings,
    *,
    asset_root: Path | None = None,
    visual_inventory: SourceVisualInventory | None = None,
    annexure_criteria: tuple[AnnexureCriterion, ...] = (),
    annexure_forms: tuple[AnnexureFormSpec, ...] = (),
    training_mode: TrainingMode | None = None,
    ai_storyboard: bool = False,
    summarization_mode: SummarizationMode | None = None,
    training_content: TrainingContentPackage | None = None,
) -> PowerPointResult:
    """Render a standalone PPTX without invoking PDF parsing or a generator API."""
    eligibility = evaluate_eligibility(package, settings)
    plan = build_slide_plan(package, eligibility, max_requirements_per_slide=settings.max_requirements_per_slide)
    visual_targets = plan_visuals(package, plan, visual_inventory) if visual_inventory is not None else []
    deck = Presentation()
    deck.slide_width = Inches(SLIDE_WIDTH)
    deck.slide_height = Inches(SLIDE_HEIGHT)
    meta = package.document_metadata
    review = package.review_status
    watermark = plan.watermark_banner
    deck.core_properties.title = meta.title
    deck.core_properties.subject = f"{meta.sop_id} | Version {meta.version}"
    evidence: list[ShapeEvidence] = []
    categories = source_categories(package) if training_mode else {}
    lessons = compose_lessons(eligibility, annexure_criteria,
                              essential_ids=frozenset(key for key, value in categories.items() if value == "A"))
    if training_mode is not None:
        training_plan, storyboard_audit, resolved_tc = design_training(
            package, lessons, settings, mode=training_mode, use_ai=ai_storyboard,
            training_content=training_content, summarization_mode=summarization_mode,
            return_training_content=True,
        )
    else:
        training_plan, storyboard_audit, resolved_tc = None, StoryboardAudit(), None
    planned_lessons = list(zip(lessons, training_plan.topics if training_plan else [None] * len(lessons), strict=True))
    compact = training_mode in {"concise", "balanced"}
    taught_criteria: set[AnnexureCriterion] = set()

    def render(title: str, layout: Layout, rows: list[Row], *, section_start: bool = False,
               lead_in: Row | None = None) -> None:
        text = "\n".join([title, *(cell for row in rows for cell in row.cells), *(lead_in.cells if lead_in else ())])
        enforce_no_question_rule(text)
        evidence.extend(render_pages(deck, title, layout, rows, watermark, section_start=section_start, lead_in=lead_in))

    visual_warnings: list[str] = []
    placements: list[VisualPlacement] = []
    displayed_digests: set[str] = set()
    annexure_titles = {item.annexure_id: item.title for item in package.annexures}

    def render_source_visuals() -> None:
        for target in visual_targets:
            asset = target.asset
            title = f"{asset.asset_id} — {asset.caption} | {asset.section} | p. {asset.page}"
            issue = target.issue
            actual_slide = None
            dpi = None
            if issue is None and asset.needs_review:
                issue = "Source visual boundary requires review."
            if issue is None:
                image, reason = _load_image(asset, asset_root)
                issue = verify_image(asset, image) if image else reason
                if image is not None and issue is None:
                    enforce_no_question_rule(title)
                    caption = next((annexure_titles[key] for key in asset.annexure_ids if key in annexure_titles),
                                   asset.caption) if asset.kind == "annexure" else asset.caption
                    checklist = tuple(criterion.display for criterion in annexure_criteria
                                      if criterion in taught_criteria and criterion.page == asset.page
                                      and criterion.annexure_id in asset.annexure_ids)
                    picture = render_visual(
                        deck, caption, image.blob, image.size, watermark,
                        minimum_dpi=MIN_EFFECTIVE_DPI,
                        source=f"{asset.asset_id}  |  {asset.section} | p. {asset.page}",
                        label="Original annexure form" if asset.kind == "annexure" else "Source visual",
                        full_form=asset.kind == "annexure",
                        checklist=checklist if asset.kind == "annexure" else (),
                    )
                    visual_slide = deck.slides[-1]
                    evidence.extend(ShapeEvidence(visual_slide, shape, ((shape.text_frame.text,),))
                                    for shape in visual_slide.shapes if shape.name == "Annexure teaching detail")
                    actual_slide = len(deck.slides)
                    displayed_digests.add(image.sha1)
                    dpi, issue = verify_placement(picture, image, deck.slide_width, deck.slide_height)
            if issue:
                visual_warnings.append(f"{title}\n{issue}")
            placements.append(VisualPlacement(
                asset_id=asset.asset_id, source_page=asset.page, source_section=asset.section,
                kind=asset.kind, planned_slide=target.planned_slide, ppt_slide=actual_slide,
                mandatory=asset.mandatory, effective_dpi=dpi, issue=issue,
                status="review_required" if asset.needs_review else ("failed" if issue else "verified"),
            ))

    visual_status = (
        "See the source visual slides and any visual asset notices."
        if any(req.visual_asset_ids for slide in plan.module_slides for req in slide.requirements)
        else "No visual assets are referenced by the eligible requirements."
    )
    if visual_inventory is not None:
        visual_status = (
            "Original SOP visuals are tracked in the source visual report."
            if visual_inventory.assets else "The source visual inventory is empty."
        )
    elif not package.visual_asset_manifest:
        visual_status = "No visual assets were supplied in the Intermediate JSON manifest."
    cover_layout = Layout("Title and document control  /  Training deck: REVIEW REQUIRED", kind="title")
    display_category = (
        package.classification.category_name
        if package.classification.category_name and package.classification.category_name != "Manufacturing and Laboratory"
        else (
            package.classification.subcategory_name
            if package.classification.confidence >= 0.7
            else "General / Cross-Functional (Review Recommended)"
        )
    )
    cover_rows = [
            Row((meta.title,), font_size=32),
            Row((f"SOP ID: {meta.sop_id}\nVersion: {meta.version}\nDepartment: {meta.department}\nCategory: {display_category}",)),
            Row((
                f"Effective date: {meta.effective_date or 'Unassigned'}\n"
                f"Source SOP approval status: {review.approval_status}\n"
                f"Source SOP approved by: {', '.join(review.approved_by) or 'Unlisted'}\n"
                f"Source SOP approval date: {review.approval_date or 'Unassigned'}",
            )),
            Row((f"Source document: {meta.source_filename} ({meta.total_pages} pages)\n{visual_status}",)),
    ]

    outcomes = {
        "roles": "Identify who performs and verifies the work.",
        "readiness": "Complete the required readiness checks.",
        "procedure": "Follow the approved sequence and its conditions.",
        "parameter_table": "Apply the documented acceptance criteria and responses.",
        "records": "Record the work and use the cited source forms where applicable.",
    }
    objectives = [Row((value,)) for kind, value in outcomes.items() if any(item.kind == kind for item in lessons)]
    if training_plan:
        preferred = ("procedure", "safety", "parameters", "parameter_table", "decision", "records", "readiness", "scope")
        selected = list(dict.fromkeys(topic.learning_objective for kind in preferred for topic in training_plan.topics
                                      if topic.kind == kind and topic.placement == "main"))
        objectives = [Row((value,)) for value in selected]
    orientation = None
    if compact and objectives:
        count = 1 if training_mode == "concise" else 2
        orientation = Row(("Learning objectives\n" + "\n".join(row.cells[0] for row in objectives[:count]),),
                          emphasis=True)
        compact_cover = cover_rows.copy()
        compact_cover[1] = Row((cover_rows[1].cells[0].replace("\n", "  |  "),))
        control_lines = cover_rows[2].cells[0].split("\n")
        compact_cover[2] = Row(("  |  ".join(control_lines[:2]) + "\n" + "\n".join(control_lines[2:]),))
        if len(paginate_rows([*compact_cover, orientation], cover_layout)) == 1:
            cover_rows = [*compact_cover, orientation]
            orientation = None
    render("SOP training", cover_layout, cover_rows)
    if not compact and objectives:
        render("Learning objectives", Layout("Training objectives"), objectives)

    asset_ids: dict[str, None] = {}
    main_lessons = [(lesson, topic) for lesson, topic in planned_lessons
                    if (topic.placement == "main" if topic else lesson.kind not in {"definitions", "references"})]
    recap_text = [
        text for kind, text in (
            ("readiness", "Before work, verify readiness and required controls."),
            ("procedure", "During work, follow the sequence and its conditions."),
            ("parameter_table", "Use the cited acceptance criteria and required responses."),
            ("records", "At closeout, complete the required records."),
        )
        if any(item.kind == kind for item, _ in main_lessons)
    ]
    recap = ([Row(("Practical recap\n" + " ".join(recap_text),), emphasis=True)] if recap_text and not compact else [])
    procedure_step = 0
    pending_intro: tuple[str, Layout, Row] | None = None
    for index, (lesson, topic) in enumerate(main_lessons):
        layout = replace(select_layout(lesson), max_rows=min(5, settings.max_requirements_per_slide),
                         word_target=TRAINING_WORD_TARGETS[training_mode] if training_mode else None)
        if topic and topic.layout == "procedure" and layout.kind == "flow":
            layout = replace(layout, kind="procedure", widths=(CONTENT_WIDTH - TRACK_WIDTH,), gap=0.18)
        title = topic.title if topic else lesson.title
        rows = []
        for offset, entry in enumerate(lesson.entries):
            step = offset + 1 + (procedure_step if lesson.kind == "procedure" else 0)
            row = _requirement_row(entry, layout, step if lesson.kind in {"readiness", "procedure"} else None,
                                   topic.teaching_points[offset] if topic else None)
            rows.append(row)
            taught_criteria.update(criterion for criterion in entry.criteria if criterion.display in row.cells[0])
            for req in (entry.primary, *entry.aliases):
                asset_ids.update(dict.fromkeys(req.visual_asset_ids))
        if lesson.kind == "procedure":
            procedure_step += len(lesson.entries)
        if orientation is not None and index == 0:
            if not layout.headers and lesson.kind in {"scope", "equipment"} and len(
                paginate_rows([orientation, *rows], layout, title_words=len(title.split()))
            ) == len(paginate_rows(rows, layout, title_words=len(title.split()))):
                rows.insert(0, orientation)
            elif training_mode != "concise":
                render("Learning objectives", Layout("Training objectives"), [orientation])
        if recap and index == len(main_lessons) - 1 and lesson.kind == "records":
            if len(paginate_rows([*rows, *recap], layout, title_words=len(title.split()))) == len(
                paginate_rows(rows, layout, title_words=len(title.split()))
            ):
                rows.extend(recap)
                recap = []
        if compact and lesson.kind in {"parameters", "equipment"} and len(rows) == 1 and index + 1 < len(main_lessons) and (
            main_lessons[index + 1][0].kind == f"{lesson.kind.removesuffix('s')}_table"
        ):
            pending_intro = title, layout, rows[0]
            continue
        lead_in = None
        if pending_intro is not None:
            intro_title, intro_layout, intro = pending_intro
            reserve = row_height(intro, Layout("Acceptance introduction")) + 0.14
            title_words = len(title.split())
            intro_words = row_word_count(intro)
            first_row_words = row_word_count(rows[0]) + title_words + sum(len(h.split()) for h in layout.headers)
            if (layout.max_rows >= 2 and reserve + TABLE_HEADER_HEIGHT + row_height(rows[0], layout) <= BODY_HEIGHT
                    and first_row_words + intro_words <= layout.word_target
                    and len(paginate_rows(rows, layout, first_page_reserve=reserve, first_page_rows=1,
                                          first_page_words=intro_words, title_words=title_words))
                    == len(paginate_rows(rows, layout, title_words=title_words))):
                lead_in = intro
            else:
                render(intro_title, intro_layout, [intro], section_start=True)
            pending_intro = None
        render(title, layout, rows, section_start=True, lead_in=lead_in)
    if recap:
        render("Before, during and after the work", Layout("Practical recap"), recap)
    main_slide_count = len(deck.slides)

    for lesson, topic in planned_lessons:
        if topic.placement == "supporting" if topic else lesson.kind in {"definitions", "references"}:
            layout = select_layout(lesson)
            render(topic.title if topic else lesson.title, layout, [
                _requirement_row(entry, layout, None, topic.teaching_points[index] if topic else None)
                for index, entry in enumerate(lesson.entries)
            ])
            for entry in lesson.entries:
                for req in (entry.primary, *entry.aliases):
                    asset_ids.update(dict.fromkeys(req.visual_asset_ids))

    forms_by_id = {form.annexure_id.upper(): form for form in annexure_forms}
    for slide in plan.annexure_slides:
        rows = []
        for item in slide.annexures:
            form = forms_by_id.get(item.annexure_id.upper())
            if form is None:
                rows.append(
                    Row((f"{item.annexure_id} — {item.title}\n{item.purpose}\nSource: {_citation(item.source)}",),
                        f"Annexure: {item.annexure_id} | {_citation(item.source)}", emphasis=True)
                )
            else:
                meta_lines = [
                    f"{form.annexure_id} — {form.title} ({form.form_kind.replace('_', ' ')})",
                    f"Purpose: {form.purpose}",
                ]
                if form.header_fields:
                    meta_lines.append("Header fields: " + " | ".join(form.header_fields[:6]))
                if form.recording_rules:
                    meta_lines.append("Recording rules: " + " ".join(form.recording_rules[:2]))
                meta_lines.append(f"Source: {_citation(item.source)}")
                rows.append(
                    Row(("\n".join(meta_lines),),
                        f"Annexure: {item.annexure_id} | {_citation(item.source)}", emphasis=True)
                )
        render(slide.slide_title, Layout("Annexures and reference forms"), rows)
        for item in slide.annexures:
            form = forms_by_id.get(item.annexure_id.upper())
            if form is None or not form.column_headings:
                continue
            max_cols = min(len(form.column_headings), 7)
            col_headers = form.column_headings[:max_cols]
            # Proportional widths so long merged form headers wrap within header height.
            weights = [max(len(h), 14) for h in col_headers]
            total_w = sum(weights)
            widths = tuple(CONTENT_WIDTH * (w / total_w) for w in weights)
            blank_layout = Layout(
                f"Blank form template — {form.annexure_id} | {form.section} | p. {form.page}",
                kind="table",
                headers=col_headers,
                widths=widths,
                max_rows=5,
                font_size=11,
            )
            if form.criteria_rows:
                crit_rows = []
                for crit_row in form.criteria_rows:
                    cells = []
                    for col in col_headers:
                        cl = col.casefold()
                        if re.search(r"\bstep\b|^#$", cl):
                            cells.append(str(crit_row.row))
                        elif re.search(r"\b(?:activity|task|check|inspection)\b", cl) and not re.search(r"\bcriteria|result|status\b", cl):
                            cells.append(crit_row.activity)
                        elif re.search(r"\bcriteri", cl):
                            cells.append(crit_row.criterion)
                        else:
                            cells.append("")
                    crit_rows.append(
                        Row(tuple(cells), f"Annexure: {form.annexure_id} Row {crit_row.row} | p. {crit_row.page}")
                    )
                _start_s = len(deck.slides)
                render(f"{form.annexure_id}: Blank Form Structure & Acceptance Criteria", blank_layout, crit_rows)
                for _sl in list(deck.slides)[_start_s:]:
                    for _sh in _sl.shapes:
                        if _sh.has_table and _sh.name == "Technical_Table":
                            _sh.name = "Annexure_Form_Table"
            else:
                empty_row = Row(tuple(["________"] * max_cols), f"Annexure: {form.annexure_id} blank template | p. {form.page}")
                _start_s = len(deck.slides)
                render(f"{form.annexure_id}: Blank Form Template Structure", blank_layout, [empty_row, empty_row])
                for _sl in list(deck.slides)[_start_s:]:
                    for _sh in _sl.shapes:
                        if _sh.has_table and _sh.name == "Technical_Table":
                            _sh.name = "Annexure_Form_Table"
            if form.example_rows:
                ex_layout = Layout(
                    f"{form.example_label} — {form.annexure_id} | p. {form.page}",
                    kind="table",
                    headers=col_headers,
                    widths=widths,
                    max_rows=4,
                    font_size=11,
                )
                ex_rows = [
                    Row(
                        tuple(er[:max_cols]),
                        f"Training Example: {form.annexure_id} | {form.example_label}",
                    )
                    for er in form.example_rows
                ]
                _start_s = len(deck.slides)
                render(f"{form.annexure_id}: {form.example_label}", ex_layout, ex_rows)
                for _sl in list(deck.slides)[_start_s:]:
                    for _sh in _sl.shapes:
                        if _sh.has_table and _sh.name == "Technical_Table":
                            _sh.name = "Training_Example_Table"
    render_source_visuals()
    if visual_inventory is not None:
        inventoried_forms = {
            (annexure_id, asset.page)
            for asset in visual_inventory.assets if asset.kind == "annexure"
            for annexure_id in asset.annexure_ids
        }
        for slide in plan.annexure_slides:
            for item in slide.annexures:
                source = item.source
                for page in range(source.page, (source.page_end or source.page) + 1):
                    if (item.annexure_id, page) in inventoried_forms:
                        continue
                    issue = f"Original form {item.annexure_id} was not inventoried on p. {page}."
                    visual_warnings.append(issue)
                    placements.append(VisualPlacement(
                        asset_id=f"UNMAPPED-{item.annexure_id}-P{page}",
                        source_page=page, source_section=source.section, kind="annexure",
                        planned_slide=slide.slide_number, status="missing",
                        mandatory=True, issue=issue,
                    ))
    assets = {asset.asset_id: asset for asset in package.visual_asset_manifest}
    for asset_id in asset_ids:
        asset = assets[asset_id]
        title = f"{asset_id} — {asset.caption} | {_citation(asset.source)}"
        enforce_no_question_rule(title)
        image, reason = _load_image(asset, asset_root)
        if image is None:
            visual_warnings.append(f"{title}\n{reason}")
        elif image.sha1 not in displayed_digests:
            render_visual(
                deck, asset.caption, image.blob, image.size, watermark,
                source=f"{asset_id}  |  {_citation(asset.source)}",
            )
    if visual_warnings:
        render(
            "Unavailable visual assets", Layout("Source visual references"),
            [Row((warning,)) for warning in visual_warnings],
        )

    expected_audit_refs = {
        f"{req.req_id} | {_citation(req.source)}"
        for requirements in eligibility.eligible_requirements_by_module.values() for req in requirements
    }
    layout_report = validate_layout(deck, evidence, expected_audit_refs)
    content_failures = [
        issue for issue in layout_report.issues
        if issue.code in {"CONTENT_OR_TABLE_MAPPING", "MISSING_REQUIREMENT_AUDIT"}
    ]
    if content_failures:
        raise TraceabilityGateError("Direct PPTX content validation failed: " + content_failures[0].element)
    output = BytesIO()
    deck.save(output)
    report = None
    if visual_inventory is not None:
        verified = bool(placements) and all(
            not item.mandatory or item.status == "verified" for item in placements
        )
        report = VisualTraceabilityReport(
            sop_id=meta.sop_id, source_sha256=meta.source_sha256, validated=verified,
            status="empty_inventory" if not visual_inventory.assets else ("verified" if verified else "unresolved"),
            placements=placements,
        )
    from src.validation.final_pptx import capture_deck_expectations, validate_saved_deck

    content = output.getvalue()
    expected = capture_deck_expectations(deck, evidence, watermark, training_plan=training_plan,
                                         main_slides=main_slide_count)
    final = validate_saved_deck(
        content, package, expected, inventory=visual_inventory,
        visual_report=report, visual_warnings=tuple(visual_warnings),
    )
    placements = tuple((criterion, tuple(sorted({
        shape.slide for shape in expected.shapes
        if any(criterion.display in cell for row in shape.cells for cell in row)
    }))) for criterion in annexure_criteria)
    return PowerPointResult(content, len(deck.slides), tuple(visual_warnings), report,
                            layout_report, final, expected, main_slide_count, placements, training_plan, storyboard_audit, resolved_tc)


def generate_pptx(
    package: IntermediateJSONPackage,
    output_path: Path,
    settings: Settings,
    *,
    asset_root: Path | None = None,
    visual_inventory: SourceVisualInventory | None = None,
) -> PowerPointResult:
    """Write a validated package to a PowerPoint file and return its build report."""
    result = build_powerpoint(package, settings, asset_root=asset_root, visual_inventory=visual_inventory)
    output_path.write_bytes(result.content)
    return result
