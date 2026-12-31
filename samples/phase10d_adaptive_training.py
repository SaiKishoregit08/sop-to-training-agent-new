"""Offline, static adaptive visual composition pilots. No desktop automation."""

from dataclasses import dataclass, replace
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw
from pptx import Presentation
import pymupdf

from samples.phase10c_visual_training import (
    RenderedPilot, load_rendered_pilots, mutate_saved_deck, production_hashes,
)
from src.ppt_builder.adaptive_visual_layout import (
    ResolvedVisualPagePlan, assess_visual_page, resolve_visual_page_plan,
)
from src.ppt_builder.visual_deck_layout import build_render_plan
from src.ppt_builder.visual_rendering import VisualRenderResult, render_visual_powerpoint
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.visual_pptx import validate_visual_powerpoint

_ROOT = Path(__file__).resolve().parents[1]
_REFERENCE = _ROOT / "samples/output/phase10c_pilot"
_OUTPUT = _ROOT / "samples/output/phase10d_pilot"


@dataclass(frozen=True)
class AdaptivePilot:
    baseline: RenderedPilot
    resolved: ResolvedVisualPagePlan
    rendered: VisualRenderResult
    before_digest: str
    before: bytes


def load_adaptive_pilots() -> dict[str, AdaptivePilot]:
    output = {}
    archive = json.loads((_REFERENCE / "VISUAL_RENDER_VALIDATION.json").read_bytes())
    for prefix, pilot in zip(("ENG", "WH"), load_rendered_pilots(), strict=True):
        source = pilot.source
        before = (_REFERENCE / f"{prefix}_VISUAL_TRAINING.pptx").read_bytes()
        digest = sha256(before).hexdigest()
        if digest != archive["prototypes"][prefix]["saved_pptx"]["pptx_sha256"]:
            raise ValueError("The Phase 10C comparison deck changed.")
        resolved = resolve_visual_page_plan(source.spec, source.plan, source.baseline, source.original_visuals)
        resolved = ResolvedVisualPagePlan.model_validate_json(resolved.model_dump_json())
        result = render_visual_powerpoint(source.spec, source.plan, source.baseline,
                                          inventory=source.original_visuals, original_artwork=pilot.artwork,
                                          resolved_plan=resolved)
        output[prefix] = AdaptivePilot(pilot, resolved, result, digest, before)
    return output


def verify_adaptive(pilot: AdaptivePilot, content: bytes | None = None,
                    resolved: ResolvedVisualPagePlan | None = None):
    source = pilot.baseline.source
    return validate_visual_powerpoint(
        pilot.rendered.content if content is None else content, source.spec, source.plan, source.baseline,
        inventory=source.original_visuals, resolved_plan=pilot.resolved if resolved is None else resolved,
    )


def _edit(plan: ResolvedVisualPagePlan, index: int, **changes) -> ResolvedVisualPagePlan:
    pages = list(plan.pages)
    pages[index] = pages[index].model_copy(update=changes)
    return plan.model_copy(update={"pages": tuple(pages)})


def _card_edit(plan: ResolvedVisualPagePlan, index: int, card_index: int, update) -> ResolvedVisualPagePlan:
    page = plan.pages[index]
    cards = list(page.geometry.cards)
    cards[card_index] = update(cards[card_index])
    return _edit(plan, index, geometry=replace(page.geometry, cards=tuple(cards)))


def _block_change(card, **updates):
    return replace(card, blocks=(replace(card.blocks[0], **updates), *card.blocks[1:]))


def plan_mutations(plan: ResolvedVisualPagePlan) -> dict[str, ResolvedVisualPagePlan]:
    graph_i = next(i for i, p in enumerate(plan.pages) if any(w.edge.kind == "triggers_response" for w in p.geometry.wires))
    process_i = next(i for i, p in enumerate(plan.pages) if any(w.edge.kind == "next_step" for w in p.geometry.wires))
    combined_i = next(i for i, p in enumerate(plan.pages) if len(p.group.baseline_pages) == 2)
    art_i = next(i for i, p in enumerate(plan.pages) if p.geometry.picture)
    graph, process, combined = (plan.pages[i] for i in (graph_i, process_i, combined_i))
    route, *rest = graph.routing
    art = plan.pages[art_i]
    mixed = _edit(plan, combined_i, geometry=replace(combined.geometry,
                 cards=(*combined.geometry.cards, plan.pages[0].geometry.cards[0])))
    detached = _edit(plan, graph_i, geometry=replace(graph.geometry, cards=graph.geometry.cards[:1]))
    missing_node = graph.geometry.cards[1]
    moved = _edit(detached, combined_i, geometry=replace(combined.geometry, cards=(*combined.geometry.cards, missing_node)))
    inserted = combined.model_copy(update={"page_id": "empty-continuation",
                                           "geometry": replace(combined.geometry, cards=())})
    backwards = process.group.model_copy(update={"reading_order": process.group.reading_order[::-1]})
    return {
        "cross_unit_merge": mixed,
        "reversed_action_sequence": _edit(plan, process_i, geometry=replace(process.geometry,
                                           cards=process.geometry.cards[::-1])),
        "condition_detached_from_response": detached,
        "wrong_failure_trigger": _edit(plan, graph_i, routing=(route.model_copy(update={
            "start_component_id": process.group.component_ids[1],
        }), *rest)),
        "unsupported_branch_position": _card_edit(plan, graph_i, 1, lambda c: replace(c, box=graph.geometry.cards[0].box)),
        "connected_graph_split": moved,
        "incorrect_artwork_placement": _edit(plan, art_i, geometry=replace(
            art.geometry, picture=replace(art.geometry.picture, box=replace(art.geometry.picture.box, x=0)),
        )),
        "missing_consolidated_card": _edit(plan, combined_i, geometry=replace(combined.geometry,
                                            cards=combined.geometry.cards[:-1])),
        "incorrect_requirement_mapping": _edit(plan, combined_i, group=combined.group.model_copy(update={
            "requirement_ids": ("unsupported-requirement",),
        })),
        "insufficient_label_size": _card_edit(plan, combined_i, 0, lambda c: _block_change(c, size=8)),
        "text_overflow": _card_edit(plan, combined_i, 0, lambda c: _block_change(
            c, box=replace(c.blocks[0].box, height=0.05),
        )),
        "excessive_crowding": _edit(plan, combined_i, geometry=replace(combined.geometry,
                                     cards=combined.geometry.cards * 3)),
        "empty_continuation": plan.model_copy(update={"pages": (*plan.pages, inserted)}),
        "duplicate_component": _edit(plan, combined_i, geometry=replace(combined.geometry,
                                      cards=(*combined.geometry.cards, combined.geometry.cards[0]))),
        "inconsistent_reading_order": _edit(plan, process_i, group=backwards),
        "changed_source_citation": _edit(plan, combined_i, source_citations=("Incorrect page citation",)),
        "changed_layer_order": _edit(plan, combined_i, layer_order=combined.layer_order[::-1]),
    }


SAVED_MUTATIONS = {
    "missing_notification_role": ("ENG", "changed_notification_role", "label_changed"),
    "lost_comparator": ("WH", "changed_comparator", "label_changed"),
    "detached_connector_after_movement": ("ENG", "detached_edge", "connector_binding"),
    "redirected_connector": ("ENG", "redirected_edge", "connector_binding"),
    "invented_native_branch": ("WH", "invented_branch", "unsupported_object"),
    "changed_original_art_bytes": ("ENG", "changed_image_bytes", "artwork_integrity"),
    "changed_review_disposition": ("WH", "changed_review_status", "review_status"),
    "hidden_parameter": ("WH", "hidden_parameter", "hidden_or_locked"),
    "obscured_parameter": ("WH", "covered_parameter", "object_layer_order"),
    "missing_source_note": ("ENG", "removed_notes", "source_notes"),
}


def _hidden_prerequisite(content: bytes) -> bytes:
    deck = Presentation(BytesIO(content))
    shape = next(s for slide in deck.slides for s in slide.shapes
                 if s.has_text_frame and "Upon satisfactory trial-run results" in s.text_frame.text)
    shape._element.xpath("./*/p:cNvPr")[0].set("hidden", "1")
    buffer = BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def _checks(pilots: dict[str, AdaptivePilot]) -> list[dict]:
    eng = pilots["ENG"]
    results = []
    for label, candidate in plan_mutations(eng.resolved).items():
        report = verify_adaptive(eng, resolved=candidate)
        if report.automated_checks_passed:
            raise AssertionError(f"Mutated page plan accepted: {label}")
        results.append({"case": label, "gate": "resolved plan readback", "status": "held",
                        "diagnostics": [item.message for item in report.diagnostics]})
    for label, (prefix, mutation, expected) in SAVED_MUTATIONS.items():
        pilot = pilots[prefix]
        report = verify_adaptive(pilot, mutate_saved_deck(pilot.rendered.content, mutation))
        codes = {item.code for item in report.diagnostics}
        if report.automated_checks_passed or expected not in codes:
            raise AssertionError(f"Saved-deck mutation {label} was not held with {expected}: {codes}")
        results.append({"case": label, "gate": "saved PPTX readback", "status": "held", "diagnostics": sorted(codes)})
    report = verify_adaptive(eng, _hidden_prerequisite(eng.rendered.content))
    if report.automated_checks_passed or "hidden_or_locked" not in {item.code for item in report.diagnostics}:
        raise AssertionError("A hidden handover prerequisite was accepted.")
    results.append({"case": "hidden_prerequisite", "gate": "saved PPTX readback", "status": "held",
                    "diagnostics": sorted({item.code for item in report.diagnostics})})
    return results


def _render(prefix: str, content: bytes) -> dict:
    with TemporaryDirectory(prefix="adaptive_preview_", ignore_cleanup_errors=True) as directory:
        work = Path(directory)
        status, diagnostics, _ = inspect_rendered_deck(content, work, None)
        pdf = work / "training.pdf"
        rendered_pages = 0
        if pdf.is_file():
            (_OUTPUT / f"{prefix}_VISUAL_TRAINING_ADAPTIVE.pdf").write_bytes(pdf.read_bytes())
            folder = _OUTPUT / f"{prefix}_slides"
            folder.mkdir(exist_ok=True)
            with pymupdf.open(pdf) as preview:
                for i, page in enumerate(preview, 1):
                    scale = 1440 / page.rect.width
                    page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).save(folder / f"{i:02d}.png")
                rendered_pages = len(preview)
        return {"status": status, "slides_rendered": rendered_pages,
                "diagnostics": [d.model_dump(mode="json") for d in diagnostics]}


def _contact(prefix: str, resolved: ResolvedVisualPagePlan) -> None:
    width, tile_height, gap = 500, 282, 12
    height = sum(max(1, len(p.group.baseline_pages)) * (tile_height + 22) for p in resolved.pages) + 45
    sheet = Image.new("RGB", (2 * width + 3 * gap, height), "#e8eef2")
    draw = ImageDraw.Draw(sheet)
    draw.text((gap, 11), "Phase 10C baseline", fill="#102A43")
    draw.text((width + 2*gap, 11), "Phase 10D adaptive", fill="#102A43")
    y = 32
    for i, page in enumerate(resolved.pages, 1):
        for j, n in enumerate(page.group.baseline_pages):
            with Image.open(_REFERENCE / f"{prefix}_slides" / f"{n:02d}.png") as image:
                image.thumbnail((width, tile_height))
                sheet.paste(image, (gap, y + j*(tile_height+22)))
            draw.text((gap, y + j*(tile_height+22) + tile_height + 3), f"10C slide {n}", fill="#102A43")
        with Image.open(_OUTPUT / f"{prefix}_slides" / f"{i:02d}.png") as image:
            image.thumbnail((width, tile_height))
            sheet.paste(image, (width + 2*gap, y))
        draw.text((width + 2*gap, y + tile_height + 3), f"10D slide {i}", fill="#102A43")
        y += len(page.group.baseline_pages) * (tile_height + 22)
    sheet.save(_OUTPUT / f"{prefix}_BEFORE_AFTER_CONTACT_SHEET.png")


def _metrics(pilot: AdaptivePilot, *, adaptive: bool) -> dict:
    pages = (tuple(p.geometry for p in pilot.resolved.pages) if adaptive else build_render_plan(
        pilot.baseline.source.spec, pilot.baseline.source.original_visuals
    ))
    deck = Presentation(BytesIO(pilot.rendered.content if adaptive else pilot.before))
    quality = [assess_visual_page(p) for p in pages if not p.picture]
    report = pilot.rendered.report if adaptive else pilot.baseline.result.report
    spec = pilot.baseline.source.spec
    return {
        "slides": len(pages), "instructional": len(quality), "reference": sum(bool(p.picture) for p in pages),
        "words": [q.words for q in quality], "median_words": median(q.words for q in quality),
        "max_words": max(q.words for q in quality), "sparse": sum(q.sparse for q in quality),
        "crowded": sum(q.crowded for q in quality),
        "mean_body_occupancy": round(sum(q.semantic_occupancy for q in quality) / len(quality) * 100, 2),
        "mean_ink_estimate": round(sum(q.ink_estimate for q in quality) / len(quality) * 100, 2),
        "total_powerpoint_objects": sum(len(s.shapes) for s in deck.slides),
        "editable_shapes_and_connectors": sum(len(s.shapes) for s in deck.slides) - len(report.originals),
        "connectors": len(report.connectors),
        "components": len(report.components), "protected_facets": sum(len(r.protected_facets) for r in spec.source_references),
        "source_evidence": len(spec.source_references), "originals": len(report.originals),
        "minimum_body": min(q.min_body_pt for q in quality if q.min_body_pt is not None),
        "minimum_prominent_parameter_pt": min(q.min_parameter_pt for q in quality if q.min_parameter_pt is not None),
        "maximum_parameter_card_text_pt": max(b.size for p in pages for c in p.cards for b in c.blocks
                                               if c.component.parameters),
        "candidate_rejections": sum(d.outcome == "rejected" for d in pilot.resolved.candidate_decisions) if adaptive else None,
    }


def _comparison(pilots: dict[str, AdaptivePilot], metrics: dict) -> str:
    lines = [
        "# Phase 10C versus Phase 10D", "", "**Review status** REVIEW REQUIRED", "",
        "Instructional pages include supporting teaching cards. Original artwork is counted separately. "
        "Words count visible body text. Occupancy uses body text boxes and the ink estimate uses measured text width and line height.",
        "", "| SOP | Metric | Phase 10C | Phase 10D |", "| --- | --- | ---: | ---: |",
    ]
    for prefix, versions in metrics.items():
        for key, value in versions["before"].items():
            lines.append(f"| {prefix} | {key.replace('_', ' ')} | {value if value is not None else '—'} | {versions['after'][key]} |")
    lines.extend(("", "## Original-to-adaptive page mapping", "",
                  "| SOP | Phase 10C page(s) | Phase 10D page | Layout | Reason |", "| --- | --- | ---: | --- | --- |"))
    for prefix, pilot in pilots.items():
        for i, p in enumerate(pilot.resolved.pages, 1):
            lines.append(f"| {prefix} | {', '.join(str(n) for n in p.group.baseline_pages)} | {i} | "
                         f"{p.geometry.layout} | {p.group.justification} |")
    lines.extend(("", "## Candidate decisions", ""))
    for prefix, pilot in pilots.items():
        lines.append(f"### {prefix}\n")
        changes = [d for d in pilot.resolved.candidate_decisions if d.outcome != "retained"]
        for d in changes:
            left = ", ".join(str(page) for page in d.baseline_pages)
            lines.append(f"- **{left}, {d.strategy}, {d.outcome}.** {d.reason}")
        if not changes:
            lines.append("The existing one-slide layout met the fit and semantic checks.")
        lines.append("")
    return "\n".join(lines) + "\n"


def _json(name: str, data: object) -> None:
    (_OUTPUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    originals = production_hashes()
    pilots = load_adaptive_pilots()
    mutations = _checks(pilots)
    _OUTPUT.mkdir(parents=True, exist_ok=True)
    validation, metrics, crosswalk = {}, {}, {}
    for prefix, pilot in pilots.items():
        content = pilot.rendered.content
        (_OUTPUT / f"{prefix}_VISUAL_TRAINING_ADAPTIVE.pptx").write_bytes(content)
        saved_report = verify_adaptive(pilot, (_OUTPUT / f"{prefix}_VISUAL_TRAINING_ADAPTIVE.pptx").read_bytes())
        if not saved_report.automated_checks_passed:
            raise ValueError("Adaptive PowerPoint failed saved-file validation.")
        preview = _render(prefix, content)
        if preview["slides_rendered"] == len(pilot.resolved.pages):
            _contact(prefix, pilot.resolved)
        metric = {"before": _metrics(pilot, adaptive=False), "after": _metrics(pilot, adaptive=True)}
        metrics[prefix] = metric
        validation[prefix] = {
            "saved_pptx": saved_report.model_dump(mode="json", exclude={"components", "connectors", "originals"}),
            "rendered_preview": preview, "phase10c_sha256": pilot.before_digest, "metrics": metric,
        }
        crosswalk[prefix] = {
            "components": [p.model_dump(mode="json") for p in saved_report.components],
            "connectors": [p.model_dump(mode="json") for p in saved_report.connectors],
            "originals": [p.model_dump(mode="json") for p in saved_report.originals],
            "resolved_pages": [{"page": i, "page_id": p.page_id, "group": p.group.model_dump(mode="json")}
                               for i, p in enumerate(pilot.resolved.pages, 1)],
        }
        if sha256((_REFERENCE / f"{prefix}_VISUAL_TRAINING.pptx").read_bytes()).hexdigest() != pilot.before_digest:
            raise AssertionError("A Phase 10C pilot changed.")
    if originals != production_hashes():
        raise AssertionError("Production PowerPoint changed.")
    _json("RESOLVED_PAGE_PLAN.json", {k: p.resolved.model_dump(mode="json") for k, p in pilots.items()})
    _json("ADAPTIVE_LAYOUT_VALIDATION.json", {"prototypes": validation, "mutations": mutations,
                                              "original_pptx_sha256": originals})
    _json("COMPONENT_PLACEMENT_CROSSWALK.json", crosswalk)
    (_OUTPUT / "PHASE10C_VS_PHASE10D_COMPARISON.md").write_text(_comparison(pilots, metrics), encoding="utf-8")
    rows = "\n".join(f"| {m['case']} | {m['gate']} | Held | {'; '.join(m['diagnostics'])} |" for m in mutations)
    (_OUTPUT / "LAYOUT_MUTATION_RESULTS.md").write_text(
        "# Phase 10D unsafe layout mutations\n\n"
        f"All {len(mutations)} mutations were held by independent resolution or saved-PPTX validation.\n\n"
        "| Mutation | Gate | Result | Diagnostics |\n| --- | --- | --- | --- |\n" + rows + "\n", encoding="utf-8",
    )


if __name__ == "__main__":
    main()

