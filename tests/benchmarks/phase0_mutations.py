"""Observe the actual safety gates. A missed mutation is an open finding."""

import sys
from pathlib import Path

from src.api import main
from src.core.schemas import IntermediateJSONPackage
from src.ingestion.parser import ParsedSOPDocument
from src.validation.source_grounding_gate import validate_source_grounding
from src.validation.traceability_gate import TraceabilityGateError
from src.validation.training_validator import validate_training_content_and_prompt
from tests.benchmarks.phase0_fixtures import fixture
from tests.benchmarks.phase0_pdf import save
from tests.benchmarks.phase0_run import SOURCES, offline


def mutations(folder):
    rows = []

    def record(name, gate, caught, details, **extra):
        rows.append(dict(mutation=name, validator=gate, expected="reject", actual="reject" if caught else "accept",
                         detection="detected" if caught else "MISSED", reason=details, **extra))

    for pkg, edits in [
        (fixture(), [
            ("missing mandatory action", "Wear protective gloves before opening the enclosure.", ""),
            ("numerical value", "12 kPa", "21 kPa"),
            ("measurement unit", "12 kPa", "12 bar"),
            ("approval authority", "supervisor must authorize", "operator must authorize"),
            ("recipient", "notify QA", "notify Procurement"),
            ("missing citation", "2.0 Safety | p. 1", ""),
            ("procedure order", "Close the latch.\n   - Verify the lock indicator.",
             "Verify the lock indicator.\n   - Close the latch."),
            ("unsupported chronology", "Close the latch.", "Close the latch only after QA release."),
            ("AND/OR", "stop work and notify", "stop work or notify"),
            ("maximum threshold", "Maximum | Response", "Minimum | Response"),
            ("unsupported operational claim", "Close the latch.", "Close the latch. Disable the alarm."),
            ("missing record", "Record the result in the batch log and sign the entry.", ""),
            ("missing watermark", "NOT APPROVED / INTERNAL REVIEW", ""),
        ]),
        (IntermediateJSONPackage.model_validate_json(SOURCES["engineering"].read_bytes()), [
            ("comparison reversal", "≤ 65 °C", "≥ 65 °C"),
            ("removed exception", "Is exempt from monthly and quarterly PM intervals.", ""),
            ("changed responsible role", "Engineering Supervisor must review", "Technician must review"),
        ]),
    ]:
        settings = offline(draft=pkg.review_status.approval_status == "DRAFT")
        result = main.run_deterministic_prompt_stages(pkg, settings)
        assert result.traceability_passed
        eligible = main.evaluate_eligibility(pkg, settings)
        original = result.compiled_prompt_markdown

        def check(name, prompt, **extra):
            report = validate_training_content_and_prompt(
                pkg, eligible, result.training_content, result.slide_plan, prompt,
                supporting_references_markdown=result.supporting_references_markdown)
            failure = ""
            try:
                main.enforce_external_prompt_gate(
                    pkg, eligible, result.slide_plan, prompt, training_content=result.training_content,
                    supporting_references_markdown=result.supporting_references_markdown)
            except TraceabilityGateError as exc:
                failure = str(exc)
            record(name, "enforce_external_prompt_gate", bool(failure), failure,
                   training_findings=[f.model_dump(mode="json") for f in report.findings], **extra)

        for name, before, after in edits:
            changed = original.replace(before, after)
            assert changed != original, name
            check(name, changed, original=before, replacement=after)
        if settings.allow_unapproved_draft_review:
            tc = result.training_content
            original_points = tc.teaching_points
            target = next(p for p in original_points if p.topic == "safety")
            other = next(p for p in original_points if p.topic == "pre_checks")
            absorbed = other.model_copy(update={"source_requirement_ids": other.source_requirement_ids +
                                                 target.source_requirement_ids})
            tc.teaching_points = [absorbed if p is other else p for p in original_points if p is not target]
            check("incorrect duplicate consolidation", original.replace(target.training_text[0], ""))
            tc.teaching_points = original_points
            target.priority = "C"
            check("invalid training priority relocation", original.replace(target.training_text[0], ""))

    eng = next(folder.glob("SOP_ENG*"))
    parsed = ParsedSOPDocument.model_validate_json((eng / "parsed.json").read_bytes())
    inventory = IntermediateJSONPackage.model_validate_json((eng / "inventory.json").read_bytes())
    assert validate_source_grounding(parsed, inventory, verify_claims=True, verify_sequence=True).passed
    removed = [r.req_id for m in inventory.modules for r in m.requirements if r.source.page == 4]
    assert removed
    for module in inventory.modules:
        module.requirements = [r for r in module.requirements if r.req_id not in removed]
    report = validate_source_grounding(parsed, inventory, verify_claims=True, verify_sequence=True)
    record("missing content chunk", "validate_source_grounding", report.status == "FAIL",
           [i.model_dump(mode="json") for i in report.issues], removed=removed, status=report.status)

    pkg = fixture()
    entries = pkg.modules[3].requirements
    entries.extend(entries[0].model_copy(update={"statement": f"Inspect the rotor at station {i}.",
                                                 "req_id": f"M04-REQ-{i:03}"}) for i in range(3, 8))
    observed = main.run_deterministic_prompt_stages(pkg, offline(draft=True))
    missing = [r.statement for r in entries[2:] if r.statement not in observed.compiled_prompt_markdown]
    record("distinct station numbers incorrectly consolidated", "run_deterministic_prompt_stages",
           not observed.traceability_passed, missing,
           groups=[g.model_dump(mode="json") for g in observed.training_content.consolidated_groups])
    return rows


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    save(folder / "mutations.json", mutations(folder))
