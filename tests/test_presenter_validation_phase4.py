"""Independent presenter accuracy, delivery, retry and approval checks."""

import pytest

from src.voice_generator.src.core.config import Settings
from src.voice_generator.src.voice_engine import presentation as p
from src.voice_generator.src.voice_engine.api import get_settings, workbench_voice_app
from src.voice_generator.src.voice_engine.presenter import PresenterQualityReview, SemanticReview, verify_fact_coverage
from tests.test_powerpoint_voice import _post, voice_client, voice_presentation_fixture


@pytest.mark.parametrize(("source", "changed", "feedback"), [
    ("Keep the mixture below 8 grams.", "Keep the mixture below 8 kilograms.", "measurement"),
    ("Keep the pressure below 9 bar.", "Keep the pressure below 8 bar.", "measurement"),
    ("Keep the pressure below 9 bar.", "Keep the pressure at least 9 bar.", "comparison"),
    ("File the report by 10:30.", "File the report by 10:03.", "clock time"),
    ("If the lock engages, sign the record.", "Sign the record.", "condition"),
    ("Notify the service lead if the case is open.", "If the case is open, inform the shift lead.", "recipient"),
    ("Isolate the outlet unless the latch is closed.", "Isolate the outlet if the latch is closed.", "exception"),
    ("If the latch is not closed, isolate the outlet.", "If the latch is closed, isolate the outlet.", "reversed"),
    ("Notify the curator and the supervisor.", "Notify the curator or the supervisor.", "AND/OR"),
    ("Inspect the outlet and sign the release form.", "Inspect the outlet.", "omitted"),
    ("The Site Lead must sign the release form.", "The Depot Lead must sign the release form.", "role"),
    ("Use the Intake Log to record each return.", "Record each return in the Dispatch Log.", "record"),
])
def test_local_accuracy_rejects_material_changes_with_cooperative_review(source, changed, feedback):
    fact = p.PresenterFact(fact_id="control", text=source, kind="text")
    review = SemanticReview(findings=[], coverage=[{"fact_id": fact.fact_id, "excerpts": [changed]}])
    with pytest.raises(p.VoiceGateError, match=feedback):
        verify_fact_coverage([fact], changed, review)


@pytest.mark.parametrize(("source", "spoken", "passages", "kind"), [
    ("Notify the service lead if the case is open.", "If the case is open, the service lead must be notified.",
     ["If the case is open, the service lead must be notified."], "text"),
    ("Isolate the outlet unless the latch is closed.", "If the latch is not closed, isolate the outlet.",
     ["If the latch is not closed, isolate the outlet."], "text"),
    ("Do not open an occupied case without supervisor approval.", "Only with supervisor approval may you open an occupied case.",
     ["Only with supervisor approval may you open an occupied case."], "text"),
    ("File the report by 13:30.", "The report is due by 1:30 p.m.", ["The report is due by 1:30 p.m."], "text"),
    ("Cabinet: Cedar; Clearance: 20 millimeters; Required action: Sign the intake form.",
     "For the Cedar cabinet, keep twenty millimeters of clearance and sign the intake form.",
     ["For the Cedar cabinet, keep twenty millimeters of clearance and sign the intake form."], "table"),
    ("Before you close the meeting, record each open issue. If the owner is absent, notify the coordinator.",
     "Record each open issue before ending the meeting. Notify the coordinator if the owner is absent.",
     ["Notify the coordinator if the owner is absent.", "Record each open issue before ending the meeting."], "text"),
])
def test_equivalent_rewrites_preserve_accuracy(source, spoken, passages, kind):
    fact = p.PresenterFact(fact_id="control", text=source, kind=kind)
    review = SemanticReview(findings=[], coverage=[{"fact_id": fact.fact_id, "excerpts": passages}])
    verify_fact_coverage([fact], spoken, review)


@pytest.mark.parametrize(("script", "message"), [
    ("Each row shows a different storage category. Cedar uses cabinet A.", "stock opening"),
    ("Storage: Cabinet A. Storage: Cabinet B. Storage: Cabinet C.", "column label"),
    ("The cabinet is ready. The cabinet is ready.", "repeated sentences"),
    ("Details are pending review. The cabinet is ready.", "system placeholders"),
    ("If the color marker is visible " + "and the unit remains in the display case " * 5 + "record the change.", "shorter spoken clauses"),
])
def test_spoken_quality_checks_separate_delivery_defects(script, message):
    table = p.PresenterFact(fact_id="row", kind="table", text="Cedar; Cabinet A")
    with pytest.raises(p.PresenterDeliveryError, match=message):
        p._check_presenter_delivery(script, script, [table])


def _deck():
    slide = p.PresentationSlide(slide_number=1, title="Gallery intake", evidence=[
        p.SlideEvidence(evidence_id="approval", kind="text", text="Display classifications are temporary or permanent."),
        p.SlideEvidence(evidence_id="record", kind="text", text="The curator approves the application before filing the record."),
    ], audit_references=[])
    return p.PresentationSource(filename="intake.pptx", source_sha256="a" * 64, slides=[slide],
                                dimensions=p.SlideDimensions(width_emu=100, height_emu=100))


def test_scope_repair_receives_the_source_fact_and_cited_passage(monkeypatch):
    source = _deck()
    slide, = source.slides
    slide.evidence = [p.SlideEvidence(evidence_id="scope", kind="text",
                                     text="Gallery installation is excluded from this procedure.")]
    rejected = "This procedure covers gallery installation."
    repaired = "Exclude gallery installation from this procedure."
    drafts = []

    def model(settings, instructions, payload, response_model):
        if response_model is p.PresenterDraft:
            drafts.append(payload)
            if len(drafts) == 2:
                assert payload["affected_facts"] == [{"fact_id": "scope", "source": slide.evidence[0].text,
                                                      "cited_passages": [rejected]}]
                assert "Repair the specific discrepancy" in instructions
            return response_model(spoken_explanation=repaired if len(drafts) == 2 else rejected, teaching_plan={
                "learning_objective": "Explain the scope", "groups": [{"teaching_point": "Scope", "evidence_ids": ["scope"]}],
            })
        if response_model is PresenterQualityReview:
            assert payload["script"] == repaired
            return response_model(findings=[])
        return response_model(findings=[], coverage=[{"fact_id": "scope", "excerpts": ["S1"]}])

    monkeypatch.setattr(p, "request_narration_json", model)
    options = p.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True, slide_number=1,
                                          single_slide_review=True, include_rejected_draft=True)
    result, = p.preview_presentation(source, options, Settings(_env_file=None, llm_api_key="fixture")).slides
    assert result.script == repaired and result.instructor_review and result.ai_status == "written"
    assert result.draft_attempts[0].accuracy_status == "FAILED"


def test_kpi_movements_are_distinct_from_operating_ranges():
    assert p.measurements("Completion rose from 84% to 91%.") == p.measurements("Completion was 84% and then 91%.")
    assert p.measurements("Completion rose from 91% to 84%.") != p.measurements("Completion was 84% and then 91%.")
    assert p.measurements("Keep humidity from 84% to 91%.") != p.measurements("Completion was 84% and then 91%.")
    assert p.instruction_values("84% in quarter one and 91% in quarter two.") == p.instruction_values("84% and 91%.")


@pytest.mark.parametrize("exhaust", [False, True])
def test_accuracy_and_delivery_results_remain_distinct_across_retries(monkeypatch, exhaust):
    supported = "Display classifications are temporary or permanent. After the curator approves the application, file the record."
    invented = f"{supported} An online booking is also mandatory."
    improved = "Use the temporary or permanent classification for the display. File the record after the curator approves the application."
    requests = []

    def model(settings, instructions, payload, response_model):
        requests.append((response_model, payload))
        if response_model is p.PresenterDraft:
            attempt = sum(kind is p.PresenterDraft for kind, _ in requests)
            if attempt == 2:
                assert payload["review_stage"] == "presenter_quality" and "passed source accuracy" in instructions
                assert "rework the affected passages" in instructions.lower()
                assert payload["retry_history"][0]["feedback"].endswith("S1 and S2 need a spoken link.")
                assert {item["fact_id"] for item in payload["last_verified_coverage"]} == {"approval", "record"}
                assert payload["last_verified_draft"] is None
                assert payload["rejected_draft"]["teaching_plan"]["groups"]
                assert payload["evidence"] and payload["content_structure"] and payload["writing_plan"]
            if attempt == 3:
                assert payload["review_stage"] == "source_review" and "online booking" in payload["review_feedback"]
                assert [item["stage"] for item in payload["retry_history"]] == ["presenter_quality", "source_review"]
                assert payload["retry_history"][0]["feedback"].endswith("S1 and S2 need a spoken link.")
                assert {item["fact_id"] for item in payload["last_verified_coverage"]} == {"approval", "record"}
                assert payload["last_verified_draft"]["spoken_explanation"] == supported
            script = (supported, invented, invented if exhaust else improved)[attempt - 1]
            return response_model(spoken_explanation=script, teaching_plan={"learning_objective": "Classify and file applications", "groups": [
                {"teaching_point": "Classify the display", "evidence_ids": ["approval"]},
                {"teaching_point": "Keep the approval with the record", "evidence_ids": ["record"]},
            ]})
        if response_model is PresenterQualityReview:
            assert "coverage" not in payload and "evidence" not in payload
            assert payload["content_structure"] and "word count or duration alone" in instructions
            return response_model(findings=["S1 and S2 need a spoken link."] if payload["script"] == supported else [])
        assert "teaching_plan" not in payload and "writing_plan" not in payload
        if "online booking" in payload["script"]:
            return response_model(findings=["S3 adds unsupported online booking; remove it."], coverage=[])
        return response_model(findings=[], coverage=[{"fact_id": "approval", "excerpts": ["S1"]},
                                                     {"fact_id": "record", "excerpts": ["S2"]}])

    monkeypatch.setattr(p, "request_narration_json", model)
    options = p.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True, slide_number=1,
                                          single_slide_review=True, include_rejected_draft=True)
    slide, = p.preview_presentation(_deck(), options, Settings(_env_file=None, llm_api_key="fixture")).slides
    first, second, third = slide.draft_attempts
    assert (first.accuracy_status, first.presenter_quality_status) == ("PPTX_GROUNDED_REVIEW_REQUIRED", "FAIL")
    assert (second.accuracy_status, second.presenter_quality_status) == ("FAILED", "REVIEW_REQUIRED")
    assert first.rejections[0].stage == "presenter_quality" and second.rejections[0].stage == "source_review"
    assert slide.diagnostics.generation_attempts == 3
    assert (slide.diagnostics.review_attempts, slide.diagnostics.quality_review_attempts) == ((2, 1) if exhaust else (3, 2))
    if exhaust:
        assert slide.ai_status == "needs_revision" and slide.instructor_review is None
        assert slide.diagnostics.accuracy_status == "PPTX_GROUNDED_REVIEW_REQUIRED"
        assert slide.diagnostics.source_review == "passed" and slide.diagnostics.presenter_quality_status == "FAIL"
        assert slide.diagnostics.review_eligibility == "review_required"
        assert third.original_script == invented and slide.script == supported
        assert third.findings[-1].kind == "duplicate_candidate"
        assert slide.plan.fact_coverage and not slide.plan.presenter_verified
    else:
        assert slide.ai_status == "written" and slide.instructor_review and slide.plan.presenter_verified
        assert (third.accuracy_status, third.presenter_quality_status) == ("PPTX_GROUNDED_REVIEW_REQUIRED", "PASS")
        assert slide.script == improved


def test_complete_quality_feedback_reaches_the_next_draft(monkeypatch):
    feedback = [f"Sentence {index} needs a specific delivery correction and a clearer connection." for index in range(40)]
    attempts = []
    script = "Display classifications are temporary or permanent. After the curator approves the application, file the record."

    def model(settings, instructions, payload, response_model):
        if response_model is p.PresenterDraft:
            attempts.append(payload)
            if len(attempts) == 2:
                assert feedback[-1] in payload["review_feedback"]
                assert feedback[-1] in payload["retry_history"][0]["feedback"]
            wording = script if len(attempts) == 1 else script.replace("After the curator approves the application, file the record.",
                                                                         "File the record after the curator approves the application.")
            return response_model(spoken_explanation=wording, teaching_plan={"learning_objective": "Explain intake", "groups": [
                {"teaching_point": "Classify and file", "evidence_ids": ["approval", "record"]},
            ]})
        if response_model is PresenterQualityReview:
            return response_model(findings=feedback if len(attempts) == 1 else [])
        return response_model(findings=[], coverage=[{"fact_id": "approval", "excerpts": ["S1"]},
                                                     {"fact_id": "record", "excerpts": ["S2"]}])

    monkeypatch.setattr(p, "request_narration_json", model)
    options = p.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True, slide_number=1,
                                          single_slide_review=True, include_rejected_draft=True)
    slide, = p.preview_presentation(_deck(), options, Settings(_env_file=None, llm_api_key="fixture")).slides
    assert slide.ai_status == "written" and feedback[-1] in slide.draft_attempts[0].rejections[0].message


def test_manually_edited_presenter_script_requires_both_gates_and_exact_audio_text(voice_client, monkeypatch):
    deck = voice_presentation_fixture(single_slide=True)
    good = ("Keep the container sealed while you transfer it. Complete the transfer within 30 minutes. "
            "Then enter the temperature in the transfer log.")
    call_types = []

    def model(settings, instructions, payload, response_model):
        call_types.append(response_model)
        if response_model is PresenterQualityReview:
            findings = ["Remove the repeated introduction."] if payload["script"].startswith("The transfer is the topic") else []
            return response_model(findings=findings)
        if "to prevent damage" in payload["script"]:
            return response_model(findings=["S4 invents a purpose absent from the source."])
        excerpts = ["Complete the transfer within 30 minutes", "enter the temperature in the transfer log", "Keep the container sealed"]
        return response_model(findings=[], coverage=[{"fact_id": fact["fact_id"], "excerpts": [excerpt]}
                                                     for fact, excerpt in zip(payload["evidence"], excerpts, strict=True)])

    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_settings, lambda: Settings(_env_file=None, llm_api_key="fixture"))
    monkeypatch.setattr(p, "request_narration_json", model)
    base = {"narration_mode": "llm", "allow_external_llm": True, "slide_number": 1}
    rejected = _post(voice_client, "slide", deck, {**base, "edited_script": f"The transfer is the topic. {good}"})
    assert rejected.status_code == 422 and "Presenter quality" in rejected.text
    assert call_types == [SemanticReview, PresenterQualityReview]
    rejected = _post(voice_client, "slide", deck, {**base, "edited_script": f"{good} Document the incident to prevent damage."})
    assert rejected.status_code == 422 and "Source accuracy" in rejected.text
    accepted = _post(voice_client, "slide", deck, {**base, "edited_script": good})
    assert accepted.is_success, accepted.text
    slide, = accepted.json()["slides"]
    assert slide["diagnostics"]["script_origin"] == "reviewed_edit"
    assert slide["plan"]["presenter_quality_status"] == "PASS"
    synthesis = {"source_sha256": accepted.json()["source_sha256"], "review_confirmed": True, "include_mp3": False,
                 "instructor_reviews": {1: slide["instructor_review"]}, "scripts": {1: good}}
    assert _post(voice_client, "synthesize", deck, synthesis).status_code == 422
    synthesis["narration_mode"] = "llm"
    assert _post(voice_client, "synthesize", deck, {**synthesis, "review_confirmed": False}).status_code == 422
    assert _post(voice_client, "synthesize", deck, {**synthesis, "instructor_reviews": {}}).status_code == 422
    rendered = _post(voice_client, "synthesize", deck, synthesis)
    assert rendered.is_success, rendered.text
    invalid = _post(voice_client, "synthesize", deck, {**synthesis, "scripts": {1: good.replace("sealed", "open")}})
    assert invalid.status_code == 422
    job = rendered.json()
    segment = job["narration_manifest"]["segments"][0]
    endpoint = f"/api/v1/voice/jobs/{job['job_id']}/segments/{segment['segment_id']}/regenerate"
    invalid = voice_client.post(endpoint, json={"new_script": segment["script_raw"].replace("sealed", "open")})
    assert invalid.status_code == 422 and "Review the edited presenter script" in invalid.text
    assert voice_client.post(endpoint, json={"new_script": segment["script_raw"], "include_mp3": False}).is_success


def test_readback_edits_preserve_clause_boundaries():
    original = "Do not close, and lock the cabinet."
    with pytest.raises(p.VoiceGateError, match="clause boundaries"):
        p.validate_presentation_script(original, "Do not close and lock the cabinet.")
    p.validate_presentation_script(original, "Take note, do not close, and lock the cabinet.")
    p.validate_presentation_script("Lock the cabinet. Then sign the log.", "Lock the cabinet. Next, sign the log.")
    with pytest.raises(p.VoiceGateError, match="clause boundaries"):
        p.validate_presentation_script("Lock the cabinet. Then sign the log.", "Lock the cabinet. Sign the log.")


def test_a_package_link_by_itself_does_not_verify_unmatched_powerpoint_facts():
    source = _deck()
    slide, = source.slides
    facts = p.classify_presenter_sources(slide, "")
    linked = source.model_copy(update={"approved_package_sha256": "b" * 64})
    matched = slide.model_copy(update={"certified_facts": facts})
    assert p._verified_accuracy(source, matched, facts) == "PPTX_GROUNDED_REVIEW_REQUIRED"
    assert p._verified_accuracy(linked, matched, facts) == "SOURCE_VERIFIED"
    assert p._verified_accuracy(linked, slide.model_copy(update={"certified_facts": facts[:1]}), facts) == "PPTX_GROUNDED_REVIEW_REQUIRED"
    changed_case = [facts[0].model_copy(update={"text": facts[0].text.upper()}), facts[1]]
    assert p._verified_accuracy(linked, matched, changed_case) == "PPTX_GROUNDED_REVIEW_REQUIRED"


@pytest.mark.parametrize("reordered", [False, True])
def test_sequence_coverage_repair_preserves_the_order_check(monkeypatch, reordered):
    source = _deck()
    slide, = source.slides
    slide.evidence = [p.SlideEvidence(evidence_id="cover", kind="text", text="1. Inspect the cover."),
                      p.SlideEvidence(evidence_id="base", kind="text", text="2. Inspect the base.")]
    script = "Inspect the base. Inspect the cover." if reordered else "Inspect the cover. Inspect the base."
    requests = []

    def model(settings, instructions, payload, response_model):
        if response_model is PresenterQualityReview:
            return response_model(findings=[])
        requests.append(payload)
        passages = ("S2", "S1")
        if "required_coverage_ids" in payload:
            assert payload["required_coverage_ids"] == ["cover", "base"]
            if not reordered:
                passages = ("S1", "S2")
        return response_model(findings=[], coverage=[{"fact_id": fact_id, "excerpts": [passage]}
                                                     for fact_id, passage in zip(("cover", "base"), passages, strict=True)])

    monkeypatch.setattr(p, "request_narration_json", model)
    options = p.PresentationPreviewOptions(narration_mode="llm", allow_external_llm=True, slide_number=1,
                                          single_slide_review=True, edited_script=script)
    settings = Settings(_env_file=None, llm_api_key="fixture")
    if reordered:
        with pytest.raises(p.VoiceGateError, match="order of the explicitly numbered steps"):
            p.preview_presentation(source, options, settings)
    else:
        result, = p.preview_presentation(source, options, settings).slides
        assert result.plan.presenter_verified and result.script == script
        assert result.diagnostics.citation_repairs == 1
    assert len(requests) == (2 if reordered else 1)


def test_blueprint_ai_fallback_cannot_receive_an_approval_receipt(voice_client, monkeypatch):
    def model(settings, instructions, payload, response_model):
        if response_model is p.PresenterDraft:
            fact, = payload["evidence"]
            return response_model(spoken_explanation="The curator must sign the intake form.",
                                  teaching_plan={"learning_objective": "Approve the intake", "groups": [
                                      {"teaching_point": "Sign the intake form", "evidence_ids": [fact["fact_id"]]},
                                  ]})
        if response_model is SemanticReview:
            return response_model(findings=[], coverage=[{"fact_id": payload["evidence"][0]["fact_id"], "excerpts": ["S1"]}])
        return response_model(findings=["The presenter quality gate rejected the candidate."])

    monkeypatch.setitem(workbench_voice_app.dependency_overrides, get_settings, lambda: Settings(_env_file=None, llm_api_key="fixture"))
    monkeypatch.setattr(p, "request_narration_json", model)
    options = {"narration_mode": "llm", "allow_external_llm": True, "include_mp3": False, "blueprint": {
        "presentation_id": "gallery", "title": "Gallery", "version": "1.0", "is_training_sop": False, "slides": [{
            "slide_id": "intake", "slide_number": 1, "slide_title": "Gallery intake", "elements": [{
                "element_id": "form", "element_type": "procedure_step", "reading_order": 1,
                "content": "The curator must sign the intake form.",
            }],
        }],
    }}
    base = "/api/v1/voice"
    preview = voice_client.post(f"{base}/narration/generate", json=options)
    assert preview.is_success, preview.text
    segment, = preview.json()["segments"]
    assert segment["instructor_review"] is None
    assert preview.json()["validation_report"]["validation_status"] == "BLOCKED"
    assert voice_client.post(f"{base}/synthesize/blueprint", json={**options, "review_confirmed": True}).status_code == 422
