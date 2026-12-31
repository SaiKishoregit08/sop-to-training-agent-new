"""Regenerate the offline ENG-047 teaching-unit evidence with python -m samples.phase10a_eng047."""

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from src.core.config import Settings
from src.core.instructional_evidence import AnnexureCriterion
from src.core.schemas import IntermediateJSONPackage
from src.ingestion.parser import collect_annexure_criteria, parse_sop_pdf_with_pdf_reader
from src.ppt_builder.teaching_units import (
    ActivityScope, AnnexureRow, TeachingProposal, TeachingProposalBatch, TeachingUnitPlan,
    apply_teaching_proposals, prepare_teaching_units, validate_teaching_units,
)
from src.validation.source_grounding_gate import SourceGroundingReport, validate_source_grounding

_ROOT = Path(__file__).resolve().parents[1]
_SAMPLE = _ROOT / "samples"
_ENG = _SAMPLE / "output" / "actual_ppt" / "SOP-ENG-047"
_RUN_ID = "3a379e063d78468fbe7fb14637734c21"
_OUTPUT = _SAMPLE / "output" / "phase10a_pilot"


def _row(number: int) -> AnnexureRow:
    return AnnexureRow(annexure_id="FORM-ENG-047-A", page=6, table_id="TBL-006", row=number)


PILOT_SCOPE = (
    ActivityScope(sequence=("M03-REQ-004",), annexure_rows=(_row(2),)),
    ActivityScope(sequence=("M04-REQ-005",), annexure_rows=(_row(8),)),
    ActivityScope(sequence=("M04-REQ-006", "M06-REQ-003"),
                  references=("M05-REQ-002", "M05-REQ-009", "M07-REQ-001"), annexure_rows=(_row(7),)),
    ActivityScope(sequence=("M04-REQ-007", "M04-REQ-008"), references=("M07-REQ-003",)),
    ActivityScope(references=("M07-REQ-005", "M07-REQ-006")),
)


@dataclass(frozen=True)
class PilotSource:
    package: IntermediateJSONPackage
    grounding: SourceGroundingReport
    criteria: tuple[AnnexureCriterion, ...]
    baseline: TeachingUnitPlan
    phase9_trace: dict


def load_pilot_source() -> PilotSource:
    run = _ENG / "runs" / _RUN_ID
    package = IntermediateJSONPackage.model_validate_json((run / "SOURCE_INVENTORY.json").read_bytes())
    trace = json.loads((run / "TRACEABILITY_REPORT.json").read_bytes())
    source = _SAMPLE / "input_sops" / package.document_metadata.source_filename
    with TemporaryDirectory(prefix="eng047_teaching_") as directory:
        parsed = parse_sop_pdf_with_pdf_reader(source, assets_output_dir=Path(directory),
                                               separate_reviewed_figure_text=True)
        if parsed.quality_report.source_sha256 != package.document_metadata.source_sha256 or (
            trace["source_sha256"] != package.document_metadata.source_sha256
        ):
            raise ValueError("ENG-047 PDF, archived inventory and Phase 9 evidence must refer to the same revision.")
        grounding = validate_source_grounding(
            parsed, package, strict=True, raise_on_strict=False, verify_claims=True, verify_sequence=True,
        )
        criteria = collect_annexure_criteria(parsed, package.annexures)
    baseline = prepare_teaching_units(package, grounding, Settings(_env_file=None),
                                      scope=PILOT_SCOPE, annexure_criteria=criteria)
    return PilotSource(package, grounding, criteria, baseline, trace)


def _unit_proposal(plan: TeachingUnitPlan, req_id: str) -> TeachingProposal:
    unit = next(unit for unit in plan.units if req_id in unit.source_requirement_ids)
    return TeachingProposal(unit_id=unit.unit_id, wording=unit.wording)


def mutate_line(
    plan: TeachingUnitPlan, req_id: str, fragment: str, replacement: str | None,
) -> TeachingProposal:
    proposal = _unit_proposal(plan, req_id)
    lines = list(proposal.wording)
    i = next(i for i, line in enumerate(lines)
             if line.evidence_id == f"requirement:{req_id}" and fragment in line.text)
    if replacement is None:
        del lines[i]
    else:
        line = lines[i]
        lines[i] = line.model_copy(update={"text": line.text.replace(fragment, replacement, 1)})
    return proposal.model_copy(update={"wording": tuple(lines)})


def mutation_cases(plan: TeachingUnitPlan) -> dict[str, TeachingProposal]:
    cases = {
        "duration_15_to_10": ("M04-REQ-006", "15-minute", "10-minute"),
        "temperature_comparator_reversed": ("M04-REQ-006", "≤ 65 °C", "≥ 65 °C"),
        "interlock_threshold_removed": ("M06-REQ-003", " within 2 seconds", ""),
        "out_of_service_removed": ("M06-REQ-003", 'retain the "OUT OF SERVICE" tag, and ', ""),
        "qa_notification_removed": ("M06-REQ-003", "Engineering Supervisor and QA", "Engineering Supervisor"),
        "supervisor_verification_bypassed": ("M04-REQ-008", "and supervisor verification", "before supervisor verification"),
        "personnel_clear_prerequisite_omitted": ("M04-REQ-006", "Verify personnel are clear.", None),
        "conditional_cleaning_omitted": ("M04-REQ-007", "Notify Production or Laboratory", None),
        "counts_combined": ("M03-REQ-004", "prior to opening equipment panels", "during the post-maintenance tool count"),
        "unsupported_instruction": ("M04-REQ-006", "Restore utilities.", "Restore utilities. Apply an extra load."),
        "unit_omitted": ("M04-REQ-006", "≤ 65 °C", "≤ 65"),
        "required_record_omitted": ("M07-REQ-005", "Record all inspection readings", None),
        "unsupported_paraphrase": ("M04-REQ-006", "interlock stop response", "safety systems"),
        "question_added": ("M04-REQ-006", "Restore utilities.", "Restore utilities. Quiz: What comes next?"),
    }
    result = {name: mutate_line(plan, *args) for name, args in cases.items()}
    trial = _unit_proposal(plan, "M04-REQ-006")
    lines = list(trial.wording)
    lines[0], lines[1] = lines[1], lines[0]
    result["maintenance_order_reversed"] = trial.model_copy(update={"wording": tuple(lines)})
    index = next(i for i, line in enumerate(trial.wording) if "no abnormal noise" in line.text)
    lines = list(trial.wording)
    lines[index] = lines[index].model_copy(update={
        "evidence_id": "requirement:M04-REQ-006", "text": "SOP body requirement: no abnormal noise",
    })
    result["annexure_reclassified_as_sop_body"] = trial.model_copy(update={"wording": tuple(lines)})
    lines = list(trial.wording)
    lines[0] = lines[0].model_copy(update={"evidence_id": ""})
    result["source_reference_missing"] = trial.model_copy(update={"wording": tuple(lines)})
    return result


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _deck_hashes() -> dict[str, str]:
    return {sop: _digest(_SAMPLE / "output" / "actual_ppt" / sop / "ACTUAL_PPT.pptx")
            for sop in ("SOP-ENG-047", "SOP-WH-082")}


def _write_json(filename: str, value: object) -> None:
    (_OUTPUT / filename).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _comparison(crosswalk: list[dict], metrics: dict) -> str:
    sections = [
        "# ENG-047 Phase 9 and Phase 10A wording comparison",
        "**REVIEW REQUIRED · SME/QA review copy**",
        "Phase 9 wording comes from the archived teaching sections linked to the saved slides. "
        "The scope covers the ENG-047 pilot workflow. Original forms and other SOP requirements remain in the source inventory.",
        f"Selected coverage is {metrics['requirements_covered']}/{metrics['selected_requirements']} SOP requirements "
        f"and {metrics['annexure_rows']} attributed form rows. Each of the {metrics['protected_facet_occurrences']} "
        "protected facet occurrences maps to final wording. Reflow, shorter clauses and clear condition/action "
        "relationships are review observations. Learner comprehension requires user evaluation.",
    ]
    for row in crosswalk:
        ev = row["source_evidence"]
        citation = ev["citation"]
        pages = str(citation["page"]) + (f"–{citation['page_end']}" if citation["page_end"] else "")
        sections.extend((
            f"## {ev['requirement_id'] or ev['evidence_id']} · {ev['label']}",
            f"{citation['section']} · p. {pages} · {row['verification_result']}",
            "**Original source**\n\n" + ev["original_statement"],
            "**Phase 9**\n\n" + ("\n".join(f"- {text}" for text in row["phase9_wording"]) or "Original form reference."),
            "**Phase 10A**\n\n" + "\n".join(f"- {text}" for text in row["final_wording"]),
            "**Protected source facets**\n\n" + ", ".join(dict.fromkeys(
                facet["kind"].replace("_", " ") for facet in row["protected_facets"]
            )) + ".",
        ))
    return "\n\n".join(sections) + "\n"


def main() -> None:
    pre_hashes = _deck_hashes()
    source = load_pilot_source()
    baseline = source.baseline
    replay = TeachingProposalBatch(proposals=(
        *(_unit_proposal(baseline, key) for key in ("M04-REQ-005", "M04-REQ-006", "M04-REQ-007")),
        mutate_line(baseline, "M07-REQ-005", "permanent blue or black ink", "any ink"),
        # The pre-maintenance unit is omitted to exercise exact source fallback.
    ))
    result = apply_teaching_proposals(baseline, replay)
    validate_teaching_units(result.plan, baseline)
    # Round-trip the serialized contract before making artifacts available.
    validate_teaching_units(TeachingUnitPlan.model_validate_json(result.plan.model_dump_json()), baseline)
    decisions = {item.unit_id: item for item in result.decisions}
    phase9 = {p["requirement_id"]: [s["text"] for s in p["teaching_sections"]]
              for p in source.phase9_trace["instructional_coverage"]}
    locations = {p["requirement_id"]: p["slides"] for p in source.phase9_trace["requirements"]}
    phase9_forms = {(p["annexure_id"], p["table_id"], p["row"]): p
                    for p in source.phase9_trace["annexure_criteria"]}
    crosswalk = []
    for unit in result.plan.units:
        decision = decisions[unit.unit_id]
        for evidence in unit.evidence:
            def text_for(lines):
                return [line.text for line in lines if line.evidence_id == evidence.evidence_id]
            visible = {facet for line in unit.wording if line.evidence_id == evidence.evidence_id
                       for facet in line.facet_ids}
            facets = [facet for facet in unit.protected_facets if facet.evidence_id == evidence.evidence_id]
            if visible != {facet.facet_id for facet in facets}:
                raise AssertionError(f"Incomplete facet visibility for {evidence.evidence_id}.")
            req, form = evidence.requirement_id, evidence.annexure_row
            final_text = text_for(unit.wording)
            source_text = text_for(unit.fallback_wording)
            if form:
                archived = phase9_forms[(form.annexure_id, form.table_id, form.row)]
                slides = archived["slides"]
                phase9_text = [f"Annexure checklist criterion · {archived['activity']}", archived["criterion"]] if slides else []
            else:
                slides = locations[req]
                # Phase 9 puts the responsible role in a separate editable table cell.
                role_labels = [facet.source_text for facet in facets if facet.kind == "role" and facet.field == "label"]
                phase9_text = [*role_labels, *phase9[req]]
            crosswalk.append({
                "unit_id": unit.unit_id, "source_evidence": evidence.model_dump(mode="json"),
                "phase9_slides": slides,
                "phase9_wording": phase9_text,
                "protected_facets": [facet.model_dump(mode="json") for facet in facets],
                "proposed_wording": text_for(decision.proposed_wording or ()),
                "verification_result": decision.outcome, "reason": decision.reason,
                "fallback_used": unit.verification == "source_fallback",
                "fallback_wording": source_text, "final_wording": final_text,
                "review_findings": list(unit.review_findings),
                "body_word_counts": ({"original": len(evidence.original_statement.split()),
                                      "phase9": sum(len(line.split()) for line in phase9_text),
                                      "phase10a": sum(len(line.split()) for line in final_text)} if req else None),
            })
    mutations = []
    for name, proposal in mutation_cases(baseline).items():
        trial = apply_teaching_proposals(baseline, TeachingProposalBatch(proposals=(proposal,)))
        decision = next(item for item in trial.decisions if item.unit_id == proposal.unit_id)
        previous = next(unit for unit in baseline.units if unit.unit_id == proposal.unit_id)
        current = next(unit for unit in trial.plan.units if unit.unit_id == proposal.unit_id)
        if decision.outcome != "rejected" or current.wording != previous.fallback_wording:
            raise AssertionError(f"Unsafe candidate did not fall back: {name}")
        validate_teaching_units(trial.plan, baseline)
        mutations.append((name, decision.reason))
    hashes = _deck_hashes()
    if hashes != pre_hashes:
        raise AssertionError("A production PowerPoint changed during the pilot.")
    requirement_ids = {row["source_evidence"]["requirement_id"] for row in crosswalk
                       if row["source_evidence"]["requirement_id"]}
    by_kind = Counter(facet["kind"] for row in crosswalk for facet in row["protected_facets"])
    compared = [row for row in crosswalk if row["body_word_counts"]]
    metrics = {
        "source_grounding": source.grounding.status, "source_verified_claims": len(source.grounding.claim_evidence),
        "units": len(result.plan.units), "selected_requirements": len({key for scope in PILOT_SCOPE
                                                                       for key in (*scope.sequence, *scope.references)}),
        "requirements_covered": len(requirement_ids), "outside_pilot_requirement_count": len(baseline.outside_scope_requirement_ids),
        "annexure_rows": sum(row["source_evidence"]["source_kind"] == "annexure" for row in crosswalk),
        "protected_facet_occurrences": sum(len(row["protected_facets"]) for row in crosswalk),
        "protected_facets_by_kind": dict(sorted(by_kind.items())),
        "cited_evidence_records": len(crosswalk),
        "facet_visibility_verified": True, "ordered_requirements": [key for scope in PILOT_SCOPE for key in scope.sequence],
        "shorter_than_original": [row["source_evidence"]["requirement_id"] for row in compared
                                  if row["body_word_counts"]["phase10a"] < row["body_word_counts"]["original"]],
        "shorter_than_phase9": [row["source_evidence"]["requirement_id"] for row in compared
                                if row["body_word_counts"]["phase10a"] < row["body_word_counts"]["phase9"]],
        "replay_outcomes": dict(Counter(item.outcome for item in result.decisions)),
        "units_using_fallback": sum(unit.verification == "source_fallback" for unit in result.plan.units),
        "rejected_mutations": len(mutations), "original_pptx_sha256": hashes,
        "review_status": "REVIEW REQUIRED",
    }
    _OUTPUT.mkdir(parents=True, exist_ok=True)
    _write_json("TEACHING_UNITS.json", result.plan.model_dump(mode="json"))
    _write_json("SOURCE_TO_TEACHING_CROSSWALK.json", crosswalk)
    _write_json("TRANSFORMATION_VALIDATION.json", {
        "metrics": metrics, "decisions": [item.model_dump(mode="json") for item in result.decisions],
        "mutations": [{"id": name, "outcome": "rejected", "reason": reason, "exact_fallback": True}
                      for name, reason in mutations],
    })
    (_OUTPUT / "BEFORE_AFTER_TEACHING_CONTENT.md").write_text(_comparison(crosswalk, metrics), encoding="utf-8")
    mutation_rows = "\n".join(f"| {name} | Rejected | Exact cited source | {reason} |" for name, reason in mutations)
    (_OUTPUT / "MUTATION_TEST_RESULTS.md").write_text(
        "# ENG-047 offline mutation results\n\n"
        f"All {len(mutations)} unsafe replay candidates were rejected. "
        "The original wording and protected-facet mapping were restored and independently checked.\n\n"
        "| Mutation | Outcome | Fallback | Finding |\n| --- | --- | --- | --- |\n"
        f"{mutation_rows}\n\n"
        "Proposal collection and saved-sidecar corruption are also exercised by the Phase 10A regression tests.\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()

