"""Independent saved-PPTX object and connector validation for the opt-in renderer."""

from hashlib import sha256
from io import BytesIO
from typing import TYPE_CHECKING
from zipfile import BadZipFile

from lxml.etree import XMLSyntaxError
from pptx import Presentation
from pptx.enum.dml import MSO_FILL
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.exc import PackageNotFoundError
from pptx.util import Inches

from src.core.schemas import StrictContractModel
from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder import styles
from src.ppt_builder.teaching_units import TeachingUnitPlan
from src.ppt_builder.visual_deck_layout import BOTTOM, EMU, TOP, Rect, VisualLayoutError, block_height, build_render_plan
from src.ppt_builder.visual_rendering import (
    CARD_FILLS, ORIGINAL_PREFIX, RULE_BOX, _RULE_NAME, color, connector_description, page_chrome, page_notes,
)
from src.ppt_builder.visual_spec import VisualDiagnostic, VisualEvidenceRef, VisualSlideSpec
from src.ppt_builder.visual_technical_references import TABLE_LAYOUT, TABLE_NAME, native_table, saved_table_integrity
from src.ppt_builder.visuals import verify_image, verify_placement
from src.validation.traceability_gate import TraceabilityGateError, enforce_no_question_rule
from src.validation.visual_spec import validate_visual_slide_spec

if TYPE_CHECKING:
    from src.ppt_builder.adaptive_visual_layout import ResolvedVisualPagePlan


class ObjectPlacement(StrictContractModel):
    slide: int
    component_id: str
    native_shape_id: int
    text_shape_ids: tuple[int, ...]
    evidence: tuple[VisualEvidenceRef, ...]
    original_visual_ids: tuple[str, ...]


class OriginalPlacement(StrictContractModel):
    slide: int
    asset_id: str
    native_shape_id: int
    sha256: str
    effective_dpi: float


class ConnectorPlacement(StrictContractModel):
    slide: int
    edge_id: str
    kind: str
    native_shape_id: int
    from_node_id: str
    to_node_id: str
    from_shape_id: int
    to_shape_id: int
    from_site: int
    to_site: int
    evidence: tuple[VisualEvidenceRef, ...]


class VisualPptxReport(StrictContractModel):
    sop_id: str
    pptx_sha256: str
    automated_checks_passed: bool
    validation_status: str = "REVIEW REQUIRED"
    slide_count: int = 0
    diagnostics: tuple[VisualDiagnostic, ...] = ()
    layout_review: tuple[str, ...] = ()
    components: tuple[ObjectPlacement, ...] = ()
    connectors: tuple[ConnectorPlacement, ...] = ()
    originals: tuple[OriginalPlacement, ...] = ()


_GEOMETRY_TOLERANCE = 9144  # PowerPoint's point rounding is below 0.01 inch.


def _at(shape, rect: Rect) -> bool:
    return all(abs(actual - Inches(expected)) <= _GEOMETRY_TOLERANCE for actual, expected in zip(
        (shape.left, shape.top, shape.width, shape.height), (rect.x, rect.y, rect.width, rect.height), strict=True,
    ))


def _hidden(shape) -> bool:
    return any(p.get("hidden") in {"1", "true"} for p in shape._element.xpath("./*/p:cNvPr"))


def _locked(shape) -> bool:
    return any(lock.get(name) in {"1", "true"} for lock in shape._element.xpath(
        "./*/p:cNvSpPr/a:spLocks | ./*/p:cNvCxnSpPr/a:cxnSpLocks"
    ) for name in ("noEditPoints", "noSelect", "noTextEdit"))


def _rgb(actual, expected) -> bool:
    try:
        return actual.rgb == expected
    except (ValueError, AttributeError):
        return False


def _site(shape, index: int) -> tuple[int, int]:
    return {
        0: (shape.left + shape.width // 2, shape.top),
        1: (shape.left, shape.top + shape.height // 2),
        2: (shape.left + shape.width // 2, shape.top + shape.height),
        3: (shape.left + shape.width, shape.top + shape.height // 2),
    }[index]


def _cuts_box(begin: tuple[int, int], end: tuple[int, int], shape) -> bool:
    # Parametric segment clipping against the interior of another native card.
    entry, departure = 0.0, 1.0
    margin = Inches(0.05)
    for a, b, low, high in (
        (begin[0], end[0], shape.left + margin, shape.left + shape.width - margin),
        (begin[1], end[1], shape.top + margin, shape.top + shape.height - margin),
    ):
        if low >= high:
            return False
        if a == b:
            if not low < a < high:
                return False
            continue
        t1, t2 = sorted(((low - a) / (b - a), (high - a) / (b - a)))
        entry, departure = max(entry, t1), min(departure, t2)
        if entry >= departure:
            return False
    return entry < departure


def _style_matches(shape, block) -> bool:
    frame = shape.text_frame
    if frame.auto_size != MSO_AUTO_SIZE.NONE or not frame.word_wrap or any(
        abs(value - Inches(expected)) > _GEOMETRY_TOLERANCE for value, expected in (
            (frame.margin_left, 0.13), (frame.margin_right, 0.13),
            (frame.margin_top, 0.08), (frame.margin_bottom, 0.08),
        )
    ):
        return False
    for paragraph in frame.paragraphs:
        font = paragraph.font
        if (font.size is None or font.size.pt != block.size or font.name != "Arial"
                or bool(font.bold) != block.bold or not _rgb(font.color, color(block.color))):
            return False
        if any(run.font.size is not None or run.font.color.type is not None for run in paragraph.runs):
            return False
    return not shape._element.xpath(".//a:alpha | .//a:rPr/a:noFill | .//a:defRPr/a:noFill")


def validate_visual_powerpoint(
    content: bytes, spec: VisualSlideSpec, plan: TeachingUnitPlan, baseline: TeachingUnitPlan, *,
    inventory: SourceVisualInventory | None = None,
    resolved_plan: "ResolvedVisualPagePlan | None" = None,
) -> VisualPptxReport:
    """Reopen the serialized deck and compare every native object to the verified semantic plan."""
    diagnostics: list[VisualDiagnostic] = []
    review: list[str] = []
    components: list[ObjectPlacement] = []
    connectors: list[ConnectorPlacement] = []
    originals: list[OriginalPlacement] = []
    digest = sha256(content).hexdigest()
    slide_count = 0

    def issue(code: str, message: str, number: int | None = None, item: str | None = None) -> None:
        diagnostics.append(VisualDiagnostic(code=code, message=message,
                                            slide_id=str(number) if number is not None else None, item_id=item))

    def result() -> VisualPptxReport:
        return VisualPptxReport(
            sop_id=spec.sop_id, pptx_sha256=digest, automated_checks_passed=not diagnostics, slide_count=slide_count,
            diagnostics=tuple(diagnostics), layout_review=tuple(review), components=tuple(components),
            connectors=tuple(connectors), originals=tuple(originals),
        )

    checked = validate_visual_slide_spec(spec, plan, baseline, inventory)
    if checked.validated_spec is None or spec.validation_status != "verified":
        diagnostics.extend(checked.diagnostics)
        if spec.validation_status != "verified":
            issue("spec_not_verified", "Only a verified Phase 10B storyboard may be consumed.")
        return result()
    try:
        if resolved_plan is None:
            pages = build_render_plan(spec, inventory)
        else:
            from src.ppt_builder.adaptive_visual_layout import validate_resolved_pages

            pages = validate_resolved_pages(resolved_plan, checked.validated_spec, inventory)
        deck = Presentation(BytesIO(content))
    except (VisualLayoutError, BadZipFile, KeyError, ValueError, OSError, XMLSyntaxError, PackageNotFoundError) as exc:
        issue("pptx_or_layout", f"The saved deck or its verified layout could not be read: {exc}")
        return result()
    slide_count = len(deck.slides)
    if slide_count != len(pages):
        issue("slide_count", "The saved page count changed.")
    if (deck.slide_width, deck.slide_height) != (Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)):
        issue("slide_size", "The PowerPoint canvas differs from the verified layout.")
    if deck.core_properties.subject != spec.review_status:
        issue("review_status", "PowerPoint metadata must retain REVIEW REQUIRED.")
    assets = {a.asset_id: a for a in inventory.assets} if inventory else {}

    for i, (page, slide) in enumerate(zip(pages, deck.slides), 1):
        review.extend(f"Slide {i} · {message}" for message in page.warnings)
        if slide._element.get("show") in {"0", "false"}:
            issue("hidden_slide", "A required teaching slide was hidden.", i)
        notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        if notes != page_notes(page, spec):
            issue("source_notes", "Source evidence, citations or review notes changed.", i)
        names = {s.name: s for s in slide.shapes}
        if len(names) != len(slide.shapes) or len({s.shape_id for s in slide.shapes}) != len(slide.shapes):
            issue("duplicate_object", "Serialized shape names and native IDs must be unique on each slide.", i)
        chrome = page_chrome(page, spec, i, len(pages), full_document=not plan.outside_scope_requirement_ids)
        blocks = {**chrome, **{f"{card.component.component_id}/text/{j}": block for card in page.cards
                               for j, block in enumerate(card.blocks, 1)}}
        expected_order = [
            _RULE_NAME, *chrome, *(card.component.component_id for card in page.cards),
            *(wire.edge.edge_id for wire in page.wires), *(key for key in blocks if key not in chrome),
        ]
        is_table = page.layout == TABLE_LAYOUT
        if is_table:
            expected_order = [_RULE_NAME, *chrome, TABLE_NAME]
        if page.picture:
            expected_order.append(ORIGINAL_PREFIX + page.picture.asset_id)
        expect = set(expected_order)
        if set(names) == expect and list(names) != expected_order:
            issue("object_layer_order", "The native object order changed and could cover teaching text or connectors.", i)
        missing, extra = expect - names.keys(), names.keys() - expect
        for key in sorted(missing):
            issue("object_missing", "A required native visual object is missing.", i, key)
        for key in sorted(extra):
            issue("unsupported_object", "An object or branch is outside the verified page plan.", i, key)
        for shape in slide.shapes:
            if _hidden(shape) or _locked(shape):
                issue("hidden_or_locked", "A required object must remain visible and editable.", i, shape.name)
            if abs(shape.rotation) > 0.01:
                issue("object_rotation", "A rotated object differs from the verified layout.", i, shape.name)
            if (shape.left < -_GEOMETRY_TOLERANCE or shape.top < -_GEOMETRY_TOLERANCE
                    or shape.left + shape.width > deck.slide_width + _GEOMETRY_TOLERANCE
                    or shape.top + shape.height > deck.slide_height + _GEOMETRY_TOLERANCE):
                issue("off_slide", "A required native object extends beyond the slide.", i, shape.name)
        try:
            enforce_no_question_rule("\n".join(
                [s.text_frame.text for s in slide.shapes if s.has_text_frame]
                + [cell.text for s in slide.shapes if s.has_table for cell in s.table.iter_cells()]
            ))
        except TraceabilityGateError as exc:
            issue("no_question", str(exc), i)
        rule = names.get(_RULE_NAME)
        if rule and (rule.shape_type != MSO_SHAPE_TYPE.AUTO_SHAPE or not _at(rule, RULE_BOX)):
            issue("header_rule", "The header rule was moved or replaced.", i, _RULE_NAME)
        for key, block in blocks.items():
            shape = names.get(key)
            if shape is None:
                continue
            if shape.shape_type != MSO_SHAPE_TYPE.TEXT_BOX:
                issue("noneditable_label", "An intended editable label must remain a native PowerPoint textbox.", i, key)
                continue
            if shape.text_frame.text != block.text:
                issue("label_changed", "A required operational, technical, citation or review label changed.", i, key)
            if not _style_matches(shape, block):
                issue("label_style", "Editable text sizing, styling or visibility changed.", i, key)
            if not _at(shape, block.box):
                issue("label_geometry", "The label was moved or resized outside the verified layout.", i, key)
            # block_height includes 0.04 inches of authoring slack above the actual text-frame margins.
            if shape.height / EMU + 0.02 < block_height(block.text, shape.width / EMU, block.size, block.bold) - 0.04:
                issue("text_clipping", "An editable label is too short for its verified wording.", i, key)
        if is_table:
            lookup = {(ref.unit_id, ref.evidence_id): ref.citation for ref in spec.source_references}
            frame = names.get(TABLE_NAME)
            table = native_table(tuple(c.component for c in page.cards), lookup)
            if problem := saved_table_integrity(frame, table, TOP, BOTTOM):
                issue("editable_table_integrity", problem, i, TABLE_NAME)
            else:
                components.extend(ObjectPlacement(
                    slide=i, component_id=c.component.component_id, native_shape_id=frame.shape_id, text_shape_ids=(),
                    evidence=c.component.evidence, original_visual_ids=c.component.original_visual_ids,
                ) for c in page.cards)
            continue
        cards = {}
        for card in page.cards:
            component = card.component
            cid = component.component_id
            shape = names.get(cid)
            if shape is None:
                continue
            if (shape.shape_type != MSO_SHAPE_TYPE.AUTO_SHAPE or shape.auto_shape_type != MSO_AUTO_SHAPE_TYPE.RECTANGLE
                    or not _at(shape, card.box) or shape.fill.type != MSO_FILL.SOLID
                    or not _rgb(shape.fill.fore_color, CARD_FILLS[card.tone])):
                issue("node_geometry_or_type", "The original editable node shape or its geometry changed.", i, cid)
            cards[cid] = shape
            labels = tuple(names[key].shape_id for j in range(1, len(card.blocks) + 1)
                           if (key := f"{cid}/text/{j}") in names)
            components.append(ObjectPlacement(
                slide=i, component_id=cid, native_shape_id=shape.shape_id, text_shape_ids=labels,
                evidence=component.evidence, original_visual_ids=component.original_visual_ids,
            ))
        for wire in page.wires:
            shape = names.get(wire.edge.edge_id)
            start, end = cards.get(wire.start_component), cards.get(wire.end_component)
            if shape is None or start is None or end is None:
                continue
            if shape._element.tag.rsplit("}", 1)[-1] != "cxnSp":
                issue("non_native_connector", "A graph edge must be a native p:cxnSp connector.", i, wire.edge.edge_id)
                continue
            first = shape._element.xpath("./p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn")
            last = shape._element.xpath("./p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn")
            if (len(first) != 1 or len(last) != 1
                    or (first[0].get("id"), first[0].get("idx")) != (str(start.shape_id), str(wire.start_site))
                    or (last[0].get("id"), last[0].get("idx")) != (str(end.shape_id), str(wire.end_site))):
                issue("connector_binding", "The directed connector is detached, redirected or reversed.", i, wire.edge.edge_id)
                continue
            tail = shape._element.xpath("./p:spPr/a:ln/a:tailEnd/@type")
            head = shape._element.xpath("./p:spPr/a:ln/a:headEnd/@type")
            preset = shape._element.xpath("./p:spPr/a:prstGeom/@prst")
            if (tail != ["triangle"] or head not in ([], ["none"]) or preset != ["line"]
                    or shape._element.xpath("./p:nvCxnSpPr/p:cNvPr/@descr") != [connector_description(wire)]):
                issue("connector_direction", "The arrow direction, line type or semantic edge label changed.", i, wire.edge.edge_id)
            stroke = styles.RED if wire.edge.kind == "triggers_response" else styles.TEAL
            if (shape.line.fill.type != MSO_FILL.SOLID or not _rgb(shape.line.color, stroke)
                    or shape._element.xpath("./p:spPr/a:ln//a:alpha | ./p:spPr/a:ln//a:alphaMod")):
                issue("connector_visibility", "A required relationship has an altered or invisible stroke.", i, wire.edge.edge_id)
            begin, finish = (shape.begin_x, shape.begin_y), (shape.end_x, shape.end_y)
            if any(abs(a - b) > _GEOMETRY_TOLERANCE for a, b in zip(
                (*begin, *finish), (*_site(start, wire.start_site), *_site(end, wire.end_site)), strict=True,
            )):
                issue("connector_geometry", "The visible connector ends must coincide with their native attachment points.",
                      i, wire.edge.edge_id)
            if any(_cuts_box(begin, finish, node) for cid, node in cards.items()
                   if cid not in {wire.start_component, wire.end_component}):
                issue("connector_overlap", "The connector crosses an unrelated instructional card.", i, wire.edge.edge_id)
            e = wire.edge
            connectors.append(ConnectorPlacement(
                slide=i, edge_id=e.edge_id, kind=e.kind, native_shape_id=shape.shape_id,
                from_node_id=e.from_node_id, to_node_id=e.to_node_id, from_shape_id=start.shape_id,
                to_shape_id=end.shape_id, from_site=wire.start_site, to_site=wire.end_site, evidence=e.evidence,
            ))
        if page.picture and (pic := names.get(ORIGINAL_PREFIX + page.picture.asset_id)):
            asset = assets[page.picture.asset_id]
            if pic.shape_type != MSO_SHAPE_TYPE.PICTURE or not _at(pic, page.picture.box):
                issue("artwork_type_or_geometry", "The original image is missing or was moved.", i, asset.asset_id)
            elif problem := verify_image(asset, pic.image):
                issue("artwork_integrity", problem, i, asset.asset_id)
            else:
                dpi, problem = verify_placement(pic, pic.image, deck.slide_width, deck.slide_height)
                if problem:
                    issue("artwork_placement", problem, i, asset.asset_id)
                originals.append(OriginalPlacement(
                    slide=i, asset_id=asset.asset_id, native_shape_id=pic.shape_id,
                    sha256=sha256(pic.image.blob).hexdigest(), effective_dpi=dpi,
                ))
    return result()

