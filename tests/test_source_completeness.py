"""Source clause, numeric context, and citation coverage regressions."""

from pathlib import Path

import pytest

from src.core.schemas import IntermediateJSONPackage, RequirementItem
from src.first_stage.mapper import reconcile_source_requirements
from src.ingestion.parser import ParsedSOPDocument, ParsedTable, SectionChunk
from src.validation.source_grounding_gate import validate_source_grounding


def _package():
    path = Path(__file__).resolve().parents[1] / "templates/categories/t05_08_material.json"
    package = IntermediateJSONPackage.model_validate_json(path.read_bytes())
    for module in package.modules:
        module.requirements.clear()
    package.annexures.clear()
    return package


def _chunk(section, title, text, *, page=3, end=None, tables=()):
    return SectionChunk(
        chunk_id=f"ID-{section}", section_number=section, section_title=title,
        page_start=page, page_end=end or page, content_markdown=text, tables=list(tables),
        visual_asset_ids=[], is_likely_annexure=False,
    )


def _doc(package, *chunks):
    meta = package.document_metadata
    return ParsedSOPDocument(
        quality_report={
            "source_filename": meta.source_filename, "file_path": meta.source_filename,
            "source_sha256": meta.source_sha256, "file_size_bytes": 50,
            "total_pages": meta.total_pages, "warnings": [],
        },
        chunks=list(chunks), front_matter_markdown="", visual_asset_manifest=[], warnings=[],
    )


def _req(statement, section, page=3, *, end=None, eligible=True):
    return RequirementItem(
        req_id="M02-REQ-001", group_label="Lifting controls", statement=statement,
        verbatim_limits=[], exceptions=[], presentation="checklist", visual_asset_ids=[],
        source={"section": section, "page": page, "page_end": end},
        eligibility={"include_in_ppt": eligible, "reason": None if eligible else "Needs review"},
    )


LIFTING = (
    "Manual lifting is restricted to a maximum of 20 kg per single operator. "
    "Drums exceeding 20 kg must be moved using a hydraulic lifter, a pallet jack, or a mechanical assist."
)


@pytest.mark.parametrize("change", ["missing", "amount", "unit", "qualifier", "method", "wrong_section", "excluded"])
def test_mandatory_source_clause_gaps_fail_even_when_other_content_is_present(change):
    package = _package()
    clause = _chunk("6.3", "Lifting controls", LIFTING)
    other = _chunk("6.0", "Safety", "General operating safety.")
    replacement = {
        "missing": "Operators follow the posted guidance.",
        "amount": LIFTING.replace("20 kg", "25 kg"),
        "unit": LIFTING.replace("20 kg", "20 g"),
        "qualifier": LIFTING.replace(" per single operator", ""),
        "method": LIFTING.replace(", or a mechanical assist", ""),
    }.get(change, LIFTING)
    package.modules[1].requirements.append(
        _req(replacement, "6.0" if change == "wrong_section" else "6.3", eligible=change != "excluded")
    )
    report = validate_source_grounding(_doc(package, other, clause), package)
    assert report.status == "FAIL"
    assert any(issue.code == "MANDATORY_SOURCE_CLAUSE_MISSING" for issue in report.issues)


def test_reconcile_recovers_exact_clause_and_precise_source_section():
    package = _package()
    chunk = _chunk("6.3", "Lifting controls", LIFTING)
    package.modules[1].requirements.append(_req(LIFTING, "6.0"))
    doc = _doc(package, chunk)
    repaired = reconcile_source_requirements(doc, package)
    (req,) = repaired.modules[1].requirements
    assert req.statement == LIFTING
    assert req.source.section == "6.3 — Lifting controls"
    assert req.source.page == 3
    assert validate_source_grounding(doc, repaired).status == "PASS"


def test_correct_clause_does_not_hide_conflicting_copy():
    package = _package()
    chunk = _chunk("6.3", "Lifting controls", LIFTING)
    original = _req(LIFTING, "6.3")
    conflicting = _req(LIFTING.replace("20 kg", "25 kg"), "6.3")
    conflicting.req_id = "M02-REQ-002"
    package.modules[1].requirements.extend([original, conflicting])
    report = validate_source_grounding(_doc(package, chunk), package)
    assert report.status == "FAIL"
    assert any(issue.code == "CONFLICTING_SOURCE_VALUE" for issue in report.issues)


def test_non_numeric_mandate_is_checked_independently_of_section_coverage():
    package = _package()
    clause = _chunk("6.3", "Equipment isolation", "Operators must isolate electrical power before servicing.")
    package.modules[1].requirements.append(_req("Record the inspection date.", "6.3"))
    report = validate_source_grounding(_doc(package, clause), package)
    assert report.status == "FAIL"
    assert any(issue.code == "MANDATORY_SOURCE_CLAUSE_MISSING" for issue in report.issues)


def test_comparator_alias_and_page_locality_in_source_recall():
    package = _package()
    chunk = _chunk("7.2.1", "Verification",
                   "[Page 3]\n## 7.2.1 Verification\n[Page 4]\n"
                   "2. Weight check: Verify the reading within ±0.1 kg (for loads > 10 kg).", end=4)
    package.modules[1].requirements.append(
        _req("Verify the reading within ±0.1 kg for loads over 10 kg.", "7.2.1", page=3, end=4)
    )
    doc = _doc(package, chunk)
    report = validate_source_grounding(doc, package)
    assert not any(issue.code == "MISSING_NUMERIC_TOKEN" for issue in report.issues)
    assert report.status == "REVIEW REQUIRED"
    new = reconcile_source_requirements(doc, package)
    repaired = [r for module in new.modules for r in module.requirements if "> 10 kg" in r.statement]
    assert repaired[0].source.page == 4
    assert validate_source_grounding(doc, new).status == "PASS"
    package.modules[1].requirements[0].source.page_end = None
    report = validate_source_grounding(doc, package)
    assert report.status == "FAIL"
    assert any(issue.source_ref == "7.2.1 (p. 4)" for issue in report.issues)


def test_scale_row_requires_values_in_the_correct_requirement():
    package = _package()
    table = ParsedTable(
        table_id="T1", page=3, headers=["Equipment", "Specification", "Control"],
        rows=[["Floor scale", "capacity 1–300 kg; readability 0.05 kg", "Verify before use"]],
        markdown="| Floor scale | capacity 1–300 kg; readability 0.05 kg | Verify before use |",
    )
    chunk = _chunk("5.0", "Equipment", table.markdown, tables=[table])
    package.modules[1].requirements.append(_req(
        "Forklift capacity is 1–300 kg. An unrelated instrument has 0.05 kg readability.", "5.0",
    ))
    doc = _doc(package, chunk)
    assert validate_source_grounding(doc, package).status == "FAIL"
    repaired = reconcile_source_requirements(doc, package, recover_tables=True)
    row = next(r for m in repaired.modules for r in m.requirements if "Floor scale" in r.statement)
    assert row.verbatim_limits == ["1–300 kg", "0.05 kg"]
    assert "Verify before use" in row.statement
    assert validate_source_grounding(doc, repaired).status == "PASS"


def test_numbered_condition_must_stay_with_its_source_action():
    package = _package()
    first = "Refit the guards before energizing equipment."
    condition = "If the supervisor confirms release, remove the equipment tag."
    chunk = _chunk("7.2", "Procedure", f"1. Reassembly: {first} 2. Handover: {condition}")
    req = _req(first, "7.2")
    req.exceptions = [condition]
    correct = _req(condition, "7.2")
    correct.req_id = "M02-REQ-002"
    package.modules[1].requirements.extend([req, correct])
    doc = _doc(package, chunk)
    report = validate_source_grounding(doc, package)
    assert any(issue.code == "MISPLACED_STEP_CONDITION" and issue.item_id == req.req_id for issue in report.issues)
    req.exceptions.clear()
    assert validate_source_grounding(doc, package).status == "PASS"


def test_omitted_definition_is_flagged_and_recovered_with_its_citation():
    package = _package()
    term = "Reference card"
    definition = "Controlled comparison sample for equipment checks."
    table = ParsedTable(table_id="T1", page=3, headers=["Term", "Definition"],
                        rows=[[term, definition]], markdown=f"| {term} | {definition} |")
    chunk = _chunk("4.0", "Definitions", table.markdown, tables=[table])
    doc = _doc(package, chunk)
    assert any(issue.code == "SOURCE_DEFINITION_MISSING" for issue in validate_source_grounding(doc, package).issues)
    recovered = reconcile_source_requirements(doc, package)
    (req,) = recovered.modules[0].requirements
    assert (req.group_label, req.statement, req.source.page) == (term, definition, 3)
    assert validate_source_grounding(doc, recovered).status == "PASS"


def test_reference_page_is_retained_without_model_extraction():
    package = _package()
    reference = "Controlled Documentation Handbook. Equipment Service Manual."
    chunk = _chunk("8.0", "References", f"## 8.0 References\n\n{reference}\n\nPage 3 of 7")
    doc = _doc(package, chunk)
    recovered = reconcile_source_requirements(doc, package)
    (req,) = recovered.modules[0].requirements
    assert req.statement == reference
    assert (req.source.section, req.source.page) == ("8.0 — References", 3)
    assert validate_source_grounding(doc, recovered).status == "PASS"
    assert reconcile_source_requirements(doc, recovered) == recovered


def test_non_numeric_conditional_permit_remains_a_mandatory_source_clause():
    package = _package()
    general = "Obtain the signed work permit before starting work."
    separate = "Any work involving grinding, welding, or open heat requires a separate permit approved by Safety."
    chunk = _chunk("6.2", "Work authorization", f"{general} {separate}")
    package.modules[1].requirements.append(_req(general, "6.2"))
    doc = _doc(package, chunk)
    assert validate_source_grounding(doc, package).status == "FAIL"
    repaired = reconcile_source_requirements(doc, package)
    assert any(req.statement == separate for module in repaired.modules for req in module.requirements)
    assert validate_source_grounding(doc, repaired).status == "PASS"


def test_source_mandate_above_multipage_table_is_checked_separately():
    package = _package()
    mandate = "All inspections shall adhere to the intervals and limits specified below."
    statement = "Inspection: Filter pressure; Limit: 80–250 Pa"
    table = ParsedTable(
        page=3, table_id="T-01", headers=["Inspection", "Limit"], rows=[["Filter pressure", "80–250 Pa"]],
        markdown="| Inspection | Limit |\n| --- | --- |\n| Filter pressure | 80–250 Pa |",
    )
    chunk = _chunk(
        "7.3", "Inspection intervals and acceptance limits",
        f"[Page 3]\n{mandate}\n{table.markdown}\n[Page 4]\n| Continuation |",
        end=4, tables=[table],
    )
    package.modules[4].requirements.append(_req(statement, "7.3"))
    doc = _doc(package, chunk)
    report = validate_source_grounding(doc, package)
    assert any(issue.code == "MANDATORY_SOURCE_CLAUSE_MISSING" for issue in report.issues)
    repaired = reconcile_source_requirements(doc, package)
    requirements = [req for module in repaired.modules for req in module.requirements]
    assert any(req.statement == statement for req in requirements)
    (source_mandate,) = [req for req in requirements if req.statement == mandate]
    assert source_mandate.source.page == 3
    assert validate_source_grounding(doc, repaired).status == "PASS"


@pytest.mark.parametrize(("statement", "sections", "status"), [
    ("Use only the calibrated instruments listed below.", ["Use only the calibrated instruments listed below."], "verified"),
    ("Use the instruments in the approved inventory list provided separately.", [], "contradicted"),
    ("Use only the calibrated instruments listed below and notify Quality.", [], "review"),
    ("Use only the calibrated instruments after approval from the supervisor.", [], "review"),
])
def test_claim_evidence_distinguishes_proof_from_keyword_overlap(statement, sections, status):
    package = _package()
    approval = "Use only the calibrated instruments listed below."
    chunk = _chunk("5.0", "Tools and instruments", approval)
    package.modules[0].requirements.append(_req(statement, "5.0"))
    report = validate_source_grounding(_doc(package, chunk), package, verify_claims=True)
    (claim,) = report.claim_evidence
    assert claim.status == status and claim.source.page == 3
    if sections:
        assert claim.source_spans == sections
    assert report.status == {"verified": "PASS", "review": "REVIEW REQUIRED", "contradicted": "FAIL"}[status]


@pytest.mark.parametrize(("candidate", "expected"), [
    ("Set the pressure to 4 bar.", "verified"),
    ("Set the pressure to 5 bar.", "contradicted"),
    ("Set the pressure to 4 Pa.", "contradicted"),
    ("Set the pressure to 4 bar after approval.", "review"),
    ("Never set the pressure to 4 bar.", "contradicted"),
])
def test_claim_evidence_protects_quantity_unit_and_polarity(candidate, expected):
    from src.first_stage.claim_evidence import audit_source_claims

    package = _package()
    chunk = _chunk("7.2", "Regulator adjustment", "Set the pressure to 4 bar.")
    package.modules[3].requirements.append(_req(candidate, "7.2"))
    assert audit_source_claims(_doc(package, chunk), package)[0].status == expected


def test_claim_evidence_does_not_reassign_a_source_duty():
    from src.first_stage.claim_evidence import audit_source_claims

    package = _package()
    chunk = _chunk("3.0", "Responsibilities", "Batch Supervisor: Verify the readings before release.")
    req = _req("Verify the readings before release.", "3.0")
    req.group_label = "Maintenance Technician"
    package.modules[6].requirements.append(req)
    assert audit_source_claims(_doc(package, chunk), package)[0].status == "review"
    req.group_label = "Batch Supervisor Duties"
    assert audit_source_claims(_doc(package, chunk), package)[0].status == "verified"


def test_unproved_action_in_display_label_requires_review():
    from src.first_stage.claim_evidence import audit_source_claims

    package = _package()
    statement = "Inspect the alignment marks on the fixture."
    req = _req(statement, "7.2")
    req.group_label = "Check the fixture hinge"
    package.modules[3].requirements.append(req)
    chunk = _chunk("7.2", "Inspection", statement)
    assert audit_source_claims(_doc(package, chunk), package)[0].status == "review"


def test_full_clause_proves_nested_limit_but_rejects_unrelated_amount():
    source = "Place the container in a tray capable of holding at least 110% of its volume."
    package = _package()
    req = _req(source, "6.2")
    req.verbatim_limits = ["110%"]
    package.modules[1].requirements.append(req)
    doc = _doc(package, _chunk("6.2", "Containment", source))
    assert validate_source_grounding(doc, package, verify_claims=True).status == "PASS"
    req.verbatim_limits = ["10%"]
    assert validate_source_grounding(doc, package, verify_claims=True).status == "REVIEW REQUIRED"


def test_scope_exclusion_requires_same_labelled_passage():
    package = _package()
    scope = "This SOP applies to the demonstration fixture."
    exclusion = "This procedure does not cover powered testing."
    req = _req(scope, "2.0")
    req.exceptions = [exclusion]
    package.modules[0].requirements.append(req)
    separate = _chunk("3.0", "Other work", f"Exclusions: {exclusion}")
    unrelated = _doc(package, _chunk("2.0", "Scope", scope), separate)
    assert validate_source_grounding(unrelated, package, verify_claims=True).status == "REVIEW REQUIRED"
    same_scope = _doc(package, _chunk("2.0", "Scope", f"{scope}\nExclusions: {exclusion}"))
    assert validate_source_grounding(same_scope, package, verify_claims=True).status == "PASS"


def test_numbered_instruction_restores_minimum_wait():
    package = _package()
    statement = "Open the outer door, close it, and wait a minimum 5-minute recovery cycle before signaling the handler."
    step = _chunk("7.2", "Transfer", f"3. Door, Recovery, and Entry: {statement}")
    doc = _doc(package, step)
    repaired = reconcile_source_requirements(doc, package)
    (req,) = repaired.modules[3].requirements
    assert req.statement == statement
    assert validate_source_grounding(doc, repaired, verify_claims=True).status == "PASS"
