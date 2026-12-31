"""Bounded, opt-in physical composition for independently verified visual storyboards."""

from dataclasses import replace
from hashlib import sha256
from math import hypot, isfinite
from typing import Literal

from pydantic import Field

from src.core.schemas import StrictContractModel
from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder.layouts import _measure_font, line_count, line_height
from src.ppt_builder.styles import LEFT
from src.ppt_builder.teaching_units import TeachingUnitPlan
from src.ppt_builder.visual_deck_layout import (
    BOTTOM, GAP, TOP, WIDTH, Block, Card, Page, Rect, VisualLayoutError, _occupancy,
    block_height, build_render_plan,
)
from src.ppt_builder.visual_spec import VisualDiagnostic, VisualEvidenceRef, VisualSlideSpec
from src.ppt_builder.visual_storyboard import visual_id
from src.ppt_builder.visual_technical_references import TABLE_LAYOUT, TABLE_NAME
from src.validation.visual_spec import VisualSpecRejected, require_verified_visual_spec, validate_visual_slide_spec

MIN_BODY_PT = 16
MIN_PARAMETER_PT = 22
MIN_LABEL_PT = 11
_MAX_WORDS = 155
_MAX_CONCEPTS = 5
_MAX_COLUMNS = 2


class GroupProof(StrictContractModel):
    baseline_pages: tuple[int, ...] = Field(min_length=1)
    teaching_unit_ids: tuple[str, ...]
    component_ids: tuple[str, ...]
    graph_node_ids: tuple[str, ...]
    edge_ids: tuple[str, ...]
    requirement_ids: tuple[str, ...]
    evidence: tuple[VisualEvidenceRef, ...]
    facet_ids: tuple[str, ...]
    reading_order: tuple[str, ...]
    justification: str


class ConnectorRoute(StrictContractModel):
    edge_id: str
    start_component_id: str
    end_component_id: str
    start_site: int
    end_site: int
    begin: tuple[float, float]
    end: tuple[float, float]


class PageQuality(StrictContractModel):
    words: int
    semantic_occupancy: float
    ink_estimate: float
    card_footprint: float
    min_body_pt: int | None
    min_label_pt: int | None
    min_parameter_pt: int | None
    top_margin: float | None
    bottom_margin: float | None
    longest_graph_edge: float
    concepts: int
    sparse: bool
    crowded: bool
    diagnostics: tuple[str, ...] = ()


class CandidateDecision(StrictContractModel):
    baseline_pages: tuple[int, ...]
    strategy: str
    outcome: Literal["selected", "retained", "rejected"]
    reason: str
    quality: PageQuality | None = None


class ResolvedVisualPage(StrictContractModel):
    page_id: str
    group: GroupProof
    geometry: Page
    routing: tuple[ConnectorRoute, ...]
    layer_order: tuple[str, ...]
    source_citations: tuple[str, ...]
    split_reason: str | None
    original_asset_id: str | None = None
    original_asset_sha256: str | None = None
    quality: PageQuality


class ResolvedVisualPagePlan(StrictContractModel):
    schema_version: Literal["1.0"] = "1.0"
    composition_policy: Literal["bounded-visual-v1"] = "bounded-visual-v1"
    sop_id: str
    source_sha256: str
    package_sha256: str
    visual_spec_sha256: str
    teaching_plan_sha256: str
    review_status: Literal["REVIEW REQUIRED"] = "REVIEW REQUIRED"
    pages: tuple[ResolvedVisualPage, ...] = Field(min_length=1)
    candidate_decisions: tuple[CandidateDecision, ...]


def _spec_digest(spec: VisualSlideSpec) -> str:
    return sha256(spec.model_dump_json().encode("utf-8")).hexdigest()


def _site(rect: Rect, site: int) -> tuple[float, float]:
    return (
        (rect.x + rect.width / 2, rect.y), (rect.x, rect.y + rect.height / 2),
        (rect.x + rect.width / 2, rect.y + rect.height), (rect.x + rect.width, rect.y + rect.height / 2),
    )[site]


def _routes(page: Page) -> tuple[ConnectorRoute, ...]:
    boxes = {card.component.component_id: card.box for card in page.cards}
    return tuple(ConnectorRoute(
        edge_id=w.edge.edge_id, start_component_id=w.start_component, end_component_id=w.end_component,
        start_site=w.start_site, end_site=w.end_site,
        begin=_site(boxes[w.start_component], w.start_site), end=_site(boxes[w.end_component], w.end_site),
    ) for w in page.wires)


def _crosses(a: ConnectorRoute, b: ConnectorRoute) -> bool:
    def direction(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (direction(a.begin, a.end, b.begin) * direction(a.begin, a.end, b.end) < -1e-6
            and direction(b.begin, b.end, a.begin) * direction(b.begin, b.end, a.end) < -1e-6)


def _traverses(route: ConnectorRoute, box: Rect) -> bool:
    enter, leave = 0.0, 1.0
    inset = 0.025
    for p, q, low, high in (
        (route.begin[0], route.end[0], box.x + inset, box.x + box.width - inset),
        (route.begin[1], route.end[1], box.y + inset, box.y + box.height - inset),
    ):
        if p == q:
            if not low < p < high:
                return False
            continue
        a, b = sorted(((low - p) / (q - p), (high - p) / (q - p)))
        enter, leave = max(enter, a), min(leave, b)
        if enter >= leave:
            return False
    return enter < leave


def _parameter_fonts(card: Card) -> list[int]:
    # Count prominently rendered values. The exact numerical clauses embedded
    # in an ordinary action/checklist remain covered by the body's font floor.
    values = tuple(p.display_value for p in card.component.parameters)
    if not values or card.component.kind not in {"technical_parameter", "decision_condition"}:
        return []
    summary = " ".join(" • ".join(values).split())
    return [b.size for b in card.blocks if " ".join(b.text.split()) == summary]


def _ink(block: Block) -> float:
    font = _measure_font(block.size, block.bold)
    available = max(0.1, block.box.width - 0.26)
    measured = font.getlength(block.text.replace("\n", " ")) / 288 if font else len(block.text) * block.size / 144
    lines = line_count(block.text, block.box.width, block.size, block.bold)
    return min(measured, available * lines) * line_height(block.size)


def assess_visual_page(page: Page) -> PageQuality:
    blocks = [b for card in page.cards for b in card.blocks]
    body = [b for b in blocks if b.size >= MIN_BODY_PT]
    foot = WIDTH * (BOTTOM - TOP)
    routes = _routes(page)
    notices = []
    if not page.picture and not blocks and page.layout != TABLE_LAYOUT:
        notices.append("empty continuation")
    for block in blocks:
        if block.size < MIN_LABEL_PT:
            notices.append("insufficient label size")
        if block.size < MIN_BODY_PT and len(block.text.split()) > 12:
            notices.append("operational text below body font floor")
        if block.box.height + 0.02 < block_height(block.text, block.box.width, block.size, block.bold) - 0.04:
            notices.append("text overflow")
        if (block.box.x < LEFT - 0.01 or block.box.y < TOP - 0.01
                or block.box.x + block.box.width > LEFT + WIDTH + 0.01 or block.box.y + block.box.height > BOTTOM + 0.01):
            notices.append("text outside safe body")
    for i, card in enumerate(page.cards):
        a = card.box
        if (a.x < LEFT - 0.01 or a.y < TOP - 0.01 or a.x+a.width > LEFT+WIDTH+0.01 or a.y+a.height > BOTTOM+0.01):
            notices.append("card outside safe body")
        for other in page.cards[i+1:]:
            if "process_sequence" in {card.component.kind, other.component.kind}:
                # The transparent sequence marker shares padding with the heading rail.
                continue
            b = other.box
            if min(a.x+a.width, b.x+b.width)-max(a.x,b.x) > 0.01 and min(a.y+a.height,b.y+b.height)-max(a.y,b.y) > 0.01:
                notices.append("overlapping cards")
        for route in routes:
            if card.component.component_id not in {route.start_component_id, route.end_component_id} and _traverses(route, a):
                notices.append("connector crosses unrelated content")
    if any(_crosses(a, b) for i, a in enumerate(routes) for b in routes[i+1:]):
        notices.append("ambiguous connector crossing")
    parameters = [value for card in page.cards for value in _parameter_fonts(card)]
    if any(value < MIN_PARAMETER_PT for value in parameters):
        notices.append("insufficient parameter size")
    words = sum(len(block.text.split()) for block in blocks)
    if page.layout == TABLE_LAYOUT:
        words = sum(len(f.text.split()) for card in page.cards for f in card.component.fields)
    concepts = len({ref.evidence_id for card in page.cards for ref in card.component.evidence})
    body_occupancy = _occupancy(page)
    ink_estimate = sum(_ink(b) for b in body) / foot
    footprint = sum(card.box.width * card.box.height for card in page.cards) / foot
    if page.picture:
        footprint = page.picture.box.width * page.picture.box.height / foot
    crowded = words > _MAX_WORDS or concepts > _MAX_CONCEPTS or ink_estimate > 0.68
    if crowded:
        notices.append("crowded page")
    sparse = not page.picture and body_occupancy < 0.27
    top = min((b.box.y for b in body), default=None)
    bottom = max((b.box.y + b.box.height for b in body), default=None)
    return PageQuality(
        words=words, semantic_occupancy=round(body_occupancy, 4),
        ink_estimate=round(ink_estimate, 4),
        card_footprint=round(footprint, 4), min_body_pt=min((b.size for b in body), default=None),
        min_label_pt=min((b.size for b in blocks), default=None), min_parameter_pt=min(parameters, default=None),
        top_margin=round(top - TOP, 3) if top is not None else None,
        bottom_margin=round(BOTTOM - bottom, 3) if bottom is not None else None,
        longest_graph_edge=round(max((hypot(r.end[0]-r.begin[0], r.end[1]-r.begin[1]) for r in routes), default=0), 3),
        concepts=concepts, sparse=sparse, crowded=crowded, diagnostics=tuple(dict.fromkeys(notices)),
    )


def _compact_fields(card: Card, x: float, y: float, width: float) -> Card:
    """Keep the exact field values and associate short field labels inline."""
    c = card.component
    body = [(c.display_label, 18, "NAVY", True)]
    if c.kind == "technical_parameter" and c.parameters:
        body.append(("    •    ".join(p.display_value for p in c.parameters), 22, "TEAL", True))
    fields = [f"{field.label}: {field.text}" for field in c.fields
              if field.text.casefold().strip() != c.display_label.casefold().strip()]
    # Preserve the scope drawn by a standalone Phase 10C parameter card when
    # the verified label and fields do not themselves display that scope.
    visible = " ".join((c.display_label, *(field.text for field in c.fields)))
    if c.kind == "technical_parameter" and len(c.parameters) == 1:
        scope = c.parameters[0].scope
        if " ".join(scope.casefold().split()) not in " ".join(visible.casefold().split()):
            fields.append(f"Applies to: {scope}")
    if fields:
        body.append(("\n".join(fields), 16, "INK", False))
    return _flow_blocks(card, body, x, y, width, 0.075)


def _flow_blocks(card: Card, items: list[tuple[str, int, str, bool]], x: float, y: float, width: float,
                 padding: float) -> Card:
    top = y + padding
    blocks = []
    for text, size, color, bold in items:
        h = block_height(text, width - 0.20, size, bold)
        blocks.append(Block(text, Rect(x + 0.10, top, width - 0.20, h), size, color, bold))
        top += h - 0.115
    height = blocks[-1].box.y + blocks[-1].box.height - y + padding
    return replace(card, box=Rect(x, y, width, height), blocks=tuple(blocks))


def _bands(pages: tuple[Page, Page], *, columns: int) -> Page:
    first, second = pages
    y = TOP + 0.04
    bands = (first.cards, second.cards) if columns == 2 else ((*first.cards, *second.cards),)
    cards = []
    for band in bands:
        width = (WIDTH - GAP * (len(band) - 1)) / len(band)
        row = tuple(_compact_fields(card, LEFT + i * (width + GAP), y, width) for i, card in enumerate(band))
        height = max(card.box.height for card in row)
        cards.extend(replace(card, box=replace(card.box, height=height)) for card in row)
        y += height + 0.12
    title = first.title
    return replace(first, title=title, layout="Technical criteria and linked guidance", cards=tuple(cards), warnings=())


def _merge_constraint(left: Page, right: Page, spec: VisualSlideSpec) -> str | None:
    if left.picture or right.picture:
        return "Original artwork remains a separate, unscaled-by-composition evidence page."
    if left.section_id != right.section_id:
        # Only duplicate, independently sourced reference context can cross a unit boundary.
        # A shared annexure name, a neighboring heading or similar words are not evidence of a dependency.
        lookup = {(r.unit_id, r.evidence_id): r for r in spec.source_references}

        def witnesses(page: Page) -> set[tuple]:
            seen = set()
            for card in page.cards:
                for item in card.component.evidence:
                    source = lookup[item.unit_id, item.evidence_id]
                    seen.add((source.evidence_id, source.source_kind, source.original_statement,
                              source.citation.section, source.citation.page, source.citation.page_end,
                              source.source_spans))
            return seen

        if (left.placement != "supporting" or right.placement != "supporting"
                or left.wires or right.wires or not witnesses(left) or witnesses(left) != witnesses(right)):
            return "Separate teaching-unit scopes or chronology. No shared independent support evidence authorizes a merge."
    if left.wires or right.wires:
        if left.wires and right.wires:
            return "Keep distinct operational graphs separate. Joining their panels could imply a branch or sequence."
        return "Keep the operational graph intact and its supporting source context separate from the procedure."
    if left.placement != "supporting" or right.placement != "supporting":
        return "Keep operational reading order intact. Standalone merge applies only to evidence and supporting guidance."
    if len(left.cards) > _MAX_COLUMNS or len(right.cards) > _MAX_COLUMNS:
        return "This reference group exceeds the bounded two-row candidate."
    return None


def _enlarge_gate(page: Page) -> Page | None:
    has_gate = any(w.edge.kind in {"requires_verification", "required_before_handover"} for w in page.wires)
    if not has_gate:
        return None
    enlarged = []
    for card in page.cards:
        if card.component.kind == "process_sequence":
            enlarged.append(card)
            continue
        target_size = 20 if card.component.kind == "action_step" else 22
        content = [(b.text, max(target_size, b.size) if b.size >= MIN_BODY_PT else b.size, b.color, b.bold)
                   for b in card.blocks]
        next_card = _flow_blocks(card, content, card.box.x, card.box.y, card.box.width, 0.14)
        height = max(card.box.height, next_card.box.height)
        enlarged.append(replace(next_card, box=replace(card.box, height=height)))
    # Preserve even node baselines, so every sequence connector stays on a shared rail.
    actions = [card.box.height for card in enlarged if card.component.kind == "action_step"]
    if actions:
        enlarged = [replace(card, box=replace(card.box, height=max(actions)))
                    if card.component.kind == "action_step" else card for card in enlarged]
    return replace(page, cards=tuple(enlarged), warnings=())


def _sequence_with_support(page: Page) -> Page | None:
    if not page.wires or any(w.edge.kind != "next_step" for w in page.wires):
        return None
    steps = {cid for w in page.wires for cid in (w.start_component, w.end_component)}
    support = [card for card in page.cards if card.component.component_id not in steps
               and card.component.kind != "process_sequence"]
    if not 1 <= len(support) <= 2:
        return None
    kinds = {card.component.kind for card in support}
    if not kinds <= {"technical_parameter", "safety_warning", "checklist_criterion", "documentation_action"}:
        return None
    if "safety_warning" in kinds:
        layout = "Sequence and safety warning"
    elif "technical_parameter" in kinds:
        layout = "Process and technical criteria"
    elif "documentation_action" in kinds:
        layout = "Process and supporting records"
    else:
        layout = "Sequence and linked checklist"
    step_width = WIDTH * 0.55
    support_x = LEFT + step_width + 0.65
    support_width = LEFT + WIDTH - support_x
    step_y = support_y = TOP + 0.49
    cards = []
    for card in page.cards:
        if card.component.kind == "process_sequence":
            cards.append(card)
            continue
        content = [(b.text, b.size, b.color, b.bold) for b in card.blocks]
        if card.component.component_id in steps:
            placed = _flow_blocks(card, content, LEFT, step_y, step_width, 0.12)
            step_y += placed.box.height + 0.30
        else:
            placed = _flow_blocks(card, content, support_x, support_y, support_width, 0.12)
            support_y += placed.box.height + 0.25
        cards.append(placed)
    wires = tuple(replace(w, start_site=2, end_site=0) for w in page.wires)
    return replace(page, layout=layout, cards=tuple(cards), wires=wires, warnings=())


def _proof(spec: VisualSlideSpec, page: Page, baseline_pages: tuple[int, ...], reason: str) -> GroupProof:
    cards = [card.component for card in page.cards]
    refs = list(dict.fromkeys((r.unit_id, r.evidence_id, r.facet_ids) for c in cards for r in c.evidence))
    if page.picture:
        ref = next(a for a in spec.original_visual_references if a.asset_id == page.picture.asset_id)
        refs = [(r.unit_id, r.evidence_id, r.facet_ids) for r in ref.evidence]
    sources = {(r.unit_id, r.evidence_id): r for r in spec.source_references}
    requirements = tuple(dict.fromkeys(
        req for u, e, _ in refs if (req := sources[u, e].requirement_id)
    ))
    ids = tuple(c.component_id for c in cards)
    return GroupProof(
        baseline_pages=baseline_pages, teaching_unit_ids=tuple(dict.fromkeys(u for u, _, _ in refs)),
        component_ids=ids, reading_order=ids,
        graph_node_ids=tuple(n.node_id for slide in spec.slides for n in slide.nodes if n.component_id in ids),
        requirement_ids=requirements, edge_ids=tuple(w.edge.edge_id for w in page.wires),
        evidence=tuple(VisualEvidenceRef(unit_id=u, evidence_id=e, facet_ids=facets) for u, e, facets in refs),
        facet_ids=tuple(dict.fromkeys(f for _, _, facets in refs for f in facets)), justification=reason,
    )


def _resolved(spec: VisualSlideSpec, selections: list[tuple[Page, tuple[int, ...], str, str | None]],
              decisions: list[CandidateDecision]) -> ResolvedVisualPagePlan:
    from src.ppt_builder.visual_rendering import ORIGINAL_PREFIX, _RULE_NAME, page_chrome

    pages = []
    sources = {(r.unit_id, r.evidence_id): r for r in spec.source_references}
    for number, (page, earlier, reason, split) in enumerate(selections, 1):
        group = _proof(spec, page, earlier, reason)
        order = (
            _RULE_NAME, *page_chrome(page, spec, number, len(selections)),
            *(card.component.component_id for card in page.cards), *(w.edge.edge_id for w in page.wires),
            *(f"{card.component.component_id}/text/{i}"
              for card in page.cards for i in range(1, len(card.blocks)+1)),
        )
        if page.layout == TABLE_LAYOUT:
            order = (_RULE_NAME, *page_chrome(page, spec, number, len(selections)), TABLE_NAME)
        art = next((a for a in spec.original_visual_references if page.picture and a.asset_id == page.picture.asset_id), None)
        if art:
            order = (*order, ORIGINAL_PREFIX + art.asset_id)
        citations = []
        for ref in group.evidence:
            citation = sources[ref.unit_id, ref.evidence_id].citation
            pages_text = f"{citation.page}–{citation.page_end}" if citation.page_end else str(citation.page)
            citations.append(f"{citation.section} · p. {pages_text}")
        pages.append(ResolvedVisualPage(
            page_id=visual_id("RP", spec.sop_id, page.section_id, *(str(i) for i in earlier)),
            group=group, geometry=page, routing=_routes(page), layer_order=order,
            source_citations=tuple(dict.fromkeys(citations)), split_reason=split,
            original_asset_id=art.asset_id if art else None, original_asset_sha256=art.content_sha256 if art else None,
            quality=assess_visual_page(page),
        ))
    return ResolvedVisualPagePlan(
        sop_id=spec.sop_id, source_sha256=spec.source_sha256, package_sha256=spec.package_sha256,
        visual_spec_sha256=_spec_digest(spec), teaching_plan_sha256=spec.teaching_plan_sha256,
        pages=tuple(pages), candidate_decisions=tuple(decisions),
    )


def _compose_verified(spec: VisualSlideSpec, inventory: SourceVisualInventory | None) -> ResolvedVisualPagePlan:
    original = build_render_plan(spec, inventory)
    decisions = []
    merges = {}
    occupied: set[int] = set()
    for i, (left, right) in enumerate(zip(original, original[1:]), 1):
        key = (i, i+1)
        constraint = _merge_constraint(left, right, spec)
        if constraint or i in occupied:
            decisions.append(CandidateDecision(
                baseline_pages=key, strategy="adjacent evidence group", outcome="rejected",
                reason=constraint or "Previous verified consolidation already consumes this page.",
            ))
            continue
        alternatives = []
        for columns, label in ((2, "two evidence bands"), (4, "single evidence band")):
            candidate = _bands((left, right), columns=columns)
            quality = assess_visual_page(candidate)
            if quality.diagnostics or quality.sparse:
                reason = ", ".join(quality.diagnostics) or "insufficient meaningful content occupancy"
                decisions.append(CandidateDecision(
                    baseline_pages=key, strategy=label, outcome="rejected", quality=quality,
                    reason=f"Fit gate: {reason}.",
                ))
            else:
                alternatives.append((quality.ink_estimate, columns, candidate, quality, label))
        if alternatives:
            _, _, candidate, quality, label = min(alternatives, key=lambda item: (-item[0], item[1]))
            reason = ("Combined same-unit reference bands, retaining each exact source scope as its own card."
                      if left.section_id == right.section_id else
                      "Combined identical independently sourced supporting context without a graph or new dependency.")
            decisions.append(CandidateDecision(baseline_pages=key, strategy=label, outcome="selected",
                                               reason=reason, quality=quality))
            for _, _, _, quality_alt, label_alt in alternatives:
                if label_alt != label:
                    decisions.append(CandidateDecision(
                        baseline_pages=key, strategy=label_alt, outcome="rejected", quality=quality_alt,
                        reason="The selected readable arrangement had better measured text utilization.",
                    ))
            merges[i] = (candidate, key, reason, None)
            occupied.add(i+1)
    selections = []
    prior_section = None
    for i, original_page in enumerate(original, 1):
        if i in occupied:
            continue
        if i in merges:
            selections.append(merges[i])
            prior_section = original_page.section_id
            continue
        current = original_page
        rationale = "Retained the verified Phase 10C layout for this distinct scope."
        quality = assess_visual_page(current)
        candidate = _enlarge_gate(current) or _sequence_with_support(current)
        if candidate:
            new_quality = assess_visual_page(candidate)
            enlarged_gate = candidate.layout == current.layout
            improves = new_quality.ink_estimate > quality.ink_estimate if enlarged_gate else (
                bool(quality.diagnostics) or (quality.sparse and not new_quality.sparse)
            )
            if not new_quality.diagnostics and improves:
                rationale = ("Enlarged prerequisite and action labels on the intact verified graph." if enlarged_gate
                             else "Placed the intact sequence beside its existing source-backed support.")
                current = candidate
                outcome = "selected"
            else:
                outcome = "rejected"
            decisions.append(CandidateDecision(
                baseline_pages=(i,), strategy="larger prerequisite labels" if enlarged_gate else candidate.layout,
                outcome=outcome, quality=new_quality, reason=rationale if outcome == "selected" else (
                    "Fit gate: " + ", ".join(new_quality.diagnostics) + "." if new_quality.diagnostics
                    else "The verified baseline has sufficient fit and remains clearer at this density."
                ),
            ))
        else:
            decisions.append(CandidateDecision(baseline_pages=(i,), strategy=current.layout,
                                               outcome="retained", reason=rationale, quality=quality))
        split = "Distinct instruction, relationship, or supporting scope is retained on its own page." if (
            prior_section == current.section_id
        ) else None
        if current.picture:
            split = "Preserve the original artwork as an independent hashed reference."
        selections.append((current, (i,), rationale, split))
        prior_section = current.section_id
    return _resolved(spec, selections, decisions)


def resolve_visual_page_plan(
    spec: VisualSlideSpec, plan: TeachingUnitPlan, baseline: TeachingUnitPlan,
    inventory: SourceVisualInventory | None = None,
) -> ResolvedVisualPagePlan:
    if spec.validation_status != "verified":
        raise VisualSpecRejected((VisualDiagnostic(code="spec_not_verified", message="Resolve only a verified storyboard."),))
    checked = require_verified_visual_spec(validate_visual_slide_spec(spec, plan, baseline, inventory))
    return _compose_verified(checked, inventory)


def validate_resolved_pages(
    resolved: ResolvedVisualPagePlan, spec: VisualSlideSpec, inventory: SourceVisualInventory | None,
) -> tuple[Page, ...]:
    """Rebuild the canonical physical plan from an already semantically verified storyboard."""
    if spec.validation_status != "verified":
        raise VisualLayoutError("Resolved pages require an independently verified storyboard.")
    if any(not isfinite(v) for page in resolved.pages for card in page.geometry.cards
           for v in (card.box.x, card.box.y, card.box.width, card.box.height)):
        raise VisualLayoutError("Physical bounds must be finite.")
    expected = _compose_verified(spec, inventory)
    if resolved != expected:
        if tuple(p.group.component_ids for p in resolved.pages) != tuple(p.group.component_ids for p in expected.pages):
            raise VisualLayoutError("Resolved component placement, scope, grouping or reading order changed.")
        if tuple((p.group.edge_ids, p.routing) for p in resolved.pages) != tuple(
            (p.group.edge_ids, p.routing) for p in expected.pages
        ):
            raise VisualLayoutError("Resolved connector routing or endpoints changed.")
        raise VisualLayoutError("Resolved source obligations, geometry, typography or layer order changed.")
    return tuple(page.geometry for page in resolved.pages)

