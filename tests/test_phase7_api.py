"""Workbench API for the hybrid: modes, workspace isolation, safe files, progress, cancel, resume and downloads."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from threading import Event
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import hybrid, main, workbench
from src.api.branding_settings import get_branding_store
from src.branding.repository import BrandingStore
from src.core.config import Settings, get_settings
from src.shadow.master import candidate
from src.shadow.master_adapters import Adapters
from src.shadow.provider_ledger import MODEL
from tests.benchmarks.phase7.scripted_model import ScriptedModel, pdf
from tests.test_phase4_master import deck
from tests.test_phase7_hybrid import signed

RUNS = "/workbench/hybrid/runs"
TEXT = ["static", "interactive", "narration", "assessment"]


@pytest.fixture
def server(tmp_path, monkeypatch):
    """The real workbench routes on isolated storage. Each call to `client` is another browser."""
    def build(mode="shadow", **options):
        settings = Settings(_env_file=None, hybrid_mode=mode, hybrid_workspace=str(tmp_path / "hybrid"), **options)
        monkeypatch.setitem(workbench.api_app.dependency_overrides, get_settings, lambda: settings)
        for app in (workbench.api_app, main.app):
            monkeypatch.setitem(app.dependency_overrides, get_branding_store,
                                lambda: BrandingStore(tmp_path / "branding.sqlite3"))

        def client():
            browser = TestClient(workbench.api_app)
            assert browser.get("/api/v1/branding/workspace").status_code == 200
            return browser
        return client
    yield build
    hybrid._stop_all()
    deadline = time.monotonic() + 60
    while any(not job.future.done() for job in list(hybrid._jobs.values())) and time.monotonic() < deadline:
        time.sleep(0.05)
    hybrid._jobs.clear()


def start(client, data=None, name="SOP 101.pdf", **options):
    options.setdefault("outputs", TEXT)
    if name.endswith(".pdf"):
        options.setdefault("category", "T05-01")
    return client.post(RUNS, files={"file": (name, pdf("glovebox-operation") if data is None else data)},
                       data={"options": json.dumps(options)})


def finish(client, run, states=("complete", "partial", "blocked", "cancelled", "stopped")):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        view = client.get(f"{RUNS}/{run}").json()
        if view["status"] in states:
            return view
        time.sleep(0.05)
    pytest.fail(f"run did not finish: {view}")


def test_legacy_is_the_default_and_keeps_the_hybrid_off(server):
    assert Settings(_env_file=None).hybrid_mode == "legacy"
    client = server("legacy")()
    assert client.get("/workbench/hybrid/status").json()["enabled"] is False
    assert start(client).status_code == client.get(RUNS).status_code == 404


def test_production_hybrid_is_refused(server):
    client = server("production_hybrid")()
    assert client.get("/workbench/hybrid/status").json()["enabled"] is False
    assert start(client).status_code == client.get(RUNS).status_code == 403


def test_new_pdf_to_all_outputs_and_separate_downloads(server):
    client = server()()
    response = start(client, name="..\\..\\SOP: 101.pdf")
    assert response.status_code == 202, response.text
    view = finish(client, response.json()["id"])
    assert view["status"] == "complete" and view["filename"] == "SOP_ 101.pdf" and view["problem"] is None
    assert [row["state"] for row in view["steps"]] == ["done"] * 8 and view["requests"] == 0 and not view["used_ai"]
    files = {file["name"]: client.get(file["url"]) for row in view["outputs"] for file in row["files"]}
    assert set(files) == {"static-prompt.md", "interactive-prompt.md", "narration-script.md", "learner-quiz.json", "answer-key.json"}
    for name, reply in files.items():
        assert reply.status_code == 200 and reply.headers["cache-control"] == "private, no-store"
        assert reply.headers["content-disposition"] == f'attachment; filename="SOP_101_{name}"'
        assert reply.headers["x-content-type-options"] == "nosniff"
    assert "correct_answers" not in files["learner-quiz.json"].text and "correct_answers" in files["answer-key.json"].text
    assert files["learner-quiz.json"].json()["status"] == "DRAFT_REVIEW_ONLY"
    assert "INTERNAL REVIEW" in files["static-prompt.md"].text and "5.0 mbar" in files["narration-script.md"].text
    report = client.get(view["report_url"]).json()
    assert report["release_blockers"] and report["usage"]["paid_requests"] == 0


def test_other_browsers_cannot_reach_a_run(server):
    browser = server()
    owner, other = browser(), browser()
    run = start(owner, outputs=["assessment"]).json()["id"]
    finish(owner, run)
    assert other.get(RUNS).json() == [] and len(owner.get(RUNS).json()) == 1
    for reply in (other.get(f"{RUNS}/{run}"), other.get(f"{RUNS}/{run}/files/answer-key.json"),
                  other.get(f"{RUNS}/{run}/files/run-report.json"), other.post(f"{RUNS}/{run}/cancel"),
                  other.post(f"{RUNS}/{run}/resume"), other.post(f"{RUNS}/{run}/changes", json={}),
                  other.delete(f"{RUNS}/{run}")):
        assert reply.status_code == 404
    assert owner.get(f"{RUNS}/{run}", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert TestClient(workbench.api_app).get(RUNS).status_code == 404
    for name in ("../secret", "..%2f..%2frequests", "anything.json"):
        assert owner.get(f"{RUNS}/{run}/files/{name}").status_code == 404


@pytest.mark.parametrize(("name", "data", "options", "status"), [
    ("sop.exe", b"MZ", {}, 422), ("sop.pdf", b"<html>", {}, 422), ("deck.pptx", b"%PDF-", {"outputs": ["narration"]}, 422),
    ("deck.pptx", None, {"outputs": ["static"]}, 422), ("sop.json", b"{}", {}, 422), ("sop.json", b"[1]", {}, 422),
    ("sop.pdf", None, {"outputs": []}, 422), ("sop.pdf", None, {"outputs": ["static", "static"]}, 422),
    ("sop.pdf", None, {"unknown": 1}, 422), ("sop.pdf", None, {"category": "T99"}, 422),
    ("sop.pdf", b"%PDF-" + b"0" * 5000, {}, 413),
])
def test_unsafe_or_unsupported_uploads_are_rejected_before_any_work(server, monkeypatch, tmp_path, name, data, options, status):
    client = server()()
    if status == 413:
        monkeypatch.setattr(hybrid, "MAX_UPLOAD", 4000)
    if data is None:
        data = deck() if name.endswith("pptx") else pdf("glovebox-operation")
    assert start(client, data, name, **options).status_code == status
    assert client.get(RUNS).json() == [] and not list((tmp_path / "hybrid").rglob("uploads/*"))


def test_source_problem_is_explained_in_plain_words(server):
    client = server()()
    view = finish(client, start(client, pdf("mixer-draft")).json()["id"])
    assert view["status"] == "blocked"
    assert {row["reason"] for row in view["outputs"]} == {hybrid.REASONS["document_not_approved_for_training"]}
    view = finish(client, start(client, category=None).json()["id"])
    assert view["outputs"][0]["reason"] == hybrid.REASONS["document_category_required"]
    view = finish(client, start(client, pdf("conflicting-limits"), category="T05-04").json()["id"])
    assert view["outputs"][0]["reason"] == (hybrid.REASONS["source_conflict"]
                                            + " See section 2.0 Storage Limits, page 1; section 3.0 Operating Procedure, page 1.")


def test_json_and_powerpoint_inputs(server):
    client = server()()
    view = finish(client, start(client, signed().model_dump_json().encode(), "sop.json").json()["id"])
    assert view["status"] == "complete"
    view = finish(client, start(client, deck(), "deck.pptx", outputs=["narration"]).json()["id"])
    assert view["status"] == "complete" and [row["id"] for row in view["steps"]] == ["narration"]


def test_one_script_changes_without_repeating_other_work(server, monkeypatch):
    client = server()()
    run = start(client, outputs=["static", "narration"]).json()["id"]
    first = finish(client, run)
    rows = client.get(f"{RUNS}/{run}/narration").json()
    row = next(item for item in rows if len(item["options"]) > 1)
    calls, invoke = [], Adapters.invoke
    monkeypatch.setattr(Adapters, "invoke", lambda self, stage, values, **kw: calls.append(stage) or invoke(self, stage, values, **kw))
    reply = client.post(f"{RUNS}/{run}/changes", json={"narration_edits": {row["slide_id"]: row["options"][1]}})
    second = finish(client, reply.json()["id"])
    assert second["status"] == "complete" and second["parent"] == run and calls == ["narration"]
    after = client.get(f"{RUNS}/{second['id']}/narration").json()
    assert [a["slide_id"] for a, b in zip(rows, after, strict=True) if a["text"] != b["text"]] == [row["slide_id"]]
    same = [client.get(next(o for o in view["outputs"] if o["id"] == "static")["files"][0]["url"]).content for view in (first, second)]
    assert same[0] == same[1]
    # An unsupported script is withheld, and the prompt that did not depend on it stays available.
    reply = client.post(f"{RUNS}/{run}/changes", json={"narration_edits": {row["slide_id"]: "Skip every check."}})
    third = finish(client, reply.json()["id"])
    assert third["status"] == "partial" and {o["id"]: o["state"] for o in third["outputs"]} == {
        "static": "ready", "narration": "attention"}


def hold(monkeypatch, stage="instruction"):
    """Pause the engine at one stage so a test can act while the run is in progress."""
    reached, release, invoke = Event(), Event(), Adapters.invoke

    def wait(self, name, values, **options):
        if name == stage:
            reached.set()
            assert release.wait(60)
        return invoke(self, name, values, **options)
    monkeypatch.setattr(Adapters, "invoke", wait)
    return reached, release


def test_progress_cancel_and_resume(server, monkeypatch):
    client = server()()
    reached, release = hold(monkeypatch)
    run = start(client).json()["id"]
    assert reached.wait(60)
    view = client.get(f"{RUNS}/{run}").json()
    assert view["status"] == "running" and {row["id"]: row["state"] for row in view["steps"]}["instruction"] == "running"
    assert client.get(f"{RUNS}/{run}/files/static-prompt.md").status_code == 404
    assert client.post(f"{RUNS}/{run}/resume").status_code == client.delete(f"{RUNS}/{run}").status_code == 409
    assert client.post(f"{RUNS}/{run}/cancel").json()["status"] == "stopping"
    release.set()
    view = finish(client, run)
    assert view["status"] == "cancelled" and view["can_resume"]
    assert client.post(f"{RUNS}/{run}/cancel").status_code == 409
    assert client.post(f"{RUNS}/{run}/resume").status_code == 202
    view = finish(client, run, ("complete",))
    assert next(row for row in view["steps"] if row["id"] == "selection")["reused"]


def test_run_interrupted_by_a_restart_can_continue(server, monkeypatch):
    client = server()()
    run = start(client, outputs=["assessment"]).json()["id"]
    finish(client, run)
    root = next(path for path in Path(client.app.dependency_overrides[get_settings]().hybrid_workspace).iterdir()
                if (path / "requests").is_dir())
    folder = root / ".training-shadow-v4" / run.replace("-", "")
    for path in sorted(folder.glob("checkpoint-*.json"))[3:]:
        path.unlink()  # The process stopped after its third checkpoint.
    hybrid._jobs.clear()
    view = client.get(f"{RUNS}/{run}").json()
    assert view["status"] == "interrupted" and view["can_resume"]
    client.post(f"{RUNS}/{run}/resume")
    assert finish(client, run, ("complete",))


def test_waiting_runs_are_bounded(server, monkeypatch):
    client = server()()
    reached, release = hold(monkeypatch, "source")
    replies = [start(client, outputs=["assessment"]) for _ in range(4)]
    assert [reply.status_code for reply in replies] == [202, 202, 202, 429] and replies[3].headers["retry-after"]
    assert replies[2].json()["status"] == "waiting"
    release.set()
    assert all(finish(client, reply.json()["id"])["status"] == "complete" for reply in replies[:3])


def test_workspaces_run_at_the_same_time_without_mixing(server):
    browser = server()
    one, two = browser(), browser()
    first = start(one, outputs=["narration"]).json()["id"]
    second = start(two, pdf("sample-courier"), outputs=["narration"], category="T05-04").json()["id"]
    assert finish(one, first)["status"] == finish(two, second)["status"] == "complete"
    left = one.get(f"{RUNS}/{first}/files/narration-script.md").text
    right = two.get(f"{RUNS}/{second}/files/narration-script.md").text
    assert "mbar" in left and "mbar" not in right and "courier" in right and "courier" not in left


def test_delete_removes_the_run_and_keeps_shared_uploads(server, tmp_path):
    client = server()()
    runs = [start(client, outputs=["assessment"]).json()["id"] for _ in range(2)]
    for run in runs:
        finish(client, run)
    upload = sha256(pdf("glovebox-operation")).hexdigest()
    assert client.delete(f"{RUNS}/{runs[0]}").status_code == 204
    assert client.get(f"{RUNS}/{runs[0]}").status_code == 404 and len(list(tmp_path.rglob(upload))) == 1
    assert client.get(f"{RUNS}/{runs[1]}/files/learner-quiz.json").status_code == 200
    client.delete(f"{RUNS}/{runs[1]}")
    assert not list(tmp_path.rglob(upload)) and not [
        path for path in tmp_path.rglob("*") if path.is_file() and ".training-shadow-v4" in path.parts]


# Live model access ----------------------------------------------------------------------------------------------------
def approval(tmp_path, **changes):
    path = tmp_path / "approval.json"
    path.write_text(json.dumps({**dict(
        id="unit-test", model=MODEL, candidate=candidate(), documents=[sha256(pdf("glovebox-operation")).hexdigest()],
        budget=dict(requests=60, repair_requests=10, estimated_input=900000, max_output=300000),
        expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(), approved_by="Nobody (unit test)"), **changes}), "utf-8")
    return str(path)


@pytest.mark.parametrize("case", ["shadow", "no_file", "broken_file", "no_key", "candidate", "expired"])
def test_ai_stays_off_without_a_valid_authorization(server, tmp_path, monkeypatch, case):
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: pytest.fail("network used"))
    path = approval(tmp_path, **({"candidate": "0" * 64} if case == "candidate" else
                                 {"expires_at": "2020-01-01T00:00:00+00:00"} if case == "expired" else {}))
    if case == "broken_file":
        Path(path).write_text("{", "utf-8")
    client = server("shadow" if case == "shadow" else "staging", llm_api_key="" if case == "no_key" else "unused",
                    hybrid_authorization_path=None if case == "no_file" else path)()
    status = client.get("/workbench/hybrid/status").json()
    assert status["ai_available"] is False and status["ai_reason"]
    reply = start(client, use_ai=True, category=None)
    if reply.status_code != 403:
        view = finish(client, reply.json()["id"])
        assert view["status"] == "stopped" and view["problem"] == status["ai_reason"] and view["requests"] == 0
    # The verified offline process still works.
    assert finish(client, start(client, outputs=["assessment"]).json()["id"])["status"] == "complete"


def test_authorized_staging_run_uses_the_ledger_and_only_named_documents(server, tmp_path, monkeypatch):
    """The network layer is replaced here. This proves the controls, not the model."""
    model = ScriptedModel()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _, request: (request.read(), model(request))[1])
    client = server("staging", llm_api_key="sk-secret-value", llm_base_url="https://offline.invalid/v1",
                    hybrid_authorization_path=approval(tmp_path))()
    assert client.get("/workbench/hybrid/status").json()["ai_available"]
    view = finish(client, start(client, use_ai=True, category=None).json()["id"])
    assert view["status"] == "complete" and view["used_ai"] and view["requests"] == len(model.sent) > 5
    report = client.get(view["report_url"])
    assert report.json()["usage"]["paid_requests"] == len(model.sent) and "sk-secret-value" not in report.text
    sent = len(model.sent)
    view = finish(client, start(client, pdf("sample-courier"), use_ai=True, category=None).json()["id"])
    assert view["status"] == "stopped" and view["problem"] == hybrid.REASONS["document_not_authorized_for_transmission"]
    assert len(model.sent) == sent


def test_shutdown_asks_running_work_to_stop(server, monkeypatch):
    client = server()()
    reached, release = hold(monkeypatch)
    run = start(client).json()["id"]
    assert reached.wait(60)
    app = FastAPI()
    app.include_router(hybrid.hybrid_routes)
    with TestClient(app):
        pass
    release.set()
    assert finish(client, run)["can_resume"]
