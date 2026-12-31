"""Exercise revised plans, candidate decisions, and receipt-bound narration."""

from pptx import Presentation
import pytest
from threading import Event
from time import perf_counter

from src.voice_generator.src.core.config import Settings
from src.voice_generator.src.voice_engine import presentation as p
from src.voice_generator.src.voice_engine import narrator
from src.voice_generator.src.voice_engine.narration_repair import Candidate, RepairIssue, comparison_findings, source_relationships
from src.voice_generator.src.voice_engine.presenter import SemanticReview, verify_fact_coverage
from tests.benchmarks.presenter_phase5 import panels, table, text
from tests.test_generic_presenter_narration_phase3 import _flowchart
from tests.test_semantic_teaching_plan_phase3 import prepared, source_for
from tests.test_powerpoint_voice import presenter_draft


@pytest.mark.parametrize("one_paragraph", [True, False])
def test_exact_trigger_and_responses_leave_independent_actions_out(one_paragraph):
    deck = Presentation()
    clauses = (
        "Keep reservoir pressure at or below 46 kPa.",
        "Maintain temperature between 14 and 22 degrees Celsius.",
        "Record the instrument identifier before transfer.",
        "If the limit is exceeded, stop the run and notify the observatory supervisor.",
    )
    text(deck, "Instrument controls", *((' '.join(clauses),) if one_paragraph else clauses))
    preview = prepared(source_for(deck))
    plan = preview.plan.writing_plan
    relation, = [item for item in plan.relationships if item.kind == "conditional_outcome"]
    assert relation.explanation == clauses[-1]
    assert [member.role for member in relation.members] == ["condition", "response", "response"]
    source = next(item.text for item in preview.evidence if item.evidence_id == relation.evidence_ids[0])
    assert [source[member.start:member.end] for member in relation.members] == [
        "If the limit is exceeded", "stop the run", "notify the observatory supervisor.",
    ]
    assert any("notify the observatory supervisor" in point.teaching_point for point in plan.teaching_points)


@pytest.mark.parametrize("in_panels", [True, False])
def test_numeric_goal_binds_comparable_periods_and_excludes_unrelated_metrics(in_panels):
    deck = Presentation()
    observations = ("The spring advertising budget was $4,100.", "The summer advertising budget was $5,200.",
                    "The summer operating reserve was $3,000.")
    if in_panels:
        panels(deck, "Financial comparison", [("Recent", list(observations[1:])), ("Prior", [observations[0]])])
    else:
        text(deck, "Financial comparison", " ".join(observations))
    plan = prepared(source_for(deck)).plan.writing_plan
    comparison, = [item for item in plan.relationships if item.kind == "value_comparison"]
    assert comparison.subject == "advertising budget"
    assert {(item.period, item.value) for item in comparison.observations} == {("spring", "$4,100"), ("summer", "$5,200")}
    assert comparison.direction == ("lower" if comparison.observations[-1].period == "spring" else "higher")
    assert {member.role for member in comparison.members} == {"observation"}


def test_checkout_decision_points_expose_native_outcomes_as_teaching_points():
    deck = Presentation()
    _flowchart(deck)
    plan = prepared(source_for(deck)).plan.writing_plan
    outgoing = [item for item in plan.relationships if item.kind == "native_connection"]
    assert len(outgoing) == 2
    assert all(item.members and "connector" not in item.explanation.casefold() for item in outgoing)
    assert any("Complete" in item.explanation and "File the request" in item.explanation for item in outgoing)
    assert any("Incomplete" in item.explanation and "Return the request" in item.explanation for item in outgoing)


SETTINGS = Settings(_env_file=None, llm_api_key="fixture")
CAPTURE = p.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True, include_rejected_draft=True)
FIRST = "The design desk hands out orange badges."
SECOND = "The public desk hands out silver badges."


def _prepared(monkeypatch, provider, source=None, options=CAPTURE):
    if source is None:
        deck = Presentation()
        text(deck, "Studio badge desks", "Orange badges are issued by the design desk.",
             "Silver badges are issued by the public desk.")
        source = source_for(deck)
    monkeypatch.setattr(p, "request_narration_json", provider)
    slide, = p.preview_presentation(source, options, SETTINGS).slides
    return source, slide


def _proof(payload, schema):
    aliases = list(payload["script_passages"])
    return schema(findings=[], coverage=[{"fact_id": fact["fact_id"], "excerpts": [aliases[index]]}
                                       for index, fact in enumerate(payload["evidence"])])


def test_paraphrased_tail_is_removed_locally_and_reverified(monkeypatch):
    raw = f"{FIRST} {SECOND} The orange cards come from design and the silver cards come from the public desk."
    trace = []

    def provider(settings, prompt, payload, schema):
        trace.append((schema, payload))
        if schema is p.PresenterDraft:
            return presenter_draft(payload, raw)
        if schema is SemanticReview:
            return _proof(payload, schema)
        if len(payload["script_passages"]) == 3:
            return schema(findings=["S3 repeats the distinct badge duties already stated in S1 and S2."], details=[{
                "kind": "repetition", "problem": "The ending repeats both earlier assignments.",
                "objective": "End after the second badge assignment.", "passage_ids": [payload["candidate_passage_ids"]["S3"]],
            }])
        return schema(findings=[])

    source, slide = _prepared(monkeypatch, provider)
    rejected, selected = slide.draft_attempts
    assert slide.script == f"{FIRST} {SECOND}" and slide.narration_status == "ready"
    assert [kind for kind, _ in trace] == [p.PresenterDraft, SemanticReview, p.PresenterQualityReview,
                                         SemanticReview, p.PresenterQualityReview]
    assert slide.diagnostics.local_repair_attempts == slide.diagnostics.generation_attempts == 1
    assert selected.candidate_id == slide.diagnostics.selected_candidate_id != rejected.candidate_id
    assert rejected.findings[0].kind == "repetition" and selected.speech_verified
    assert all(all(slot.startswith(selected.candidate_id + ":") for slot in ids) for ids in selected.coverage.values())
    receipt = p._open_review(source, source.slides[0], "", slide.instructor_review)
    assert receipt.full_spoken_script == slide.script and receipt.script_spoken == slide.plan.script_spoken


def test_first_verified_draft_stays_selected_and_style_preference_uses_no_retry(monkeypatch):
    calls = []

    def provider(settings, prompt, payload, schema):
        calls.append(schema)
        if schema is p.PresenterDraft:
            assert calls.count(p.PresenterDraft) == 1
            return presenter_draft(payload, f"{FIRST} {SECOND}")
        if schema is SemanticReview:
            return _proof(payload, schema)
        return schema(findings=[], details=[{"kind": "style", "problem": "Another verb is possible.",
                                            "objective": "Optional word choice.", "passage_ids": ["S1"]}])

    _, slide = _prepared(monkeypatch, provider)
    assert calls == [p.PresenterDraft, SemanticReview, p.PresenterQualityReview]
    assert slide.diagnostics.selection_reason == "first_verified" and slide.narration_status == "ready"
    assert slide.draft_attempts[0].findings[0].severity == "preference"


def test_targeted_edit_preserves_other_passages_and_uses_new_citation_namespace(monkeypatch):
    raw = f"{FIRST} Silver ones come from over there."
    old_ids = {}

    def provider(settings, prompt, payload, schema):
        if schema is p.PresenterDraft:
            if not payload.get("rejected_draft"):
                return presenter_draft(payload, raw)
            assert payload["target_passages"] == {old_ids["S2"]: "Silver ones come from over there."}
            return presenter_draft(payload, SECOND).model_copy(update={"passage_edits": {old_ids["S2"]: f"{FIRST} {SECOND}"}})
        if schema is SemanticReview:
            return _proof(payload, schema)
        if payload["script"] == raw:
            old_ids.update(payload["candidate_passage_ids"])
            return schema(findings=["S2 does not identify the public desk."], details=[{
                "kind": "unclear_reference", "problem": "The second desk is unnamed.", "objective": "Name the public desk.",
                "passage_ids": [old_ids["S2"]],
            }])
        assert payload["candidate_passage_ids"]["S1"] != old_ids["S1"]
        return schema(findings=[])

    _, slide = _prepared(monkeypatch, provider)
    assert slide.script == f"{FIRST} {SECOND}" and slide.narration_status == "ready"
    assert all(item not in old_ids.values() for ids in slide.draft_attempts[-1].coverage.values() for item in ids)


def test_repeated_unverified_draft_never_reuses_review(monkeypatch):
    calls = []

    def provider(settings, prompt, payload, schema):
        calls.append(schema)
        if schema is p.PresenterDraft:
            return presenter_draft(payload, f"{FIRST} {SECOND}")
        if schema is SemanticReview:
            return _proof(payload, schema)
        return schema(findings=["S2 remains too unclear for delivery."])

    _, slide = _prepared(monkeypatch, provider)
    assert calls == [p.PresenterDraft, SemanticReview, p.PresenterQualityReview, p.PresenterDraft]
    assert slide.narration_status == "needs_attention" and slide.instructor_review is None
    assert slide.diagnostics.selection_reason == "retained_best_unverified"
    assert slide.draft_attempts[-1].findings[-1].kind == "duplicate_candidate"


@pytest.mark.parametrize(("script", "problem"), [
    ("The spring advertising budget was $4,100. The summer advertising budget was $5,200.", "missing_comparison"),
    ("The summer advertising budget was lower at $5,200, compared with $4,100 in spring.", "comparison_direction"),
    ("The summer advertising budget was higher at $4,100, compared with $5,200 in spring.", "comparison_association"),
    ("The summer advertising budget was higher at $5,200, compared with $4,100 in spring.", None),
])
def test_budget_comparison_rejects_flat_or_wrong_explanations(script, problem):
    deck = Presentation()
    text(deck, "Budget comparison", "The spring advertising budget was $4,100. The summer advertising budget was $5,200.")
    plan = prepared(source_for(deck)).plan.writing_plan
    if problem:
        with pytest.raises(RepairIssue) as caught:
            comparison_findings(Candidate.create(1, script), plan.relationships, delivery=True)
        assert caught.value.kind == problem
    else:
        comparison_findings(Candidate.create(1, script), plan.relationships, delivery=True)


def test_native_comparison_uses_row_and_native_periods():
    deck = Presentation()
    table(deck, "Receipts comparison", [("Metric", "Q1", "Q2"), ("Shop receipts", "$1200", "$1500")])
    plan = prepared(source_for(deck)).plan.writing_plan
    goal, = [item for item in plan.relationships if item.kind == "value_comparison"]
    assert goal.subject == "Shop receipts" and goal.direction == "higher"
    comparison_findings(Candidate.create(1, "Shop receipts rose from $1200 in Q1 to $1500 in Q2."), [goal], delivery=True)


@pytest.mark.parametrize(("phrases", "script", "problem"), [
    (("Inspect the sensor.", "Record the serial number."),
     "Inspect the sensor. Then record the serial number.", "unsupported_sequence"),
    (("1. Inspect the sensor.", "2. Record the serial number."),
     "Inspect the sensor. Then record the serial number.", None),
    (("Guide: Check the visitor roster.", "Monitor: Record display interruptions."),
     "The guide checks the visitor roster. Next, the monitor records display interruptions.", "unsupported_sequence"),
    (("Use the Visitor Checklist when reviewing tours.", "The Gate Register records who wants a tour."),
     "Use the Visitor Checklist when reviewing tours. Use the Gate Register to record who wants a tour.", "changed_obligation"),
    (("Keep chamber pressure below 30 kPa. Maintain temperature at or below 20 degrees Celsius. "
      "Record the date. If the limit is exceeded, stop the run and notify the duty lead.",),
     "Keep chamber pressure below 30 kPa. Maintain temperature at or below 20 degrees Celsius. "
     "Record the date. If the temperature limit is exceeded, stop the run and notify the duty lead.", "changed_condition"),
    (("Observe the display while the operator records the result.",),
     "While the operator records the result, observe the display.", None),
])
def test_ordinary_actions_preserve_force_and_relationships(phrases, script, problem):
    deck = Presentation()
    text(deck, "Observatory duties", *phrases)
    source = source_for(deck)
    plan = prepared(source).plan.writing_plan
    facts = [fact for fact in p.classify_presenter_sources(source.slides[0], "") if fact.role == "instruction"]
    candidate = Candidate.create(1, script)
    citations = [{"fact_id": fact.fact_id,
                  "excerpts": [candidate.passages[index]] if len(facts) > 1 else list(candidate.passages)}
                 for index, fact in enumerate(facts)]
    review = SemanticReview(findings=[], coverage=citations)
    if problem:
        with pytest.raises(RepairIssue) as caught:
            source_relationships(facts, candidate, review, plan.relationships, plan.claims)
        assert caught.value.kind == problem
    else:
        source_relationships(facts, candidate, review, plan.relationships, plan.claims)


def test_shared_table_keeps_distinct_timing_and_rejects_changed_condition():
    deck = Presentation()
    table(deck, "Equipment checks", [("Item", "Requirement", "Condition"), ("Field cart", "Inspect wheels", "Before use"),
                                     ("Tool trolley", "Inspect wheels", "Before use"), ("Bench scale", "Verify calibration", "Each Monday"),
                                     ("Storage rack", "Reconcile count", "At shift end")])
    source = source_for(deck)
    plan = prepared(source).plan.writing_plan
    shared, = [item for item in plan.relationships if item.kind == "shared_requirement"]
    assert len(shared.members) == 2 and "Before use" in shared.explanation
    facts = [fact for fact in p.classify_presenter_sources(source.slides[0], "") if fact.role == "instruction"]
    good = ("Inspect the wheels of the Field cart and the Tool trolley before use.",
            "Verify calibration of the Bench scale each Monday.", "Reconcile the count for the Storage rack at shift end.")

    def check(parts):
        verify_fact_coverage(facts, " ".join(parts), SemanticReview(findings=[], coverage=[
            {"fact_id": fact.fact_id, "excerpts": [parts[index]]} for fact, index in zip(facts, (0, 0, 1, 2), strict=True)
        ]))

    check(good)
    with pytest.raises(p.VoiceGateError, match="time relationship was lost"):
        check((good[0].replace("before", "after"), *good[1:]))


def test_cancelled_slide_never_starts_another_provider_call_or_emits_a_script(monkeypatch):
    deck = Presentation()
    text(deck, "Badge access", "Orange badges are issued by the design desk.")
    text(deck, "Badge return", "The public desk receives used badges.")
    cancellation = Event()
    called = []

    def provider(settings, prompt, payload, schema):
        called.append(schema)
        cancellation.set()
        return presenter_draft(payload, FIRST)

    monkeypatch.setattr(p, "request_narration_json", provider)
    assert list(p.iter_presentation_preview(source_for(deck), CAPTURE, SETTINGS, cancellation=cancellation)) == []
    assert called == [p.PresenterDraft]


def test_foreign_candidate_patch_cannot_enter_source_review(monkeypatch):
    reviews = []

    def provider(settings, prompt, payload, schema):
        if schema is p.PresenterDraft:
            if not payload.get("rejected_draft"):
                return presenter_draft(payload, f"{FIRST} {SECOND}")
            return presenter_draft(payload, SECOND).model_copy(update={"passage_edits": {"C9-ffffffffffff:S2": SECOND}})
        if schema is SemanticReview:
            reviews.append(payload["candidate_id"])
            return _proof(payload, schema)
        return schema(findings=["S2 needs a clearer reference."], details=[{
            "kind": "unclear_reference", "problem": "S2 needs a clearer reference.", "objective": "Identify the badge.",
            "passage_ids": ["S2"],
        }])

    _, slide = _prepared(monkeypatch, provider)
    assert len(reviews) == 1 and not slide.instructor_review
    assert slide.draft_attempts[-1].rejections[-1].code == "INVALID_STRUCTURED_RESPONSE"


def test_transport_budget_counts_actual_retry_requests(monkeypatch):
    import httpx

    calls = []

    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("fixture", request=request)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": '{"findings":[]}'}}]})

    def transport(**kwargs):
        return httpx.Client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr("openai.DefaultHttpxClient", transport)
    attempts = []
    token = narrator.narration_http_budget.set((perf_counter() + 240, attempts))
    try:
        assert narrator.request_narration_json(SETTINGS, "Synthetic test", {}, p.PresenterQualityReview).findings == []
    finally:
        narrator.narration_http_budget.reset(token)
    assert len(calls) == len(attempts) == 2


def test_exact_actions_repair_overbroad_sequence_citations_without_a_model_call(monkeypatch):
    deck = Presentation()
    text(deck, "Kit intake", "1. Confirm the label.", "2. Record the serial number.", "3. Send the record to the reviewer.")
    script = "First, confirm the label. Then record the serial number. Finally, send the record to the reviewer."
    calls = []

    def provider(settings, prompt, payload, schema):
        calls.append(schema)
        if schema is p.PresenterDraft:
            return presenter_draft(payload, script)
        if schema is SemanticReview:
            return schema(findings=[], coverage=[{"fact_id": fact["fact_id"], "excerpts": ["S1", "S2", "S3"]}
                                                  for fact in payload["evidence"]])
        return schema(findings=[])

    _, slide = _prepared(monkeypatch, provider, source_for(deck))
    assert slide.narration_status == "ready" and slide.script == script
    assert slide.diagnostics.citation_repairs == 1
    assert calls == [p.PresenterDraft, SemanticReview, p.PresenterQualityReview]
    assert all(len(excerpts) == 1 for excerpts in slide.draft_attempts[0].coverage.values())


def test_scoped_exclusion_phrase_is_an_equivalent_fact():
    source = p.PresenterFact(fact_id="scope", text="Device returns are excluded.", kind="text")
    script = "The process covers billing requests, but not device returns."
    verify_fact_coverage([source], script, SemanticReview(findings=[], coverage=[{"fact_id": "scope", "excerpts": [script]}]))


def test_table_preamble_cannot_invent_a_same_sentence_sequence():
    deck = Presentation()
    table(deck, "Tool checks", [("Item", "Action", "Condition"), ("Travel case", "Inspect the lock", "Before use"),
                                 ("Gauge", "Verify calibration", "Each Monday")])
    source = source_for(deck)
    plan = prepared(source).plan.writing_plan
    facts = p.classify_presenter_sources(source.slides[0], "")
    inspect = "Inspect the Travel case lock before use."
    verify = "Verify Gauge calibration each Monday."
    candidate = Candidate.create(1, f"Identify the tool first, then match it to its control. {inspect} {verify}")
    review = SemanticReview(findings=[], coverage=[{"fact_id": fact.fact_id, "excerpts": [passage]}
                                                   for fact, passage in zip(facts, (inspect, verify), strict=True)])
    with pytest.raises(RepairIssue, match="action sequence"):
        source_relationships(facts, candidate, review, plan.relationships, plan.claims)
    source_relationships(facts, Candidate.create(2, f"{inspect} {verify}"), review, plan.relationships, plan.claims)


def test_combined_source_findings_repair_both_sides_of_a_moved_qualifier(monkeypatch):
    deck = Presentation()
    text(deck, "Cooler controls", "Keep chamber pressure below 20 kPa. Record the crate identifier before transfer. Review the checklist.")
    raw = "Before transfer, keep chamber pressure below 20 kPa. Record the crate identifier. Review the checklist."
    fixed = "Keep chamber pressure below 20 kPa. Record the crate identifier before transfer. Review the checklist."
    complete = {}

    def provider(settings, prompt, payload, schema):
        if schema is p.PresenterDraft:
            if not payload.get("rejected_draft"):
                return presenter_draft(payload, raw)
            assert set(payload["target_passages"]) == {complete["S1"], complete["S2"]}
            response = presenter_draft(payload, fixed)
            return response.model_copy(update={"passage_edits": {
                complete["S1"]: "Keep chamber pressure below 20 kPa.",
                complete["S2"]: "Record the crate identifier before transfer.",
            }})
        if schema is SemanticReview:
            if payload["script"] == raw:
                complete.update(payload["candidate_passage_ids"])
                return schema(findings=["S1 adds before-transfer timing to the pressure limit.", "S2 omits that timing."],
                              details=[{"kind": "missing_claim", "problem": "S2 omitted the timing.",
                                        "objective": "Restore the timing on the recording duty.", "passage_ids": [complete["S2"]]}])
            return schema(findings=[], coverage=[{"fact_id": payload["evidence"][0]["fact_id"], "excerpts": ["S1", "S2", "S3"]}])
        return schema(findings=[])

    _, slide = _prepared(monkeypatch, provider, source_for(deck))
    assert slide.narration_status == "ready" and slide.script == fixed
    assert set(slide.draft_attempts[0].findings[0].passage_ids) == {complete["S1"], complete["S2"]}
