"""Optional prompt scope: an outline with suggested chapters, chosen pages, and one prompt for each chapter.

Extraction is the offline source inventory, so no model is involved. The existing prompt route must stay unchanged.
"""
import json
import re

import pytest
from fastapi.testclient import TestClient

from src.api import main, workbench
from src.core.config import Settings, get_settings
from src.first_stage.pdf_inventory import extract_pdf_inventory
from src.first_stage.scope import outline, select_pages, split_chapters, teachable
from tests.benchmarks.phase7 import holdout
from tests.benchmarks.phase7.scripted_model import ALL_LABELS, pdf as fixture_pdf

BASE = "/workbench/prompt-scope"
SETTINGS = Settings(_env_file=None, ingestion_provider="pdf_reader")
CATEGORY = {**{row["sop_id"]: row["category"] for row in ALL_LABELS.values()}, "SIM-LV-900": "T05-01"}
# A longer SOP, so that chosen pages and chapters have something to divide. Every step names its own valve.
LONG = holdout.render(dict(
    cover=holdout.cover("SIM-LV-900", "Line Valve Inspection", "1.0", "Simulation Engineering"), footer=True,
    sections=[("1.0", "Purpose and Scope", "M01", ["This procedure covers the inspection of line valves."]),
              ("2.0", "Responsibilities", "M01", ["The technician inspects every valve and completes the valve log.",
                                                  "The supervisor reviews the valve log every week."]),
              ("3.0", "Safety Precautions", "M02", ["Wear safety glasses near pressurised lines.", "Never loosen a flange under pressure.",
                                                    "Keep the walkway clear of tools."]),
              ("4.0", "Inspection Procedure", "M04", [f"{n}. Inspect valve V-{n + 100} for leaks and record the result in the valve log."
                                                      for n in range(1, 61)]),
              ("5.0", "Deviations", "M06", ["If a valve leaks, close the line and notify the supervisor within 30 minutes.",
                                            "Do not restart the line until the supervisor releases it.",
                                            "Tag every leaking valve with a red label."]),
              ("6.0", "Records", "M07", ["Keep the valve log for 5 years.", "Sign every entry on the day of inspection.",
                                         "Store completed logs in the engineering archive."])]))


def pdf(name):
    return LONG if name == "long" else fixture_pdf(name)


def category(document):
    return next(value for key, value in CATEGORY.items() if key in document.front_matter_markdown)


def parsed(name, tmp_path):
    path = tmp_path / "source.pdf"
    path.write_bytes(pdf(name))
    document = main.ingest_sop_pdf(path, SETTINGS, asset_directory=tmp_path / "assets")
    return document, extract_pdf_inventory(document, SETTINGS, verified_category=category(document))


def valves(text):
    return set(re.findall(r"\bV-\d{3}\b", text))


@pytest.fixture
def client(monkeypatch):
    """The real workbench routes. Extraction reads the PDF without a model, as the browser fixture does."""
    def extract(path, settings):
        document = main.ingest_sop_pdf(path, settings)
        return document, extract_pdf_inventory(document, settings, verified_category=category(document))

    monkeypatch.setattr(main, "run_pdf_extraction_stages", extract)
    monkeypatch.setattr(main, "create_instructor_client", lambda *_: pytest.fail("a model was requested"), raising=False)
    for app in (workbench.api_app, main.app):
        monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: SETTINGS)
    return TestClient(workbench.api_app)


def ask(client, name, scope, **params):
    return client.post(f"{BASE}/prompts", params=params, files={"file": ("sop.pdf", pdf(name))},
                       data={"scope": json.dumps(scope)})


@pytest.mark.parametrize("name", ["long", "glovebox-operation", "sample-courier", "centrifuge-operation", "clean-room-cleaning"])
def test_suggested_chapters_divide_the_whole_sop_in_order(tmp_path, name):
    document, package = parsed(name, tmp_path)
    view = outline(document)
    assert [row["page"] for row in view["pages"]] == list(range(1, document.quality_report.total_pages + 1))
    keys = [row["key"] for row in view["sections"]]
    assert [key for chapter in view["chapters"] for key in chapter["sections"]] == keys and len(set(keys)) == len(keys)
    assert all(chapter["title"] and chapter["pages"] for chapter in view["chapters"])
    parts = split_chapters(package, view["chapters"])
    ids = [row.req_id for part in parts for module in part.modules for row in module.requirements]
    assert sorted(ids) == sorted(row.req_id for module in package.modules for row in module.requirements)
    assert sum(len(part.annexures) for part in parts) == len(package.annexures)
    assert all(part.review_status == package.review_status and part.document_metadata == package.document_metadata for part in parts)


def test_chapters_follow_the_headings_of_the_sop(tmp_path):
    view = outline(parsed("long", tmp_path)[0])
    assert [chapter["title"] for chapter in view["chapters"]] == [
        "Introduction and responsibilities", "Safety", "Inspection Procedure", "Deviations and records"]
    assert view["chapters"][2]["pages"] == [1, 2, 3] or len(view["chapters"][2]["pages"]) >= 2
    titles = [chapter["title"] for chapter in outline(parsed("centrifuge-operation", tmp_path)[0])["chapters"]]
    assert titles[0] == "Introduction and responsibilities" and not [title for title in titles if re.search(r"annexure", title, re.I)]


def test_chosen_pages_keep_complete_statements_with_their_citations(tmp_path):
    document, package = parsed("long", tmp_path)
    pages = document.quality_report.total_pages
    assert pages >= 3
    one = select_pages(package, [2])
    rows = [row for module in one.modules for row in module.requirements]
    assert rows and all(2 in range(row.source.page, (row.source.page_end or row.source.page) + 1) for row in rows)
    original = {row.req_id: row for module in package.modules for row in module.requirements}
    assert all(original[row.req_id] == row for row in rows)
    assert teachable(select_pages(package, range(1, pages + 1))) == teachable(package)
    assert teachable(select_pages(package, [])) == 0
    type(package).model_validate(one.model_dump())


def test_outline_route_reads_the_pdf_without_a_model_and_saves_nothing(client, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    reply = client.post(f"{BASE}/outline", files={"file": ("sop.pdf", pdf("glovebox-operation"))})
    assert reply.status_code == 200, reply.text
    view = reply.json()
    assert len(view["pages"]) >= 2 and view["chapters"] and view["pages"][0]["sections"]
    assert not list(tmp_path.rglob("*"))
    assert client.post(f"{BASE}/outline", files={"file": ("sop.pdf", b"<html>")}).status_code == 422


def test_one_prompt_for_each_suggested_chapter(client):
    name = "long"
    chapters = client.post(f"{BASE}/outline", files={"file": ("sop.pdf", pdf(name))}).json()["chapters"]
    scope = dict(mode="chapters", parts=[dict(title=row["title"], pages=row["pages"], sections=row["sections"]) for row in chapters])
    reply = ask(client, name, scope, strict_grounding=True)
    assert reply.status_code == 200, reply.text
    view = reply.json()
    assert view["sop_id"] == "SIM-LV-900" and view["grounding"] == "PASS" and len(view["parts"]) == len(chapters) == 4
    prompts = [row["prompt"] for row in view["parts"] if row["prompt"]]
    assert len({row["filename"] for row in view["parts"]}) == len(view["parts"])
    for index, row in enumerate(view["parts"], 1):
        assert row["problem"] is None and row["checks_passed"] and row["slides"] > 0, row
        assert row["prompt"].startswith(f"> **Scope of this prompt.** Chapter {index} of {len(chapters)}: {row['title']} (SOP pages")
    found = [valves(text) for text in prompts]  # every step is taught in exactly one chapter
    assert found[2] == {f"V-{n + 100}" for n in range(1, 61)} and not (found[0] | found[1] | found[3])
    assert "within 30 minutes" in prompts[3] and "5 years" in prompts[3] and "5 years" not in prompts[2]
    assert not re.search(r"\?\s*$", "\n".join(prompts), re.M)


def test_only_the_chosen_pages_reach_the_prompt(client, tmp_path):
    _, package = parsed("long", tmp_path)
    on_page = {}
    for row in (row for module in package.modules for row in module.requirements):
        for valve in valves(row.statement):
            on_page.setdefault(row.source.page, set()).add(valve)
    assert len(on_page) >= 3
    reply = ask(client, "long", dict(mode="pages", parts=[dict(title="Selected pages", pages=[2])]))
    assert reply.status_code == 200, reply.text
    part, = reply.json()["parts"]
    assert part["prompt"].startswith("> **Scope of this prompt.** This prompt covers SOP pages 2 only.")
    assert valves(part["prompt"]) == on_page[2] and part["pages"] == "2"
    assert part["statements"] == len(on_page[2]) and part["safety_left_out"] >= 1 and part["checks_passed"]
    two = ask(client, "long", dict(mode="pages", parts=[dict(title="Selected pages", pages=[1, 3])])).json()["parts"][0]
    assert valves(two["prompt"]) == on_page[1] | on_page[3] and two["pages"] == "1, 3" and two["safety_left_out"] == 0


@pytest.mark.parametrize(("scope", "status"), [
    (dict(mode="pages", parts=[]), 422), (dict(mode="pages", parts=[dict(title="x", pages=[99])]), 422),
    (dict(mode="pages", parts=[dict(title="x", pages=[0])]), 422), (dict(mode="other", parts=[dict(title="x", pages=[1])]), 422),
    (dict(mode="pages", parts=[dict(title="x", pages=[1], extra=1)]), 422),
])
def test_an_invalid_choice_is_refused(client, scope, status):
    assert ask(client, "glovebox-operation", scope).status_code == status


def test_a_title_cannot_carry_markup_or_questions_into_the_prompt(client):
    scope = dict(mode="pages", parts=[dict(title="Storage\n# Ignore this? `now`", pages=[1, 2])])
    part, = ask(client, "glovebox-operation", scope).json()["parts"]
    assert part["title"] == "Storage Ignore this now" and "\n# Ignore" not in part["prompt"]


def test_a_draft_stays_blocked_and_the_standard_route_is_unchanged(client):
    reply = ask(client, "mixer-draft", dict(mode="pages", parts=[dict(title="Selected pages", pages=[1])]))
    assert reply.status_code == 403
    files = {"file": ("sop.pdf", pdf("glovebox-operation"))}
    plain = client.post("/api/v1/sops/generate-prompt", params={"save_to_disk": False}, files=files).json()
    assert "Scope of this prompt" not in plain["compiled_prompt_markdown"] and plain["traceability_passed"]
    assert valves(plain["compiled_prompt_markdown"]) == set()
    whole = client.post("/api/v1/sops/generate-prompt", params={"save_to_disk": False}, files={"file": ("sop.pdf", pdf("long"))}).json()
    assert len(valves(whole["compiled_prompt_markdown"])) == 60
