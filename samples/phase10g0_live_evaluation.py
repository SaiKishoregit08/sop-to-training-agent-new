"""Run blinded Phase 10G0 design selection against pinned, rendered Phase 10F controls."""

from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from samples.phase10g0_poc import (
    CONTROL, OUTPUT, PILOT, _controls, _read_control, _render_bundle, file_sha, pilot_graphs, proposal_for, save_json,
)
from src.api.actual_ppt import _publication_lock, _replace_file
from src.core.config import Settings
from src.ppt_builder.operational_fact_graph import RelationSlice, SourceSlice, build_operational_fact_graph
from src.ppt_builder.visual_intent_provider import messages_for, request_visual_intents
from src.ppt_builder.visual_intent_rendering import quality_regression, render_intents, validate_intent_deck
from src.validation.visual_intent import validate_visual_intent


OUT = OUTPUT / "phase10g0_live_evaluation"
REPLAY_ID = "eb53c86d90a5417caa68037b0da7ba6d"


def explicit_coverage_messages(graph):
    messages = messages_for(graph)
    messages[0]["content"] += (
        " First copy required_output_fields verbatim, including every fact_id and edge_id in order. "
        "Those arrays certify coverage of the entire graph. Do not filter them to the items you will emphasize, "
        "even when fact text repeats. Then decide visual_type independently. "
        "Set emphasis_fact_ids to [] for every type except parameter_hero. A parameter hero requires one numerically "
        "scoped source fact and cannot replace a trigger-response relationship. "
        "Do not use document_zoom when source_zooms is empty. Do not choose a chart when datasets is empty. "
        "A process requires a verified next_step chain. A conditional response requires a verified triggers_response edge. "
        "Use comparison_matrix only for a technical table, a documented condition-response pair, or a rule with its "
        "source exception. If still unsure, choose source_prose and copy all required_output_fields unchanged."
    )
    data = json.loads(messages[1]["content"])
    data["required_output_fields"] = {
        "schema_version": "1.0", "case_id": graph.case_id, "learning_objective_id": graph.learning_objective_id,
        "placement": graph.placement, "fact_ids": [f.fact_id for f in graph.facts],
        "edge_ids": [e.edge_id for e in graph.relations], "fallback": "source_prose",
    }
    messages[1]["content"] = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return messages


def _hero_scope_is_complete(graph, proposal):
    if proposal.visual_type != "parameter_hero":
        return True
    focus = next(fact for fact in graph.facts if fact.fact_id == proposal.emphasis_fact_ids[0])
    measures = {fact.text for fact in graph.facts if fact.kind == "numerical_limit"
                and fact.evidence.field == "original_statement" and set(focus.block_ids) & set(fact.block_ids)}
    # A single enlarged number cannot stand in for a range or multiple distinct controls.
    return not measures or all(measure in focus.text for measure in measures)


def evaluation_graphs():
    seen, control_slides = pilot_graphs()
    definitions = (
        ("wh-receipt-unseen", "SOP-WH-082", "Cleanroom receipt and pass-box handling",
         "Preserve clean-side receipt controls and transfer timing.", "M04-REQ-004",
         (("On the clean side", "action", "Clean-side access"),
          ("verify label and seal", "action", "Label and seal"),
          ("transfer containers", "action", "Receiving trolley"),
          ("complete immediate transfer", "action", "Transfer timing")),
         tuple(RelationSlice(i, i+1, "next_step") for i in range(3))),
        ("wh-excursion-unseen", "SOP-WH-082", "Cold-chain excursion escalation",
         "Preserve the arrival review, threshold qualifiers and required response.", "M06-REQ-004",
         (("Download and review", "action", "Arrival review"),
          ("If temperature drifts", "alternative_trigger", "Temperature and duration conditions"),
          ("quarantine the affected", "failure_response", "Required response")),
         (RelationSlice(1, 2, "triggers_response", "any"),)),
        ("eng-idle-unseen", "SOP-ENG-047", "Idle status and return to service",
         "Preserve the status restrictions, exempt intervals and return prerequisites.", "M06-REQ-002",
         (("Equipment formally placed", "exception", "Scope of exemption"),
          ("however, a full Annual PM", "prerequisite", "Before return to GxP service")),
         ()),
    )
    new = []
    for case, sop, title, objective, req, spans, relations in definitions:
        plan, grounding, crosswalk = _read_control(sop)
        row = crosswalk[req]
        if row["verification"] != "verified":
            raise ValueError(f"Phase 10F does not verify {case}.")
        control_slides[case] = sorted({p["slide"] for p in row["visible_placements"]})
        new.append(build_operational_fact_graph(plan, grounding, case_id=case, title=title, objective=objective,
                                                slices=(SourceSlice(req, spans),), relations=relations))
    return (*seen, *new), control_slides, {g.case_id for g in new}


def _archive_replay():
    run = PILOT / "runs" / REPLAY_ID
    manifest = json.loads((run / "CURRENT_RUN.json").read_bytes())
    evidence = run / "VISUAL_INTENT_VALIDATION.json"
    if manifest["status"] != "published_review" or manifest["artifacts"][evidence.name] != file_sha(evidence):
        raise ValueError("The offline replay evidence differs from its manifest.")
    return {item["case_id"]: item["selected"] for item in json.loads(evidence.read_bytes())}


def _protect():
    hashes = _controls()
    hashes.update({p.relative_to(OUTPUT).as_posix(): file_sha(p) for p in PILOT.rglob("*") if p.is_file()})
    return hashes


def _control_evidence(run, graphs, indices):
    records = {}
    files = {}
    for graph in graphs:
        control = OUTPUT / "phase10f_pilot" / graph.sop_id / "runs" / CONTROL[graph.sop_id]
        manifest = json.loads((control / "CURRENT_RUN.json").read_bytes())
        workbook = control / "ACTUAL_PPT.pptx"
        inventory = control / "INSTRUCTIONAL_QUALITY_REPORT.json"
        if graph.sop_id not in files:
            for path in (workbook, inventory):
                if file_sha(path) != manifest["artifact_sha256"][path.name]:
                    raise ValueError("Actual Phase 10F deck or report differs from the pinned manifest.")
            deck = Presentation(workbook)
            quality = json.loads(inventory.read_bytes())
            files[graph.sop_id] = deck, {row["slide"]: row for row in quality["slides"]}
        deck, quality = files[graph.sop_id]
        records[graph.case_id] = []
        for index in indices[graph.case_id]:
            name = f"slides/{index:03}.png"
            content = (control / name).read_bytes()
            if sha256(content).hexdigest() != manifest["artifact_sha256"][name]:
                raise ValueError("An archived Phase 10F slide PNG differs from the recorded artifact.")
            target = run / "PHASE10F_ACTUAL" / graph.case_id / f"{index:03}.png"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            slide = deck.slides[index - 1]
            page = quality[index]
            records[graph.case_id].append({
                "slide": index, "run_id": CONTROL[graph.sop_id], "image": target.relative_to(run).as_posix(),
                "representation": page["representation"], "body_metrics": page["measurements"],
                "native_connectors": sum(shape.shape_type == MSO_SHAPE_TYPE.LINE for shape in slide.shapes),
                "native_tables": sum(shape.has_table for shape in slide.shapes),
            })
    return records


def _comparison_pngs(run, graphs, controls, decisions):
    folder = run / "COMPARISONS"
    folder.mkdir()
    face = ImageFont.truetype("arial.ttf", 20)
    small = ImageFont.truetype("arial.ttf", 16)
    for index, graph in enumerate(graphs, 1):
        case = graph.case_id
        rows = controls[case]
        verdict = decisions[case]
        board = Image.new("RGB", (1710, 104 + 344 * len(rows)), "#e9eff2")
        draw = ImageDraw.Draw(board)
        draw.text((14, 10), graph.title, font=face, fill="#102942")
        live_label = ("C  LIVE MODEL  |  " + verdict["selected"].replace("_", " ").upper()
                      if verdict["origin"] == "live_provider" else
                      "C  LIVE NOT RUN" if verdict["status"] == "live_not_run" else
                      "C  NO ACCEPTED LIVE DESIGN")
        for x, name in zip((14, 580, 1146), ("A  FIXED TEMPLATE", "B  ACTUAL PHASE 10F", live_label), strict=True):
            draw.text((x, 55), name, font=small, fill="#102942")

        def tile(path, x, y):
            with Image.open(path) as slide:
                preview = slide.convert("RGB")
                preview.thumbnail((550, 312), Image.Resampling.LANCZOS)
                board.paste(preview, (x, y))

        tile(run / "A_FIXED" / "slides" / f"{index:03}.png", 14, 88)
        for j, row in enumerate(rows):
            tile(run / row["image"], 580, 88 + 344*j)
            draw.text((580, 399 + 344*j), f"Original slide {row['slide']}", font=small, fill="#102942")
        if verdict["origin"] == "live_provider":
            tile(run / verdict["render_directory"] / "slides" / "001.png", 1146, 88)
        else:
            draw.text((1146, 98), "The A panel is the verified exact-source fallback.", font=small, fill="#102942")
        board.save(folder / f"{case}.png")


def _run_evaluation(*, authorized: bool, explicit_coverage=False):
    if OUT.resolve() != OUT:
        raise ValueError("The evaluation directory must be isolated from the prior pilot.")
    started = perf_counter()
    baseline = _protect()
    run_id = uuid4().hex
    run = OUT / "runs" / run_id
    run.mkdir(parents=True)
    status = "held"
    live_decks = []
    try:
        graphs, slides, unseen = evaluation_graphs()
        controls = _control_evidence(run, graphs, slides)
        replay = _archive_replay()
        settings = Settings()
        message_builder = explicit_coverage_messages if explicit_coverage else messages_for
        save_json(run, "OPERATIONAL_FACT_GRAPHS.json", [g.model_dump(mode="json") for g in graphs])
        save_json(run, "BLINDED_PROMPTS.json", {g.case_id: message_builder(g) for g in graphs})
        save_json(run, "PHASE10F_CONTROLS.json", controls)
        fixed = [(g, proposal_for(g, "source_prose", "Use the complete exact source clause.")) for g in graphs]
        fixed_proof = _render_bundle(run, "A_FIXED", fixed, settings)
        has_credentials = bool(settings.llm_api_key.strip())
        ready = has_credentials and authorized
        if ready:
            returned, calls = request_visual_intents(graphs, settings, capture_raw=True, message_builder=message_builder)
        else:
            returned, calls = {}, []
        calls_by_case = {call["case_id"]: call for call in calls if "case_id" in call}
        connected = [c for c in calls if c.get("reported_model") and c.get("response_id")]
        state = ("LIVE RESPONSES RECORDED" if connected else
                 "LIVE ATTEMPT FAILED" if any(c["attempted"] for c in calls) else "LIVE NOT RUN")
        reason = (None if ready else "externally authorized transmission was not confirmed" if not authorized
                  else "the configured provider credential was unavailable")
        save_json(run, "PROVIDER_INVOCATION_REPORT.json", {
            "status": state, "reason": reason, "provider": settings.llm_provider, "configured_model": settings.llm_model,
            "prompt_variant": "explicit_coverage" if explicit_coverage else "existing_phase10g0",
            "authorized": authorized, "credentials_present": has_credentials, "calls": calls,
            "attempts": sum(c["attempted"] for c in calls), "model_responses_with_ids": len(connected),
            "reported_input_tokens": sum(c["input_tokens"] or 0 for c in connected) if connected else None,
            "reported_output_tokens": sum(c["output_tokens"] or 0 for c in connected) if connected else None,
            "call_wall_seconds": round(sum(c.get("seconds", 0) for c in calls), 4) if calls else None,
            "token_totals_scope": "last reported completion for each case with a response ID",
            "provider_cost": None if any(c["attempted"] for c in calls) else 0,
        })
        save_json(run, "RAW_STRUCTURED_PROPOSALS_REDACTED.json", [
            {"case_id": g.case_id, "response_id": c.get("response_id"), "status": c.get("status"),
             "raw_structured": c.get("raw_structured_redacted")}
            for g in graphs if (c := calls_by_case.get(g.case_id))])
        fixed_metrics = {row["case_id"]: row for row in fixed_proof["slides"]}
        decisions, crosswalk, metrics = {}, [], {}
        for graph, fallback in fixed:
            case = graph.case_id
            row = {"case_id": case, "unseen": case in unseen, "origin": "fixed_fallback",
                   "selected": "source_prose", "fixed_artifact": "A_FIXED/A_FIXED.pptx", "archived_replay": replay.get(case)}
            proposal = returned.get(case)
            call = calls_by_case.get(case, {})
            if proposal is None:
                row.update(status="provider_failure" if ready else "live_not_run", reason=call.get("error_type") or reason)
            else:
                verified = validate_visual_intent(graph, proposal, trusted=graph)
                row.update(proposed=proposal.visual_type, validation=verified.model_dump(mode="json"),
                           model_reported=call.get("reported_model"), response_id=call.get("response_id"))
                if verified.status != "verified" or not call.get("response_id"):
                    row.update(status="rejected_intent", reason="; ".join(verified.findings) or "unproven_provider_response")
                elif not _hero_scope_is_complete(graph, proposal):
                    row.update(status="rejected_intent", reason="prominent_value_omits_part_of_the_scoped_quantity")
                else:
                    selected = [(graph, proposal)]
                    candidate = "C_LIVE/" + case
                    try:
                        serial = validate_intent_deck(render_intents(selected), selected)
                        if quality_regression(serial, {"passed": True, "slides": [fixed_metrics[case]]}):
                            raise ValueError("native quality hold" + (" " + str(serial["issues"]) if serial["issues"] else ""))
                        (run / "C_LIVE").mkdir(exist_ok=True)
                        # This is the existing headless LibreOffice and saved-file verification path.
                        case_root = run / "C_LIVE" / case
                        case_root.mkdir()
                        result = _render_bundle(case_root, "AI_SELECTED", selected, settings)
                        artifact = f"{candidate}/AI_SELECTED/AI_SELECTED.pptx"
                        live_decks.append(artifact)
                        row.update(status="accepted", origin="live_provider", selected=proposal.visual_type,
                                   deck=artifact, render_directory=f"{candidate}/AI_SELECTED")
                        crosswalk.extend(result["crosswalk"])
                        metrics[case] = result["slides"][0]
                    except (ValueError, OSError, KeyError) as exc:
                        row.update(status="render_or_quality_hold", reason=str(exc))
            decisions[case] = row
        _comparison_pngs(run, graphs, controls, decisions)
        save_json(run, "INTENT_DECISIONS.json", list(decisions.values()))
        save_json(run, "REJECTED_INTENTS.json", [r for r in decisions.values() if r["status"] != "accepted"])
        save_json(run, "SOURCE_FIDELITY_VALIDATION.json", {"fixed": fixed_proof["crosswalk"], "live": crosswalk})
        save_json(run, "DESIGN_COMPARISON.json", {
            "cases": [{"decision": decisions[g.case_id], "A": fixed_metrics[g.case_id], "B": controls[g.case_id],
                       "C": metrics.get(g.case_id), "contact_sheet": f"COMPARISONS/{g.case_id}.png"} for g in graphs],
            "human_design_rating": "not_assessed", "phase10f_superiority": "not_assessed",
        })
        status = ("review_ready" if live_decks else
                  "live_attempt_held" if state != "LIVE NOT RUN" else "live_not_run")
    except (ValueError, OSError, KeyError) as exc:
        save_json(run, "RUN_HOLD.json", {"message": str(exc)})
        raise
    finally:
        unchanged = _protect() == baseline
        if not unchanged:
            status = "held"
        manifest = {"run_id": run_id, "status": status, "review": "REVIEW REQUIRED", "seconds": round(perf_counter()-started, 3),
                    "protected_files": len(baseline), "protected_hashes_unchanged": unchanged,
                    "live_decks": live_decks if status == "review_ready" else [],
                    "artifacts": {p.relative_to(run).as_posix(): file_sha(p) for p in run.rglob("*") if p.is_file()}}
        save_json(run, "CURRENT_RUN.json", manifest)
        with _publication_lock(OUT):
            _replace_file(OUT / "CURRENT_RUN.json", (run / "CURRENT_RUN.json").read_bytes())
        if not unchanged:
            raise ValueError("A protected Phase 9, Phase 10F or offline pilot file changed during the evaluation.")
    return run


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--live-authorized", action="store_true", help="Send the ten bounded fact sets to the configured provider.")
    parser.add_argument("--explicit-coverage-prompt", action="store_true", help="Use the blinded generic coverage follow-up.")
    args = parser.parse_args()
    print(_run_evaluation(authorized=args.live_authorized, explicit_coverage=args.explicit_coverage_prompt))
