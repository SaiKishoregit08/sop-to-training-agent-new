"""Independent labels. Only the original statements enter the source package."""
from .phase1_cases import package, CASES, T, X, R

HISTORY = list(CASES)[:10]
DEV = [
    [(T, "Pitch means tooth spacing."), (X, "Previous release credits."), (R, "Optional comparison charts for consultation."),
     (T, "Lock the carriage."), (T, "Record the pitch."), (X, "Cover illustration attribution."),
     (R, "Supplementary reading on gear geometry."), (T, "Exception to the carriage lock rule: leave the carriage free during calibration.")],
    [(X, "Copy distribution list."), (T, "Copy the distribution list into the log."), (T, "The sorter must initial each line."),
     (R, "Optional directory for looking up branch codes."), (T, "Applies to domestic shipments only."),
     (X, "Obsolete cover version."), (T, "Seal each packet."), (R, "Supplementary packaging illustrations for consultation.")],
    [(R, "Additional reading on kiln design."), (T, "Never unload a hot tray."), (X, "Document typesetting credits."),
     (T, "Limit: 25 C; Location: bay B"), (T, "If the lamp flashes, cut power."), (R, "Additional reading on kiln design."),
     (X, "Superseded edition number."), (T, "Log all interruptions.")],
    [(T, "Hold means a pause in dispatch."), (T, "The dispatcher shall report a hold."), (X, "Former author initials."),
     (R, "Optional contact directory for lookup."), (T, "Suspend loading during a hold."), (X, "Print run identifier."),
     (T, "Resume only on clearance."), (R, "Supplementary atlas for consultation.")],
    [(X, "Previous layout designer."), (R, "Optional conversion chart for lookup."), (T, "Clamp the rail."),
     (T, "Inspect the joint."), (T, "Record the result."), (T, "Inspect the joint."), (X, "Old publication date."),
     (R, "Further reading about alloys.")],
]
FRESH = [
    [(T, "A lull means a break in transmission."), (X, "Retired masthead artwork credit."), (R, "Optional signal dictionary for consultation."),
     (T, "The receiver must time every lull."), (X, "Superseded pagination details."), (T, "Reject gaps over 8 seconds."),
     (R, "Supplementary reading about wave patterns."), (T, "Enter the duration in the journal.")],
    [(X, "Former binder colour."), (T, "Match the binder colour to the order."), (R, "Optional size guide for lookup."),
     (T, "This procedure applies to custom orders."), (T, "If the coating peels, isolate the batch."),
     (X, "Prior translation credit."), (T, "Sign the release sheet."), (R, "Additional reading about finishes.")],
    [(R, "Optional map collection for orientation."), (T, "Secure both oars."), (X, "Past typesetter initials."),
     (T, "The guide shall count passengers."), (T, "Load: 90 kg; Position: bow"), (X, "Original publication imprint."),
     (R, "Supplementary tide tables for consultation."), (T, "Never depart without clearance.")],
]
SETS = {"historical": HISTORY, "development": [f"d{i}" for i in range(len(DEV))],
        "fresh": [f"f{i}" for i in range(len(FRESH))]}
NEW = dict(zip(SETS["development"] + SETS["fresh"], DEV + FRESH))


def source(name):
    if name in HISTORY:
        return package(name)
    p = package("scope")
    group = p.modules[0].requirements
    template = group[0]
    group[:] = [template.model_copy(update=dict(req_id=f"M01-REQ-{i:03}", statement=text,
                group_label=f"Section {i}", source=template.source.model_copy(update={"section": str(i)}),
                presentation="table" if ";" in text else "checklist"))
                for i, (_, text) in enumerate(NEW[name], 1)]
    return type(p).model_validate_json(p.model_dump_json())

