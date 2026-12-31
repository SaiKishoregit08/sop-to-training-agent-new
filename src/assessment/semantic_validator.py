"""Configurable semantic, cognitive-demand, and content-based coverage validators."""
from __future__ import annotations

import re
from typing import Any

from .classifier import content_tokens, jaccard_similarity, normalize_text

BLOOM_ORDER = {
    "Remember": 1,
    "Understand": 2,
    "Apply": 3,
    "Analyze": 4,
    "Evaluate": 5,
}

DEFAULT_ACTION_VERBS = (
    "abort",
    "halt",
    "stop",
    "retain",
    "notify",
    "initiate",
    "quarantine",
    "tag",
    "place",
    "move",
    "replace",
    "adjust",
    "escalate",
    "affix",
    "log",
    "defer",
    "continue",
    "accept",
    "return",
    "complete",
    "document",
    "perform",
)


def full_requirement_evidence_text(r: dict[str, Any]) -> tuple[str, list[str]]:
    """Assemble full requirement evidence across statement, exceptions, preconditions, failure_action, and parameters."""
    parts: list[str] = []
    fields_used: list[str] = []

    if r.get("statement"):
        parts.append(str(r["statement"]))
        fields_used.append("statement")
    for idx, exc in enumerate(r.get("exceptions") or []):
        if exc:
            parts.append(str(exc))
            fields_used.append(f"exceptions[{idx}]")
    for idx, pre in enumerate(r.get("preconditions") or []):
        if pre:
            parts.append(str(pre))
            fields_used.append(f"preconditions[{idx}]")
    if r.get("failure_action"):
        parts.append(str(r["failure_action"]))
        fields_used.append("failure_action")
    if r.get("responsible_role"):
        parts.append(str(r["responsible_role"]))
        fields_used.append("responsible_role")
    for idx, p in enumerate(r.get("structured_parameters") or []):
        sub = " ".join(
            str(p.get(k))
            for k in ("parameter_name", "parameter_kind", "raw_expression", "evaluation_rule", "applicable_condition", "failure_action")
            if p.get(k)
        )
        if sub.strip():
            parts.append(sub)
            fields_used.append(f"structured_parameters[{idx}]")
    for idx, vl in enumerate(r.get("verbatim_limits") or []):
        if vl:
            parts.append(str(vl))
            fields_used.append(f"verbatim_limits[{idx}]")
    return " | ".join(parts), fields_used


def _extract_numeric_with_units(text: str) -> list[tuple[float, str]]:
    """Extract numeric magnitudes paired with GxP units from text."""
    pat = re.compile(
        r"(?<!\d)(\d+(?:\.\d+)?)\s*(?:(?:-|–|\bto\b)\s*(\d+(?:\.\d+)?))?\s*(?:calendar\s+|cumulative\s+|rolling\s+)?(°C|Pa|bar|kg|mm|cm|N·m|hours?|minutes?|seconds?|days?|years?|%)(?=\s|$|[,.;:)])",
        re.I,
    )
    out: list[tuple[float, str]] = []
    for m in pat.finditer(text):
        unit = m.group(3).lower().rstrip("s") if m.group(3).lower().endswith("s") and m.group(3).lower() != "%" else m.group(3).lower()
        out.append((float(m.group(1)), unit))
        if m.group(2):
            out.append((float(m.group(2)), unit))
    return out


def _parameter_range_and_unit(p: dict[str, Any]) -> tuple[float, float, str] | None:
    """Return inclusive [low, high] and normalized unit for range parameters (e.g., 8-12 mm, '8 to 12', 4.0-4.5 bar)."""
    val_str = f"{p.get('value') or ''} {p.get('raw_expression') or ''}"
    unit = str(p.get("unit") or "").strip().lower()
    if not unit:
        return None
    norm_unit = unit.rstrip("s") if unit.endswith("s") and unit != "%" else unit
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|–|\bto\b)\s*(\d+(?:\.\d+)?)", val_str, re.I)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        if lo < hi:
            return lo, hi, norm_unit
    return None


def _is_mock_stub_text(text: str) -> bool:
    return bool(re.match(r"^(correct(\s+\d+|\s+answer)?|distractor\s+\d+|step\s+[a-z0-9]+|c\d+|d\d+)$", text.strip(), re.I))


def _stem_target_kind(stem: str, sem_cfg: dict[str, Any]) -> str:
    """Infer what semantic category the stem asks for (findings/triggers, actions, role, time/spec, etc.)."""
    s = stem.strip()
    trig_pat = sem_cfg.get(
        "trigger_finding_stem_pattern",
        r"\b(which findings?|what findings?|which triggers?|which conditions? trigger|which observations? indicate|which findings? trigger)\b",
    )
    act_pat = sem_cfg.get(
        "action_stem_pattern",
        r"\b(what (should be done|action|disposition|escalation|response) (is|are) required|which (actions?|disposition|response) (apply|applies|is required|are required|comply)|what must occur)\b",
    )
    purpose_pat = sem_cfg.get(
        "purpose_or_definition_stem_pattern",
        r"\b(stated purpose|what does this sop establish|scope of this sop|intended purpose)\b",
    )
    role_pat = sem_cfg.get(
        "role_stem_pattern",
        r"\b(which (two )?roles?|who is responsible|whose responsibility)\b",
    )
    if re.search(trig_pat, s, re.I):
        return "finding_or_trigger"
    if re.search(purpose_pat, s, re.I):
        return "purpose_or_definition"
    if re.search(act_pat, s, re.I):
        return "action_or_disposition"
    if re.search(role_pat, s, re.I):
        return "role"
    return "general"


def _looks_like_response_action(opt: str, r: dict[str, Any], sem_cfg: dict[str, Any]) -> bool:
    """Detect whether an option states an imperative remediation/response action rather than a finding/trigger."""
    cleaned = re.sub(r"^(you should|must|immediately)\s+", "", opt.strip(), flags=re.I)
    verbs = sem_cfg.get("imperative_response_verbs") or list(DEFAULT_ACTION_VERBS)
    verb_pat = rf"^(?:{'|'.join(re.escape(v) for v in verbs)})\b"
    if not re.match(verb_pat, cleaned, re.I):
        return False

    # Confirm the option lacks condition/trigger framing and matches a response clause after 'If ...,' or failure_action
    if re.match(r"^(if|when|whenever|a\s+|an\s+|bearing|safety|temperature|weight|container)\b", cleaned, re.I):
        return False
    return True


def _looks_like_pure_condition(opt: str, sem_cfg: dict[str, Any]) -> bool:
    """Detect whether an option only describes a symptom/condition without stating any action."""
    cleaned = opt.strip()
    verbs = sem_cfg.get("imperative_response_verbs") or list(DEFAULT_ACTION_VERBS)
    verb_pat = rf"\b(?:{'|'.join(re.escape(v) for v in verbs)})\b"
    if re.search(verb_pat, cleaned, re.I):
        return False
    return bool(re.search(r"\b(fails to|exceeds|drops below|shows signs|lacks a|is punctured|is greater than)\b", cleaned, re.I))


def validate_question_semantics(
    q: dict[str, Any],
    item: dict[str, Any],
    rules: dict[str, Any],
    mode: str,
) -> dict[str, Any]:
    """
    Evaluate 5 semantic dimensions using the full associated requirement as evidence:
    1. Stem clarity & unambiguous target
    2. Every correct option answers the stem
    3. Distractors are genuinely incorrect in context (no valid-range collisions)
    4. Complete answer & explanation supported by full requirement fields
    5. Question type matches actual content
    """
    val_cfg = rules["base"]["validation_rules"]
    sem_cfg = val_cfg.get("semantic_validation_rules", {})
    stopwords = set(rules["base"].get("deduplication_rules", {}).get("stopwords", []))

    qid = str(q.get("question_id") or "")
    typ = str(q.get("question_type") or "")
    stem = str(q.get("question") or "").strip()
    opts = q.get("options") if isinstance(q.get("options"), list) else []
    answers = q.get("correct_answers") if isinstance(q.get("correct_answers"), list) else []
    explanation = str(q.get("explanation") or "").strip()

    r = item["evidence"]
    full_evidence, evidence_fields_used = full_requirement_evidence_text(r)
    ev_norm = normalize_text(full_evidence)
    ev_tokens = content_tokens(full_evidence, stopwords)

    errors: list[str] = []
    warnings: list[str] = []

    checks = {
        "stem_clear": True,
        "answers_match_stem": True,
        "distractors_genuinely_incorrect": True,
        "full_evidence_supported": True,
        "question_type_matches_content": True,
    }

    # 1. Stem clarity & unambiguous phrasing
    min_stem_words = int(sem_cfg.get("min_stem_words", 4))
    ambiguous_pat = sem_cfg.get(
        "ambiguous_stem_pattern",
        r"\b(this requirement|these rules|the above|do something|always/never without context)\b",
    )
    if len(stem.split()) < min_stem_words or (len(stem) < 20 and "?" not in stem):
        checks["stem_clear"] = False
        warnings.append(f"{qid}: stem may be underspecified ({len(stem.split())} words)")
    if re.search(ambiguous_pat, stem, re.I) and mode == "llm":
        checks["stem_clear"] = False
        warnings.append(f"{qid}: vague deictic phrasing in stem ('{stem[:60]}')")

    # 2. Every correct option actually answers the stem's target category
    target_kind = _stem_target_kind(stem, sem_cfg)
    if mode == "llm" and answers:
        for ans in answers:
            if _is_mock_stub_text(ans):
                continue
            if target_kind == "finding_or_trigger" and _looks_like_response_action(ans, r, sem_cfg):
                checks["answers_match_stem"] = False
                errors.append(
                    f"{qid}: semantic answer-type mismatch — stem asks for findings/triggers, "
                    f"but correct option '{ans}' states a remediation/response action"
                )
            elif target_kind == "action_or_disposition" and _looks_like_pure_condition(ans, sem_cfg):
                checks["answers_match_stem"] = False
                errors.append(
                    f"{qid}: semantic answer-type mismatch — stem asks for required action/disposition, "
                    f"but correct option '{ans}' only describes a condition/symptom"
                )
            elif target_kind == "role":
                role_terms = r"(operator|supervisor|handler|quality assurance|qa|engineering|stores|ehs|personnel|technician|reviewer)"
                if not re.search(role_terms, ans, re.I):
                    checks["answers_match_stem"] = False
                    warnings.append(f"{qid}: stem asks for role(s), check option '{ans}'")

    # 3. Incorrect distractors are genuinely incorrect in stated context
    incorrect_opts = [o for o in opts if o not in set(answers)]
    negating_pat = sem_cfg.get(
        "distractor_invalidating_pattern",
        r"\b(not|never|uncalibrated|without|skip|omit|ignore|expired|room-temperature|household|standard cardboard|only|always|all|except|exceed|below|outside)\b",
    )
    if mode == "llm" and incorrect_opts:
        params = r.get("structured_parameters") or []
        param_ranges = [pr for pr in (_parameter_range_and_unit(p) for p in params) if pr is not None]
        for dist in incorrect_opts:
            if _is_mock_stub_text(dist):
                continue
            # Check strict numeric range collisions (distractor states an in-spec value without invalidating context)
            if not re.search(negating_pat, dist, re.I):
                for val, unit in _extract_numeric_with_units(dist):
                    for lo, hi, p_unit in param_ranges:
                        if unit == p_unit and lo < val < hi:
                            checks["distractors_genuinely_incorrect"] = False
                            errors.append(
                                f"{qid}: distractor '{dist}' falls strictly inside valid SOP tolerance [{lo}, {hi}] {p_unit}"
                            )
            # Check if a multi-clause distractor verbatim repeats an unconditional SOP clause without an invalidating qualifier or scoping negation in stem
            d_toks = content_tokens(dist, stopwords)
            min_v_toks = int(sem_cfg.get("min_verbatim_distractor_tokens", 7))
            if len(d_toks) >= min_v_toks and not re.search(negating_pat, dist, re.I):
                d_norm = normalize_text(dist)
                if d_norm in ev_norm and not any(d_norm == normalize_text(a) for a in answers):
                    checks["distractors_genuinely_incorrect"] = False
                    errors.append(
                        f"{qid}: distractor '{dist}' appears verbatim in SOP evidence without an invalidating qualifier"
                    )

    # 4. Complete answer & explanation supported by full requirement fields
    non_stub_answers = [a for a in answers if not _is_mock_stub_text(a)]
    if mode == "llm" and non_stub_answers:
        # Check token support across the union of correct answers + explanation against full requirement
        ev_nums = {num for num, _ in _extract_numeric_with_units(full_evidence)}
        # Also allow all digits appearing in raw full_evidence (e.g., "0", "20", "70%", "316", "21 CFR Part 11")
        all_ev_digits = set(re.findall(r"\d+(?:\.\d+)?", full_evidence))
        ans_nums = _extract_numeric_with_units(" ".join(non_stub_answers))
        for val, unit in ans_nums:
            val_str = str(int(val)) if val.is_integer() else str(val)
            if val not in ev_nums and val_str not in all_ev_digits:
                # Permit exact scenario-computed arithmetic differences only if already grounded in question stem
                if val_str not in re.findall(r"\d+(?:\.\d+)?", stem):
                    checks["full_evidence_supported"] = False
                    errors.append(
                        f"{qid}: correct answer introduces ungrounded numeric value '{val_str} {unit}' absent from full requirement evidence"
                    )

        # Ensure every correct option shares meaningful lexical overlap with full requirement (not fabricated)
        for ans in non_stub_answers:
            a_toks = content_tokens(ans, stopwords)
            overlap = len(a_toks & ev_tokens) / max(1, len(a_toks))
            if len(a_toks) >= 4 and overlap < float(sem_cfg.get("min_answer_evidence_token_overlap", 0.30)):
                checks["full_evidence_supported"] = False
                warnings.append(
                    f"{qid}: low lexical support ({overlap:.2f}) between correct option '{ans[:60]}' and full requirement"
                )

    # 5. Question type matches actual question content
    if mode == "llm":
        if typ == "scenario":
            purpose_pat = sem_cfg.get(
                "purpose_or_definition_stem_pattern",
                r"\b(stated purpose|what does this sop establish|scope of this sop|intended purpose)\b",
            )
            situational_pat = sem_cfg.get(
                "scenario_situational_pattern",
                r"\b(during|at receiving|on arrival|preparing|completed|shows|records?|measures?|weighs?|exceeds?|drops? below|cannot be|is punctured|is damaged|is found|experiences|unplanned breakdowns?|you are|the same equipment|a container|a batch|a transfer|a routine pm|quarterly pm|annual pm|an? (operator|technician|inspector|unit|pallet|logger|check|pm|inspection|module|belt|equipment)|if\s+|when\s+|has been)\b",
            )
            if re.search(purpose_pat, stem, re.I) or not re.search(situational_pat, stem, re.I):
                checks["question_type_matches_content"] = False
                errors.append(
                    f"{qid}: question_type 'scenario' does not match factual/non-situational stem content ('{stem[:75]}')"
                )
        elif typ == "single_choice":
            if re.search(sem_cfg.get("explicit_sequence_stem_pattern", r"\b(arrange|put in order|correct sequence)\b"), stem, re.I):
                checks["question_type_matches_content"] = False
                errors.append(f"{qid}: question_type 'single_choice' mismatches ordering stem; expected 'sequence'")
            elif re.search(sem_cfg.get("plural_select_stem_pattern", r"\bwhich (two|three|actions|conditions|items|records|specifications|responsibilities|practices|containers|findings)\b"), stem, re.I):
                checks["question_type_matches_content"] = False
                warnings.append(f"{qid}: single_choice uses plural stem phrasing ('{stem[:60]}')")
        elif typ == "sequence":
            if not item.get("actual_procedural_order", False):
                checks["question_type_matches_content"] = False
                errors.append(f"{qid}: question_type 'sequence' used on requirement without confirmed sequential order")

    return {
        "question_id": qid,
        "requirement_id": item["requirement_id"],
        "question_type": typ,
        "stem_target_kind": target_kind,
        "checks": checks,
        "passed": len(errors) == 0,
        "full_requirement_evidence_fields_used": evidence_fields_used,
        "errors": errors,
        "warnings": warnings,
    }


def assess_cognitive_demand(
    q: dict[str, Any],
    item: dict[str, Any],
    val_cfg: dict[str, Any],
) -> dict[str, Any]:
    """
    Evaluate actual cognitive demand and difficulty from the reasoning required to solve the item
    rather than keyword matching or scenario formatting alone.
    """
    cog_cfg = val_cfg.get("cognitive_demand_rules", {})
    stem = str(q.get("question") or "").strip()
    typ = str(q.get("question_type") or "")
    opts = q.get("options") if isinstance(q.get("options"), list) else []
    answers = q.get("correct_answers") if isinstance(q.get("correct_answers"), list) else []
    r = item["evidence"]
    params = r.get("structured_parameters") or []
    planned_bloom = item["bloom_level"]
    planned_diff = item["difficulty"]

    # Inspect reasoning signals in stem + case context + requirement mechanics
    factual_lookup_stem = bool(
        re.search(
            cog_cfg.get(
                "factual_recall_stem_pattern",
                r"^(what|when|how long|which two)\b|^\s*(before|on what)\b.*\bmust\b|\b(stated purpose|what does this sop establish|maximum time allowed|permitted.*hold time|what date-validity condition|what is the required)\b",
            ),
            stem,
            re.I,
        )
    )
    conceptual_group_stem = bool(
        re.search(
            cog_cfg.get(
                "conceptual_understand_stem_pattern",
                r"\b(which outcome is the stated purpose|which responsibilities|which conditions prohibit|which records|which information must be entered|which equipment features|which ppe|for which materials|what must be confirmed before|interpret)\b",
            ),
            stem,
            re.I,
        )
    )
    operational_apply_stem = bool(
        re.search(
            cog_cfg.get(
                "operational_apply_stem_pattern",
                r"\b(you are preparing|before (using|removing|opening|entering|loading)|when (moving|handling|performing|preparing|staging)|which (placement|setup|configuration|practices?|actions?|handling decisions?|permit actions?|staging arrangement|verification|conditions?|specifications?|containers?|status-label)s? (must|comply|complies|is required|are required|must be|applies?|apply|satisfy)|conclude about|arrange|sequence|is being considered for return|has been qa-rejected|how long.*if|which handling arrangement)\b",
            ),
            stem,
            re.I,
        )
    )

    # Diagnostic / quantitative evaluation requires concrete observed readings, counts, or events in the stem
    # (NOT generic keywords like 'both' or 'only' inside option descriptions!)
    case_measurements = _extract_numeric_with_units(stem)
    case_event_signals = len(
        re.findall(
            cog_cfg.get(
                "diagnostic_case_event_pattern",
                r"\b(takes \d+|completed \d+|performed \d+|records \d+|measures \d+|dropped below|exceeds|exceeding|is punctured|has (?:one|two|three|four|five|\d+) unplanned breakdowns?|non-like-for-like|weighing more than|outside \d+|was outside)\b",
            ),
            stem,
            re.I,
        )
    )
    has_word_threshold_event = bool(
        re.search(r"\b(three|four|five|\d+)\s+unplanned\s+breakdowns\b", stem, re.I)
    )
    # Count distinct evaluation dimensions/conflicts explicitly posed in the case stem
    has_contrasting_branches = bool(
        re.search(r"\b(while|although|whereas|on the one hand)\b", stem, re.I)
    )
    multi_failure_join = bool(
        re.search(
            r"\b(and\b.*(?:measures|exceeds|below|discrepancy|deflection|fails)|although\b.*(?:less than|within))\b",
            stem,
            re.I,
        )
    )
    compound_case = has_contrasting_branches or multi_failure_join or (len(case_measurements) >= 2 and case_event_signals >= 1)

    target_kind = _stem_target_kind(stem, val_cfg.get("semantic_validation_rules", {}))

    if typ == "short_answer":
        assessed_bloom, assessed_diff = "Remember", "basic"
        reasoning_basis = "Extractive recall / fill-in-the-blank stem"
    elif typ == "sequence":
        assessed_bloom, assessed_diff = "Apply", "intermediate"
        reasoning_basis = "Procedural step ordering execution"
    elif target_kind == "purpose_or_definition" or re.search(r"\b(stated purpose|what does this sop establish)\b", stem, re.I):
        # Purpose/scope questions are Remember or Understand regardless of scenario wrapper
        if len(opts) >= 4 and len(stem.split()) >= 12:
            assessed_bloom, assessed_diff = "Understand", "basic"
            reasoning_basis = "Conceptual purpose comprehension across distractor options"
        else:
            assessed_bloom, assessed_diff = "Remember", "basic"
            reasoning_basis = "Direct purpose/scope recall"
    elif compound_case and (len(answers) >= 1 and len(" ".join(answers)) >= 20):
        # Requires synthesizing multiple simultaneous breaches or exception override vs baseline tolerance
        assessed_bloom, assessed_diff = "Evaluate", "advanced"
        reasoning_basis = "Multi-condition synthesis or competing threshold/exception disposition judgment"
    elif (case_measurements or has_word_threshold_event) and case_event_signals >= 1:
        # Concrete single reading/count vs unstated SOP tolerance to diagnose deviation & select remediation
        assessed_bloom = "Analyze"
        assessed_diff = "intermediate"
        reasoning_basis = "Single-parameter diagnostic comparison against SOP limit to determine deviation/remediation"
    elif target_kind == "finding_or_trigger" and re.search(r"\b(trigger|exceeds|fails)\b", stem, re.I):
        assessed_bloom = "Analyze"
        assessed_diff = "intermediate" if len(params) == 0 else "advanced"
        reasoning_basis = "Differentiating true escalation triggers from near-limit conditions"
    elif factual_lookup_stem and not case_measurements and not case_event_signals and not operational_apply_stem:
        assessed_bloom, assessed_diff = "Remember", "basic"
        reasoning_basis = "Direct factual rule/timing/threshold lookup without operational diagnosis"
    elif conceptual_group_stem and not case_measurements and not case_event_signals:
        assessed_bloom = "Understand"
        # Classification/retention rules with compound conditions or 5 options warrant intermediate difficulty
        assessed_diff = (
            "intermediate"
            if (len(params) >= 1 or len(opts) >= 5 or item.get("structural_complexity_index", 0) >= 2)
            else "basic"
        )
        reasoning_basis = "Conceptual classification or scope distinction across valid vs invalid items"
    elif operational_apply_stem or typ == "scenario" or case_event_signals >= 1:
        assessed_bloom = "Apply"
        assessed_diff = (
            "basic"
            if (item.get("structural_complexity_index", 0) == 0 and len(params) == 0 and not r.get("exceptions"))
            else "intermediate"
        )
        reasoning_basis = "Operational procedure or rule application to a concrete task/situation"
    else:
        assessed_bloom = "Understand"
        assessed_diff = "basic" if len(params) == 0 else "intermediate"
        reasoning_basis = "Rule interpretation across statement and distractors"

    return {
        "question_id": item["question_id"],
        "requirement_id": item["requirement_id"],
        "planned_bloom": planned_bloom,
        "assessed_bloom": assessed_bloom,
        "bloom_aligned": planned_bloom == assessed_bloom,
        "bloom_gap": abs(BLOOM_ORDER.get(planned_bloom, 3) - BLOOM_ORDER.get(assessed_bloom, 3)),
        "planned_difficulty": planned_diff,
        "assessed_difficulty": assessed_diff,
        "difficulty_aligned": planned_diff == assessed_diff,
        "reasoning_basis": reasoning_basis,
        "reconciled": False,
        "reconciled_from_bloom": None,
        "reconciled_from_difficulty": None,
        "reconciliation_reason": None,
    }


def _extract_requirement_clauses(statement: str, stopwords: set[str]) -> list[tuple[str, set[str]]]:
    """Break requirement statement into meaningful atomic assertion clauses."""
    raw_clauses = [c.strip() for c in re.split(r"[.;]+(?:\s+|$)", statement) if c.strip()]
    expanded: list[str] = []
    for cl in raw_clauses:
        # Also split major conjugated obligations on ', and ' or ' before ' when long
        if len(cl) > 110 and "; " not in cl and ", and " in cl:
            expanded.extend(p.strip() for p in cl.split(", and ") if p.strip())
        else:
            expanded.append(cl)
    out: list[tuple[str, set[str]]] = []
    for cl in expanded:
        toks = content_tokens(cl, stopwords)
        if len(toks) >= 2:
            out.append((cl, toks))
    return out


def assess_requirement_content_coverage(
    req: dict[str, Any],
    question: dict[str, Any] | None,
    observation_id: str | None,
    validation_failed: bool,
    cov_cfg: dict[str, Any],
    stopwords: set[str],
    canonical_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Evaluate content-level coverage of a requirement rather than assuming selection == full coverage.
    Distinguishes:
      - FULLY_ASSESSED
      - PARTIALLY_ASSESSED
      - COMBINED_COVERAGE
      - PRACTICAL_ONLY
      - UNASSESSED
      - FAILED_VALIDATION
    """
    rid = req["req_id"]
    if validation_failed:
        return {
            "coverage_state": "FAILED_VALIDATION",
            "quiz_assessed": False,
            "practical_covered": bool(observation_id),
            "content_coverage_score": 0.0,
            "assessed_aspects": [],
            "missing_aspects": ["question_failed_validation"],
            "equivalence_verified": None,
        }

    # Check validated quiz question content coverage against what the learner is actually tested on (stem + correct_answers)
    if question is not None:
        assessed_text = " ".join(
            [
                str(question.get("question") or ""),
                " ".join(str(a) for a in (question.get("correct_answers") or [])),
            ]
        )
        assessed_norm = normalize_text(assessed_text)
        assessed_toks = content_tokens(assessed_text, stopwords)
        assessed_digits = set(re.findall(r"\d+(?:\.\d+)?", assessed_text))

        total_aspects = 0
        covered_aspects: list[str] = []
        missing_aspects: list[str] = []

        # Aspect A: Statement assertion clauses
        for clause_text, clause_toks in _extract_requirement_clauses(str(req.get("statement") or ""), stopwords):
            total_aspects += 1
            overlap = len(clause_toks & assessed_toks) / max(1, len(clause_toks))
            if overlap >= float(cov_cfg.get("clause_token_overlap_threshold", 0.35)):
                covered_aspects.append(f"clause:{clause_text[:55]}")
            else:
                missing_aspects.append(f"clause:{clause_text[:55]}")

        # Aspect B: Structured numerical parameters (require exact digit + context, never count across different requirements)
        for p in req.get("structured_parameters") or []:
            raw = str(p.get("raw_expression") or "")
            p_name = str(p.get("parameter_name") or p.get("parameter_kind") or raw)
            nums = set(re.findall(r"\d+(?:\.\d+)?", raw))
            if not nums:
                continue
            total_aspects += 1
            if nums <= assessed_digits or normalize_text(raw) in assessed_norm:
                covered_aspects.append(f"param:{p_name}={raw}")
            else:
                missing_aspects.append(f"param:{p_name}={raw}")

        # Aspect C: Non-scope exceptions / failure actions
        for exc in req.get("exceptions") or []:
            if not exc or str(exc).lower().startswith("does not cover"):
                continue
            exc_toks = content_tokens(str(exc), stopwords)
            if len(exc_toks) < 2:
                continue
            total_aspects += 1
            overlap = len(exc_toks & assessed_toks) / max(1, len(exc_toks))
            if overlap >= float(cov_cfg.get("exception_token_overlap_threshold", 0.35)):
                covered_aspects.append(f"exception:{str(exc)[:55]}")
            else:
                missing_aspects.append(f"exception:{str(exc)[:55]}")

        if total_aspects == 0:
            score = 1.0
        else:
            score = round(len(covered_aspects) / total_aspects, 2)

        full_thresh = float(cov_cfg.get("full_coverage_min_score", 0.70))
        # In demo extractive mode, full statement is placed verbatim into explanation/evidence_quote;
        # still require zero missed parameters when question only blanks one parameter without remediation.
        state = "FULLY_ASSESSED" if (score >= full_thresh and not any(m.startswith("param:") for m in missing_aspects)) else "PARTIALLY_ASSESSED"
        return {
            "coverage_state": state,
            "quiz_assessed": True,
            "practical_covered": bool(observation_id),
            "content_coverage_score": score,
            "assessed_aspects": covered_aspects,
            "missing_aspects": missing_aspects,
            "equivalence_verified": None,
        }

    # Check verified near-duplicate / combined coverage ONLY if canonical item itself was assessed
    if canonical_record is not None and canonical_record.get("quiz_or_practical_assessed"):
        eq_score = canonical_record.get("equivalence_score", 0.0)
        eq_ok = bool(canonical_record.get("equivalence_verified", False))
        if eq_ok:
            return {
                "coverage_state": "COMBINED_COVERAGE",
                "quiz_assessed": False,
                "practical_covered": bool(observation_id or canonical_record.get("canonical_practical")),
                "content_coverage_score": round(eq_score, 2),
                "assessed_aspects": [f"verified_equivalent_to:{canonical_record['canonical_id']}"],
                "missing_aspects": [],
                "equivalence_verified": True,
            }

    if observation_id:
        return {
            "coverage_state": "PRACTICAL_ONLY",
            "quiz_assessed": False,
            "practical_covered": True,
            "content_coverage_score": 0.5,
            "assessed_aspects": [f"practical_observation:{observation_id}"],
            "missing_aspects": ["no_direct_quiz_question"],
            "equivalence_verified": None,
        }

    return {
        "coverage_state": "UNASSESSED",
        "quiz_assessed": False,
        "practical_covered": False,
        "content_coverage_score": 0.0,
        "assessed_aspects": [],
        "missing_aspects": ["unselected_in_quiz_and_practical"],
        "equivalence_verified": (
            False
            if (canonical_record is not None)
            else None
        ),
    }


def verify_near_duplicate_equivalence(
    dup_req: dict[str, Any],
    canon_req: dict[str, Any],
    cov_cfg: dict[str, Any],
    stopwords: set[str],
) -> tuple[bool, float]:
    """Verify whether two flagged near-duplicate requirements truly share equivalent operational parameters & rules."""
    t1 = content_tokens(str(dup_req.get("statement") or ""), stopwords)
    t2 = content_tokens(str(canon_req.get("statement") or ""), stopwords)
    jac = jaccard_similarity(t1, t2)
    p1 = {p.get("raw_expression") for p in (dup_req.get("structured_parameters") or []) if p.get("raw_expression")}
    p2 = {p.get("raw_expression") for p in (canon_req.get("structured_parameters") or []) if p.get("raw_expression")}
    e1 = {str(x).strip().lower() for x in (dup_req.get("exceptions") or []) if x}
    e2 = {str(x).strip().lower() for x in (canon_req.get("exceptions") or []) if x}
    params_match = p1 == p2
    exc_match = (e1 == e2) or (not e1 and not e2)
    min_jac = float(cov_cfg.get("equivalence_min_jaccard", 0.75))
    return (jac >= min_jac and params_match and exc_match), round(jac, 2)
