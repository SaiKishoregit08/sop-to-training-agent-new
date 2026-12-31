"""Application adapter for generating separate draft-only SOP assessments."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.assessment.engine import run
from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage


LEARNER_FIELDS = (
    "question_id",
    "question_type",
    "bloom_level",
    "difficulty",
    "question",
    "options",
)
ANSWER_KEY_FIELDS = (
    "question_id",
    "correct_answers",
    "explanation",
    "evidence_quote",
    "evidence_field_path",
    "source",
    "requirement_id",
    "primary_classification",
    "secondary_classification",
    "priority_score",
    "assessed_bloom_level",
    "assessed_difficulty",
)


def generate_assessment(
    package: IntermediateJSONPackage,
    settings: Settings,
    *,
    count: int | None = None,
    mode: str = "demo",
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Generate assessment artifacts from a validated package, separate from PPT output."""
    llm_config = {
        "api_key": settings.llm_api_key or None,
        "base_url": settings.llm_base_url,
        "model": settings.llm_model,
    }
    result = run(
        package.model_dump(mode="json"),
        count=count,
        mode=mode,
        llm_config=llm_config,
    )
    project_review_artifacts(result)
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        for name in (
            "assessment_blueprint",
            "quiz_prompt",
            "quiz_package",
            "learner_quiz",
            "answer_key",
            "practical_checklist",
            "validation_report",
        ):
            value = result[name]
            target = output_dir / (name + (".md" if isinstance(value, str) else ".json"))
            target.write_text(
                value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
    return result


def project_review_artifacts(result: dict[str, Any]) -> None:
    """Project distinct learner, answer key and observation artifacts."""
    questions = result["quiz_package"].get("questions", [])
    valid_questions = [question for question in questions if isinstance(question, dict)]
    result["learner_quiz"] = {
        "status": "DRAFT_REVIEW_ONLY",
        "items": [{key: question.get(key) for key in LEARNER_FIELDS} for question in valid_questions],
    }
    result["answer_key"] = {
        "status": "DRAFT_REVIEW_ONLY",
        "items": [{key: question.get(key) for key in ANSWER_KEY_FIELDS} for question in valid_questions],
    }
    result["practical_checklist"] = {
        "status": "DRAFT_REVIEW_ONLY",
        "items": result["quiz_package"].get("practical_checklist_candidates", []),
    }
    result["status"] = "DRAFT_REVIEW_ONLY"
