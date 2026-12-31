"""Reproduce the source-reviewed corrections to the SOP-ENG-047 sample deck."""

import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
from pptx import Presentation
from pptx.util import Inches, Pt

from src.core.schemas import IntermediateJSONPackage
from src.core.source_visuals import SourceVisualInventory
from src.ingestion.parser import parse_sop_pdf_with_pdf_reader
from src.ppt_builder.composition import requirement_values
from src.ppt_builder.layouts import line_count, line_height
from src.ppt_builder.rendering import _rectangle, _text
from src.ppt_builder.styles import AMBER, INK, LIGHT, MUTED, NAVY, RED, TEAL, WHITE, style_text
from src.ppt_builder.validation import ShapeEvidence
from src.ppt_builder.visuals import VisualTraceabilityReport
from src.prompt_engine.compiler import format_page_citation
from src.validation.final_pptx import capture_deck_expectations, validate_saved_deck
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import validate_source_grounding


SAMPLES = Path(__file__).resolve().parent
BASE = SAMPLES / "output/SOP-ENG-047_CONTENT_REVIEW"
OUTPUT = SAMPLES / "output/SOP-ENG-047_INSTRUCTIONAL_CORRECTIONS"
PREFIX = "SOP-ENG-047"
WIDTH = 12.13
LEFT = 0.60
PRE_PM_COUNT = "100% tools accounted"
ABNORMAL_NOISE = "no abnormal noise"
BEARING_RESPONSE = "Abort run; initiate breakdown repair"
AFFECTED = (1, 3, 7, 8, 9, 10, 11, 13, 14, 15, 16, 18, 19, 20, 21, 22, 23, 24, 25, 33, 34)
LIMITS = ("≤ 65 °C", "65 °C", "15-minute", "2 seconds", "100%", "0 bar", "70% v/v", "Class 0",
          "Grade D/C", "5–50 N·m", "18–22 N·m", "8–12 mm", "4.0–4.5 bar", "80–250 Pa",
          "180 / 365 calendar days", "90 calendar days", "30 calendar days", "±5 calendar days",
          "±10 calendar days", "±15 calendar days", "0 days", "24 hours", "same shift",
          "7 years", "1 year past equipment retirement", "whichever is longer")


def must(condition, message):
    if not condition:
        raise ValueError(message)


def cells(shape):
    return tuple(tuple(cell.text for cell in row.cells) for row in shape.table.rows) if shape.has_table else (
        (shape.text,),
    )


def named(slide, name):
    return next(shape for shape in slide.shapes if shape.name == name)


def geometry(shape, x, y, width, height):
    shape.left, shape.top, shape.width, shape.height = (Inches(value) for value in (x, y, width, height))


def format_block(shape, value, *, size=16, color=INK, heading=True, highlights=LIMITS):
    style_text(shape.text_frame, value, size=size, color=color, emphasize_lines=True,
               emphasize_heading=heading, highlights=highlights)
    for paragraph in shape.text_frame.paragraphs:
        if paragraph.text.startswith("Source: "):
            paragraph.font.size = Pt(11)
            paragraph.line_spacing = Pt(line_height(11) * 72)


def card(slide, name, x, y, width, height, value, *, fill=LIGHT, color=INK, size=16):
    shape = _rectangle(slide, name, x, y, width, height, fill)
    format_block(shape, value, color=color, size=size)
    return shape


def move_card(shape, x, y, width, height, *, title=None, size=16, highlights=LIMITS):
    text = shape.text
    if title is not None:
        text = title + "\n" + text.split("\n", 1)[1]
    geometry(shape, x, y, width, height)
    format_block(shape, text, size=size, highlights=highlights)


def title(slide, value):
    shape = next(shape for shape in slide.shapes if shape.name in {"Slide_Title", "Section_Title"})
    style_text(shape.text_frame, value, size=26, color=NAVY, bold=True)


def audit_index(deck, package):
    """Map the original exact requirements and annexures to their validated cells."""
    audits = {}
    for module in package.modules:
        for req in module.requirements:
            if req.eligibility.include_in_ppt:
                citation = f"{req.source.section} | {format_page_citation(req.source)}"
                audits[f"{req.req_id} | {citation}"] = [*requirement_values(req), citation]
    for annex in package.annexures:
        citation = f"{annex.source.section} | {format_page_citation(annex.source)}"
        audits[f"Annexure: {annex.annexure_id} | {citation}"] = [annex.annexure_id, annex.title, annex.purpose, citation]
    indexed = {}
    for slide in deck.slides:
        if not slide.has_notes_slide:
            continue
        notes = slide.notes_slide.notes_text_frame.text.splitlines()
        for audit in notes:
            if audit not in audits:
                continue
            matches = [(shape.shape_id, i, len(matrix))
                       for shape in slide.shapes if shape.has_table or shape.has_text_frame
                       for matrix in (cells(shape),) for i, row in enumerate(matrix)
                       if all(any(value in cell for cell in row) for value in audits[audit])]
            must(len(matches) == 1, f"Cannot verify unique original evidence for {audit}.")
            shape_id, row_index, row_count = matches[0]
            indexed.setdefault((slide.slide_id, shape_id), [[] for _ in range(row_count)])[row_index].append(audit)
    must({audit for rows in indexed.values() for row in rows for audit in row} == set(audits),
         "Baseline audit does not cover every eligible requirement and annexure.")
    return indexed


def add_audits(index, slide, shape, audits):
    index[slide.slide_id, shape.shape_id] = [audits]
    notes = slide.notes_slide.notes_text_frame
    notes.text = "\n".join(dict.fromkeys([*notes.text.splitlines(), *audits]))


def render_evidence(deck, index):
    for slide in deck.slides:
        for shape in slide.shapes:
            audits = index.get((slide.slide_id, shape.shape_id))
            if not audits:
                continue
            if shape.name == "Decision source":
                # One compact citation serves distinct controls. A shared citation
                # alone does not make the controls aliases of one another.
                for audit in audits[0]:
                    yield ShapeEvidence(slide, shape, cells(shape), (audit,))
            else:
                yield ShapeEvidence(slide, shape, cells(shape), tuple("\n".join(row) for row in audits))


def improve_tables(deck):
    widths = (2.60, 4.82, 2.70, 2.01)
    for number in (7, 8, 9, 18, 19, 20, 21):
        table = named(deck.slides[number - 1], "Technical_Table").table
        before = tuple(tuple(cell.text for cell in row.cells) for row in list(table.rows)[1:])
        headings = (("Equipment / tool", "Asset IDs or approved specification", "Required control", "Source")
                    if number < 18 else ("Inspection / parameter", "Frequency and acceptance criteria",
                                         "Required response", "Source"))
        for column, width in zip(table.columns, widths, strict=True):
            column.width = Inches(width)
        for i, row in enumerate(table.rows):
            values = headings if i == 0 else before[i - 1]
            needed = []
            for j, (cell, value) in enumerate(zip(row.cells, values, strict=True)):
                size = 14 if i == 0 else 11 if j == 3 else 17
                bold = i == 0 or j == 0
                style_text(cell.text_frame, value, size=size, bold=bold,
                           color=WHITE if i == 0 else MUTED if j == 3 else INK,
                           highlights=LIMITS if i and j in (1, 2) else ())
                needed.append(sum(line_count(part, widths[j], size, bold) for part in value.splitlines())
                              * line_height(size))
            row.height = Inches(max(needed) + 0.32)
        must(before == tuple(tuple(cell.text for cell in row.cells) for row in list(table.rows)[1:]),
             f"Original cells changed on slide {number}.")


def revise(deck, index, inventory, visual_report):
    slide = deck.slides[0]
    for shape in slide.shapes:
        if shape.name == "Content: requirement" and "Approval status:" in shape.text:
            format_block(shape, shape.text.replace("Approval status:", "Source SOP approval status:")
                         .replace("Approved by:", "Source SOP approved by:")
                         .replace("Approval date:", "Source SOP approval date:"), heading=False)
    card(slide, "Training deck review status", LEFT, 6.30, WIDTH, 0.51,
         "Training deck: REVIEW REQUIRED  •  Synthetic GxP test document  •  Source p. 1", color=TEAL, size=15)
    source_box = next(shape for shape in slide.shapes if shape.name == "Content: requirement"
                      and shape.text.startswith("Source document:"))
    source_box.top, source_box.height = Inches(5.32), Inches(0.97)
    format_block(source_box, source_box.text, size=15, heading=False)

    slide = deck.slides[2]
    purpose, scope = [shape for shape in slide.shapes if shape.name == "Content: requirement"]
    title(slide, "Identify where this SOP applies")
    move_card(purpose, LEFT, 1.55, 5.87, 3.20, title="Purpose")
    scope_lines = scope.text.splitlines()
    exclusion = scope_lines.pop(2)
    format_block(scope, "\n".join(scope_lines), heading=True)
    geometry(scope, 6.66, 1.55, 6.07, 3.20)
    divider = named(slide, "Decoration: row divider")
    divider.element.getparent().remove(divider.element)
    excluded = card(slide, "Explicit scope exclusions", LEFT, 4.92, WIDTH, 1.60,
                    "Outside this SOP’s scope\n" + exclusion.removeprefix("Exception: ") + "\n" + scope_lines[-1],
                    fill=AMBER)
    add_audits(index, slide, excluded, index[slide.slide_id, scope.shape_id][0])
    improve_tables(deck)

    slide = deck.slides[9]
    title(slide, "Verify permits, isolation and PPE")
    names = [f"Critical_Warning_{i:02}" for i in range(1, 4)]
    stop, loto, permit = (named(slide, name) for name in names)
    move_card(permit, LEFT, 1.53, 5.87, 2.15, title="Before work · Obtain signed permits")
    move_card(loto, 6.70, 1.53, 6.03, 2.15, title="Before inspection · Isolate and test zero energy")
    move_card(stop, LEFT, 3.91, WIDTH, 1.48, title="STOP · Verify zero energy before access")
    for i, shape in enumerate((stop, loto, permit), 1):
        accent = named(slide, f"Critical_Accent_{i:02}")
        geometry(accent, shape.left.inches - 0.07, shape.top.inches, 0.065, shape.height.inches)
    card(slide, "PPE source pointer", LEFT, 5.61, WIDTH, 0.69,
         "PPE · Use the task and area requirements on slide 11 (SOP §6.3, p. 3).",
         size=15)

    slide = deck.slides[10]
    title(slide, "Select PPE and protect product surfaces")
    move_card(named(slide, "Critical_Warning_01"), LEFT, 1.48, WIDTH, 1.67,
              title="Select PPE for the task and area",
              highlights=(*LIMITS, "safety shoes", "impact-resistant safety goggles",
                          "cut-resistant gloves", "Grade D/C manufacturing suites"))
    move_card(named(slide, "Critical_Warning_02"), LEFT, 3.38, WIDTH, 1.67,
              title="Apply lubricant safely and wipe excess immediately",
              highlights=(*LIMITS, "clean, dedicated applicators", "wipe excess oil immediately",
                          "no lubricant contacts product-facing surfaces"))
    geometry(named(slide, "Critical_Accent_01"), 0.53, 1.48, 0.065, 1.67)
    geometry(named(slide, "Critical_Accent_02"), 0.53, 3.38, 0.065, 1.67)

    slide = deck.slides[12]
    ready, tag = (named(slide, f"Procedure_Step_{i:02}") for i in (1, 2))
    move_card(ready, 0.98, 1.48, 11.75, 1.68, title="4. Count and record pre-PM tools")
    format_block(ready, ready.text + f"\nFORM-ENG-047-A · pre-PM acceptance (row 2, p. 6): {PRE_PM_COUNT}",
                 highlights=(*LIMITS, PRE_PM_COUNT))
    move_card(tag, 0.98, 3.38, 11.75, 1.58, title="5. Affix the red maintenance status tag",
              highlights=(*LIMITS, "UNDER MAINTENANCE — DO NOT OPERATE", "equipment ID, date, time, and technician initials"))
    geometry(next(shape for shape in slide.shapes if shape.name == "Decoration: row divider"),
             0.73, 3.26, 11.49, 0.012)
    markers = [shape for shape in slide.shapes if shape.name == "Decoration: track marker"]
    markers[1].top = Inches(3.55)

    slide = deck.slides[13]
    title(slide, "Inspect guards, seals and the drive")
    for i, heading, cues in (
        (1, "1. Inspect exterior and guards", ("safety interlock switches", "cracks, corrosion")),
        (2, "2. Inspect seals, gaskets and filters", ("tears, hardening, discoloration, or air bypass",
                                                     "verified USP Class VI spares")),
        (3, "3. Check the drive belt, chain and bearings", ("under moderate thumb pressure", "NSF H1 grease only")),
    ):
        shape = named(slide, f"Flow_Node_{i:02}")
        move_card(shape, shape.left.inches, shape.top.inches, shape.width.inches, shape.height.inches,
                  title=heading, highlights=(*LIMITS, *cues))

    failure_slide = deck.slides[22]
    failure = named(failure_slide, "Critical_Warning_01")
    slide = deck.slides[14]
    title(slide, "Reassemble, run the trial and check acceptance")
    move_card(named(slide, "Flow_Node_01"), LEFT, 1.50, 5.00, 2.64,
              title="4. Check torque and pneumatics", size=15)
    move_card(named(slide, "Flow_Node_02"), LEFT, 4.40, 5.00, 2.41,
              title="5. Reassemble and reconcile tools", size=15)
    geometry(named(slide, "Flow_Connector_01"), 3.01, 4.18, 0.18, 0.18)
    # The 5 → 6 progression moves right across the two columns. Numbering and
    # the native reveal order provide the cue without a misleading down arrow.
    arrow = named(slide, "Flow_Connector_02")
    arrow.element.getparent().remove(arrow.element)
    trial = named(slide, "Flow_Node_03")
    move_card(trial, 5.78, 1.50, 6.95, 2.53, title="6. Run the no-load trial")
    format_block(trial, trial.text + f"\nFORM-ENG-047-A · trial acceptance (row 7, p. 6): {ABNORMAL_NOISE}",
                 size=15, highlights=(*LIMITS, ABNORMAL_NOISE))
    decision = card(slide, "Flow_Node_04", 5.78, 4.10, 6.95, 2.70,
                    "Failed interlock or high bearing temperature\n" + failure.text.split("\n", 1)[1], fill=AMBER)
    format_block(decision, decision.text + f"\nBearing temperature (§7.3, p. 5) · {BEARING_RESPONSE}",
                 highlights=(*LIMITS, "abort handover immediately", "OUT OF SERVICE",
                             "notify Engineering Supervisor and QA", BEARING_RESPONSE))
    add_audits(index, slide, decision, index[failure_slide.slide_id, failure.shape_id][0])

    slide = deck.slides[15]
    title(slide, "Coordinate cleaning and hand over only after verification")
    move_card(named(slide, "Flow_Node_01"), LEFT, 1.69, WIDTH, 1.78,
              title="7. Coordinate cleaning if product-contact areas were opened",
              highlights=(*LIMITS, "whenever any product-contact surface or interior chamber was opened"))
    geometry(named(slide, "Flow_Connector_01"), 6.58, 3.58, 0.18, 0.18)
    move_card(named(slide, "Flow_Node_02"), LEFT, 3.86, WIDTH, 1.90,
              title="8. Verify satisfactory results before changing the tag",
              highlights=(*LIMITS, "satisfactory trial-run results and supervisor verification", "NEXT PM DUE",
                          "joint handover sign-off"))
    _text(slide, "Trial escalation pointer", LEFT, 5.93, WIDTH, 0.45,
          "See slide 15 for the failed-trial decision and source checklist criterion.",
          size=13, color=MUTED, bold=True)

    slide = deck.slides[21]
    title(slide, "Choose the response that matches the condition")
    decision_rows(slide, index)
    title(failure_slide, "Respond to trial faults and repeated breakdowns")
    move_card(failure, LEFT, 1.49, WIDTH, 1.62, title="Trial interlock or bearing limit failure · Repeat of slide 15",
              highlights=(*LIMITS, "abort handover immediately", "OUT OF SERVICE", "notify Engineering Supervisor and QA"))
    move_card(named(failure_slide, "Critical_Warning_02"), LEFT, 3.33, WIDTH, 1.61,
              title="Recurring breakdowns · Initiate CAPA",
              highlights=(*LIMITS, "3 or more", "similar failure mode", "90-day rolling period"))
    geometry(named(failure_slide, "Critical_Accent_01"), 0.53, 1.49, 0.065, 1.62)
    geometry(named(failure_slide, "Critical_Accent_02"), 0.53, 3.33, 0.065, 1.61)

    slide = deck.slides[23]
    title(slide, "Record and verify the work at the required times")
    headings = ("At execution · Complete Form A", "On the same shift · Update Form B",
                "Within 24 hours · Supervisor check and signature  /  Monthly · QA audit")
    for shape, heading in zip((shape for shape in slide.shapes if shape.name == "Content: requirement"),
                              headings, strict=True):
        format_block(shape, heading + "\n" + shape.text.split("\n", 1)[1], highlights=(
            *LIMITS, "permanent blue or black ink", "monthly audits", "at the time of execution"))
    _text(slide, "Form locations", LEFT, 6.10, WIDTH, 0.47,
          "Original forms and readable field details are on slides 33–34.", size=14, color=TEAL, bold=True)

    slide = deck.slides[24]
    title(slide, "Archive the records for the longer retention period")
    record, recap = (shape for shape in slide.shapes if shape.name == "Content: requirement")
    format_block(record, record.text, highlights=(*LIMITS, "controlled Engineering/QA archive"))
    format_block(recap, "Find the controls at the point of use\nReadiness and safety (10–13)\n"
                 "Execute and hand over (14–16)\nAcceptance and deviations (18–23)\n"
                 "Records and original forms (24–25, 33–34)", color=MUTED)
    recap.height = Inches(1.85)
    show_form_details(deck, inventory, visual_report)


def decision_rows(slide, index):
    """Keep each original clause as exact, ordered fragments in editable branches."""
    rows = [named(slide, f"Critical_Warning_{n:02}") for n in range(1, 4)]
    branches = []
    for shape, match in zip(rows, ("requires documentation", "immediately place", "is exempt"), strict=True):
        audit = index.pop((slide.slide_id, shape.shape_id))[0]
        _, statement, source = shape.text.splitlines()
        statements = statement.split(". ", 1) if shape is rows[0] else [statement]
        for i, piece in enumerate(statements):
            boundary = match if not i else "halt maintenance"
            offset = piece.index(boundary)
            suffix = ". " if len(statements) > 1 and not i else ""
            branches.append((piece[:offset], piece[offset:] + suffix, audit, source))
        shape.element.getparent().remove(shape.element)
    for n in range(1, 4):
        accent = named(slide, f"Critical_Accent_{n:02}")
        accent.element.getparent().remove(accent.element)
    _text(slide, "Branch column: condition", LEFT, 1.47, 4.52, 0.39, "SOURCE CONDITION", size=13, bold=True, color=TEAL)
    _text(slide, "Branch column: action", 5.27, 1.47, 7.46, 0.39, "REQUIRED RESPONSE", size=13, bold=True, color=TEAL)
    y = 1.90
    for n, ((condition, action, audit, source), height) in enumerate(
        zip(branches, (1.04, 1.11, 1.24, 1.10), strict=True), 1
    ):
        for label, text, x, width, fill in (
            ("Condition", condition, LEFT, 4.52, LIGHT),
            ("Action", action, 5.27, 7.46, AMBER if n in (2, 3) else LIGHT),
        ):
            shape = card(slide, f"Decision {n} · {label}", x, y, width, height, text, fill=fill, size=15)
            format_block(shape, text, size=15, heading=False)
            add_audits(index, slide, shape, audit)
        y += height + 0.07
    source = card(slide, "Decision source", LEFT, 6.65, WIDTH, 0.26, source, fill=WHITE, size=11)
    source.text_frame.margin_top = source.text_frame.margin_bottom = Pt(0)
    for audit in dict.fromkeys(audit for _, _, audits, _ in branches for audit in audits):
        index.setdefault((slide.slide_id, source.shape_id), [[]])[0].append(audit)


def show_form_details(deck, inventory, visual_report):
    form_text = (
        (f"2 · Pre-PM shadow-board tool count\n{PRE_PM_COUNT}",
         f"7 · 15-minute no-load trial run\n≤ 65 °C; {ABNORMAL_NOISE}",
         "Record the observed reading or Pass / Fail and sign and date the checklist.", 6.06),
        ("Identify the equipment\nEquipment ID, Location / Suite, Asset Serial #, Page of",
         "Record the work\nDate, Work Order / Deviation #, Type (PM / Breakdown), Work Performed & Spare Part Lot #",
         "Sign-off fields\nDone By, Verified By (Eng / QA)", 7.17),
    )
    for number, detail in zip((33, 34), form_text, strict=True):
        slide = deck.slides[number - 1]
        picture = named(slide, "Content: original source visual")
        picture.left = Inches(12.73) - picture.width
        caption = named(slide, "Chrome: visual citation")
        placement = next(item for item in visual_report.placements if item.ppt_slide == number)
        asset = next(item for item in inventory.assets if item.asset_id == placement.asset_id)
        if number == 34:
            asset.section = "Annexure 2 — FORM-ENG-047-B: Equipment Maintenance History Card (Blank Log Template)"
            placement.source_section = asset.section
        geometry(caption, LEFT, 5.85, detail[3], 0.79)
        style_text(caption.text_frame, f"{asset.asset_id}  |  {asset.section} | p. {asset.page}",
                   size=11, color=MUTED)
        _text(slide, "Teaching details label", LEFT, 1.54, detail[3], 0.38,
              "ENLARGED FIELD GUIDE · COMPLETE ORIGINAL AT RIGHT", size=12, bold=True, color=TEAL)
        for i, text in enumerate(detail[:3]):
            card(slide, f"Enlarged field detail {i + 1}", LEFT, 2.00 + i * 1.12, detail[3], 1.04, text, size=16)


def comparison(before_path, after_path):
    with pymupdf.open(before_path) as before, pymupdf.open(after_path) as after, pymupdf.open() as result:
        for slide in AFFECTED:
            page = result.new_page(width=1400, height=455)
            page.insert_text((30, 35), f"SLIDE {slide:02}  /  BEFORE", fontsize=16)
            page.insert_text((720, 35), f"SLIDE {slide:02}  /  AFTER", fontsize=16)
            for x, deck in ((30, before), (720, after)):
                page.show_pdf_page(pymupdf.Rect(x, 55, x + 650, 425), deck, slide - 1)
        result.save(OUTPUT / f"{PREFIX}_BEFORE_AFTER.pdf")


def write_json(name, payload):
    (OUTPUT / f"{PREFIX}_{name}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")


def verify_source_rows(parsed, deck):
    tables = [table for chunk in parsed.chunks for table in chunk.tables]
    native = [row for slide in deck.slides for shape in slide.shapes if shape.name == "Technical_Table"
              for row in cells(shape)[1:]]
    operational = [table for table in tables
                   if table.headers[0] in {"Equipment / Tool Category", "Maintenance / Inspection Parameter"}]
    must(len(native) == sum(len(table.rows) for table in operational) == 13, "Technical row count changed.")
    for table in operational:
        for item in table.rows:
            if len(item) == 3:
                category, specification, control = item
                criteria = (specification,)
            else:
                category, frequency, limit, control = item
                criteria = (frequency, limit)
            matches = [row for row in native if row[0] == category and all(value in row[1] for value in criteria)
                       and row[2] == control and row[3].endswith(f"| p. {table.page}")]
            must(len(matches) == 1, f"Original row and page do not match an editable row: {category}.")
    checklist = next(table for table in tables if table.page == 6 and table.headers[0] == "Step #")
    criteria = {step: value for step, _, value, *_ in checklist.rows}
    must(criteria["2"] == PRE_PM_COUNT and criteria["7"] == f"≤ 65 °C; {ABNORMAL_NOISE}",
         "The instructional criteria do not match the cited FORM-ENG-047-A rows.")


def main():
    old_deck = BASE.with_name(BASE.name + "_TRAINING.pptx").read_bytes()
    trace = json.loads(BASE.with_name(BASE.name + "_TRACEABILITY.json").read_text(encoding="utf-8"))
    validation = json.loads(BASE.with_name(BASE.name + "_VALIDATION.json").read_text(encoding="utf-8"))
    package = IntermediateJSONPackage.model_validate_json(BASE.with_name(BASE.name + "_intermediate.json").read_bytes())
    must(sha256(old_deck).hexdigest() == validation["pptx_sha256"], "Baseline deck digest mismatch.")
    source = SAMPLES / "input_sops/SOP_ENG_047(T05-07).pdf"
    must(sha256(source.read_bytes()).hexdigest() == trace["source_sha256"] == package.document_metadata.source_sha256,
         "Source PDF digest mismatch.")
    inventory = SourceVisualInventory.model_validate({
        "sop_id": trace["sop_id"], "source_sha256": trace["source_sha256"],
        "assets": trace["source_visual_inventory"],
    })
    visuals = VisualTraceabilityReport.model_validate(trace["visuals"])
    deck = Presentation(BytesIO(old_deck))
    index = audit_index(deck, package)
    revise(deck, index, inventory, visuals)

    evidence = list(render_evidence(deck, index))
    expected = capture_deck_expectations(deck, evidence, validation["watermark"])
    out = BytesIO()
    deck.save(out)
    content = out.getvalue()
    final = validate_saved_deck(content, package, expected, inventory=inventory, visual_report=visuals)
    must(final.automated_checks_passed, "\n".join(str(issue) for issue in final.issues))
    original_positions = {item["requirement_id"]: item for item in trace["requirements"]}
    must(all(item.verified and item.requirement_id in original_positions
             and item.source == original_positions[item.requirement_id]["source"]
             and item.primary_requirement_id == original_positions[item.requirement_id]["primary_requirement_id"]
             and set(original_positions[item.requirement_id]["slides"]).issubset(item.slides)
             for item in final.requirements) and len(final.requirements) == len(original_positions) == 66,
         "Requirement coverage, alias links or original associations changed.")
    OUTPUT.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUTPUT) as scratch:
        scratch = Path(scratch)
        parsed = parse_sop_pdf_with_pdf_reader(source, assets_output_dir=scratch / "source")
        grounding = validate_source_grounding(parsed, package, strict=True)
        verify_source_rows(parsed, deck)
        render, issues, preview = inspect_rendered_deck(content, scratch / "render", None)
        must(render == "passed" and preview is not None, f"Rendered check: {render}: {issues}")
        pdf = OUTPUT / f"{PREFIX}_RENDERED.pdf"
        pdf.write_bytes((scratch / "render/training.pdf").read_bytes())
    report = {
        **validation, "status": "manual_review_required", "validation_status": "REVIEW REQUIRED",
        "automated_checks_passed": True, "pptx_sha256": sha256(content).hexdigest(),
        "render_status": render, "grounding": grounding.model_dump(mode="json"),
        "issues": [item.model_dump(mode="json") for item in [*final.issues, *issues]],
    }
    write_json("VALIDATION", report)
    write_json("TRACEABILITY", {
        **trace, "requirements": [item.model_dump(mode="json") for item in final.requirements],
        "visuals": visuals.model_dump(mode="json"),
        "source_visual_inventory": [asset.model_dump(mode="json") for asset in inventory.assets],
        "instructional_references": [
            {"source": "FORM-ENG-047-A, row 2, p. 6", "criterion": PRE_PM_COUNT, "slides": [13, 33]},
            {"source": "FORM-ENG-047-A, row 7, p. 6", "criterion": ABNORMAL_NOISE, "slides": [15, 33]},
            {"source": "SOP §7.3, p. 5", "criterion": BEARING_RESPONSE, "slides": [15, 21]},
        ],
    })
    (OUTPUT / f"{PREFIX}_STATIC.pptx").write_bytes(content)
    (OUTPUT / f"{PREFIX}_PREVIEW.png").write_bytes(preview)
    comparison(SAMPLES / "output/SOP-ENG-047_FINAL_QA/SOP-ENG-047_CONTENT_REVIEW_TRAINING.pdf", pdf)
    print(f"Verified {len(final.requirements)} requirements, 13 technical rows, "
          f"{len(inventory.assets)} original visuals, {final.slide_count} rendered slides.")


if __name__ == "__main__":
    main()
