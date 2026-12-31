"""Isolated evidence-bound evaluation and four-way rendered comparison."""

from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from PIL import Image, ImageDraw, ImageFont

from samples.phase10g0_live_evaluation import _control_evidence
from samples.phase10g0_poc import OUTPUT, _read_control, file_sha, save_json
from samples.phase10g01_pilot import _archive_live, _protect_all, case_inputs
from src.api.actual_ppt import _publication_lock, _replace_file
from src.api.visual_training_artifacts import _previews
from src.core.config import Settings
from src.ppt_builder.evidence_candidates import build_catalog, messages_for_catalog, request_selections, selection_for, validate_selection
from src.ppt_builder.evidence_visual_rendering import EvidenceComposition, render_evidence_deck, validate_evidence_deck
from src.ppt_builder.operational_fact_graph import digest
from src.ppt_builder.semantic_decomposition import certify_inputs
from src.validation.pptx_render import inspect_rendered_deck


OUT = OUTPUT / "phase10g02_pilot"
OLD = OUTPUT / "phase10g01_pilot"
G01_FIRST = "f10bc6898bfb4ac6aa2b920668a6c2ae"
G01_FOLLOWUP = "36aae9d0859f46cc96444d93f2b83d5f"


def inputs_for_pilot():
    cases, slides, _ = case_inputs()
    # New to the 10G0/10G0.1 model evaluation. Selected by requirement before inspecting its full text.
    cases = list(cases)
    ids = (
        ("eng-permit-new", "SOP-ENG-047", "M02-REQ-003"),
        ("eng-trial-new", "SOP-ENG-047", "M04-REQ-006"),
        ("wh-precheck-new", "SOP-WH-082", "M03-REQ-001"),
        ("wh-scale-new", "SOP-WH-082", "M05-REQ-008"),
        ("wh-record-new", "SOP-WH-082", "M07-REQ-005"),
    )
    for case, sop, req in ids:
        plan, grounding, crosswalk = _read_control(sop)
        source = next(e for unit in plan.units for e in unit.evidence if e.requirement_id == req)
        row = crosswalk[req]
        if row["verification"] != "verified":
            raise ValueError(f"Unverified holdout {case}.")
        catalog_input = certify_inputs(plan, grounding, case_id=case,
                                       title=source.label if not source.label.startswith(("5.", "7.")) else "Source control",
                                       requirement_ids=(req,))
        cases.append(catalog_input)
        slides[case] = sorted({p["slide"] for p in row["visible_placements"]})
    return tuple(cases), slides, {key for key, _, _ in ids}


def _protected():
    files = _protect_all()
    # Office's ephemeral owner lock is not part of the prior review manifest.
    files.update({p.relative_to(OUTPUT).as_posix(): file_sha(p) for p in OLD.rglob("*")
                  if not p.name.startswith("~$") and p.is_file()})
    return files


def audit_earlier_rejections(catalogs):
    """Make a per-completion diagnostic that separates proof gaps from contract friction."""
    by_case = {c.inputs.case_id: c for c in catalogs}
    out = []
    for run_id in (G01_FIRST, G01_FOLLOWUP):
        run = OLD/"runs"/run_id
        manifest = json.loads((run/"CURRENT_RUN.json").read_bytes())
        names = ("PROVIDER_INVOCATION_REPORT.json", "SEMANTIC_VALIDATION.json", "AI_VISUAL_INTENT_PROPOSALS.json")
        for name in names:
            if file_sha(run/name) != manifest["artifacts"][name]:
                raise ValueError("The historical failure evidence changed.")
        provider, validation, proposals = [json.loads((run/name).read_bytes()) for name in names]
        by_validation = {v["case_id"]:v for v in validation}
        by_proposal = {p["case_id"]:p for p in proposals}
        repeats = {r["case_id"]:r for r in provider["reproducibility"]}
        for slot, phase in (("primary","primary"),("repeats","repeat")):
            for call in provider[slot]:
                case = call["case_id"]
                proposal = by_proposal[case][phase]
                findings = tuple((by_validation[case]["semantic_issues"] if phase=="primary" else
                                  repeats[case]["repeat_issues"]))
                categories = set()
                if call["status"] != "received":
                    categories.add("structured_schema_error")
                if any(x.startswith(("unsupported_relationship","missing_relationship","unknown_relationship"))
                       for x in findings):
                    categories.add("unsupported_relationship_assertion")
                if "lost_atomic_action_or_clause" in findings:
                    categories.add("mandatory_display_unit_missing")
                if any(x.startswith(("unverified_or_ambiguous_anchor","unsupported_semantic_role"))
                       for x in findings):
                    categories.add("incorrect_or_unproved_action_boundary_or_role")
                spans = []
                if proposal:
                    source_by_id = {s.source_id:s.original_statement.casefold() for s in by_case[case].inputs.statements}
                    for proposed in proposal["units"]:
                        text = proposed["anchor"].strip().casefold()
                        source_id = proposed["source_id"]
                        pos = source_by_id.get(source_id,"").find(text)
                        if pos >= 0:
                            spans.append((source_id,pos,pos+len(text)))
                            if proposed["kind"] in {"limit","role","scope","prerequisite","condition"} and any(
                                    u.atom.source_id==source_id and u.atom.start<pos<u.atom.end
                                    for u in by_case[case].display_units):
                                categories.add("embedded_attribute_as_display_unit")
                    if any(a==b and i<y and x<j for n,(a,i,j) in enumerate(spans) for b,x,y in spans[n+1:]):
                        categories.add("overlapping_literal_anchor_spans")
                if "duplicate_or_contradictory_unit" in findings:
                    categories.add("duplicate_or_unresolved_display_ownership")
                candidate_friction = bool(categories & {"embedded_attribute_as_display_unit","overlapping_literal_anchor_spans",
                                                       "incorrect_or_unproved_action_boundary_or_role"})
                source_risk = bool(categories & {"unsupported_relationship_assertion","mandatory_display_unit_missing"})
                out.append({"case_id":case,"run_id":run_id,"attempt":phase,"completion_id":call.get("response_id"),
                            "categories":sorted(categories),"prior_findings":findings,
                            "disposition":("structured_transport_failure_meaning_unassessable" if not proposal else
                                           "source_assertion_risk_and_candidate_interface" if source_risk and candidate_friction else
                                           "source_assertion_or_coverage_risk" if source_risk else
                                           "candidate_interface_or_boundary_ambiguity"),
                            "potentially_usable_source_quotations_detected":candidate_friction})
    return out


def _archive_c(run, cases):
    prior = OLD/"runs"/G01_FOLLOWUP
    manifest = json.loads((prior/"CURRENT_RUN.json").read_bytes())
    plan_name = "VISUAL_SELECTION_REPORT.json"
    if file_sha(prior/plan_name) != manifest["artifacts"][plan_name]:
        raise ValueError("Phase 10G0.1 layout records changed.")
    plan = json.loads((prior/plan_name).read_bytes())
    folder = Path(manifest["deck"]).parent.as_posix()
    result = {}
    for index,row in enumerate(plan,1):
        rel = f"{folder}/slides/{index:03}.png"
        data = (prior/rel).read_bytes()
        if sha256(data).hexdigest() != manifest["artifacts"][rel]:
            raise ValueError("Phase 10G0.1 comparison preview failed its pinned digest.")
        target = run/"PHASE10G01_ACTUAL"/(row["case_id"]+".png")
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(data)
        result[row["case_id"]] = {"image":target.relative_to(run).as_posix(),"family":row["visual_type"],
                                 "origin":row["origin"],"run_id":G01_FOLLOWUP}
    return {case.case_id:result.get(case.case_id,{"status":"New holdout. No prior Phase 10G0.1 candidate."})
            for case in cases}


def _display_proposal(catalog, proposal):
    """Persist recognized ID fields without logging arbitrary untrusted strings."""
    if not proposal:
        return None
    allowed = {
        "case_id": {catalog.inputs.case_id}, "layout_id": {o.layout_id for o in catalog.options},
        "display_ids": {u.display_id for u in catalog.display_units},
        "group_ids": {g.group_id for o in catalog.options for g in o.groups},
        "emphasis_ids": {a.attribute_id for a in catalog.attributes}, "relationship_ids": {e.edge_id for e in catalog.relationships},
    }
    fields = proposal.model_dump(mode="json")
    for field, ids in allowed.items():
        value = fields[field]
        fields[field] = [v if v in ids else "[unknown identifier]" for v in value] if isinstance(value,list) else (
            value if value in ids else "[unknown identifier]")
    return fields


def _render(run, name, choices, settings):
    folder = run/name
    folder.mkdir()
    content = render_evidence_deck(choices)
    with TemporaryDirectory(prefix="sop10g02_") as temporary:
        stage = Path(temporary)
        status, findings, _ = inspect_rendered_deck(content,stage,settings.pptx_render_executable)
        pdf = (stage/"training.pdf").read_bytes() if (stage/"training.pdf").is_file() else None
    check = (validate_evidence_deck(content,choices,rendered=pdf) if pdf else
             {"passed":False,"errors":[],"crosswalk":[],"pages":[]})
    check["render_status"] = status
    check["errors"].extend(f"{f.slide or 0}:{f.code}" for f in findings)
    check["passed"] = bool(pdf and check["passed"] and status=="passed")
    save_json(folder,"SAVED_AND_RENDERED_VALIDATION.json",check)
    if pdf:
        _, previews = _previews(pdf,len(choices))
        for k,v in previews.items():
            target = folder/k
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(v)
    if check["passed"]:
        (folder/"EVIDENCE_BOUND_TRAINING.pptx").write_bytes(content)
    return check


def _contacts(run, cases, decisions, arms, folder, *, destination=None):
    target = destination if destination is not None else run/"COMPARISONS"
    target.mkdir()
    title = ImageFont.truetype("arial.ttf",22)
    font = ImageFont.truetype("arial.ttf",16)
    for index,case in enumerate(cases,1):
        key = case.case_id
        a,b,c = (arm[key] for arm in arms)
        board = Image.new("RGB",(2208,104+326*len(a)),"#e8eef2")
        draw = ImageDraw.Draw(board)
        draw.text((14,11),case.title,font=title,fill="#102942")
        for x,label in zip((14,563,1112,1661),("A  ACTUAL PHASE 10F","B  ACTUAL PHASE 10G0",
                            "C  VERIFIED PHASE 10G0.1","D  PHASE 10G0.2  |  "+decisions[key]["origin"].replace("_"," ").upper()),
                           strict=True):
            draw.text((x,57),label,font=font,fill="#102942")

        def tile(path,x,y):
            with Image.open(path) as picture:
                picture = picture.convert("RGB")
                picture.thumbnail((535,304),Image.Resampling.LANCZOS)
                board.paste(picture,(x,y))
        for j,row in enumerate(a):
            tile(run/row["image"],14,89+j*326)
            draw.text((14,395+j*326),f"Original slide {row['slide']}",font=font,fill="#102942")
        for arm,x in ((b,563),(c,1112)):
            if "image" in arm:
                tile(run/arm["image"],x,89)
            else:
                draw.text((x,102),arm["status"],font=font,fill="#102942")
        tile(run/folder/"slides"/f"{index:03}.png",1661,89)
        board.save(target/(key+".png"))


def run(*, authorized=False):
    original = _protected()
    if OUT.resolve()!=OUT:
        raise ValueError("Use the isolated evaluation directory.")
    run_id = uuid4().hex
    folder = OUT/"runs"/run_id
    folder.mkdir(parents=True)
    started = perf_counter()
    status, name = "held", None
    try:
        cases, indices, holdouts = inputs_for_pilot()
        catalogs = tuple(build_catalog(c) for c in cases)
        a,b,c = (_control_evidence(folder,cases,indices),_archive_live(folder,cases),_archive_c(folder,cases))
        for key in holdouts:
            b[key] = {"status": "New Phase 10G0.2 holdout. No prior live comparison."}
        save_json(folder,"CONTROL_IMAGES.json",{"A":a,"B":b,"C":c})
        audit = audit_earlier_rejections(catalogs)
        save_json(folder,"PHASE10G01_FAILURE_AUDIT.json",{"responses":audit,
                  "categories":dict(Counter(category for row in audit for category in row["categories"]))})
        save_json(folder,"CANDIDATE_SEMANTIC_CONTRACT.json",[catalog.model_dump(mode="json") for catalog in catalogs])
        save_json(folder,"PROMPT_MESSAGES.json",{k.inputs.case_id:messages_for_catalog(k) for k in catalogs})
        settings = Settings()
        configured = bool(settings.llm_api_key.strip())
        ready = authorized and configured
        received,calls = request_selections(catalogs,settings) if ready else ({},[])
        by_call = {event["case_id"]:event for event in calls if "case_id" in event}
        completions = [record for record in calls if record.get("response_id") and record.get("reported_model")]
        save_json(folder,"PROVIDER_INVOCATION_REPORT.json",{
            "status":"LIVE RESPONSES RECORDED" if completions else "LIVE ATTEMPT FAILED" if ready else "LIVE NOT RUN",
            "provider": settings.llm_provider,"configured_model": settings.llm_model,
            "authorized": authorized,"credentials_present":configured,"case_count":len(cases),"calls":calls,
            "reported_input_tokens":sum(r.get("input_tokens") or 0 for r in completions) if completions else None,
            "reported_output_tokens":sum(r.get("output_tokens") or 0 for r in completions) if completions else None,
            "provider_wall_seconds":round(sum(r.get("seconds",0) for r in calls),4),"provider_cost":None if ready else 0,
            "usage_scope":"Provider usage on captured completion records",
        })
        choices, decisions, events = [], {}, []
        for catalog in catalogs:
            cid = catalog.inputs.case_id
            fallback = selection_for(catalog,catalog.options[0])
            proposed = received.get(cid)
            event = by_call.get(cid,{})
            semantic_issues = validate_selection(catalog,proposed) if proposed else ("structured_proposal_unavailable",)
            proven = bool(event.get("response_id") and event.get("reported_model"))
            origin = "live_provider" if proposed and not semantic_issues and proven else "verified_fallback"
            selected = proposed if origin=="live_provider" else fallback
            item = EvidenceComposition(catalog,selected)
            reason = None
            if origin=="live_provider":
                try:
                    check = validate_evidence_deck(render_evidence_deck((item,)),(item,))
                    if not check["passed"]:
                        raise ValueError(str(check["errors"]))
                except ValueError as exc:
                    origin,reason = "verified_fallback",str(exc)
                    item = EvidenceComposition(catalog,fallback)
            options = {o.layout_id:o.family for o in catalog.options}
            decisions[cid] = {"case_id":cid,"origin":origin,"holdout":cid in holdouts,
                              "catalog_sha256":digest(catalog),"semantic_accepted":bool(proposed and not semantic_issues and proven),
                              "semantic_issues":semantic_issues,"render_or_layout_hold":reason,"response_id":event.get("response_id"),
                              "proposed_layout":options.get(proposed.layout_id) if proposed else None,
                              "rendered_family":options[item.selection.layout_id]}
            events.append({"case_id":cid,"proposal":_display_proposal(catalog,proposed),
                           "semantic_issues":semantic_issues,"response_id":event.get("response_id")})
            choices.append(item)
        name = "D_TRIAL"
        check = _render(folder,name,choices,settings)
        if not check["passed"]:
            affected = {int(m.group(1)) for issue in check["errors"] if (m:=re.match(r"^(\d+):",issue))}
            affected = affected if affected and 0 not in affected else set(range(1,len(cases)+1))
            for index in affected:
                if 1<=index<=len(choices):
                    cat = choices[index-1].catalog
                    choices[index-1] = EvidenceComposition(cat,selection_for(cat,cat.options[0]))
                    decisions[cat.inputs.case_id].update(origin="verified_fallback",rendered_family="exact_source",
                                                         render_or_layout_hold="render, visibility or saved-object verification held")
            name = "D_VERIFIED"
            check = _render(folder,name,choices,settings)
        save_json(folder,"AI_PROPOSALS_AND_DECISIONS.json",events)
        save_json(folder,"SEMANTIC_AND_VISUAL_VALIDATION.json",list(decisions.values()))
        save_json(folder,"ACCEPTED_AI_PROPOSALS.json",[d for d in decisions.values() if d["origin"]=="live_provider"])
        save_json(folder,"REJECTED_AI_PROPOSALS.json",[d for d in decisions.values() if d["origin"]!="live_provider"])
        save_json(folder,"SOURCE_TO_VISUAL_CROSSWALK.json",check.get("crosswalk",[]))
        if not check["passed"]:
            raise ValueError("The exact-source recovery did not pass: "+str(check["errors"]))
        _contacts(folder,cases,decisions,(a,b,c),name)
        minis = folder/"MINI_DECKS"
        minis.mkdir()
        for item in choices:
            content = render_evidence_deck((item,))
            if not validate_evidence_deck(content,(item,))["passed"]:
                raise ValueError("Standalone saved-object verification failed.")
            (minis/(item.catalog.inputs.case_id+".pptx")).write_bytes(content)
        status = "review_ready"
    except (ValueError,KeyError,OSError) as exc:
        save_json(folder,"RUN_HOLD.json",{"error":str(exc)})
        raise
    finally:
        unchanged = _protected()==original
        if not unchanged:
            status = "held"
        manifest = {"run_id":run_id,"review":"REVIEW REQUIRED","status":status,
                    "seconds":round(perf_counter()-started,3),"protected_files":len(original),
                    "protected_hashes_unchanged":unchanged,
                    "deck":f"{name}/EVIDENCE_BOUND_TRAINING.pptx" if status=="review_ready" else None,
                    "artifacts":{p.relative_to(folder).as_posix():file_sha(p) for p in folder.rglob("*") if p.is_file()}}
        save_json(folder,"CURRENT_RUN.json",manifest)
        with _publication_lock(OUT):
            _replace_file(OUT/"CURRENT_RUN.json",(folder/"CURRENT_RUN.json").read_bytes())
        if not unchanged:
            raise ValueError("Protected Phase 9, 10F, 10G0 or 10G0.1 files changed.")
    return folder


if __name__=="__main__":
    parser=ArgumentParser()
    parser.add_argument("--live-authorized",action="store_true")
    print(run(authorized=parser.parse_args().live_authorized))
