"""Run the selected Phase 10G0 slices offline by default, or use --live explicitly."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from PIL import Image, ImageDraw

from src.api.actual_ppt import _publication_lock, _replace_file
from src.api.visual_training_artifacts import _previews
from src.core.config import Settings
from src.ppt_builder.operational_fact_graph import RelationSlice, SourceSlice, build_operational_fact_graph
from src.ppt_builder.teaching_units import TeachingUnitPlan
from src.ppt_builder.visual_intent_provider import messages_for, request_visual_intents
from src.ppt_builder.visual_intent_rendering import quality_regression, render_intents, validate_intent_deck
from src.validation.pptx_render import inspect_rendered_deck
from src.validation.source_grounding_gate import SourceGroundingReport
from src.validation.visual_intent import AIVisualIntentProposal, validate_visual_intent

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
PILOT = OUTPUT / "phase10g0_poc"
CONTROL = {"SOP-ENG-047": "f64c5927f7ad40ca86ebe7b57b464821", "SOP-WH-082": "83753b9bef19417abbf66359ee1c5baf"}
EXPECTED = {"SOP-ENG-047": "270f5d36bb3eeca693cd8f8620fa9e2a4caeccd09eabc1af89aa1fe223fa26bd",
            "SOP-WH-082": "1de12581dcaade1d977ea025c170c9ba6edbe789e8bbb2d08628b3cabe7ddada"}


def file_sha(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _controls():
    result = {str(p.relative_to(OUTPUT)): file_sha(p) for p in (OUTPUT / "phase10f_pilot").rglob("*") if p.is_file()}
    for sop, expected in EXPECTED.items():
        path = OUTPUT / "actual_ppt" / sop / "ACTUAL_PPT.pptx"
        value = file_sha(path)
        if value != expected:
            raise ValueError(f"Production control for {sop} differs from the reviewed baseline.")
        result[str(path.relative_to(OUTPUT))] = value
    return result


def _read_control(sop):
    root = OUTPUT / "phase10f_pilot" / sop / "runs" / CONTROL[sop]
    manifest = json.loads((root / "CURRENT_RUN.json").read_bytes())
    for name in ("TEACHING_UNIT_PLAN.json", "SOURCE_COVERAGE_REPORT.json", "SOURCE_TO_FINAL_SLIDE_CROSSWALK.json"):
        if manifest["status"] != "published" or file_sha(root / name) != manifest["artifact_sha256"][name]:
            raise ValueError("Selected Phase 10F reference evidence is no longer the recorded file.")
    raw = json.loads((root / "SOURCE_COVERAGE_REPORT.json").read_bytes())
    source = ROOT / "input_sops" / raw["source_filename"]
    plan = TeachingUnitPlan.model_validate_json((root / "TEACHING_UNIT_PLAN.json").read_bytes())
    if file_sha(source) != plan.source_sha256 or plan.source_sha256 != manifest["source_sha256"]:
        raise ValueError("The checked-in source revision differs from the reviewed evidence.")
    grounding = SourceGroundingReport.model_validate({key: raw[key] for key in SourceGroundingReport.model_fields})
    crosswalk = json.loads((root / "SOURCE_TO_FINAL_SLIDE_CROSSWALK.json").read_bytes())
    return plan, grounding, {r["requirement_id"]: r for r in crosswalk}


def _one(key, kind, label, marker):
    return SourceSlice(key, ((marker, kind, label),))


def pilot_graphs():
    loaded = {sop: _read_control(sop) for sop in CONTROL}
    cases = (
        ("eng-interlock", "SOP-ENG-047", "Failed trial handover", "Identify either trigger and the complete response.",
         (SourceSlice("M06-REQ-003", (("If any safety interlock", "alternative_trigger", "Either trigger"),
                                    ("abort handover", "failure_response", "Required response"))),),
         (RelationSlice(0, 1, "triggers_response", "any"),)),
        ("wh-damage", "SOP-WH-082", "Damaged container response", "Recognize the listed triggers and preserve the full response.",
         (SourceSlice("M06-REQ-003", (("If a container is dropped", "alternative_trigger", "Any listed trigger"),
                                    ("immediately halt transfer", "failure_response", "Required response"))),),
         (RelationSlice(0, 1, "triggers_response", "any"),)),
        ("wh-mal", "SOP-WH-082", "Exterior material airlock transfer", "Follow the documented order before signaling the handler.",
         (SourceSlice("M04-REQ-003", (
             ("Open the outer MAL door", "action", "Open outer door"),
             ("roll the loaded HDPE", "action", "Move the load"),
             ("close the outer door", "action", "Close outer door"),
             ("wait a minimum", "action", "Wait before signaling"),
         )),), tuple(RelationSlice(i, i + 1, "next_step") for i in range(3))),
        ("wh-lift", "SOP-WH-082", "Manual lifting and heavy containers", "Keep the operator limit and container alternatives distinct.",
         (SourceSlice("M02-REQ-004", (("Manual lifting is", "scope", "Manual lifting per single operator"),
                                    ("Drums or bulk containers", "condition", "Drums or bulk containers"))),), ()),
        ("eng-count", "SOP-ENG-047", "Tool count and reconciliation", "Distinguish the two documented checkpoints.",
         (_one("M03-REQ-004", "prerequisite", "Before opening panels", "Count and record"),
          _one("M04-REQ-005", "action", "Before energizing equipment", "Reinstall all guards")), ()),
        ("wh-crt", "SOP-WH-082", "Controlled room temperature", "Read the limit together with its scope and monitoring.",
         (_one("M05-REQ-002", "scope", "Temperature and monitoring", "Control Parameter:"),), ()),
        ("wh-exception", "SOP-WH-082", "Single-batch rule and dispatch exception",
         "Keep the restricted sealed-dispatch exception with all of its qualifiers.",
         (_one("M06-REQ-001", "prohibition", "Transfer rule", "Transfer strictly"),
          _one("M06-REQ-002", "exception", "Restricted dispatch exception", "Consolidated pallet transfers")), ()),
    )
    graphs, controls = [], {}
    for case, sop, title, objective, selections, relations in cases:
        plan, grounding, crosswalk = loaded[sop]
        placements = [crosswalk[s.requirement_id] for s in selections]
        if any(p["verification"] != "verified" for p in placements):
            raise ValueError(f"The Phase 10F visible coverage certificate for {case} is missing.")
        controls[case] = sorted({p["slide"] for row in placements for p in row["visible_placements"]})
        graphs.append(build_operational_fact_graph(plan, grounding, case_id=case, title=title,
                                                   objective=objective, slices=selections, relations=relations))
    return tuple(graphs), controls


def proposal_for(graph, kind, rationale, **options):
    return AIVisualIntentProposal(case_id=graph.case_id, learning_objective_id=graph.learning_objective_id,
                                  placement=graph.placement, visual_type=kind, fact_ids=tuple(f.fact_id for f in graph.facts),
                                  edge_ids=tuple(e.edge_id for e in graph.relations), design_rationale=rationale, **options)


def replay(graph):
    choices = {
        "eng-interlock": ("conditional_response", "Show the two alternatives as one trigger group with one response."),
        "wh-damage": ("conditional_response", "Keep the response facing the stated trigger group."),
        "wh-mal": ("process", "Put each documented action on the visible reading path."),
        "wh-lift": ("parameter_hero", "Highlight the scoped lifting limit and separate the container case."),
        "eng-count": ("checklist", "Set the two checkpoints apart without drawing a connector across activities."),
        "wh-crt": ("comparison_matrix", "Keep the source's parameter, applicability, bound and monitoring in one row."),
        "wh-exception": ("comparison_matrix", "Give the general rule and its exact exception adjacent cells."),
    }
    kind, reason = choices[graph.case_id]
    emphasis = {"emphasis_fact_ids": (next(f.fact_id for f in graph.facts
        if f.kind == "numerical_limit" and f.text == "maximum of 20 kg"),)} if kind == "parameter_hero" else {}
    return proposal_for(graph, kind, reason, **emphasis)


def save_json(directory, name, payload):
    (directory / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _render_bundle(run, name, choices, settings):
    target = run / name
    target.mkdir()
    content = render_intents(choices)
    with TemporaryDirectory(prefix="sop10g0_") as temporary:
        stage = Path(temporary)
        disposition, findings, _ = inspect_rendered_deck(content, stage, settings.pptx_render_executable)
        if disposition != "passed":
            raise ValueError(f"LibreOffice {disposition} for {name}: {[f.code for f in findings]}")
        rendered = (stage / "training.pdf").read_bytes()
    checked = validate_intent_deck(content, choices, pdf_bytes=rendered)
    _, previews = _previews(rendered, len(choices))
    save_json(target, "SAVED_AND_RENDERED_VALIDATION.json", checked)
    if not checked["passed"]:
        raise ValueError(f"Saved or rendered validation held {name}: {checked['issues']}")
    for key, data in previews.items():
        path = target / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (target / f"{name}.pptx").write_bytes(content)
    return checked


def _side_by_side(run, graphs):
    board = Image.new("RGB", (1000, 49 + 314 * len(graphs)), "#e9eff2")
    draw = ImageDraw.Draw(board)
    draw.text((14, 15), "FIXED EXACT-SOURCE TEMPLATE", fill="#102942")
    draw.text((511, 15), "VISUAL INTENT SELECTION", fill="#102942")
    for i, graph in enumerate(graphs, 1):
        y = 43 + (i - 1) * 314
        for j, arm in enumerate(("FIXED_TEMPLATE", "VISUAL_INTENT")):
            with Image.open(run / arm / "slides" / f"{i:03}.png") as src:
                src.thumbnail((480, 280), Image.Resampling.LANCZOS)
                board.paste(src, (12 + j * 496, y))
        draw.text((14, y + 277), f"{i:02} {graph.title}", fill="#102942")
    board.save(run / "BEFORE_AFTER_CONTACT_SHEET.png")


def run_pilot(*, live=False, input_usd_per_million=None, output_usd_per_million=None) -> Path:
    started = perf_counter()
    before = _controls()
    if PILOT.resolve() != PILOT:
        raise ValueError("The pilot root must remain an isolated local directory.")
    run_id = uuid4().hex
    run = PILOT / "runs" / run_id
    run.mkdir(parents=True)
    status = "held"
    try:
        graphs, controls = pilot_graphs()
        settings = Settings() if live else Settings(_env_file=None)
        save_json(run, "OPERATIONAL_FACT_GRAPH.json", [g.model_dump(mode="json") for g in graphs])
        save_json(run, "PROMPT_MESSAGES.json", {g.case_id: messages_for(g) for g in graphs})
        fallback = [(g, proposal_for(g, "source_prose", "Preserve the full exact source clause.")) for g in graphs]
        if live:
            proposals, calls = request_visual_intents(graphs, settings)
        else:
            begin = perf_counter()
            proposals, calls = {g.case_id: replay(g) for g in graphs}, []
            replay_time = perf_counter() - begin
        tokens_in = [r["input_tokens"] for r in calls if r.get("input_tokens") is not None]
        tokens_out = [r["output_tokens"] for r in calls if r.get("output_tokens") is not None]
        cost = (sum(tokens_in) * input_usd_per_million + sum(tokens_out) * output_usd_per_million) / 1_000_000 if (
            len(tokens_in) == len(tokens_out) == len(calls) and calls and
            input_usd_per_million is not None and output_usd_per_million is not None) else None
        provider = {"mode": "live" if live else "offline_replay", "provider": settings.llm_provider if live else None,
                    "requested_model": settings.llm_model if live else None, "calls": calls,
                    "real_requests_attempted": sum(r["attempted"] for r in calls),
                    "live_latency_seconds": round(sum(r.get("seconds", 0) for r in calls), 4) if live else None,
                    "replay_seconds": None if live else round(replay_time, 6),
                    "input_tokens": sum(tokens_in) if tokens_in else None, "output_tokens": sum(tokens_out) if tokens_out else None,
                    "estimated_usd": cost if live else 0.0, "paid_calls": None if live else 0}
        save_json(run, "PROVIDER_INVOCATION_REPORT.json", provider)
        chart_case = next(g for g in graphs if g.case_id == "wh-crt")
        pie = proposal_for(chart_case, "pie", "Intentional unsupported chart for negative testing.")
        save_json(run, "AI_VISUAL_INTENT_PROPOSALS.json", {"suggested": [p.model_dump(mode="json") for p in proposals.values()],
                                                         "deliberate_negative": pie.model_dump(mode="json")})
        rejected = [validate_visual_intent(chart_case, pie, trusted=chart_case).model_dump(mode="json")]
        choices, decisions = [], []
        for graph, control in fallback:
            proposed = proposals.get(graph.case_id)
            checked = validate_visual_intent(graph, proposed, trusted=graph) if proposed else None
            selected = proposed if checked and checked.status == "verified" else control
            reason = ("verified" if selected is proposed else "provider_unavailable" if checked is None else "semantic_hold")
            fixed = [(graph, control)]
            baseline = validate_intent_deck(render_intents(fixed), fixed)
            if selected is proposed:
                try:
                    candidate = [(graph, proposed)]
                    review = validate_intent_deck(render_intents(candidate), candidate)
                    if quality_regression(review, baseline):
                        raise ValueError(str(review["issues"] or "operational typography regressed"))
                except ValueError as exc:
                    selected, reason = control, f"quality_hold: {exc}"
            decisions.append({"case_id": graph.case_id, "selected": selected.visual_type, "reason": reason,
                              "validation": checked.model_dump(mode="json") if checked else None})
            if selected is control:
                rejected.append(decisions[-1])
            choices.append((graph, selected))
        save_json(run, "VISUAL_INTENT_VALIDATION.json", decisions)
        save_json(run, "REJECTED_INTENTS.json", rejected)
        fixed = _render_bundle(run, "FIXED_TEMPLATE", fallback, settings)
        try:
            design = _render_bundle(run, "VISUAL_INTENT", choices, settings)
        except ValueError as exc:
            # Publish the separately verified source-safe fallback with the render failure evidence.
            save_json(run, "RENDERED_INTENT_HOLD.json", {"reason": str(exc), "fallback": "FIXED_TEMPLATE"})
            design = fixed
            status = "source_fallback_review"
        else:
            _side_by_side(run, graphs)
            status = "published_review"
        mini = run / "MINI_DECKS"
        mini.mkdir()
        for graph, proposal in choices if status == "published_review" else fallback:
            standalone = [(graph, proposal)]
            content = render_intents(standalone)
            if not validate_intent_deck(content, standalone)["passed"]:
                raise ValueError(f"The standalone copy of {graph.case_id} failed saved-object checks.")
            (mini / f"{graph.case_id}.pptx").write_bytes(content)
        save_json(run, "SOURCE_TO_VISUAL_CROSSWALK.json", {"fixed": fixed["crosswalk"], "visual_intent": design["crosswalk"],
                                                         "phase10f_control_slide_numbers": controls})
        save_json(run, "DESIGN_COMPARISON_METRICS.json", {"fixed": fixed["slides"], "visual_intent": design["slides"],
                                                        "human_design_rating": "not_assessed", "sme_review": "not_assessed"})
        (run / "BEFORE_AFTER_DESIGN_REVIEW.md").write_text(
            "# Phase 10G0 fixed template and visual intent\n\n"
            "| Source slice | Phase 10F slides | Fixed | Visual intent | Words in largest block, fixed → intent |\n"
            "| --- | --- | --- | --- | ---: |\n" + "".join(
                f"| {g.title} | {', '.join(map(str, controls[g.case_id]))} | {a['visual_type']} | {b['visual_type']} | "
                f"{a['largest_body_block_words']} → {b['largest_body_block_words']} |\n"
                for g, a, b in zip(graphs, fixed["slides"], design["slides"], strict=True)) +
            "\nBoth arms use the same source certificates. Human design and SME ratings are pending. "
            "Phase 10F is the full-SOP reference. The fixed arm is a controlled same-slice exact-source layout.\n",
            encoding="utf-8",
        )
    except (ValueError, OSError, KeyError) as exc:
        status = "held"
        save_json(run, "RUN_HOLD.json", {"error": str(exc)})
        raise
    finally:
        protected = _controls() == before
        if not protected:
            status = "held"
        files = {p.relative_to(run).as_posix(): file_sha(p) for p in run.rglob("*") if p.is_file()}
        manifest = {"run_id": run_id, "status": status, "review": "REVIEW REQUIRED",
                    "artifacts": files, "fixed_deck": "FIXED_TEMPLATE/FIXED_TEMPLATE.pptx" if status != "held" else None,
                    "visual_deck": ("VISUAL_INTENT/VISUAL_INTENT.pptx" if status == "published_review" else
                                    "FIXED_TEMPLATE/FIXED_TEMPLATE.pptx" if status == "source_fallback_review" else None),
                    "phase10f_and_production_unchanged": protected, "protected_file_count": len(before),
                    "phase9_sha256": EXPECTED,
                    "seconds": round(perf_counter() - started, 3)}
        save_json(run, "CURRENT_RUN.json", manifest)
        with _publication_lock(PILOT):
            _replace_file(PILOT / "CURRENT_RUN.json", (run / "CURRENT_RUN.json").read_bytes())
        if not protected:
            raise ValueError("Protected Phase 9 or Phase 10F files changed during the pilot.")
    return run


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--input-usd-per-million", type=float)
    parser.add_argument("--output-usd-per-million", type=float)
    args = parser.parse_args()
    print(run_pilot(live=args.live, input_usd_per_million=args.input_usd_per_million,
                    output_usd_per_million=args.output_usd_per_million))
