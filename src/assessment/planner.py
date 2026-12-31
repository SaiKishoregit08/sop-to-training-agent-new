"""Strategy resolution, Bloom/difficulty/question-type mapping, and dynamic blueprint planning."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .classifier import classify_requirement, deduplicate_requirements
from .rules import (
    VALID_RIGOR,
    extract_upstream_kxtr,
    load_rules,
    resolve_category_profile,
    resolve_item_kx,
)

RIGOR_ORDER = {r: i for i, r in enumerate(VALID_RIGOR)}


def _largest_remainder_counts(ratios: dict[str, float], total: int) -> dict[str, int]:
    """Convert normalized ratios into integer target counts summing exactly to total."""
    if total <= 0 or not ratios:
        return {k: 0 for k in ratios}
    weight_sum = sum(max(0.0, v) for v in ratios.values()) or 1.0
    raw = {k: (max(0.0, v) / weight_sum) * total for k, v in ratios.items()}
    floored = {k: int(v) for k, v in raw.items()}
    remainder = total - sum(floored.values())
    for k in sorted(raw, key=lambda name: -(raw[name] - floored[name]))[:remainder]:
        floored[k] += 1
    return floored


def compute_priority(
    req: dict[str, Any],
    cls_res: dict[str, Any],
    k_val: str | None,
    rules: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """Deterministic priority score (0-100), tier, mandate, and legacy priority."""
    pr_cfg = rules["base"]["priority_rules"]
    primary = cls_res["primary_classification"]
    secondary = cls_res["secondary_classification"]

    class_weight = float(pr_cfg["class_risk_weights"].get(primary, 15))
    class_weight += float(profile.get("class_priority_offsets", {}).get(primary, 0))

    bonuses_cfg = pr_cfg["signal_bonuses"]
    signal_bonus = 0.0
    if cls_res["has_failure_action"]:
        signal_bonus += float(bonuses_cfg.get("has_failure_action", 0))
    if req.get("presentation") == "warning_callout" and not cls_res["is_scope_exclusion"]:
        signal_bonus += float(bonuses_cfg.get("warning_callout", 0))
    if req.get("presentation") == "decision_flowchart":
        signal_bonus += float(bonuses_cfg.get("decision_flowchart", 0))
    if req.get("structured_parameters"):
        signal_bonus += float(bonuses_cfg.get("has_structured_parameters", 0))
    if req.get("exceptions") and not cls_res["is_scope_exclusion"]:
        signal_bonus += float(bonuses_cfg.get("has_non_scope_exceptions", 0))
    if secondary in pr_cfg.get("secondary_risk_classes", []):
        signal_bonus += float(bonuses_cfg.get("secondary_risk_class", 0))

    if k_val is not None:
        k_weight = float(pr_cfg["k_weights"][k_val])
        raw_score = round(k_weight + class_weight + signal_bonus)
        priority_score = min(100, max(0, raw_score))
        priority_basis = f"upstream_criticality({k_val})_and_content_signals"
        mandate = pr_cfg["k_to_coverage_mandate"][k_val]
    else:
        max_heur = int(pr_cfg.get("max_heuristic_score_when_k_missing", 95))
        raw_score = round(class_weight + signal_bonus)
        priority_score = min(max_heur, max(0, raw_score))
        priority_basis = "heuristic_content_signals_only_k_missing"
        mandate = "UNSPECIFIED"

    thresholds = pr_cfg["tier_thresholds"]
    if k_val == "K4" or priority_score >= int(thresholds["CRITICAL"]):
        tier = "CRITICAL"
    elif priority_score >= int(thresholds["HIGH"]):
        tier = "HIGH"
    elif priority_score >= int(thresholds["MEDIUM"]):
        tier = "MEDIUM"
    else:
        tier = "LOW"

    legacy_priority = int(pr_cfg["tier_to_legacy_priority"][tier])
    return {
        "priority_score": priority_score,
        "priority_tier": tier,
        "priority": legacy_priority,
        "priority_basis": priority_basis,
        "coverage_mandate": mandate,
    }


def select_difficulty_and_bloom(
    req: dict[str, Any],
    cls_res: dict[str, Any],
    x_val: str | None,
    rigor: str,
    rules: dict[str, Any],
) -> dict[str, Any]:
    """Deterministic difficulty and Bloom's Taxonomy level selection (not all scenarios are advanced)."""
    diff_cfg = rules["base"]["complexity_and_difficulty_rules"]
    bloom_cfg = rules["base"]["bloom_rules"]
    primary = cls_res["primary_classification"]
    struct_idx = int(cls_res["structural_complexity_index"])
    params = req.get("structured_parameters") or []
    has_exc_or_fail = cls_res["has_failure_action"] or (bool(req.get("exceptions")) and not cls_res["is_scope_exclusion"])

    if x_val is not None:
        x_base = int(diff_cfg["x_tier_base_index"][x_val])
        eff_idx = round((x_base + struct_idx) / 2)
        difficulty_basis = f"upstream_complexity({x_val})_and_structural_rules"
    else:
        eff_idx = struct_idx
        difficulty_basis = "heuristic_structural_proxy_x_missing"

    thresholds = diff_cfg["structural_proxy_thresholds"]
    adv_eligible = primary in set(diff_cfg.get("advanced_eligible_classes", []))
    is_compound_rule = (
        eff_idx >= int(thresholds.get("advanced_compound_min_index", 3))
        and len(params) >= int(thresholds.get("advanced_compound_min_params", 2))
        and has_exc_or_fail
    )
    if ((eff_idx >= int(thresholds["advanced_min_index"]) or is_compound_rule) and adv_eligible) or x_val == "X4":
        difficulty = "advanced"
    elif eff_idx >= int(thresholds["intermediate_min_index"]):
        difficulty = "intermediate"
    else:
        difficulty = "basic"

    b_map = bloom_cfg["class_bloom_map"].get(primary, {"default": "Understand", "low": "Remember", "high": "Apply"})
    if difficulty == "basic" or rigor == "TR1":
        bloom_level = b_map["low"]
        bloom_reason = f"class={primary} paired with {difficulty} difficulty / {rigor}"
    elif difficulty == "advanced" or (rigor == "TR5" and primary != "foundational_knowledge"):
        bloom_level = b_map["high"]
        bloom_reason = f"class={primary} elevated by {difficulty} compound complexity / {rigor}"
    else:
        bloom_level = b_map["default"]
        bloom_reason = f"class={primary} default cognitive alignment under {rigor}"

    return {
        "difficulty": difficulty,
        "difficulty_basis": difficulty_basis,
        "effective_complexity_index": eff_idx,
        "bloom_level": bloom_level,
        "bloom_verbs": list(bloom_cfg["verbs"].get(bloom_level, [])),
        "bloom_rationale": bloom_reason,
    }


def select_question_type(
    req: dict[str, Any],
    cls_res: dict[str, Any],
    rigor: str,
    rules: dict[str, Any],
) -> tuple[str, str]:
    """Select question type using configurable rules; sequence requires actual procedural order."""
    qt_cfg = rules["base"]["question_type_rules"]
    disambig = rules["base"]["content_classes"].get("disambiguation_rules", {})
    primary = cls_res["primary_classification"]
    secondary = cls_res["secondary_classification"]
    actual_order = bool(cls_res["actual_procedural_order"])
    statement = str(req.get("statement") or "")
    section = str(req.get("source", {}).get("section") or "")
    params = req.get("structured_parameters") or []
    non_scope_exc = [e for e in (req.get("exceptions") or []) if e and not str(e).lower().startswith("does not cover")]
    is_overview_purpose = bool(
        re.search(disambig.get("purpose_intro_section_pattern", r"^1\.0\b|\bpurpose\b"), section, re.I)
        and not params
        and not non_scope_exc
        and not req.get("failure_action")
    )

    # Count discrete clauses/list items for multiple_select gating
    split_items = [p.strip() for p in re.split(qt_cfg["multi_item_pattern"], statement) if p.strip()]
    is_multi_item = len(split_items) >= int(qt_cfg.get("min_multi_items_for_multiselect", 3))

    for rule in qt_cfg["rules"]:
        if primary not in rule["primary"]:
            continue
        if "secondary" in rule and secondary not in rule["secondary"]:
            continue
        if "requires_procedural_order" in rule and actual_order != bool(rule["requires_procedural_order"]):
            continue
        if rule.get("requires_multi_item") and not is_multi_item:
            continue
        if "min_structured_parameters" in rule and len(params) < int(rule["min_structured_parameters"]):
            continue
        if "min_rigor" in rule and RIGOR_ORDER.get(rigor, 2) < RIGOR_ORDER.get(rule["min_rigor"], 2):
            continue

        qtype = rule["question_type"]
        if qtype == "sequence" and not actual_order:
            continue
        if qtype == "scenario" and (cls_res.get("is_scope_exclusion") or is_overview_purpose):
            continue
        return qtype, rule["rationale"]

    return "single_choice", "Fallback single_choice selection."


def resolve_strategy(
    upstream: dict[str, Any],
    pool_size: int,
    k4_count: int,
    coverage_target_count: int,
    requested_count: int | None,
    rules: dict[str, Any],
) -> dict[str, Any]:
    """Compute TR/K/X assessment strategy, coverage-driven dynamic count, and target quotas."""
    base = rules["base"]
    doc_tr = upstream["document_training_rigor"]
    rigor_used = doc_tr if doc_tr in base["training_rigor_strategies"] else "TR3"
    rigor_fallback = doc_tr is None
    tr_cfg = base["training_rigor_strategies"][rigor_used]

    doc_k = upstream["document_criticality"]
    doc_x = upstream["document_complexity"]
    dq_cfg = base["dynamic_quantity_rules"]

    ref_pool = max(1, int(dq_cfg.get("default_reference_pool_size", 45)))
    size_factor = min(
        float(dq_cfg.get("size_factor_max", 1.35)),
        max(float(dq_cfg.get("size_factor_min", 0.75)), pool_size / ref_pool),
    )
    k_mult = float(dq_cfg.get("k_present_multiplier", {}).get(doc_k, 1.0)) if doc_k else 1.0
    raw_rec = round(int(tr_cfg["base_count"]) * size_factor * k_mult)
    size_bounded = min(int(tr_cfg["max_count"]), max(int(tr_cfg["min_count"]), raw_rec))
    cov_driven = 0
    if dq_cfg.get("coverage_driven_planning", False):
        cov_driven = min(int(tr_cfg["max_count"]), max(int(tr_cfg["min_count"]), coverage_target_count))
    hard_cap = int(dq_cfg.get("hard_cap", 40))
    recommended_count = min(pool_size, hard_cap, max(size_bounded, cov_driven, k4_count))

    if requested_count is None:
        target_count = recommended_count
        quantity_mode = "dynamic_coverage_driven_auto"
    else:
        target_count = min(int(requested_count), pool_size)
        quantity_mode = "explicit_count_override"

    # Difficulty target ratios: blend TR with upstream X only if X is supplied
    tr_diff_ratios = dict(tr_cfg["difficulty_target_ratios"])
    if doc_x is not None:
        x_ratios = base["complexity_and_difficulty_rules"]["x_tier_difficulty_targets"][doc_x]
        diff_ratios = {k: round(0.6 * tr_diff_ratios[k] + 0.4 * x_ratios[k], 4) for k in tr_diff_ratios}
        diff_strategy_basis = f"training_rigor({rigor_used})_blended_with_upstream_complexity({doc_x})"
    else:
        diff_ratios = tr_diff_ratios
        diff_strategy_basis = f"heuristic_training_rigor({rigor_used})_only_x_missing"

    if upstream["has_any_criticality"] and upstream["has_any_complexity"]:
        planning_mode = "UPSTREAM_K_X_TR_ALIGNED"
    elif upstream["has_any_criticality"]:
        planning_mode = "PARTIAL_UPSTREAM_X_MISSING_HEURISTIC_FALLBACK"
    elif upstream["has_any_complexity"]:
        planning_mode = "PARTIAL_UPSTREAM_K_MISSING_HEURISTIC_FALLBACK"
    else:
        planning_mode = "HEURISTIC_FALLBACK_K_X_MISSING"

    return {
        "training_rigor": doc_tr,
        "effective_rigor_profile": rigor_used,
        "rigor_fallback_used": rigor_fallback,
        "rigor_label": tr_cfg["label"],
        "planning_mode": planning_mode,
        "quantity_mode": quantity_mode,
        "requested_questions": requested_count,
        "recommended_questions": recommended_count,
        "planned_questions": target_count,
        "quantity_rationale": (
            f"base={tr_cfg['base_count']} ({rigor_used}), size_factor={size_factor:.2f} "
            f"(unique_pool={pool_size}), coverage_targets={coverage_target_count}, k_multiplier={k_mult:.2f}, k4_floor={k4_count}"
        ),
        "practical_required": None if rigor_fallback else bool(tr_cfg["practical_required"]),
        "practical_eligible_classes": list(tr_cfg["practical_eligible_classes"]),
        "passing_percentage": None,
        "bloom_target_distribution": _largest_remainder_counts(tr_cfg["bloom_target_ratios"], target_count),
        "difficulty_target_distribution": _largest_remainder_counts(diff_ratios, target_count),
        "difficulty_strategy_basis": diff_strategy_basis,
        "priority_strategy_basis": (
            "upstream_criticality_enabled" if upstream["has_any_criticality"] else "heuristic_content_signals_only_k_missing"
        ),
    }


def plan_assessment(
    meta: dict[str, Any],
    classification: dict[str, Any],
    review: dict[str, Any],
    rows: list[dict[str, Any]],
    count: int | None = 20,
    extra_warnings: list[str] | None = None,
    annexures: list[dict[str, Any]] | None = None,
    rules_dir: str | None = None,
) -> dict[str, Any]:
    """Build Assessment Blueprint 2.0 with full classification, pedagogy, quotas, and traceability."""
    if count is not None and count < 1:
        raise ValueError("Question count must be positive")

    rules = load_rules(rules_dir)
    profile = resolve_category_profile(classification, rules)
    upstream = extract_upstream_kxtr(classification, rows)

    unique_rows, excluded, near_dups_and_overlaps = deduplicate_requirements(rows, rules)
    near_dups = [x for x in near_dups_and_overlaps if "near_duplicate_of" in x]
    param_overlaps = [x["cross_module_parameter_overlap"] for x in near_dups_and_overlaps if "cross_module_parameter_overlap" in x]

    rigor_for_items = upstream["document_training_rigor"] or "TR3"
    candidates: list[dict[str, Any]] = []
    kx_warnings = list(upstream["warnings"])

    for r in unique_rows:
        k_val, k_src, x_val, x_src = resolve_item_kx(
            r,
            upstream["document_criticality"],
            upstream["document_complexity"],
            kx_warnings,
        )
        cls_res = classify_requirement(r, rules, profile)
        prio = compute_priority(r, cls_res, k_val, rules, profile)
        ped = select_difficulty_and_bloom(r, cls_res, x_val, rigor_for_items, rules)
        qtype, qt_rationale = select_question_type(r, cls_res, rigor_for_items, rules)

        sel_score = prio["priority_score"] - (30 if r.get("is_near_duplicate") else 0)
        candidates.append(
            {
                "requirement_id": r["req_id"],
                "module_id": r["module_id"],
                "module_key": r.get("module_key"),
                "module_title": r["module_title"],
                "source": r["source"],
                "objective": f"{ped['bloom_level']} requirement for: {r['group_label']}",
                "primary_classification": cls_res["primary_classification"],
                "secondary_classification": cls_res["secondary_classification"],
                "content_type": cls_res["legacy_content_type"],
                "classification_scores": cls_res["classification_scores"],
                "classification_reasons": cls_res["classification_reasons"],
                "actual_procedural_order": cls_res["actual_procedural_order"],
                "order_nature": cls_res["order_nature"],
                "procedural_order_reasons": cls_res["procedural_order_reasons"],
                "is_scope_exclusion": cls_res["is_scope_exclusion"],
                "is_near_duplicate": bool(r.get("is_near_duplicate", False)),
                "near_duplicate_of": r.get("near_duplicate_of"),
                "suggested_type": qtype,
                "question_type_rationale": qt_rationale,
                "bloom_level": ped["bloom_level"],
                "bloom_verbs": ped["bloom_verbs"],
                "bloom_rationale": ped["bloom_rationale"],
                "criticality": k_val,
                "criticality_source": k_src,
                "complexity": x_val,
                "complexity_source": x_src,
                "structural_complexity_index": cls_res["structural_complexity_index"],
                "difficulty": ped["difficulty"],
                "difficulty_basis": ped["difficulty_basis"],
                "priority_score": prio["priority_score"],
                "priority": prio["priority"],
                "priority_tier": prio["priority_tier"],
                "priority_basis": prio["priority_basis"],
                "coverage_mandate": prio["coverage_mandate"],
                "_selection_score": sel_score,
                "evidence": r,
            }
        )

    k4_items = [c for c in candidates if c["coverage_mandate"] == "MANDATORY"]
    dq_cfg = rules["base"]["dynamic_quantity_rules"]
    cov_target_classes = set(dq_cfg.get("coverage_target_classes", []))
    min_proc_score = int(dq_cfg.get("important_procedural_min_score", 34))

    def _is_important_requirement(c: dict[str, Any]) -> bool:
        if c["is_near_duplicate"]:
            return False
        return bool(
            c["priority_tier"] in ("HIGH", "CRITICAL")
            or c["coverage_mandate"] in ("MANDATORY", "HIGH")
            or c["primary_classification"] in ("safety_compliance", "decision_exception")
            or (c["primary_classification"] == "critical_parameter" and c["priority_score"] >= 40)
            or (
                c["primary_classification"] == "procedural_sequence"
                and (c["actual_procedural_order"] or c["priority_score"] >= min_proc_score)
            )
        )

    cov_targets = [
        c
        for c in candidates
        if not c["is_near_duplicate"]
        and (
            (c["primary_classification"] in cov_target_classes and (c["primary_classification"] != "procedural_sequence" or _is_important_requirement(c)))
            or c["coverage_mandate"] in ("MANDATORY", "HIGH")
        )
    ]
    # Add 4-slot allowance for documentation/role/foundational balance
    coverage_target_count = len(cov_targets) + 4
    strategy = resolve_strategy(upstream, len(candidates), len(k4_items), coverage_target_count, count, rules)
    target_count = strategy["planned_questions"]

    # Quota-guided stratified selection
    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    module_order = list(dict.fromkeys(r["module_id"] for r in unique_rows))

    def _pick(cand: dict[str, Any], reason: str) -> None:
        cand["selection_reason"] = reason
        selected.append(cand)
        selected_ids.add(cand["requirement_id"])

    # Pass 1: Mandatory (K4) items sorted by selection score
    for c in sorted(k4_items, key=lambda x: (-x["_selection_score"], x["requirement_id"])):
        if len(selected) >= target_count:
            break
        _pick(c, "mandatory_criticality_k4")

    # Pass 2: Module floor (at least 1 item per module when slots allow)
    for mid in module_order:
        if len(selected) >= target_count:
            break
        if any(s["module_id"] == mid for s in selected):
            continue
        mod_pool = [c for c in candidates if c["module_id"] == mid and c["requirement_id"] not in selected_ids]
        if mod_pool:
            best = max(mod_pool, key=lambda x: (x["_selection_score"], -len(x["requirement_id"])))
            _pick(best, "module_coverage_floor")

    # Pass 3: Quota-guided greedy optimization for remaining slots
    bloom_target = dict(strategy["bloom_target_distribution"])
    diff_target = dict(strategy["difficulty_target_distribution"])
    while len(selected) < target_count:
        remaining = [c for c in candidates if c["requirement_id"] not in selected_ids]
        if not remaining:
            break
        cur_bloom = Counter(s["bloom_level"] for s in selected)
        cur_diff = Counter(s["difficulty"] for s in selected)
        cur_mod = Counter(s["module_id"] for s in selected)
        cur_cls = Counter(s["primary_classification"] for s in selected)

        def _utility(c: dict[str, Any]) -> tuple[float, str]:
            b_need = max(0, bloom_target.get(c["bloom_level"], 0) - cur_bloom[c["bloom_level"]])
            d_need = max(0, diff_target.get(c["difficulty"], 0) - cur_diff[c["difficulty"]])
            mod_count = cur_mod[c["module_id"]]
            mod_bonus = 8.0 / (1 + mod_count) - (3.0 * max(0, mod_count - 4))
            cls_bonus = 6.0 / (1 + cur_cls[c["primary_classification"]]) if c["primary_classification"] in (
                "safety_compliance", "decision_exception", "critical_parameter", "procedural_sequence"
            ) else 0.0
            imp_bonus = 15.0 if _is_important_requirement(c) else 0.0
            score = float(c["_selection_score"]) + imp_bonus + (12.0 * min(1, b_need)) + (10.0 * min(1, d_need)) + mod_bonus + cls_bonus
            return (score, c["requirement_id"])

        best = max(remaining, key=lambda c: (_utility(c)[0], -module_order.index(c["module_id"]), c["requirement_id"]))
        _pick(best, "priority_and_quota_fit")

    # Sort selected items cleanly by module order then descending priority_score
    mod_rank = {mid: i for i, mid in enumerate(module_order)}
    selected.sort(key=lambda c: (mod_rank.get(c["module_id"], 999), -c["priority_score"], c["requirement_id"]))
    for idx, item in enumerate(selected, 1):
        item["question_id"] = f"Q{idx:03d}"
        item.pop("_selection_score", None)

    unselected = [c for c in candidates if c["requirement_id"] not in selected_ids]
    for c in unselected:
        c.pop("_selection_score", None)

    # Practical eligible classes can be overridden per category+TR
    practical_classes = profile.get("tr_practical_class_overrides", {}).get(
        strategy["effective_rigor_profile"],
        strategy["practical_eligible_classes"],
    )
    strategy["practical_eligible_classes"] = list(practical_classes)

    # Compute achieved distributions and mandatory coverage status
    strategy["bloom_achieved_distribution"] = dict(Counter(s["bloom_level"] for s in selected))
    strategy["difficulty_achieved_distribution"] = dict(Counter(s["difficulty"] for s in selected))
    strategy["question_type_achieved_distribution"] = dict(Counter(s["suggested_type"] for s in selected))
    strategy["primary_classification_achieved"] = dict(Counter(s["primary_classification"] for s in selected))

    covered_modules = [m for m in module_order if any(s["module_id"] == m for s in selected)]
    k4_selected_count = sum(1 for s in selected if s["coverage_mandate"] == "MANDATORY")
    k4_met = None if not upstream["has_any_criticality"] else (k4_selected_count == len(k4_items))
    all_modules_covered = len(covered_modules) == len(module_order)
    mandatory_complete = (k4_met is not False) and all_modules_covered

    blocking_coverage_reasons: list[str] = []
    if k4_met is False:
        blocking_coverage_reasons.append(f"Incomplete mandatory K4 coverage: {k4_selected_count}/{len(k4_items)} covered.")
    if not all_modules_covered:
        missing_mods = sorted(set(module_order) - set(covered_modules))
        blocking_coverage_reasons.append(f"Incomplete module coverage: missing {', '.join(missing_mods)}.")

    all_warnings = list(extra_warnings or []) + kx_warnings
    if profile["fallback_to_default"]:
        all_warnings.append(
            f"Category {classification.get('category_code')} uses fallback default profile ({profile['profile_status']})."
        )

    all_cls_counts = Counter(c["primary_classification"] for c in candidates)
    sel_cls_counts = Counter(s["primary_classification"] for s in selected)
    class_coverage = {
        cls_name: {
            "total": all_cls_counts.get(cls_name, 0),
            "selected": sel_cls_counts.get(cls_name, 0),
            "coverage_pct": round(100.0 * sel_cls_counts.get(cls_name, 0) / all_cls_counts[cls_name], 1)
            if all_cls_counts.get(cls_name, 0)
            else 100.0,
        }
        for cls_name in rules["base"]["content_classes"]["ordered_classes"]
    }
    high_prio_total = [c for c in candidates if c["priority_tier"] in ("HIGH", "CRITICAL")]
    high_prio_selected = [s for s in selected if s["priority_tier"] in ("HIGH", "CRITICAL")]
    important_all = [c for c in candidates if _is_important_requirement(c)]
    important_unselected = [
        {
            "requirement_id": c["requirement_id"],
            "module_id": c["module_id"],
            "primary_classification": c["primary_classification"],
            "secondary_classification": c["secondary_classification"],
            "priority_tier": c["priority_tier"],
            "priority_score": c["priority_score"],
            "actual_procedural_order": c["actual_procedural_order"],
            "statement": c["evidence"]["statement"],
            "reason": "near_duplicate_deprioritized" if c["is_near_duplicate"] else "tr_limit_or_module_quota_cap",
        }
        for c in unselected
        if _is_important_requirement(c)
        or c["priority_tier"] in ("HIGH", "CRITICAL")
        or c["primary_classification"] in ("safety_compliance", "decision_exception")
        or (c["primary_classification"] == "critical_parameter" and c["priority_score"] >= 40)
    ]

    rigor_cfg = rules["base"]["training_rigor_strategies"][strategy["effective_rigor_profile"]]
    tr_max = int(rigor_cfg["max_count"])
    tr_conflict_detected = bool(
        important_unselected
        and strategy["quantity_mode"] == "dynamic_coverage_driven_auto"
        and (coverage_target_count > tr_max or target_count >= tr_max)
    )
    tr_limit_coverage_conflict = {
        "conflict_detected": tr_conflict_detected,
        "effective_rigor_profile": strategy["effective_rigor_profile"],
        "tr_min_count": int(rigor_cfg["min_count"]),
        "tr_max_count": tr_max,
        "coverage_target_count": coverage_target_count,
        "planned_questions": target_count,
        "total_important_requirements": len(important_all),
        "selected_important_requirements": len(important_all) - sum(
            1 for c in important_unselected if c["reason"] != "near_duplicate_deprioritized"
        ),
        "unselected_important_count": len(important_unselected),
        "unselected_important_requirement_ids": [x["requirement_id"] for x in important_unselected],
        "recommended_question_budget_to_clear": min(len(candidates), max(coverage_target_count, len(important_all) + 3)),
        "proposed_resolutions": list(dq_cfg.get("tr_conflict_resolution_options", [])) if tr_conflict_detected else [],
    }
    if tr_conflict_detected:
        all_warnings.append(
            f"TR limit conflict: {strategy['effective_rigor_profile']} max_count={tr_max} left "
            f"{len(important_unselected)} important requirement(s) unselected in quiz "
            f"({', '.join(x['requirement_id'] for x in important_unselected)})."
        )

    return {
        "schema_version": "2.0",
        "engine_version": "0.2.0",
        "config_status": rules["base"].get("config_status", "POC_DEFAULT_PENDING_SME_REVIEW"),
        "document": meta,
        "classification": {
            **classification,
            "criticality": upstream["document_criticality"],
            "complexity": upstream["document_complexity"],
            "criticality_status": "SUPPLIED_UPSTREAM" if upstream["document_criticality"] else "MISSING_UPSTREAM",
            "complexity_status": "SUPPLIED_UPSTREAM" if upstream["document_complexity"] else "MISSING_UPSTREAM",
        },
        "synthetic": review.get("is_synthetic_test_fixture", False),
        "restrictions": review.get("document_restrictions", []),
        "status": "DRAFT_REVIEW_ONLY",
        "rule_profile": {
            "category_code": profile["category_code"],
            "structure_code": profile["structure_code"],
            "profile_id": profile["profile_id"],
            "profile_status": profile["profile_status"],
            "fallback_to_default": profile["fallback_to_default"],
            "config_version": profile["config_version"],
            "config_status": profile["config_status"],
        },
        "assessment_strategy": strategy,
        "missing_upstream_inputs": upstream["missing_upstream_inputs"],
        "policy": {
            "requested_questions": count,
            "recommended_questions": strategy["recommended_questions"],
            "planned_questions": target_count,
            "passing_percentage": None,
            "practical_required": strategy["practical_required"],
            "k4_mandatory_coverage_met": k4_met,
            "all_modules_covered": all_modules_covered,
            "mandatory_coverage_complete": mandatory_complete,
            "coverage_blocking_reasons": blocking_coverage_reasons,
            "tr_limit_coverage_conflict": tr_limit_coverage_conflict,
        },
        "items": selected,
        "coverage_summary": {
            "eligible_modules": module_order,
            "covered_modules": covered_modules,
            "total_unique_assessable": len(candidates),
            "selected_count": len(selected),
            "k4_total": len(k4_items),
            "k4_selected": k4_selected_count,
            "high_priority_total": len(high_prio_total),
            "high_priority_selected": len(high_prio_selected),
            "content_class_coverage": class_coverage,
            "important_unselected_requirements": important_unselected,
            "tr_limit_coverage_conflict": tr_limit_coverage_conflict,
            "all_classified_requirements": [
                {
                    "requirement_id": c["requirement_id"],
                    "module_id": c["module_id"],
                    "module_key": c["module_key"],
                    "primary_classification": c["primary_classification"],
                    "secondary_classification": c["secondary_classification"],
                    "classification_scores": c["classification_scores"],
                    "classification_reasons": c["classification_reasons"],
                    "suggested_type": c["suggested_type"],
                    "question_type_rationale": c["question_type_rationale"],
                    "actual_procedural_order": c["actual_procedural_order"],
                    "order_nature": c["order_nature"],
                    "bloom_level": c["bloom_level"],
                    "difficulty": c["difficulty"],
                    "difficulty_basis": c["difficulty_basis"],
                    "priority_score": c["priority_score"],
                    "priority_tier": c["priority_tier"],
                    "priority_basis": c["priority_basis"],
                    "criticality": c["criticality"],
                    "complexity": c["complexity"],
                    "is_near_duplicate": c["is_near_duplicate"],
                    "near_duplicate_of": c["near_duplicate_of"],
                    "selected_question_id": next(
                        (s["question_id"] for s in selected if s["requirement_id"] == c["requirement_id"]),
                        None,
                    ),
                    "requirement_snapshot": {
                        "statement": c["evidence"]["statement"],
                        "structured_parameters": c["evidence"].get("structured_parameters", []),
                        "exceptions": c["evidence"].get("exceptions", []),
                    },
                }
                for c in candidates
            ],
            "unselected_reasons": [
                {
                    "requirement_id": c["requirement_id"],
                    "module_id": c["module_id"],
                    "primary_classification": c["primary_classification"],
                    "priority_score": c["priority_score"],
                    "reason": "near_duplicate_deprioritized" if c["is_near_duplicate"] else "lower_priority_or_quota_filled",
                }
                for c in unselected
            ],
        },
        "unselected_requirement_ids": [c["requirement_id"] for c in unselected],
        "excluded": excluded,
        "near_duplicates_flagged": near_dups,
        "cross_module_parameter_overlaps": param_overlaps,
        "input_warnings": all_warnings,
        "annexures": annexures or [],
    }
