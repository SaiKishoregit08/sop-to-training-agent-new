"""Run the opt-in Phase 10E review and report against preserved pilot files."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pymupdf
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE_TYPE
from pptx.util import Pt

from samples.phase10b_storyboards import StoryboardPilot, load_storyboard_pilots
from samples.phase10c_visual_training import _connector, _label, mutate_saved_deck, production_hashes
from src.core.config import Settings
from src.first_stage import pdf_inventory
from src.first_stage.classifier import load_category_template
from src.ingestion.parser import parse_sop_pdf_with_pdf_reader
from src.ppt_builder import styles
from src.ppt_builder.adaptive_visual_layout import ResolvedVisualPagePlan
from src.ppt_builder.teaching_units import ActivityScope, TeachingUnitError, prepare_teaching_units
from src.ppt_builder.visual_deck_layout import VisualLayoutError
from src.ppt_builder.visual_rendering import render_visual_powerpoint
from src.ppt_builder.visual_spec import VisualSlideSpec
from src.ppt_builder.visual_storyboard import VisualSourceError, build_visual_slide_spec
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import validate_source_grounding
from src.validation.visual_quality import VisualQualityReport, assess_visual_training
from src.validation.visual_spec import VisualSpecRejected, require_verified_visual_spec, validate_visual_slide_spec

_SAMPLES = Path(__file__).resolve().parent
BASELINE = _SAMPLES / "output/phase10d_pilot"
OUTPUT = _SAMPLES / "output/phase10e_validation"


@dataclass(frozen=True)
class Pilot:
    source: StoryboardPilot
    resolved: ResolvedVisualPagePlan
    content: bytes

    def assess(self, content: bytes | None = None, pdf: bytes | None = None) -> VisualQualityReport:
        source = self.source
        return assess_visual_training(self.content if content is None else content, source.spec, source.plan,
                                      source.baseline, inventory=source.original_visuals,
                                      resolved_plan=self.resolved, rendered_pdf=pdf)


def load_pilots() -> dict[str, Pilot]:
    resolved = json.loads((BASELINE / "RESOLVED_PAGE_PLAN.json").read_bytes())
    previous = json.loads((BASELINE / "ADAPTIVE_LAYOUT_VALIDATION.json").read_bytes())
    pilots = {}
    for prefix, source in zip(("ENG", "WH"), load_storyboard_pilots(), strict=True):
        spec_file = _SAMPLES / "output/phase10b_pilot" / f"{prefix}_VISUAL_SLIDE_SPEC.json"
        if source.spec != VisualSlideSpec.model_validate_json(spec_file.read_bytes()):
            raise ValueError(f"The archived {prefix} storyboard differs from its independently grounded reconstruction.")
        content = (BASELINE / f"{prefix}_VISUAL_TRAINING_ADAPTIVE.pptx").read_bytes()
        if sha256(content).hexdigest() != previous["prototypes"][prefix]["saved_pptx"]["pptx_sha256"]:
            raise ValueError(f"The Phase 10D manifest does not match the saved {prefix} PowerPoint.")
        pilots[prefix] = Pilot(source, ResolvedVisualPagePlan.model_validate(resolved[prefix]), content)
    return pilots


def render_preview(content: bytes) -> tuple[bytes | None, str]:
    with TemporaryDirectory(prefix="visual_quality_", ignore_cleanup_errors=True) as directory:
        path = Path(directory)
        status, diagnostics, _ = inspect_rendered_deck(content, path, None)
        pdf = path / "training.pdf"
        return (pdf.read_bytes() if pdf.is_file() else None,
                status + (". " + " ".join(item.message for item in diagnostics) if diagnostics else ""))


def _previews(key: str, pdf: bytes, report: VisualQualityReport) -> None:
    (OUTPUT / f"{key}_REVIEW.pdf").write_bytes(pdf)
    dest = OUTPUT / f"{key}_slides"
    dest.mkdir(exist_ok=True)
    with pymupdf.open(stream=pdf, filetype="pdf") as rendered:
        cols = min(len(rendered), 3)
        sheet = Image.new("RGB", (cols * 484 + 14, ((len(rendered)+cols-1)//cols) * 308 + 52), "#e9eef2")
        paint = ImageDraw.Draw(sheet)
        paint.text((14, 12), f"{report.fidelity.sop_id} / Phase 10E / REVIEW REQUIRED", fill="#102A43")
        for index, (page, review) in enumerate(zip(rendered, report.slides, strict=True)):
            scale = 1440 / page.rect.width
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            path = dest / f"{index+1:02d}.png"
            pixmap.save(path)
            x, y = 14 + index % cols * 484, 36 + index // cols * 308
            with Image.open(path) as slide:
                slide.thumbnail((470, 268))
                sheet.paste(slide, (x, y))
            priority = next((p for p in ("BLOCKER", "HIGH", "MEDIUM", "LOW")
                             if any(f.severity == p for f in review.findings)), "VISUAL REVIEW")
            paint.text((x, y + 272), f"{index+1:02d}  {priority}  {review.title[:65]}", fill="#102A43")
        sheet.save(OUTPUT / f"{key}_REVIEW_CONTACT_SHEET.png")


MUTATIONS = {
    "separated_condition_response": ("ENG", "misleading_condition_proximity"),
    "misleading_proximity_with_bound_xml": ("WH", "misleading_condition_proximity"),
    "line_through_technical_value": ("WH", "connector_crosses_text"),
    "covered_technical_value": ("WH", "covered_text"),
    "independent_actions_as_one_sequence": ("ENG", "unsupported_visual_edge"),
    "normal_styled_failure_response": ("ENG", "failure_response_styled_as_normal"),
    "changed_branch_label": ("ENG", "label_changed"),
    "wrong_comparison_operator": ("WH", "technical_value_changed"),
    "wrong_responsibility": ("ENG", "operational_label_missing"),
    "reduced_contrast": ("WH", "low_contrast"),
    "tiny_critical_text": ("WH", "tiny_critical_label"),
    "overflowing_card": ("WH", "text_overflow"),
    "correct_text_off_slide": ("WH", "hidden_or_off_slide_text"),
    "wrong_original_crop": ("ENG", "artwork_placement"),
    "illegible_original_form": ("ENG", "original_artwork_tiny"),
    "missing_technical_scope": ("WH", "technical_scope_missing"),
    "contradictory_value_duplicates": ("WH", "unsupported_comparison"),
    "reverse_display_order": ("ENG", "visual_reading_order_reversed"),
    "line_without_supported_binding": ("WH", "native_relationship_missing"),
    "instructions_in_notes_only": ("ENG", "operational_label_missing"),
}


def _card_labels(slide, label):
    cid = label.name.partition("/text/")[0]
    return next(item for item in slide.shapes if item.name == cid), [
        item for item in slide.shapes if item.name.startswith(cid + "/text/")
    ]


def _move_card(slide, label, dx=0, dy=0):
    card, labels = _card_labels(slide, label)
    for shape in (card, *labels):
        shape.left += dx
        shape.top += dy
    return card


def mutate_presentation(content: bytes, case: str) -> bytes:
    reused = {
        "covered_technical_value": "covered_parameter", "wrong_comparison_operator": "changed_comparator",
        "wrong_responsibility": "changed_notification_role", "wrong_original_crop": "changed_crop",
        "missing_technical_scope": "missing_operating_condition", "line_without_supported_binding": "detached_edge",
    }
    if case in reused:
        return mutate_saved_deck(content, reused[case])
    deck = Presentation(BytesIO(content))
    if case == "separated_condition_response":
        slide = deck.slides[3]
        label = _label(deck, "Abort handover immediately.")
        response = _move_card(slide, label, dx=Pt(122), dy=Pt(42))
        wire = next(s for s in slide.shapes if s.shape_type == MSO_SHAPE_TYPE.LINE)
        wire.end_connect(response, 1)
    elif case == "misleading_proximity_with_bound_xml":
        slide = deck.slides[0]
        wire = _connector(deck)
        condition, _ = _card_labels(slide, _label(deck, "> 20 kg"))
        response, _ = _card_labels(slide, _label(deck, "Must be moved using"))
        condition.width -= Pt(62)
        response.left += Pt(30)
        wire.begin_connect(condition, 3)
        wire.end_connect(response, 1)
    elif case == "line_through_technical_value":
        label, wire = _label(deck, "≤ 20 kg"), _connector(deck)
        label.top = wire.begin_y - Pt(18)
        label.left = min(wire.begin_x, wire.end_x) - Pt(10)
    elif case == "independent_actions_as_one_sequence":
        original = _label(deck, "Count and record all SS 316 tools")
        slide = deck.slides[1]
        action, _ = _card_labels(slide, _label(deck, "Reinstall all guards"))
        copy = slide.shapes.add_textbox(Pt(42), Pt(356), Pt(400), Pt(62))
        copy.name = "Pre-maintenance action pasted into post-maintenance sequence"
        copy.text_frame.text = original.text_frame.text
        wire = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, copy.left, copy.top, action.left, action.top)
        wire.name = "Unsupported pre-maintenance to post-maintenance transition"
        wire.begin_connect(copy, 0)
        wire.end_connect(action, 2)
    elif case == "normal_styled_failure_response":
        card, _ = _card_labels(deck.slides[3], _label(deck, "Abort handover immediately."))
        card.fill.fore_color.rgb = styles.LIGHT
    elif case == "changed_branch_label":
        _, labels = _card_labels(deck.slides[3], _label(deck, "Abort handover immediately."))
        labels[0].text_frame.paragraphs[0].runs[0].text = "SUCCESS PATH"
    elif case in {"reduced_contrast", "tiny_critical_text", "overflowing_card", "correct_text_off_slide",
                  "contradictory_value_duplicates"}:
        label = _label(deck, "≤ 20 kg")
        paragraph = label.text_frame.paragraphs[0]
        if case == "reduced_contrast":
            paragraph.font.color.rgb = styles.LIGHT
        elif case == "tiny_critical_text":
            paragraph.font.size = Pt(7)
        elif case == "overflowing_card":
            paragraph.runs[0].text = (paragraph.text + " ") * 27
        elif case == "correct_text_off_slide":
            label.left = deck.slide_width + Pt(30)
        else:
            paragraph.runs[0].text += " AND ≥ 20 kg"
    elif case == "illegible_original_form":
        picture = next(s for s in deck.slides[-1].shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
        picture.width //= 3
        picture.height //= 3
    elif case == "reverse_display_order":
        a, b = _label(deck, "Reinstall all guards"), _label(deck, "Remove all spent rags")
        delta = b.left - a.left
        _move_card(deck.slides[1], a, dx=delta)
        _move_card(deck.slides[1], b, dx=-delta)
    elif case == "instructions_in_notes_only":
        label = _label(deck, "Abort handover immediately.")
        slide = deck.slides[3]
        slide.notes_slide.notes_text_frame.text += "\n" + label.text_frame.text
        label._element.getparent().remove(label._element)
    else:
        raise KeyError(case)
    buffer = BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def generalization() -> list[dict]:
    from tests.test_actual_ppt import _multipart_steps
    from tests.test_phase83_acceptance import cleaning_pdf

    fixtures = (
        ("SOP-TEST-833", "T05-02", "Cleaning sequence, stated residue response, drying criterion and cleaning log",
         cleaning_pdf(), (ActivityScope(sequence=("M04-REQ-001", "M06-REQ-001"), references=("M05-REQ-001",)),
                          ActivityScope(references=("M07-REQ-001",)))),
        ("SOP-TEST-904", "T05-01", "Cross-page fixture positioning requirement, adjustment limit and setup log",
         _multipart_steps(), (ActivityScope(sequence=("M04-REQ-001", "M04-REQ-002")),
                              ActivityScope(references=("M07-REQ-001",)))),
    )
    results = []
    for sop, category, purpose, document, scope in fixtures:
        with TemporaryDirectory(prefix="quality_fixture_") as directory:
            root = Path(directory)
            pdf_path = root / f"{sop}.pdf"
            pdf_path.write_bytes(document)
            parsed = parse_sop_pdf_with_pdf_reader(pdf_path, root)
            settings = Settings(_env_file=None)
            with patch.object(pdf_inventory, "classify_sop", return_value=load_category_template(category).classification):
                package = pdf_inventory.extract_pdf_inventory(parsed, settings)
            grounding = validate_source_grounding(parsed, package, strict=True, raise_on_strict=False,
                                                  verify_claims=True, verify_sequence=True)
        row = {"sop": sop, "structure": purpose, "grounding": grounding.status}
        stage = "Teaching-unit source eligibility"
        try:
            plan = prepare_teaching_units(package, grounding, settings, scope=scope)
            stage = "Phase 10B semantic visual representation"
            pending = build_visual_slide_spec(plan)
            spec = require_verified_visual_spec(validate_visual_slide_spec(pending, plan, plan))
            stage = "Connected visual composition and saved-file validation"
            rendered = render_visual_powerpoint(spec, plan, plan)
        except (TeachingUnitError, VisualSourceError, VisualLayoutError, VisualSpecRejected) as exc:
            row.update(status="Unsupported and held", detail=f"{stage}. {exc}")
        else:
            pdf, status = render_preview(rendered.content)
            report = assess_visual_training(rendered.content, spec, plan, plan, rendered_pdf=pdf)
            fallback = any(c.kind == "source_reference" for s in spec.slides for c in s.components)
            if report.automated_disposition == "held":
                outcome = "Unsupported and held"
            elif pdf is None:
                outcome = "Not tested"
            else:
                outcome = "Supported with readable fallback" if fallback else "Supported and validated"
            blocking = ", ".join(sorted({f.code for f in report.findings if f.severity in {"HIGH", "BLOCKER"}}))
            row.update(status=outcome, detail=f"{len(report.slides)} slide(s), {len(report.relationships)} verified relationship(s). "
                       f"LibreOffice {status}." + (f" Held findings {blocking}." if blocking else ""))
        results.append(row)
    return results


def _write_json(name: str, value) -> None:
    (OUTPUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    previous = {path.relative_to(BASELINE): sha256(path.read_bytes()).hexdigest()
                for path in BASELINE.rglob("*") if path.is_file()}
    original_hashes = production_hashes()
    pilots = load_pilots()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    reports = {}
    for prefix, pilot in pilots.items():
        pdf, render_status = render_preview(pilot.content)
        report = pilot.assess(pdf=pdf)
        if pdf is None or render_status != "passed" or not report.fidelity.automated_checks_passed:
            raise ValueError(f"{prefix} baseline verification or rendering failed. {render_status}. {report.fidelity.diagnostics}")
        _previews(prefix, pdf, report)
        reports[prefix] = report
    _write_json("INSTRUCTIONAL_QUALITY_REPORT.json", {p: r.model_dump(mode="json") for p, r in reports.items()})
    _write_json("VISUAL_SEMANTICS_VALIDATION.json", {p: {"saved_deck_fidelity": r.fidelity.model_dump(mode="json"),
                 "relationship_checks": r.relationships, "findings": [f.model_dump(mode="json") for f in r.findings
                 if f.domain in {"source_fidelity", "visual_semantics"}]} for p, r in reports.items()})
    _write_json("READABILITY_AND_GEOMETRY_REPORT.json", {p: {"render_evidence": r.render_evidence,
                "slides": [{"slide": s.slide, "title": s.title, "measurements": s.measurements, "artwork": s.artwork,
                            "findings": [f.model_dump(mode="json") for f in s.findings
                                         if f.domain in {"readability", "artwork", "instructional"}]} for s in r.slides]}
                for p, r in reports.items()})

    rows = []
    for case, (prefix, expected) in MUTATIONS.items():
        pilot = pilots[prefix]
        mutated = pilot.assess(mutate_presentation(pilot.content, case))
        relevant = [f for f in mutated.findings if f.code == expected]
        if mutated.automated_disposition != "held" or not any(f.severity in {"BLOCKER", "HIGH"} for f in relevant):
            raise ValueError(f"Unsafe mutation {case} missed its expected diagnostic {expected}. "
                             f"Found {', '.join(sorted({f.code for f in mutated.findings}))}.")
        item = relevant[-1]
        rows.append(f"| {case.replace('_', ' ')} | {prefix} | {item.severity} | `{expected}` | {item.correction} |")
    (OUTPUT / "NEGATIVE_MUTATION_RESULTS.md").write_text(
        "# Phase 10E saved-PowerPoint mutations\n\n"
        f"All {len(rows)} mutations were held. The table shows the targeted finding and how to correct it.\n\n"
        "| Unsafe change | Pilot | Severity | Finding | Correction |\n| --- | --- | --- | --- | --- |\n"
        + "\n".join(rows) + "\n", encoding="utf-8")

    examples = generalization()
    fixture_rows = [f"| {e['sop']} | {e['structure']} | {e['grounding']} | {e['status']} | {e['detail']} |" for e in examples]
    (OUTPUT / "GENERALIZATION_TEST_RESULTS.md").write_text(
        "# Generalization beyond the production pilots\n\n"
        "Two existing synthetic SOP fixtures passed through First Stage inventory and strict grounding with offline category routing. "
        "Their clauses and limits came from the fixture PDFs. The selected teaching scopes do not constitute full-deck generation.\n\n"
        "| Fixture | Structure | Source grounding | Result | Evidence |\n| --- | --- | --- | --- | --- |\n"
        + "\n".join(fixture_rows) + "\n\n"
        "**Not tested** Additional real SOPs, scan-only sources in this visual workflow, and representative 120-page SOPs. "
        "The repository contains only the two authorized pilot SOP PDFs. The synthetic fixtures establish bounded coverage.\n",
        encoding="utf-8")

    if previous != {path.relative_to(BASELINE): sha256(path.read_bytes()).hexdigest()
                    for path in BASELINE.rglob("*") if path.is_file()} or original_hashes != production_hashes():
        raise AssertionError("A Phase 10D artifact or Phase 9 production deck changed.")


if __name__ == "__main__":
    main()
