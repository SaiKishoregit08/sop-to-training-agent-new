"""Read only validated structured evidence. Keep complete parent wording and provenance."""
import hashlib
import re

from src.core.schemas import IntermediateJSONPackage
from src.prompt_engine.claim_alignment import is_binding, clauses
from src.prompt_engine.eligibility import evaluate_eligibility
from src.prompt_engine.training_content import _understand_requirement, _extract_protected_facts, table_fields
from .contracts import EvidenceUnit, Inventory


def split(text):
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", text) if s] or [text]


def protection_signals(module_id, req, priority, signals, fields, facts):
    """Identify the existing parent-level reasons for retaining an evidence unit."""
    statement = req.statement.strip()
    flags = {
        "essential_priority": priority == "A",
        "structured_fields": bool(fields),
        "protected_facts": bool(facts),
        "binding_language": is_binding(req.statement),
        "proposition_modality": bool(set(signals) - {"supporting"}),
        "explicit_exception": bool(req.exceptions),
        "verbatim_limit": bool(req.verbatim_limits),
        "protected_module": module_id in {"M02", "M04", "M07"},
        "structured_clause": any(c[0] != "assertion" for c in clauses(req.statement)),
        "directive_or_scope_shape": bool(re.search(
            r"^(?:[A-Za-z-]+\s+(?:the|each|every|both|your|all|an?)\s+)|"
            r"\b(?:applies to|covers|means|unless|until|only (?:on|if)|exception to)\b", statement, re.I)),
        "timed_action_shape": bool(re.match(
            r"^[A-Za-z-]+\s+\w+ing\s+(?:during|until|when|while|before|after)\s+\S", statement, re.I)),
    }
    return tuple(name for name, applies in flags.items() if applies)


def build(package: IntermediateJSONPackage, settings, grounding=None) -> Inventory:
    raw = package.model_dump_json()
    pkg = IntermediateJSONPackage.model_validate_json(raw)
    gate = evaluate_eligibility(pkg, settings)
    if grounding is not None and (grounding.status != "PASS" or not grounding.passed
                                  or grounding.sop_id != pkg.document_metadata.sop_id):
        raise ValueError("Shadow analysis requires passing supplied grounding")
    ids = tuple(r.req_id for group in gate.eligible_requirements_by_module.values() for r in group)
    units = []
    assets = {v.asset_id for v in pkg.visual_asset_manifest}
    missing = set()
    for module in pkg.modules:
        for req in module.requirements:
            u = _understand_requirement(module.module_id, req)
            facts = tuple((f.fact_id, f.kind, f.text) for f in _extract_protected_facts(req, u.main_topic, u))
            fields = tuple((f"{req.req_id}/field/{i}", k, v) for i, (k, v) in enumerate(table_fields(req), 1))
            missing.update(set(req.visual_asset_ids) - assets)
            signals = tuple(dict.fromkeys(p.modality for p in u.propositions))
            mandatory = bool(protection_signals(module.module_id, req, u.priority, signals, fields, facts))
            contested = (mandatory and module.module_id not in {"M02", "M04", "M07"}
                         and not (fields or req.exceptions or req.verbatim_limits or req.visual_asset_ids)
                         and all(len(f[2].split()) == 1 and f[1] == "retention_rule" for f in facts)
                         and re.fullmatch(r"[A-Za-z-]+(?: [a-z-]+){2,5}\.?", req.statement.strip())
                         and not re.search(r"\b(?:must|shall|should|may|do|not|if|never|only|the|a|an|all|"
                                           r"each|both|this|every|before|after|until|during|to|without)\b",
                                           req.statement, re.I))
            protection = "contested" if contested else "confirmed" if mandatory else "unmarked"
            parts = [req.statement] if fields else split(req.statement)
            for i, part in enumerate(parts, 1):
                units.append(EvidenceUnit(
                    id=f"{req.req_id}/{i}", parent=req.req_id, module=module.module_id,
                    citation=u.source_citation, label=req.group_label, text=part, original=req.statement,
                    eligible=req.req_id in ids, mandatory=mandatory, protection=protection, facts=facts, fields=fields,
                    limits=tuple(req.verbatim_limits), exceptions=tuple(req.exceptions),
                    visuals=tuple(req.visual_asset_ids), signals=signals))
    cited = "\n".join(f"{r.statement} {r.source.section}" for group in gate.eligible_requirements_by_module.values()
                      for r in group)
    for a in pkg.annexures:
        text = f"{a.title}. {a.purpose}"
        # An eligible requirement that names the form already carries its duty. Hold only an uncited binding form.
        binding = is_binding(a.purpose) and not re.search(
            rf"(?<![\w-]){re.escape(a.annexure_id)}(?![\w-])", cited, re.I)
        units.append(EvidenceUnit(id=f"annex/{a.annexure_id}", parent=a.annexure_id, module="annex",
                                  citation=f"{a.source.section} | p. {a.source.page}-{a.source.page_end or a.source.page}",
                                  label=a.title, text=text, original=text, eligible=True,
                                  mandatory=binding, protection="confirmed" if binding else "unmarked", facts=()))
    if len({u.id for u in units}) != len(units):
        raise ValueError("Duplicate evidence identity")
    return Inventory(digest=hashlib.sha256(raw.encode()).hexdigest(), source_schema=pkg.schema_version,
                     source_json=raw, grounding=grounding.status if grounding else "UNAVAILABLE",
                     grounding_json=grounding.model_dump_json() if grounding else None,
                     watermark=gate.watermark_banner, eligible_ids=ids,
                     inaccessible=tuple(sorted(missing)), units=tuple(units))
