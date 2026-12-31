"""Bounded physical layouts for validated semantic PowerPoint storyboards."""

from dataclasses import dataclass, replace
from typing import Literal

from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder.layouts import line_count, line_height, row_height
from src.ppt_builder.styles import LEFT, SLIDE_WIDTH
from src.ppt_builder.visual_spec import VisualComponent, VisualEdge, VisualSlide, VisualSlideSpec
from src.ppt_builder.visual_technical_references import TABLE_LAYOUT, native_table

TOP, BOTTOM = 1.57, 6.77
WIDTH = SLIDE_WIDTH - 2 * LEFT
GAP = 0.25
EMU = 914400


class VisualLayoutError(ValueError):
    """An intact verified visual group cannot fit in a supported layout."""


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class Block:
    text: str
    box: Rect
    size: int
    color: str
    bold: bool = False


@dataclass(frozen=True)
class Card:
    component: VisualComponent
    box: Rect
    blocks: tuple[Block, ...]
    tone: str


@dataclass(frozen=True)
class Wire:
    edge: VisualEdge
    start_component: str
    end_component: str
    start_site: int
    end_site: int


@dataclass(frozen=True)
class PicturePlan:
    asset_id: str
    box: Rect


@dataclass(frozen=True)
class Page:
    section_id: str
    title: str
    layout: str
    placement: Literal["main", "supporting"]
    cards: tuple[Card, ...] = ()
    wires: tuple[Wire, ...] = ()
    picture: PicturePlan | None = None
    warnings: tuple[str, ...] = ()


_ROLES = {
    "action_step": "ACTION", "process_sequence": "DOCUMENTED SEQUENCE", "decision_condition": "CONDITION",
    "condition_response": "REQUIRED RESPONSE", "technical_parameter": "TECHNICAL CRITERION",
    "safety_warning": "EQUIPMENT STATUS", "responsibility": "RESPONSIBILITY",
    "checklist_criterion": "ORIGINAL CHECKLIST", "documentation_action": "DOCUMENTATION",
    "source_reference": "SOURCE REFERENCE",
}


def block_height(text: str, width: float, size: int, bold: bool = False) -> float:
    return line_count(text, width, size, bold) * line_height(size) + 0.20


def _clean(text: str) -> str:
    return " ".join(text.casefold().strip(". ").split())


def _card(
    component: VisualComponent, box: Rect, *, role: str | None = None, hero: bool = False,
    sibling_labels: frozenset[str] = frozenset(), compact: bool = False, scope_pointer: str | None = None,
) -> Card:
    tone = "risk" if component.kind in {"condition_response", "safety_warning"} else (
        "condition" if component.kind == "decision_condition" else (
            "reference" if component.placement == "supporting" else "standard"
        )
    )
    color = "RED" if tone == "risk" else "TEAL"
    v = component.parameters
    true_hero = hero and len(v) == 1
    label = component.display_label
    annexure_label = next((f.label for f in component.fields if f.label.startswith("Original annexure · ")), None)
    direct_instruction = any(f.label == "Source instruction" for f in component.fields)
    badges = role or (annexure_label.upper() if annexure_label else _ROLES[component.kind])
    value_callout = compact and true_hero and _clean(label) == _clean(v[0].display_value)
    content: list[tuple[str, int, str, bool]] = ([] if direct_instruction or value_callout and not scope_pointer
                                                else [(badges, 11, color, True)])
    if true_hero:
        if _clean(label) != _clean(v[0].display_value):
            content.append((label, 20 if compact else 23, "NAVY", True))
        content.append((v[0].display_value, 34 if compact else 48, "TEAL" if tone != "condition" else "NAVY", True))
    else:
        title_size = 18 if compact else 22
        content.append((label, title_size, "RED" if direct_instruction and tone == "risk" else "NAVY", True))
        if component.kind == "technical_parameter" and v:
            content.append(("    •    ".join(p.display_value for p in v), 22, "TEAL", True))
    field_values = set()
    source_table_scope = _clean("; ".join(f"{item.label}: {item.text}" for item in component.fields))
    for field in component.fields:
        if (_clean(field.text) == _clean(label) or _clean(field.text) in sibling_labels
                or scope_pointer and true_hero and _clean(field.text) == _clean(v[0].scope)):
            continue
        value = field.text
        if field.label == "Source-approved alternatives":
            value = value.replace(", ", ",\n")
        field_values.add(_clean(field.text))
        if not value_callout and field.label not in {annexure_label, "Source instruction"}:
            content.append((field.label, 11, color, True))
        content.append((value, 16 if compact else 18, "INK", False))
    if scope_pointer:
        content.append((scope_pointer, 16, "INK", True))
    elif true_hero and _clean(v[0].scope) not in field_values | {_clean(label), source_table_scope}:
        content.extend((("APPLIES TO", 11, "TEAL", True), (v[0].scope, 17, "INK", False)))
    # Parameter metadata on an action or condition is kept with its exact operational label.
    # Technical rows carry their scope, criteria and response in the verified editable fields.
    blocks = []
    y = box.y + 0.13
    text_width = box.width - 0.20
    for text, size, text_color, bold in content:
        height = block_height(text, text_width, size, bold)
        blocks.append(Block(text, Rect(box.x + 0.10, y, text_width, height), size, text_color, bold))
        # Small label boxes and the following content share only unused text-box padding.
        y += height - 0.09
    needed = y - box.y + 0.19
    if needed > box.height + 0.001:
        raise VisualLayoutError(f"Intact component {component.component_id} needs {needed:.2f} inches in {box.height:.2f}.")
    return Card(component, box, tuple(blocks), tone)


def _minimum_height(component: VisualComponent, width: float, *, compact: bool, hero: bool) -> float:
    trial = _card(component, Rect(0, 0, width, 100), compact=compact, hero=hero)
    return trial.blocks[-1].box.y + trial.blocks[-1].box.height + 0.10


def _support_cards(items: list[VisualComponent], y: float, end: float = BOTTOM) -> tuple[Card, ...]:
    if not items:
        return ()
    count = len(items)
    if count > 2:
        raise VisualLayoutError("A supporting row has at most two intact cards.")
    width = (WIDTH - GAP * (count - 1)) / count
    return tuple(_card(item, Rect(LEFT + i * (width + GAP), y, width, end - y),
                       compact=True, hero=item.kind == "technical_parameter") for i, item in enumerate(items))


def _sequence_marker(group: VisualComponent, title: str, y: float) -> Card:
    # The sequence's full label is already the slide title. The marker gives
    # the native object its own identity and identifies its member cards.
    box = Rect(LEFT, y, WIDTH, 0.37)
    return Card(group, box, (Block("DOCUMENTED SEQUENCE" if group.display_label == title else group.display_label,
                                  box, 11, "TEAL", True),), "marker")


def _components_for_graph(slide: VisualSlide) -> list[tuple[list[VisualComponent], list[VisualEdge]]]:
    """Group connected nodes without introducing any semantic relation."""
    mapping = {item.component_id: item for item in slide.components}
    neighbors = {node.node_id: set() for node in slide.nodes}
    for edge in slide.edges:
        neighbors[edge.from_node_id].add(edge.to_node_id)
        neighbors[edge.to_node_id].add(edge.from_node_id)
    node_order = {node_id: i for i, node_id in enumerate(slide.reveal_order)}
    pending = set(neighbors)
    groups = []
    for node in slide.nodes:
        if node.node_id not in pending:
            continue
        active, reached = [node.node_id], set()
        while active:
            key = active.pop()
            if key in reached:
                continue
            reached.add(key)
            active.extend(neighbors[key] - reached)
        pending -= reached
        ids = {n.node_id: n.component_id for n in slide.nodes if n.node_id in reached}
        members = [mapping[ids[key]] for key in sorted(reached, key=node_order.__getitem__)]
        groups.append((members, [e for e in slide.edges if e.from_node_id in reached]))
    return groups


def _wires(
    edges: list[VisualEdge], nodes: dict[str, str], vertical: frozenset[str] = frozenset(),
) -> tuple[Wire, ...]:
    # Connection sites on the standard rectangular node are top, left, bottom, right.
    return tuple(Wire(
        e, nodes[e.from_node_id], nodes[e.to_node_id], 2 if e.edge_id in vertical else 3,
        0 if e.edge_id in vertical else 1,
    ) for e in edges)


def _columns(items: list[VisualComponent], y: float, height: float, gap: float,
             *, role: str | None = None) -> tuple[Card, ...]:
    width = (WIDTH - gap * (len(items) - 1)) / len(items)
    return tuple(_card(item, Rect(LEFT + index * (width + gap), y, width, height), compact=len(items) > 2,
                       role=f"STEP {index + 1:02d}" if role == "sequence" else None)
                 for index, item in enumerate(items))


def _decision(
    slide: VisualSlide, members: list[VisualComponent], edges: list[VisualEdge], nodes: dict[str, str],
    extras: list[VisualComponent],
) -> Page:
    labels = frozenset(_clean(item.display_label) for item in extras)
    layout = "Documented decision and response"
    main_height = 2.67 if extras else 4.40
    card_width = (WIDTH - 0.94) / 2
    try:
        cards = tuple(_card(item, Rect(LEFT + i * (card_width + 0.94), TOP + 0.14, card_width, main_height),
                            sibling_labels=labels)
                      for i, item in enumerate(members))
        support = _support_cards(extras, TOP + main_height + 0.42)
        return Page(slide.slide_id, slide.title, layout, "main", (*cards, *support), _wires(edges, nodes))
    except VisualLayoutError:
        # A verified condition/response pair can use full-width native evidence rows.
        y = TOP
        stacked = []
        for item in members:
            h = _minimum_height(item, WIDTH, compact=True, hero=False) + 0.12
            stacked.append(_card(item, Rect(LEFT, y, WIDTH, h), compact=True, sibling_labels=labels))
            y += h + 0.39
        if y - 0.39 > BOTTOM:
            raise VisualLayoutError("Verified condition/response rows do not fit together.")
        return Page(slide.slide_id, slide.title, "Condition and response rows", "main",
                    (*stacked, *_support_cards(extras, y)), _wires(edges, nodes, frozenset(e.edge_id for e in edges)),
                    warnings=("Side-by-side decision did not fit. Used cited condition and response rows.",))


def _graph_page(
    slide: VisualSlide, members: list[VisualComponent], edges: list[VisualEdge],
    nodes: dict[str, str], sequence: VisualComponent | None, extras: list[VisualComponent],
) -> Page:
    if len(members) == 2 and members[0].kind == "decision_condition":
        return _decision(slide, members, edges, nodes, extras)
    if members[0].condition and members[0].condition.kind == "prerequisite":
        guard, *actions = members
        title = sequence.display_label if sequence else slide.title
        cards = (_card(guard, Rect(LEFT + 1.01, TOP + 0.34, WIDTH - 2.02, 1.30), compact=True),
                 *_columns(actions, TOP + 2.17, 2.06, 0.53, role="sequence"))
        vertical = frozenset(e.edge_id for e in edges if e.kind != "next_step")
        marker = (_sequence_marker(sequence, title, TOP),) if sequence else ()
        return Page(slide.slide_id, title, "Handover prerequisites", "main",
                    (*marker, *cards, *_support_cards(extras, TOP + 4.45)), _wires(edges, nodes, vertical))
    if members[-1].condition and members[-1].condition.kind == "monitoring":
        *steps, monitor = members
        if len(steps) > 4 or len(extras) > 2:
            raise VisualLayoutError("This trial layout cannot fit the intact action and monitoring group.")
        marker = (_sequence_marker(sequence, slide.title, TOP),) if sequence else ()
        cards = _columns(steps, TOP + 0.38, 1.74, 0.43, role="sequence")
        split = LEFT + WIDTH * 0.60
        monitor_card = _card(monitor, Rect(split, TOP + 2.60, LEFT + WIDTH - split, 2.46), compact=True)
        w = (split - LEFT - GAP * len(extras)) / max(1, len(extras))
        pointers = {_clean(step.display_label): f"Applies to Step {i + 1:02d}" for i, step in enumerate(steps)}
        pointers[_clean(monitor.display_label)] = "Applies during trial monitoring"
        criteria = []
        for i, item in enumerate(extras):
            pointer = pointers.get(_clean(item.parameters[0].scope)) if len(item.parameters) == 1 else None
            criteria.append(_card(item, Rect(LEFT + i * (w + GAP), TOP + 2.60, w, 2.46),
                                  compact=True, hero=True, scope_pointer=pointer))
        vertical = frozenset(e.edge_id for e in edges if e.kind != "next_step")
        return Page(slide.slide_id, slide.title, "Procedure and acceptance criteria", "main",
                    (*marker, *cards, monitor_card, *criteria), _wires(edges, nodes, vertical))
    if len(members) == 1:
        item = members[0]
        primary = _card(item, Rect(LEFT, TOP + 0.24, WIDTH, 2.15 if extras else 3.45))
        return Page(slide.slide_id, slide.title, "Checklist walkthrough" if extras else "Documented action", "main",
                    (primary, *_support_cards(extras, TOP + 2.65)), _wires(edges, nodes))
    if not sequence or any(e.kind != "next_step" for e in edges):
        raise VisualLayoutError("This connected graph does not fit a supported source-faithful layout.")
    marker = _sequence_marker(sequence, slide.title, TOP)
    if len(members) <= 4:
        try:
            return Page(slide.slide_id, slide.title, "Horizontal process flow", "main",
                        (marker, *_columns(members, TOP + 0.60, 2.74, 0.53, role="sequence"),
                         *_support_cards(extras, TOP + 3.60)), _wires(edges, nodes))
        except VisualLayoutError:
            pass
    y = TOP + 0.44
    cards = []
    for index, item in enumerate(members):
        h = _minimum_height(item, WIDTH, compact=True, hero=False)
        cards.append(_card(item, Rect(LEFT, y, WIDTH, h), compact=True, role=f"STEP {index + 1:02d}"))
        y += h + 0.27
    if y - 0.27 > BOTTOM:
        raise VisualLayoutError("Verified action sequence needs more room than a single connected page.")
    return Page(slide.slide_id, slide.title, "Vertical process sequence", "main",
                (marker, *cards, *_support_cards(extras, y)),
                _wires(edges, nodes, frozenset(e.edge_id for e in edges)))


def _choice_page(slide: VisualSlide, nodes: dict[str, str]) -> Page | None:
    if len(slide.components) != 3 or len(slide.edges) != 1:
        return None
    limit, condition, response = slide.components
    if (limit.kind, condition.kind, response.kind) != (
        "technical_parameter", "decision_condition", "condition_response"
    ):
        return None
    left, middle, gap = 3.58, 3.32, 0.68
    rights = WIDTH - left - middle - 2 * gap
    cards = (
        _card(limit, Rect(LEFT, TOP + 0.28, left, 4.26), hero=True),
        _card(condition, Rect(LEFT + left + gap, TOP + 0.28, middle, 4.26), hero=True, compact=True),
        _card(response, Rect(LEFT + left + middle + 2 * gap, TOP + 0.28, rights, 4.26), compact=True),
    )
    return Page(slide.slide_id, slide.title, "Limit and handling options", "main", cards, _wires(list(slide.edges), nodes))


def _card_pages(slide: VisualSlide, items: list[VisualComponent]) -> list[Page]:
    pages = []
    while items:
        # Fixed per-unit grid. Large source cards can take a full-width continuation.
        stack = any(f.label == "Source instruction" for c in items for f in c.fields) or (
            len(items) >= 3 and all(c.kind == "documentation_action" for c in items)
        )
        take = min(len(items), 5 if stack else 4)
        while take:
            active = items[:take]
            try:
                if stack and take >= 2:
                    placements = []
                    y = TOP + 0.05
                    for item in active:
                        h = _minimum_height(item, WIDTH, compact=True, hero=False)
                        placements.append(_card(item, Rect(LEFT, y, WIDTH, h), compact=True))
                        y += h + .10
                    if y - .10 <= BOTTOM:
                        cards = tuple(placements)
                        break
                    if take > 4:
                        take -= 1
                        continue
                if take <= 2:
                    cards = _support_cards(active, TOP + 0.22, BOTTOM - 0.30)
                else:
                    width = (WIDTH - GAP) / 2
                    height = (BOTTOM - TOP - 0.48) / 2
                    cards = tuple(_card(c, Rect(LEFT + (i % 2) * (width + GAP),
                                                TOP + 0.06 + (i // 2) * (height + GAP), width, height),
                                        compact=True, hero=c.kind == "technical_parameter")
                                  for i, c in enumerate(active))
                break
            except VisualLayoutError:
                take -= 1
        if not take:
            raise VisualLayoutError("An intact source card exceeds a full visual slide.")
        layout = "Technical and source criteria" if any(c.kind == "technical_parameter" for c in active) else (
            "Record guidance" if any(c.kind == "documentation_action" for c in active) else "Source guidance"
        )
        pages.append(Page(slide.slide_id, slide.title, layout,
                          "main" if any(c.placement == "main" for c in active) else "supporting", cards))
        items = items[take:]
    return pages


def _slide_pages(slide: VisualSlide) -> list[Page]:
    nodes = {node.node_id: node.component_id for node in slide.nodes}
    if slide.layout == "technical_card":
        try:
            if choice := _choice_page(slide, nodes):
                return [choice]
        except VisualLayoutError:
            pass
    groups = _components_for_graph(slide)
    extras = [c for c in slide.components if c.component_id not in nodes.values() and c.kind != "process_sequence"]
    sequences = [c for c in slide.components if c.kind == "process_sequence"]
    pages = []
    for index, (members, edges) in enumerate(groups):
        ids = {c.component_id for c in members}
        sequence = next((c for c in sequences if set(c.member_ids) <= ids), None)
        evidence_ids = {r.evidence_id for c in members for r in c.evidence}
        attached = [c for c in extras if (
            c.kind == "checklist_criterion" and len(groups) == 1
            or c.kind == "technical_parameter" and any(r.evidence_id in evidence_ids for r in c.evidence)
            or c.kind in {"safety_warning", "responsibility"} and any(r.evidence_id in evidence_ids for r in c.evidence)
        )]
        if not attached and len(extras) == 1 and (index == len(groups) - 1 or len(members) == 2):
            attached = extras[:]
        try:
            page = _graph_page(slide, members, edges, nodes, sequence, attached)
        except VisualLayoutError:
            if not attached:
                raise
            page = _graph_page(slide, members, edges, nodes, sequence, [])
            attached = []
        if sequence:
            sequences.remove(sequence)
        extras = [c for c in extras if c not in attached]
        pages.append(page)
    if sequences:
        raise VisualLayoutError("A source process sequence was not mapped to its action group.")
    return [*pages, *_card_pages(slide, extras)]


def _technical_pages(slide: VisualSlide, citations: dict) -> list[Page] | None:
    items = slide.components
    headers = tuple(f.label for f in items[0].fields)
    if not headers or slide.edges or not all(
        c.kind == "technical_parameter" and c.placement == "main" and tuple(f.label for f in c.fields) == headers
        for c in items
    ):
        return None
    pages = []
    while items:
        for take in range(min(5, len(items)), 0, -1):
            table = native_table(items[:take], citations)
            if TOP + table.height <= BOTTOM:
                break
        else:
            raise VisualLayoutError(f"An intact technical row in '{slide.title}' cannot fit at 16 pt.")
        y = TOP + table.header_height
        cards = []
        for comp, row in zip(items[:take], table.rows, strict=True):
            height = row_height(row, table.layout)
            cards.append(Card(comp, Rect(LEFT, y, WIDTH, height), (), "standard"))
            y += height
        pages.append(Page(slide.slide_id, slide.title, TABLE_LAYOUT, "main", tuple(cards)))
        items = items[take:]
    return pages


def build_render_plan(spec: VisualSlideSpec, inventory: SourceVisualInventory | None) -> tuple[Page, ...]:
    citations = {(ref.unit_id, ref.evidence_id): ref.citation for ref in spec.source_references}
    pages = [page for slide in spec.slides for page in (_technical_pages(slide, citations) or _slide_pages(slide))]
    actual = [card.component.component_id for page in pages for card in page.cards]
    expected = [c.component_id for slide in spec.slides for c in slide.components]
    edges = [wire.edge.edge_id for page in pages for wire in page.wires]
    if sorted(actual) != sorted(expected) or sorted(edges) != sorted(e.edge_id for s in spec.slides for e in s.edges):
        raise VisualLayoutError("The physical layout lost or duplicated a verified component or edge.")
    assets = {a.asset_id: a for a in inventory.assets} if inventory else {}
    for reference in spec.original_visual_references:
        asset = assets.get(reference.asset_id)
        if asset is None or not asset.width or not asset.height:
            raise VisualLayoutError("A cited original visual has no verified dimensions.")
        ratio = min(WIDTH / asset.width, (BOTTOM - TOP) / asset.height)
        width, height = asset.width * ratio, asset.height * ratio
        location = Rect(LEFT + (WIDTH - width) / 2, TOP + (BOTTOM - TOP - height) / 2, width, height)
        pages.append(Page(
            reference.asset_id, reference.caption, "Original source artwork", "supporting",
            picture=PicturePlan(reference.asset_id, location),
            warnings=("Review original artwork labels at the intended display size.",),
        ))
    return tuple(replace(page, warnings=(*page.warnings, "Sparse instructional content. Review slide balance."))
                 if not page.picture and _occupancy(page) < 0.27 else page for page in pages)


def _occupancy(page: Page) -> float:
    if page.layout == TABLE_LAYOUT:
        return sum(card.box.height for card in page.cards) / (BOTTOM - TOP)
    text = sum(block.box.width * block.box.height for card in page.cards for block in card.blocks if block.size >= 15)
    return text / (WIDTH * (BOTTOM - TOP))

