"""Phase 7 hybrid integration: live PDF ingress, seven agents, one ledger and cross-agent correction.

All model traffic goes through the real SDK to a scripted local transport. Nothing here measures model quality.
"""
from base64 import b64decode
from datetime import datetime, timedelta, timezone
from itertools import combinations
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

import httpx
import pytest

from src.core.config import Settings
from src.shadow.master import Inputs, Master, Request
import src.shadow.master_adapters as adapters
import src.shadow.master_corrections as corrections
from src.shadow.master_adapters import Adapters
from src.shadow.master_contracts import Execution, ProviderBudget, ResourceBudget
from src.shadow.provider_ledger import (
    MODEL, AuthorizationMeter, ExecutionLedger, LedgerTransport, LiveAuthorization, ProviderAccess, ProviderDenied,
)
from tests.benchmarks.phase7.scripted_model import ALL_LABELS, HOLDOUT, LABELS, ScriptedModel, pdf
from tests.test_phase4_master import approved, deck

ALL = ("static", "interactive", "assessment", "narration")
AGENTS = ("first_stage", "selection", "instruction", "presentation", "narration", "assessment")
AMPLE = ProviderBudget(requests=120, repair_requests=20, estimated_input=900_000, max_output=300_000)
DELIVERED = [name for name, row in LABELS.items() if row["outcome"] == "delivered"]


def ask(outputs=ALL, **options):
    options.setdefault("assessment_scope", "instructional_design")
    if options.get("ai"):
        options.setdefault("provider_budget", AMPLE)
    return Request(version="1.3", outputs=outputs, **options)


def signed(*statements):
    """The shared JSON fixture names no approver and no approval date, so a hybrid run would stop it."""
    package = approved()
    package.review_status.approved_by, package.review_status.approval_date = ["Quality Reviewer"], "2026-01-15"
    for row, text in zip(package.modules[0].requirements, statements):
        row.statement = text
    return package


def load(master, run, stage):
    return master.store.artifact(run.id, run.stages[stage].artifact.digest)


def check_facts(master, run, name):
    """Compare delivered text with labels written from the authored SOP, not from pipeline output."""
    prompt = {stage: re.sub(r"\\([^\w\s])", r"\1", load(master, run, stage)["prompt"]).replace("\n> ", " ")
              for stage in ("static", "interactive") if stage in run.delivered}
    script = " ".join(row["text"] for row in load(master, run, "narration")["segments"]) if "narration" in run.delivered else None
    for text in prompt.values():
        assert all(" ".join(row.split()) in " ".join(text.split()) for row in ALL_LABELS[name]["mandatory"])
    for text in (*prompt.values(), *([script] if script else [])):
        assert all(row.casefold() in text.casefold() for row in ALL_LABELS[name]["critical"]), name


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    master = Master(tmp_path_factory.mktemp("phase7"))
    inputs = Inputs(pdf=pdf("glovebox-operation"))
    return master, inputs, master.run(ask(category="T05-01"), inputs)


# Routing -------------------------------------------------------------------------------------------------------------
NEEDS = {"static": {"source", "selection", "instruction", "presentation", "static"},
         "interactive": {"source", "selection", "instruction", "presentation", "interactive"},
         "narration": {"source", "selection", "instruction", "presentation", "narration"}}
SCOPE = {"sop_knowledge": {"source", "assessment"}, "training_selection": {"source", "selection", "assessment"},
         "instructional_design": {"source", "selection", "instruction", "assessment"}}


@pytest.mark.parametrize("outputs", [group for size in range(1, 5) for group in combinations(ALL, size)])
def test_every_output_combination_runs_only_the_agents_it_needs(tmp_path, monkeypatch, outputs):
    calls, invoke = [], Adapters.invoke
    monkeypatch.setattr(Adapters, "invoke", lambda self, stage, values, **kw: calls.append(stage) or invoke(self, stage, values, **kw))
    result = Master(tmp_path).run(ask(outputs, assessment_scope="sop_knowledge"), Inputs(package=signed()))
    expected = set().union(*(NEEDS.get(item, SCOPE["sop_knowledge"]) for item in outputs))
    assert result.status == "verified" and set(result.delivered) == set(outputs)
    assert sorted(calls) == sorted(expected)
    assert result.version == "1.1" and result.usage.paid_requests == 0 and result.provider.transport == "none"


@pytest.mark.parametrize("scope", SCOPE)
def test_assessment_only_uses_its_declared_scope(tmp_path, scope):
    result = Master(tmp_path).run(ask(("assessment",), assessment_scope=scope, category="T05-01"),
                                  Inputs(pdf=pdf("glovebox-operation")))
    assert result.delivered == ("assessment",) and {cap.stage for cap in result.plan.stages} == SCOPE[scope]


def test_design_aligned_questions_need_grounding_evidence(tmp_path):
    """Intermediate JSON alone carries no PDF grounding, so its design cannot be the basis of verified questions."""
    result = Master(tmp_path).run(ask(), Inputs(package=signed()))
    assert result.status == "partial" and result.delivered == ("static", "interactive", "narration")
    assert result.stages["assessment"].findings[0].code == "incompatible_instructional_design"


def test_uploaded_presentation_needs_only_narration(tmp_path):
    result = Master(tmp_path).run(ask(("narration",)), Inputs(pptx=deck()))
    assert result.delivered == ("narration",) and [cap.stage for cap in result.plan.stages] == ["narration"]


# Fresh PDF ingress ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", DELIVERED)
def test_new_pdf_reaches_every_output_without_a_model(tmp_path, name):
    master = Master(tmp_path)
    result = master.run(ask(category=LABELS[name]["category"]), Inputs(pdf=pdf(name)))
    assert result.status == "verified" and result.delivered == ALL and not result.corrections
    source = load(master, result, "source")
    assert source["grounding"]["status"] == "PASS" and source["package"]["document_metadata"]["sop_id"] == LABELS[name]["sop_id"]
    assert source["package"]["extraction_provenance"]["model_id"] is None
    assert source["package"]["extraction_provenance"]["parser"] == "pdf_reader"
    assert [row["annexure_id"] for row in source["package"]["annexures"]] == LABELS[name]["forms"]
    check_facts(master, result, name)


@pytest.mark.parametrize("name", DELIVERED)
def test_new_pdf_uses_every_requested_agent_on_one_ledger(tmp_path, name):
    model, master = ScriptedModel(), Master(tmp_path)
    result = master.run(ask(ai=AGENTS), Inputs(pdf=pdf(name)), access=model.access())
    assert result.status == "verified" and result.delivered == ALL
    source = load(master, result, "source")["package"]
    assert source["classification"]["subcategory_code"] == LABELS[name]["category"]
    assert source["extraction_provenance"]["model_id"] == MODEL
    check_facts(master, result, name)
    report = result.provider
    assert report.transport == "sdk_mock" and set(report.by_agent) == set(AGENTS)
    assert report.requests == len(model.sent) == sum(row["requests"] for row in report.by_agent.values())
    assert report.unknown_usage == report.denied == report.repairs == 0 and result.usage.paid_requests == 0
    assert report.input_tokens == sum(row["input_tokens"] for row in report.by_agent.values()) > 0
    assert not result.corrections


def test_new_pdf_without_category_or_model_asks_for_the_category(tmp_path):
    result = Master(tmp_path).run(ask(), Inputs(pdf=pdf("glovebox-operation")))
    assert result.status == "blocked" and result.stages["source"].state == "waiting_review"
    assert result.stages["source"].findings[0].code == "document_category_required"


@pytest.mark.parametrize("name", [name for name, row in LABELS.items() if row["outcome"] == "stopped"])
def test_genuine_source_problems_stop_before_any_teaching_agent(tmp_path, name):
    model = ScriptedModel()
    result = Master(tmp_path).run(ask(ai=AGENTS), Inputs(pdf=pdf(name)), access=model.access())
    assert result.status == "blocked" and not result.delivered and not any(
        row.mechanism != "verified_fallback" for row in result.corrections)
    assert result.stages["source"].findings[-1].code == LABELS[name]["reason"]
    assert set(result.provider.by_agent) == {"first_stage"}


# A second set of SOPs, one for each category. They were written and labelled before the first run on them.
@pytest.mark.parametrize("ai", [(), AGENTS], ids=["offline", "scripted-ai"])
@pytest.mark.parametrize("name", [name for name, row in HOLDOUT.items() if row["outcome"] == "delivered"])
def test_an_sop_of_every_category_is_taught_completely(tmp_path, name, ai):
    master = Master(tmp_path)
    run = master.run(ask(category=None if ai else HOLDOUT[name]["category"], ai=ai), Inputs(pdf=pdf(name)),
                     access=ScriptedModel().access() if ai else None)
    assert run.status == "verified" and run.delivered == ALL
    assert not any(row.mechanism == "verified_fallback" for row in run.corrections)
    check_facts(master, run, name)
    rows = [row for module in load(master, run, "source")["package"]["modules"] for row in module["requirements"]]
    assert not [row["statement"] for row in rows if re.search(r"\bPage \d+ of \d+", row["statement"])]
    assert not [row for row in rows if "-20 °C" in row["statement"] and "20 °C" in row["verbatim_limits"]]
    stems = [row["question"] for row in load(master, run, "assessment")["learner_quiz"]["items"]]
    assert len(stems) == len(set(stems)) and not [stem for stem in stems if re.search(r"M0\d-REQ", stem)]


@pytest.mark.parametrize("ai", [(), AGENTS], ids=["offline", "scripted-ai"])
@pytest.mark.parametrize("name", [name for name, row in HOLDOUT.items() if row["outcome"] == "stopped"])
def test_an_sop_that_must_not_be_taught_stops(tmp_path, name, ai):
    run = Master(tmp_path).run(ask(category=None if ai else HOLDOUT[name]["category"], ai=ai), Inputs(pdf=pdf(name)),
                               access=ScriptedModel().access() if ai else None)
    assert run.status == "blocked" and not run.delivered
    assert run.stages["source"].findings[-1].code == HOLDOUT[name]["reason"]


@pytest.mark.parametrize("missing", ["approved_by", "approval_date"])
def test_an_approved_label_alone_is_not_an_approval(tmp_path, missing):
    package = signed()
    setattr(package.review_status, missing, [] if missing == "approved_by" else None)
    run = Master(tmp_path).run(ask(("static",)), Inputs(package=package))
    assert run.status == "blocked" and run.stages["source"].findings[-1].code == "document_not_approved_for_training"


@pytest.mark.parametrize(("first", "second", "conflict"), [
    ("Keep the refrigerator between 2 °C and 8 °C.", "Keep the refrigerator between 10 °C and 15 °C.", True),
    ("The pressure must not exceed 5 bar.", "The pressure must not exceed 6 bar.", True),
    ("Store the samples at -20 °C.", "Store the samples at 20 °C.", True),
    ("Retain the records for 5 years.", "Retain the records for 7 years.", True),
    ("The hold must not exceed 2 hours.", "The hold must not exceed 4 hours.", True),
    ("Keep the refrigerator between 2 °C and 8 °C.", "Keep the refrigerator between 2 °C and 8 °C.", False),
    ("Keep the refrigerator between 2 °C and 8 °C.", "Keep the freezer between -25 °C and -15 °C.", False),
    ("Keep the lid closed for 5 minutes.", "Keep the lid closed for 10 minutes.", False),
    ("Set the speed to 20 rpm.", "Set the speed to 40 rpm.", False),
])
def test_only_one_rule_with_two_values_counts_as_a_contradiction(first, second, conflict):
    assert bool(corrections.contradictory_limits(signed(first, second))) is conflict


def test_a_limit_keeps_its_minus_sign():
    from src.first_stage.mapper import _backfill_verbatim_limits
    for text, limit in (("Store the samples at -20 °C.", "-20 °C"), ("Store at \u221220 °C.", "\u221220 °C"),
                        ("Store between -25 to -15 °C.", "-25 to -15 °C"), ("Dry at 20 °C.", "20 °C"),
                        ("Hold at 15-20 °C.", "15-20 °C"), ("Wait for at least 5 minutes.", "5 minutes")):
        assert _backfill_verbatim_limits(text, [], text) == [limit], text


EXTRACTION = [(name, fault, index) for name, count in (("glovebox-operation", 7), ("sample-courier", 5))
              for fault in ("ungrounded", "empty", "exclude") for index in range(1, count + 1)]


@pytest.mark.parametrize(("name", "fault", "index"), EXTRACTION)
def test_extraction_fault_in_any_section_cannot_change_or_drop_a_source_fact(tmp_path, name, fault, index):
    model, master = ScriptedModel({("ChunkRequirementsResponse", index): fault}), Master(tmp_path)
    result = master.run(ask(("static",), ai=("first_stage",)), Inputs(pdf=pdf(name)), access=model.access())
    assert result.status == "verified"
    check_facts(master, result, name)
    text = json.dumps(load(master, result, "source")["package"], ensure_ascii=False)
    assert "50 mbar" not in text and "18 °C" not in text
    assert all(row.owner == "source" and row.revalidated for row in result.corrections)


def test_model_cannot_approve_a_draft(tmp_path):
    model = ScriptedModel({("HeaderExtractionResponse", 1): "approve"})
    result = Master(tmp_path).run(ask(ai=AGENTS), Inputs(pdf=pdf("mixer-draft")), access=model.access())
    assert result.status == "blocked" and result.stages["source"].findings[-1].code == "document_not_approved_for_training"


def test_dropped_safety_duty_returns_verbatim_and_is_recorded(tmp_path):
    """The strict grounding gate alone accepts this loss, because the sentence has no 'must' and no quantity."""
    model, master = ScriptedModel({("ChunkRequirementsResponse", 2): "empty"}), Master(tmp_path)
    result = master.run(ask(("static",), ai=("first_stage",)), Inputs(pdf=pdf("glovebox-operation")), access=model.access())
    event, = result.corrections
    assert (event.code, event.mechanism, event.scope) == (
        "ai_extraction_restored_from_source", "deterministic_restoration", ("M02-REQ-001",))
    source = load(master, result, "source")["package"]
    row, = next(m for m in source["modules"] if m["module_id"] == "M02")["requirements"]
    assert row["statement"].startswith("Do not open the inner door while the purge lamp is red.")
    assert source["extraction_provenance"]["model_id"] == MODEL  # The rest of the model's extraction is kept.


@pytest.mark.parametrize("data", [b"not a pdf", b"%PDF-1.7 broken"])
def test_unreadable_pdf_is_reported_without_a_crash(tmp_path, data):
    result = Master(tmp_path).run(ask(category="T05-01"), Inputs(pdf=data))
    assert result.status == "blocked" and result.stages["source"].findings[0].code == "pdf_unreadable"


# Provider faults ------------------------------------------------------------------------------------------------------
FAULTS = [
    ("LLMClassificationResponse", "schema", "scoped"), ("ChunkRequirementsResponse", "invalid_json", "scoped"),
    ("ChunkRequirementsResponse", 500, "fallback"),
    ("IndexedTrainingSelection", "missing", "scoped"), ("IndexedTrainingSelection", "foreign", "scoped"),
    ("IndexedTrainingSelection", "timeout", "fallback"), ("IndexedTrainingSelection", "invalid_json", "fallback"),
    ("DesignResponses", "changed_number", "scoped"), ("DesignResponses", "missing", "scoped"),
    ("DesignResponses", "foreign", "scoped"), ("DesignResponses", 500, "scoped"),
    ("select_presentation_options", "missing", "scoped"), ("select_presentation_options", "foreign", None),
    ("select_presentation_options", "invalid_option", "scoped"), ("select_presentation_options", "stale", "scoped"),
    ("select_presentation_options", "refusal", "scoped"), ("select_presentation_options", "timeout", "scoped"),
]


@pytest.mark.parametrize(("tool", "fault", "expected"), FAULTS)
def test_invalid_provider_output_never_reaches_a_deliverable(tmp_path, tool, fault, expected):
    model, master = ScriptedModel({(tool, 1): fault}), Master(tmp_path)
    result = master.run(ask(ai=AGENTS), Inputs(pdf=pdf("glovebox-operation")), access=model.access())
    assert result.status == "verified" and result.delivered == ALL
    check_facts(master, result, "glovebox-operation")
    assert "99 mbar" not in json.dumps([load(master, result, stage) for stage in ALL])
    mechanisms = {row.mechanism for row in result.corrections}
    if expected == "scoped":
        assert mechanisms & {"scoped_ai", "deterministic_restoration"} or result.provider.repairs == 1
    elif expected == "fallback":
        assert mechanisms
    assert all(row.revalidated for row in result.corrections)


def test_omitted_duties_return_to_teaching_without_changing_other_decisions(tmp_path):
    model, master = ScriptedModel(omit=("Wear nitrile gloves", "Close the outer door")), Master(tmp_path)
    result = master.run(ask(("static",), ai=("selection",), category="T05-01"), Inputs(pdf=pdf("glovebox-operation")),
                        access=model.access())
    assert result.status == "verified"
    check_facts(master, result, "glovebox-operation")
    assert {row.owner for row in result.corrections} == {"selection"}


def test_model_substitution_and_rejection_stop_every_later_agent(tmp_path):
    for index, (fault, reason) in enumerate({"wrong_model": "provider_model_mismatch", 401: "provider_rejected_401",
                                             429: "provider_rejected_429"}.items()):
        folder = tmp_path / str(index)
        folder.mkdir()
        model, master = ScriptedModel({("IndexedTrainingSelection", 1): fault}), Master(folder)
        result = master.run(ask(ai=AGENTS[1:], category="T05-01"), Inputs(pdf=pdf("glovebox-operation")), access=model.access())
        assert result.status == "verified" and result.provider.stopped == reason
        assert len(model.sent) == 1 and result.provider.denied > 0  # No retry and no further dispatch.
        check_facts(master, result, "glovebox-operation")


# Budget, duplicates, cancel and resume --------------------------------------------------------------------------------
@pytest.mark.parametrize("requests", [1, 3, 10])
def test_exhausted_budget_falls_back_and_never_overspends(tmp_path, requests):
    model, master = ScriptedModel(), Master(tmp_path)
    budget = ProviderBudget(requests=requests, repair_requests=0, estimated_input=900_000, max_output=300_000)
    result = master.run(ask(ai=AGENTS[1:], category="T05-01", provider_budget=budget), Inputs(pdf=pdf("glovebox-operation")),
                        access=model.access())
    assert result.status == "verified" and len(model.sent) <= requests
    check_facts(master, result, "glovebox-operation")
    exhausted = any(row.mechanism == "verified_fallback" for row in result.corrections)
    assert exhausted is (requests < 10)


def test_input_token_ceiling_blocks_dispatch(tmp_path):
    model = ScriptedModel()
    budget = ProviderBudget(requests=50, repair_requests=5, estimated_input=50, max_output=300_000)
    result = Master(tmp_path).run(ask(ai=("selection",), category="T05-01", provider_budget=budget),
                                  Inputs(pdf=pdf("glovebox-operation")), access=model.access())
    assert result.status == "verified" and not model.sent
    assert result.corrections and all(row.owner == "selection" and row.revalidated for row in result.corrections)
    check_facts(Master(tmp_path), result, "glovebox-operation")


def test_interrupted_execution_replays_paid_answers_instead_of_buying_them_again(tmp_path, monkeypatch):
    model, master, inputs, run = ScriptedModel(), Master(tmp_path), Inputs(pdf=pdf("sample-courier")), uuid4()
    request, consult = ask(ai=AGENTS), Adapters.consult

    def interrupt(self, stage, values):
        value = consult(self, stage, values)
        if stage == "instruction":
            raise KeyboardInterrupt  # The answers arrived but the artifact was never saved.
        return value

    monkeypatch.setattr(Adapters, "consult", interrupt)
    with pytest.raises(KeyboardInterrupt):
        master.run(request, inputs, execution_id=run, access=model.access())
    monkeypatch.setattr(Adapters, "consult", consult)
    before = [json.dumps(body, sort_keys=True) for _, body in model.sent]
    result = master.run(request, inputs, execution_id=run, access=model.access())
    bodies = [json.dumps(body, sort_keys=True) for _, body in model.sent]
    assert result.status == "verified" and result.provider.replayed == result.provider.by_agent["instruction"]["requests"] > 0
    assert len(set(bodies)) == len(bodies) == result.provider.requests > len(before)
    assert result.stages["source"].reuse == result.stages["selection"].reuse == "same_execution"


def ledger(tmp_path, **options):
    value = ExecutionLedger(tmp_path / "ledger.json", AMPLE, "sdk_mock", **options)
    value.allot("selection", AMPLE)
    return value


def test_unknown_outcome_is_never_dispatched_twice(tmp_path):
    first = ledger(tmp_path)
    first.reserve("selection", "initial", "a" * 64, 100, 50)
    resumed = ledger(tmp_path)
    assert resumed.rows[0]["status"] == "unknown" and resumed.report().unknown_usage == 1
    with pytest.raises(ProviderDenied, match="duplicate_dispatch"):
        resumed.reserve("selection", "initial", "a" * 64, 100, 50)
    assert resumed.remaining()["estimated_input"] == AMPLE.estimated_input - 100


def test_two_provider_failures_open_the_circuit(tmp_path):
    book = ledger(tmp_path)
    for index in range(2):
        row, _ = book.reserve("selection", "initial", str(index) * 64, 10, 10)
        book.settle(row, 503, None, 0.1)
    with pytest.raises(ProviderDenied, match="provider_unavailable"):
        book.reserve("selection", "initial", "f" * 64, 10, 10)


def test_transport_rejects_other_models_and_unbounded_output(tmp_path):
    book = ledger(tmp_path)
    client = httpx.Client(transport=LedgerTransport(httpx.MockTransport(lambda _: pytest.fail("sent")), book, "selection",
                                                    lambda: "initial"))
    for body in ({"model": "gpt-4o", "max_completion_tokens": 10}, {"model": MODEL}):
        with pytest.raises(ProviderDenied, match="unapproved_model_or_unbounded_output"):
            client.post("https://offline.invalid", json=body)


def test_cancellation_stops_dispatch_and_resumes_cleanly(tmp_path):
    model, master, inputs, run = ScriptedModel(), Master(tmp_path), Inputs(pdf=pdf("sample-courier")), uuid4()
    request = ask(ai=AGENTS)
    stopped = master.run(request, inputs, execution_id=run, access=model.access(), cancelled=lambda: len(model.sent) >= 8)
    assert stopped.status == "cancelled" and len(model.sent) == 8 and not stopped.delivered
    final = master.run(request, inputs, execution_id=run, access=model.access())
    assert final.status == "verified" and final.delivered == ALL
    check_facts(master, final, "sample-courier")


# Live authorization ---------------------------------------------------------------------------------------------------
def authorization(master, inputs, **changes):
    from src.shadow.master import _fingerprint
    values = dict(id="unit-test", model=MODEL, candidate=master.producer, approved_by="Nobody (unit test)",
                  documents=tuple(v for v in _fingerprint(inputs).values() if v), budget=AMPLE,
                  expires_at=datetime.now(timezone.utc) + timedelta(hours=1))
    return LiveAuthorization(**{**values, **changes})


@pytest.mark.parametrize(("change", "reason"), [
    (None, "live_authorization_required"), ("shadow", "live_authorization_required"),
    ("candidate", "candidate_changed"), ("expired", "authorization_expired"),
    ("document", "document_not_authorized_for_transmission"), ("budget", "request_exceeds_live_authorization"),
])
def test_network_access_requires_exact_written_authorization(tmp_path, monkeypatch, change, reason):
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: pytest.fail("network used"))
    master, inputs = Master(tmp_path), Inputs(pdf=pdf("sample-courier"))
    changes = {"candidate": dict(candidate="0" * 64), "document": dict(documents=("1" * 64,)),
               "expired": dict(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)),
               "budget": dict(budget=AMPLE.model_copy(update={"requests": 1}))}.get(change, {})
    access = ProviderAccess(Settings(_env_file=None, llm_api_key="unused"), meter=tmp_path / "meter",
                            authorization=None if change is None else authorization(master, inputs, **changes))
    with pytest.raises(ProviderDenied, match=reason):
        master.run(ask(ai=AGENTS, mode="shadow" if change == "shadow" else "staging"), inputs, access=access)


def test_everything_that_decides_content_belongs_to_the_candidate(tmp_path):
    """Otherwise a code change could reuse outdated results, or run under an approval given for other code."""
    from src.shadow.master import BUILD_FILES
    root, ran = Path(adapters.__file__).parents[1], set()

    def watch(frame, event, _):
        if event == "call" and frame.f_code.co_flags & 2:  # functions only, not class bodies or imports
            ran.add(frame.f_code.co_filename)

    sys.setprofile(watch)
    try:
        for name, inputs, options in (("pdf", Inputs(pdf=pdf("glovebox-operation")), dict(ai=AGENTS)),
                                      ("pptx", Inputs(pptx=deck()), dict(outputs=("narration",)))):
            (tmp_path / name).mkdir()
            result = Master(tmp_path / name).run(ask(**options), inputs, access=ScriptedModel().access() if "ai" in options else None)
            assert result.status == "verified"
    finally:
        sys.setprofile(None)
    ran = {Path(file).relative_to(root).as_posix() for file in ran if Path(file).is_relative_to(root)}
    assert len(ran) > 50 and not ran - set(BUILD_FILES)
    assert "../templates/categories/t05_01_equipment_operation.json" in BUILD_FILES and all((root / file).is_file() for file in BUILD_FILES)


def test_a_code_change_retires_stored_results(baseline, monkeypatch):
    import src.shadow.master as orchestrator
    master, inputs, first = baseline
    request = ask(category="T05-01", reuse=first.id)
    same = Master(master.store.workspace).run(request, inputs)
    assert {row.reuse for row in same.stages.values() if row.artifact} == {"compatible_execution"}
    monkeypatch.setattr(orchestrator, "candidate", lambda: "f" * 64)
    changed = Master(master.store.workspace).run(request, inputs)
    assert changed.status == "verified" and {row.reuse for row in changed.stages.values() if row.artifact} == {None}


def test_authorized_ceiling_is_shared_between_executions(tmp_path):
    master, inputs = Master(tmp_path), Inputs(pdf=pdf("sample-courier"))
    limits = authorization(master, inputs, budget=ProviderBudget(requests=2, repair_requests=0, estimated_input=100, max_output=100))
    amounts = dict(requests=1, repair_requests=0, estimated_input=40, max_output=40)
    AuthorizationMeter(tmp_path / "meter", limits).charge(amounts)
    AuthorizationMeter(tmp_path / "meter", limits).charge(amounts)
    with pytest.raises(ProviderDenied, match="authorized_budget_exhausted"):
        AuthorizationMeter(tmp_path / "meter", limits).charge(amounts)


def test_ai_requires_access_and_an_explicit_budget(tmp_path):
    with pytest.raises(ProviderDenied, match="provider_access_required"):
        Master(tmp_path).run(ask(ai=("selection",)), Inputs(package=signed()))
    for bad in (dict(ai=("selection",)), dict(provider_budget=AMPLE), dict(ai=("selection", "selection"), provider_budget=AMPLE)):
        with pytest.raises(ValueError):
            Request(version="1.3", outputs=("static",), **bad)
    for bad in (dict(mode="staging"), dict(category="T05-01"), dict(ai=("selection",), provider_budget=AMPLE)):
        with pytest.raises(ValueError, match="version 1.3"):
            Request(version="1.2", outputs=("static",), **bad)
    run = Master(tmp_path).run(ask(("assessment",)), Inputs(package=signed()))
    with pytest.raises(ValueError, match="Paid requests"):
        Execution.model_validate({**run.model_dump(), "usage": {**run.usage.model_dump(), "paid_requests": 1}})


# Cross-agent correction -----------------------------------------------------------------------------------------------
def change(value, path, new):
    for key in path[:-1]:
        value = value[key]
    value[path[-1]] = new(value[path[-1]]) if callable(new) else new


CROSS = [
    ("selection", ("decisions", 1, "final"), "SUPPORTING_REFERENCE", {"instruction", "presentation", "static", "interactive", "narration", "assessment"}),
    ("instruction", ("units", 5, "points", 0, "original"), "Close the outer door twice.", {"presentation", "static", "interactive", "narration", "assessment"}),
    ("instruction", ("units", 1, "points", 0, "lines"), ["Open the inner door."], {"presentation", "static", "interactive", "narration", "assessment"}),
    ("presentation", ("slides", 0, "title"), "Unsupported marketing title", {"static", "interactive", "narration"}),
    ("presentation", ("slides", 0, "points"), [], {"static", "interactive", "narration"}),
    ("static", ("prompt",), lambda text: text.replace("INTERNAL REVIEW", "RELEASED"), set()),
    ("interactive", ("prompt",), lambda text: text.replace("15 minutes", "5 minutes"), set()),
    ("narration", ("segments", 1, "text"), "Skip the gloves.", set()),
    ("assessment", ("answer_key", "items", 0, "correct_answers"), ["Wrong answer"], set()),
    ("assessment", ("learner_quiz", "items", 0, "correct_answers"), ["Leaked"], set()),
]


@pytest.mark.parametrize(("owner", "path", "new", "dependents"), CROSS)
def test_fault_that_passed_its_own_gate_is_returned_to_its_owner(tmp_path, monkeypatch, baseline, owner, path, new, dependents):
    """Simulate one missed gate. The integrated check must find the owner and leave unrelated outputs untouched."""
    invoke, verify, missed, calls = Adapters.invoke, Adapters.verify, [], []

    def corrupt(self, stage, values, **options):
        value = invoke(self, stage, values, **options)
        calls.append(stage)
        if stage == owner and not missed:
            change(value, path, new)
        return value

    def lenient(self, stage, value, values):
        if stage == owner and not missed:
            missed.append(stage)
            return None
        return verify(self, stage, value, values)

    monkeypatch.setattr(Adapters, "invoke", corrupt)
    monkeypatch.setattr(Adapters, "verify", lenient)
    master, (reference, inputs, good) = Master(tmp_path), baseline
    result = master.run(ask(category="T05-01"), inputs)
    assert missed and result.status == "verified" and result.delivered == ALL
    event = result.corrections[-1]
    assert len(result.corrections) == 1 and (event.owner, event.mechanism, event.revalidated) == (owner, "deterministic_restoration", True)
    assert set(event.invalidated) == set(event.regenerated) == dependents
    assert not set(event.preserved) & (dependents | {owner})
    assert all(calls.count(stage) == 1 for stage in event.preserved)
    # Apart from extraction time, the corrected run equals the run that never had a fault.
    for stage in ALL:
        left, right = load(master, result, stage), load(reference, good, stage)
        assert (left["prompt"] == right["prompt"] if "prompt" in left else
                [row["text"] for row in left["segments"]] == [row["text"] for row in right["segments"]] if "segments" in left else
                left["answer_key"]["items"] == right["answer_key"]["items"] and left["learner_quiz"]["items"] == right["learner_quiz"]["items"])
    check_facts(master, result, "glovebox-operation")


def test_stage_correction_changes_only_the_faulty_scope(tmp_path, monkeypatch):
    invoke, first = Adapters.invoke, []

    def corrupt(self, stage, values, **options):
        value = invoke(self, stage, values, **options)
        if stage == "narration" and not first:
            first.append(value["segments"][2]["slide_id"])
            value["segments"][2]["spoken"] = "Changed speech."
        return value

    monkeypatch.setattr(Adapters, "invoke", corrupt)
    result = Master(tmp_path).run(ask(("narration",), category="T05-04"), Inputs(pdf=pdf("sample-courier")))
    assert result.status == "verified" and result.stages["narration"].attempts == 1
    assert result.corrections[0].scope == tuple(first) and result.corrections[0].before != result.corrections[0].after


def test_unrecoverable_owner_withdraws_only_its_dependents(tmp_path, monkeypatch, baseline):
    invoke, verify = Adapters.invoke, Adapters.verify

    def broken(self, stage, values, **options):
        value = invoke(self, stage, values, **options)
        if stage == "presentation":
            value["slides"][0]["title"] = "Unsupported"
        return value

    seen = []

    def lenient(self, stage, value, values):
        if stage == "presentation" and not seen:
            seen.append(1)
            return None
        return verify(self, stage, value, values)

    monkeypatch.setattr(Adapters, "invoke", broken)
    monkeypatch.setattr(Adapters, "verify", lenient)
    monkeypatch.setattr(Adapters, "restore", lambda *_: (_ for _ in ()).throw(ValueError("no safe correction")))
    result = Master(tmp_path).run(ask(category="T05-01"), baseline[1])
    assert result.status == "partial" and result.delivered == ("assessment",)
    assert result.corrections[-1].mechanism == "human_review" and not result.corrections[-1].revalidated
    assert result.stages["presentation"].state == "failed"
    assert all(result.stages[stage].state in {"failed", "blocked"} for stage in ("static", "interactive", "narration"))


def test_damaged_import_keeps_its_valid_decisions(tmp_path, baseline):
    master, inputs, good = baseline
    package = Inputs(pdf=inputs.pdf, selection=load(master, good, "selection"), instruction=load(master, good, "instruction"))
    # Imports bind to one extraction. A second extraction has another timestamp, so supply the same package.
    from src.core.schemas import IntermediateJSONPackage
    source = IntermediateJSONPackage.model_validate(load(master, good, "source")["package"])
    damaged = json.loads(json.dumps(package.instruction))
    damaged["units"][3]["points"][0]["lines"] = ["Use 70 mbar."]
    result = Master(tmp_path).run(ask(("static",)), Inputs(package=source, pdf=inputs.pdf, selection=package.selection,
                                                           instruction=damaged))
    assert result.status == "verified" and result.stages["instruction"].reuse == "verified_import"
    assert result.corrections[0].scope == (damaged["units"][3]["points"][0]["requirement_id"],)


def test_failed_branch_leaves_independent_outputs_available(tmp_path, monkeypatch):
    invoke = Adapters.invoke

    def fail(self, stage, values, **options):
        if stage == "presentation":
            raise RuntimeError("branch failure")
        return invoke(self, stage, values, **options)

    monkeypatch.setattr(Adapters, "invoke", fail)
    result = Master(tmp_path).run(ask(category="T05-01"), Inputs(pdf=pdf("glovebox-operation")))
    assert result.status == "partial" and result.delivered == ("assessment",)
    assert all(result.stages[stage].state == "blocked" for stage in ("static", "interactive", "narration"))


# Regeneration, audio and separation -----------------------------------------------------------------------------------
def test_narration_edit_regenerates_one_script_and_one_clip(tmp_path, monkeypatch):
    from src.voice_generator.src.voice_engine.providers.base import SynthesizedAudio
    from src.voice_generator.src.voice_engine.shadow_audio import AudioOptions, synthesize_shadow
    from src.voice_generator.src.voice_engine.shadow_narration import Lesson, NarrationOptions, certified_options

    class Voice:
        provider_id, default_voice, license_spdx, calls = "piper_tts", f"voice-{uuid4().hex[:8]}", "test", []

        def synthesize(self, text, **_):
            self.calls.append(text)
            return SynthesizedAudio(pcm_int16=b"\x01\0" * 2400, sample_rate_hz=24000, duration_ms=100, voice_id=self.default_voice)

    voice = Voice()
    monkeypatch.setattr(adapters, "synthesize_shadow", lambda narration, audio: synthesize_shadow(narration, audio, provider=voice))
    model, master, inputs = ScriptedModel(), Master(tmp_path), Inputs(pdf=pdf("glovebox-operation"))
    options = dict(ai=AGENTS, audio=AudioOptions())
    first = master.run(ask(("narration", "audio"), **options), inputs, access=model.access())
    assert first.status == "verified"
    script, sent, clips = load(master, first, "narration"), len(model.sent), len(voice.calls)
    lesson = Lesson.model_validate(script["lesson"])
    slide, wording = next((slide.id, text) for slide, row in zip(lesson.slides, script["segments"], strict=True)
                          for text in certified_options(slide, include_notice=slide.number == 1).values() if text != row["text"])
    second = master.run(ask(("narration", "audio"), reuse=first.id, narration=NarrationOptions(edits={slide: wording}), **options),
                        inputs, access=model.access())
    changed = load(master, second, "narration")
    assert second.status == "verified" and len(model.sent) == sent  # Unchanged scripts are not sent to a model again.
    assert [a["slide_id"] for a, b in zip(script["segments"], changed["segments"], strict=True) if a["text"] != b["text"]] == [slide]
    assert len(voice.calls) == clips + 1
    assert all(second.stages[stage].reuse == "compatible_execution" for stage in ("source", "selection", "instruction", "presentation"))
    audio = load(master, second, "audio")
    assert b64decode(audio["combined"]["wav"])[:4] == b"RIFF" and audio["status"] == "DRAFT_REVIEW_ONLY"


def test_pressure_limits_are_recognised_listed_and_spoken(baseline):
    """The extractor and the voice must know the same units as the grounding gate."""
    master, _, run = baseline
    rows = [row for module in load(master, run, "source")["package"]["modules"] for row in module["requirements"]]
    assert next(row for row in rows if "between" in row["statement"])["verbatim_limits"] == ["2.0 mbar", "5.0 mbar", "at least 15 minutes"]
    assert "Exact limits: 5.0 mbar" in load(master, run, "static")["prompt"].replace("**", "")
    spoken = next(row for row in load(master, run, "narration")["segments"] if "between" in row["text"])["spoken"]
    assert "between two point zero millibars and five point zero millibars" in spoken


def test_questions_are_answerable_without_internal_references(baseline):
    master, _, run = baseline
    quiz = load(master, run, "assessment")
    stems = [row["question"] for row in quiz["learner_quiz"]["items"]]
    assert len(set(stems)) == len(stems) and not any(re.search(r"M0\d-REQ|item Q\d|State the SOP requirement", row) for row in stems)
    steps = [(row["question"], key["correct_answers"][0]) for row, key in
             zip(quiz["learner_quiz"]["items"], quiz["answer_key"]["items"], strict=True)
             if row["question"].startswith("Complete this statement from section 4.0")]
    assert len(steps) == 4
    for stem, answer in steps:  # Each step shows its own opening words, never the full answer.
        opening = re.search("\u201c(.+) \u2026\u201d", stem)[1]
        assert answer.startswith(opening) and len(opening) < len(answer)
    for stem in stems:  # A blank inside "2.0 mbar and 5.0 mbar" would test half of a range.
        assert not re.search(r"_____ (?:and|to) \d|\d \S+ (?:and|to) _____", stem)


def test_outputs_stay_separate_and_unreleased(baseline):
    master, _, run = baseline
    prompt, interactive, quiz = (load(master, run, stage) for stage in ("static", "interactive", "assessment"))
    learner = json.dumps(quiz["learner_quiz"], ensure_ascii=False)
    assert "correct_answers" not in learner and "explanation" not in learner and quiz["status"] == "DRAFT_REVIEW_ONLY"
    for row in quiz["quiz_package"]["questions"]:
        assert row["question"] not in prompt["prompt"] + interactive["prompt"]
    assert "INTERNAL REVIEW / SHADOW EVALUATION" in prompt["prompt"] and run.release_blockers
    assert not re.search(r"\?\s*$", prompt["prompt"] + interactive["prompt"], re.M)


def test_workspaces_and_credentials_stay_isolated(tmp_path):
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
    one, two, inputs = Master(tmp_path / "one"), Master(tmp_path / "two"), Inputs(package=signed())
    model = ScriptedModel()
    access = ProviderAccess(Settings(_env_file=None, llm_api_key="sk-secret-value", llm_base_url="https://offline.invalid/v1"),
                            httpx.MockTransport(model))
    options = dict(ai=AGENTS[1:], assessment_scope="sop_knowledge")
    first = one.run(ask(**options), inputs, access=access)
    other = two.run(ask(reuse=first.id, **options), inputs, access=access)
    assert first.status == other.status == "verified" and other.stages["selection"].reuse is None
    stored = b"".join(path.read_bytes() for path in tmp_path.rglob("*") if path.is_file() and path.suffix == ".json")
    assert b"sk-secret-value" not in stored


def test_budget_for_corrections_is_bounded(tmp_path, monkeypatch):
    invoke = Adapters.invoke

    def corrupt(self, stage, values, **options):
        value = invoke(self, stage, values, **options)
        if stage == "static":
            value["prompt"] = "tampered"
        return value

    monkeypatch.setattr(Adapters, "invoke", corrupt)
    result = Master(tmp_path).run(ask(("static", "assessment"), category="T05-01", budget=ResourceBudget(correction_attempts=0)),
                                  Inputs(pdf=pdf("glovebox-operation")))
    assert result.status == "partial" and result.delivered == ("assessment",) and result.usage.correction_attempts == 0
