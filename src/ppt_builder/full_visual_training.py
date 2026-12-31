"""Phase 10 teaching, storyboard and adaptive layout for a complete grounded SOP."""

from dataclasses import dataclass
from itertools import groupby
import re

from src.core.config import Settings
from src.core.instructional_evidence import AnnexureCriterion
from src.core.schemas import IntermediateJSONPackage
from src.core.source_visuals import SourceVisualInventory
from src.ppt_builder.adaptive_visual_layout import ResolvedVisualPagePlan, resolve_visual_page_plan
from src.ppt_builder.composition import compose_lessons
from src.ppt_builder.instructional_designer import source_categories
from src.ppt_builder.teaching_units import (
    ActivityScope, AnnexureRow, TeachingLine, TeachingProposal, TeachingProposalBatch,
    TeachingTransformation, TeachingUnitError, TeachingUnitPlan,
    _teaching_boundaries, apply_teaching_proposals, prepare_teaching_units, suggest_teaching_units,
)
from src.ppt_builder.visual_rendering import VisualRenderResult, render_visual_powerpoint
from src.ppt_builder.visual_spec import VisualSlideSpec, VisualValidationResult
from src.ppt_builder.visual_storyboard import _SCOPED_MAXIMUM, build_visual_slide_spec
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.training_content import SummarizationMode, TrainingContentPackage, prepare_training_content
from src.validation.source_grounding_gate import SourceGroundingReport
from src.validation.visual_spec import require_verified_visual_spec, validate_visual_slide_spec


@dataclass(frozen=True)
class FullVisualTraining:
    baseline: TeachingUnitPlan
    transformation: TeachingTransformation
    semantic_validation: VisualValidationResult
    spec: VisualSlideSpec
    resolved: ResolvedVisualPagePlan
    rendered: VisualRenderResult


def complete_activity_scope(package: IntermediateJSONPackage, settings: Settings,
                            criteria: tuple[AnnexureCriterion, ...]) -> tuple[ActivityScope, ...]:
    """Keep verified connections intact and group neighboring clauses from the same lesson and section."""
    eligibility = evaluate_eligibility(package, settings)
    essential = frozenset(key for key, kind in source_categories(package).items() if kind == "A")
    lessons = compose_lessons(eligibility, criteria, essential_ids=essential)
    scopes = []
    assigned_rows = set()
    for lesson in lessons:
        def topic(entry):
            section = entry.primary.source.section
            if lesson.kind == "scope":
                return lesson.kind
            if lesson.kind == "safety" and (number := re.match(r"^\d+", section)):
                return number[0]
            return section

        for _, same_section in groupby(lesson.entries, key=topic):
            pending = []

            def flush():
                if not pending:
                    return
                ids = tuple(req.req_id for item in pending for req in (item.primary, *item.aliases))
                rows = []
                for entry in pending:
                    for criterion in entry.criteria:
                        key = (criterion.annexure_id, criterion.page, criterion.table_id, criterion.row)
                        if key not in assigned_rows:
                            rows.append(AnnexureRow(annexure_id=key[0], page=key[1], table_id=key[2], row=key[3]))
                            assigned_rows.add(key)
                sequence = lesson.kind in {"readiness", "procedure", "decision", "control"}
                scopes.append(ActivityScope(sequence=ids if sequence else (), references=() if sequence else ids,
                                            annexure_rows=tuple(rows)))
                pending.clear()

            for entry in same_section:
                connected = bool(_teaching_boundaries(entry.primary, True))
                # Graphs and scoped limits need their own connected teaching space.
                isolate = connected or bool(_SCOPED_MAXIMUM.fullmatch(entry.primary.statement))
                if pending and (isolate or len(pending) >= 5
                                or lesson.kind != "scope" and (pending[-1].primary.req_id in essential) != (
                                    entry.primary.req_id in essential)):
                    flush()
                pending.append(entry)
                if isolate:
                    flush()
            flush()
    included = [key for scope in scopes for key in (*scope.sequence, *scope.references)]
    if len(included) != len(set(included)) or set(included) != set(source_categories(package)):
        raise TeachingUnitError("Full-document scope did not enumerate every eligible source requirement exactly once.")
    return tuple(scopes)


def _proposals_from_training_content(
    baseline: TeachingUnitPlan,
    training_content: TrainingContentPackage,
) -> TeachingProposalBatch | None:
    """Adapt validated TeachingContentPackage summaries into unit-level TeachingProposals."""
    tp_by_req = {
        rid: tp
        for tp in training_content.teaching_points
        for rid in tp.source_requirement_ids
    }
    proposals: list[TeachingProposal] = []
    for unit in baseline.units:
        ev_by_id = {ev.evidence_id: ev for ev in unit.evidence}
        lines_by_ev: dict[str, list[TeachingLine]] = {}
        for line in unit.wording:
            lines_by_ev.setdefault(line.evidence_id, []).append(line)
        updated_lines: list[TeachingLine] = []
        changed = False
        for line in unit.wording:
            ev = ev_by_id[line.evidence_id]
            if (
                ev.source_kind == "sop_body"
                and ev.requirement_id
                and len(lines_by_ev.get(line.evidence_id, [])) == 1
                and (tp := tp_by_req.get(ev.requirement_id)) is not None
                and tp.validation_status != "verified_verbatim_fallback"
                and tp.training_text
            ):
                candidate_text = " ".join(tp.training_text).strip() if len(tp.training_text) == 1 else "\n".join(tp.training_text).strip()
                if candidate_text and candidate_text != line.text and len(candidate_text.split()) <= len(line.text.split()):
                    updated_lines.append(line.model_copy(update={"text": candidate_text}))
                    changed = True
                    continue
            updated_lines.append(line)
        if changed:
            proposals.append(TeachingProposal(unit_id=unit.unit_id, wording=tuple(updated_lines)))
        else:
            proposals.append(TeachingProposal(unit_id=unit.unit_id, wording=unit.wording))
    return TeachingProposalBatch(proposals=tuple(proposals)) if proposals else None


def build_full_visual_training(package: IntermediateJSONPackage, grounding: SourceGroundingReport, settings: Settings,
                               inventory: SourceVisualInventory, criteria: tuple[AnnexureCriterion, ...],
                               artwork: dict[str, bytes], *, ai_requested: bool = False,
                               summarization_mode: SummarizationMode | None = None,
                               training_content: TrainingContentPackage | None = None,
                               artifacts: dict | None = None) -> FullVisualTraining:
    """Consume the existing inventory and strict grounding result. No SOP PDF reaches the builder."""
    evidence = artifacts if artifacts is not None else {}
    scope = complete_activity_scope(package, settings, criteria)
    baseline = prepare_teaching_units(package, grounding, settings, scope=scope, annexure_criteria=criteria)
    if baseline.outside_scope_requirement_ids:
        raise TeachingUnitError("The complete teaching plan excludes a verified requirement.")
    if ai_requested and summarization_mode is None:
        transformation = suggest_teaching_units(baseline, settings)
    elif summarization_mode == "mode_a_baseline":
        transformation = apply_teaching_proposals(baseline)
    else:
        resolved_mode: SummarizationMode = summarization_mode or "mode_b_deterministic"
        resolved_tc = training_content or prepare_training_content(
            package,
            evaluate_eligibility(package, settings),
            settings,
            summarization_mode=resolved_mode,
            use_llm=(resolved_mode == "mode_c_hybrid_llm"),
        )
        evidence["FINALIZED_TRAINING_CONTENT.json"] = resolved_tc.model_dump(mode="json")
        batch = _proposals_from_training_content(baseline, resolved_tc)
        transformation = apply_teaching_proposals(baseline, batch)
    plan = transformation.plan
    evidence["TEACHING_UNIT_PLAN.json"] = plan.model_dump(mode="json")
    evidence["TEACHING_CONTENT_VALIDATION.json"] = transformation.model_dump(mode="json", exclude={"plan"})
    pending = build_visual_slide_spec(plan, inventory)
    evidence["VISUAL_SLIDE_SPEC.json"] = pending.model_dump(mode="json")
    semantic = validate_visual_slide_spec(pending, plan, baseline, inventory)
    evidence["VISUAL_SPEC_VALIDATION.json"] = semantic.model_dump(mode="json", exclude={"validated_spec"})
    spec = require_verified_visual_spec(semantic)
    evidence["VISUAL_SLIDE_SPEC.json"] = spec.model_dump(mode="json")
    missing_art = {asset.asset_id for asset in inventory.assets if asset.mandatory} - {
        asset.asset_id for asset in spec.original_visual_references
    }
    if missing_art:
        raise TeachingUnitError(f"Mandatory source artwork requires a verified original placement: {', '.join(sorted(missing_art))}.")
    resolved = resolve_visual_page_plan(spec, plan, baseline, inventory)
    evidence["RESOLVED_PAGE_PLAN.json"] = resolved.model_dump(mode="json")
    rendered = render_visual_powerpoint(spec, plan, baseline, inventory=inventory, original_artwork=artwork,
                                       resolved_plan=resolved)
    return FullVisualTraining(baseline, transformation, semantic, spec, resolved, rendered)
