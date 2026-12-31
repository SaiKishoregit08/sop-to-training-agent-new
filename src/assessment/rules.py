"""Configuration loader, category profile resolver, and upstream K/X/TR extractor."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parent / "config"
VALID_CRITICALITY = ("K1", "K2", "K3", "K4")
VALID_COMPLEXITY = ("X1", "X2", "X3", "X4")
VALID_RIGOR = ("TR1", "TR2", "TR3", "TR4", "TR5")


@lru_cache(maxsize=4)
def load_rules(config_dir: str | None = None) -> dict[str, Any]:
    """Load base rules and category profiles from configurable JSON files."""
    base_dir = Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR
    base_rules = json.loads((base_dir / "base_rules.json").read_text(encoding="utf-8"))
    category_profiles = json.loads((base_dir / "category_profiles.json").read_text(encoding="utf-8"))
    return {"base": base_rules, "profiles": category_profiles}


def resolve_category_profile(classification: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    """Resolve category-specific rule overlays with inheritance from default_profile."""
    profiles_cfg = rules["profiles"]
    default_profile = profiles_cfg["default_profile"]
    categories = profiles_cfg.get("categories", {})

    cat_code = classification.get("category_code")
    struct_code = classification.get("structure_code")

    matched = categories.get(cat_code) if cat_code else None
    if matched is None and struct_code:
        matched = next(
            (cfg for cfg in categories.values() if cfg.get("structure_code") == struct_code),
            None,
        )

    if matched is None:
        return {
            "category_code": cat_code,
            "structure_code": struct_code,
            "profile_id": default_profile["profile_id"],
            "profile_status": "FALLBACK_TO_DEFAULT_UNRECOGNIZED_CATEGORY",
            "fallback_to_default": True,
            "class_priority_offsets": dict(default_profile.get("class_priority_offsets", {})),
            "extra_keyword_rules": dict(default_profile.get("extra_keyword_rules", {})),
            "tr_practical_class_overrides": dict(default_profile.get("tr_practical_class_overrides", {})),
            "config_version": profiles_cfg.get("config_version"),
            "config_status": profiles_cfg.get("config_status"),
        }

    merged_offsets = dict(default_profile.get("class_priority_offsets", {}))
    merged_offsets.update(matched.get("class_priority_offsets", {}))

    merged_keywords: dict[str, list[dict[str, Any]]] = {
        k: list(v) for k, v in default_profile.get("extra_keyword_rules", {}).items()
    }
    for k, entries in matched.get("extra_keyword_rules", {}).items():
        merged_keywords.setdefault(k, []).extend(entries)

    merged_practical = dict(default_profile.get("tr_practical_class_overrides", {}))
    merged_practical.update(matched.get("tr_practical_class_overrides", {}))

    fallback = matched.get("profile_status", "").startswith("FALLBACK_TO_DEFAULT")
    return {
        "category_code": cat_code,
        "structure_code": struct_code or matched.get("structure_code"),
        "profile_id": matched["profile_id"],
        "profile_status": matched.get("profile_status", "ACTIVE_POC_DEFAULT"),
        "fallback_to_default": fallback,
        "class_priority_offsets": merged_offsets,
        "extra_keyword_rules": merged_keywords,
        "tr_practical_class_overrides": merged_practical,
        "config_version": profiles_cfg.get("config_version"),
        "config_status": profiles_cfg.get("config_status"),
    }


def _validated_token(value: Any, allowed: tuple[str, ...], field_name: str, warnings: list[str]) -> str | None:
    """Preserve upstream token verbatim if valid; never invent or coerce invalid values."""
    if value is None:
        return None
    if isinstance(value, str) and value in allowed:
        return value
    warnings.append(f"Invalid upstream {field_name} value {value!r}; expected one of {allowed}. Preserved as null.")
    return None


def extract_upstream_kxtr(
    classification: dict[str, Any],
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Extract upstream K1-K4, X1-X4, and TR1-TR5 verbatim without inventing missing values."""
    warnings: list[str] = []
    doc_k = _validated_token(classification.get("criticality"), VALID_CRITICALITY, "classification.criticality", warnings)
    doc_x = _validated_token(classification.get("complexity"), VALID_COMPLEXITY, "classification.complexity", warnings)
    doc_tr = _validated_token(classification.get("training_rigor"), VALID_RIGOR, "classification.training_rigor", warnings)

    item_k_present = any(r.get("criticality") in VALID_CRITICALITY for r in rows)
    item_x_present = any(r.get("complexity") in VALID_COMPLEXITY for r in rows)

    missing_upstream_inputs: list[dict[str, Any]] = []
    if doc_k is None and not item_k_present:
        missing_upstream_inputs.append(
            {
                "field": "criticality",
                "expected_locations": ["classification.criticality", "modules[*].requirements[*].criticality"],
                "expected_values": list(VALID_CRITICALITY),
                "impact": "Using explicitly labelled heuristic content risk scoring; K4 mandatory coverage cannot be enforced.",
            }
        )
    if doc_x is None and not item_x_present:
        missing_upstream_inputs.append(
            {
                "field": "complexity",
                "expected_locations": ["classification.complexity", "modules[*].requirements[*].complexity"],
                "expected_values": list(VALID_COMPLEXITY),
                "impact": "Using explicitly labelled structural complexity proxy for difficulty planning.",
            }
        )
    if doc_tr is None:
        missing_upstream_inputs.append(
            {
                "field": "training_rigor",
                "expected_locations": ["classification.training_rigor"],
                "expected_values": list(VALID_RIGOR),
                "impact": "Training rigor missing; falling back to conservative TR3 POC default strategy with null practical flag.",
            }
        )

    return {
        "document_criticality": doc_k,
        "document_complexity": doc_x,
        "document_training_rigor": doc_tr,
        "has_any_criticality": doc_k is not None or item_k_present,
        "has_any_complexity": doc_x is not None or item_x_present,
        "missing_upstream_inputs": missing_upstream_inputs,
        "warnings": warnings,
    }


def resolve_item_kx(
    req: dict[str, Any],
    doc_k: str | None,
    doc_x: str | None,
    warnings: list[str],
) -> tuple[str | None, str, str | None, str]:
    """Resolve per-requirement K and X verbatim from requirement, module, or document level."""
    req_k = _validated_token(req.get("criticality"), VALID_CRITICALITY, f"{req['req_id']}.criticality", warnings)
    mod_k = _validated_token(req.get("module_criticality"), VALID_CRITICALITY, f"{req['module_id']}.criticality", warnings)
    if req_k is not None:
        k_val, k_src = req_k, "UPSTREAM_REQUIREMENT"
    elif mod_k is not None:
        k_val, k_src = mod_k, "UPSTREAM_MODULE"
    elif doc_k is not None:
        k_val, k_src = doc_k, "UPSTREAM_DOCUMENT"
    else:
        k_val, k_src = None, "MISSING_UPSTREAM"

    req_x = _validated_token(req.get("complexity"), VALID_COMPLEXITY, f"{req['req_id']}.complexity", warnings)
    mod_x = _validated_token(req.get("module_complexity"), VALID_COMPLEXITY, f"{req['module_id']}.complexity", warnings)
    if req_x is not None:
        x_val, x_src = req_x, "UPSTREAM_REQUIREMENT"
    elif mod_x is not None:
        x_val, x_src = mod_x, "UPSTREAM_MODULE"
    elif doc_x is not None:
        x_val, x_src = doc_x, "UPSTREAM_DOCUMENT"
    else:
        x_val, x_src = None, "MISSING_UPSTREAM"

    return k_val, k_src, x_val, x_src
