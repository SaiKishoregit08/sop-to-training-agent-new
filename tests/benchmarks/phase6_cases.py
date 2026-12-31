"""Offline assessment scenarios and independent expected source answers."""
from tests.test_phase4_master import approved


CASES = {
    "fixture_limit": ("M05", "Fixture temperature", "Keep the fixture below 65 C while the cover is open.",
                      ("below 65 C",), (), "below 65 C", "exact_limit"),
    "alarm_response": ("M06", "Warning lamp", "If the warning lamp fails, stop the carriage and notify the shift lead.",
                       (), (), "stop the carriage and notify the shift lead", "response"),
    "record": ("M07", "Inspection log", "The reviewer must record the result in the inspection log.",
               (), (), "The reviewer must record the result in the inspection log.", "recall"),
    "exception": ("M02", "Shield access", "Keep the shield locked during inspection.",
                  (), ("The inspection lead may unlock the shield after stopping the bench.",),
                  "The inspection lead may unlock the shield after stopping the bench.", "recall"),
    "consultation": ("M03", "Reference lookup", "Consult the controlled checklist before opening the case.",
                     (), (), "Consult the controlled checklist before opening the case.", "recall"),
    "decimal_limit": ("M05", "Inspection interval", "Inspect the indicator within 2.5 hours after receipt.",
                      ("within 2.5 hours",), (), "within 2.5 hours", "exact_limit"),
    "inclusive_limit": ("M05", "Marker clearance", "Keep the clearance at or below 8 mm while the cover is open.",
                        ("at or below 8 mm",), (), "at or below 8 mm", "exact_limit"),
    "ordered": ("M04", "Tray sequence", "First check the tray for damage, then record the result before closing the case.",
                (), (), "First check the tray for damage, then record the result before closing the case.", "recall"),
    "two_actions": ("M06", "Tray damage", "When the tray is damaged, hold the tray and record the inspection result.",
                    (), (), "hold the tray and record the inspection result", "response"),
    "role": ("M04", "Bench responsibility", "The shift lead must verify the bench inspection before use.",
             (), (), "The shift lead must verify the bench inspection before use.", "recall"),
    "range": ("M05", "Indicator range", "Keep the indicator between 4 mm and 8 mm during the check.",
              ("between 4 mm and 8 mm",), (), "between 4 mm and 8 mm", "recall"),
    "prohibition": ("M02", "Occupied track", "Do not lift the carriage above 18 cm while the track is occupied.",
                    ("above 18 cm",), (), "above 18 cm", "exact_limit"),
}


def scenario(*keys):
    package = approved()
    prototype = package.modules[0].requirements[0]
    for module in package.modules:
        module.requirements = []
    for index, key in enumerate(keys, 1):
        mod, topic, statement, limits, exceptions, _, _ = CASES[key]
        module = package.modules[int(mod[1:]) - 1]
        requirement = prototype.model_copy(deep=True)
        requirement.req_id = f"{mod}-REQ-{index:03}"
        requirement.group_label = topic
        requirement.statement = statement
        requirement.verbatim_limits = list(limits)
        requirement.exceptions = list(exceptions)
        requirement.source.section = f"Section {index}"
        requirement.source.page = 1
        requirement.source.page_end = None
        module.requirements.append(requirement)
    package.annexures = []
    package.document_metadata.sop_id = "SYN-ASSESS-" + "-".join(keys)
    return package
