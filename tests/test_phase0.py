"""Characterize the shipped planner, independent imports and mounted API dispatch."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.api import main
from src.core.config import get_settings
from src.core.schemas import VisualAsset
from src.prompt_engine import paginator
from tests.benchmarks.phase0_audit import ORDERS, duplicates, probe
from tests.benchmarks.phase0_fixtures import ACTIONS, VARIATIONS, fixture
from tests.benchmarks.phase0_run import MODES, offline


@pytest.mark.parametrize("order", ORDERS)
def test_isolated_imports(order):
    result = probe(order)
    assert result["exit"] == 0, result["traceback"]


def test_no_duplicate_paginator_names():
    assert not duplicates(Path(paginator.__file__))


def test_boundaries_and_lead():
    split = paginator._paginate_tps_balanced

    def point(text):
        return SimpleNamespace(training_text=[text], group_label="", is_table_row=False)

    a, b, long = point("a"), point("b"), point("abc def ghi")
    assert split([], 2, 2, 2) == []
    assert split([], 2, 2, 2, lead_in=a) == [[a]]
    assert split([a, b], 2, 2, 2) == [[a, b]]
    assert split([a, b], 2, 1, 2) == [[a], [b]]
    assert split([a, b], 2, 2, 1) == [[a], [b]]
    assert split([long, a], 2, 2, 2) == [[long], [a]]
    assert split([a]*5, 4, 9, 9) == [[a]*3, [a]*2]
    assert split([a, a], 2, 2, 2, lead_in=b) == [[b, a], [a]]


def test_characterize_arrangement():
    package = fixture()
    first = package.modules[3].requirements[0]
    package.visual_asset_manifest.append(VisualAsset(asset_id="VIS-001", asset_type="diagram",
                                                     caption="Rotor", source=first.source, file_ref=None))
    first.visual_asset_ids.append("VIS-001")
    result = main.run_deterministic_prompt_stages(package, offline(draft=True))
    plan = result.slide_plan
    assert [(s.slide_number, s.slide_kind, len(s.teaching_points)) for s in plan.module_slides] == [
        (2, "roles", 1), (3, "definitions", 1), (4, "safety", 1), (5, "pre_checks", 2),
        (6, "procedures", 2), (7, "parameters", 3), (8, "exceptions_escalation", 1),
        (9, "documentation_records", 1)]
    assert plan.module_slides[4].visual_asset_refs == ["VIS-001 (diagram): Rotor"]
    assert [p.is_table_row for p in plan.module_slides[5].teaching_points] == [False, True, True]
    assert plan.module_slides[6].footer_citation == "6.0 Controls | p. 4"
    assert len(plan.annexure_slides) == 1
    assert plan.annexure_slides[0].annexures == package.annexures
    assert {item.source_id for item in result.training_content.relocated_references} == {"M01-REQ-003", "FORM-SIM"}
    assert [r.req_id for r in plan.relocated_audit_requirements] == ["M01-REQ-003"]
    for module in package.modules:
        module.requirements.clear()
    eligible = main.evaluate_eligibility(package, offline(draft=True))
    tc = result.training_content.model_copy(update={"teaching_points": [], "relocated_references": []})
    empty_plan = paginator.build_slide_plan_from_training_content(package, eligible, tc)
    assert empty_plan.total_slides == 2
    assert not empty_plan.module_slides
    assert empty_plan.annexure_slides[0].annexures == package.annexures
    assert paginator.build_slide_plan(package, eligible).annexure_slides[0].annexures == package.annexures


def test_parts_preserve_order():
    package = fixture()
    reqs = package.modules[3].requirements
    reqs.extend(reqs[0].model_copy(update={"statement": ACTIONS[i-1][1],
                                          "req_id": f"M04-REQ-{i:03}"}) for i in range(3, 8))
    result = main.run_deterministic_prompt_stages(package, offline(draft=True))
    slides = [s for s in result.slide_plan.module_slides if s.slide_kind == "procedures"]
    assert [s.part_indicator for s in slides] == ["Part 1 of 2", "Part 2 of 2"]
    assert [r.req_id for s in slides for r in s.requirements] == [r.req_id for r in reqs]


@pytest.mark.parametrize("variant", VARIATIONS)
def test_document_variations(variant):
    package = fixture(variant=variant)
    result = main.run_deterministic_prompt_stages(package, offline(draft=True))
    report = result.content_validation_report
    assert report.passed and report.protected_facts_checked == report.protected_facts_passed
    assert report.covered_requirements == sum(len(m.requirements) for m in package.modules)
    assert "NOT APPROVED / INTERNAL REVIEW" in result.compiled_prompt_markdown
    assert all(s.footer_citation for s in result.slide_plan.module_slides)
    assert "12 kPa" in result.compiled_prompt_markdown and "15 minutes" in result.compiled_prompt_markdown
    if variant == "different_condition":
        assert "latch is open" in result.compiled_prompt_markdown and "seal is broken" in result.compiled_prompt_markdown


@pytest.mark.parametrize("params,expected", [
    ({}, MODES[1]), ({"use_llm": True}, MODES[2]),
    ({"summarize_mode": "verbatim", "use_llm": True}, None),
    ({"summarization_mode": MODES[0], "interactive": True, "training_mode": "concise"}, MODES[0]),
])
def test_prompt_route_mapping(monkeypatch, params, expected):
    monkeypatch.setitem(main.app.dependency_overrides, get_settings, lambda: offline(draft=True))
    with TestClient(main.app) as client:
        response = client.post("/api/v1/sops/compile-from-json", params={"save_to_disk": False, **params},
                               json=fixture().model_dump(mode="json"))
    assert response.status_code == 200, response.text
    content = response.json()["training_content"]
    assert (content and content["summarization_mode"]) == expected
    if content:
        assert content["telemetry"]["llm_invocations"] == 0
