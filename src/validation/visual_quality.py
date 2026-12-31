"""Opt-in instruction and visual meaning checks on an already saved visual PPTX."""

from collections import Counter, defaultdict
from io import BytesIO
from math import hypot
import re
from typing import Literal

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.core.schemas import StrictContractModel
from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder.adaptive_visual_layout import ResolvedVisualPagePlan
from src.ppt_builder.teaching_units import TeachingUnitPlan
from src.ppt_builder.visual_spec import VisualComponent, VisualSlideSpec
from src.ppt_builder.visual_technical_references import TABLE_NAME
from src.validation.pptx_render import _normalize
from src.validation.visual_pptx import VisualPptxReport, validate_visual_powerpoint
from src.validation.visual_readability import (
    EMU_PER_POINT, QualityFinding, Severity, TextLabel, box, connector_segment, measure_slide, solid_rgb,
)


class InstructionalSlide(StrictContractModel):
    slide: int
    title: str
    representation: str
    teaching_objectives: tuple[str, ...]
    intended_use: Literal["instruction", "supporting reference", "original source artwork"]
    visible_actions: tuple[str, ...]
    visible_controls: tuple[str, ...]
    responsibilities: tuple[str, ...]
    visible_component_text: dict[str, str]
    source_citations: tuple[str, ...]
    verified_component_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    graph_edge_ids: tuple[str, ...]
    artwork: tuple[dict, ...]
    measurements: dict
    findings: tuple[QualityFinding, ...]


class VisualQualityReport(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    disposition: Literal["REVIEW REQUIRED"] = "REVIEW REQUIRED"
    automated_disposition: Literal["held", "review_required"]
    render_evidence: Literal["libreoffice_pdf", "unavailable"]
    operator_comprehension: Literal["not_assessed"] = "not_assessed"
    fidelity: VisualPptxReport
    slides: tuple[InstructionalSlide, ...]
    findings: tuple[QualityFinding, ...]
    relationships: tuple[dict, ...]


_COMPARISON = re.compile(r"([≤≥<>±])\s*(\d+(?:\.\d+)?)\s*(°\s*[cf]|[a-z]+|%)", re.I)
_CONTROL = {"decision_condition", "condition_response", "technical_parameter", "safety_warning", "checklist_criterion"}


def _key(value: str) -> str:
    return _normalize(value).casefold().strip(". ")


def _contains(text: str, value: str) -> bool:
    return bool(value.strip()) and _key(value) in _key(text)


def _anchors(component: VisualComponent) -> tuple[str, ...]:
    return (component.display_label, *(f.text for f in component.fields),
            *(p.display_value for p in component.parameters), *(p.scope for p in component.parameters))


def _label_groups(slide, components: dict) -> tuple[dict, dict, set[str]]:
    cards = {s.name: s for s in slide.shapes if s.name in components}
    groups = defaultdict(list)
    critical = set()
    for shape in slide.shapes:
        if "/text/" not in shape.name or not shape.has_text_frame:
            continue
        name = shape.name.partition("/text/")[0]
        if component := components.get(name):
            value = shape.text_frame.text
            groups[name].append(shape)
            if component.kind != "process_sequence" and (
                any(_contains(value, a) for a in _anchors(component)) or len(value.split()) >= 5
                or value.lower().startswith("applies to step")
            ):
                critical.add(shape.name)
    return cards, groups, critical


def _comparison_keys(text: str) -> set[tuple[str, str, str]]:
    return {(operator, value, _key(unit)) for operator, value, unit in _COMPARISON.findall(text)}


def _scope_visible(scope: str, text: str, component: VisualComponent, confirmed: dict[str, str]) -> bool:
    if _contains(text, scope):
        return True
    # Multi-parameter source rows project the authoritative row as individually labeled cells.
    row = "; ".join(f"{field.label}: {field.text}" for field in component.fields)
    if row and _key(scope) == _key(row) and all(_contains(text, field.text) for field in component.fields):
        return True
    # An explicit step pointer must resolve to the source-backed scope in a visible same-page action.
    if pointer := re.search(r"Applies to Step (\d+)", text, re.I):
        role = f"STEP {int(pointer[1]):02d}"
        return any(role in label and _contains(label, scope) for label in confirmed.values())
    return "applies during trial monitoring" in text.casefold() and any(
        _contains(label, scope) for label in confirmed.values()
    )


def _component_checks(cards, placed, groups, labels: tuple[TextLabel, ...], flag) -> tuple[dict, dict]:
    visible = {label.name for label in labels if label.visible}
    text = {key: "\n".join(shape.text_frame.text for shape in groups.get(key, ()) if shape.name in visible)
            for key in placed}
    verified = {}
    for key, component in placed.items():
        related = [text[cid] for cid, other in placed.items() if cid != key and any(
            (a.unit_id, a.evidence_id) == (b.unit_id, b.evidence_id)
            for a in component.evidence for b in other.evidence
        )]
        current = text[key]
        okay = bool(current) and key in cards
        if component.kind != "process_sequence" and not _contains(current, component.display_label):
            flag("operational_label_missing", "BLOCKER", "visual_semantics", key,
                 f"The visible {component.kind.replace('_', ' ')} no longer matches its verified label.",
                 "Restore the source-backed wording in the visible card.")
            okay = False
        for field in component.fields:
            if _contains(current, field.text) or (
                component.kind == "condition_response" and any(_contains(sibling, field.text) for sibling in related)
            ) or (field.label.casefold() == "applies to" and _scope_visible(field.text, current, component, text)):
                continue
            flag("technical_scope_missing" if field.label.casefold() in {"scope", "applies to"} else "source_field_missing",
                 "BLOCKER", "visual_semantics", key, f"The verified field '{field.label}' is absent from its visible context.",
                 "Restore the complete field on this slide with its original operational scope.")
            okay = False
        for parameter in component.parameters:
            if not any(_contains(current, value) for value in (parameter.display_value, parameter.source_expression)):
                flag("technical_value_changed", "BLOCKER", "visual_semantics", key,
                     "A visible technical value, unit or comparison operator differs from the source-backed parameter.",
                     "Restore the verified comparison and value in the original operating context.")
                okay = False
            if not _scope_visible(parameter.scope, current, component, text):
                flag("technical_scope_missing", "BLOCKER", "visual_semantics", key,
                     "The technical value has lost its visible applicability scope.",
                     "Add the exact scope or its verified same-slide action pointer.")
                okay = False
        allowed = _comparison_keys("\n".join(_anchors(component)))
        unauthorized = _comparison_keys(current) - allowed
        if unauthorized:
            flag("unsupported_comparison", "BLOCKER", "visual_semantics", key,
                 "The card introduces or repeats a quantitative comparison outside its verified operating scope.",
                 "Remove the conflicting value and keep the independently sourced value and scope.")
            okay = False
        if okay:
            verified[key] = component
    return verified, text


def _gap(a: pymupdf.Rect, b: pymupdf.Rect) -> float:
    return hypot(max(a.x0 - b.x1, b.x0 - a.x1, 0), max(a.y0 - b.y1, b.y0 - a.y1, 0))


def _forward(a: pymupdf.Rect, b: pymupdf.Rect) -> bool:
    xa, ya = (a.x0 + a.x1) / 2, (a.y0 + a.y1) / 2
    xb, yb = (b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2
    return yb >= a.y1 - 1 or (xb > xa and abs(yb - ya) < 0.45 * min(a.height, b.height))


def _cross(first: tuple, second: tuple) -> bool:
    def side(line, x, y):
        return (line[2] - line[0]) * (y - line[1]) - (line[3] - line[1]) * (x - line[0])

    return (side(first, *second[:2]) * side(first, *second[2:]) < -1
            and side(second, *first[:2]) * side(second, *first[2:]) < -1)


def _relationships(slide, number, cards, verified, edges, nodes, native, flag) -> tuple[dict, ...]:
    by_name = {s.name: s for s in slide.shapes}
    result = []
    segments = {}
    for name, shape in by_name.items():
        native_line = shape.shape_type == MSO_SHAPE_TYPE.LINE
        drawn_arrow = shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and "ARROW" in shape.auto_shape_type.name
        if (native_line or drawn_arrow) and name not in edges:
            flag("unsupported_visual_edge", "BLOCKER", "visual_semantics", name,
                 "A visible arrow or line has no verified source relationship.",
                 "Remove the implied transition or use the verified native connector.")
    for edge in edges.values():
        left, right = nodes[edge.from_node_id], nodes[edge.to_node_id]
        shape = by_name.get(edge.edge_id)
        if shape is None and left not in cards and right not in cards:
            continue
        okay = edge.edge_id in native and left in verified and right in verified
        if edge.edge_id not in native:
            flag("native_relationship_missing", "BLOCKER", "visual_semantics", edge.edge_id,
                 "A documented relationship lacks a verified native connector on this slide.",
                 "Restore the connector and attach its arrow to the documented response or step.")
        if shape is not None and shape.shape_type == MSO_SHAPE_TYPE.LINE:
            segments[edge.edge_id] = connector_segment(shape)
        if left in cards and right in cards:
            a, b = box(cards[left]), box(cards[right])
            if not _forward(a, b):
                flag("visual_reading_order_reversed", "BLOCKER", "visual_semantics", edge.edge_id,
                     "The positions read in reverse of the documented source relationship.",
                     "Place the prerequisite or earlier step to the left or above its documented destination.")
                okay = False
            if edge.kind in {"triggers_response", "applies_when"}:
                distance = _gap(a, b)
                others = [box(item) for cid, item in cards.items() if cid != right and cid in verified and (
                    verified[cid].kind == "condition_response" or verified[cid].kind == "decision_condition" and cid != left
                )]
                if distance > 95 or any(_gap(a, other) < distance * 0.6 for other in others):
                    flag("misleading_condition_proximity", "HIGH", "visual_semantics", edge.edge_id,
                         "The linked response is far from its trigger or a different decision card is visually closer.",
                         "Keep the trigger and its own response together with clear arrow and panel spacing.")
                    okay = False
            if edge.kind == "triggers_response":
                rgb = solid_rgb(cards[right])
                if rgb is None or not (rgb[0] > rgb[1] + 3 and rgb[1] > rgb[2] + 3):
                    flag("failure_response_styled_as_normal", "HIGH", "visual_semantics", right,
                         "The triggered response has lost its visible warning treatment.",
                         "Restore the risk panel so the failure response reads as an exception.")
                    okay = False
        result.append({"slide": number, "edge_id": edge.edge_id, "relationship": edge.kind,
                       "from_component_id": left, "to_component_id": right, "native_binding_verified": edge.edge_id in native,
                       "endpoint_labels_verified": left in verified and right in verified,
                       "evidence": [e.model_dump(mode="json") for e in edge.evidence], "visual_association_clear": okay})
    placed = list(segments.items())
    for i, (first, a) in enumerate(placed):
        for second, b in placed[i + 1:]:
            if _cross(a, b):
                flag("ambiguous_connector_crossing", "BLOCKER", "visual_semantics", first,
                     f"Two connectors cross without a supported junction ({second}).",
                     "Route each relationship through a clear gutter with independently readable endpoints.")
                for row in result:
                    if row["edge_id"] in {first, second}:
                        row["visual_association_clear"] = False
    return tuple(result)


def assess_visual_training(
    content: bytes, spec: VisualSlideSpec, plan: TeachingUnitPlan, baseline: TeachingUnitPlan, *,
    inventory: SourceVisualInventory | None = None, resolved_plan: ResolvedVisualPagePlan | None = None,
    rendered_pdf: bytes | None = None,
) -> VisualQualityReport:
    """Reuse the source gate, then measure visual meaning from actual shapes and preview glyphs."""
    fidelity = validate_visual_powerpoint(content, spec, plan, baseline, inventory=inventory, resolved_plan=resolved_plan)
    findings = [QualityFinding(code=item.code, severity="BLOCKER", domain="source_fidelity",
                               slide=int(item.slide_id) if item.slide_id and item.slide_id.isdigit() else None,
                               object_id=item.item_id, message=item.message,
                               correction="Restore the verified source wording, geometry or native object and revalidate.")
                for item in fidelity.diagnostics]
    # Fail closed if no editable slides could be opened or the trusted semantic plan was rejected.
    if not fidelity.slide_count:
        return VisualQualityReport(automated_disposition="held", render_evidence="unavailable", fidelity=fidelity,
                                   slides=(), findings=tuple(findings), relationships=())
    deck = Presentation(BytesIO(content))
    preview = None
    if rendered_pdf:
        try:
            preview = pymupdf.open(stream=rendered_pdf, filetype="pdf")
            if len(preview) != fidelity.slide_count:
                preview.close()
                preview = None
        except (ValueError, RuntimeError):
            preview = None
        if preview is None:
            findings.append(QualityFinding(code="invalid_render_evidence", severity="BLOCKER", domain="readability",
                                           message="The supplied PDF does not match the saved deck's page count or cannot be read.",
                                           correction="Render a fresh review PDF from the exact saved PowerPoint."))
    try:
        return _assess_saved(deck, spec, fidelity, preview, findings)
    finally:
        if preview is not None:
            preview.close()


def _assess_saved(deck, spec: VisualSlideSpec, fidelity: VisualPptxReport, preview, findings) -> VisualQualityReport:
    components = {c.component_id: c for s in spec.slides for c in s.components}
    objectives = {u: s.learning_objective for s in spec.slides for u in s.teaching_unit_ids}
    source = {(r.unit_id, r.evidence_id): r for r in spec.source_references}
    originals = {"Original:" + a.asset_id: a for a in spec.original_visual_references}
    edges = {e.edge_id: e for s in spec.slides for e in s.edges}
    nodes = {n.node_id: n.component_id for s in spec.slides for n in s.nodes}
    native = defaultdict(set)
    for conn in fidelity.connectors:
        native[conn.slide].add(conn.edge_id)
    unreliable_edges = {item.item_id for item in fidelity.diagnostics if item.item_id in edges}
    artwork_checks = {(original.slide, original.asset_id): original for original in fidelity.originals}
    native_tables = defaultdict(list)
    for placed_item in fidelity.components:
        if not placed_item.text_shape_ids:
            native_tables[placed_item.slide].append(placed_item)
    canvas = pymupdf.Rect(0, 0, deck.slide_width / EMU_PER_POINT, deck.slide_height / EMU_PER_POINT)
    slides = []
    relationships = []
    for number, slide in enumerate(deck.slides, 1):
        local = []

        def flag(code: str, severity: Severity, domain, name, message, correction) -> None:
            local.append(QualityFinding(code=code, severity=severity, domain=domain, slide=number,
                                        object_id=name, message=message, correction=correction))

        cards, groups, critical = _label_groups(slide, components)
        shape_names = {s.name: s for s in slide.shapes}
        placed = {key: components[key] for key in dict.fromkeys((*cards, *groups))}
        page = preview[number - 1] if preview is not None else None
        metrics, labels, layout_findings = measure_slide(slide, number, canvas, cards, critical, page)
        local.extend(layout_findings)
        verified, text = _component_checks(cards, placed, groups, labels, flag)
        if native_tables[number] and (frame := shape_names.get(TABLE_NAME)) is not None and frame.has_table:
            table = frame.table
            for row_number, item in enumerate(native_tables[number], 1):
                comp = components[item.component_id]
                content = [table.cell(row_number, j).text for j in range(len(table.columns) - 1)]
                placed[comp.component_id] = verified[comp.component_id] = comp
                text[comp.component_id] = "\n".join(content)
            metrics["body_words"] = sum(len(value.split()) for value in text.values())
            metrics["min_critical_font_pt"] = min(
                p.font.size.pt for row in list(table.rows)[1:] for cell in list(row.cells)[:-1]
                for p in cell.text_frame.paragraphs if p.font.size
            )
            metrics["editable_technical_rows"] = len(native_tables[number])
        blocked_edges = {i.object_id for i in layout_findings if i.code == "connector_crosses_text"}
        local_edges = _relationships(slide, number, cards, verified, edges, nodes, native[number], flag)
        for item in local_edges:
            if item["edge_id"] in blocked_edges or item["edge_id"] in unreliable_edges:
                item["visual_association_clear"] = False
        relationships.extend(local_edges)

        original_info = []
        references = {(e.unit_id, e.evidence_id) for c in placed.values() for e in c.evidence}
        for key, art in originals.items():
            shape = shape_names.get(key)
            if shape is None or shape.shape_type != MSO_SHAPE_TYPE.PICTURE:
                continue
            checked = artwork_checks.get((number, art.asset_id))
            ratio = box(shape).width / canvas.width
            original_info.append({"asset_id": art.asset_id, "caption": art.caption, "source_page": art.source_page,
                                  "source_section": art.source_section, "source_bbox_pt": list(art.bbox),
                                  "sha256_verified": checked is not None and checked.sha256 == art.content_sha256,
                                  "effective_dpi": checked.effective_dpi if checked else None,
                                  "visible_width_fraction": round(ratio, 3),
                                  "display_box_pt": list(box(shape)), "classroom_legibility_assessed": False})
            references.update((ref.unit_id, ref.evidence_id) for ref in art.evidence)
            if ratio < 0.45 and art.kind in {"annexure", "table"}:
                tiny = ratio < 0.25
                flag("original_artwork_tiny" if tiny else "original_artwork_small", "BLOCKER" if tiny else "HIGH",
                     "artwork", art.asset_id,
                     f"The original text-bearing reference occupies {ratio:.0%} of slide width. Fine fields need magnification.",
                     "Use the verified original at zoom or in a handout and review a source-linked enlargement for teaching.")

        repeated = Counter(claim for value in text.values() for claim in _COMPARISON.findall(value))
        concepts = len(references)
        metrics.update({"distinct_evidence_scopes": concepts,
                        "repeated_symbolic_values": {" ".join(key): count for key, count in sorted(repeated.items()) if count > 1},
                        "completeness_reference": "verified source-backed components and visible slide labels",
                        "diagram_nodes": sum(node in cards for node in nodes.values()),
                        "diagram_connectors": len(local_edges)})
        if metrics["body_words"] >= 100 and (concepts >= 3 or metrics["max_wrapped_lines_per_box_estimate"] >= 5):
            flag("dense_teaching_reference", "MEDIUM", "instructional", None,
                 f"{metrics['body_words']} words and {concepts} evidence scopes compete for attention.",
                 "Teach the procedure and response on their focused slides. Review this page as supporting reference.")
        if metrics["repeated_symbolic_values"]:
            flag("repeated_technical_values", "LOW", "instructional", None,
                 "A numeric comparison appears more than once on the same slide.",
                 "Confirm each repetition either emphasizes a control or identifies a separately sourced criterion.")
        if cards and metrics["card_bottom_space_pt"] > canvas.height * 0.25:
            flag("large_empty_region", "LOW", "readability", None,
                 "A large portion of the slide sits below the last instructional card.",
                 "Check whether space separates the diagram from other material or whether balanced placement would help.")
        steps = [(int(match[1]), box(cards[cid])) for cid, value in text.items() if cid in cards
                 and (match := re.search(r"^STEP (\d+)\b", value, re.M))]
        steps.sort(key=lambda item: item[0])
        if len(steps) > 2:
            rects = [rect for _, rect in steps]
            offset = max(rect.y0 for rect in rects) - min(rect.y0 for rect in rects)
            if offset < min(rect.height for rect in rects) / 2:
                gaps = [b.x0 - a.x1 for a, b in zip(rects, rects[1:])]
                if offset > 9 or max(gaps) - min(gaps) > 18:
                    flag("uneven_sequence_rail", "MEDIUM", "readability", None,
                         "A horizontal step rail uses uneven top alignment or gutters.",
                         "Align the action cards while keeping the verified reading order and clear arrow paths.")
        title = shape_names.get("Chrome: visual title")
        layout = shape_names.get("Chrome: layout label")
        if not title or not any(label.name == title.name and label.visible for label in labels):
            flag("teaching_purpose_unlabeled", "HIGH", "instructional", None, "The slide lacks a readable purpose title.",
                 "Restore the verified title and identify the learning purpose of this view.")
        readings = tuple(dict.fromkeys(objectives[u] for u, _ in sorted(references) if u in objectives))
        intended = "original source artwork" if original_info else (
            "instruction" if any(c.placement == "main" for c in placed.values()) else "supporting reference"
        )
        if intended == "instruction" and len(readings) > 1:
            flag("multiple_main_objectives", "HIGH", "instructional", None,
                 "Independent verified teaching objectives share one operational view.",
                 "Keep the source-supported procedural groups visibly separate.")
        findings.extend(local)
        slides.append(InstructionalSlide(
            slide=number, title=title.text_frame.text if title and title.has_text_frame else "",
            representation=layout.text_frame.text.partition("/")[2].strip() if layout and layout.has_text_frame else "",
            intended_use=intended, teaching_objectives=readings,
            visible_actions=tuple(c.display_label for c in verified.values() if c.kind in {"action_step", "documentation_action"}),
            visible_controls=tuple(c.display_label for c in verified.values() if c.kind in _CONTROL),
            responsibilities=tuple(c.display_label for c in verified.values() if c.kind == "responsibility"),
            visible_component_text={key: text[key] for key in verified},
            source_citations=tuple(dict.fromkeys(
                f"{citation.section}, p. {citation.page}"
                + (f"–{citation.page_end}" if citation.page_end else "")
                for key in sorted(references) if key in source for citation in (source[key].citation,)
            )),
            verified_component_ids=tuple(verified), evidence_ids=tuple(f"{u}/{e}" for u, e in sorted(references)),
            graph_edge_ids=tuple(edge["edge_id"] for edge in local_edges), artwork=tuple(original_info), measurements=metrics,
            findings=tuple(i for i in findings if i.slide == number),
        ))
    return VisualQualityReport(
        automated_disposition="held" if any(i.severity in {"BLOCKER", "HIGH"} for i in findings) else "review_required",
        render_evidence="libreoffice_pdf" if preview is not None else "unavailable", fidelity=fidelity,
        slides=tuple(slides), findings=tuple(findings), relationships=tuple(relationships),
    )
