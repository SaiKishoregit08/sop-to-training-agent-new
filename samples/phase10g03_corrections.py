"""Review the pinned blinded packet and publish editable, locally reranked corrections."""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from pptx import Presentation

from samples.phase10g0_poc import OUTPUT, file_sha, save_json
from samples.phase10g03_pilot import OUT as PILOT, _render, _verified, _write_previews, inputs, protected_snapshot
from samples.phase10g03_review import contact
from src.api.actual_ppt import _publication_lock, _replace_file
from src.core.config import Settings
from src.ppt_builder.visual_design_corrections import (
    correction_for, emphasized_actions, render_corrections, validate_corrections,
)
from src.ppt_builder.visual_design_director import build_director_catalog


OUT = OUTPUT / "phase10g03_corrections"
TOPICS = ("T04", "T07", "T15", "T03", "T08")


def _json(path):
    return json.loads(path.read_bytes())


def _snapshot():
    hashes = protected_snapshot()
    hashes.update({p.relative_to(OUTPUT).as_posix(): file_sha(p) for p in PILOT.rglob("*")
                   if p.is_file() and not p.name.startswith("~$")})
    return hashes


def _load_packet():
    delivery = _json(PILOT / "BLINDED_REVIEW_DELIVERY.json")
    root = PILOT / "runs" / delivery["source_run"]
    manifest = _json(root / "CURRENT_RUN.json")
    packet = PILOT / "BLINDED_REVIEW.zip"
    if file_sha(packet) != delivery["zip_sha256"] or manifest["review"] != "REVIEW REQUIRED":
        raise ValueError("The review packet differs from the pinned pilot.")
    read = lambda path: _json(_verified(root, manifest, path))
    key = read("REVIEW_COORDINATOR_KEY.json")
    index = read("COMPARISON_INDEX.json")
    with ZipFile(packet) as archive:
        for topic in TOPICS:
            row = key[topic]
            for letter, arm in row["arms"].items():
                images = index[row["case_id"]][arm]["images"]
                for page, image in enumerate(images, 1):
                    name = f"{topic}/{letter}/{page:02}.png"
                    actual = sha256(archive.read(name)).hexdigest()
                    if actual != delivery["full_slide_previews"][name] or actual != manifest["artifacts"][image]:
                        raise ValueError("A blinded comparison image differs from the original run.")
    return root, manifest, key, index, read


def _text_shapes(slide):
    return [s for s in slide.shapes if s.has_text_frame and s.text]


def _prominent(sh, witness):
    if witness != sh.text.strip() or not sh.name.endswith(("/heading", "/text/value", "/focus")):
        return False
    sizes = [p.font.size.pt for p in sh.text_frame.paragraphs if p.font.size]
    return bool(sizes and min(sizes) >= 26)


def _rank_features(item, slide, metrics):
    """Score observable visual evidence after source and rendered checks pass."""
    shapes = _text_shapes(slide)
    contents = [sh.text for sh in shapes]
    headings = {sh.text for sh in shapes if sh.name.endswith("/heading")}
    if item.objective == "action_navigation":
        headings.update(emphasized_actions(shapes))
    heading_count = sum(s.heading in headings for s in item.sections)
    connectors = sum(sh.shape_type.name == "LINE" for sh in slide.shapes)
    measurements = {"verified_source_headings": heading_count, "native_connectors": connectors}
    if item.objective == "scoped_limits":
        prominent = sum(any(_prominent(sh, s.heading) for sh in shapes) for s in item.sections)
        measurements["prominent_scoped_limits"] = prominent
        priority = (prominent, heading_count)
    elif item.objective == "qualified_exception":
        clause = next((sh for sh in shapes if "Consolidated pallet transfers containing multiple batches" in sh.text
                       and "verified via barcode scan." in sh.text), None)
        wide = bool(clause is not None and clause.width.inches >= 8.75)
        break_within = bool(clause is not None and any(
            p.text.startswith("provided each batch") for p in clause.text_frame.paragraphs))
        measurements.update(full_width_exception=wide, attached_qualification_break=break_within)
        priority = (int(wide), int(break_within), heading_count)
    elif item.objective == "concurrent_monitoring":
        same = any("continuous no-load trial run" in line and "while monitoring" in line
                   and "interlock stop response." in line for line in contents)
        explicit = any("continuous no-load trial run" in sh.text and any(
            p.text.startswith("while monitoring") for p in sh.text_frame.paragraphs) for sh in shapes)
        measurements.update(trial_and_monitoring_in_same_native_box=same, concurrent_instruction_starts_paragraph=explicit)
        priority = (int(connectors == 0), int(same), int(explicit), heading_count)
    else:
        priority = (int(connectors == 0), heading_count)
    findings = metrics.get("findings", ())
    measurements["continuous_text_findings"] = sum(f["code"] == "long_text_block" for f in findings)
    return measurements, (*priority, -measurements["continuous_text_findings"])


def _prior_connectors(path, pages):
    deck = Presentation(path)
    records = []
    for number in pages:
        slide = deck.slides[number - 1]
        for s in slide.shapes:
            if s.shape_type.name != "LINE":
                continue
            labels = []
            for endpoint in s._element.xpath(".//a:stCxn|.//a:endCxn"):
                owner = next((x for x in slide.shapes if x.shape_id == int(endpoint.get("id"))), None)
                labels.append([x.text for x in _text_shapes(slide) if owner is not None and x.name.startswith(owner.name + "/")])
            records.append({"slide": number, "connector_name": s.name, "endpoint_labels": labels})
    return records


def run():
    before = _snapshot()
    root, manifest, key, index, read = _load_packet()
    directory = OUT / "runs" / uuid4().hex
    directory.mkdir(parents=True)
    cases, _, _ = inputs()
    catalogs = {c.case_id: build_director_catalog(c) for c in cases}
    archived = {c["evidence"]["inputs"]["case_id"]: c for c in read("ELIGIBLE_CANDIDATES.json")}
    decisions, accepted, rankings = (read(name) for name in
                                     ("RANKING_DECISIONS.json", "ACCEPTED_CANDIDATES.json", "AI_RANKINGS.json"))
    selected_metrics = read("OBJECTIVE_LAYOUT_AND_SOURCE_CHECKS.json")["pages"]
    selected = Presentation(_verified(root, manifest, "SELECTED/VISUAL_DESIGN_TRAINING.pptx"))
    items = []
    for topic in TOPICS:
        case = key[topic]["case_id"]
        catalog = catalogs[case]
        if archived[case] != catalog.model_dump(mode="json"):
            raise ValueError("The source or eligible designs differ from the pinned pilot.")
        items.append(correction_for(topic, catalog.evidence))
    data = render_corrections(items)
    status, issues, pdf = _render(data, Settings(), directory)
    check = validate_corrections(data, items, rendered=pdf)
    save_json(directory, "SAVED_AND_RENDERED_VALIDATION.json", check | {"status": status, "renderer_issues": issues})
    if not check["passed"] or status != "passed":
        raise ValueError(f"The corrected slides failed saved/LibreOffice validation: {check['errors'] + issues}")
    (directory / "CORRECTED_REVIEW_SLIDES.pptx").write_bytes(data)
    _write_previews(directory, pdf, len(items))
    corrected = Presentation(directory / "CORRECTED_REVIEW_SLIDES.pptx")
    result, connector_audit = [], {}
    for i, item in enumerate(items, 1):
        topic, case = item.topic, item.evidence.inputs.case_id
        data = index[case]
        baseline = data["A"]
        deck_path = OUTPUT / baseline["deck"]
        pinned = next(p for p in deck_path.parents if (p / "CURRENT_RUN.json").is_file())
        control_manifest = _json(pinned / "CURRENT_RUN.json")
        _verified(pinned, control_manifest, deck_path.relative_to(pinned).as_posix(),
                  keys="artifact_sha256" if baseline["phase"] == "10F" else "artifacts")
        connector_audit[topic] = {
            "verified_baseline": _prior_connectors(deck_path, baseline["slides"]),
            "phase_10g03_native_connectors": sum(s.shape_type.name == "LINE" for s in selected.slides[int(topic[1:])-1].shapes),
            "corrected_native_connectors": check["pages"][i-1]["native_connector_count"],
            "certified_relationships": [edge.model_dump(mode="json") for edge in item.evidence.relationships],
        }
        order = [r["candidate_id"] for r in rankings[case]["ranking"]]
        candidates = []
        for rank, candidate_id in enumerate(order, 1):
            previous = accepted.get(candidate_id)
            if previous is None:
                continue
            deck = Presentation(_verified(root, manifest, previous["deck"]))
            metrics, score = _rank_features(item, deck.slides[0], previous["metrics"])
            candidates.append({"candidate_id": candidate_id, "original_rank": rank,
                               "treatment": previous["metrics"]["treatment"], "measurements": metrics, "priority": score})
        if not candidates:
            raise ValueError("No verified alternatives were available for comparison.")
        prior_best = max(candidates, key=lambda x: x["priority"])
        measures, priority = _rank_features(item, corrected.slides[i-1], check["pages"][i-1])
        review = {"candidate_id": "reviewed-" + topic, "original_rank": None, "treatment": item.objective,
                  "measurements": measures, "priority": priority}
        candidates.append(review)
        ranked = sorted(candidates, key=lambda x: x["priority"], reverse=True)
        # On a tie stable sorting retains the previously verified candidate.
        if ranked[0] is not review:
            raise ValueError(f"{topic} corrected candidate did not improve the specified visual objective.")
        edits = directory / "EDITABLE"
        edits.mkdir(exist_ok=True)
        single = render_corrections((item,))
        if not validate_corrections(single, (item,))["passed"]:
            raise ValueError("Standalone saved-file checks failed.")
        (edits / f"{topic}.pptx").write_bytes(single)
        relative = f"slides/{i:03}.png"
        # Contact sheets are assembled from pinned LibreOffice PNGs and the newly rendered PNG.
        comparison = [(f"Strongest pre-10G0.3 | {baseline['phase']}", baseline["images"]),
                      ("Original Phase 10G0.3 selection", data["C"]["images"])]
        if prior_best["candidate_id"] != decisions[case]["selected"]:
            comparison.append(("Highest-ranked prior alternative by review criteria",
                               [accepted[prior_best["candidate_id"]]["preview"]]))
        for _, images in comparison:
            for image in images:
                target = directory / image
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(_verified(root, manifest, image).read_bytes())
        contact(directory / "COMPARISONS" / f"{topic}.png", f"{topic} | {item.evidence.inputs.title}",
                [*comparison, ("Corrected candidate | REVIEW REQUIRED", [relative])], directory)
        result.append({"topic": topic, "case_id": case, "objective": item.objective, "same_source_as_pilot": True,
                       "previous_verified_incumbent": baseline, "original_selected": decisions[case]["selected"],
                       "original_metrics": selected_metrics[int(topic[1:])-1], "ranking": ranked,
                       "selected": review["candidate_id"], "slide": i, "comparison": f"COMPARISONS/{topic}.png",
                       "editable": f"EDITABLE/{topic}.pptx"})
    save_json(directory, "LOCAL_RANKING_AND_COMPARISON.json", result)
    save_json(directory, "RELATIONSHIP_AUDIT.json", connector_audit)
    save_json(directory, "SOURCE_TO_VISUAL_CROSSWALK.json", check["crosswalk"])
    if _snapshot() != before:
        raise ValueError("A protected earlier artifact changed during the correction run.")
    publication = {"run_id": directory.name, "source_run": root.name, "review": "REVIEW REQUIRED",
                   "protected_files": len(before), "protected_hashes_unchanged": True,
                   "phase_10g1": "on hold pending two independent scorecards",
                   "artifacts": {p.relative_to(directory).as_posix(): file_sha(p)
                                 for p in directory.rglob("*") if p.is_file()}}
    save_json(directory, "MANIFEST.json", publication)
    with _publication_lock(OUT):
        _replace_file(OUT / "CURRENT_RUN.json", (directory / "MANIFEST.json").read_bytes())
    return directory


if __name__ == "__main__":
    ArgumentParser(description=__doc__).parse_args()
    print(run())
