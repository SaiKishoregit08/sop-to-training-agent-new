"""Regenerate the offline storyboards with python -m samples.phase10b_storyboards."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from samples.phase10a_eng047 import load_pilot_source
from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage
from src.core.source_visuals import SourceVisualInventory
from src.ingestion.parser import parse_sop_pdf_with_pdf_reader
from src.ppt_builder.teaching_units import ActivityScope, TeachingUnitPlan, prepare_teaching_units
from src.ppt_builder.visual_preview import render_visual_storyboard
from src.ppt_builder.visual_spec import VisualSlideSpec
from src.ppt_builder.visual_storyboard import build_visual_slide_spec
from src.validation.source_grounding_gate import validate_source_grounding
from src.validation.visual_spec import require_verified_visual_spec, validate_visual_slide_spec

_ROOT = Path(__file__).resolve().parents[1]
_SAMPLES = _ROOT / "samples"
_PRIMARY = _SAMPLES / "output" / "actual_ppt"
_OUTPUT = _SAMPLES / "output" / "phase10b_pilot"
_WH_RUN = "58b46e8bbc1440b0ba77f03ef50b9941"
_WH_REQUIREMENT = "M02-REQ-004"


@dataclass(frozen=True)
class StoryboardPilot:
    plan: TeachingUnitPlan
    baseline: TeachingUnitPlan
    original_visuals: SourceVisualInventory
    phase9_trace: dict
    spec: VisualSlideSpec


def _pilot(plan: TeachingUnitPlan, baseline: TeachingUnitPlan, trace: dict) -> StoryboardPilot:
    verified = {row["asset_id"] for row in trace["visuals"]["placements"] if row["status"] == "verified"}
    inventory = SourceVisualInventory(
        sop_id=trace["sop_id"], source_sha256=trace["source_sha256"],
        assets=[asset for asset in trace["source_visual_inventory"] if asset["asset_id"] in verified],
    )
    pending = build_visual_slide_spec(plan, inventory)
    checked = require_verified_visual_spec(validate_visual_slide_spec(pending, plan, baseline, inventory))
    spec = VisualSlideSpec.model_validate_json(checked.model_dump_json())
    require_verified_visual_spec(validate_visual_slide_spec(spec, plan, baseline, inventory))
    return StoryboardPilot(plan, baseline, inventory, trace, spec)


def load_storyboard_pilots() -> tuple[StoryboardPilot, StoryboardPilot]:
    eng_source = load_pilot_source()
    eng_plan = TeachingUnitPlan.model_validate_json(
        (_SAMPLES / "output" / "phase10a_pilot" / "TEACHING_UNITS.json").read_bytes()
    )

    run = _PRIMARY / "SOP-WH-082" / "runs" / _WH_RUN
    package = IntermediateJSONPackage.model_validate_json((run / "SOURCE_INVENTORY.json").read_bytes())
    trace = json.loads((run / "TRACEABILITY_REPORT.json").read_bytes())
    with TemporaryDirectory(prefix="wh082_storyboard_") as directory:
        parsed = parse_sop_pdf_with_pdf_reader(
            _SAMPLES / "input_sops" / package.document_metadata.source_filename,
            assets_output_dir=Path(directory), separate_reviewed_figure_text=True,
        )
        if parsed.quality_report.source_sha256 != package.document_metadata.source_sha256:
            raise ValueError("The WH-082 PDF does not match the original reviewed inventory.")
        grounding = validate_source_grounding(
            parsed, package, strict=True, raise_on_strict=False, verify_claims=True, verify_sequence=True,
        )
    wh = prepare_teaching_units(
        package, grounding, Settings(_env_file=None), scope=(ActivityScope(references=(_WH_REQUIREMENT,)),),
    )
    return _pilot(eng_plan, eng_source.baseline, eng_source.phase9_trace), _pilot(wh, wh, trace)


def _patch_slide(spec: VisualSlideSpec, index: int, **updates) -> VisualSlideSpec:
    slides = list(spec.slides)
    slides[index] = slides[index].model_copy(update=updates)
    return spec.model_copy(update={"slides": tuple(slides)})


def _patch_component(spec: VisualSlideSpec, index: int, select, transform) -> VisualSlideSpec:
    components = list(spec.slides[index].components)
    i = next(i for i, item in enumerate(components) if select(item))
    components[i] = transform(components[i])
    return _patch_slide(spec, index, components=tuple(components))


def mutation_cases(eng: VisualSlideSpec, wh: VisualSlideSpec) -> dict[str, VisualSlideSpec]:
    trial, handover, lifting = eng.slides[2], eng.slides[3], wh.slides[0]
    response = next(edge for edge in trial.edges if edge.kind == "triggers_response")
    guard = next(edge for edge in handover.edges if edge.kind == "required_before_handover")
    cleaning = next(edge for edge in handover.edges if edge.kind == "applies_when")
    first_step = next(edge for edge in trial.edges if edge.kind == "next_step")
    technical = lambda item: item.kind == "technical_parameter"
    return {
        "trial_duration_changed": _patch_component(
            eng, 2, lambda item: item.display_label.startswith("Run a 15-minute"),
            lambda item: item.model_copy(update={"display_label": item.display_label.replace("15-minute", "10-minute")}),
        ),
        "temperature_comparator_changed": _patch_component(
            eng, 2, lambda item: technical(item) and item.display_label == "≤ 65 °C",
            lambda item: item.model_copy(update={"parameters": (item.parameters[0].model_copy(update={"operator": "≥"}),)}),
        ),
        "interlock_condition_changed": _patch_component(
            eng, 2, lambda item: item.condition is not None and "within 2 seconds" in item.condition.statement,
            lambda item: item.model_copy(update={"condition": item.condition.model_copy(update={
                "statement": item.condition.statement.replace("2 seconds", "3 seconds"),
            })}),
        ),
        "failure_edge_removed": _patch_slide(eng, 2, edges=tuple(e for e in trial.edges if e != response)),
        "node_order_reversed": _patch_slide(eng, 2, nodes=trial.nodes[::-1], reveal_order=trial.reveal_order[::-1]),
        "notification_actor_removed": _patch_component(
            eng, 2, lambda item: item.display_label == "Notify Engineering Supervisor and QA",
            lambda item: item.model_copy(update={"display_label": "Notify Engineering Supervisor"}),
        ),
        "handover_before_verification": _patch_slide(eng, 3, edges=tuple(
            e.model_copy(update={"from_node_id": e.to_node_id, "to_node_id": e.from_node_id}) if e == guard else e
            for e in handover.edges
        )),
        "cleaning_relationship_removed": _patch_slide(eng, 3, edges=tuple(e for e in handover.edges if e != cleaning)),
        "unsupported_decision_outcome": _patch_slide(eng, 2, edges=(*trial.edges, response.model_copy(update={
            "edge_id": "VE-unproven-success", "to_node_id": trial.nodes[0].node_id,
        }))),
        "wh_scope_changed": _patch_component(
            wh, 0, technical, lambda item: item.model_copy(update={
                "parameters": (item.parameters[0].model_copy(update={"scope": "Manual lifting · per team"}),),
            }),
        ),
        "wh_alternative_invented": _patch_component(
            wh, 0, lambda item: item.kind == "condition_response",
            lambda item: item.model_copy(update={"fields": (item.fields[0].model_copy(update={
                "text": item.fields[0].text.replace("pallet jacks", "unassisted manual lifting"),
            }),)}),
        ),
        "edge_evidence_missing": _patch_slide(eng, 2, edges=tuple(
            edge.model_copy(update={"evidence": ()}) if edge == response else edge for edge in trial.edges
        )),
        "duplicate_node": _patch_slide(eng, 2, nodes=(*trial.nodes, trial.nodes[0])),
        "duplicate_edge": _patch_slide(eng, 2, edges=(*trial.edges, response)),
        "invalid_graph_endpoint": _patch_slide(eng, 2, edges=tuple(
            e.model_copy(update={"to_node_id": "VN-nonexistent"}) if e == response else e for e in trial.edges
        )),
        "checklist_attribution_removed": _patch_component(
            eng, 2, lambda item: item.kind == "checklist_criterion",
            lambda item: item.model_copy(update={
                "original_visual_ids": (),
                "fields": (item.fields[0].model_copy(update={"label": "SOP body instruction"}),),
            }),
        ),
        "out_of_service_removed": _patch_component(
            eng, 2, lambda item: item.kind == "safety_warning",
            lambda item: item.model_copy(update={"display_label": "Remove the OUT OF SERVICE tag"}),
        ),
        "action_node_invented": _patch_component(
            eng, 2, lambda item: item.display_label == "Restore utilities.",
            lambda item: item.model_copy(update={"display_label": "Apply an extra load."}),
        ),
        "component_evidence_missing": _patch_component(
            wh, 0, technical, lambda item: item.model_copy(update={"evidence": ()}),
        ),
        "mandatory_card_removed": _patch_slide(
            wh, 0, components=tuple(c for c in lifting.components if c.kind != "technical_parameter"),
        ),
        "procedure_cycle": _patch_slide(eng, 2, edges=(*trial.edges, first_step.model_copy(update={
            "edge_id": "VE-unproven-cycle", "from_node_id": first_step.to_node_id,
            "to_node_id": first_step.from_node_id,
        }))),
        "unknown_teaching_unit": _patch_slide(wh, 0, teaching_unit_ids=("TU-unknown",)),
        "cross_scope_response": _patch_slide(eng, 3, edges=tuple(
            e.model_copy(update={"to_node_id": guard.to_node_id}) if e == cleaning else e for e in handover.edges
        )),
    }


def _deck_hashes() -> dict[str, str]:
    values = {}
    for sop in ("SOP-ENG-047", "SOP-WH-082"):
        directory = _PRIMARY / sop
        actual = sha256((directory / "ACTUAL_PPT.pptx").read_bytes()).hexdigest()
        run = directory / "runs" / json.loads((directory / "CURRENT_RUN.json").read_bytes())["run_id"]
        if actual != json.loads((run / "VALIDATION_REPORT.json").read_bytes())["pptx_sha256"]:
            raise ValueError(f"The production deck hash differs from the validation report for {sop}.")
        values[sop] = actual
    return values


def _json(filename: str, obj: object) -> None:
    (_OUTPUT / filename).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _crosswalk(pilot: StoryboardPilot) -> dict:
    spec = pilot.spec
    return {
        "sop_id": spec.sop_id, "source_sha256": spec.source_sha256, "package_sha256": spec.package_sha256,
        "teaching_plan_sha256": spec.teaching_plan_sha256,
        "source_references": [item.model_dump(mode="json") for item in spec.source_references],
        "original_visual_references": [item.model_dump(mode="json") for item in spec.original_visual_references],
        "slides": [
            {"slide_id": slide.slide_id, "title": slide.title,
             "components": [item.model_dump(mode="json") for item in slide.components],
             "nodes": [item.model_dump(mode="json") for item in slide.nodes],
             "edges": [item.model_dump(mode="json") for item in slide.edges]}
            for slide in spec.slides
        ],
    }


def _comparison(eng: StoryboardPilot, wh: StoryboardPilot) -> str:
    sections = [
        "# Phase 9, Phase 10A and Phase 10B comparison",
        "**REVIEW REQUIRED**",
        "The Phase 9 entries are archived teaching sections linked to the production slides. "
        "The Phase 10A entries are verified unit wording, including the WH adapter. "
        "Phase 10B displays validated component labels and relationships. Review of classroom use remains open.",
    ]
    for pilot, keys in ((eng, ("M04-REQ-006", "M06-REQ-003", "M04-REQ-008")), (wh, (_WH_REQUIREMENT,))):
        for key in keys:
            source = next(row for row in pilot.spec.source_references if row.requirement_id == key)
            archived = next(row for row in pilot.phase9_trace["instructional_coverage"] if row["requirement_id"] == key)
            unit = next(unit for unit in pilot.plan.units if unit.unit_id == source.unit_id)
            slide = next(slide for slide in pilot.spec.slides if unit.unit_id in slide.teaching_unit_ids)
            components = [component for component in slide.components
                          if any(ref.evidence_id == source.evidence_id for ref in component.evidence)]
            sections.extend((
                f"## {pilot.spec.sop_id} · {key}",
                "**A. Phase 9 slide wording**\n\n" + "\n".join(f"- {part['text']}" for part in archived["teaching_sections"]),
                "**B. Verified teaching unit**\n\n" + "\n".join(f"- {line.text}" for line in unit.wording
                                                                 if line.evidence_id == source.evidence_id),
                "**C. Phase 10B storyboard**\n\n" + "\n".join(
                    f"- **{item.kind.replace('_', ' ')}** · {item.display_label}"
                    + "".join(f" · {field.label}: {field.text}" for field in item.fields)
                    + "".join(f" · {parameter.display_value}" for parameter in item.parameters
                              if parameter.display_value != item.display_label)
                    for item in components
                ),
                "**Verified connections** " + ", ".join(dict.fromkeys(
                    edge.kind.replace("_", " ") for edge in slide.edges
                    if any(ref.evidence_id == source.evidence_id for ref in edge.evidence)
                )) + ".",
            ))
    return "\n\n".join(sections) + "\n"


def main() -> None:
    hashes = _deck_hashes()
    eng, wh = load_storyboard_pilots()
    pilots = {pilot.spec.sop_id: pilot for pilot in (eng, wh)}
    mutations = []
    for case, candidate in mutation_cases(eng.spec, wh.spec).items():
        pilot = pilots[candidate.sop_id]
        verdict = validate_visual_slide_spec(candidate, pilot.plan, pilot.baseline, pilot.original_visuals)
        if verdict.status != "held_for_review" or verdict.validated_spec is not None:
            raise AssertionError(f"Unsafe visual mutation escaped the validator: {case}")
        mutations.append({"case": case, "sop_id": candidate.sop_id, "status": verdict.status,
                          "diagnostics": [item.model_dump(mode="json") for item in verdict.diagnostics]})
    if _deck_hashes() != hashes:
        raise AssertionError("A production PowerPoint changed during the visual pilot.")
    _OUTPUT.mkdir(parents=True, exist_ok=True)
    stats = []
    for prefix, pilot in (("ENG", eng), ("WH", wh)):
        spec = pilot.spec
        _json(f"{prefix}_VISUAL_SLIDE_SPEC.json", spec.model_dump(mode="json"))
        (_OUTPUT / f"{prefix}_VISUAL_STORYBOARD.md").write_text(render_visual_storyboard(
            spec, pilot.plan, pilot.baseline, pilot.original_visuals,
        ), encoding="utf-8")
        counts = {kind: sum(len(getattr(slide, kind)) for slide in spec.slides)
                  for kind in ("components", "nodes", "edges")}
        stats.append({"sop_id": spec.sop_id, "validation_status": spec.validation_status, "review_status": spec.review_status,
                      "slides": len(spec.slides), **counts, "source_references": len(spec.source_references),
                      "protected_facets": sum(len(ref.protected_facets) for ref in spec.source_references),
                      "original_visual_references": len(spec.original_visual_references)})
    _json("VISUAL_EVIDENCE_CROSSWALK.json", [_crosswalk(eng), _crosswalk(wh)])
    _json("VISUAL_SPEC_VALIDATION.json", {"storyboards": stats, "mutations_held": len(mutations),
                                        "mutations": mutations, "original_pptx_sha256": hashes})
    rows = "\n".join(f"| {m['case'].replace('_', ' ')} | {m['sop_id']} | Held | "
                     + ", ".join(sorted({d["code"] for d in m["diagnostics"]})) + " |" for m in mutations)
    (_OUTPUT / "MUTATION_TEST_RESULTS.md").write_text(
        "# Visual storyboard mutation results\n\n"
        f"All {len(mutations)} unsafe proposals were held with source or topology diagnostics.\n\n"
        "| Mutation | SOP | Result | Diagnostics |\n| --- | --- | --- | --- |\n" + rows + "\n",
        encoding="utf-8",
    )
    (_OUTPUT / "PHASE9_VS_PHASE10B_COMPARISON.md").write_text(_comparison(eng, wh), encoding="utf-8")


if __name__ == "__main__":
    main()

