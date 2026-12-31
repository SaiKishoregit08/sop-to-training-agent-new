"""Prepare blinded reviewer materials and tabulate independent returned scorecards."""

from argparse import ArgumentParser
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from shutil import copyfile
from statistics import mean
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageDraw, ImageFont

from samples.phase10g0_poc import file_sha, save_json


CRITERIA = ("teaching_clarity", "hierarchy", "reading_order", "technical_prominence", "projector_readability")
CORE = CRITERIA[:3]
FIELDS = ("reviewer_id", "topic", "option", *CRITERIA, "notes")
MARGIN = .5


def contact(path, title, panels, root):
    max_rows = max(1, *(len(images) for _, images in panels))
    width = 654
    board = Image.new("RGB", (width * len(panels) + 16, 86 + 374 * max_rows), "#e8eef2")
    draw = ImageDraw.Draw(board)
    big, small = ImageFont.truetype("arial.ttf", 25), ImageFont.truetype("arial.ttf", 18)
    draw.text((15, 13), title, font=big, fill="#102942")
    for j, (label, images) in enumerate(panels):
        left = 15 + width * j
        draw.text((left, 52), label, font=small, fill="#102942")
        if not images:
            draw.text((left, 114), "No design from this phase for this topic", font=small, fill="#435970")
        for i, image in enumerate(images):
            with Image.open(root / image) as pic:
                pic = pic.convert("RGB")
                pic.thumbnail((640, 362), Image.Resampling.LANCZOS)
                board.paste(pic, (left, 83 + 374 * i))
    path.parent.mkdir(parents=True, exist_ok=True)
    board.save(path)


def prepare_review(folder, comparison, run_id):
    reviewer = folder / "BLINDED_REVIEW"
    reviewer.mkdir()
    key, rows = {}, []
    for index, (case, entry) in enumerate(comparison.items(), 1):
        topic = f"T{index:02}"
        choices = [arm for arm in ("A", "B", "C") if entry[arm]["images"]]
        Random(sha256(f"{run_id}:{case}".encode()).digest()).shuffle(choices)
        mapping = dict(zip(("X", "Y", "Z"), choices))
        key[topic] = {"case_id": case, "arms": mapping}
        contact(reviewer / f"{topic}.png", topic, [(letter, entry[arm]["images"]) for letter, arm in mapping.items()],
                folder)
        for letter, arm in mapping.items():
            target = reviewer / topic / letter
            target.mkdir(parents=True)
            for page, image in enumerate(entry[arm]["images"], 1):
                copyfile(folder / image, target / f"{page:02}.png")
        rows.extend({"topic": topic, "option": letter} for letter in mapping)
    with (reviewer / "SCORECARD.csv").open("w", newline="", encoding="utf8") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    (reviewer / "INSTRUCTIONS.md").write_text(
        "# Independent instructional design review\n\n"
        "Work independently and use only this folder. For each topic, compare how the same instruction is taught. "
        "A design may contain additional course context. Score the instruction shared across the options. "
        "Open the individual PNGs in the matching topic and option folders for full-size viewing.\n\n"
        "Give each option a score from 1 (hard to use) to 5 (very clear and quick to use) for each applicable criterion. "
        "Use the same reviewer ID on every row in your copy of SCORECARD.csv.\n\n"
        "- Teaching clarity measures how easily the audience can find the complete action, decision, or control.\n"
        "- Hierarchy measures whether the essential instruction and its constraints stand out.\n"
        "- Reading order measures whether layout indicates the right path without suggesting extra steps or dependencies.\n"
        "- Technical prominence measures whether the full value and applicability are immediately identifiable. "
        "Leave blank for topics without a technical value.\n"
        "- Projector readability measures legibility from a typical viewing position on a physical projector. "
        "Leave blank if you reviewed only on a monitor.\n\n"
        "Record any uncertainty or missing instruction in Notes. Save your own completed CSV and return it separately. "
        "Source verification and SME/QA approval are handled through their separate gates.\n",
        encoding="utf8",
    )
    save_json(folder, "REVIEW_COORDINATOR_KEY.json", key)
    with ZipFile(folder / "BLINDED_REVIEW.zip", "w", compression=ZIP_DEFLATED) as package:
        for entry in sorted(reviewer.rglob("*.png")):
            package.write(entry, entry.relative_to(reviewer).as_posix())
        for name in ("INSTRUCTIONS.md", "SCORECARD.csv"):
            package.write(reviewer / name, name)


def _read_ballot(path, expected):
    with path.open(newline="", encoding="utf-8-sig") as file:
        lines = list(csv.DictReader(file))
    reviewers = {row["reviewer_id"].strip() for row in lines}
    if len(reviewers) != 1 or not all(reviewers):
        raise ValueError("Each ballot requires one reviewer ID.")
    ratings = {}
    for row in lines:
        key = row["topic"], row["option"]
        if key not in expected or key in ratings:
            raise ValueError("Invalid or duplicate blinded topic option.")
        scores = {criterion: int(row[criterion]) for criterion in CRITERIA if row[criterion].strip()}
        if set(CORE) - scores.keys() or any(not 1 <= n <= 5 for n in scores.values()):
            raise ValueError("Each core rating must be an integer from 1 to 5.")
        ratings[key] = scores
    if ratings.keys() != expected:
        raise ValueError("The ballot must cover each shown option.")
    return next(iter(reviewers)), ratings


def evaluate_review(folder, ballots):
    key = json.loads((folder / "REVIEW_COORDINATOR_KEY.json").read_bytes())
    expected = {(topic, letter) for topic, record in key.items() for letter in record["arms"]}
    voters = [_read_ballot(path, expected) for path in ballots]
    if len(voters) < 2 or len({person for person, _ in voters}) != len(voters):
        raise ValueError("Supply at least two completed ballots with distinct reviewer IDs.")
    outcomes = {}
    for topic, record in key.items():
        differences = []
        for _, ballot in voters:
            scores = {arm: ballot[topic, letter] for letter, arm in record["arms"].items()}
            comparable = set.intersection(*(set(x) for x in scores.values())) - {"projector_readability"}
            points = {arm: mean(s[name] for name in sorted(comparable)) for arm, s in scores.items()}
            differences.append({"C_vs_A": points["C"] - points["A"],
                                "C_vs_best_prior": points["C"] - max(p for arm, p in points.items() if arm != "C")})

        def outcome(field):
            gaps = [r[field] for r in differences]
            return "win" if all(x >= MARGIN for x in gaps) else "loss" if all(x <= -MARGIN for x in gaps) else "tie_or_disagreement"

        outcomes[record["case_id"]] = {"against_A": outcome("C_vs_A"),
                                        "against_best_prior": outcome("C_vs_best_prior"), "score_margins": differences}
    projection_count = sum("projector_readability" in scores for _, ballot in voters for scores in ballot.values())
    return {"reviewer_count": len(voters), "required_unanimous_margin": MARGIN,
            "projector_scores_returned": projection_count,
            "against_A": dict(Counter(r["against_A"] for r in outcomes.values())),
            "against_best_prior": dict(Counter(r["against_best_prior"] for r in outcomes.values())),
            "topics": outcomes}


def review_outcomes(folder, output, ballots):
    if output.resolve().is_relative_to(folder.resolve()):
        raise ValueError("Store completed review evidence outside the immutable pilot run.")
    manifest = json.loads((folder / "CURRENT_RUN.json").read_bytes())
    for name in ("REVIEW_COORDINATOR_KEY.json", "RETAINED_STRONGEST_DESIGNS.json"):
        if file_sha(folder / name) != manifest["artifacts"][name]:
            raise ValueError(f"The reviewed benchmark file has changed: {name}")
    report = evaluate_review(folder, ballots)
    retained = json.loads((folder / "RETAINED_STRONGEST_DESIGNS.json").read_bytes())
    for case, outcome in report["topics"].items():
        row = retained[case]
        if outcome["against_best_prior"] == "win" and row["candidate_can_be_adopted"]:
            row.update(retained=row["candidate"], reason="Independent blinded reviews met the improvement margin.")
        else:
            row["reason"] = "The verified incumbent is retained after independent review."
    output.mkdir(parents=True, exist_ok=True)
    save_json(output, "HUMAN_REVIEW_OUTCOMES.json", report)
    save_json(output, "RETAINED_STRONGEST_DESIGNS.json", retained)


if __name__ == "__main__":
    cli = ArgumentParser()
    cli.add_argument("verified_run", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("ballots", nargs="+", type=Path)
    args = cli.parse_args()
    review_outcomes(args.verified_run, args.output, args.ballots)
