"""Cited instructional handoff for experimental analysis runs."""
from typing import Literal

from src.core.schemas import SourceCitation
from src.prompt_engine.training_content import _understand_requirement, supported_wording
from .contracts import Frozen
from .evidence_index import build
from .reconciliation import TEACH


class InstructionalUnit(Frozen):
    requirement_id: str
    evidence_ids: tuple[str, ...]
    source: SourceCitation
    wording: str
    limits: tuple[str, ...]
    exceptions: tuple[str, ...]
    fact_ids: tuple[str, ...]
    visual_ids: tuple[str, ...]


class InstructionalHandoff(Frozen):
    version: Literal["1.0"] = "1.0"
    source_digest: str
    watermark: str
    grounding: str
    units: tuple[InstructionalUnit, ...]
    unresolved_ids: tuple[str, ...]
    ineligible_ids: tuple[str, ...]
    supporting_ids: tuple[str, ...]
    excluded_ids: tuple[str, ...]
    annexure_ids: tuple[str, ...]
    ready_for_experimental_design: bool


def build_handoff(package, settings, result, *, grounding=None):
    """Materialize whole cited requirements from the validated package."""
    inventory = build(package, settings, grounding)
    if inventory != result.inventory:
        raise ValueError("Handoff source and eligibility must match the analyzed inventory")
    decisions = {d.id: d for d in result.decisions}
    evidence = {u.id: u for u in inventory.units if u.eligible}
    if decisions.keys() != evidence.keys() or len(decisions) != len(result.decisions):
        raise ValueError("Handoff requires one decision per eligible evidence unit")
    by_parent = {}
    unresolved = {d.id for d in decisions.values() if d.final == "REVIEW_REQUIRED"}
    for key, unit in evidence.items():
        d = decisions[key]
        expected = (unit.parent, unit.citation, unit.mandatory, tuple(f[0] for f in unit.facts))
        if (d.parent, d.citation, d.mandatory, d.protected) != expected:
            raise ValueError("Decision provenance differs from source evidence")
        if unit.mandatory and d.final not in TEACH:
            unresolved.add(key)
        by_parent.setdefault(unit.parent, []).append(unit)

    rows = []
    for module in package.modules:
        for requirement in module.requirements:
            parts = by_parent.get(requirement.req_id, [])
            selected = [u for u in parts if decisions[u.id].final in TEACH]
            if not selected:
                continue
            if len(selected) != len(parts):
                unresolved.update(u.id for u in parts)
                continue
            understanding = _understand_requirement(module.module_id, requirement)
            if not supported_wording(requirement, understanding, [requirement.statement], "mode_a_baseline"):
                raise ValueError("Source wording failed instructional verification")
            rows.append(InstructionalUnit(requirement_id=requirement.req_id,
                                          evidence_ids=tuple(u.id for u in parts), source=requirement.source,
                                          wording=requirement.statement, limits=tuple(requirement.verbatim_limits),
                                          exceptions=tuple(requirement.exceptions),
                                          fact_ids=tuple(f[0] for f in parts[0].facts),
                                          visual_ids=tuple(requirement.visual_asset_ids)))
    # Annexures remain in the original inventory. They cannot be silently promoted to teaching rows.
    unresolved.update(u.id for u in evidence.values()
                      if u.module == "annex" and decisions[u.id].final in TEACH)
    return InstructionalHandoff(
        source_digest=inventory.digest, watermark=inventory.watermark, grounding=inventory.grounding,
        units=tuple(rows), unresolved_ids=tuple(sorted(unresolved)),
        ineligible_ids=tuple(u.id for u in inventory.units if not u.eligible),
        supporting_ids=tuple(d.id for d in result.decisions if d.final == "SUPPORTING_REFERENCE"),
        excluded_ids=tuple(d.id for d in result.decisions if d.final == "EXCLUDE_NON_INSTRUCTIONAL"),
        annexure_ids=tuple(a.annexure_id for a in package.annexures),
        ready_for_experimental_design=bool(rows and inventory.grounding == "PASS" and not unresolved
                                           and not inventory.inaccessible),
    )
