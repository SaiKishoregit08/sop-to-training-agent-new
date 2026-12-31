"""Three-mode summarization benchmark runner (Mode A, Mode B, Mode C)."""

from __future__ import annotations

import re
from typing import Any

from pydantic import Field

from src.api.main import PromptPipelineResponse, run_deterministic_prompt_stages
from src.core.config import Settings
from src.core.schemas import IntermediateJSONPackage, StrictContractModel
from src.prompt_engine.training_content import SummarizationMode


class BenchmarkModeResult(StrictContractModel):
    """Telemetry and quality metrics for one SOP evaluated under one summarization mode."""

    sop_id: str
    subcategory_code: str
    mode: SummarizationMode
    total_slides: int
    total_prompt_chars: int
    visible_learner_words: int
    max_words_per_slide: int
    avg_words_per_slide: float
    original_word_count: int
    transformed_word_count: int
    visible_word_reduction_pct: float
    essential_a1_count: int
    essential_a2_count: int
    supporting_b_count: int
    reference_c_count: int
    consolidated_groups_count: int
    verbatim_fallback_count: int
    protected_facts_passed: int
    protected_facts_checked: int
    propositions_passed: int
    propositions_checked: int
    validation_passed: bool
    llm_invocations: int = 0
    llm_candidates: int = 0
    llm_accepted: int = 0
    llm_rejected_fallback: int = 0
    latency_ms: float = 0.0
    estimated_prompt_tokens: int = 0
    estimated_completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    per_slide_words: list[tuple[str, int]] = Field(default_factory=list)


_CHROME_PREFIXES = (
    "- **Slide Type:**",
    "- **Title:**",
    "- **Subtitle:**",
    "- **Metadata Block:**",
    "- **Layout:**",
    "- **Visual Guidance:**",
    "- **Part:**",
    "- **Watermark:**",
    "- **Visual Assets:**",
    "- **Footer Citation:**",
    "- **Source citation:**",
    "- Department:",
    "- Approval Status:",
    "| ---",
)


def measure_visible_learner_words(compiled_prompt: str) -> tuple[int, int, float, list[tuple[str, int]]]:
    """Measure visible learner-facing words per slide, excluding prompt instructions and metadata."""
    marker = "## 3. Slide-by-Slide Generation Plan"
    sec3 = compiled_prompt[compiled_prompt.index(marker) :]
    slide_blocks = re.split(r"(?=^### Slide \d+\b)", sec3, flags=re.MULTILINE)[1:]
    per_slide: list[tuple[str, int]] = []

    for blk in slide_blocks:
        lines = blk.splitlines()
        title = lines[0].strip()
        vis_w = 0
        for ln in lines[1:]:
            s = ln.strip()
            if not s or s == "---" or s.startswith(_CHROME_PREFIXES):
                continue
            if s.startswith("|") and s.endswith("|"):
                cells = [c.strip() for c in s[1:-1].split("|")]
                if cells and ("p. " in cells[-1] or cells[-1] == "Source"):
                    vis_w += sum(len(c.split()) for c in cells[:-1])
                else:
                    vis_w += sum(len(c.split()) for c in cells)
            else:
                vis_w += len(s.split())
        per_slide.append((title, vis_w))

    content_counts = [w for _, w in per_slide if w > 0]
    total_vis = sum(content_counts)
    max_vis = max(content_counts, default=0)
    avg_vis = round(total_vis / len(content_counts), 1) if content_counts else 0.0
    return total_vis, max_vis, avg_vis, per_slide


def _run_mode(
    package: IntermediateJSONPackage,
    settings: Settings,
    mode: SummarizationMode,
) -> PromptPipelineResponse:
    return run_deterministic_prompt_stages(
        package,
        settings,
        use_training_arrangement=True,
        summarize_training_content=True,
        use_llm_summarization=(mode == "mode_c_hybrid_llm"),
        summarization_mode=mode,
    )


def run_three_mode_benchmark(
    packages: list[IntermediateJSONPackage],
    settings: Settings,
    *,
    modes: tuple[SummarizationMode, ...] = (
        "mode_a_baseline",
        "mode_b_deterministic",
        "mode_c_hybrid_llm",
    ),
) -> list[BenchmarkModeResult]:
    """Evaluate all requested modes across identical Intermediate JSON inputs."""
    results: list[BenchmarkModeResult] = []
    for pkg in packages:
        baseline_vis_words: int | None = None
        for mode in modes:
            res = _run_mode(pkg, settings, mode)
            tc = res.training_content
            val = res.content_validation_report
            assert tc is not None and val is not None
            vis_total, vis_max, vis_avg, per_slide = measure_visible_learner_words(
                res.compiled_prompt_markdown
            )
            if baseline_vis_words is None:
                baseline_vis_words = vis_total
            reduction_pct = (
                round(((baseline_vis_words - vis_total) / baseline_vis_words) * 100.0, 2)
                if baseline_vis_words > 0
                else 0.0
            )
            stats = tc.summary_stats
            telem: dict[str, Any] = tc.telemetry or {}
            results.append(
                BenchmarkModeResult(
                    sop_id=pkg.document_metadata.sop_id,
                    subcategory_code=pkg.classification.subcategory_code,
                    mode=mode,
                    total_slides=res.total_slides,
                    total_prompt_chars=len(res.compiled_prompt_markdown),
                    visible_learner_words=vis_total,
                    max_words_per_slide=vis_max,
                    avg_words_per_slide=vis_avg,
                    original_word_count=stats.get("original_word_count", 0),
                    transformed_word_count=stats.get("transformed_word_count", 0),
                    visible_word_reduction_pct=reduction_pct,
                    essential_a1_count=stats.get("essential_priority_a1", 0),
                    essential_a2_count=stats.get("essential_priority_a2", 0),
                    supporting_b_count=stats.get("supporting_priority_b", 0),
                    reference_c_count=stats.get("reference_priority_c", 0),
                    consolidated_groups_count=stats.get("consolidated_groups_count", 0),
                    verbatim_fallback_count=stats.get("verbatim_fallback_count", 0),
                    protected_facts_passed=val.protected_facts_passed,
                    protected_facts_checked=val.protected_facts_checked,
                    propositions_passed=val.propositions_passed,
                    propositions_checked=val.propositions_checked,
                    validation_passed=res.traceability_passed and val.passed,
                    llm_invocations=int(telem.get("llm_invocations", 0)),
                    llm_candidates=int(telem.get("llm_candidates", 0)),
                    llm_accepted=int(telem.get("llm_accepted", 0)),
                    llm_rejected_fallback=int(telem.get("llm_rejected_fallback", 0)),
                    latency_ms=float(telem.get("latency_ms", 0.0)),
                    estimated_prompt_tokens=int(telem.get("estimated_prompt_tokens", 0)),
                    estimated_completion_tokens=int(telem.get("estimated_completion_tokens", 0)),
                    estimated_cost_usd=float(telem.get("estimated_cost_usd", 0.0)),
                    per_slide_words=per_slide,
                )
            )
    return results
