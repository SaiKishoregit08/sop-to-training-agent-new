"""Title-only navigation corrections and immutable teaching arrangements."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from src.prompt_engine.training_intelligence.presentation import compile_presentation, plan_presentation, validate_external_prompt
from src.prompt_engine.training_intelligence.presentation_provider import PresentationProvider
from src.prompt_engine.training_intelligence.presentation_titles import (
    correct_slide_titles, protected_digest, title_counts, validate_title_correction,
)
from tests.test_phase32_presentation import holdout
from tests.test_phase322_presentation import mock_settings, tool_reply, valid_arguments


FIXTURE = Path(__file__).with_name("benchmarks") / "phase323_titles.json"


@pytest.fixture(scope="module")
def source_plan():
    return plan_presentation(*holdout()[0], version="1.4")


def title_fixture(plan, items):
    template = plan.slides[0].points[0]
    slides = []
    for number, row in enumerate(items, 1):
        point = template.model_copy(update={"original": row["wording"], "lines": (row["wording"],),
                                            "limits": (), "exceptions": (), "protected_facts": ()})
        slides.append(plan.slides[0].model_copy(update={
            "id": f"SLIDE-{number}", "title": row["title"], "points": (point,), "continuation": None,
        }))
    return plan.model_copy(update={"slides": tuple(slides)})


@pytest.mark.parametrize("case", json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"])
def test_frozen_title_quality_labels(source_plan, case):
    plan = title_fixture(source_plan, case["slides"])
    correction = correct_slide_titles(plan)
    validate_title_correction(plan, correction.plan)
    assert correction.before_digest == correction.after_digest
    for slide, label in zip(correction.plan.slides, case["slides"], strict=True):
        assert label["anchor"] in slide.title.casefold()
    if case["id"] == "justified-repetition":
        assert title_counts(correction.plan)["exact_duplicates"] == 1
        assert sum(event["method"] == "intentional_repetition" for event in correction.events) == 2
    else:
        assert title_counts(correction.plan)["exact_duplicates"] == 0


@pytest.mark.parametrize("hostile", [
    "", "SLIDE-91 calibration", "Set the limit to 95 psi", "After shutdown, open the cover",
    "The Supervisor must change the filter", "Disable the guard before changing the filter",
    "Never verify the gauge", "Inspect the attachment " * 8, "Procedure 1",
])
def test_unsupported_title_restores_verified_prior_title(source_plan, hostile):
    plan = title_fixture(source_plan, [{"title":"Gauge calibration", "wording":"Inspect the gauge calibration mark."}])
    outcome = correct_slide_titles(plan, proposed_titles={plan.slides[0].id:hostile})
    assert outcome.plan == plan
    assert outcome.events[0]["method"] == "prior_certified"


@pytest.mark.parametrize("field", ["content","membership","citations","layout","watermark"])
def test_compiler_rejects_non_title_edits(field):
    args, _ = holdout()
    plan = plan_presentation(*args,version="1.4")
    baseline = correct_slide_titles(plan).plan
    first = baseline.slides[0]
    point = first.points[0]
    if field == "content":
        new = first.model_copy(update={"points": (point.model_copy(update={"lines":("Unsupported instruction",)}), *first.points[1:])})
    elif field == "membership":
        new = first.model_copy(update={"points": first.points[1:]})
    elif field == "citations":
        new = first.model_copy(update={"citations": ()})
    elif field == "layout":
        new = first.model_copy(update={"layout": "Draw a sequence using arrows."})
    else:
        new = first
    bad = baseline.model_copy(update={"slides": (new,*baseline.slides[1:])})
    if field == "watermark":
        bad = bad.model_copy(update={"watermark": ""})
    with pytest.raises(ValueError, match="protected presentation fields"):
        compile_presentation(*args,plan,title_plan=bad)


def test_compile_navigation_title_opt_in():
    args, _ = holdout()
    plan = plan_presentation(*args,version="1.4")
    result = correct_slide_titles(plan)
    rendered = compile_presentation(*args,plan,optimize_titles=True,interactive=True)
    validate_external_prompt(rendered,*args,plan,title_plan=result.plan,interactive=True)
    assert "NOT APPROVED / INTERNAL REVIEW" in rendered
    assert "verified_fallback" not in rendered
    assert "12 mm" in rendered


@pytest.mark.parametrize("response", ["valid", "missing", "foreign", "out_of_scope"])
def test_optional_title_only_repair_uses_bound_mock_transport(source_plan, response):
    plan = title_fixture(source_plan, [{"title":"Instructions","wording":"The inspection label is blue."}])
    slide = plan.slides[0]
    point = slide.points[0]
    other = point.model_copy(update={"original":"A return seal is green.", "lines":("A return seal is green.",),
                                      "citation":point.citation.model_copy(update={"section":"4.2 Return seals"})})
    point = point.model_copy(update={"citation":point.citation.model_copy(update={"section":"4.1 Inspection labels"})})
    plan = plan.model_copy(update={"slides":(slide.model_copy(update={"points":(point,other)}),)})
    budget = DesignBudget(requests=1,repair_requests=1)
    adviser = PresentationProvider(mock_settings(),budget,consent=True)

    def reply(request):
        body = json.loads(request.content)
        task = json.loads(body["messages"][1]["content"])
        decisions = valid_arguments(body)
        assert list(task["blocks"]) == [slide.id]
        assert task["repair"][slide.id]["allowed_fields"] == ["title"]
        assert task["verified_teaching"] == [point.original,other.original]
        assert body["tools"][0]["function"]["strict"] is True
        if response == "missing":
            decisions["decisions"] = {}
        elif response == "foreign":
            decisions["decisions"]["SLIDE-99"] = "SLIDE-99:T1"
        elif response == "out_of_scope":
            decisions["grouping"] = ["moved"]
        return tool_reply(request,json.dumps(decisions))

    with patch.object(adviser.client.client._client,"_send_single_request",side_effect=reply):
        result = correct_slide_titles(plan,adviser=adviser,budget=budget)
    assert result.adviser_requests == 1
    assert protected_digest(result.plan) == protected_digest(plan)
    if response == "valid":
        assert result.plan.slides[0].title == "Inspection labels"
        validate_title_correction(plan,result.plan)
    else:
        assert result.plan == plan


def test_foreign_proposed_title_scope(source_plan):
    with pytest.raises(ValueError,match="foreign slide"):
        correct_slide_titles(source_plan,proposed_titles={"SLIDE-999":"Foreign"})


def test_navigation_framing_cannot_disguise_repetitive_distinct_titles(source_plan):
    plan = title_fixture(source_plan, [
        {"title":"Guide to fastener checks","wording":"Inspect the lower chassis fastener for a loose cap."},
        {"title":"Fastener check overview","wording":"Record the upper chassis fastener inspection result."},
    ])
    assert title_counts(plan)["exact_duplicates"] == 0
    assert title_counts(plan)["near_duplicate_variants"] == 1
    result = correct_slide_titles(plan)
    assert title_counts(result.plan)["near_duplicate_variants"] == 0
    assert all("near_duplicate_title" in event["findings"] for event in result.events)


def test_verified_continuation_keeps_part_number_beyond_heading_limit(source_plan):
    topic = "Maintenance frequencies, operating tolerances, and grace windows"
    plan = title_fixture(source_plan, [
        {"title":f"{topic} (Part {i} of 2)","wording":wording}
        for i,wording in enumerate(("Check the motor daily.", "Inspect inlet filters every month."),1)
    ])
    plan = plan.model_copy(update={"slides":tuple(
        slide.model_copy(update={"continuation":(i,2)}) for i,slide in enumerate(plan.slides,1)
    )})
    result = correct_slide_titles(plan)
    assert result.plan == plan
    assert [event["method"] for event in result.events] == ["verified_continuation","verified_continuation"]
