"""Independent annotations. Only statement text goes into generated packages."""
from .phase11_cases import source as prior_source, SETS, NEW, CASES

# Direct, concise, lookup, administrative, genuinely unresolved.
FROZEN = [
    ("CDXRRDDX", [
        "This practice covers sail repairs at sea.", "Count the torn panels.", "Former sailmaker handbook imprint.",
        "A colour wheel is available for matching patches.", "Readers may consult the seam atlas for examples.",
        "Enter the count in the vessel log.", "If a stay breaks, stop work.", "Second printing credits."]),
    ("CXRDDRXD", [
        "Bloom means a haze on the glaze.", "Former edition editor.", "An optional photo gallery illustrates surface flaws.",
        "Dry each tile.", "The grader shall reject tiles with bloom.", "The defect chart is available for quick comparison.",
        "Translation project identifier.", "Record all rejected lots."]),
    ("DRXCDRXD", [
        "Route the dispatch slip to intake.", "The route map is available for planning detours.", "Dispatch slip layout revision.",
        "Only island deliveries are covered.", "Do not load unsealed sacks.", "Further reading on coastal freight.",
        "Old cover stock description.", "The courier must sign the manifest."]),
    ("RXDDXCRD", [
        "A field key can be consulted to identify shrubs.", "Earlier typescript attribution.", "Disinfect the cutters.",
        "Keep samples below 9 C.", "Former publication series number.", "A strip is a marked sampling area.",
        "The optional species register lists alternate names.", "Label each strip before collection."]),
    ("XDRDCRXD", [
        "Past masthead design.", "Lock the drum.", "For troubleshooting, consultable diagrams are available.",
        "Measure the clearance.", "This guidance applies to dry runs.", "Optional reading on rotational motion.",
        "Withdrawn page numbering convention.", "Exception to the drum lock rule: release the drum for alignment."]),
    ("DDRXCXDR", [
        "Close the booth.", "Record the closure time.", "Visitors can look up booth codes in the directory.",
        "Directory cover designer credit.", "This policy covers overnight closures.", "Earlier issue stamp.",
        "The custodian must check the latch.", "An optional diagram shows alternate booth layouts."]),
    ("UURXCDXR", [
        "Open the vent.", "Do not open the vent.", "A sizing guide is available for consultation.",
        "Original document illustrator.", "Surge means a rapid increase in flow.", "Report any surge immediately.",
        "Superseded publishing format.", "Supplementary reading on flow measurement."]),
    ("XCRDDURX", [
        "Publication handoff list.", "The instructions apply to manual binding.", "Operators may consult the pattern book for examples.",
        "Bind each volume.", "The finisher must record the spine width.", "Release status pending clarification.",
        "An optional comparison table lists thread colours.", "Edition history page number."]),
]
NAMES = [f"new{i}" for i in range(len(FROZEN))]
LABEL = dict(D="teach", C="teach", R="reference", X="exclude", U="review")


def package(name):
    if name not in NAMES:
        return prior_source(name)
    codes, statements = FROZEN[NAMES.index(name)]
    assert len(codes) == len(statements)
    p = prior_source("d0")
    for req, text in zip(p.modules[0].requirements,statements,strict=True):
        req.statement = text
        req.presentation = "checklist"
    return type(p).model_validate_json(p.model_dump_json())


def expected(name, parent):
    i = int(parent.split("-")[-1])-1
    if name in NAMES:
        return LABEL[FROZEN[NAMES.index(name)][0][i]]
    return NEW[name][i][0] if name in NEW else CASES[name][i][1]

