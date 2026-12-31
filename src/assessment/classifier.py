"""Multi-signal primary/secondary content classification, procedural order detection, and deduplication."""
from __future__ import annotations

import re
from typing import Any


def normalize_text(text: str) -> str:
    """Normalize text for exact duplicate detection."""
    return re.sub(r"\W+", " ", text.lower()).strip()


def content_tokens(text: str, stopwords: set[str]) -> set[str]:
    """Extract normalized non-stopword tokens for near-duplicate matching."""
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return {t for t in tokens if t not in stopwords and len(t) > 1}


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    """Compute Jaccard similarity between two token sets."""
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def has_failure_action_any_level(req: dict[str, Any]) -> bool:
    """Check both requirement-level and parameter-level failure_action fields."""
    if req.get("failure_action"):
        return True
    return any(bool(p.get("failure_action")) for p in req.get("structured_parameters", []))


def is_scope_exclusion(req: dict[str, Any], disambig_cfg: dict[str, Any]) -> bool:
    """Detect whether exceptions represent a Purpose/Scope boundary rather than an operational rule."""
    exceptions = req.get("exceptions") or []
    if not exceptions:
        return False
    section = str((req.get("source") or {}).get("section") or "")
    group_label = str(req.get("group_label") or "")
    sec_pat = disambig_cfg["scope_section_pattern"]
    exc_pat = disambig_cfg["scope_exception_pattern"]
    in_scope_section = bool(re.search(sec_pat, section, re.I) or re.search(sec_pat, group_label, re.I))
    exc_text = " ".join(str(e) for e in exceptions)
    return in_scope_section and bool(re.search(exc_pat, exc_text, re.I))


def detect_procedural_order(req: dict[str, Any], proc_cfg: dict[str, Any]) -> tuple[bool, str, list[str]]:
    """Verify whether the source establishes a true sequential order vs simultaneous/conditional activities."""
    module_key = str(req.get("module_key") or "").lower()
    group_label = str(req.get("group_label") or "")
    statement = str(req.get("statement") or "")
    reasons: list[str] = []

    if module_key in {m.lower() for m in proc_cfg.get("excluded_module_keys", [])}:
        return False, "non_ordered", [f"excluded_module_key:{module_key}"]
    for pat in proc_cfg.get("excluded_group_label_patterns", []):
        if re.search(pat, group_label, re.I):
            return False, "non_ordered", [f"excluded_group_label:{group_label}"]

    cond_pat = proc_cfg.get("conditional_gate_pattern", r"^\s*(if|unless|whenever)\b")
    if re.search(cond_pat, statement, re.I):
        return False, "conditional", ["conditional_gate_statement"]

    verbs = proc_cfg.get("imperative_action_verbs", [])
    verb_pat = r"(?:^|[.;:,]\s*|\band\s+|\bthen\s+|\bbefore\s+|\bafter\s+|\bto\s+)(?:" + "|".join(re.escape(v) for v in verbs) + r")\b"
    action_matches = re.findall(verb_pat, statement, re.I)
    action_count = len(action_matches)

    explicit_pat = proc_cfg["explicit_order_pattern"]
    explicit_matches = re.findall(explicit_pat, statement, re.I)
    has_explicit = bool(explicit_matches)

    sep = proc_cfg.get("parallel_clause_separator", ";")
    has_parallel_semicolon = sep in statement and not has_explicit

    min_with = int(proc_cfg.get("min_action_clauses_with_explicit_marker", 3))
    min_without = int(proc_cfg.get("min_action_clauses_without_explicit_marker", 3))

    if has_parallel_semicolon:
        # Parallel clauses separated by ';' without explicit temporal markers are simultaneous/independent checks.
        sub_clauses = [c.strip() for c in statement.split(sep) if c.strip()]
        if all(len(re.findall(verb_pat, sc, re.I)) < min_without for sc in sub_clauses):
            return False, "simultaneous_or_parallel", [f"parallel_semicolon_clauses({len(sub_clauses)})_without_temporal_marker"]

    if has_explicit and action_count >= min_with:
        reasons.append(f"explicit_order_marker({explicit_matches[0].strip().lower()})+actions({action_count})")
        return True, "sequential", reasons
    if action_count >= min_without and not has_parallel_semicolon:
        reasons.append(f"multi_step_action_chain({action_count})")
        return True, "sequential", reasons

    if re.search(r"\b(while|simultaneously|at the same time|during)\b", statement, re.I):
        return False, "simultaneous_or_parallel", [f"simultaneous_activity(actions={action_count})"]

    return False, "non_ordered", [f"insufficient_procedural_order(actions={action_count},explicit={has_explicit})"]


def compute_structural_complexity(
    req: dict[str, Any],
    secondary_class: str | None,
    actual_order: bool,
    scope_excl: bool,
) -> int:
    """Compute a deterministic 0-4 structural complexity proxy (never labeled X1-X4)."""
    score = 0
    params = req.get("structured_parameters") or []
    limits = req.get("verbatim_limits") or []
    if len(params) >= 2:
        score += 2
    elif len(params) == 1 or limits:
        score += 1

    statement = str(req.get("statement") or "")
    has_cond = bool(re.search(r"\b(if|unless|when|whenever|except|provided)\b", statement, re.I))
    has_non_scope_exc = bool(req.get("exceptions")) and not scope_excl
    if has_failure_action_any_level(req) or has_non_scope_exc or has_cond:
        score += 1

    if actual_order or secondary_class is not None or req.get("presentation") == "decision_flowchart":
        score += 1

    return min(4, max(0, score))


def _add_score(
    scores: dict[str, float],
    reasons: list[str],
    cls_name: str,
    delta: float,
    reason_tag: str,
) -> None:
    if cls_name not in scores or delta == 0:
        return
    scores[cls_name] += delta
    reasons.append(f"{reason_tag}->{cls_name}({delta:+.2f})")


def classify_requirement(
    req: dict[str, Any],
    rules: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """Classify a requirement into primary and secondary content classes with decision trace."""
    base = rules["base"]
    cls_cfg = base["content_classes"]
    sig_cfg = base["classification_signals"]
    disambig_cfg = sig_cfg["disambiguation_rules"]
    ordered_classes: list[str] = cls_cfg["ordered_classes"]

    scores: dict[str, float] = {c: 0.0 for c in ordered_classes}
    reasons: list[str] = []

    module_key = str(req.get("module_key") or "")
    presentation = str(req.get("presentation") or "")
    group_label = str(req.get("group_label") or "")
    statement = str(req.get("statement") or "")
    exceptions = req.get("exceptions") or []
    params = req.get("structured_parameters") or []
    limits = req.get("verbatim_limits") or []
    scope_excl = is_scope_exclusion(req, disambig_cfg)
    failure_present = has_failure_action_any_level(req)

    # 1. Module key weights
    for cls_name, w in sig_cfg["module_key_weights"].get(module_key, {}).items():
        _add_score(scores, reasons, cls_name, w, f"module_key:{module_key}")

    # 2. Presentation weights
    for cls_name, w in sig_cfg["presentation_weights"].get(presentation, {}).items():
        _add_score(scores, reasons, cls_name, w, f"presentation:{presentation}")

    # 3. Structured fields
    sf = sig_cfg["structured_field_weights"]
    if params:
        for cls_name, w in sf["has_structured_parameters"].items():
            _add_score(scores, reasons, cls_name, w, "field:structured_parameters")
        if len(params) >= int(sf.get("multi_structured_parameters_threshold", 2)):
            for cls_name, w in sf.get("multi_structured_parameters_bonus", {}).items():
                _add_score(scores, reasons, cls_name, w, f"field:multi_params({len(params)})")
    elif limits:
        for cls_name, w in sf["has_verbatim_limits_only"].items():
            _add_score(scores, reasons, cls_name, w, "field:verbatim_limits")

    if failure_present:
        for cls_name, w in sf["has_failure_action_any_level"].items():
            _add_score(scores, reasons, cls_name, w, "field:failure_action")

    if exceptions and not scope_excl:
        for cls_name, w in sf["has_non_scope_exceptions"].items():
            _add_score(scores, reasons, cls_name, w, "field:non_scope_exceptions")

    if req.get("preconditions"):
        for cls_name, w in sf["has_preconditions"].items():
            _add_score(scores, reasons, cls_name, w, "field:preconditions")

    if req.get("responsible_role"):
        for cls_name, w in sf["has_responsible_role"].items():
            _add_score(scores, reasons, cls_name, w, "field:responsible_role")

    # 4. Parameter kind weights (deduplicated per parameter_kind per requirement)
    seen_pkinds: set[str] = set()
    for p in params:
        pk = p.get("parameter_kind")
        if pk and pk not in seen_pkinds:
            seen_pkinds.add(pk)
            for cls_name, w in sig_cfg["parameter_kind_weights"].get(pk, {}).items():
                _add_score(scores, reasons, cls_name, w, f"param_kind:{pk}")

    # 5. Keyword patterns (base + category profile overlay, capped per class)
    searchable_text = " | ".join(
        [
            statement,
            group_label,
            " ".join(str(e) for e in exceptions),
            str(req.get("failure_action") or ""),
            " ".join(str(p.get("failure_action") or "") for p in params),
        ]
    )
    kw_caps = sig_cfg.get("keyword_caps", {})
    combined_kw: dict[str, list[dict[str, Any]]] = {
        c: list(sig_cfg.get("keyword_rules", {}).get(c, [])) for c in ordered_classes
    }
    for c, extra_list in profile.get("extra_keyword_rules", {}).items():
        combined_kw.setdefault(c, []).extend(extra_list)

    for cls_name, patterns in combined_kw.items():
        kw_total = 0.0
        cap = float(kw_caps.get(cls_name, 0.45))
        for pat_entry in patterns:
            if re.search(pat_entry["pattern"], searchable_text, re.I):
                allowed = max(0.0, cap - kw_total)
                delta = min(float(pat_entry["weight"]), allowed)
                if delta > 0:
                    kw_total += delta
                    _add_score(scores, reasons, cls_name, delta, f"keyword:{pat_entry['id']}")

    # 6. Contextual disambiguation rules
    if scope_excl:
        for cls_name, w in disambig_cfg["scope_adjustments"].items():
            _add_score(scores, reasons, cls_name, w, "disambig:scope_exclusion")

    section_str = str((req.get("source") or {}).get("section") or "")
    purpose_pat = disambig_cfg.get("purpose_intro_section_pattern")
    if (
        purpose_pat
        and re.search(purpose_pat, section_str, re.I)
        and not params
        and not failure_present
        and not re.search(r"\b(never|prohibited|must not)\b", statement, re.I)
    ):
        for cls_name, w in disambig_cfg.get("purpose_intro_adjustments", {}).items():
            _add_score(scores, reasons, cls_name, w, "disambig:purpose_intro")

    exc_prohib_pat = disambig_cfg.get("exception_prohibition_pattern")
    if exceptions and not scope_excl and exc_prohib_pat:
        exc_joined = " ".join(str(e) for e in exceptions)
        if re.search(exc_prohib_pat, exc_joined, re.I):
            _add_score(
                scores,
                reasons,
                "safety_compliance",
                float(disambig_cfg.get("exception_prohibition_safety_boost", 0.0)),
                "disambig:exception_prohibition",
            )

    if module_key in disambig_cfg.get("records_module_keys", []) and presentation == "step_sequence":
        _add_score(
            scores,
            reasons,
            "procedural_sequence",
            float(disambig_cfg["records_step_sequence_suppression"]),
            "disambig:records_step_sequence",
        )

    if re.search(disambig_cfg["responsibility_group_pattern"], group_label, re.I) and req.get("responsible_role"):
        for cls_name, w in disambig_cfg["responsibility_adjustments"].items():
            _add_score(scores, reasons, cls_name, w, "disambig:responsibility_overview")

    eq_cfg = disambig_cfg.get("equipment_table_knowledge_boost", {})
    if module_key == eq_cfg.get("module_key") and presentation == eq_cfg.get("presentation") and not params:
        _add_score(
            scores,
            reasons,
            "foundational_knowledge",
            float(eq_cfg.get("foundational_knowledge", 0.0)),
            "disambig:equipment_inventory_table",
        )

    # Clamp and round scores
    max_score = float(cls_cfg.get("max_class_score", 1.0))
    final_scores = {c: round(min(max_score, max(0.0, scores[c])), 4) for c in ordered_classes}

    # Rank classes deterministically using score descending, then tie-break order
    order_idx = {c: idx for idx, c in enumerate(ordered_classes)}
    ranked = sorted(ordered_classes, key=lambda c: (-final_scores[c], order_idx[c]))

    top_class = ranked[0]
    top_score = final_scores[top_class]
    if top_score < float(cls_cfg.get("min_primary_score", 0.25)):
        primary = cls_cfg.get("fallback_class", "foundational_knowledge")
        reasons.append(f"fallback->{primary}(top_score={top_score})")
        primary_score = final_scores[primary]
    else:
        primary = top_class
        primary_score = top_score

    secondary: str | None = None
    sec_candidates = [c for c in ranked if c != primary]
    if sec_candidates:
        cand = sec_candidates[0]
        cand_score = final_scores[cand]
        if cand_score >= float(cls_cfg.get("secondary_min_score", 0.35)) and cand_score >= float(
            cls_cfg.get("secondary_min_ratio_to_primary", 0.40)
        ) * max(primary_score, 1e-9):
            secondary = cand

    actual_order, order_nature, order_reasons = detect_procedural_order(req, base["procedural_order_rules"])
    struct_idx = compute_structural_complexity(req, secondary, actual_order, scope_excl)

    return {
        "primary_classification": primary,
        "secondary_classification": secondary,
        "legacy_content_type": cls_cfg["legacy_aliases"][primary],
        "classification_scores": final_scores,
        "classification_reasons": reasons,
        "actual_procedural_order": actual_order,
        "order_nature": order_nature,
        "procedural_order_reasons": order_reasons,
        "is_scope_exclusion": scope_excl,
        "has_failure_action": failure_present,
        "structural_complexity_index": struct_idx,
    }


def deduplicate_requirements(
    rows: list[dict[str, Any]],
    rules: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Exclude exact normalized duplicates and flag near-duplicates / cross-module parameter overlaps."""
    dedup_cfg = rules["base"]["deduplication_rules"]
    threshold = float(dedup_cfg.get("near_duplicate_jaccard_threshold", 0.78))
    stopwords = set(dedup_cfg.get("stopwords", []))

    unique_rows: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    near_duplicates: list[dict[str, Any]] = []
    seen_exact: dict[str, str] = {}
    seen_tokens: list[tuple[str, set[str]]] = []
    param_registry: dict[tuple[str, str, str], list[str]] = {}

    for r in rows:
        stmt = r["statement"]
        key = normalize_text(stmt)
        if key in seen_exact:
            excluded.append(
                {
                    "req_id": r["req_id"],
                    "reason": "exact normalized duplicate",
                    "duplicate_of": seen_exact[key],
                }
            )
            continue
        seen_exact[key] = r["req_id"]

        toks = content_tokens(stmt, stopwords)
        matched_near: tuple[str, float] | None = None
        for prev_id, prev_toks in seen_tokens:
            sim = jaccard_similarity(toks, prev_toks)
            if sim >= threshold:
                matched_near = (prev_id, round(sim, 3))
                break

        row_copy = dict(r)
        if matched_near is not None:
            row_copy["is_near_duplicate"] = True
            row_copy["near_duplicate_of"] = matched_near[0]
            near_duplicates.append(
                {
                    "req_id": r["req_id"],
                    "near_duplicate_of": matched_near[0],
                    "similarity": matched_near[1],
                    "action": "deprioritized_in_planning",
                }
            )
        else:
            row_copy["is_near_duplicate"] = False
            row_copy["near_duplicate_of"] = None

        seen_tokens.append((r["req_id"], toks))

        for p in r.get("structured_parameters", []):
            sig = (str(p.get("parameter_kind") or ""), str(p.get("value") or ""), str(p.get("unit") or ""))
            if any(sig):
                param_registry.setdefault(sig, []).append(r["req_id"])

        unique_rows.append(row_copy)

    overlaps = [
        {"parameter_signature": {"kind": k[0], "value": k[1], "unit": k[2]}, "req_ids": ids}
        for k, ids in param_registry.items()
        if len(ids) > 1
    ]
    return unique_rows, excluded, near_duplicates + [{"cross_module_parameter_overlap": o} for o in overlaps]
