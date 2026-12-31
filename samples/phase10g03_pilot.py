"""Run the isolated Phase 10G0.3 visual design comparison."""

from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from samples.phase10g0_live_evaluation import _control_evidence
from samples.phase10g0_poc import OUTPUT, CONTROL, _read_control, file_sha, save_json
from samples.phase10g01_pilot import _archive_live
from samples.phase10g02_pilot import OUT as PREVIOUS, _archive_c, _protected, inputs_for_pilot
from samples.phase10g03_review import contact, prepare_review
from src.api.actual_ppt import _publication_lock, _replace_file
from src.api.visual_training_artifacts import _previews
from src.core.config import Settings
from src.ppt_builder.semantic_decomposition import certify_inputs
from src.ppt_builder.visual_design_director import (
    VisualRanking, build_director_catalog, messages_for_ranking, ranking_issues, request_rankings,
)
from src.ppt_builder.visual_director_rendering import DirectedSlide, render_directed_deck, validate_directed_deck
from src.validation.pptx_render import inspect_rendered_deck


OUT = OUTPUT / "phase10g03_pilot"
PRIOR_ID = "0632962e51324d42a89064aeaf3f7d56"
PRIOR = PREVIOUS / "runs" / PRIOR_ID
HOLDOUTS = (
    ("eng-batch-free", "SOP-ENG-047", "M03-REQ-002"),
    ("eng-handover", "SOP-ENG-047", "M04-REQ-008"),
    ("eng-history", "SOP-ENG-047", "M07-REQ-006"),
    ("wh-clearance", "SOP-WH-082", "M05-REQ-009"),
    ("wh-empty-return", "SOP-WH-082", "M04-REQ-008"),
)


def inputs():
    existing, slides, _ = inputs_for_pilot()
    seen = {(case.sop_id, s.requirement_id) for case in existing for s in case.statements}
    new = []
    for case_id, sop, req in HOLDOUTS:
        plan, grounding, crosswalk = _read_control(sop)
        entry = crosswalk[req]
        if (sop, req) in seen or entry["verification"] != "verified" or not entry["visible_placements"]:
            raise ValueError("The held-out requirement was evaluated before or lacks a verified baseline.")
        source = next(e for u in plan.units for e in u.evidence if e.requirement_id == req)
        case = certify_inputs(plan, grounding, case_id=case_id, title=source.label, requirement_ids=(req,))
        new.append(case)
        slides[case_id] = sorted({p["slide"] for p in entry["visible_placements"]})
    return (*existing, *new), slides, {c.case_id for c in new}


def protected_snapshot():
    hashes = _protected()
    for folder in (PREVIOUS, OUTPUT / "actual_ppt", OUTPUT / "phase9_acceptance"):
        hashes.update({p.relative_to(OUTPUT).as_posix(): file_sha(p) for p in folder.rglob("*")
                       if p.is_file() and not p.name.startswith("~$")})
    return hashes


def _verified(path, manifest, relative, *, keys="artifacts"):
    if file_sha(path / relative) != manifest[keys][relative]:
        raise ValueError(f"Pinned artifact differs from its manifest: {relative}")
    return path / relative


def audit_previous(catalogs, prior, manifest):
    plans = {x["case_id"]: x for x in json.loads(
        _verified(prior, manifest, "SEMANTIC_AND_VISUAL_VALIDATION.json").read_bytes())}
    report = json.loads(_verified(prior, manifest, "D_TRIAL/SAVED_AND_RENDERED_VALIDATION.json").read_bytes())
    metrics = {x["case_id"]: x for x in report["pages"]}
    original = json.loads(_verified(prior, manifest, "CANDIDATE_SEMANTIC_CONTRACT.json").read_bytes())
    comparisons = json.loads((PREVIOUS / "RETAINED_DESIGN_SELECTION.json").read_bytes())
    selections = {x["case_id"]: x for x in comparisons["choices"]}
    explanations = {
        "eng-count": ("model_selection", "An eligible checkpoint grouping was offered. The model chose prose. The old prompt lacked a specific verification objective and did not compare alternatives."),
        "wh-lift": ("model_selection", "The model used response grouping although an eligible threshold-and-response choice could emphasize the complete per-operator bound."),
        "wh-exception": ("candidate_and_renderer", "The rule/exception split already existed. The wide panel reduced wraps but generic headings and one long exception block hindered scanability. The complete qualification must remain together."),
        "wh-mal": ("renderer", "The sole structured layout numbered items with generic captions regardless of each action's substance. The prior live baseline used useful action headings."),
        "wh-receipt-unseen": ("renderer", "The sole structured layout labeled source-listed steps generically, with narrow equal widths. The independent ordering gate was correct."),
        "eng-trial-new": ("candidate_and_model", "The grammar keeps several compound obligations together. The model sought a directed connector for source-listed order and used the fallback after verification held it."),
    }
    return {"records": [
        {"case_id": case, "offered": [o["family"] for o in c["options"]], "prior_decision": plans[case],
         "prior_measurements": metrics[case], "strongest_prior_review": selections[case],
         "diagnosis": explanations.get(case, ("see_comparison", selections[case]["reason"]))}
        for c in original for case in [c["inputs"]["case_id"]]],
        "space": {"digital_measurement": "Old card bottom space measured from the last panel to the slide edge, including footer. Fixed top placement and equal-height cells can leave visible unused space.",
                  "prior_card_bottom_space_pt": {case: m.get("card_bottom_space_pt") for case, m in metrics.items()}},
        "new_catalog_cases": len(catalogs),
        "headings": "Source labels and exact action lead-ins, within the complete attached clause.",
        "limit_of_attribution": "These are differences in the offered treatments and chosen result. A single response does not establish the model's internal reasoning.",
    }


def controls(folder, cases, indices, holdouts, manifest):
    physical = _control_evidence(folder, cases, indices)
    old_live = _archive_live(folder, cases)
    old_local = _archive_c(folder, cases)
    retained = {r["case_id"]: r for r in json.loads(
        (PREVIOUS / "RETAINED_DESIGN_SELECTION.json").read_bytes())["choices"]}
    prior_deck = _verified(PRIOR, manifest, manifest["deck"])
    previous = {}
    for index, case_id in enumerate(retained, 1):
        png = str(Path(manifest["deck"]).parent / "slides" / f"{index:03}.png").replace("\\", "/")
        target = folder / "PHASE10G02_ACTUAL" / f"{case_id}.png"
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(_verified(PRIOR, manifest, png).read_bytes())
        default_native = _verified(PRIOR, manifest, f"MINI_DECKS/{case_id}.pptx")
        previous[case_id] = {"images": [target.relative_to(folder).as_posix()],
                             "deck": default_native.relative_to(OUTPUT).as_posix(), "slides": [1],
                             "combined_deck": prior_deck.relative_to(OUTPUT).as_posix(),
                             "combined_slide": index, "phase": "10G0.2"}
    result = {}
    for case in cases:
        cid = case.case_id
        current = retained.get(cid)
        arm = current["selected"] if current else "A"
        # The earlier engineering review designated 10G0.1 for these two cases, before 10G0.2 improved them.
        arm = {"wh-damage": "C", "wh-excursion-unseen": "C", "wh-scale-new": "A"}.get(cid, arm)
        if arm == "A":
            path = OUTPUT / f"phase10f_pilot/{case.sop_id}/runs/{CONTROL[case.sop_id]}/ACTUAL_PPT.pptx"
            a = {"images": [r["image"] for r in physical[cid]], "deck": path.relative_to(OUTPUT).as_posix(),
                 "slides": indices[cid], "phase": "10F"}
        else:
            selected = old_live[cid] if arm == "B" else old_local[cid]
            path = (PREVIOUS / current["editable_deck"]).resolve() if current["selected"] == arm else (
                OUTPUT / "phase10g01_pilot" / "runs" / selected["run_id"] / "MINI_DECKS" / f"{cid}.pptx")
            pinned = next(parent for parent in path.parents if (parent / "CURRENT_RUN.json").is_file())
            _verified(pinned, json.loads((pinned / "CURRENT_RUN.json").read_bytes()), path.relative_to(pinned).as_posix())
            a = {"images": [selected["image"]], "deck": path.relative_to(OUTPUT).as_posix(),
                 "slides": [1], "phase": "10G0" if arm == "B" else "10G0.1"}
        result[cid] = {"A": a, "B": previous.get(cid, {"images": [], "phase": "unavailable"}), "holdout": cid in holdouts}
    return result


def _render(data, settings, directory):
    with TemporaryDirectory(prefix="sop10g03_") as stage:
        status, issues, _ = inspect_rendered_deck(data, Path(stage), settings.pptx_render_executable)
        pdf = Path(stage) / "training.pdf"
        if not pdf.is_file():
            raise ValueError("LibreOffice did not render the comparison.")
        rendered = pdf.read_bytes()
    directory.mkdir(parents=True, exist_ok=True)
    return status, [f"{x.slide or 0}:{x.code}" for x in issues], rendered


def _write_previews(directory, pdf, count):
    _, previews = _previews(pdf, count)
    for name, data in previews.items():
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def verify_alternatives(folder, catalogs, settings):
    available, rejected = {}, {}
    for catalog in catalogs:
        for candidate in catalog.candidates:
            item = DirectedSlide(catalog, candidate)
            try:
                pptx = render_directed_deck((item,))
                proof = validate_directed_deck(pptx, (item,))
            except ValueError as error:
                rejected[candidate.candidate_id] = {"stage": "layout", "issues": [str(error)]}
                continue
            if not proof["passed"]:
                rejected[candidate.candidate_id] = {"stage": "native", "issues": proof["errors"]}
                continue
            available[candidate.candidate_id] = item, pptx
    directory = folder / "ALTERNATIVES"
    items = tuple(x[0] for x in available.values())
    combined = render_directed_deck(items)
    _, render_issues, pdf = _render(combined, settings, directory)
    crossing = validate_directed_deck(combined, items, rendered=pdf)
    _write_previews(directory, pdf, len(items))
    accepted = {}
    for page, (key, (item, pptx)) in enumerate(available.items(), 1):
        errors = [e for e in (*render_issues, *crossing["errors"]) if e.startswith((f"{page}:", "0:"))]
        if errors:
            rejected[key] = {"stage": "libreoffice", "issues": errors}
            continue
        path = directory / "EDITABLE" / f"{key}.pptx"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(pptx)
        accepted[key] = {"deck": path.relative_to(folder).as_posix(),
                         "preview": f"ALTERNATIVES/slides/{page:03}.png", "metrics": crossing["pages"][page-1]}
    save_json(folder, "ACCEPTED_CANDIDATES.json", accepted)
    save_json(folder, "REJECTED_CANDIDATES.json", rejected)
    return available, accepted, rejected


def _clean_explanations(proposal, secret):
    result = proposal.model_dump(mode="json")
    for ranking in result["ranking"]:
        for field in ("advantage", "tradeoff"):
            if secret:
                ranking[field] = ranking[field].replace(secret, "[redacted]")
    return result


def evaluate_rankings(folder, catalogs, settings, *, authorized, frozen, claimed=False):
    if frozen:
        recovery = OUT / "LIVE_TRANSPORT_RETRY_RUN.txt"
        marker = recovery if recovery.is_file() else OUT / "LIVE_PASS_RUN.txt"
        expected = OUT / "runs" / marker.read_text(encoding="utf8").strip()
        if frozen.resolve() != expected.resolve():
            raise ValueError("Only the pinned authorized pass can be replayed.")
        manifest = json.loads((frozen / "CURRENT_RUN.json").read_bytes())
        report = json.loads(_verified(frozen, manifest, "PROVIDER_INVOCATION_REPORT.json").read_bytes())
        proposals = {key: VisualRanking.model_validate(value) for key, value in json.loads(
            _verified(frozen, manifest, "AI_RANKINGS.json").read_bytes()).items()}
        messages = json.loads(_verified(frozen, manifest, "RANKING_MESSAGES.json").read_bytes())
        if messages != {c.evidence.inputs.case_id: messages_for_ranking(c) for c in catalogs}:
            raise ValueError("The saved official pass used a different prompt or candidate contract.")
    else:
        configured = bool(settings.llm_api_key.strip())
        if authorized and not configured:
            raise ValueError("The configured provider credential is unavailable.")
        if authorized and not claimed:
            # Claim the single authorized pass before any external call. Offline runs never consume it.
            with (OUT / "LIVE_PASS_RUN.txt").open("x", encoding="utf8") as marker:
                marker.write(folder.name + "\n")
        proposals, calls = request_rankings(catalogs, settings) if authorized else ({}, [])
        recorded = [call for call in calls if call.get("response_id") and call.get("reported_model")]
        tokens_in = sum(x.get("input_tokens") or 0 for x in recorded)
        tokens_out = sum(x.get("output_tokens") or 0 for x in recorded)
        standard_mini = bool(recorded) and settings.llm_provider == "openai" and all(
            c["reported_model"].startswith("gpt-4o-mini") for c in recorded)
        report = {"status": "LIVE RESPONSES RECORDED" if recorded else "LIVE ATTEMPT FAILED" if authorized else "LIVE NOT RUN",
                  "provider": settings.llm_provider, "configured_model": settings.llm_model,
                  "authorized": authorized, "calls": calls, "captured_completions": len(recorded),
                  "reported_input_tokens": tokens_in, "reported_output_tokens": tokens_out,
                  "provider_seconds": round(sum(x.get("seconds", 0) for x in calls), 4),
                  "uncached_standard_cost_estimate_usd": round((tokens_in * .15 + tokens_out * .60) / 1e6, 6)
                  if standard_mini else (0 if not authorized else None),
                  "pricing_basis": "Published standard gpt-4o-mini text rates, USD per million: input 0.15; output 0.60.",
                  "pricing_source": "https://developers.openai.com/api/docs/models/gpt-4o-mini",
                  "cost_scope": "Estimate from captured usage before cache discounts, excludes unreported calls, not an invoice."}
    save_json(folder, "AI_RANKINGS.json", {k: _clean_explanations(v, settings.llm_api_key) for k, v in proposals.items()})
    save_json(folder, "PROVIDER_INVOCATION_REPORT.json", report)
    return proposals, {c["case_id"]: c for c in report["calls"] if c.get("response_id") and c.get("reported_model")}


def retry_refused_transport(folder, catalogs, settings, previous):
    claimed = (OUT / "LIVE_PASS_RUN.txt").read_text(encoding="utf8").strip()
    if previous.resolve() != (OUT / "runs" / claimed).resolve():
        raise ValueError("Only the pinned first pass can be checked for a transport refusal.")
    manifest = json.loads((previous / "CURRENT_RUN.json").read_bytes())
    prior = json.loads(_verified(previous, manifest, "PROVIDER_INVOCATION_REPORT.json").read_bytes())
    prompts = json.loads(_verified(previous, manifest, "RANKING_MESSAGES.json").read_bytes())
    if (prior["status"] != "LIVE ATTEMPT FAILED" or prior["captured_completions"]
            or len(prior["calls"]) != len(catalogs)
            # This pinned attempt logged underlying APIConnectionError for every call. Instructor
            # wraps the exhausted attempt, and no HTTP status, request ID or completion was issued.
            or any(c.get("error_type") not in {"APIConnectionError", "InstructorRetryException"}
                   or c.get("http_status") or c.get("request_id")
                   or c.get("response_id") for c in prior["calls"])
            or prompts != {c.evidence.inputs.case_id: messages_for_ranking(c) for c in catalogs}):
        raise ValueError("The earlier attempt does not establish a refused connection for the same complete pass.")
    with (OUT / "LIVE_TRANSPORT_RETRY_RUN.txt").open("x", encoding="utf8") as marker:
        marker.write(folder.name + "\n")
    proposals, calls = evaluate_rankings(folder, catalogs, settings, authorized=True, frozen=None, claimed=True)
    write = folder / "PROVIDER_INVOCATION_REPORT.json"
    report = json.loads(write.read_bytes())
    report["refused_transport_run"] = previous.name
    save_json(folder, write.name, report)
    return proposals, calls


def select_choices(catalogs, proposals, calls, accepted):
    choices, decisions = [], {}
    for catalog in catalogs:
        case_id = catalog.evidence.inputs.case_id
        proposal, call = proposals.get(case_id), calls.get(case_id)
        issues = ranking_issues(catalog, proposal) if proposal and call else ("no_verified_live_response",)
        ordered = [entry.candidate_id for entry in proposal.ranking] if not issues else []
        eligible = [key for key in ordered if key in accepted]
        candidates = {c.candidate_id: c for c in catalog.candidates}
        winner = candidates[eligible[0]] if eligible else catalog.candidates[0]
        if winner.candidate_id not in accepted:
            raise ValueError(f"The exact-source fallback did not pass for {case_id}.")
        origin = "live_ranked" if eligible and ordered[0] == eligible[0] else (
            "live_ranked_recovery" if eligible else "verified_fallback")
        decisions[case_id] = {"origin": origin, "response_id": call["response_id"] if call else None,
                              "ranking_issues": issues, "top_proposed": ordered[0] if ordered else None,
                              "held_ranked_candidates": [key for key in ordered if key not in accepted],
                              "selected": winner.candidate_id, "treatment": winner.treatment}
        choices.append(DirectedSlide(catalog, winner))
    return tuple(choices), decisions


def run(*, authorized=False, frozen=None, refused=None):
    started = perf_counter()
    before = protected_snapshot()
    root = OUT / "runs" / uuid4().hex
    root.mkdir(parents=True)
    status = "held"
    try:
        cases, slides, holdouts = inputs()
        catalogs = tuple(build_director_catalog(case) for case in cases)
        manifest = json.loads((PRIOR / "CURRENT_RUN.json").read_bytes())
        comparison = controls(root, cases, slides, holdouts, manifest)
        save_json(root, "PHASE10G02_SELECTION_AUDIT.json", audit_previous(catalogs, PRIOR, manifest))
        save_json(root, "ELIGIBLE_CANDIDATES.json", [c.model_dump(mode="json") for c in catalogs])
        save_json(root, "RANKING_MESSAGES.json", {c.evidence.inputs.case_id: messages_for_ranking(c) for c in catalogs})
        settings = Settings()
        _, accepted, rejected = verify_alternatives(root, catalogs, settings)
        proposals, calls = (retry_refused_transport(root, catalogs, settings, refused) if refused else
                            evaluate_rankings(root, catalogs, settings, authorized=authorized, frozen=frozen))
        items, decisions = select_choices(catalogs, proposals, calls, accepted)
        save_json(root, "RANKING_DECISIONS.json", decisions)
        data = render_directed_deck(items)
        final = root / "SELECTED"
        render_status, render_issues, pdf = _render(data, settings, final)
        check = validate_directed_deck(data, items, rendered=pdf)
        save_json(root, "OBJECTIVE_LAYOUT_AND_SOURCE_CHECKS.json", check | {"renderer": render_status, "renderer_issues": render_issues})
        if render_status != "passed" or not check["passed"]:
            raise ValueError("The selected comparison deck failed independent native or rendered validation.")
        (final / "VISUAL_DESIGN_TRAINING.pptx").write_bytes(data)
        _write_previews(final, pdf, len(items))
        save_json(root, "SOURCE_TO_VISUAL_CROSSWALK.json", check["crosswalk"])
        retained = {}
        for index, case in enumerate(cases, 1):
            cid = case.case_id
            item, entry = decisions[cid], comparison[cid]
            selected = accepted[item["selected"]]
            entry["C"] = {"images": [f"SELECTED/slides/{index:03}.png"], "phase": "10G0.3",
                          "deck": (root / selected["deck"]).relative_to(OUTPUT).as_posix(),
                          "slides": [1], "origin": item["origin"]}
            contact(root / "COMPARISONS" / f"{cid}.png", case.title,
                    [(f"{arm}  |  {entry[arm]['phase']}", entry[arm]["images"]) for arm in ("A", "B", "C")], root)
            strongest = entry["B"] if cid in {"wh-damage", "wh-excursion-unseen", "wh-scale-new"} else entry["A"]
            retained[cid] = {"retained": strongest, "candidate": entry["C"],
                             "candidate_can_be_adopted": item["origin"] != "verified_fallback",
                             "reason": "Existing verified design retained pending independent blinded review."}
        save_json(root, "COMPARISON_INDEX.json", comparison)
        save_json(root, "RETAINED_STRONGEST_DESIGNS.json", retained)
        prepare_review(root, comparison, root.name)
        save_json(root, "BENCHMARK_SUMMARY.json", {
            "case_count": len(cases), "holdouts": sorted(holdouts), "catalog_candidates": sum(len(c.candidates) for c in catalogs),
            "verified_candidates": len(accepted), "held_candidates": len(rejected),
            "selected_by_origin": dict(Counter(d["origin"] for d in decisions.values())),
            "selected_by_treatment": dict(Counter(d["treatment"] for d in decisions.values())),
            "final_slide_count": len(items), "final_visible_display_units": len(check["crosswalk"]),
            "requirements": sum(len(c.statements) for c in cases),
            "protected_facets": sum(len(s.protected_facets) for c in cases for s in c.statements),
            "human_review": {"status": "pending", "reviewer_count": 0, "wins": None, "ties": None, "losses": None},
            "readiness": "Phase 10G1 on hold pending independent blinded evidence and SME/QA review.",
        })
        status = "review_ready"
    except (OSError, ValueError, KeyError) as error:
        save_json(root, "RUN_HOLD.json", {"error": str(error)})
        raise
    finally:
        unchanged = before == protected_snapshot()
        report = {"run_id": root.name, "review": "REVIEW REQUIRED", "status": status if unchanged else "held",
                  "protected_files": len(before), "protected_hashes_unchanged": unchanged,
                  "seconds": round(perf_counter() - started, 3),
                  "artifacts": {p.relative_to(root).as_posix(): file_sha(p) for p in root.rglob("*") if p.is_file()}}
        save_json(root, "CURRENT_RUN.json", report)
        if status == "review_ready" and unchanged:
            with _publication_lock(OUT):
                _replace_file(OUT / "CURRENT_RUN.json", (root / "CURRENT_RUN.json").read_bytes())
        if not unchanged:
            raise ValueError("A protected prior phase artifact changed.")
    return root


if __name__ == "__main__":
    parser = ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live-authorized", action="store_true")
    mode.add_argument("--reuse-live-run", type=Path)
    mode.add_argument("--retry-refused-live-run", type=Path)
    args = parser.parse_args()
    print(run(authorized=args.live_authorized, frozen=args.reuse_live_run, refused=args.retry_refused_live_run))
