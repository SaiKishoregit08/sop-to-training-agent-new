"""Isolated Phase 10G0.1 evaluation over pinned approved-source snapshots."""

from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from PIL import Image, ImageDraw, ImageFont

from samples.phase10g0_live_evaluation import _control_evidence, _protect, evaluation_graphs
from samples.phase10g0_poc import OUTPUT, _read_control, file_sha, save_json
from src.api.actual_ppt import _publication_lock, _replace_file
from src.api.visual_training_artifacts import _previews
from src.core.config import Settings
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.semantic_decomposition import (
    certify_inputs, coverage_issues, validate_semantics, verified_decomposition,
)
from src.ppt_builder.semantic_visual_planning import messages_for_decomposition, request_semantic_decompositions, select_visual
from src.ppt_builder.semantic_visual_rendering import Composition, render_semantic_deck, validate_semantic_deck
from src.validation.pptx_render import inspect_rendered_deck


OUT = OUTPUT / "phase10g01_pilot"
LIVE_ROOT = OUTPUT / "phase10g0_live_evaluation"
PRIOR_RUN = "9cb22370c02940088306cf8298c62d7c"


def case_inputs():
    prior, physical, _ = evaluation_graphs()
    loaded = {sop: _read_control(sop) for sop in {g.sop_id for g in prior}}
    definitions = [(g.case_id, g.sop_id, g.title, tuple(dict.fromkeys(b.evidence.requirement_id for b in g.blocks)))
                   for g in prior]
    # Holdouts were selected after the source-boundary grammar was constructed. They use unmodified statements.
    holdouts = (
        ("eng-spares-holdout", "SOP-ENG-047", "Replacement controls and change control", ("M06-REQ-004",)),
        ("wh-cage-holdout", "SOP-WH-082", "Rejected material cage and access", ("M06-REQ-005",)),
        ("wh-staging-holdout", "SOP-WH-082", "Unsealed staging hold", ("M05-REQ-007",)),
    )
    cases = []
    for case_id, sop, title, ids in (*definitions, *holdouts):
        plan, grounding, crosswalk = loaded[sop]
        if any(crosswalk[key]["verification"] != "verified" for key in ids):
            raise ValueError(f"Missing audited Phase 10F coverage for {case_id}.")
        physical[case_id] = sorted({p["slide"] for key in ids for p in crosswalk[key]["visible_placements"]})
        cases.append(certify_inputs(plan, grounding, case_id=case_id, title=title, requirement_ids=ids))
    return tuple(cases), physical, {x[0] for x in holdouts}


def _protect_all():
    files = _protect()
    files.update({p.relative_to(OUTPUT).as_posix(): file_sha(p) for p in LIVE_ROOT.rglob("*") if p.is_file()})
    return files


def _archive_live(run, cases):
    original = LIVE_ROOT / "runs" / PRIOR_RUN
    manifest = json.loads((original / "CURRENT_RUN.json").read_bytes())
    source = original / "DESIGN_COMPARISON.json"
    if file_sha(source) != manifest["artifacts"][source.name]:
        raise ValueError("Phase 10G0 design comparison does not match its live manifest.")
    by_id = {row["decision"]["case_id"]: row["decision"] for row in json.loads(source.read_bytes())["cases"]}
    baseline = {}
    for case in cases:
        row = by_id.get(case.case_id)
        if not row or row["origin"] != "live_provider":
            baseline[case.case_id] = {"status": "held in Phase 10G0" if row else "new Phase 10G0.1 holdout"}
            continue
        name = row["render_directory"] + "/slides/001.png"
        image = (original / name).read_bytes()
        if sha256(image).hexdigest() != manifest["artifacts"][name]:
            raise ValueError("A comparison render differs from the live Phase 10G0 manifest.")
        where = run / "PHASE10G0_ACTUAL" / f"{case.case_id}.png"
        where.parent.mkdir(exist_ok=True)
        where.write_bytes(image)
        baseline[case.case_id] = {"status": "rendered", "visual": row["selected"], "run_id": PRIOR_RUN,
                                  "image": where.relative_to(run).as_posix()}
    return baseline


def _proposal_record(case, proposal):
    if not proposal:
        return None
    values = proposal.model_dump(mode="json")
    # Preserve the content-bound model decisions without retaining unsolicited free text or invalid anchors.
    text = {s.source_id: s.original_statement.casefold() for s in case.statements}
    for unit in values["units"]:
        if unit["anchor"].strip().casefold() not in text.get(unit["source_id"], ""):
            unit["anchor"] = "[unverified quotation redacted]"
    for link in values["relations"]:
        if not any(link["witness"].strip().casefold() in stmt for stmt in text.values()):
            link["witness"] = "[unverified quotation redacted]"
    if values["emphasis"] and values["emphasis"]["quote"].strip().casefold() not in text.get(
            values["emphasis"]["source_id"], ""):
        values["emphasis"]["quote"] = "[unverified quotation redacted]"
    values["design_reason"] = re.sub(r"(?i)(sk-[\w\-]{8,}|bearer\s+[\w\-.]+)", "[redacted]",
                                     " ".join(values["design_reason"].split()))
    return values


def _exact(case):
    graph = verified_decomposition(case, exact=True)
    design, issue = select_visual(case, graph)
    if issue:
        raise ValueError(issue)
    return Composition(case, graph, design)


def _choose(case, proposed, response_proven):
    verification = validate_semantics(case, proposed) if proposed else None
    event = {"case_id": case.case_id, "semantic_status": verification.status if verification else "not_submitted",
             "semantic_issues": verification.issues if verification else (), "proposed_visual": (
                 proposed.visual_type if proposed else None), "source_fallback_reason": None}
    exact = _exact(case)
    local = verified_decomposition(case)
    if response_proven and verification and verification.verified:
        plan, issue = select_visual(case, verification.verified, proposed)
        if plan:
            chosen = Composition(case, verification.verified, plan)
        else:
            event["source_fallback_reason"] = issue
            chosen = exact
    elif coverage_issues(case, local):
        event["source_fallback_reason"] = "local_decomposition_did_not_verify"
        chosen = exact
    else:
        # The rejected model plan is never applied. A separately proven exact-clause layout remains observable.
        event["source_fallback_reason"] = "model_decomposition_held" if proposed else "live_decomposition_unavailable"
        plan, issue = select_visual(case, local)
        chosen = Composition(case, local, plan) if plan and not issue else exact
    try:
        check = validate_semantic_deck(render_semantic_deck((chosen,)), (chosen,))
        if not check["passed"]:
            raise ValueError(str(check["issues"]))
    except ValueError as exc:
        event["source_fallback_reason"] = str(exc)
        chosen = exact
    return chosen, event


def _render(run, name, compositions, settings):
    folder = run / name
    folder.mkdir()
    content = render_semantic_deck(compositions)
    with TemporaryDirectory(prefix="sop10g01_") as temporary:
        stage = Path(temporary)
        disposition, findings, _ = inspect_rendered_deck(content, stage, settings.pptx_render_executable)
        pdf_path = stage / "training.pdf"
        pdf = pdf_path.read_bytes() if pdf_path.is_file() else None
    check = validate_semantic_deck(content, compositions, pdf_bytes=pdf) if pdf else {"issues": [], "passed": False}
    check["render_status"] = disposition
    check["issues"].extend(f"{f.slide or 0}: {f.code}" for f in findings)
    check["passed"] = bool(pdf and check["passed"] and disposition == "passed")
    save_json(folder, "SAVED_AND_RENDERED_VALIDATION.json", check)
    if pdf:
        _, previews = _previews(pdf, len(compositions))
        for rel, data in previews.items():
            target = folder / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    if check["passed"]:
        (folder / "DECOMPOSED_TRAINING.pptx").write_bytes(content)
    return check


def _contacts(run, folder, choices, phase10f, phase10g0):
    target = run / "COMPARISONS"
    target.mkdir()
    heading = ImageFont.truetype("arial.ttf", 23)
    label = ImageFont.truetype("arial.ttf", 16)
    for index, item in enumerate(choices, 1):
        case = item.inputs.case_id
        original = phase10f[case]
        previous = phase10g0[case]
        board = Image.new("RGB", (1690, 93 + 333*len(original)), "#e7edf1")
        paint = ImageDraw.Draw(board)
        paint.text((10, 9), item.inputs.title, font=heading, fill="#102942")
        for x, text in zip((10, 570, 1130),
                           ("A  ACTUAL PHASE 10F", "B  ACTUAL PHASE 10G0",
                            "C  PHASE 10G0.1  |  " + item.design.origin.replace("_", " ").upper()), strict=True):
            paint.text((x, 52), text, font=label, fill="#102942")

        def place(path, x, y):
            with Image.open(path) as picture:
                picture = picture.convert("RGB")
                picture.thumbnail((540, 306), Image.Resampling.LANCZOS)
                board.paste(picture, (x,y))

        for j, row in enumerate(original):
            place(run / row["image"], 10, 83+j*333)
            paint.text((10, 390+j*333), f"Original slide {row['slide']}", font=label, fill="#102942")
        if "image" in previous:
            place(run / previous["image"], 570, 83)
        else:
            paint.text((580, 100), previous["status"], font=label, fill="#102942")
        place(run / folder / "slides" / f"{index:03}.png", 1130, 83)
        board.save(target / f"{case}.png")


def run_pilot(*, authorized=False, partition_followup=False):
    baseline = _protect_all()
    if OUT.resolve() != OUT:
        raise ValueError("The pilot output must be separate from the existing phases.")
    run_id = uuid4().hex
    run = OUT / "runs" / run_id
    run.mkdir(parents=True)
    started = perf_counter()
    status, folder = "held", None
    try:
        cases, physical, holdout_ids = case_inputs()
        a = _control_evidence(run, cases, physical)
        b = _archive_live(run, cases)
        save_json(run, "PHASE10F_AND_PHASE10G0_CONTROLS.json", {"phase10f": a, "phase10g0": b})
        settings = Settings()
        configured = bool(settings.llm_api_key.strip())
        ready = authorized and configured
        found, calls = request_semantic_decompositions(cases, settings,
                                                       partition_only=partition_followup) if ready else ({}, [])
        repeats, repeat_calls = request_semantic_decompositions(
            [case for case in cases if case.case_id in holdout_ids], settings) if ready and not partition_followup else ({}, [])
        reproducibility = []
        for case in cases:
            if case.case_id in holdout_ids:
                first, repeat = found.get(case.case_id), repeats.get(case.case_id)
                repeated = validate_semantics(case, repeat) if repeat else None
                reproducibility.append({"case_id": case.case_id,
                                        "same_units": first.units == repeat.units if first and repeat else None,
                                        "same_relationships": first.relations == repeat.relations if first and repeat else None,
                                        "same_visual_choice": ((first.visual_type, first.emphasis) == (repeat.visual_type, repeat.emphasis)
                                                               if first and repeat else None),
                                        "repeat_semantic_status": repeated.status if repeated else None,
                                        "repeat_issues": repeated.issues if repeated else ()})
        lookup = {c["case_id"]: c for c in calls if "case_id" in c}
        verified_calls = [c for c in (*calls, *repeat_calls) if c.get("response_id") and c.get("reported_model")]
        save_json(run, "PROVIDER_INVOCATION_REPORT.json", {
            "status": ("LIVE RESPONSES RECORDED" if verified_calls else "LIVE ATTEMPT FAILED" if any(
                c["attempted"] for c in (*calls,*repeat_calls)) else "LIVE NOT RUN"),
            "provider": settings.llm_provider, "configured_model": settings.llm_model, "authorized": authorized,
            "experiment": "partition_followup" if partition_followup else "primary_and_holdout_repeats",
            "credentials_configured": configured, "primary": calls, "repeats": repeat_calls,
            "reported_input_tokens": sum(c.get("input_tokens") or 0 for c in verified_calls) if verified_calls else None,
            "reported_output_tokens": sum(c.get("output_tokens") or 0 for c in verified_calls) if verified_calls else None,
            "call_wall_seconds": round(sum(c.get("seconds",0) for c in (*calls,*repeat_calls)), 4),
            "provider_cost": None if ready else 0, "reproducibility": reproducibility,
        })
        save_json(run, "PROMPT_CONTRACT.json", {
            "system": messages_for_decomposition(cases[0], partition_only=partition_followup)[0]["content"],
                                              "payload_sha256": {c.case_id: digest(messages_for_decomposition(c)[1])
                                                                 for c in cases},
                                              "criteria": "Full certified source statements and protected facets. No prior visual or target decomposition."})
        save_json(run, "AI_VISUAL_INTENT_PROPOSALS.json", [
            {"case_id": c.case_id, "primary": _proposal_record(c, found.get(c.case_id)),
             "repeat": _proposal_record(c, repeats.get(c.case_id))}
            for c in cases])
        choices, events = [], []
        for case in cases:
            event = lookup.get(case.case_id, {})
            chosen, decision = _choose(case, found.get(case.case_id), bool(event.get("response_id")))
            choices.append(chosen)
            events.append({**decision, "holdout": case.case_id in holdout_ids, "response_id": event.get("response_id")})
        checked = _render(run, "C_TRIAL", choices, settings)
        folder = "C_TRIAL"
        if not checked["passed"]:
            affected = {int(m.group(1)) for issue in checked["issues"] if (m := re.match(r"^(\d+):", issue))}
            if not affected or 0 in affected:
                affected = set(range(1,len(cases)+1))
            for i in affected:
                if 1 <= i <= len(cases):
                    choices[i-1] = _exact(cases[i-1])
                    events[i-1]["source_fallback_reason"] = "candidate rendered unreadably or failed saved proof"
            checked = _render(run, "C_VERIFIED", choices, settings)
            folder = "C_VERIFIED"
        save_json(run, "SEMANTIC_DECOMPOSITION.json", [{"inputs": c.inputs.model_dump(mode="json"),
                   "verified_decomposition": c.graph.model_dump(mode="json")} for c in choices])
        save_json(run, "SEMANTIC_VALIDATION.json", events)
        save_json(run, "VISUAL_SELECTION_REPORT.json", [
            {**c.design.model_dump(mode="json"), "semantic_origin": c.graph.origin,
             "holdout": c.inputs.case_id in holdout_ids, "fallback_reason": event["source_fallback_reason"]}
            for c,event in zip(choices,events,strict=True)])
        save_json(run, "SOURCE_TO_VISUAL_CROSSWALK.json", checked.get("crosswalk", []))
        if not checked["passed"]:
            raise ValueError(f"Review deck could not be published: {checked['issues']}")
        _contacts(run, folder, choices, a, b)
        mini = run / "MINI_DECKS"
        mini.mkdir()
        for chosen in choices:
            content = render_semantic_deck((chosen,))
            if not validate_semantic_deck(content, (chosen,))["passed"]:
                raise ValueError(f"Standalone {chosen.inputs.case_id} failed native readback.")
            (mini / f"{chosen.inputs.case_id}.pptx").write_bytes(content)
        status = "review_ready"
    except (ValueError, KeyError, OSError) as exc:
        save_json(run, "RUN_HOLD.json", {"message": str(exc)})
        raise
    finally:
        unchanged = _protect_all() == baseline
        if not unchanged:
            status = "held"
        manifest = {"run_id": run_id, "status": status, "review": "REVIEW REQUIRED",
                    "deck": f"{folder}/DECOMPOSED_TRAINING.pptx" if status == "review_ready" else None,
                    "seconds": round(perf_counter()-started, 3), "protected_files": len(baseline),
                    "protected_hashes_unchanged": unchanged,
                    "artifacts": {p.relative_to(run).as_posix(): file_sha(p) for p in run.rglob("*") if p.is_file()}}
        save_json(run, "CURRENT_RUN.json", manifest)
        with _publication_lock(OUT):
            _replace_file(OUT/"CURRENT_RUN.json",(run/"CURRENT_RUN.json").read_bytes())
        if not unchanged:
            raise ValueError("An archived Phase 9, 10F or 10G0 artifact changed during the run.")
    return run


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--live-authorized", action="store_true")
    parser.add_argument("--partition-followup", action="store_true")
    args = parser.parse_args()
    print(run_pilot(authorized=args.live_authorized, partition_followup=args.partition_followup))
