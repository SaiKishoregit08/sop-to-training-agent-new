"""Proposition extraction, slide-segment mapping, and semantic relationship validation."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import Field

from src.prompt_engine.claim_alignment import predicate_position
from src.core.requirement_text import parse_table_fields
from src.core.schemas import RequirementItem, StrictContractModel
from src.first_stage.source_obligations import QUANTITY_RE, normalized_text, quantity_key

Polarity = Literal["positive", "negative"]
Modality = Literal["mandatory", "prohibited", "exempt", "conditional", "supporting"]


class SemanticProposition(StrictContractModel):
    """Structured proposition binding role, action, target, polarity, sequence, and limits."""

    prop_id: str
    req_id: str
    role: str | None = None
    action: str | None = None
    target: str | None = None
    modality: Modality = "mandatory"
    polarity: Polarity = "positive"
    component: str | None = None
    trigger_condition: str | None = None
    trigger_polarity: Polarity | None = None
    sequence_relation: str | None = None
    sequence_anchor: str | None = None
    numeric_value: str | None = None
    unit: str | None = None
    comparator: str | None = None
    exception: str | None = None
    acceptance_criterion: str | None = None
    deadline_or_frequency: str | None = None
    escalation_action: str | None = None
    role_action_terms: list[str] = Field(default_factory=list)
    obligation_terms: list[str] = Field(default_factory=list)
    exempt_scope_terms: list[str] = Field(default_factory=list)
    target_anchor_terms: list[str] = Field(default_factory=list)
    source_clause: str


_ROLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Engineering Technician", re.compile(r"\bEngineering\s+Technician\b", re.I)),
    ("Engineering Supervisor", re.compile(r"\bEngineering\s+Supervisor\b", re.I)),
    (
        "Production / Laboratory Supervisor",
        re.compile(r"\bProduction\s*(?:/|or)\s*Laboratory\s+Supervisor\b", re.I),
    ),
    ("Warehouse Operator", re.compile(r"\bWarehouse\s+Operator\b", re.I)),
    ("Warehouse Supervisor", re.compile(r"\bWarehouse\s+Supervisor\b", re.I)),
    ("Production Material Handler", re.compile(r"\bProduction\s+Material\s+Handler\b", re.I)),
    ("Sample Custodian", re.compile(r"\bSample\s+Custodian\b", re.I)),
    ("QC Analyst", re.compile(r"\bQC\s+Analyst\b", re.I)),
    ("QC Supervisor", re.compile(r"\bQC\s+Supervisor\b", re.I)),
    ("Laboratory Personnel", re.compile(r"\b(?:QC|Laboratory)\s+(?:Personnel|Staff)\b", re.I)),
    ("Quality Assurance (QA)", re.compile(r"\bQuality\s+Assurance(?:\s*\(QA\))?|\bQA\b", re.I)),
    ("EHS", re.compile(r"\bEHS\b", re.I)),
)

_ACTION_SYNONYMS: dict[str, tuple[str, ...]] = {
    "verify": ("verify", "verifies", "verified", "confirm", "confirms", "confirmed", "check", "checks", "ensure", "ensures"),
    "counter-sign": ("counter-sign", "countersign", "sign-off"),
    "review": ("review", "reviews", "reviewed"),
    "audit": ("audit", "audits", "audited"),
    "approve": ("approve", "approves", "approved"),
    "determine": ("determine", "determines", "determined", "assess", "assesses", "evaluate", "evaluates"),
    "execute": ("execute", "executes", "executed", "perform", "performs", "performed", "conduct", "conducts"),
    "update": ("update", "updates", "updated", "enter", "enters", "log", "logs", "record", "records"),
    "archive": ("archive", "archives", "archived"),
    "retain": ("retain", "retains", "retained"),
    "abort": ("abort", "aborts", "aborted", "halt", "halts", "halted", "stop", "stops"),
    "initiate": ("initiate", "initiates", "initiated"),
    "notify": ("notify", "notifies", "notified", "report", "reports", "escalate", "escalates"),
    "remove": ("remove", "removes", "removed", "strip"),
    "reinstall": ("reinstall", "reinstalls", "reinstalled"),
    "replace": ("replace", "replaces", "replaced"),
    "inspect": ("inspect", "inspects", "inspected", "examine"),
    "lubricate": ("lubricate", "lubricates", "lubricated"),
    "tighten": ("tighten", "tightens", "tightened", "torque"),
    "reconcile": ("reconcile", "reconciles", "reconciled", "count", "counts"),
    "affix": ("affix", "affixes", "affixed", "attach"),
    "reject": ("reject", "rejects", "rejected", "quarantine", "hold"),
    "restore": ("restore", "restores", "restored"),
    "bleed": ("bleed", "bleeds", "vent", "depressurize"),
    "complete": ("complete", "completes", "completed", "finish"),
    "monitor": ("monitor", "monitors", "monitored", "track"),
    "maintain": ("maintain", "maintains", "maintained", "keep", "remain", "kept"),
    "wear": ("wear", "wears"),
    "release": ("release", "releases", "released"),
    "quarantine": ("quarantine", "quarantines", "quarantined", "segregate", "segregates"),
    "qualify": ("qualify", "qualifies", "qualified", "assay"),
    "standardize": ("standardize", "standardizes"),
    "equilibrate": ("equilibrate", "equilibrates", "equilibrated", "reach room temperature", "warm"),
    "label": ("label", "labels", "labeled", "tag", "tags", "tagged"),
    "dispose": ("dispose", "disposes", "disposed", "discard", "discards"),
    "store": ("store", "stores", "stored", "place", "places"),
    "assign": ("assign", "assigns", "assigned"),
    "drain": ("drain", "drains", "drained"),
    "clean": ("clean", "cleans", "cleaned"),
    "seal": ("seal", "seals", "sealed"),
}
_SUBJECT_ROLE_VERB_RE = re.compile(
    r"(?:Engineering\s+Technician|Engineering\s+Supervisor|"
    r"Production\s*(?:/|or)\s*Laboratory\s+Supervisor|Warehouse\s+Operator|Warehouse\s+Supervisor|"
    r"Production\s+Material\s+Handler|Quality\s+Assurance(?:\s*\(QA\))?|\bQA\b|\bEHS\b)\s+"
    r"(?:must|shall|may|should|reviews?|audits?|verif\w+|determines?|approves?|maintains?|"
    r"executes?|releases?|initiates?|performs?|updates?|records?|archives?|completes?|evaluates?)",
    re.I,
)

_WEAKENED_OR_ANTONYM_PAIRS: tuple[tuple[re.Pattern[str], re.Pattern[str], str], ...] = (
    (re.compile(r"\bdetermines?\b", re.I), re.compile(r"\bwaives?\b|\bskips?\b|\bexempts?\b", re.I), "authority action 'determine' replaced by 'waive/skip/exempt'"),
    (re.compile(r"\bapproves?\b", re.I), re.compile(r"\bbypass(?:es)?\b|\bskips?\b|\bwaives?\b", re.I), "approval obligation replaced by 'bypass/skip/waive'"),
    (re.compile(r"\babort\b|\bhalt\b|\bstop\b", re.I), re.compile(r"\bcontinue\b|\bproceed\b|\bresume\b", re.I), "stop/abort command inverted to continue/proceed"),
    (re.compile(r"\breject\b|\bquarantine\b", re.I), re.compile(r"\baccept\b|\brelease\b(?=\s+expired)", re.I), "rejection/quarantine inverted"),
    (re.compile(r"\bmust\s+be\s+completed\b|\bmust\s+remain\b|\brequired\b", re.I), re.compile(r"\bno\s+(?:qa\s+)?clearance\s+(?:is\s+)?required\b|\boptional\b|\bnot\s+required\b", re.I), "mandatory requirement weakened/negated to optional or not required"),
    (re.compile(r"\bnever\b|\bmust\s+not\b|\bshall\s+not\b|\bdo\s+not\b|\bprohibited\b", re.I), re.compile(r"\balways\b", re.I), "prohibition inverted to 'always'"),
)

_SEQUENCE_PHRASE_RE = re.compile(
    r"\b(?P<rel>before|prior\s+to|until|after)\s+(?P<anchor>(?:the\s+)?[a-z0-9\"'()-]+(?:\s+[a-z0-9\"'()-]+){0,3})",
    re.I,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<!\b[A-Za-z]\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<=[.!?])\s+(?=[A-Z])")
_EXEMPT_CLAUSE_RE = re.compile(
    r"\bis\s+exempt\s+from\s+(?P<scope>[^.;]+)",
    re.I,
)
_NEG_COMPONENT_PREFIX_RE = re.compile(r"\b(non-like-for-like|non-[a-z-]+|out\s+of\s+service|no-load)\b", re.I)
_STOPWORDS = frozenset(
    "a an and any are as at be by for from has have in into is it its must no nor not of on or per prior shall should that the this to under upon use with within without".split()
)


def _norm(text: str) -> str:
    return normalized_text(text)


def _content_words(text: str) -> list[str]:
    return [
        w for w in re.findall(r"[a-z0-9-]+", _norm(text))
        if len(w) > 2 and w not in _STOPWORDS
    ]


def _canonical_actions_in(text: str) -> list[str]:
    low = _norm(text)
    found: list[str] = []
    for canon, variants in _ACTION_SYNONYMS.items():
        if any(predicate_position(low, match) or _SUBJECT_ROLE_VERB_RE.search(low[:match.end()])
               for v in variants for match in re.finditer(rf"\b{re.escape(v)}\b", low)):
            found.append(canon)
    return found


def _canonical_roles_in(text: str) -> list[str]:
    found: list[str] = []
    for canon, pat in _ROLE_PATTERNS:
        if pat.search(text):
            found.append(canon)
    return found


def _role_matches(canon_role: str, text: str) -> bool:
    for c, pat in _ROLE_PATTERNS:
        if c == canon_role:
            return bool(pat.search(text))
    return _norm(canon_role) in _norm(text)


def extract_propositions(req: RequirementItem, topic: str) -> list[SemanticProposition]:
    """Decompose a single canonical RequirementItem into typed SemanticPropositions."""
    from src.ppt_builder.composition import conditional_parts

    props: list[SemanticProposition] = []
    idx = 0

    def next_id() -> str:
        nonlocal idx
        idx += 1
        return f"{req.req_id}-PROP-{idx:02d}"

    # Structured table row -> proposition binding columns together.
    fields = parse_table_fields(req.statement) if req.presentation == "table" else []
    if fields:
        row_anchor_terms: list[str] = []
        row_nums: list[str] = []
        for _, val in fields:
            row_nums.extend(m.group() for m in QUANTITY_RE.finditer(val))
            row_anchor_terms.extend(_content_words(QUANTITY_RE.sub(" ", val)))
        dedup_anchors = list(dict.fromkeys(row_anchor_terms))
        if row_nums:
            for q in row_nums:
                props.append(
                    SemanticProposition(
                        prop_id=next_id(),
                        req_id=req.req_id,
                        modality="mandatory",
                        polarity="positive",
                        target=fields[0][1],
                        numeric_value=q,
                        acceptance_criterion="; ".join(f"{k}: {v}" for k, v in fields[1:]),
                        target_anchor_terms=dedup_anchors[:8],
                        source_clause=req.statement,
                    )
                )
        else:
            props.append(
                SemanticProposition(
                    prop_id=next_id(),
                    req_id=req.req_id,
                    modality="mandatory",
                    polarity="positive",
                    target=fields[0][1],
                    acceptance_criterion="; ".join(f"{k}: {v}" for k, v in fields[1:]),
                    target_anchor_terms=dedup_anchors[:8],
                    source_clause=req.statement,
                )
            )
        return props

    # Split statement cleanly into clause-level semantic units.
    raw_clauses = [
        sub.strip()
        for sent in _SENTENCE_SPLIT_RE.split(req.statement.strip())
        for sub in re.split(r"\s*;\s*(?:however,?\s*)?", sent)
        if sub.strip()
    ]
    if not raw_clauses:
        raw_clauses = [req.statement.strip()]

    for clause in raw_clauses:
        roles = _canonical_roles_in(clause)
        if (
            topic == "roles"
            and not roles
            and req.group_label.strip()
            and req.group_label.strip().casefold() not in {
                "roles", "responsibilities", "roles & responsibilities", "roles and responsibilities",
            }
        ):
            roles = [req.group_label.strip()]

        is_neg_prohibition = bool(
            re.search(r"\b(?:never|do\s+not|must\s+not|shall\s+not|prohibited)\b", clause, re.I)
        )
        exempt_match = _EXEMPT_CLAUSE_RE.search(clause)
        actions = _canonical_actions_in(clause)

        # 1. Role <-> Action <-> Target propositions (when Role acts as grammatical subject or topic=='roles').
        if roles and (topic == "roles" or _SUBJECT_ROLE_VERB_RE.search(clause)):
            anchor_terms = [t for t in _content_words(clause) if not any(t in _norm(r) for r in roles)]
            for r in roles:
                if topic != "roles" and not re.search(
                    rf"{re.escape(r.split(' (')[0])}\s+(?:must|shall|may|should|reviews?|audits?|verif\w+|determines?|approves?|maintains?|executes?|releases?|initiates?|performs?|updates?|records?|archives?|completes?|evaluates?)",
                    clause,
                    re.I,
                ):
                    continue
                props.append(
                    SemanticProposition(
                        prop_id=next_id(),
                        req_id=req.req_id,
                        role=r,
                        action=", ".join(actions) or None,
                        modality="prohibited" if is_neg_prohibition else ("exempt" if exempt_match else "mandatory"),
                        polarity="negative" if is_neg_prohibition else "positive",
                        role_action_terms=actions,
                        target_anchor_terms=anchor_terms[:6],
                        source_clause=clause,
                    )
                )

        # 2. Temporal Before / Prior-to / Until / After guards.
        for seq_match in _SEQUENCE_PHRASE_RE.finditer(clause):
            raw_rel = seq_match.group("rel").lower()
            rel_norm = "after" if raw_rel == "after" else "before"
            anchor = " ".join(seq_match.group("anchor").split()).rstrip(".,;:")
            anchor_words = _content_words(anchor)
            if anchor_words:
                props.append(
                    SemanticProposition(
                        prop_id=next_id(),
                        req_id=req.req_id,
                        modality="mandatory",
                        polarity="positive",
                        sequence_relation=rel_norm,
                        sequence_anchor=anchor,
                        target_anchor_terms=anchor_words[:3],
                        source_clause=clause,
                    )
                )

        # 3. Conditional & Negative Trigger Polarity (e.g., "non-like-for-like" vs "like-for-like").
        if cond := conditional_parts(clause):
            cond_clause, resp_clause = cond[0], cond[1]
            neg_comp = _NEG_COMPONENT_PREFIX_RE.search(cond_clause)
            props.append(
                SemanticProposition(
                    prop_id=next_id(),
                    req_id=req.req_id,
                    modality="conditional",
                    polarity="positive",
                    trigger_condition=cond_clause.strip(),
                    trigger_polarity="negative" if neg_comp else "positive",
                    component=neg_comp.group(1) if neg_comp else None,
                    escalation_action=resp_clause.strip(),
                    role_action_terms=_canonical_actions_in(resp_clause),
                    source_clause=clause,
                )
            )

        # 4. Exemption scope proposition (strictly bounds what IS exempt vs what remains mandatory).
        if exempt_match:
            scope_str = exempt_match.group("scope").strip()
            scope_terms = [t for t in _content_words(scope_str) if t not in {"intervals", "pm"}]
            props.append(
                SemanticProposition(
                    prop_id=next_id(),
                    req_id=req.req_id,
                    modality="exempt",
                    polarity="negative",
                    exception=scope_str,
                    exempt_scope_terms=scope_terms,
                    source_clause=clause,
                )
            )

        # 5. Numerical quantities bound to their LOCAL adjacent subject/component words in the clause.
        for q_match in QUANTITY_RE.finditer(clause):
            q_val = q_match.group()
            win_start = max(0, q_match.start() - 55)
            while win_start > 0 and clause[win_start - 1].isalnum():
                win_start += 1
            win_end = min(len(clause), q_match.end() + 45)
            while win_end < len(clause) and clause[win_end].isalnum():
                win_end += 1
            local_slice = clause[win_start:win_end]
            local_words = _content_words(QUANTITY_RE.sub(" ", local_slice))
            if local_words:
                props.append(
                    SemanticProposition(
                        prop_id=next_id(),
                        req_id=req.req_id,
                        modality="prohibited" if is_neg_prohibition else "mandatory",
                        polarity="negative" if is_neg_prohibition else "positive",
                        numeric_value=q_val,
                        target_anchor_terms=local_words[:8],
                        source_clause=clause,
                    )
                )

        # 6. Core mandatory obligation & negation proposition for the clause.
        if actions or is_neg_prohibition:
            props.append(
                SemanticProposition(
                    prop_id=next_id(),
                    req_id=req.req_id,
                    modality="prohibited" if is_neg_prohibition else "mandatory",
                    polarity="negative" if is_neg_prohibition else "positive",
                    obligation_terms=actions,
                    target_anchor_terms=_content_words(clause)[:6],
                    source_clause=clause,
                )
            )

    if not props:
        props.append(
            SemanticProposition(
                prop_id=next_id(),
                req_id=req.req_id,
                modality="supporting",
                polarity="positive",
                target_anchor_terms=_content_words(req.statement)[:6],
                source_clause=req.statement,
            )
        )
    return props


def _matches_any_action(canon_action: str, text_norm: str) -> bool:
    variants = _ACTION_SYNONYMS.get(canon_action, (canon_action,))
    return any(re.search(rf"\b{re.escape(v)}\b", text_norm) for v in variants)


def _split_clauses_for_matching(text: str) -> list[str]:
    """Break a TeachingPoint text or rendered segment into local proposition windows."""
    stripped = text.strip()
    if stripped.startswith("|") and stripped.endswith("|"):
        cells = [c.strip() for c in stripped[1:-1].split("|") if c.strip()]
        # Split multi-sentence prose inside cells (e.g. Roles/Documentation tables) while also retaining whole row for cross-column parameter bindings.
        units: list[str] = []
        for cell in cells:
            for sent in _SENTENCE_SPLIT_RE.split(cell):
                for part in re.split(r"\s*;\s*", sent):
                    p = part.strip()
                    if p:
                        units.append(p)
        return units or [stripped]
    if parse_table_fields(stripped):
        return [stripped]
    units = []
    for raw_line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*]|\d+[.)]|-\s*\[\s*\])\s*", "", raw_line).strip()
        if not line:
            continue
        for sent in _SENTENCE_SPLIT_RE.split(line):
            for part in re.split(r"\s*;\s*", sent):
                p = part.strip()
                if p:
                    units.append(p)
    return units or [text]


def verify_propositions(
    orig_propositions: list[SemanticProposition],
    candidate_text: str,
    *,
    group_label: str = "",
) -> tuple[bool, list[str]]:
    """Verify proposition-level role binding, temporal direction, polarity, and tolerance integrity."""
    failures: list[str] = []
    stripped_cand = candidate_text.strip()
    is_table_candidate = stripped_cand.startswith("|") or bool(parse_table_fields(stripped_cand))
    full_text = (
        stripped_cand
        if is_table_candidate
        else (f"{group_label}: {candidate_text}" if group_label else candidate_text)
    )
    full_norm = _norm(full_text)
    clauses = _split_clauses_for_matching(full_text)
    clauses_norm = [_norm(c) for c in clauses]

    row_cells = (
        [c.strip() for c in stripped_cand[1:-1].split("|") if c.strip()]
        if is_table_candidate and stripped_cand.startswith("|")
        else []
    )
    row_subject_norm = _norm(row_cells[0]) if row_cells else ""

    for prop in orig_propositions:
        # A. Check Role <-> Action <-> Target binding in the SAME local clause/row!
        if prop.role:
            if row_cells and _role_matches(prop.role, row_cells[0]):
                role_windows = [
                    c_norm
                    for raw_c, c_norm in zip(clauses, clauses_norm)
                    if not _SUBJECT_ROLE_VERB_RE.search(raw_c) or _role_matches(prop.role, raw_c)
                ]
            else:
                role_windows = [
                    c_norm
                    for raw_c, c_norm in zip(clauses, clauses_norm)
                    if _role_matches(prop.role, raw_c)
                ]
            # Multi-bullet point for a single Role (Roles table row / Role card): role heading covers all clauses in TP.
            if not role_windows and group_label and _role_matches(prop.role, group_label):
                role_windows = clauses_norm

            if not role_windows:
                failures.append(f"ROLE_MISSING: Responsible role '{prop.role}' missing from requirement segment.")
            else:
                combined_role_window = " ".join(role_windows)
                for action in prop.role_action_terms:
                    if not _matches_any_action(action, combined_role_window):
                        failures.append(
                            f"ROLE_ACTION_MISMATCH: Role '{prop.role}' no longer bound to action '{action}'."
                        )

        # B. Check Temporal Before / Prior-to / Until vs After sequence polarity.
        if prop.sequence_relation and prop.target_anchor_terms:
            anchor_hits = [
                c_norm
                for c_norm in clauses_norm
                if any(re.search(rf"\b{re.escape(w)}\b", c_norm) for w in prop.target_anchor_terms[:2])
            ]
            target_scope = " ".join(anchor_hits) if anchor_hits else full_norm
            if prop.sequence_relation == "before":
                # Check if 'after <anchor>' inverted a 'before/prior to/until <anchor>' guard!
                anchor_pat = "|".join(re.escape(w) for w in prop.target_anchor_terms[:2])
                if re.search(rf"\bafter\s+(?:\w+\s+){{0,3}}(?:{anchor_pat})\b", target_scope, re.I) and not re.search(
                    rf"\b(?:before|prior\s+to|until)\s+(?:\w+\s+){{0,3}}(?:{anchor_pat})\b",
                    target_scope,
                    re.I,
                ):
                    failures.append(
                        f"SEQUENCE_RELATION_INVERTED: Temporal guard 'before/prior to {prop.sequence_anchor}' flipped to 'after'."
                    )
            elif prop.sequence_relation == "after":
                anchor_pat = "|".join(re.escape(w) for w in prop.target_anchor_terms[:2])
                if re.search(rf"\bbefore\s+(?:\w+\s+){{0,3}}(?:{anchor_pat})\b", target_scope, re.I):
                    failures.append(
                        f"SEQUENCE_RELATION_INVERTED: Sequence 'after {prop.sequence_anchor}' flipped to 'before'."
                    )

        # C. Check Conditional Trigger Polarity (e.g. non-like-for-like -> like-for-like).
        if prop.trigger_polarity == "negative" and prop.component:
            comp_norm = _norm(prop.component)
            if comp_norm.startswith("non-"):
                positive_form = comp_norm.removeprefix("non-")
                if comp_norm not in full_norm and positive_form in full_norm:
                    failures.append(
                        f"TRIGGER_POLARITY_INVERTED: Negative trigger '{prop.component}' weakened/inverted to '{positive_form}'."
                    )
                # Even if positive form appears in an earlier sentence (like M06-REQ-004), check the conditional branch itself!
                cond_windows = [c_norm for c_norm in clauses_norm if re.match(r"^(?:if|when|unless|whenever)\b", c_norm)]
                if cond_windows and any(positive_form in cw and comp_norm not in cw for cw in cond_windows):
                    failures.append(
                        f"TRIGGER_POLARITY_INVERTED: Conditional trigger swapped '{comp_norm}' -> '{positive_form}'."
                    )

        # D. Check Exemption Scope Integrity (prevents expanding monthly/quarterly exemption to include Annual).
        if prop.modality == "exempt" and prop.exempt_scope_terms:
            exempt_windows = [c_norm for c_norm in clauses_norm if "exempt" in c_norm]
            if exempt_windows:
                win = " ".join(exempt_windows)
                if "annual" in win and "annual" not in _norm(prop.exception or ""):
                    failures.append(
                        "EXEMPTION_SCOPE_EXPANDED: Exemption clause improperly expanded to include 'Annual' PM."
                    )

        # E. Check Numeric Value <-> Component/Subject Binding within the same segment.
        if prop.numeric_value:
            q_key = quantity_key(prop.numeric_value)
            candidate_q_keys = {quantity_key(m.group()) for m in QUANTITY_RE.finditer(full_text)}
            if q_key not in candidate_q_keys and re.sub(r"\s+", "", q_key) not in re.sub(r"\s+", "", full_norm):
                failures.append(f"NUMERIC_FACT_MISSING: Quantity '{prop.numeric_value}' missing or altered in segment.")
            elif prop.target_anchor_terms:
                # Ensure quantity still sits inside a clause touching at least 1 of its target/component terms!
                matching_q_windows = [
                    c_norm
                    for c_raw, c_norm in zip(clauses, clauses_norm)
                    if any(quantity_key(m.group()) == q_key for m in QUANTITY_RE.finditer(c_raw))
                ]
                if matching_q_windows and not any(
                    any(
                        term in (f"{row_subject_norm} {mw}" if row_subject_norm else mw)
                        for term in prop.target_anchor_terms
                    )
                    for mw in matching_q_windows
                ):
                    failures.append(
                        f"PARAMETER_COMPONENT_MISMATCH: Quantity '{prop.numeric_value}' detached from its target ({', '.join(prop.target_anchor_terms[:3])})."
                    )

        # F. Check Modality / Polarity / Authority Antonyms.
        for src_pat, bad_pat, msg in _WEAKENED_OR_ANTONYM_PAIRS:
            if src_pat.search(prop.source_clause):
                # Check clauses in candidate segment where anchor words overlap or whole small segment.
                matching_windows = [
                    c_raw
                    for c_raw, c_norm in zip(clauses, clauses_norm)
                    if not prop.target_anchor_terms or any(t in c_norm for t in prop.target_anchor_terms[:3])
                ] or clauses
                for win in matching_windows:
                    if bad_pat.search(win):
                        failures.append(f"OBLIGATION_WEAKENED_OR_REVERSED: {msg}.")
                        break

        # G. Check Mandatory Verb Retention.
        for verb in prop.obligation_terms:
            if not _matches_any_action(verb, full_norm):
                failures.append(f"MANDATORY_ACTION_MISSING: Action '{verb}' missing from requirement segment.")

    return len(failures) == 0, list(dict.fromkeys(failures))


def segment_slide_block(slide: Any, slide_block_markdown: str) -> dict[str, str]:
    """Extract per-TeachingPoint rendered markdown segments from one slide block."""
    tps = list(getattr(slide, "teaching_points", []) or [])
    if not tps:
        return {}

    lines = slide_block_markdown.splitlines()
    segments: dict[str, str] = {}

    # 1. Markdown table slides (Equipment, Parameters, Roles, Definitions, Documentation).
    table_rows = [
        ln.strip()
        for ln in lines
        if ln.strip().startswith("|") and not ln.strip().startswith("| ---")
    ]
    data_rows = table_rows[1:] if len(table_rows) >= 2 else []
    non_table_tps = [tp for tp in tps if not tp.is_table_row]
    table_tps = [tp for tp in tps if tp.is_table_row]

    # Map structured table_row TPs or full-slide table rows (Roles/Definitions/Records) 1-to-1 by row order!
    table_mapped = False
    if data_rows and len(table_tps) == len(data_rows):
        for tp, row_text in zip(table_tps, data_rows):
            segments[tp.teaching_point_id] = row_text
        table_mapped = True
    elif data_rows and len(tps) == len(data_rows) and not any(
        ln.strip().startswith("- **Governing Control") for ln in lines
    ):
        for tp, row_text in zip(tps, data_rows):
            segments[tp.teaching_point_id] = row_text
        return segments

    # 2. Extract top-level bulleted / numbered / warning / checklist / escalation / governing blocks outside tables.
    body_blocks: list[str] = []
    current: list[str] = []
    item_header_re = re.compile(
        r"^(?:- \*\*WARNING — |- \[ \] \*\*|- \*\*Trigger & Response |- \*\*Governing Control |\d+\.\s+\*\*|- \*\*.+?\*\*)"
    )
    meta_stop_re = re.compile(
        r"^- \*\*(?:Footer Citation|Verbatim Limits|Exceptions|Explicit Exclusions|Layout|Visual Guidance|Part|Watermark|Visual Assets):\*\*"
    )
    source_meta_re = re.compile(r"^- \*\*Source citation:\*\*")

    if slide.slide_kind == "purpose_scope":
        # Each column may contain several unlabeled bullets before a single citation.
        pending = list(tps)
        for line in lines[1:]:
            if not line.startswith(("- ", "  - ")) or meta_stop_re.match(line.strip()):
                continue
            current.append(line)
            if source_meta_re.match(line.strip()):
                citation = line.split(":** ", 1)[-1]
                point = next((tp for tp in pending if "; ".join(tp.source_citations) == citation), None)
                if point:
                    segments[point.teaching_point_id] = "\n".join(current)
                    pending.remove(point)
                current = []
        return segments

    for ln in lines[1:]:
        s = ln.rstrip()
        st = s.strip()
        if not st or st == "---":
            continue
        if st.startswith("|") or meta_stop_re.match(st):
            if current:
                body_blocks.append("\n".join(current))
                current = []
            continue
        if st.startswith("**Left Column") or st.startswith("**Right Column"):
            if current:
                body_blocks.append("\n".join(current))
                current = []
            continue
        is_indented = s.startswith((" ", "\t"))
        if (
            not is_indented
            and not source_meta_re.match(st)
            and (
                item_header_re.match(st)
                or (
                    st.startswith("- ")
                    and slide.slide_kind == "purpose_scope"
                    and st.startswith(("- Applies to:", "- Purpose:", "- Objective:", "- Scope:"))
                )
            )
        ):
            if current:
                body_blocks.append("\n".join(current))
            current = [s]
            continue
        if current:
            current.append(s)
    if current:
        body_blocks.append("\n".join(current))

    target_non_table = non_table_tps if table_mapped else [tp for tp in tps if tp.teaching_point_id not in segments]
    if len(body_blocks) == len(target_non_table):
        for tp, blk in zip(target_non_table, body_blocks):
            segments[tp.teaching_point_id] = blk
    else:
        # Match unclaimed block by content token overlap first, then unique label, never reusing claims.
        used_indices: set[int] = set()
        for tp in target_non_table:
            if tp.teaching_point_id in segments:
                continue
            tp_tokens = set(_content_words(" ".join(tp.training_text)))
            label_norm = _norm(tp.group_label)
            best_idx: int | None = None
            best_score = -1.0
            for idx, blk in enumerate(body_blocks):
                if idx in used_indices:
                    continue
                blk_tokens = set(_content_words(blk))
                overlap = (len(tp_tokens & blk_tokens) / max(1, len(tp_tokens))) if tp_tokens else 0.0
                label_bonus = 0.25 if (label_norm and label_norm in _norm(blk)) else 0.0
                score = overlap + label_bonus
                if score > best_score:
                    best_score = score
                    best_idx = idx
            if best_idx is not None and best_score >= 0.35:
                used_indices.add(best_idx)
                segments[tp.teaching_point_id] = body_blocks[best_idx]
            else:
                # An unassigned segment cannot borrow another point's evidence.
                segments[tp.teaching_point_id] = ""

    return segments
