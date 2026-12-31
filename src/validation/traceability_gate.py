"""Post-compilation traceability, limit integrity, and No-Question Rule gate."""

import re

from src.core.requirement_text import parse_table_fields
from src.core.schemas import IntermediateJSONPackage, RequirementItem, StrictContractModel
from src.prompt_engine.compiler import format_markdown_requirement_table, format_page_citation
from src.prompt_engine.eligibility import DRAFT_WATERMARK_BANNER, EligibilityDecision
from src.prompt_engine.paginator import SlidePlan
from src.prompt_engine.video_narrator import VideoScriptPlan

SECTION_3_HEADER = "## 3. Slide-by-Slide Generation Plan"
VIDEO_SECTION_2_HEADER = "## 2. Scene-by-Scene Script & Visual Plan"

_PROHIBITED_QUESTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("quiz keyword", re.compile(r"\bquiz(?:zes)?\b", re.IGNORECASE)),
    ("knowledge check", re.compile(r"\bknowledge\s+check(?:s)?\b", re.IGNORECASE)),
    ("poll keyword", re.compile(r"\bpoll(?:s|ing)?\b", re.IGNORECASE)),
    ("multiple choice", re.compile(r"\bmultiple[\s-]+choice\b", re.IGNORECASE)),
    ("reflection question", re.compile(r"\breflection\s+question(?:s)?\b", re.IGNORECASE)),
    ("q&a test", re.compile(r"\bq\s*&\s*a\s+test(?:s)?\b", re.IGNORECASE)),
    ("assessment slide", re.compile(r"\bassessment\s+slide(?:s)?\b", re.IGNORECASE)),
    ("assessment content", re.compile(r"\bassessment\s+content\b|\banswer\s+key\b", re.IGNORECASE)),
    ("check your understanding", re.compile(r"\bcheck\s+your\s+understanding\b", re.IGNORECASE)),
    ("true/false prompt", re.compile(r"\btrue\s*(?:/|or)\s*false\b", re.IGNORECASE)),
)
_SLIDE_HEADER_SPLIT_RE = re.compile(r"(?=^### Slide \d+\b)", flags=re.MULTILINE)
_UNREPLACED_TOKEN_RE = re.compile(r"\{\{[^{}]+\}\}")
_VIDEO_SCENE_HEADER_RE = re.compile(r"^### Scene (\d+)\b", flags=re.MULTILINE)
_INTERNAL_VIDEO_ID_RE = re.compile(r"\b(?:M0[1-7](?:-REQ-\d{3,})?|VIS-\d{3,})\b")


class GateViolation(StrictContractModel):
    """Single deterministic validation gate failure."""

    code: str
    message: str


class TraceabilityGateResult(StrictContractModel):
    """Aggregate result returned by `validate_compiled_prompt`."""

    passed: bool
    violations: list[GateViolation]


class TraceabilityGateError(ValueError):
    """Raised when `enforce_traceability_gate` fails closed."""


def _iter_eligible_requirements(eligibility: EligibilityDecision) -> list[RequirementItem]:
    """Flatten eligible requirements across modules in deterministic order."""
    return [
        req
        for reqs in eligibility.eligible_requirements_by_module.values()
        for req in reqs
    ]


def _check_completeness_and_traceability(
    eligible_reqs: list[RequirementItem],
    excluded_req_ids: list[str],
    section_3: str,
    violations: list[GateViolation],
) -> None:
    """Verify 100% inclusion, zero excluded leaks, exact citations, and verbatim limits."""
    for req in eligible_reqs:
        if not re.search(rf"\b{re.escape(req.req_id)}\b", section_3):
            violations.append(
                GateViolation(
                    code="MISSING_REQ_ID",
                    message=f"Eligible requirement '{req.req_id}' is missing from Section 3.",
                )
            )
            continue

        expected_citation = (
            f"[{req.req_id} | {req.source.section} | {format_page_citation(req.source)}]"
        )
        if expected_citation not in section_3:
            violations.append(
                GateViolation(
                    code="MISSING_OR_ALTERED_CITATION",
                    message=f"Exact citation '{expected_citation}' missing from Section 3.",
                )
            )

        for limit in req.verbatim_limits:
            if limit not in section_3:
                violations.append(
                    GateViolation(
                        code="ALTERED_OR_DROPPED_LIMIT",
                        message=(
                            f"Verbatim limit '{limit}' for '{req.req_id}' missing from Section 3."
                        ),
                    )
                )

    for excluded_id in excluded_req_ids:
        if re.search(rf"\b{re.escape(excluded_id)}\b", section_3):
            violations.append(
                GateViolation(
                    code="EXCLUDED_REQ_LEAKED",
                    message=f"Excluded requirement '{excluded_id}' leaked into Section 3.",
                )
            )


def _check_no_question_rule(section_3: str, violations: list[GateViolation]) -> None:
    """Scan Section 3 ONLY for prohibited quiz, poll, or interrogative learner questions."""
    for label, pattern in _PROHIBITED_QUESTION_PATTERNS:
        match = pattern.search(section_3)
        if match:
            violations.append(
                GateViolation(
                    code="NO_QUESTION_RULE_VIOLATION",
                    message=(
                        f"Prohibited {label} pattern '{match.group(0)}' detected in Section 3."
                    ),
                )
            )

    for line in section_3.splitlines():
        stripped = line.strip()
        if not stripped or "http://" in stripped or "https://" in stripped:
            continue
        if stripped.endswith("?"):
            violations.append(
                GateViolation(
                    code="NO_QUESTION_RULE_VIOLATION",
                    message=f"Interrogative question line detected in Section 3: '{stripped}'.",
                )
            )


def enforce_no_question_rule(content: str) -> None:
    """Apply the shared No-Question Rule to direct-rendered training content."""
    violations: list[GateViolation] = []
    _check_no_question_rule(content, violations)
    if violations:
        raise TraceabilityGateError(f"No-Question Rule failed: {violations[0].message}")


def _check_watermark_consistency(
    eligibility: EligibilityDecision,
    slide_plan: SlidePlan,
    section_3: str,
    violations: list[GateViolation],
) -> None:
    """Verify draft watermark presence on every slide block when and only when overriding."""
    slide_blocks = [
        block for block in _SLIDE_HEADER_SPLIT_RE.split(section_3) if block.startswith("### Slide ")
    ]

    if len(slide_blocks) != slide_plan.total_slides:
        violations.append(
            GateViolation(
                code="SLIDE_COUNT_MISMATCH",
                message=(
                    f"Expected {slide_plan.total_slides} slide blocks in Section 3, "
                    f"found {len(slide_blocks)}."
                ),
            )
        )

    if eligibility.is_draft_override:
        for idx, block in enumerate(slide_blocks, start=1):
            if DRAFT_WATERMARK_BANNER not in block:
                violations.append(
                    GateViolation(
                        code="MISSING_DRAFT_WATERMARK",
                        message=(
                            f"Slide block {idx} in Section 3 is missing mandatory "
                            f"'{DRAFT_WATERMARK_BANNER}' watermark."
                        ),
                    )
                )
    elif DRAFT_WATERMARK_BANNER in section_3:
        violations.append(
            GateViolation(
                code="UNEXPECTED_DRAFT_WATERMARK",
                message=(
                    f"'{DRAFT_WATERMARK_BANNER}' watermark found in Section 3 "
                    "for an APPROVED SOP."
                ),
            )
        )


def validate_compiled_prompt(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    slide_plan: SlidePlan,
    compiled_prompt: str,
) -> TraceabilityGateResult:
    """Run deterministic post-compilation GxP audits on the compiled PPT prompt."""
    _ = package  # Retained in signature for contract clarity and future metadata cross-checks.
    violations: list[GateViolation] = []

    unreplaced = _UNREPLACED_TOKEN_RE.findall(compiled_prompt)
    if unreplaced:
        violations.append(
            GateViolation(
                code="UNREPLACED_PLACEHOLDER",
                message=f"Unreplaced template placeholders remain: {sorted(set(unreplaced))}.",
            )
        )

    section_3_idx = compiled_prompt.find(SECTION_3_HEADER)
    if section_3_idx == -1:
        violations.append(
            GateViolation(
                code="MISSING_SECTION_3",
                message=f"Compiled prompt is missing '{SECTION_3_HEADER}'.",
            )
        )
        return TraceabilityGateResult(passed=False, violations=violations)

    section_3 = compiled_prompt[section_3_idx:]
    eligible_reqs = _iter_eligible_requirements(eligibility)

    _check_completeness_and_traceability(
        eligible_reqs, eligibility.excluded_req_ids, section_3, violations
    )
    _check_no_question_rule(section_3, violations)
    _check_watermark_consistency(eligibility, slide_plan, section_3, violations)

    return TraceabilityGateResult(passed=len(violations) == 0, violations=violations)


def validate_external_prompt_content(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    slide_plan: SlidePlan,
    external_prompt: str,
) -> TraceabilityGateResult:
    """Validate the clean external prompt after its internal audit metadata is removed."""
    _ = package
    violations: list[GateViolation] = []
    section_3_idx = external_prompt.find(SECTION_3_HEADER)
    if section_3_idx == -1:
        return TraceabilityGateResult(
            passed=False,
            violations=[GateViolation(code="MISSING_SECTION_3", message="External prompt is missing its slide plan.")],
        )

    section_3 = external_prompt[section_3_idx:]
    slide_blocks: dict[int, str] = {}
    for block in re.split(r"(?=^### Slide \d+\b)", section_3, flags=re.MULTILINE):
        header = re.match(r"### Slide (\d+)\b", block)
        if header:
            slide_blocks[int(header.group(1))] = block
    if "Internal audit metadata" in section_3 or "Internal source-traceability metadata" in section_3:
        violations.append(
            GateViolation(
                code="INTERNAL_METADATA_LEAKED",
                message="Internal requirement metadata leaked into the external prompt.",
            )
        )

    has_phase2_tps = any(bool(slide.teaching_points) for slide in slide_plan.module_slides)
    relocated_ids = {r.req_id for r in slide_plan.relocated_audit_requirements}
    section_3_unescaped = section_3.replace("\\|", "|")

    table_req_ids: set[str] = set()
    for slide in slide_plan.module_slides:
        expected_table = format_markdown_requirement_table(slide)
        if expected_table is None:
            continue
        table_req_ids.update(
            req.req_id for req in slide.requirements if parse_table_fields(req.statement)
        )
        block = slide_blocks.get(slide.slide_number, "").rstrip("\n")
        if f"\n{expected_table}\n" not in f"\n{block}\n":
            violations.append(
                GateViolation(
                    code="EXTERNAL_REQUIREMENT_MISSING",
                    message=f"Markdown table for slide {slide.slide_number} is missing or altered.",
                )
            )
    for req in _iter_eligible_requirements(eligibility):
        source_text = " ".join(
            [req.statement, req.group_label, *req.verbatim_limits, *req.exceptions]
        )
        if req.req_id in section_3 and req.req_id not in source_text:
            violations.append(
                GateViolation(
                    code="INTERNAL_REQ_ID_LEAKED",
                    message=f"Internal requirement ID for '{req.req_id}' leaked into the external prompt.",
                )
            )
        if has_phase2_tps and req.req_id in relocated_ids:
            continue
        if not has_phase2_tps and req.req_id not in table_req_ids and req.statement not in section_3:
            violations.append(
                GateViolation(
                    code="EXTERNAL_REQUIREMENT_MISSING",
                    message=f"Requirement content for '{req.req_id}' is missing from the external prompt.",
                )
            )
        expected_source = f"{req.source.section} | {format_page_citation(req.source)}"
        if expected_source not in section_3_unescaped:
            violations.append(
                GateViolation(
                    code="EXTERNAL_SOURCE_CITATION_MISSING",
                    message=f"Source section/page for '{req.req_id}' is missing from the external prompt.",
                )
            )
        if not has_phase2_tps:
            for value in [*req.verbatim_limits, *req.exceptions]:
                if value not in section_3:
                    violations.append(
                        GateViolation(
                            code="EXTERNAL_REQUIREMENT_DETAIL_MISSING",
                            message=f"A limit or exception for '{req.req_id}' is missing from the external prompt.",
                        )
                    )

    source_text = " ".join(
        text
        for req in _iter_eligible_requirements(eligibility)
        for text in [req.statement, req.group_label, *req.verbatim_limits, *req.exceptions]
    )
    for slide in slide_plan.module_slides:
        if re.search(rf"\b{re.escape(slide.module_id)}\b", section_3) and not re.search(
            rf"\b{re.escape(slide.module_id)}\b", source_text
        ):
            violations.append(
                GateViolation(
                    code="INTERNAL_MODULE_ID_LEAKED",
                    message=f"Internal module ID '{slide.module_id}' leaked into the external prompt.",
                )
            )

    for slide in slide_plan.annexure_slides:
        for annexure in slide.annexures:
            if annexure.annexure_id not in section_3 or annexure.title not in section_3:
                violations.append(
                    GateViolation(
                        code="EXTERNAL_ANNEXURE_MISSING",
                        message=f"Annexure '{annexure.annexure_id}' is missing from the external prompt.",
                    )
                )
            source_reference = f"{annexure.source.section} | {format_page_citation(annexure.source)}"
            if source_reference not in section_3:
                violations.append(
                    GateViolation(
                        code="EXTERNAL_ANNEXURE_SOURCE_MISSING",
                        message=f"Source section/page for annexure '{annexure.annexure_id}' is missing.",
                    )
                )

    for slide in [*slide_plan.module_slides, *slide_plan.annexure_slides]:
        if not slide.footer_citation:
            continue
        block = slide_blocks.get(slide.slide_number, "")
        footer_line = f"- **Footer Citation:** {slide.footer_citation}"
        if footer_line not in block:
            violations.append(
                GateViolation(
                    code="EXTERNAL_FOOTER_CITATION_MISSING",
                    message=(
                        f"Footer citation for slide {slide.slide_number} is missing "
                        "from that external slide block."
                    ),
                )
            )
    _check_no_question_rule(section_3, violations)
    _check_watermark_consistency(eligibility, slide_plan, section_3, violations)
    return TraceabilityGateResult(passed=len(violations) == 0, violations=violations)


def enforce_traceability_gate(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    slide_plan: SlidePlan,
    compiled_prompt: str,
) -> TraceabilityGateResult:
    """Validate compiled prompt and raise TraceabilityGateError on any violation."""
    result = validate_compiled_prompt(package, eligibility, slide_plan, compiled_prompt)
    if not result.passed:
        summary = "; ".join(f"[{v.code}] {v.message}" for v in result.violations)
        raise TraceabilityGateError(f"Traceability gate failed closed: {summary}")
    return result


def enforce_external_prompt_gate(
    package: IntermediateJSONPackage,
    eligibility: EligibilityDecision,
    slide_plan: SlidePlan,
    external_prompt: str,
    *,
    training_content: object | None = None,
    supporting_references_markdown: str | None = None,
) -> TraceabilityGateResult:
    """Fail closed unless the learner-facing prompt is clean and complete."""
    result = validate_external_prompt_content(package, eligibility, slide_plan, external_prompt)
    if not result.passed:
        summary = "; ".join(f"[{v.code}] {v.message}" for v in result.violations)
        raise TraceabilityGateError(f"External prompt validation failed closed: {summary}")
    if training_content is not None:
        from src.validation.training_validator import enforce_phase2_prompt_gate

        enforce_phase2_prompt_gate(
            package,
            eligibility,
            training_content,  # type: ignore[arg-type]
            slide_plan,
            external_prompt,
            supporting_references_markdown=supporting_references_markdown,
        )
    return result


def validate_video_prompt(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    video_plan: VideoScriptPlan,
    compiled_video_prompt: str,
) -> TraceabilityGateResult:
    """Validate the external video prompt against its source package and SlidePlan."""
    _ = package  # Retained to make the validated-package boundary explicit.
    violations: list[GateViolation] = []

    unreplaced = _UNREPLACED_TOKEN_RE.findall(compiled_video_prompt)
    if unreplaced:
        violations.append(
            GateViolation(
                code="VIDEO_UNREPLACED_PLACEHOLDER",
                message=f"Unreplaced video prompt tokens remain: {sorted(set(unreplaced))}.",
            )
        )

    section_idx = compiled_video_prompt.find(VIDEO_SECTION_2_HEADER)
    if section_idx < 0:
        return TraceabilityGateResult(
            passed=False,
            violations=[
                *violations,
                GateViolation(
                    code="VIDEO_MISSING_SCENE_SECTION",
                    message=f"Video prompt is missing '{VIDEO_SECTION_2_HEADER}'.",
                ),
            ],
        )
    section_2 = compiled_video_prompt[section_idx:]

    scene_numbers = [int(value) for value in _VIDEO_SCENE_HEADER_RE.findall(section_2)]
    expected_scene_numbers = list(range(1, video_plan.total_scenes + 1))
    if (
        video_plan.total_scenes != len(video_plan.scenes)
        or scene_numbers != expected_scene_numbers
    ):
        violations.append(
            GateViolation(
                code="VIDEO_SCENE_COUNT_MISMATCH",
                message=(
                    f"Expected ordered scene headers {expected_scene_numbers}; "
                    f"found {scene_numbers} for total_scenes={video_plan.total_scenes}."
                ),
            )
        )

    eligible_requirements = [
        req for slide in slide_plan.module_slides for req in slide.requirements
    ]
    for req in eligible_requirements:
        if req.statement not in compiled_video_prompt:
            violations.append(
                GateViolation(
                    code="VIDEO_REQUIREMENT_MISSING",
                    message=f"Eligible requirement '{req.req_id}' is missing from video prompt.",
                )
            )
        for value in req.verbatim_limits:
            if value not in compiled_video_prompt:
                violations.append(
                    GateViolation(
                        code="VIDEO_VERBATIM_LIMIT_MISSING",
                        message=f"Verbatim limit for '{req.req_id}' is missing from video prompt.",
                    )
                )
        for value in req.exceptions:
            if value not in compiled_video_prompt:
                violations.append(
                    GateViolation(
                        code="VIDEO_EXCEPTION_MISSING",
                        message=f"Exception for '{req.req_id}' is missing from video prompt.",
                    )
                )
        citation = f"{req.source.section} | {format_page_citation(req.source)}"
        if citation not in compiled_video_prompt:
            violations.append(
                GateViolation(
                    code="VIDEO_SOURCE_CITATION_MISSING",
                    message=f"Requirement citation '{citation}' is missing from video prompt.",
                )
            )

    for slide in slide_plan.annexure_slides:
        for annexure in slide.annexures:
            citation = f"{annexure.source.section} | {format_page_citation(annexure.source)}"
            if annexure.title not in compiled_video_prompt or citation not in compiled_video_prompt:
                violations.append(
                    GateViolation(
                        code="VIDEO_ANNEXURE_TRACEABILITY_MISSING",
                        message=(
                            f"Annexure '{annexure.title}' or its citation '{citation}' "
                            "is missing from video prompt."
                        ),
                    )
                )

    leaked_ids = sorted(set(_INTERNAL_VIDEO_ID_RE.findall(compiled_video_prompt)))
    if leaked_ids:
        violations.append(
            GateViolation(
                code="VIDEO_INTERNAL_ID_LEAKED",
                message=f"Internal requirement/module identifiers leaked: {leaked_ids}.",
            )
        )

    _check_no_question_rule(section_2, violations)

    if video_plan.watermark_banner != slide_plan.watermark_banner:
        violations.append(
            GateViolation(
                code="VIDEO_WATERMARK_PLAN_MISMATCH",
                message="VideoScriptPlan watermark does not match the source SlidePlan.",
            )
        )
    scene_blocks = [
        block
        for block in re.split(r"(?=^### Scene \d+\b)", section_2, flags=re.MULTILINE)
        if block.startswith("### Scene ")
    ]
    expected_watermark = (
        DRAFT_WATERMARK_BANNER
        if slide_plan.watermark_banner
        else "APPROVED — no draft or internal-review watermark"
    )
    if any(expected_watermark not in block for block in scene_blocks):
        violations.append(
            GateViolation(
                code="VIDEO_WATERMARK_RULE_MISMATCH",
                message="A scene is missing the watermark rule required by the SlidePlan.",
            )
        )
    if slide_plan.watermark_banner and slide_plan.watermark_banner not in compiled_video_prompt:
        violations.append(
            GateViolation(
                code="VIDEO_DRAFT_WATERMARK_MISSING",
                message=f"Draft watermark '{slide_plan.watermark_banner}' is missing.",
            )
        )
    if not slide_plan.watermark_banner and "APPROVED" not in compiled_video_prompt:
        violations.append(
            GateViolation(
                code="VIDEO_APPROVED_STATUS_MISSING",
                message="Approved video prompt is missing its APPROVED status rule.",
            )
        )

    for scene in video_plan.scenes:
        actual_count = len(scene.spoken_narration)
        if scene.narration_char_count != actual_count or actual_count > video_plan.max_scene_chars:
            violations.append(
                GateViolation(
                    code="VIDEO_NARRATION_BUDGET_EXCEEDED",
                    message=(
                        f"Scene {scene.scene_number} narration has {actual_count} characters "
                        f"(recorded {scene.narration_char_count}; maximum {video_plan.max_scene_chars})."
                    ),
                )
            )
        if scene.spoken_narration and scene.spoken_narration not in section_2:
            violations.append(
                GateViolation(
                    code="VIDEO_NARRATION_MISSING",
                    message=f"Scene {scene.scene_number} narration is missing from video prompt.",
                )
            )
        if scene.subtitle_segments:
            joined_subs = " ".join(
                seg.strip() for seg in scene.subtitle_segments if seg.strip()
            )
            if joined_subs != scene.spoken_narration.strip():
                violations.append(
                    GateViolation(
                        code="VIDEO_SUBTITLE_MISMATCH",
                        message=f"Scene {scene.scene_number} subtitles do not match final narration.",
                    )
                )
            if re.search(r"\b\d{2}:\d{2}:\d{2}(?:[.,]\d{3})?\b", joined_subs):
                violations.append(
                    GateViolation(
                        code="VIDEO_FABRICATED_TIMESTAMPS",
                        message=f"Scene {scene.scene_number} subtitles contain prohibited timestamps.",
                    )
                )

    summary = video_plan.presentation_summary or {}
    if summary:
        theme = summary.get("text_theme") or {}
        typo = summary.get("typography") or {}
        theme_name = str(theme.get("theme_name") or "")
        if theme_name and theme_name not in compiled_video_prompt:
            violations.append(
                GateViolation(
                    code="VIDEO_THEME_MISSING",
                    message=f"Selected text theme '{theme_name}' is missing from video prompt.",
                )
            )
        for font_key in ("heading_font", "body_font"):
            font_val = str(typo.get(font_key) or "")
            if font_val and font_val not in compiled_video_prompt:
                violations.append(
                    GateViolation(
                        code="VIDEO_TYPOGRAPHY_MISSING",
                        message=f"Selected {font_key} '{font_val}' is missing from video prompt.",
                    )
                )

        avatar_enabled = bool(summary.get("avatar_enabled", True))
        for scene, block in zip(video_plan.scenes, scene_blocks):
            if scene.layout_name and scene.layout_name not in block:
                violations.append(
                    GateViolation(
                        code="VIDEO_SCENE_LAYOUT_MISSING",
                        message=f"Scene {scene.scene_number} is missing layout '{scene.layout_name}'.",
                    )
                )
            if not avatar_enabled:
                if scene.avatar_enabled or scene.avatar_actions or scene.lip_sync_instruction:
                    violations.append(
                        GateViolation(
                            code="VIDEO_NO_AVATAR_VIOLATION",
                            message=f"Scene {scene.scene_number} retained avatar or lip-sync fields in no-avatar mode.",
                        )
                    )
                if "Avatar Position & Size:" in block or "Lip-Sync Instruction:" in block:
                    violations.append(
                        GateViolation(
                            code="VIDEO_NO_AVATAR_PROMPT_LEAK",
                            message=f"Scene {scene.scene_number} rendered on-screen avatar lines in no-avatar mode.",
                        )
                    )
            else:
                expected_pos = f"position={scene.avatar_position}, size={scene.avatar_size}"
                if expected_pos not in block:
                    violations.append(
                        GateViolation(
                            code="VIDEO_AVATAR_PLACEMENT_MISSING",
                            message=f"Scene {scene.scene_number} is missing '{expected_pos}'.",
                        )
                    )
                if not scene.lip_sync_instruction or "Lip-Sync Instruction:" not in block:
                    violations.append(
                        GateViolation(
                            code="VIDEO_LIP_SYNC_MISSING",
                            message=f"Scene {scene.scene_number} is missing lip-sync instruction.",
                        )
                    )

    return TraceabilityGateResult(passed=not violations, violations=violations)


def enforce_video_prompt_gate(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    video_plan: VideoScriptPlan,
    compiled_video_prompt: str,
) -> TraceabilityGateResult:
    """Fail closed unless the Colossyan prompt passes video traceability checks."""
    result = validate_video_prompt(
        package,
        slide_plan,
        video_plan,
        compiled_video_prompt,
    )
    if not result.passed:
        summary = "; ".join(f"[{v.code}] {v.message}" for v in result.violations)
        raise TraceabilityGateError(f"Video prompt validation failed closed: {summary}")
    return result
