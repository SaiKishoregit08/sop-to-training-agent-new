"""Offline draft cases. The PDF and structured scale tracks are independent inputs."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

from src.core.schemas import IntermediateJSONPackage
from src.first_stage.classifier import load_category_template

SIZES = (5, 15, 30, 60, 120, 150)
ACTIONS = (
    ("centrifuge rotor", "Balance the opposing buckets before starting the centrifuge."),
    ("wash manifold", "Flush the manifold with purified water before disinfection."),
    ("assay plate", "Read the control wells before reporting the assay result."),
    ("sample tube", "Seal the sample tube before transferring it to the cold box."),
    ("granulator", "Sieve the granules before adding the binder."),
    ("cleanroom floor", "Wipe the floor from the clean zone towards the exit."),
    ("pump seal", "Inspect the pump seal for leaks before restarting the pump."),
    ("pallet", "Stage the pallet in the marked bay before release."),
)
HOLDOUT = ("cryogenic transfer cradle", "Engage the cradle interlock before releasing the coupling.")
NEUTRAL = {
    "hr": "The hiring manager must verify identity before issuing a badge.",
    "finance": "Finance must approve invoices above 4500 euros before payment.",
    "it": "If access expires, revoke the session and notify the system owner.",
    "service": "Escalate unresolved calls to the duty manager within 2 hours.",
    "procurement": "Compare written quotations before issuing the purchase order.",
    "administration": "The coordinator must archive the signed minutes within 3 days.",
}
VARIATIONS = ("control", "title", "identifier", "department", "heading", "numbering", "bullet",
              "intro", "page", "paragraphs", "span", "interleaved", "syntax", "reorder",
              "repeat", "different_condition", "unfamiliar")


def fixture(code=1, variant="control", pages=5, *, holdout=False):
    obj, action = HOLDOUT if holdout else ACTIONS[code - 1]
    data = load_category_template(f"T05-{code:02}").model_dump(mode="json")
    modules = data["modules"]
    for m in modules:
        m["requirements"] = []
    label = f"SIM-{code}-{variant}-{pages}" if not holdout else "SIM-NEW"
    data["document_metadata"].update(
        sop_id="ALT-772" if variant == "identifier" else f"SIM-{code}-{pages}",
        title="Station guide" if variant == "title" else f"Draft procedure for the {obj}",
        department="Operations" if variant == "department" else "Pilot facility",
        source_filename="simulation.pdf", total_pages=pages, effective_date=None,
        source_sha256=sha256(label.encode()).hexdigest())
    data["extraction_provenance"].update(parser="synthetic", model_id=None, extracted_at=None)
    data["review_status"].update(approval_status="DRAFT", watermark_required=True, approved_by=[],
                                 approval_date=None, is_training_eligible=False, blocking_reasons=["Simulation"])
    data.update(visual_asset_manifest=[], annexures=[], warnings=[])

    def add(module, heading, statement, page, hint="checklist", limit=None, exception=None, end=None):
        entries = modules[module - 1]["requirements"]
        entries.append(dict(req_id=f"M0{module}-REQ-{len(entries)+1:03}", group_label=heading,
                            statement=statement, verbatim_limits=[limit] if limit else [],
                            exceptions=[exception] if exception else [],
                            source=dict(section=f"{module}.0 {heading}", page=page, page_end=end),
                            presentation=hint, eligibility=dict(include_in_ppt=True, reason=None),
                            visual_asset_ids=[]))

    add(1, "Definitions", f"Station means the assigned work area for the {obj}.", 1)
    add(1, "Responsibilities", "The supervisor must authorize restart after an interruption.", 1)
    add(2, "Safety", "Wear protective gloves before opening the enclosure.", 1, "warning_callout")
    add(3, "Readiness", "Verify the calibration label before use.", 2)
    add(3, "Readiness", "The operator may use a spare tray.", 2)
    add(4, "Operation", action, 3, "step_sequence")
    add(4, "Operation", "Close the latch. Verify the lock indicator.", 3, "step_sequence")
    add(5, "Limits", "Use the following acceptance criteria.", 3)
    for name, value in (("Pressure", "12 kPa"), ("Delay", "15 minutes")):
        add(5, "Limits", f"Parameter: {name}; Maximum: {value}; Response: Stop the cycle", 3, "table", value)
    add(6, "Controls", "If the seal is broken, stop work and notify QA.", 4, "decision_flowchart",
        exception="If the seal is broken, stop work and notify QA.")
    add(7, "Records", "Record the result in the batch log and sign the entry.", 5)
    add(1, "References", "Reference manual for station components.", 5)
    data["annexures"].append(dict(annexure_id="FORM-SIM", title="Station log", annexure_type="blank_form",
                                 purpose="Record station results.", source=dict(section="Annex A", page=pages),
                                 related_module_ids=["M07"]))
    for i in range(6, pages+1):
        role = ("Operator", "Technician", "Supervisor")[i % 3]
        item, step = ACTIONS[i % len(ACTIONS)]
        name = f"Line {i} {item}"
        add(4, name, f"{role} at station {i}: {step}", i, "step_sequence")
        limit = f"{i+5} minutes"
        add(5, name, f"Station: {i}; Hold time: {limit}; Owner: {role}", i, "table", limit)
        add(6, name, f"If station {i} fails, isolate the {item} and notify the supervisor.", i,
            "decision_flowchart", end=min(i+1, pages))
        add(7, name, f"Enter station {i} results on FORM-SIM after the readiness check.", i)
    op = modules[3]["requirements"]
    if variant == "heading":
        for req in op:
            req.update(group_label="Field work")
            req["source"].update(section="4.0 Field work")
    elif variant == "numbering":
        for req in op:
            req["source"].update(section="12.7 Operation")
    elif variant == "bullet":
        op[1]["statement"] = "- Close the latch.\n- Verify the lock indicator."
    elif variant == "intro":
        add(1, "Purpose", "This guide describes station use.", 1)
    elif variant == "page":
        op[1]["source"].update(page=4)
    elif variant == "paragraphs":
        op[1]["statement"] = "Close the latch.\n\nVerify the lock indicator."
    elif variant == "span":
        op[1]["source"].update(page_end=4)
    elif variant == "interleaved":
        add(5, "Limits", "Review the displayed values.", 3)
        rows = modules[4]["requirements"]
        rows.insert(2, rows.pop())
    elif variant == "syntax":
        op[1]["statement"] = "After closing the latch, verify the lock indicator."
    elif variant == "reorder":
        modules[0]["requirements"].reverse()
    elif variant == "repeat":
        add(3, "Readiness", "Verify the calibration label before use.", 2)
    elif variant == "different_condition":
        add(6, "Controls", "If the latch is open, stop work and notify QA.", 4, "decision_flowchart")
    elif variant == "unfamiliar":
        add(3, "Readiness", "Inspect the xenoflux regulator before use.", 2)
    return IntermediateJSONPackage.model_validate(data)


def make_pdf(path: Path, pages: int, kind: str):
    """Draw test inputs only. Extraction always goes through the production parser."""
    buf = BytesIO()
    diagram = Image.new("RGB", (400, 150), "white")
    pen = ImageDraw.Draw(diagram)
    pen.rectangle((5, 5, 390, 140), outline="blue", width=3)
    pen.text((40, 60), "Valve A  --->  Interlock  --->  Valve B", fill="black")
    diagram.save(buf, format="PNG")
    with pymupdf.open() as doc:
        for i in range(1, pages+1):
            page = doc.new_page()
            if kind in ("diagram", "scan"):
                page.insert_image((50, 480, 450, 630), stream=buf.getvalue())
                if kind == "scan":
                    continue
            if kind in ("headers", "scale"):
                page.insert_text((40, 25), "SIMULATION    Draft station procedure")
                page.insert_text((40, 814), f"Internal review only    Page {i}")
            item, step = ACTIONS[(i-1) % len(ACTIONS)]
            page.insert_text((40, 65), f"{i}.0 Station {i} - {item}", fontsize=15)
            page.insert_text((40, 95), f"{i}.1 {step}", fontsize=10)
            if kind == "columns":
                for y in range(125, 500, 20):
                    page.insert_text((40, y), f"Verify control {y} on arrival.")
                    page.insert_text((310, y), f"Sign the release log for lot {y+i}.")
            elif kind == "text":
                for j in range(32):
                    page.insert_text((40, 130+j*19), f"Line {i}.{j} - {ACTIONS[j % 8][1]}", fontsize=9)
            else:
                page.insert_text((40, 128), f"Technician must inspect the {item} within {i+5} minutes.")
                page.insert_text((40, 150), f"If seal {i} fails, isolate the unit unless already locked.")
                page.insert_text((40, 172), "Record the result in Annex A after the readiness checks.")
            if kind in ("tables", "scale"):
                count = 23 if kind == "tables" else 3
                for j in range(count+1):
                    y = 215+j*22
                    page.draw_line((40, y), (500, y))
                    if j < count:
                        for x, value in zip((50, 200, 350), ("Line", "Minimum", "Owner") if not j else
                                            (f"{i}-{j}", f"{i+j} kPa", ("QA", "Operator")[j % 2])):
                            page.insert_text((x, y+14), value)
                for x in (40, 190, 340, 500):
                    page.draw_line((x, 215), (x, 215+count*22))
        doc.save(path, no_new_id=True)
