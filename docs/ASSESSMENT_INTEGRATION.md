# Separate SOP Assessment Integration

## Purpose and boundary

The optional assessment feature creates a learner assessment for the same SOP used to create training materials. It is a separate artifact path. Quiz questions, answer keys, assessment prompts, and checks must never be inserted into `POWERPOINT_TRAINING_PROMPT.md`, a slide plan, or a request sent to the external PPT API. The PPT No-Question Rule remains unchanged.

## Input

- The source is the already validated `IntermediateJSONPackage` defined by `docs/T05_JSON_CONTRACTS.md` (schema `1.2.0`).
- Assessment generation does not accept or parse PDF bytes and does not invoke Docling or PyMuPDF.
- All requirements are eligible assessment evidence regardless of `eligibility.include_in_ppt`; that flag controls only PPT inclusion.
- Assessment generation fails closed unless the package has `approval_status: APPROVED`, `is_training_eligible: true`, and no `blocking_reasons`.

## Endpoint

`POST /api/v1/assessments/generate`

```json
{
  "intermediate_package": { "schema_version": "1.2.0" },
  "count": 20,
  "mode": "demo"
}
```

`count` accepts `1` through `200` or `null` for coverage-driven planning. `mode` is `demo` or `llm`. Demo is an offline extractive baseline and is not an SME-authored assessment. LLM mode uses the application's configured OpenAI-compatible LLM settings and fails if the provider is unavailable or unconfigured; it does not fall back to demo.

## Outputs

The response returns distinct `assessment_blueprint`, `quiz_prompt`, `quiz_package`, `learner_quiz`, `answer_key`, and `validation_report` artifacts. With `save_to_disk=true`, the same files are stored in `samples/output/assessments/<safe_sop_id>/`.

Every output is marked `DRAFT_REVIEW_ONLY`. The validator's release status remains blocked until SME/QA review. The integration does not publish to an LMS or track employee completion.

## Engine provenance

The assessment planner, question generator, rules, and semantic validator are integrated from `quiz_engine_project.zip`; the standalone archive API and its own environment files are not used. The integration adapts the upstream engine to the repository's current `1.2.0` Intermediate JSON contract.
