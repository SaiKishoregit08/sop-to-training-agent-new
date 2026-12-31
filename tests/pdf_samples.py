"""Sample test inputs derived from the checked-in PDFs, with offline category routing."""

from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src.core.config import Settings
from src.first_stage import pdf_inventory
from src.first_stage.classifier import load_category_template
from src.ingestion.parser import parse_sop_pdf_with_pdf_reader


SOURCE_DIR = Path(__file__).resolve().parents[1] / "samples" / "input_sops"


def source_pdf(sop_id):
    path, = SOURCE_DIR.glob(f"{sop_id.replace('-', '_')}(*.pdf")
    return path


@cache
def _source_package(sop_id):
    pdf = source_pdf(sop_id)
    category = pdf.stem.rsplit("(", 1)[1].rstrip(")")
    settings = Settings(_env_file=None)
    with TemporaryDirectory() as directory, patch.object(
        pdf_inventory, "classify_sop", return_value=load_category_template(category).classification,
    ):
        parsed = parse_sop_pdf_with_pdf_reader(pdf, Path(directory))
        package = pdf_inventory.extract_pdf_inventory(parsed, settings)
    return package.model_copy(update={"visual_asset_manifest": []})


def source_package(sop_id="SOP-ENG-047"):
    return _source_package(sop_id).model_copy(deep=True)


def wh_082_60req_fallback():
    """Deterministic 60-req WH-082 fixture (11 definitions across 3 slides) when untracked pilot JSON is absent."""
    pkg = source_package("SOP-WH-082")
    raw = pkg.model_dump(mode="json")
    m01_reqs = raw["modules"][0]["requirements"]
    elig_template = dict(m01_reqs[2]["eligibility"])
    extra_defs = [
        {**item, "eligibility": dict(elig_template)}
        for item in (
            {
                "req_id": "M01-REQ-008",
                "group_label": "Quarantine Segregation",
                "statement": "Warehouse Supervisor must lock any damaged, unlabeled, or temperature-excursion containers inside the designated Quarantine Cage pending QA review.",
                "source": {"section": "4.0 Definitions and Abbreviations", "page": 2},
                "presentation": "checklist",
                "visual_asset_ids": [],
                "verbatim_limits": [],
                "exceptions": [],
            },
            {
                "req_id": "M01-REQ-009",
                "group_label": "Exterior De-Dusting",
                "statement": "Dry HEPA-vacuum cleaning and cleanroom wipe-down of incoming fiber or plastic drum exteriors prior to Material Airlock staging.",
                "source": {"section": "4.0 Definitions and Abbreviations", "page": 2},
                "presentation": "checklist",
                "visual_asset_ids": [],
                "verbatim_limits": [],
                "exceptions": [],
            },
            {
                "req_id": "M01-REQ-010",
                "group_label": "Approved Status Label",
                "statement": "Green QA release tag confirming batch compliance and permitting cleanroom transfer or dispensing issue.",
                "source": {"section": "4.0 Definitions and Abbreviations", "page": 2},
                "presentation": "checklist",
                "visual_asset_ids": [],
                "verbatim_limits": [],
                "exceptions": [],
            },
            {
                "req_id": "M01-REQ-011",
                "group_label": "Hold Area Staging",
                "statement": "Restricted floor bay clearly demarcated with yellow barrier tape for incoming materials awaiting sampling.",
                "source": {"section": "4.0 Definitions and Abbreviations", "page": 2},
                "presentation": "checklist",
                "visual_asset_ids": [],
                "verbatim_limits": [],
                "exceptions": [],
            },
            {
                "req_id": "M01-REQ-012",
                "group_label": "Door Interlock Control",
                "statement": "Warehouse Operator must verify that electromagnetic MAL doors never open simultaneously during classified corridor transfer.",
                "source": {"section": "4.0 Definitions and Abbreviations", "page": 2},
                "presentation": "checklist",
                "visual_asset_ids": [],
                "verbatim_limits": [],
                "exceptions": [],
            },
            {
                "req_id": "M01-REQ-013",
                "group_label": "Thermal Gel-Pack Conditioning",
                "statement": "Controlled pre-chilling of phase-change gel packs inside validated 2 °C to 8 °C shippers prior to bulk transit.",
                "source": {"section": "4.0 Definitions and Abbreviations", "page": 2},
                "presentation": "checklist",
                "visual_asset_ids": [],
                "verbatim_limits": [],
                "exceptions": [],
            },
        )
    ]
    shifted_tail = []
    for offset, req in enumerate(m01_reqs[7:], start=14):
        updated = dict(req)
        updated["req_id"] = f"M01-REQ-{offset:03d}"
        shifted_tail.append(updated)
    raw["modules"][0]["requirements"] = [*m01_reqs[:7], *extra_defs, *shifted_tail]
    from src.core.schemas import IntermediateJSONPackage

    return IntermediateJSONPackage.model_validate(raw)
