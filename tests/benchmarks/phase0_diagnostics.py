"""Inspect observed output. No alternate planning or validation decisions."""

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

from tests.benchmarks.phase0_pdf import save
from tests.benchmarks.phase0_run import MODES, SOURCES
from src.prompt_engine.benchmark import _CHROME_PREFIXES, measure_visible_learner_words


def read(path):
    return json.loads(path.read_text("utf8"))


def prompt_size(prompt, count):
    totals, seen, repeated = Counter(), Counter(), Counter()
    section = "global"
    for line in prompt.splitlines(keepends=True):
        if line.startswith("## 1."):
            section = "governance"
        if line.startswith("## 2."):
            section = "formatting"
        if "Visual Design Direction" in line:
            section = "presentation"
        if line.startswith("## 2A."):
            section = "branding"
        if line.startswith("## 3."):
            section = "slide_content"
        kind = section
        s = line.strip()
        if section == "slide_content":
            if "Citation:**" in s or "citation:**" in s:
                kind = "citations"
            elif s.startswith(("- **Layout:", "- **Visual Guidance:", "- **Presentation Layout:")):
                kind = "layout"
            elif s.startswith(("#", "---", *_CHROME_PREFIXES)) or not s:
                kind = "metadata"
            elif s.startswith("|") and r"\| p." in s:
                citation = s.rsplit(" | ", 1)[-1]
                totals["citations"] += len(citation)
                totals[kind] -= len(citation)
            if len(s) > 15 and seen[s]:
                repeated[kind] += len(line)
            seen[s] += 1
        totals[kind] += len(line)
    assert sum(totals.values()) == len(prompt)
    return dict(characters=len(prompt), per_slide=round(len(prompt)/count, 1),
                estimated_tokens=(len(prompt)+3)//4, provider_tokens=None,
                sections=totals, repeated_lines_chars=repeated, repeated_layout_upper_bound=repeated["layout"])


def inspect(folder):
    blocked = not (folder / "response.json").exists()
    response = read(folder / ("rejected.json" if blocked else "response.json"))
    plan = response["slide_plan"]
    prompt = response["compiled_prompt_markdown"]
    caps = read(folder / "capacities.json")
    blocks = re.split(r"(?m)^### Slide \d+\b", prompt)[1:]
    words = measure_visible_learner_words(prompt)[3]
    assert len(blocks) == plan["total_slides"]
    rows = []
    previous = {}
    for idx, block in enumerate(blocks):
        slide = (plan["module_slides"]+plan["annexure_slides"])[idx-1] if idx else {}
        points = slide.get("teaching_points", [])
        requirements = slide.get("requirements", [])
        refs = requirements or slide.get("annexures", [])
        kind = slide.get("slide_kind", "annexure" if idx else "title")
        limits = None
        reason, basis = kind, "observed"
        if idx and points:
            cap = caps[idx-1]
            assert cap["points"] == [t["teaching_point_id"] for t in points]
            limits = cap["limits"]
            if cap["index"]:
                basis = "inferred"
                reason = ("item cap" if len(previous["teaching_points"]) >= limits[0]
                          else "density or orphan balancing")
            elif kind != previous.get("slide_kind"):
                reason = "topic starts"
            else:
                reason, basis = "section or mixed table boundary", "inferred"
            if cap["lead"]:
                reason += " with lead-in"
        elif idx and requirements:
            reason = "verbatim group"
        lines = [s.strip() for s in block.splitlines()[1:] if s.strip() and s.strip() != "---"
                 and not s.strip().startswith(_CHROME_PREFIXES)]
        content = "\n".join(s.rsplit(" | ", 1)[0] if r"\| p." in s else s for s in lines)
        rows.append(dict(number=idx+1, title=slide.get("slide_title", words[idx][0]), topic=kind,
                         source_ids=[r.get("req_id", r.get("annexure_id")) for r in refs],
                         citations=[r["source"] for r in refs], teaching_points=len(points),
                         visible_words=words[idx][1], body_char_estimate=len(content),
                         item_word_char_cap=limits, table=any(s.startswith("|") for s in lines),
                         visual=bool(slide.get("visual_asset_refs")), reason=reason, basis=basis,
                         low_density_estimate=bool(limits and len(points) <= 2 and words[idx][1] < limits[1]/2)))
        previous = slide
    return rows, dict(prompt_size(prompt, len(rows)), rejected=blocked)


def summarize(root, stage):
    directory = root / stage
    samples, generic = read(directory / "samples.json"), read(directory / "synthetic.json")
    pdf = read(root / "performance" / f"{stage}-pdf.json")
    for name, row in samples.items():
        stem = "SOP_ENG" if name == "engineering" else "SOP_WH"
        row["pdf"] = next(val for key, val in pdf.items() if key.startswith(stem))
        for mode, summary in row["decks"].items():
            topics = read(directory / name / mode / "training.json")["topics"]
            summary["teaching_points"] = sum(len(t["teaching_points"]) for t in topics)
            summary["supporting_topics"] = sum(t["placement"] == "supporting" for t in topics)
    return dict(samples=samples, synthetic=generic, pdf=pdf, neutral=read(directory / "neutral.json"),
                mutations=read(directory / "mutations.json"), imports=read(directory / "imports.json"),
                definitions=read(directory / "definitions.json"))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def normalized(path, root, stage):
    if path.suffix != ".json":
        return digest(path)
    data = read(path)
    if isinstance(data, dict):
        training = data.get("training_content")
        if training:
            training["telemetry"].pop("latency_ms", None)
        for pkg in (data, data.get("intermediate_package", {})):
            if "extraction_provenance" in pkg:
                pkg["extraction_provenance"].pop("extracted_at", None)
    # Only the benchmark's generated asset paths differ between stage folders.
    def paths(obj):
        if isinstance(obj, list):
            return [paths(v) for v in obj]
        if isinstance(obj, dict):
            return {k: (v.replace(str(root / stage), "RUN").replace((root / stage).as_posix(), "RUN")
                        if k in ("file_ref", "file_path") and isinstance(v, str) else paths(v))
                    for k, v in obj.items()}
        return obj
    return paths(data)


def compare(root):
    files = {}
    for stage in ("baseline", "after"):
        for path in (root / stage).rglob("*"):
            if path.is_file() and path.name not in ("definitions.json", "samples.json", "synthetic.json",
                                                      "metrics.json", "deck.pptx"):
                files[path.relative_to(root / stage).as_posix()] = False
    for name in files:
        paths = [root / stage / name for stage in ("baseline", "after")]
        if all(p.is_file() for p in paths):
            files[name] = normalized(paths[0], root, "baseline") == normalized(paths[1], root, "after")
    return dict(artifacts=files, differences=[k for k, v in files.items() if not v],
                normalization=["training_content.telemetry.latency_ms", "extraction_provenance.extracted_at",
                               "file_ref/file_path stage directory"],
                deck_comparison="Every ppt/ member by SHA-256 plus training plan and final validation",
                prompts_compared=sum(p.endswith("prompt.md") for p in files),
                pptx_part_manifests=sum(p.endswith("parts.json") for p in files))


def sample_comparisons(root, before, after):
    comparisons = {}
    for key in SOURCES:
        modes = {}
        for case in (*before["samples"][key]["prompts"], "offline"):
            folders = [root / stage / key / case for stage in ("baseline", "after")]
            a, b = (read(p / "response.json") for p in folders)
            checks = {field: a[field] == b[field] for field in (
                "slide_plan", "compiled_prompt_markdown", "supporting_references_markdown",
                "content_validation_report", "traceability_passed", "branding")}
            checks["eligible_ids"] = read(folders[0] / "eligible.json") == read(folders[1] / "eligible.json")
            if a["training_content"]:
                for field in ("teaching_points", "requirements_understanding", "consolidated_groups",
                              "relocated_references", "summary_stats"):
                    checks[field] = a["training_content"][field] == b["training_content"][field]
            modes[case] = dict(equal=checks, sha256=[digest(p / "prompt.md") for p in folders])
        directory = root / "after" / key
        inventories = [read(directory / case / "response.json")["intermediate_package"]
                       for case in (MODES[1], "offline")]
        comparisons[key] = dict(modes=modes, capacity_equal=before["samples"][key]["capacity"] ==
                                after["samples"][key]["capacity"],
                                same_pdf=all(pkg["document_metadata"]["source_sha256"] ==
                                             after["samples"][key]["pdf"]["sha256"] for pkg in inventories),
                                archived_and_fresh_counts=[{m["module_id"]: len(m["requirements"])
                                                            for m in pkg["modules"]} for pkg in inventories])
    return comparisons


def report(root):
    before, after = (summarize(root, stage) for stage in ("baseline", "after"))
    save(root / "BASELINE_RESULTS.json", before)
    save(root / "POST_IMPLEMENTATION_RESULTS.json", after)
    for key, filename in (("imports", "IMPORT_DEPENDENCY_REPORT"), ("definitions", "DUPLICATE_DEFINITION_AUDIT"),
                          ("mutations", "NEGATIVE_MUTATION_RESULTS"), ("pdf", "PDF_EXTRACTION_PERFORMANCE")):
        save(root / (filename+".json"), dict(before=before[key], after=after[key]))
    save(root / "comparisons" / "sample_fields.json", sample_comparisons(root, before, after))
    slides, sizes, density = {}, {}, {}
    for path in (root / "after").rglob("capacities.json"):
        name = path.parent.relative_to(root / "after").as_posix()
        rows, size = inspect(path.parent)
        slides[name], sizes[name] = rows, size
        density[name] = dict(reasons=Counter(r["reason"] for r in rows),
                             short_candidates=[r["number"] for r in rows if r["low_density_estimate"]])
    save(root / "PAGINATION_DIAGNOSTICS.json", slides)
    save(root / "SLIDE_DENSITY_REPORT.json", dict(density=density,
         capacity={k: after["samples"][k]["capacity"] for k in SOURCES}))
    save(root / "PROMPT_SIZE_ANALYSIS.json", sizes)
    data = after["synthetic"]
    save(root / "GENERIC_DOCUMENT_VALIDATION.json", dict(
        supported={k: v for k, v in data.items() if k.startswith("category")},
        holdout=data["holdout/cradle"], internal_only=after["neutral"]))
    variations = {}
    for k, v in data.items():
        if k.startswith("variation"):
            response = read(root / "after" / k / "response.json")
            mapping = {t["req_id"]: t["sub_priority"] for t in response["training_content"]["requirements_understanding"]}
            variations[k] = dict(metrics=v, priorities=mapping, slide_sources=slides[k])
    control = variations["variation-control"]["priorities"]
    for variation in variations.values():
        variation["changed_priorities_on_common_ids"] = [
            key for key, value in variation["priorities"].items() if key in control and control[key] != value]
    save(root / "DOCUMENT_VARIATION_RESULTS.json", variations)
    save(root / "LARGE_DOCUMENT_BENCHMARK.json",
         {k: dict(json_input=v, separate_pdf=after["pdf"][k], interactive="unavailable")
          for k, v in data.items() if k.startswith("scale")})
    results = compare(root)
    save(root / "BACKWARD_COMPATIBILITY_REPORT.json", results)
    save(root / "BEFORE_AFTER_COMPARISON.json", dict(
        differences=results["differences"], baseline=before["samples"], after=after["samples"]))
    manifest = read(root / "PROTECTED_FILES_MANIFEST.json")
    manifest["changed"] = [k for k, v in manifest["sha256"].items() if not Path(k).exists() or digest(Path(k)) != v]
    save(root / "PROTECTED_FILES_MANIFEST.json", manifest)
    print(results["differences"][:30], manifest["changed"][:20])


if __name__ == "__main__":
    report(Path(sys.argv[1]))
