"""Generate and inspect both isolated Phase 10C prototype decks."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE_TYPE
import pymupdf

from samples.phase10b_storyboards import StoryboardPilot, load_storyboard_pilots, mutation_cases
from src.ppt_builder.animation_com import AnimationUnavailable, _round_trip
from src.ppt_builder.animation_metadata import read_deck_state, verify_deck_preserved
from src.ppt_builder.animation_policy import AnimationOptions, Effect
from src.ppt_builder.visual_deck_layout import build_render_plan
from src.ppt_builder.visual_rendering import VisualRenderResult, render_visual_powerpoint
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.visual_pptx import validate_visual_powerpoint
from src.validation.visual_spec import VisualSpecRejected

_ROOT = Path(__file__).resolve().parents[1]
_OUTPUT = _ROOT / "samples/output/phase10c_pilot"
_PRIMARY = _ROOT / "samples/output/actual_ppt"
_EXPECTED_HASHES = {
    "SOP-ENG-047": "270f5d36bb3eeca693cd8f8620fa9e2a4caeccd09eabc1af89aa1fe223fa26bd",
    "SOP-WH-082": "1de12581dcaade1d977ea025c170c9ba6edbe789e8bbb2d08628b3cabe7ddada",
}
_PHASE9_IDS = {"ENG": (8, 12, 16, 17, 18, 19, 26, 27), "WH": (9,)}


@dataclass(frozen=True)
class RenderedPilot:
    source: StoryboardPilot
    artwork: dict[str, bytes]
    result: VisualRenderResult


def production_hashes() -> dict[str, str]:
    hashes = {sop: sha256((_PRIMARY / sop / "ACTUAL_PPT.pptx").read_bytes()).hexdigest() for sop in _EXPECTED_HASHES}
    if hashes != _EXPECTED_HASHES:
        raise ValueError("A primary deck differs from its archived Phase 9 SHA-256.")
    return hashes


def load_rendered_pilots() -> tuple[RenderedPilot, RenderedPilot]:
    production_hashes()
    rendered = []
    for source in load_storyboard_pilots():
        primary = _PRIMARY / source.spec.sop_id / "ACTUAL_PPT.pptx"
        images = {
            sha256(shape.image.blob).hexdigest(): shape.image.blob
            for slide in Presentation(primary).slides for shape in slide.shapes
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
        }
        artwork = {ref.asset_id: images[ref.content_sha256] for ref in source.spec.original_visual_references}
        result = render_visual_powerpoint(source.spec, source.plan, source.baseline,
                                          inventory=source.original_visuals, original_artwork=artwork)
        rendered.append(RenderedPilot(source, artwork, result))
    return rendered[0], rendered[1]


def _drop(shape) -> None:
    shape._element.getparent().remove(shape._element)


def _label(deck, fragment: str):
    return next(s for page in deck.slides for s in page.shapes
                if s.has_text_frame and fragment in s.text_frame.text)


def _replace_text(deck, old: str, new: str) -> None:
    shape = _label(deck, old)
    run = next(r for p in shape.text_frame.paragraphs for r in p.runs if old in r.text)
    run.text = run.text.replace(old, new, 1)


def _connector(deck):
    return next(s for page in deck.slides for s in page.shapes if s.shape_type == MSO_SHAPE_TYPE.LINE)


def _set_endpoint(connector, endpoint: str, **attributes: str) -> None:
    element = connector._element.xpath(f"./p:nvCxnSpPr/p:cNvCxnSpPr/a:{endpoint}")[0]
    for key, value in attributes.items():
        element.set(key, value)


def _bind_corruption(deck, operation: str) -> None:
    connector = _connector(deck)
    first = connector._element.xpath("./p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn")[0]
    last = connector._element.xpath("./p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn")[0]
    if operation == "reverse_order":
        start, end = dict(first.attrib), dict(last.attrib)
        _set_endpoint(connector, "stCxn", **end)
        _set_endpoint(connector, "endCxn", **start)
    elif operation == "redirected_edge":
        _set_endpoint(connector, "endCxn", id=first.get("id"))
    elif operation == "wrong_endpoint_site":
        _set_endpoint(connector, "endCxn", idx="0")
    else:
        last.getparent().remove(last)


MUTATIONS = {
    "changed_value": ("WH", "label_changed"), "changed_comparator": ("WH", "label_changed"),
    "missing_operating_condition": ("WH", "object_missing"), "removed_safety_instruction": ("ENG", "object_missing"),
    "removed_failure_response": ("ENG", "object_missing"), "changed_notification_role": ("ENG", "label_changed"),
    "reverse_order": ("ENG", "connector_binding"), "redirected_edge": ("ENG", "connector_binding"),
    "wrong_endpoint_site": ("ENG", "connector_binding"), "detached_edge": ("ENG", "connector_binding"),
    "missing_connector": ("ENG", "object_missing"), "invented_branch": ("WH", "unsupported_object"),
    "invisible_connector": ("WH", "connector_visibility"), "covered_parameter": ("WH", "object_layer_order"),
    "hidden_parameter": ("WH", "hidden_or_locked"), "removed_citation": ("ENG", "object_missing"),
    "removed_notes": ("ENG", "source_notes"), "changed_image_bytes": ("ENG", "artwork_integrity"),
    "changed_crop": ("ENG", "artwork_placement"), "changed_review_status": ("WH", "review_status"),
    "clipped_critical_text": ("WH", "text_clipping"), "off_slide_node": ("WH", "off_slide"),
    "duplicate_component_id": ("WH", "duplicate_object"),
}


def mutate_saved_deck(content: bytes, case: str) -> bytes:
    deck = Presentation(BytesIO(content))
    if case == "changed_value":
        _replace_text(deck, "≤ 20 kg", "≤ 19 kg")
    elif case == "changed_comparator":
        _replace_text(deck, "≤ 20 kg", "≥ 20 kg")
    elif case == "missing_operating_condition":
        _drop(_label(deck, "Manual lifting · per single operator"))
    elif case == "removed_safety_instruction":
        _drop(_label(deck, 'Retain the "OUT OF SERVICE" tag'))
    elif case == "removed_failure_response":
        _drop(_label(deck, "Abort handover immediately."))
    elif case == "changed_notification_role":
        _replace_text(deck, "Engineering Supervisor and QA", "Engineering Supervisor")
    elif case in {"reverse_order", "redirected_edge", "wrong_endpoint_site", "detached_edge"}:
        _bind_corruption(deck, case)
    elif case == "missing_connector":
        _drop(_connector(deck))
    elif case == "invented_branch":
        from pptx.util import Inches
        connector = deck.slides[0].shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(1), Inches(2), Inches(3), Inches(2))
        connector.name = "Invented path"
    elif case == "hidden_parameter":
        _label(deck, "≤ 20 kg")._element.xpath("./*/p:cNvPr")[0].set("hidden", "1")
    elif case == "invisible_connector":
        _connector(deck).line.fill.background()
    elif case == "covered_parameter":
        label = _label(deck, "≤ 20 kg")
        name = label.name.split("/", 1)[0]
        back = next(s for s in deck.slides[0].shapes if s.name == name)
        back._element.getparent().append(back._element)
    elif case == "removed_citation":
        _drop(next(s for s in deck.slides[0].shapes if s.name == "Chrome: source citation"))
    elif case == "removed_notes":
        deck.slides[0].notes_slide.notes_text_frame.text = ""
    elif case in {"changed_image_bytes", "changed_crop"}:
        pic = next(s for page in deck.slides for s in page.shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
        if case == "changed_crop":
            pic.crop_left = 0.1
        else:
            with Image.open(BytesIO(pic.image.blob)) as original:
                modified = original.convert("RGB")
            modified.putpixel((0, 0), tuple(255 - channel for channel in modified.getpixel((0, 0))))
            data = BytesIO()
            modified.save(data, "PNG")
            _, relationship = pic.part.get_or_add_image_part(BytesIO(data.getvalue()))
            pic._pic.blipFill.blip.rEmbed = relationship
    elif case == "changed_review_status":
        deck.core_properties.subject = "Approved"
    elif case == "clipped_critical_text":
        _label(deck, "≤ 20 kg").height = 120000
    elif case == "off_slide_node":
        next(s for s in deck.slides[0].shapes if s.name.startswith("VC-") and "/" not in s.name).left = deck.slide_width
    elif case == "duplicate_component_id":
        first, second, *_ = [s for s in deck.slides[0].shapes if s.name.startswith("VC-") and "/" not in s.name]
        second.name = first.name
    else:
        raise KeyError(case)
    buf = BytesIO()
    deck.save(buf)
    return buf.getvalue()


def _native_validation(pilot: RenderedPilot, content: bytes):
    source = pilot.source
    return validate_visual_powerpoint(content, source.spec, source.plan, source.baseline,
                                      inventory=source.original_visuals)


def _input_mutations(pilots: dict[str, RenderedPilot]) -> list[dict]:
    pilot = pilots["ENG"]
    eng, wh = pilot.source, pilots["WH"].source
    art = pilot.artwork
    cases = (
        ("pending_storyboard", eng.spec.model_copy(update={"validation_status": "pending"}), art, "spec_not_verified"),
        ("tampered_storyboard_duration", mutation_cases(eng.spec, wh.spec)["trial_duration_changed"],
         art, "component_semantics"),
        ("unverified_original_bytes", eng.spec, {**art, next(iter(art)): b"invalid image"}, "artwork_invalid"),
    )
    results = []
    for name, spec, artwork, diagnostic in cases:
        try:
            render_visual_powerpoint(spec, eng.plan, eng.baseline, inventory=eng.original_visuals,
                                     original_artwork=artwork)
        except VisualSpecRejected as exc:
            codes = sorted({item.code for item in exc.diagnostics})
            if diagnostic in codes:
                results.append({"case": name, "sop": "ENG", "status": "held", "diagnostics": codes})
                continue
            raise
        raise AssertionError(f"Input mutation {name} was accepted.")
    return results


def _animate(pilot: RenderedPilot, path: Path) -> str:
    from pptx import Presentation

    content = pilot.result.content
    source = pilot.source
    pages = build_render_plan(source.spec, source.original_visuals)
    deck = Presentation(BytesIO(content))
    animation = []
    for page, slide in zip(pages, deck.slides, strict=True):
        names = {shape.name for shape in slide.shapes}
        targets = {wire.start_component for wire in page.wires if wire.edge.kind == "next_step"} | {
            wire.end_component for wire in page.wires if wire.edge.kind == "next_step"
        }
        if page.layout == "Handover prerequisites":
            targets.clear()  # Keep the entire prerequisite diagram visible during review.
        effects = []
        for card in page.cards:
            key = card.component.component_id
            if key in targets:
                effects.append(Effect(key, "appear", "click", 0))
                effects.extend(Effect(f"{key}/text/{j}", "appear", "with_previous", 0)
                               for j in range(1, len(card.blocks) + 1) if f"{key}/text/{j}" in names)
                effects.extend(Effect(w.edge.edge_id, "appear", "with_previous", 0)
                               for w in page.wires if w.end_component == key and w.edge.kind == "next_step")
        animation.append(tuple(effects))
    if not any(animation):
        return "Static display retained. This storyboard has no linear action reveal group."
    try:
        with TemporaryDirectory(prefix="visual_anim_", ignore_cleanup_errors=True) as directory:
            draft = Path(directory) / "review.pptx"
            draft.write_bytes(content)
            _round_trip(draft, tuple(animation), AnimationOptions())
            candidate = draft.read_bytes()
        verify_deck_preserved(read_deck_state(content), read_deck_state(candidate))
        reviewed = _native_validation(pilot, candidate)
        if not reviewed.automated_checks_passed:
            raise VisualSpecRejected(reviewed.diagnostics)
        path.write_bytes(candidate)
        return f"Verified desktop PowerPoint round trip and {sum(len(x) for x in animation)} native effects."
    except AnimationUnavailable as exc:
        return f"Desktop animation unavailable. {exc} Static validation remains valid."
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Desktop animation was held. {exc} Static validation remains valid."


def _bounded_animation(prefix: str, output: Path) -> str:
    # A desktop COM connection can wait indefinitely on a session prompt.
    # Isolate only this optional step so both static prototypes remain usable.
    with TemporaryDirectory(prefix="visual_anim_worker_", ignore_cleanup_errors=True) as directory:
        candidate = Path(directory) / "animated.pptx"
        outcome = Path(directory) / "outcome.txt"
        try:
            subprocess.run(
                [sys.executable, "-B", "-m", "samples.phase10c_visual_training",
                 "--animation-worker", prefix, str(candidate), str(outcome)],
                cwd=_ROOT, capture_output=True, timeout=45, check=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            message = outcome.read_text(encoding="utf-8").strip()
            if candidate.is_file():
                output.write_bytes(candidate.read_bytes())
            return message
        except subprocess.TimeoutExpired:
            return "Desktop PowerPoint did not finish the 45-second animation check. Static validation remains valid."
        except (OSError, subprocess.SubprocessError) as exc:
            return f"Desktop PowerPoint animation worker was held ({type(exc).__name__}). Static validation remains valid."


def _render(prefix: str, content: bytes) -> dict:
    with TemporaryDirectory(prefix="visual_preview_", ignore_cleanup_errors=True) as directory:
        work = Path(directory)
        status, diagnostics, _ = inspect_rendered_deck(content, work, None)
        pdf = work / "training.pdf"
        if not pdf.is_file():
            return {"status": status, "diagnostics": [d.model_dump(mode="json") for d in diagnostics], "slides_rendered": 0}
        (_OUTPUT / f"{prefix}_VISUAL_TRAINING.pdf").write_bytes(pdf.read_bytes())
        folder = _OUTPUT / f"{prefix}_slides"
        folder.mkdir(exist_ok=True)
        tiles = []
        with pymupdf.open(pdf) as rendered:
            for i, page in enumerate(rendered, 1):
                scale = 1440 / page.rect.width
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                pixmap.save(folder / f"{i:02d}.png")
                thumb = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                thumb.thumbnail((416, 234))
                tiles.append(thumb)
        if tiles:
            cols = min(3, len(tiles))
            sheet = Image.new("RGB", (cols * 432 + 8, ((len(tiles) + cols - 1) // cols) * 260 + 8), "#e8eef2")
            draw = ImageDraw.Draw(sheet)
            for i, tile in enumerate(tiles):
                x, y = 8 + i % cols * 432, 8 + i // cols * 260
                sheet.paste(tile, (x, y))
                draw.text((x, y + tile.height + 3), f"{prefix} · slide {i + 1:02d}", fill="#102a43")
            sheet.save(_OUTPUT / f"{prefix}_CONTACT_SHEET.png")
    return {"status": status, "diagnostics": [d.model_dump(mode="json") for d in diagnostics],
            "slides_rendered": len(tiles)}


def _metrics(slide) -> tuple[int, int, int, float]:
    # Report deck-object text and bounding rectangles. Use the union of body boxes,
    # so overlaid text and card backings do not double-count slide area.
    boxes, words, genuine, symbols = [], 0, 0, 0
    for shape in slide.shapes:
        if shape.name.startswith(("Chrome:", "Decoration:")) or shape.name in {"Slide_Title", "Section_Title"}:
            continue
        if shape.shape_type == MSO_SHAPE_TYPE.LINE:
            genuine += bool(shape._element.xpath("./p:nvCxnSpPr/p:cNvCxnSpPr/a:stCxn") and
                            shape._element.xpath("./p:nvCxnSpPr/p:cNvCxnSpPr/a:endCxn"))
            continue
        if shape.name.startswith("Flow_Connector_"):
            symbols += 1
        if shape.has_text_frame:
            words += len(shape.text_frame.text.split())
        if shape.has_table:
            words += sum(len(c.text.split()) for c in shape.table.iter_cells())
        l, t, r, b = (v / 914400 for v in (shape.left, shape.top, shape.left + shape.width, shape.top + shape.height))
        l, t, r, b = max(0.60, l), max(1.57, t), min(12.73, r), min(6.77, b)
        if l < r and t < b:
            boxes.append((l, t, r, b))
    cols = sorted({x for l, _, r, _ in boxes for x in (l, r)})
    area = 0.0
    for left, right in zip(cols, cols[1:]):
        y_high = 0.0
        for y0, y1 in sorted((t, b) for l, t, r, b in boxes if l <= left and r >= right):
            area += max(0, y1 - max(y_high, y0)) * (right - left)
            y_high = max(y_high, y1)
    return words, genuine, symbols, round(100 * area / (12.13 * 5.20), 1)


def _comparison(pilots: dict[str, RenderedPilot]) -> str:
    lines = [
        "# Phase 9 versus Phase 10C review comparison", "", "**REVIEW REQUIRED**", "",
        "Phase 9 rows are from the original production decks. The pilots cover the selected teaching units, "
        "so totals represent different scopes. Body words exclude repeated chrome and slide titles. "
        "The footprint is the union of body shape bounds within a common viewport, including the native card "
        "backgrounds. Attached connectors require both native endpoint bindings.", "",
        "| Deck | Slide | Teaching layout | Body words | Attached connectors | Arrow symbols | Body footprint |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for prefix, pilot in pilots.items():
        original = Presentation(_PRIMARY / pilot.source.spec.sop_id / "ACTUAL_PPT.pptx")
        current = Presentation(BytesIO(pilot.result.content))
        for i in _PHASE9_IDS[prefix]:
            a, b, c, d = _metrics(original.slides[i - 1])
            lines.append(f"| {prefix} Phase 9 | {i} | Production body | {a} | {b} | {c} | {d}% |")
        pages = build_render_plan(pilot.source.spec, pilot.source.original_visuals)
        for i, (slide, page) in enumerate(zip(current.slides, pages, strict=True), 1):
            if page.picture:
                continue
            a, b, c, d = _metrics(slide)
            lines.append(f"| {prefix} Phase 10C | {i} | {page.layout} | {a} | {b} | {c} | {d}% |")
    lines.extend((
        "", "## Instructional differences", "",
        "- ENG shows individual operations connected in their verified sequence. Trial acceptance occupies a dedicated "
        "value area beside monitoring. The failed-trial response is its own condition-to-action visual, and a later "
        "handover slide displays the documented prerequisite and its three gated actions.",
        "- WH puts the per-operator 20 kg limit in a large editable card. The separate above-limit drum/bulk-container "
        "condition connects to the exact permitted handling alternatives.",
        "- Verbatim technical rows, checklist guidance and source pictures are separated from the flow as cited "
        "reference content. Editable card labels, arrow endpoints, source evidence and review status are audited after saving.",
        "- Body word counts and footprint help explain where information moved. Learner comprehension and readability "
        "at the intended teaching distance require SME/QA review.",
    ))
    return "\n".join(lines) + "\n"


def _json(filename: str, data: object) -> None:
    (_OUTPUT / filename).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    inputs = production_hashes()
    pilots = dict(zip(("ENG", "WH"), load_rendered_pilots(), strict=True))
    mutations = []
    input_mutations = _input_mutations(pilots)
    for case, (prefix, expect) in MUTATIONS.items():
        candidate = mutate_saved_deck(pilots[prefix].result.content, case)
        report = _native_validation(pilots[prefix], candidate)
        codes = sorted({item.code for item in report.diagnostics})
        if report.automated_checks_passed or expect not in codes:
            raise AssertionError(f"Saved-deck mutation {case} was not held with {expect}: {codes}")
        mutations.append({"case": case, "sop": prefix, "status": "held", "diagnostics": codes})
    _OUTPUT.mkdir(parents=True, exist_ok=True)
    validation, crosswalk, connections = {}, {}, {}
    for prefix, pilot in pilots.items():
        name = f"{prefix}_VISUAL_TRAINING"
        (_OUTPUT / f"{name}.pptx").write_bytes(pilot.result.content)
        report = pilot.result.report
        visual = _render(prefix, pilot.result.content)
        validation[prefix] = {"saved_pptx": report.model_dump(mode="json", exclude={"components","connectors","originals"}),
                              "rendered_preview": visual}
        crosswalk[prefix] = {"sop_id": report.sop_id, "pptx_sha256": report.pptx_sha256,
                             "components": [item.model_dump(mode="json") for item in report.components],
                             "originals": [item.model_dump(mode="json") for item in report.originals]}
        placements = {item.component_id: item for item in report.components}
        crosswalk[prefix]["nodes"] = [
            {"node_id": node.node_id, "component_id": node.component_id,
             "slide": placements[node.component_id].slide,
             "native_shape_id": placements[node.component_id].native_shape_id}
            for slide in pilot.source.spec.slides for node in slide.nodes
        ]
        connections[prefix] = {"sop_id": report.sop_id, "verified_count": len(report.connectors),
                               "connections": [item.model_dump(mode="json") for item in report.connectors]}
    for prefix in pilots:
        animation = "Static display retained for the source-backed handling decision."
        if prefix == "ENG":
            animation = (_bounded_animation(prefix, _OUTPUT / f"{prefix}_VISUAL_TRAINING_ANIMATED.pptx")
                         if validation[prefix]["rendered_preview"]["status"] == "passed"
                         else "Static animation check deferred because rendered text needs review.")
        validation[prefix]["animation"] = animation
    if production_hashes() != inputs:
        raise AssertionError("A primary production PowerPoint changed during the prototype.")
    _json("PPTX_OBJECT_CROSSWALK.json", crosswalk)
    _json("CONNECTOR_VERIFICATION.json", connections)
    _json("VISUAL_RENDER_VALIDATION.json", {"prototypes": validation, "saved_deck_mutations": mutations,
                                            "input_mutations": input_mutations,
                                            "original_pptx_sha256": inputs})
    (_OUTPUT / "PHASE9_VS_PHASE10C_COMPARISON.md").write_text(_comparison(pilots), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--animation-worker":
        _, _, prefix, candidate, outcome = sys.argv
        pilot = dict(zip(("ENG", "WH"), load_rendered_pilots(), strict=True))[prefix]
        Path(outcome).write_text(_animate(pilot, Path(candidate)), encoding="utf-8")
    else:
        main()

