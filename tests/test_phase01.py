"""Public-pipeline regressions for source, teaching point and final-slide integrity."""

import pytest

from src.api import main
from src.validation.training_validator import validate_training_content_and_prompt
from tests.benchmarks.phase0_fixtures import fixture
from tests.benchmarks.phase0_run import offline
from tests.benchmarks.phase01_cases import (
    CLAIMS, CONTEXTS, DISTINCT, DOCUMENTATION, HOLDOUT, SEQUENCE,
    compare_pairs, contextual_examples, evaluate, exercise_rows,
)


def compile_package(package):
    return main.run_deterministic_prompt_stages(package, offline(draft=True))


def audit(result, prompt):
    pkg = result.intermediate_package
    return validate_training_content_and_prompt(
        pkg, main.evaluate_eligibility(pkg, offline(draft=True)), result.training_content,
        result.slide_plan, prompt, result.supporting_references_markdown)


@pytest.mark.parametrize("source,edit", [
    ("Close the latch.\n   - Verify the lock indicator.", "Verify the lock indicator.\n   - Close the latch."),
    ("Close the latch.", "Close the latch only after QA release."),
    ("Close the latch.", "Close the latch. Disable the alarm."),
    ("Record the result in the batch log and sign the entry.", ""),
    ("Record the result in the batch log and sign the entry.", "Record the result in the batch log."),
])
def test_rendered_obligation(source, edit):
    result = compile_package(fixture())
    prompt = result.compiled_prompt_markdown
    assert source in prompt
    assert not audit(result, prompt.replace(source, edit)).passed


def test_teaching_claim_cannot_borrow_evidence():
    result = compile_package(fixture())
    point = next(t for t in result.training_content.teaching_points if t.topic == "procedures")
    point.training_text.append("Sign the entry after authorization.")
    assert not audit(result, result.compiled_prompt_markdown).passed


@pytest.mark.parametrize("left,right", DISTINCT)
def test_distinctions_survive(left, right):
    pkg = fixture()
    reqs = pkg.modules[2].requirements
    for req, value in zip(reqs, (left, right)):
        req.statement = f"Confirm the current inspection status of the assigned transfer assembly at {value}."
    result = compile_package(pkg)
    assert all(value in result.compiled_prompt_markdown for value in (left, right))
    assert not result.training_content.consolidated_groups


def test_all_targets_survive():
    pkg = fixture()
    group = pkg.modules[3].requirements
    group.extend([group[0].model_copy(update={"statement": f"Inspect the rotor at station {n}.",
                                           "req_id": f"M04-REQ-{n:03}"}) for n in range(3, 8)])
    result = compile_package(pkg)
    assert all(r.statement in result.compiled_prompt_markdown for r in group[2:])
    assert not result.training_content.consolidated_groups


def test_heterogeneous_table_and_long_target_coverage():
    pkg = fixture(pages=15)
    result = compile_package(pkg)
    assert result.traceability_passed
    for req in pkg.modules[6].requirements:
        assert req.statement in result.compiled_prompt_markdown

@pytest.mark.parametrize("module,case", [
    (module, case) for module, items in [(4, SEQUENCE), (3, CLAIMS), (7, DOCUMENTATION), (3, HOLDOUT)]
    for case in items
])
def test_paired_source_and_rendered_checks(module, case):
    result = evaluate(*case, module)
    assert not result["original"]
    assert not any(result["accepted"].values()), result
    assert all(result["rejected"].values()), result


@pytest.mark.parametrize("word", CONTEXTS)
def test_context(word):
    for row in contextual_examples(word):
        assert row["predicate_expected"] == row["predicate_found"], row
        if word == "Hold":
            assert bool(row["escalation"]) == row["predicate_expected"], row


def test_independent_rows():
    rows = exercise_rows()
    assert all(r["passed"] == r["expected"] for r in rows), rows


def test_duplicate_candidate_recall():
    data = compare_pairs()
    assert data["exhaustive"] == data["indexed"] and data["indexed"]
    assert data["candidate_count"] < data["all_pairs"]
    assert data["groups"] == [[1, 2, 3]]


def test_source_context_and_facts_are_not_trusted_to_the_point():
    result = compile_package(fixture())
    point = next(t for t in result.training_content.teaching_points if t.topic == "documentation_records")
    point.original_statements[:] = point.training_text[:] = ["Record the result."]
    assert "UNRESOLVED_SOURCE_CLAIM" in {f.code for f in audit(result, result.compiled_prompt_markdown).findings}


def test_mandatory_duty_in_reference_list():
    package = fixture()
    ref = package.modules[0].requirements[-1]
    ref.statement = "Reference index. The custodian must sign the access record."
    result = compile_package(package)
    assert "custodian must sign the access record" in result.compiled_prompt_markdown


def test_combine_documentation_actions():
    outcome = evaluate("Record the date. Sign the register.", "Log the date and sign the register.",
                       "Record the date.", 7)
    assert not any(outcome["accepted"].values()) and all(outcome["rejected"].values())


def test_list_marker_preserves_predicate_evidence():
    result = compile_package(fixture(variant="bullet"))
    point = next(p for p in result.training_content.teaching_points if "- Verify" in p.original_statements[0])
    assert any("verify" in p.obligation_terms for p in point.propositions)


def test_noun_and_negation_do_not_authorize_an_extra_action():
    for source, edit in [
        ("Stage the case before release.", "Release the case."),
        ("Do not operate the latch.", "Operate the latch."),
        ("The check is pending.", "Check the specimen."),
        ("Enter the chamber.", "Record the chamber."),
    ]:
        outcome = evaluate(source, source, edit, 3)
        assert all(outcome["rejected"].values())


def test_repeated_steps_keep_both_occurrences():
    pkg = fixture()
    pkg.modules[3].requirements[0].statement = "Flush the line. Measure the flow. Flush the line."
    result = compile_package(pkg)
    assert result.compiled_prompt_markdown.count("Flush the line.") == 2


@pytest.mark.parametrize("statement", [
    "Only approved containers listed below shall be used during sampling.",
    "Record all measured values directly on the controlled form.",
    "Wear impact-resistant shields and use only dedicated applicators.",
    "Inspect for tears, hardening, discoloration, or air bypass.",
    "Initiate a formal deviation and retain all readings.",
])
def test_operational_qualifiers_survive(statement):
    pkg = fixture()
    pkg.modules[3].requirements[0].statement = statement
    result = compile_package(pkg)
    assert statement in result.compiled_prompt_markdown
