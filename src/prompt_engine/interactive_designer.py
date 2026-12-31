"""Interactive Instructional Design Layer between SlidePlan/TrainingContent and PPT Prompt Compiler."""

from __future__ import annotations

import json
import math
import re
from typing import Any, Literal

from pydantic import Field

from src.core.config import Settings
from src.core.requirement_text import parse_table_fields
from src.core.schemas import (
    IntermediateJSONPackage,
    RequirementItem,
    StrictContractModel,
    SubcategoryCode,
    TrainingRigor,
)
from src.first_stage.classifier import (
    LLMProviderError,
    LLMRateLimitError,
    call_structured_completion,
    create_instructor_client,
)
from src.first_stage.source_obligations import QUANTITY_RE, quantity_key
from src.prompt_engine.interaction_library import (
    ComplexityLevel,
    ContentBucket,
    CriticalityLevel,
    InteractionConfig,
    StrategyId,
    VendorCapabilityProfile,
    VendorId,
    load_interaction_config,
)
from src.prompt_engine.interactive_storyboard import (
    AnimationEffect,
    AnimationSpec,
    ChecklistStateSpec,
    ClickInteractionMode,
    ConversationBranch,
    FallbackSpec,
    GuidedConversation,
    HotspotBounds,
    InteractionLifecycleSpec,
    InteractionResponse,
    InteractiveObject,
    InteractiveSlideSpec,
    InteractiveStoryboard,
    LinkedDetailSlideSpec,
    MandatoryContentItem,
    ObjectInteraction,
    PopupOverlaySpec,
    ProcedureState,
    ScenarioBranchSpec,
    SceneCharacter,
    SlideNavigation,
    SourceLocationRef,
    VisualSceneSpec,
)
from src.prompt_engine.paginator import AnnexureSlide, ModuleSlide, SlidePlan
from src.prompt_engine.training_content import TrainingContentPackage

_SUBCATEGORY_ENVIRONMENT_MAP: dict[SubcategoryCode, str] = {
    "T05-01": "conceptual_pharmaceutical_equipment_operation_suite",
    "T05-02": "conceptual_equipment_wash_and_sanitization_bay",
    "T05-03": "conceptual_analytical_qc_laboratory",
    "T05-04": "conceptual_controlled_sampling_suite",
    "T05-05": "conceptual_gmp_manufacturing_processing_room",
    "T05-06": "conceptual_cleanroom_and_controlled_corridor",
    "T05-07": "conceptual_pharmaceutical_maintenance_bay",
    "T05-08": "conceptual_warehouse_airlock_and_transfer_zone",
}

_SIMULATION_CUE_RE = re.compile(
    r"\b(?:loto|lockout|tagout|zero-energy|bleed|interlock|airlock|pass-box|"
    r"trial\s+run|quarantine|seal|de-dust|vacuum|wipe|transfer|isolate|restore|"
    r"padlock|danger\s+tag|status\s+label|cold-chain|shipper|stabilize)\b",
    re.I,
)
_SCHEDULE_CUE_RE = re.compile(
    r"\b(?:frequency|interval|schedule|monthly|quarterly|half-yearly|annual(?:ly)?|"
    r"daily|weekly|grace\s+window|calendar\s+days?|rolling\s+period|before\s+first\s+shift)\b",
    re.I,
)
_ACCEPTANCE_CUE_RE = re.compile(
    r"\b(?:acceptance\s+criteri\w*|permitted|prohibited|pass|fail|reject|"
    r"calibration|validat\w*|like-for-like|non-like-for-like|within\s+\d)\b",
    re.I,
)
_PROHIBITION_CUE_RE = re.compile(
    r"\b(?:never|do\s+not|must\s+not|shall\s+not|prohibited|forbidden|exempt)\b",
    re.I,
)
_WARNING_CUE_RE = re.compile(
    r"\b(?:warning|hazard|caution|never|prohibited|must\s+not|loto|lockout|"
    r"quarantine|abort|halt|reject|critical|interlock|shock|pinch|spill)\b",
    re.I,
)
_ROLE_NAME_RE = re.compile(
    r"\b(?:Engineering\s+Technician|Engineering\s+Supervisor|"
    r"Production\s*(?:/|or)\s*Laboratory\s+Supervisor|Warehouse\s+Operator|"
    r"Warehouse\s+Supervisor|Production\s+Material\s+Handler|"
    r"Quality\s+Assurance(?:\s*\(QA\))?|QA|EHS|Operator|Supervisor|Technician)\b",
    re.I,
)
_QUOTED_OR_TERM_RE = re.compile(r"\"([^\"]{3,45})\"")
_DEFINITION_TERM_RE = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9\s/()\-]{2,48}?)\s+(?:is\s+defined\s+as|refers\s+to|means)\b",
    re.I,
)
_TRAILING_STOPWORDS = frozenset({"and", "or", "the", "a", "an", "of", "for", "with", "to", "in", "on", "by", "at", "from"})
_LEADING_MODIFIER_STOPWORDS = frozenset({
    "a", "an", "the", "this", "that", "these", "those", "all", "any", "each", "every",
    "in", "on", "at", "by", "for", "from", "to", "of", "with", "without", "into", "onto",
    "within", "before", "after", "during", "prior", "across", "between", "through", "under",
    "over", "above", "below", "and", "or", "nor", "but", "while", "when", "where", "unless", "until",
    "verify", "verifying", "check", "checking", "confirm", "confirming", "ensure", "ensuring",
    "inspect", "inspecting", "clean", "cleaning", "wear", "wearing", "use", "using", "apply",
    "applying", "remove", "removing", "open", "opening", "close", "closing", "enter", "entering",
    "monitor", "monitoring", "transfer", "handling", "handle", "store", "storing", "place",
    "placing", "move", "moving", "maintain", "record", "perform", "execute", "install",
    "reinstall", "operate", "operating", "never", "shall", "must", "may", "can", "will",
    "only", "existing", "following", "designated", "appropriate", "required",
    "available", "related", "associated", "affected", "damaged", "defective", "expired",
    "broken", "torn", "worn", "loose", "visible", "continuous", "routine", "scheduled",
    "monthly", "annual", "minimum", "maximum", "at", "least", "more", "than", "less", "zero",
})
_ACRONYM_TOKENS = frozenset({
    "loto", "ppe", "hepa", "mal", "usb", "hdpe", "ss", "qa", "qc", "ehs", "pm",
    "frl", "uv", "ph", "hvac", "sop", "alcoa", "oem", "nmt", "nlt", "e-stop",
})
# Generic morphological head-noun categories for domain-agnostic scene component extraction.
_GENERIC_HEAD_NOUN_CLASSES: dict[str, tuple[str, ...]] = {
    "gauge_indicator": (
        "indicator", "gauge", "manometer", "thermometer", "check-scale", "scale",
        "meter", "monitor", "logger", "transmitter", "controller", "regulator",
        "dial", "readout", "timer",
    ),
    "hazard_zone": (
        "isolator", "padlock", "lockout", "tagout", "barrier", "cage", "ppe",
        "gloves", "goggles", "apron", "respirator", "eyewash", "alarm", "e-stop",
    ),
    "document_field": (
        "logbook", "checklist", "permit", "schedule", "worksheet", "sheet",
        "register", "record",
    ),
    "status_badge": (
        "sticker", "placard", "label", "tag",
    ),
    "material_item": (
        "container", "drum", "keg", "pallet", "trolley", "shipper", "vial",
        "flask", "bottle", "tray", "reagent", "lubricant", "grease", "spare",
        "spares", "pack",
    ),
    "facility_zone": (
        "airlock", "anteroom", "cleanroom", "chamber", "suite", "corridor",
    ),
    "equipment_component": (
        "interlock", "sink", "washbasin", "locker", "valve", "pump", "filter",
        "seal", "gasket", "guard", "sensor", "probe", "switch", "motor", "belt",
        "bearing", "housing", "nozzle", "enclosure", "cabinet", "autoclave",
        "centrifuge", "incubator", "mixer", "dryer", "press", "wrench", "manifold",
        "pipette", "column", "trap", "tubing", "pass-box", "hatch", "fastener",
        "bolt", "assembly", "instrument",
    ),
}
_GENERIC_GROUP_LABELS = frozenset({"general", "execution", "purpose & scope", "purpose", "scope", "overview", "summary"})
_HOTSPOT_POSITIONS = (
    "illustration zone (upper-left)",
    "illustration zone (center-left)",
    "illustration zone (center-right)",
    "illustration zone (lower-right)",
)
_POSITIONS = (
    "left foreground",
    "center-left",
    "center",
    "center-right",
    "right foreground",
    "upper center",
)
_PROHIBITED_NO_QUESTION_WORDS_RE = re.compile(
    r"\b(?:quiz(?:zes)?|knowledge\s+check(?:s)?|poll(?:s|ing)?|multiple[\s-]+choice|"
    r"reflection\s+question(?:s)?|q\s*&\s*a\s+test(?:s)?|assessment\s+slide(?:s)?|"
    r"assessment\s+content|answer\s+key|check\s+your\s+understanding|true\s*(?:/|or)\s*false)\b",
    re.I,
)


class _LLMObjectEnrichment(StrictContractModel):
    object_id: str
    label: str
    position: str
    instructor_explanation: str
    feedback_message: str


class _LLMInteractiveSlideProposal(StrictContractModel):
    slide_id: str
    learning_objective: str
    scene_type: str
    visual_hierarchy: str
    asset_generation_prompt: str
    object_enrichments: list[_LLMObjectEnrichment] = Field(default_factory=list)


class _LLMInteractiveBatchProposal(StrictContractModel):
    slides: list[_LLMInteractiveSlideProposal] = Field(default_factory=list)


def _slug(text: str, max_len: int = 24) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.casefold()).strip("_")
    return (cleaned[:max_len].strip("_") or "item")


def _safe_declarative(text: str) -> str:
    """Ensure interactive text never violates the No-Question Rule (no trailing '?' or quiz terms)."""
    cleaned = " ".join(text.split()).rstrip("?").strip()
    cleaned = _PROHIBITED_NO_QUESTION_WORDS_RE.sub("training review", cleaned)
    return cleaned


def _format_page(req: RequirementItem) -> str:
    if req.source.page_end is None or req.source.page_end == req.source.page:
        return f"p. {req.source.page}"
    return f"p. {req.source.page}-{req.source.page_end}"


def _clean_slide_title(slide: ModuleSlide) -> str:
    return re.sub(rf"^{re.escape(slide.module_id)}:\s*", "", slide.slide_title)


def _infer_content_bucket(slide: ModuleSlide) -> ContentBucket:
    """Map slide_kind, module_key, and content cues into canonical content buckets."""
    kind = slide.slide_kind
    text = " ".join(
        [slide.slide_title, *slide.group_labels, *(r.statement for r in slide.requirements)]
    )
    if kind == "roles" or (slide.module_key == "records" and re.search(r"\bresponsibilit\w*|roles?\b", text, re.I)):
        return "responsibilities"
    if kind in {"procedures", "pre_checks"} or slide.module_key in {"practical_sequence", "pre_checks"}:
        return "procedure_steps"
    if kind == "safety" or slide.module_key == "safety":
        return "safety_and_precautions"
    if kind == "equipment" or slide.module_key == "equipment":
        if kind in {"purpose_scope", "definitions", "references"}:
            return "references_and_definitions"
        return "materials_and_consumables"
    if kind == "parameters" or slide.module_key == "parameters":
        has_sched = bool(_SCHEDULE_CUE_RE.search(text))
        has_physical_limits = bool(
            re.search(r"(?:°C|bar|kPa|Pa|mm|cm|N·m|kg|%|rpm)", text, re.I)
        )
        if has_sched and not has_physical_limits:
            return "frequency_and_schedule"
        if _ACCEPTANCE_CUE_RE.search(text) and not has_sched:
            return "acceptance_criteria"
        return "parameters_and_limits"
    if kind == "inspection_verification":
        return "acceptance_criteria"
    if kind == "exceptions_escalation" or slide.module_key == "controls":
        return "deviations_and_exceptions"
    if kind == "documentation_records" or slide.module_key == "records":
        return "records_and_logs"
    if kind in {"purpose_scope", "definitions", "references"}:
        return "references_and_definitions"
    return "procedure_steps"


def _infer_criticality_and_complexity(
    slide: ModuleSlide,
    training_content: TrainingContentPackage | None,
) -> tuple[CriticalityLevel, str, ComplexityLevel, str]:
    """Infer K1-K4 and X1-X4 instructional proxies without fabricating upstream metadata."""
    u_by_id = (
        {u.req_id: u for u in training_content.requirements_understanding}
        if training_content is not None
        else {}
    )
    reqs = slide.requirements
    priorities = [u_by_id[r.req_id].sub_priority for r in reqs if r.req_id in u_by_id]
    joined = " ".join(
        [*(r.statement for r in reqs), *(e for r in reqs for e in r.exceptions), *(l for r in reqs for l in r.verbatim_limits)]
    )

    is_non_warning_section = slide.slide_kind in {"definitions", "references", "purpose_scope"}
    if slide.module_key in {"safety", "controls"} or (
        not is_non_warning_section and "A1" in priorities and _WARNING_CUE_RE.search(joined)
    ):
        crit: CriticalityLevel = "K4"
        crit_basis = "Inferred K4 proxy from safety/escalation gate cues and Priority A1 obligations."
    elif "A1" in priorities or any(r.verbatim_limits for r in reqs):
        crit = "K3"
        crit_basis = "Inferred K3 proxy from mandatory Priority A1 rules or quantitative acceptance limits."
    elif "A2" in priorities:
        crit = "K2"
        crit_basis = "Inferred K2 proxy from operational Priority A2 execution/documentation duties."
    else:
        crit = "K1"
        crit_basis = "Inferred K1 proxy from foundational Priority B/C context."

    total_limits = sum(len(r.verbatim_limits) for r in reqs)
    total_exc = sum(len(r.exceptions) for r in reqs)
    has_tables = any(parse_table_fields(r.statement) for r in reqs)
    if len(reqs) >= 4 and (total_exc >= 2 or (total_limits >= 3 and _SIMULATION_CUE_RE.search(joined))):
        comp: ComplexityLevel = "X4"
        comp_basis = "Inferred X4 proxy from multi-requirement conditional branching and coupled limits."
    elif has_tables or total_limits >= 2 or total_exc >= 1 or len(reqs) >= 3:
        comp = "X3"
        comp_basis = "Inferred X3 proxy from structured multi-parameter criteria or multi-step dependencies."
    elif len(reqs) >= 2:
        comp = "X2"
        comp_basis = "Inferred X2 proxy from multi-item operational grouping."
    else:
        comp = "X1"
        comp_basis = "Inferred X1 proxy from single concise requirement."

    return crit, crit_basis, comp, comp_basis


def _select_interaction_strategies(
    slide: ModuleSlide,
    bucket: ContentBucket,
    criticality: CriticalityLevel,
    complexity: ComplexityLevel,
    rigor: TrainingRigor,
    config: InteractionConfig,
) -> tuple[bool, list[StrategyId], str, str | None]:
    """Select justified interaction strategies (or static visual explanation) using config rules."""
    mapping = config.content_bucket_mappings[bucket]
    text = " ".join(
        [slide.slide_title, *slide.group_labels, *(r.statement for r in slide.requirements), *(e for r in slide.requirements for e in r.exceptions)]
    )

    # Do not force complex interactions onto simple framing, background, or reference slides.
    if slide.slide_kind in {"purpose_scope", "references"}:
        return (
            False,
            [],
            "Framing/reference slide communicates clearest as a static visual layout without artificial interaction.",
            "Static visual explanation avoids unnecessary interaction overhead on non-procedural framing content.",
        )
    if mapping.allow_static_when_simple and len(slide.requirements) <= 1 and complexity == "X1" and criticality == "K1":
        return (
            False,
            [],
            "Single low-complexity foundational item is best presented as a clear static visual card.",
            "Simple single-item content does not justify multi-control interaction.",
        )

    selected: list[StrategyId] = []
    reasons: list[str] = []

    if bucket == "responsibilities":
        selected.append("I03")
        reasons.append("Role assignments suit Guided Conversation (I03) with illustrated workplace characters.")
    elif bucket == "procedure_steps":
        if slide.slide_kind == "pre_checks":
            selected.extend(["I07", "I04"])
            reasons.append("Pre-execution readiness checks suit Interactive Checklist (I07) paired with Sequential Animation (I04).")
            if any(r.exceptions for r in slide.requirements):
                selected.append("I06")
                reasons.append("Conditional check-failure exceptions support Scenario Branching (I06).")
        else:
            selected.append("I04")
            reasons.append("Ordered SOP steps require Sequential Animation (I04) with mandatory step-order lock.")
            if _SIMULATION_CUE_RE.search(text) or rigor in {"TR4", "TR5"}:
                selected.append("I05")
                reasons.append("Physical state transitions/isolation/transfer steps justify Interactive Simulation (I05).")
            elif any(r.verbatim_limits for r in slide.requirements):
                selected.append("I02")
                reasons.append("Component-specific limits during steps justify Visual Hotspots (I02).")
    elif bucket == "safety_and_precautions":
        selected.append("I02")
        reasons.append("Hazard and PPE controls suit Visual Hotspots (I02) on an illustrated safety scene.")
        if _PROHIBITION_CUE_RE.search(text):
            selected.append("I09")
            reasons.append("Explicit prohibitions contrast cleanly using Visual Comparison (I09).")
        if any(r.exceptions for r in slide.requirements) or _SIMULATION_CUE_RE.search(text):
            selected.append("I06" if any(r.exceptions for r in slide.requirements) else "I05")
            reasons.append("Conditional safety triggers/isolation controls warrant branching or state demonstration.")
    elif bucket == "materials_and_consumables":
        selected.append("I01")
        reasons.append("Equipment and material inventory suits Click-to-Reveal (I01) gallery cards.")
        if any(r.verbatim_limits for r in slide.requirements) or complexity in {"X3", "X4"}:
            selected.append("I02")
            reasons.append("Specified equipment grades/components justify Visual Hotspots (I02).")
    elif bucket == "parameters_and_limits":
        selected.append("I08")
        reasons.append("Quantitative limits and tolerances suit Parameter Exploration (I08) gauges.")
        if any(r.exceptions for r in slide.requirements):
            selected.append("I06")
            reasons.append("Out-of-spec escalation actions pair naturally with Scenario Branching (I06).")
    elif bucket == "frequency_and_schedule":
        selected.extend(["I01", "I04"])
        reasons.append("Intervals, grace windows, and scheduling suit timeline Click-to-Reveal (I01) and Sequential Animation (I04).")
    elif bucket == "acceptance_criteria":
        selected.append("I08" if any(r.verbatim_limits for r in slide.requirements) else "I07")
        selected.append("I09")
        reasons.append("Pass/fail boundaries and tolerances combine Parameter/Checklist inspection with Visual Comparison (I09).")
    elif bucket == "deviations_and_exceptions":
        selected.append("I06")
        reasons.append("Excursion, breakdown, and quarantine rules suit Scenario Branching (I06).")
        if _PROHIBITION_CUE_RE.search(text) or any(r.verbatim_limits for r in slide.requirements):
            selected.append("I09")
            reasons.append("Compliant vs restricted/exempt conditions benefit from Visual Comparison (I09).")
    elif bucket == "records_and_logs":
        selected.append("I10")
        reasons.append("Controlled forms, log entries, and retention rules suit Interactive Document (I10).")
        if _ROLE_NAME_RE.search(text):
            selected.append("I03")
            reasons.append("Dual verification/review sign-off roles benefit from Guided Conversation (I03) clarification.")
    else:  # references_and_definitions
        selected.append("I01")
        reasons.append("Definitions and terminology suit clean Click-to-Reveal (I01) glossary cards without operational simulation.")

    deduped = list(dict.fromkeys(selected))[:3]
    return True, deduped, " ".join(reasons), None


def _trim_phrase(words: list[str], max_words: int = 6) -> str:
    """Trim a short phrase cleanly without dangling articles, conjunctions, or prepositions."""
    chosen = [w.strip(",.;:") for w in words[:max_words]]
    while len(chosen) > 2 and chosen[-1].casefold() in _TRAILING_STOPWORDS:
        chosen.pop()
    return " ".join(chosen).strip(".,;: ")


def _extract_object_label(
    req: RequirementItem,
    bucket: ContentBucket,
    slide_title: str = "",
    *,
    shared_group_count: int = 1,
) -> str:
    """Derive a clean, specific learner-facing object label strictly from requirement evidence."""
    fields = parse_table_fields(req.statement)
    if fields:
        first_val = fields[0][1].strip()
        if 2 <= len(first_val) <= 48:
            return first_val
    if bucket == "responsibilities":
        role_m = _ROLE_NAME_RE.search(f"{req.group_label} {req.statement}")
        if role_m:
            return role_m.group(0)
    def_m = _DEFINITION_TERM_RE.match(req.statement.strip())
    if def_m:
        return def_m.group(1).strip()
    head = req.statement.split(":", 1)[0].strip() if ":" in req.statement[:55] else ""
    if head and 3 <= len(head) <= 48 and head.casefold() not in {"purpose", "applies to", "excludes"}:
        return head
    quoted = _QUOTED_OR_TERM_RE.search(req.statement)
    if quoted and bucket in {"references_and_definitions", "safety_and_precautions"}:
        return quoted.group(1)

    core_title = re.sub(r"\s*\(Part \d+ of \d+\)$", "", slide_title, flags=re.I).strip()
    grp = (req.group_label or "").strip()
    grp_is_generic = (
        not grp
        or grp.casefold() in _GENERIC_GROUP_LABELS
        or grp.casefold() == core_title.casefold()
        or shared_group_count > 1
    )
    if not grp_is_generic and len(grp) <= 48:
        return grp

    clean_stmt = re.sub(r"^(?:verify|confirm|ensure|check|inspect)\s+(?:that|whether)\s+", "", req.statement.strip(), flags=re.I)
    words = clean_stmt.split()
    phrase = _trim_phrase(words, max_words=6)
    return phrase[:48].strip() or _trim_phrase(req.statement.split(), max_words=5)


def _format_entity_label(tokens: list[str]) -> str:
    """Title-case an extracted noun phrase while preserving technical acronyms and codes."""
    formatted: list[str] = []
    for raw in tokens:
        clean = raw.strip(".,;:()[]{}\"'")
        if not clean:
            continue
        low = clean.casefold()
        if low in _ACRONYM_TOKENS or re.fullmatch(r"[A-Z]{2,}(?:-\d+)?", clean):
            formatted.append(clean.upper())
        elif "-" in clean:
            formatted.append("-".join(p.upper() if p.casefold() in _ACRONYM_TOKENS else p.capitalize() for p in clean.split("-")))
        else:
            formatted.append(clean.capitalize())
    return " ".join(formatted)


def _assign_hotspot_bounds(index: int, total: int, *, zone_kind: Literal["illustration", "card"]) -> HotspotBounds:
    """Allocate non-overlapping spatial coordinates inside the 16:9 canvas layout."""
    safe_total = max(1, total)
    if zone_kind == "illustration":
        # Top-left / center 70% illustration zone (x: 4..66%, y: 15..66%) split dynamically across rows.
        cols = 2 if safe_total > 1 else 1
        rows = max(1, math.ceil(safe_total / cols))
        col = (index - 1) % cols
        row = (index - 1) // cols
        gap = 1.5
        slot_w = round((60.0 - gap * (cols - 1)) / cols, 1)
        slot_h = round(max(3.0, (50.0 - gap * (rows - 1)) / rows), 1)
        x_pct = round(4.0 + col * (slot_w + gap), 1)
        y_pct = round(15.0 + row * (slot_h + gap), 1)
        return HotspotBounds(
            x_pct=x_pct,
            y_pct=y_pct,
            width_pct=slot_w,
            height_pct=slot_h,
            canvas_zone=f"illustration_canvas_row{row + 1}_col{col + 1}",
        )
    # Right/bottom foreground controls strip (y: 69..95%) disjoint from illustration zone and multi-row safe.
    cols = min(safe_total, 5)
    rows = max(1, math.ceil(safe_total / cols))
    col = (index - 1) % cols
    row = (index - 1) // cols
    gap_x = 1.5
    gap_y = 1.2
    slot_w = round((90.0 - gap_x * (cols - 1)) / cols, 1)
    slot_h = round(max(3.0, (25.0 - gap_y * (rows - 1)) / rows), 1)
    x_pct = round(4.0 + col * (slot_w + gap_x), 1)
    y_pct = round(69.0 + row * (slot_h + gap_y), 1)
    return HotspotBounds(
        x_pct=x_pct,
        y_pct=y_pct,
        width_pct=slot_w,
        height_pct=slot_h,
        canvas_zone=f"interactive_rail_row{row + 1}_col{col + 1}",
    )


def _extract_illustration_hotspots(
    slide: ModuleSlide,
    strategies: list[StrategyId],
) -> list[tuple[str, str, RequirementItem, str]]:
    """Dynamically extract clickable physical/instrument/facility/record objects from slide text.

    Uses domain-agnostic morphological head-noun extraction + table-field parsing without
    hardcoding SOP IDs, equipment brands, or fixed document templates.
    Returns tuples of (hotspot_label, object_type, source_req, source_trigger_phrase).
    """
    # Conceptual glossary, framing, reference, and role slides must never spawn equipment hotspots.
    if slide.slide_kind in {"definitions", "references", "purpose_scope", "roles"}:
        return []
    if not any(s in strategies for s in ("I01", "I02", "I04", "I05", "I07", "I08", "I10")):
        return []

    _ambiguous_single_heads = frozenset({
        "instrument", "equipment", "device", "system", "machine", "apparatus",
        "component", "material", "reagent", "sample", "record", "log", "form",
        "document", "area", "zone", "room", "unit", "item", "sensor", "probe",
        "meter", "gauge", "press", "label", "tag", "sheet", "switch", "dial",
        "readout", "timer", "spare", "spares", "pack", "assembly", "record",
        "register", "monitor", "indicator", "scale", "cabinet", "chamber",
        "enclosure", "housing", "holder", "container", "tray",
    })

    head_to_type: dict[str, str] = {}
    for obj_type, heads in _GENERIC_HEAD_NOUN_CLASSES.items():
        for h in heads:
            head_to_type[h] = obj_type

    discovered: list[tuple[str, str, RequirementItem, str]] = []
    seen_labels: set[str] = set()

    for req in slide.requirements:
        blob = f"{req.statement} {' '.join(req.exceptions)}"
        # 1. Check multi-word generic documentation compounds first.
        for doc_phrase in ("work order", "history card", "transfer log", "pm schedule", "status label", "status tag"):
            pat = re.compile(rf"\b((?:[A-Za-z0-9\-]+\s+){{0,2}}{re.escape(doc_phrase)}s?)\b", re.I)
            m = pat.search(blob)
            if m:
                tokens = m.group(1).split()
                while len(tokens) > 2 and tokens[0].casefold() in _LEADING_MODIFIER_STOPWORDS:
                    tokens.pop(0)
                label = _format_entity_label(tokens)
                obj_type = "status_badge" if "label" in doc_phrase or "tag" in doc_phrase else "document_field"
                if label.casefold() not in seen_labels:
                    seen_labels.add(label.casefold())
                    discovered.append((label, obj_type, req, m.group(1)))
                    if len(discovered) >= 4:
                        return discovered

        # 2. Extract dynamic noun phrases anchored on generic technical/facility head nouns.
        raw_tokens = re.findall(r"[A-Za-z0-9°%]+(?:-[A-Za-z0-9]+)*|[.,;:/()]", blob)
        for idx, tok in enumerate(raw_tokens):
            norm_tok = tok.casefold()
            singular = norm_tok[:-1] if len(norm_tok) > 4 and norm_tok.endswith("s") and not norm_tok.endswith("ss") else norm_tok
            matched_head = norm_tok if norm_tok in head_to_type else (singular if singular in head_to_type else None)
            if matched_head is None:
                continue
            obj_type = head_to_type[matched_head]
            # Collect up to 2 valid preceding modifier words inside the same clause.
            mods: list[str] = []
            for back in range(1, 3):
                if idx - back < 0:
                    break
                prev = raw_tokens[idx - back]
                if prev in {".", ",", ";", ":", "/", "(", ")"} or prev.casefold() in _LEADING_MODIFIER_STOPWORDS or prev.casefold() in {"same", "hold", "such", "other", "given", "both", "any", "each", "affected"}:
                    break
                if re.fullmatch(r"\d+(?:\.\d+)?", prev) and back == 1:
                    mods.insert(0, prev)
                elif re.fullmatch(r"[A-Za-z][A-Za-z0-9\-]{1,}", prev):
                    mods.insert(0, prev)
                else:
                    break
            head_clean = singular if norm_tok.endswith("s") and norm_tok != "ppe" and not norm_tok.endswith("ss") else tok
            # Skip imperative verb uses of "press" (e.g., "Press zero", "Press enter", "Press start").
            if matched_head == "press" and idx + 1 < len(raw_tokens):
                next_low = raw_tokens[idx + 1].casefold()
                if next_low in {"zero", "enter", "start", "stop", "tare", "hold", "ok", "and", "or", "the", "a", "an", "onto", "down", "firmly"}:
                    continue
            phrase_tokens = [*mods, head_clean]
            if len(phrase_tokens) == 1 and (
                matched_head in _ambiguous_single_heads
                or obj_type in {"material_item", "facility_zone", "document_field", "equipment_component"}
            ):
                # Avoid ambiguous unqualified single nouns (e.g., "Instrument", "Area", "Press").
                continue
            label = _format_entity_label(phrase_tokens)
            raw_phrase = " ".join([*mods, tok])
            low_lbl = label.casefold()
            if (
                3 <= len(label) <= 44
                and low_lbl not in seen_labels
                and not any(
                    re.search(rf"\b{re.escape(low_lbl)}\b", existing)
                    for existing in seen_labels
                )
            ):
                seen_labels.add(low_lbl)
                discovered.append((label, obj_type, req, raw_phrase))
                if len(discovered) >= 4:
                    return discovered
    return discovered


def _clean_excerpt(text: str, max_chars: int = 160) -> str:
    """Shorten a clause on a word boundary without cutting mid-word or mid-quantity."""
    from src.first_stage.source_obligations import QUANTITY_RE

    collapsed = " ".join(text.split()).strip()
    if len(collapsed) <= max_chars:
        return collapsed
    cut = max_chars - 3
    for qm in QUANTITY_RE.finditer(collapsed):
        if qm.start() < cut < qm.end():
            cut = qm.start()
            break
    shortened = collapsed[:cut].rstrip()
    if cut == max_chars - 3 and " " in shortened:
        shortened = shortened.rsplit(" ", 1)[0]
    return shortened.rstrip(",;:") + "..."


def _extract_escalation_and_action(req: RequirementItem) -> tuple[str, str]:
    """Derive immediate containment action and escalation target/SLA from SOP requirement text."""
    blob = " ".join([req.statement, *req.exceptions])
    imm_match = re.search(
        r"\b(?:immediately\s+|must\s+|shall\s+)?(halt[^.;]+|abort[^.;]+|quarantine[^.;]+|reject[^.;]+|place\s+the\s+equipment\s+on\s+hold[^.;]+|segregate[^.;]+)",
        blob,
        re.I,
    )
    immediate = imm_match.group(1).strip() if imm_match else _clean_excerpt(req.statement, 160)
    esc_match = re.search(
        r"\b(?:initiate|notify|log|report|escalate)\b[^.;]*",
        blob,
        re.I,
    )
    escalation = esc_match.group(0).strip() if esc_match else (
        "; ".join(req.exceptions) if req.exceptions else "Escalate to Area Supervisor / QA per SOP"
    )
    return _safe_declarative(_clean_excerpt(immediate, 180)), _safe_declarative(_clean_excerpt(escalation, 160))


def _strategy_learner_action(
    strategy: StrategyId,
    label: str,
    pos: str,
    step_idx: int,
    *,
    is_illustration_hotspot: bool = False,
    slide_title: str = "",
) -> str:
    """Build a distinct, strategy-specific learner action phrase."""
    if is_illustration_hotspot:
        scene_ctx = f" on '{slide_title}'" if slide_title else ""
        return f"Click the illustrated '{label}' component inside the visual scene{scene_ctx} ({pos})"
    templates: dict[StrategyId, str] = {
        "I01": f"Click the '{label}' gallery card ({pos}) to reveal specifications and applicability",
        "I02": f"Click hotspot marker on '{label}' ({pos}) inside the instructional illustration",
        "I03": f"Select '{label}' ({pos}) to open the guided trainer inquiry panel",
        "I04": f"Advance sequence to Stage {step_idx}: click '{label}' ({pos}) after prior stage completes",
        "I05": f"Trigger simulated state action on '{label}' ({pos}) in mandatory SOP order",
        "I06": f"Select the '{label}' condition card ({pos}) to trace the SOP decision and escalation branch",
        "I07": f"Click unchecked checklist item '{label}' ({pos}) to mark reviewed and inspect verification rules",
        "I08": f"Click the '{label}' gauge/scale ({pos}) to inspect operating band and excursion trigger",
        "I09": f"Select '{label}' ({pos}) on the split comparison view to contrast compliant vs prohibited practice",
        "I10": f"Click the '{label}' zone ({pos}) on the illustrated controlled form",
    }
    return templates[strategy]


def _strategy_coaching_and_feedback(
    strategy: StrategyId,
    label: str,
    rendered_stmt: str,
    req: RequirementItem,
    step_idx: int,
    *,
    paired_labels: list[str] | None = None,
) -> tuple[str, str]:
    """Generate distinct operational coaching explanation and concise feedback grounded in SOP specifics."""
    limits_note = f" Enforced criteria: {'; '.join(req.verbatim_limits)}." if req.verbatim_limits else ""
    exc_note = f" If nonconforming: {'; '.join(req.exceptions)}." if req.exceptions else ""
    cit = f"{req.source.section} | {_format_page(req)}"
    summary_clause = _clean_excerpt(_safe_declarative(rendered_stmt), 150)
    pair_note = (
        f" Highlights {', '.join(paired_labels)} inside the scene illustration."
        if paired_labels
        else ""
    )

    if strategy == "I02":
        explanation = f"Illustrated component '{label}': {summary_clause}.{limits_note}{exc_note}"
        feedback = f"Hotspot '{label}' inspected ({cit}).{pair_note}{limits_note} Click Close to explore remaining visual hotspots."
    elif strategy == "I03":
        explanation = f"Role & accountability focus ({label}): {summary_clause}.{limits_note}{exc_note}"
        feedback = f"Instructor briefing confirmed for '{label}' ({cit}). Select another role topic or Return to Topics."
    elif strategy == "I04":
        explanation = f"Stage {step_idx} ({label}) must execute before subsequent steps: {summary_clause}.{limits_note}{exc_note}"
        feedback = f"Stage {step_idx} ('{label}') demonstrated ({cit}); next sequential stage unlocked."
    elif strategy == "I05":
        explanation = f"Simulated physical state change ({label}): {summary_clause}.{limits_note}{exc_note}"
        feedback = f"State transition shown for '{label}' ({cit}) — training demonstration only."
    elif strategy == "I06":
        explanation = f"Condition trigger '{label}': {summary_clause}.{limits_note}{exc_note}"
        feedback = f"Escalation branch '{label}' traced ({cit}). Compare alternate conditions or Return to Branches."
    elif strategy == "I07":
        explanation = f"Checklist verification '{label}': {summary_clause}.{limits_note}{exc_note}"
        feedback = f"Card '{label}' animated from unchecked to checked ({cit}).{pair_note} Training progress updated (simulation only)."
    elif strategy == "I08":
        explanation = f"Parameter boundary '{label}': {summary_clause}.{limits_note}{exc_note}"
        feedback = f"Gauge band highlighted for '{label}' ({cit}).{limits_note} Review excursion action before closing."
    elif strategy == "I09":
        explanation = f"Permitted vs prohibited contrast ({label}): {summary_clause}.{limits_note}{exc_note}"
        feedback = f"Comparison panel '{label}' reviewed ({cit}); critical safety warning stays visible."
    elif strategy == "I10":
        explanation = f"Controlled record requirement ({label}): {summary_clause}.{limits_note}{exc_note}"
        feedback = f"Document zone '{label}' reviewed ({cit}) — training illustration only, not an electronic signature."
    else:
        explanation = f"SOP specification ({label}): {summary_clause}.{limits_note}{exc_note}"
        feedback = f"Detail card '{label}' revealed ({cit}). Close panel to return to overview."
    return _safe_declarative(explanation), _safe_declarative(feedback)


def _scene_backdrop_for_bucket(
    bucket: ContentBucket,
    environment: str,
    title: str,
    labels: list[str],
    config: InteractionConfig,
    *,
    has_checklist: bool = False,
    hotspot_labels: list[str] | None = None,
) -> tuple[str, str, str]:
    """Produce tailored background, foreground, and asset prompt per content bucket."""
    env_label = environment.replace("_", " ")
    if env_label.startswith("conceptual "):
        env_label = env_label[len("conceptual ") :]
    visual_strategy = config.content_bucket_mappings[bucket].visual_strategy
    combined_visuals = list(dict.fromkeys([*(hotspot_labels or []), *labels]))
    items_phrase = ", ".join(combined_visuals[:7]) if combined_visuals else title
    checklist_note = (
        " Render all checklist controls as UNCHECKED empty boxes (no baked-in static green checkmarks). "
        if has_checklist
        else ""
    )
    hotspot_note = (
        f" Draw the following illustration elements as clearly separated, independently clickable regions/vector groups "
        f"with clean outlines and transparent overlay hit-targets: {', '.join(hotspot_labels)}."
        if hotspot_labels
        else " Arrange all visual elements cleanly with distinct component boundaries so each can receive clickable PowerPoint trigger shapes."
    )

    if bucket == "parameters_and_limits":
        bg = f"Clean instrument console backdrop inside a {env_label} with neutral grid lines and dedicated gauge zones."
        fg = "Calibrated dial gauges, digital readout bars, green nominal bands, and red out-of-spec markers for each parameter."
        prompt = (
            f"Create a conceptual {env_label} instrumentation dashboard ({visual_strategy.lower()}) for '{title}' "
            f"showing distinct, clickable gauges and measurement scales for: {items_phrase}. Include clear green "
            "nominal operating zones, red excursion boundaries, instrument icons, and open margin space for tolerance readouts."
        )
    elif bucket == "records_and_logs":
        bg = f"Clean GMP documentation desk inside a {env_label} with soft neutral contrast."
        fg = "Schematic blank controlled form pages, status tag icons, sign-off signature boxes, and archival timeline badges."
        prompt = (
            f"Create a conceptual {env_label} documentation illustration ({visual_strategy.lower()}) for '{title}' "
            f"displaying schematic form/logbook zones labeled {items_phrase}, with clickable entry, counter-sign, "
            "and retention callout regions plus a clear 'Training Illustration Only' watermark."
        )
    elif bucket == "deviations_and_exceptions":
        bg = f"Split decision-scene backdrop inside a {env_label} separating normal workflow from quarantine/hold isolation."
        fg = "Clickable symptom/excursion condition cards linked by directional arrows to hold-tag, quarantine, and QA escalation zones."
        prompt = (
            f"Create a conceptual {env_label} scenario branching illustration ({visual_strategy.lower()}) for '{title}' "
            f"depicting selectable condition cards ({items_phrase}) connected via clear decision arrows to hold tags, "
            "quarantine indicators, and escalation callout panels with an always-visible safety warning strip."
        )
    elif bucket == "safety_and_precautions":
        bg = f"High-clarity hazard-zone cutaway inside a {env_label} with color-coded safety boundaries."
        fg = "Illustrated PPE gear, lockout/interlock hardware, hazard warning markers, and permitted-vs-prohibited contrast zones."
        prompt = (
            f"Create a conceptual {env_label} safety and hazard illustration ({visual_strategy.lower()}) for '{title}' "
            f"featuring independently clickable safety hotspots for: {items_phrase}. Highlight PPE, isolation points, "
            "and prohibited zones with high-contrast amber/red warning markers and space for detail panels."
        )
    elif bucket == "responsibilities":
        bg = f"Workplace collaboration scene inside a {env_label} showing distinct functional stations."
        fg = "Illustrated GMP personnel characters in role-appropriate attire beside selectable inquiry topic buttons and speech-bubble area."
        prompt = (
            f"Create a conceptual {env_label} role-collaboration illustration ({visual_strategy.lower()}) for '{title}' "
            f"featuring distinct workplace characters ({items_phrase}) with clickable topic badges and clean speech-bubble space."
        )
    elif bucket == "procedure_steps":
        bg = f"Ordered multi-stage operational bay inside a {env_label} with a clear left-to-right workflow rail."
        fg = "Numbered sequential equipment/process stations, directional connector arrows, and active/pending status badges."
        prompt = (
            f"Create a conceptual {env_label} sequential process scene ({visual_strategy.lower()}) for '{title}' "
            f"depicting ordered stage stations and visual equipment ({items_phrase}) arranged cleanly with directional transition arrows, "
            "status indicators, and open space for instructor callout overlays."
        )
    elif bucket == "references_and_definitions":
        bg = "Clean, light, minimal glossary board with generous whitespace and subtle neutral grid lines (no industrial machinery backdrop)."
        fg = f"Balanced grid of compact clickable glossary term cards ({items_phrase}); each card face shows only the term and an expand hint, revealing a compact definition callout on click."
        prompt = (
            f"Create a clean, minimal visual glossary slide for '{title}' using compact clickable term cards for: "
            f"{items_phrase}. Keep the background light and uncluttered with NO equipment room, NO maintenance bay, "
            "NO magnified zoom overlays, and generous open margin space for a compact, initially closed definition panel "
            "(max 32 percent slide width, never covering the term cards)."
        )
        return bg, fg, prompt
    else:
        bg = f"Clean neutral {env_label} workspace backdrop with subtle visual zoning."
        fg = "Distinct clickable equipment/material cards with callout markers and an always-visible compliance banner."
        prompt = (
            f"Create a conceptual {env_label} illustration ({visual_strategy.lower()}) for '{title}' containing "
            f"clearly separated, independently selectable components: {items_phrase}. Use distinct outlines, numbered "
            "callout pins, and reserved space for compact explanation overlays."
        )
    prompt += hotspot_note + checklist_note + " Do not invent unverified facility floorplans, brand logos, or unstated equipment ratings."
    return bg, fg, prompt


def _object_type_for_bucket(bucket: ContentBucket, strategy: StrategyId) -> str:
    if strategy == "I03":
        return "character"
    if strategy == "I08":
        return "gauge_indicator"
    if strategy == "I10":
        return "document_field"
    if strategy == "I07":
        return "checklist_item"
    if strategy == "I09":
        return "comparison_panel"
    if strategy == "I06":
        return "condition_card"
    if strategy in {"I04", "I05"}:
        return "step_stage"
    mapping = {
        "safety_and_precautions": "hazard_zone",
        "materials_and_consumables": "material_item",
        "parameters_and_limits": "gauge_indicator",
        "records_and_logs": "document_field",
        "deviations_and_exceptions": "condition_card",
        "responsibilities": "character",
        "acceptance_criteria": "comparison_panel",
        "frequency_and_schedule": "step_stage",
        "references_and_definitions": "glossary_card",
        "procedure_steps": "step_stage",
    }
    return mapping.get(bucket, "equipment_component")


def _click_modes_for_strategy(
    strategy: StrategyId,
    *,
    is_illustration_hotspot: bool = False,
) -> list[ClickInteractionMode]:
    """Return explicit Click-to-* behavior modes matching instructional strategy."""
    if is_illustration_hotspot or strategy == "I02":
        return ["click_to_zoom", "click_to_popup", "click_to_highlight", "click_to_close", "click_to_reset"]
    if strategy in {"I04", "I05"}:
        return ["click_to_demonstrate", "click_to_highlight", "click_to_popup", "click_to_close", "click_to_reset"]
    if strategy == "I06":
        return ["click_to_branch", "click_to_popup", "click_to_highlight", "click_to_close", "click_to_reset"]
    if strategy == "I07":
        return ["click_to_check", "click_to_highlight", "click_to_popup", "click_to_close", "click_to_reset"]
    if strategy == "I08":
        return ["click_to_reveal", "click_to_popup", "click_to_highlight", "click_to_close", "click_to_reset"]
    if strategy == "I09":
        return ["click_to_highlight", "click_to_branch", "click_to_reveal", "click_to_close", "click_to_reset"]
    return ["click_to_reveal", "click_to_popup", "click_to_highlight", "click_to_close", "click_to_reset"]


def _build_interaction_lifecycle(
    strategy: StrategyId,
    initial_state: str,
    visual_state: str,
) -> InteractionLifecycleSpec:
    """Build complete state lifecycle transitions from initial through closed and reset."""
    if strategy in {"I04", "I05"}:
        return InteractionLifecycleSpec(
            initial_state=initial_state,
            selected_state="selected",
            highlighted_state=visual_state,
            explanation_visible_state="explanation_visible",
            demonstration_running_state="demonstration_running",
            demonstration_completed_state="demonstration_completed",
            closed_state="closed_returned_to_scene",
            reset_state="reset_to_initial_scene",
            valid_transitions=[
                f"{initial_state} -> selected",
                "selected -> demonstration_running",
                "demonstration_running -> demonstration_completed",
                f"demonstration_completed -> {visual_state}",
                f"{visual_state} -> explanation_visible",
                "explanation_visible -> closed_returned_to_scene",
                "* -> reset_to_initial_scene",
            ],
        )
    if strategy == "I07":
        return InteractionLifecycleSpec(
            initial_state="unchecked",
            selected_state="selected",
            highlighted_state="highlighted_checked",
            explanation_visible_state="explanation_visible",
            acknowledged_state="acknowledged_checked_training_only",
            closed_state="closed_returned_to_scene",
            reset_state="reset_to_initial_scene",
            valid_transitions=[
                "unchecked -> selected",
                "selected -> highlighted_checked",
                "highlighted_checked -> acknowledged_checked_training_only",
                "acknowledged_checked_training_only -> explanation_visible",
                "explanation_visible -> closed_returned_to_scene",
                "* -> reset_to_initial_scene",
            ],
        )
    return InteractionLifecycleSpec(
        initial_state=initial_state,
        selected_state="selected",
        highlighted_state=visual_state,
        explanation_visible_state="explanation_visible",
        closed_state="closed_returned_to_scene",
        reset_state="reset_to_initial_scene",
        valid_transitions=[
            f"{initial_state} -> selected",
            f"selected -> {visual_state}",
            f"{visual_state} -> explanation_visible",
            "explanation_visible -> closed_returned_to_scene",
            "* -> reset_to_initial_scene",
        ],
    )


def _build_popup_spec(
    popup_id: str,
    label: str,
    close_trigger_shape: str,
    *,
    is_hotspot: bool,
    strategy: StrategyId,
) -> PopupOverlaySpec:
    """Create object-specific popup overlay and close button binding specification."""
    magnify = (
        f"Display compact magnified inset for '{label}' anchored in margin space (never obscuring the main scene)."
        if (is_hotspot and strategy == "I02")
        else None
    )
    return PopupOverlaySpec(
        popup_id=popup_id,
        popup_title=f"{label} — Instructional Guidance",
        trigger_method="on_click_transparent_hotspot" if is_hotspot else "on_click_object",
        close_button_id=close_trigger_shape,
        close_behavior=f"Click '{close_trigger_shape}' (Close [X]) to Fade Out '{popup_id}', clear highlight, and return to scene.",
        magnified_view_note=magnify,
    )


def _animation_for_strategy(
    strategy: StrategyId,
    req: RequirementItem,
    *,
    trigger_shape_name: str = "",
    close_trigger_shape: str = "",
    popup_id: str = "",
    paired_labels: list[str] | None = None,
) -> AnimationSpec:
    accel_note: str | None = None
    if req.verbatim_limits:
        accel_note = (
            f"Accelerated instructional animation (~350-450 ms) illustrates the visual state only; "
            f"actual SOP-mandated criteria remain {', '.join(req.verbatim_limits)}."
        )
    pair_step = (
        f"4. Emphasis glow/zoom on illustrated {', '.join(paired_labels)} (350 ms, With Previous)"
        if paired_labels
        else "4. Reveal Close [X] button inside popup overlay (Fade In, With Previous)"
    )
    close_shape = close_trigger_shape or f"CLS_{trigger_shape_name}"
    pop_ref = popup_id or f"POP_{trigger_shape_name}"
    exit_seq = [
        f"1. Trigger On Click of '{close_shape}': Exit (Fade Out) '{pop_ref}' (250 ms)",
        "2. Clear active highlight/glow/zoom on object and restore neutral state (200 ms, With Previous)",
    ]
    if strategy == "I02":
        return AnimationSpec(
            effect="component_zoom",
            execution_mode="learner_triggered_only",
            animation_categories=["emphasis", "zoom", "entrance", "exit"],
            trigger="on_click",
            duration_ms=350,
            visual_state_change="Highlight clicked hotspot marker, zoom/accentuate component inside illustration, and open anchored detail callout.",
            accelerated_demo_note=accel_note,
            trigger_shape_name=trigger_shape_name,
            close_trigger_shape=close_shape,
            initial_visibility="visible_neutral",
            powerpoint_animation_sequence=[
                f"1. Trigger On Click of '{trigger_shape_name}': Emphasis Pulse + component border glow (250 ms)",
                "2. Grow/Zoom component callout badge (350 ms, With Previous)",
                f"3. Entrance (Fade In) popup '{pop_ref}' (300 ms, After Previous)",
                pair_step,
            ],
            exit_animation_sequence=exit_seq,
        )
    if strategy == "I03":
        return AnimationSpec(
            effect="popup_panel",
            execution_mode="learner_triggered_only",
            animation_categories=["emphasis", "entrance", "exit"],
            trigger="on_click",
            duration_ms=300,
            visual_state_change="Highlight active speaker character and fade in SOP-grounded speech bubble.",
            accelerated_demo_note=accel_note,
            trigger_shape_name=trigger_shape_name,
            close_trigger_shape=close_shape,
            initial_visibility="visible_neutral",
            powerpoint_animation_sequence=[
                f"1. Trigger On Click of '{trigger_shape_name}': Emphasize character frame (250 ms)",
                f"2. Entrance (Fade In) SOP-grounded speech bubble '{pop_ref}' (300 ms, With Previous)",
                "3. Highlight linked responsibility callout (250 ms, With Previous)",
            ],
            exit_animation_sequence=exit_seq,
        )
    if strategy == "I04":
        return AnimationSpec(
            effect="sequential_reveal",
            execution_mode="learner_triggered_only",
            animation_categories=["entrance", "motion_path", "emphasis", "exit"],
            trigger="on_click",
            duration_ms=400,
            motion_path="linear_left_to_right_process_rail",
            visual_state_change="Animate directional connector arrow and advance active step badge sequentially.",
            accelerated_demo_note=accel_note,
            trigger_shape_name=trigger_shape_name,
            close_trigger_shape=close_shape,
            initial_visibility="dimmed_locked",
            powerpoint_animation_sequence=[
                f"1. Trigger On Click of '{trigger_shape_name}': Wipe directional flow arrow L->R (350 ms)",
                "2. Appear/Highlight active step badge & motion indicator (400 ms, With Previous)",
                f"3. Entrance (Fade In) step explanation '{pop_ref}' & SOP limits (300 ms, After Previous)",
                pair_step,
            ],
            exit_animation_sequence=exit_seq,
        )
    if strategy == "I05":
        return AnimationSpec(
            effect="object_state_swap",
            execution_mode="learner_triggered_only",
            animation_categories=["entrance", "exit", "motion_path", "morph"],
            trigger="on_click",
            duration_ms=450,
            motion_path="controlled_state_transition_arc",
            visual_state_change="Transition simulated object state (e.g., normal -> isolated/sealed/verified) and update status badge.",
            accelerated_demo_note=accel_note,
            trigger_shape_name=trigger_shape_name,
            close_trigger_shape=close_shape,
            initial_visibility="dimmed_locked",
            powerpoint_animation_sequence=[
                f"1. Trigger On Click of '{trigger_shape_name}': Exit neutral object icon / Appear active state object (350 ms)",
                "2. Motion path / Morph state transition indicator (450 ms, With Previous)",
                f"3. Status indicator color shift + Entrance (Fade In) '{pop_ref}' (300 ms, After Previous)",
                pair_step,
            ],
            exit_animation_sequence=exit_seq,
        )
    if strategy == "I06":
        return AnimationSpec(
            effect="animated_arrow",
            execution_mode="learner_triggered_only",
            animation_categories=["emphasis", "motion_path", "entrance", "exit"],
            trigger="on_click",
            duration_ms=350,
            visual_state_change="Highlight selected condition card, illuminate branch connector arrow, and reveal SOP escalation card.",
            accelerated_demo_note=accel_note,
            trigger_shape_name=trigger_shape_name,
            close_trigger_shape=close_shape,
            initial_visibility="visible_neutral",
            powerpoint_animation_sequence=[
                f"1. Trigger On Click of '{trigger_shape_name}': Highlight selected condition card border (250 ms)",
                "2. Wipe/Stretch branch connector arrow to consequence zone (350 ms, With Previous)",
                f"3. Entrance (Appear) containment & escalation SLA popup '{pop_ref}' (300 ms, After Previous)",
            ],
            exit_animation_sequence=exit_seq,
        )
    if strategy == "I07":
        return AnimationSpec(
            effect="status_indicator_change",
            execution_mode="learner_triggered_only",
            animation_categories=["emphasis", "entrance", "exit"],
            trigger="on_click",
            duration_ms=250,
            visual_state_change="Highlight card, animate checkbox from unchecked (☐) to checked (☑), reveal explanation, and highlight paired scene object.",
            accelerated_demo_note=accel_note,
            trigger_shape_name=trigger_shape_name,
            close_trigger_shape=close_shape,
            initial_visibility="visible_neutral",
            powerpoint_animation_sequence=[
                f"1. Trigger On Click of '{trigger_shape_name}': Emphasize checklist card background/border (200 ms)",
                "2. Wipe/Appear green checkmark over unchecked box ☐ → ☑ (250 ms, With Previous)",
                f"3. Entrance (Fade In) SOP verification callout '{pop_ref}' (300 ms, After Previous)",
                pair_step,
            ],
            exit_animation_sequence=exit_seq,
        )
    if strategy == "I08":
        return AnimationSpec(
            effect="gauge_indicator_shift",
            execution_mode="learner_triggered_only",
            animation_categories=["emphasis", "zoom", "entrance", "exit"],
            trigger="on_click",
            duration_ms=350,
            visual_state_change="Highlight parameter gauge band, animate pointer to operating limit, and display tolerance readout.",
            accelerated_demo_note=accel_note,
            trigger_shape_name=trigger_shape_name,
            close_trigger_shape=close_shape,
            initial_visibility="visible_neutral",
            powerpoint_animation_sequence=[
                f"1. Trigger On Click of '{trigger_shape_name}': Spin/Shift gauge pointer to nominal band (350 ms)",
                "2. Pulse green in-spec zone & red excursion marker (250 ms, With Previous)",
                f"3. Entrance (Fade In) verbatim limits & excursion popup '{pop_ref}' (300 ms, After Previous)",
            ],
            exit_animation_sequence=exit_seq,
        )
    if strategy == "I09":
        return AnimationSpec(
            effect="highlight_and_fade_in",
            execution_mode="learner_triggered_only",
            animation_categories=["emphasis", "entrance", "exit"],
            trigger="on_click",
            duration_ms=300,
            visual_state_change="Contrast permitted vs prohibited condition card while keeping warning banner permanently visible.",
            accelerated_demo_note=accel_note,
            trigger_shape_name=trigger_shape_name,
            close_trigger_shape=close_shape,
            initial_visibility="visible_neutral",
            powerpoint_animation_sequence=[
                f"1. Trigger On Click of '{trigger_shape_name}': Emphasize selected comparison panel (250 ms)",
                f"2. Entrance (Fade In) contrast callout '{pop_ref}' and prohibited warning highlight (300 ms, With Previous)",
            ],
            exit_animation_sequence=exit_seq,
        )
    if strategy == "I10":
        return AnimationSpec(
            effect="highlight_and_fade_in",
            execution_mode="learner_triggered_only",
            animation_categories=["emphasis", "entrance", "exit"],
            trigger="on_click",
            duration_ms=300,
            visual_state_change="Outline target document zone on conceptual form and fade in recording/retention rule callout.",
            accelerated_demo_note=accel_note,
            trigger_shape_name=trigger_shape_name,
            close_trigger_shape=close_shape,
            initial_visibility="visible_neutral",
            powerpoint_animation_sequence=[
                f"1. Trigger On Click of '{trigger_shape_name}': Highlight controlled form field zone (250 ms)",
                f"2. Entrance (Fade In) ALCOA+/retention/sign-off guidance popup '{pop_ref}' (300 ms, After Previous)",
            ],
            exit_animation_sequence=exit_seq,
        )
    return AnimationSpec(
        effect="fade_in",
        execution_mode="learner_triggered_only",
        animation_categories=["emphasis", "entrance", "exit"],
        trigger="on_click",
        duration_ms=300,
        visual_state_change="Highlight selected object card and reveal specification panel with Close button.",
        accelerated_demo_note=accel_note,
        trigger_shape_name=trigger_shape_name,
        close_trigger_shape=close_shape,
        initial_visibility="visible_neutral",
        powerpoint_animation_sequence=[
            f"1. Trigger On Click of '{trigger_shape_name}': Highlight gallery card (250 ms)",
            f"2. Entrance (Fade In) specification popup '{pop_ref}' with Close button (300 ms, After Previous)",
        ],
        exit_animation_sequence=exit_seq,
    )


def _display_type_for_strategy(strategy: StrategyId) -> str:
    return {
        "I01": "explanation_panel",
        "I02": "explanation_panel",
        "I03": "speech_bubble",
        "I04": "animated_step_callout",
        "I05": "state_simulation_overlay",
        "I06": "branch_response_card",
        "I07": "verification_feedback",
        "I08": "gauge_readout_panel",
        "I09": "comparison_callout",
        "I10": "document_field_callout",
    }[strategy]


def _build_asset_prompt(
    package: IntermediateJSONPackage,
    slide: ModuleSlide,
    bucket: ContentBucket,
    environment: str,
    labels: list[str],
    config: InteractionConfig,
) -> str:
    """Create a detailed, non-generic conceptual illustration prompt grounded in slide objects."""
    visual_strategy = config.content_bucket_mappings[bucket].visual_strategy
    items_phrase = ", ".join(labels[:5]) if labels else _clean_slide_title(slide)
    env_label = environment.replace("_", " ")
    if env_label.startswith("conceptual "):
        env_label = env_label[len("conceptual ") :]
    return (
        f"Create a conceptual {env_label} illustration ({visual_strategy.lower()}) for "
        f"'{_clean_slide_title(slide)}' containing clearly separated, independently selectable components: "
        f"{items_phrase}. Use a clean pharmaceutical industrial background with distinct component outlines, "
        f"high-contrast status indicator zones, numbered callout anchors, and reserved open margin space "
        f"for interactive explanation panels and an always-visible safety/limit banner. Do not invent "
        f"unverified facility floorplans, brand logos, or unstated equipment ratings."
    )


def _derive_slide_environment(
    package: IntermediateJSONPackage,
    slide: ModuleSlide,
    bucket: ContentBucket,
) -> str:
    """Select an appropriate conceptual environment from slide content and SOP domain, not blindly subcategory."""
    if bucket == "references_and_definitions" or slide.slide_kind in {"definitions", "references"}:
        return "conceptual_glossary_card_board"
    if bucket == "responsibilities" or slide.slide_kind == "roles":
        return "conceptual_team_role_board"
    if bucket == "records_and_logs" or slide.slide_kind == "documentation_records":
        return "conceptual_gmp_documentation_desk"
    if bucket == "parameters_and_limits":
        return "conceptual_parameter_monitoring_panel"
    if bucket == "deviations_and_exceptions":
        return "conceptual_decision_and_escalation_board"
    domain_text = " ".join([
        package.document_metadata.title,
        package.classification.category_name or "",
        slide.slide_title,
        *(r.statement for r in slide.requirements[:3]),
    ]).casefold()
    if re.search(r"\b(?:cleanroom|gowning|grade\s+[abcd]|settle\s+plate|contact\s+plate|airlock)\b", domain_text):
        return "conceptual_cleanroom_gowning_and_monitoring_zone"
    if re.search(r"\b(?:balance|ph\s+meter|electrode|buffer|analytical|hplc|pipette|laboratory|reagent|reference\s+standard|sample)\b", domain_text):
        return "conceptual_analytical_laboratory_bench"
    if re.search(r"\b(?:warehouse|pallet|receiving|staging|cold-?chain|transfer\s+zone|storage)\b", domain_text):
        return "conceptual_warehouse_airlock_and_transfer_zone"
    if re.search(r"\b(?:cleaning|line\s+clearance|changeover|rinse|swab|detergent|wash)\b", domain_text):
        return "conceptual_equipment_cleaning_zone"
    return _SUBCATEGORY_ENVIRONMENT_MAP[package.classification.subcategory_code]


def _derive_learning_objective(
    slide: ModuleSlide,
    bucket: ContentBucket,
    title: str,
) -> str:
    """Generate a purposeful, slide-type-specific learning objective grounded in actual slide items."""
    terms = ", ".join(
        dict.fromkeys(r.group_label for r in slide.requirements if r.group_label and r.group_label.casefold() not in _GENERIC_GROUP_LABELS)
    )
    short_terms = ", ".join(t for t in (r.group_label for r in slide.requirements[:3]) if t and t.casefold() not in _GENERIC_GROUP_LABELS)
    if bucket == "references_and_definitions" or slide.slide_kind == "definitions":
        return f"Define and distinguish key SOP terms: {short_terms or title}."
    if bucket == "responsibilities" or slide.slide_kind == "roles":
        return f"Identify assigned responsibilities and handoffs for: {short_terms or title}."
    if slide.slide_kind == "safety" or bucket == "safety_and_precautions":
        return f"Recognize hazards, mandatory precautions, and prohibitions for {title}."
    if slide.slide_kind == "pre_checks":
        return f"Verify required pre-work readiness checks before executing {title}."
    if bucket == "procedure_steps":
        return f"Follow the approved step-by-step sequence for {title}."
    if bucket in {"parameters_and_limits", "acceptance_criteria", "frequency_and_schedule"}:
        return f"Interpret quantitative specifications, frequencies, and acceptance criteria for {title}."
    if bucket == "deviations_and_exceptions":
        return f"Select the required containment, hold, and escalation response for {title}."
    if bucket == "records_and_logs":
        return f"Complete, verify, and retain required controlled records for {title}."
    if bucket == "materials_and_consumables":
        return f"Identify approved equipment, materials, and status controls for {title}."
    return f"Review key SOP requirements for {title}" + (f" ({short_terms})." if short_terms and not terms else ".")


def _build_deterministic_slide_spec(
    package: IntermediateJSONPackage,
    slide: ModuleSlide,
    training_content: TrainingContentPackage | None,
    config: InteractionConfig,
    vendor_profile: VendorCapabilityProfile,
) -> InteractiveSlideSpec:
    """Deterministically build a rich InteractiveSlideSpec for one ModuleSlide."""
    bucket = _infer_content_bucket(slide)
    crit, crit_basis, comp, comp_basis = _infer_criticality_and_complexity(slide, training_content)
    rigor: TrainingRigor = package.classification.training_rigor or "TR3"
    is_interactive, strategies, rationale, static_reason = _select_interaction_strategies(
        slide, bucket, crit, comp, rigor, config
    )
    title = _clean_slide_title(slide)
    slide_id = f"S{slide.slide_number}"
    visual_strategy = config.content_bucket_mappings[bucket].visual_strategy

    # Preserve always-visible mandatory content (never hidden solely behind clicks).
    tp_by_req: dict[str, list[str]] = {}
    if slide.teaching_points:
        for tp in slide.teaching_points:
            for rid in tp.source_requirement_ids:
                tp_by_req[rid] = list(tp.training_text)

    mandatory_items: list[MandatoryContentItem] = []
    warnings: list[str] = []
    all_limits: list[str] = []
    all_citations: list[str] = []
    for req in slide.requirements:
        cit = f"{req.source.section} | {_format_page(req)}"
        all_citations.append(cit)
        all_limits.extend(req.verbatim_limits)
        if (
            slide.slide_kind not in {"definitions", "references", "purpose_scope"}
            and (_WARNING_CUE_RE.search(req.statement) or slide.module_key == "safety")
        ):
            warnings.append(f"{req.group_label}: {req.statement}")
        rendered_stmt = " ".join(tp_by_req[req.req_id]) if req.req_id in tp_by_req else req.statement
        mandatory_items.append(
            MandatoryContentItem(
                group_label=req.group_label,
                statement=rendered_stmt,
                verbatim_limits=list(req.verbatim_limits),
                exceptions=list(req.exceptions),
                source_citation=cit,
            )
        )

    all_limits = list(dict.fromkeys(all_limits))
    all_citations = list(dict.fromkeys(all_citations))
    warnings = list(dict.fromkeys(warnings))

    learning_objective = _derive_learning_objective(slide, bucket, title)
    environment = _derive_slide_environment(package, slide, bucket)
    primary_strategy: StrategyId = strategies[0] if strategies else "I01"

    # Build vendor capability notes & fallback posture honestly.
    cap_notes: dict[str, Any] = {}
    unsupported_caps: list[str] = []
    unverified_caps: list[str] = []
    for sid in strategies:
        for cap in config.get_strategy(sid).vendor_capability_requirements:
            support = vendor_profile.capabilities.get(cap, "unverified")
            cap_notes[cap] = support
            if support == "unsupported":
                unsupported_caps.append(cap)
            elif support == "unverified":
                unverified_caps.append(cap)

    if not is_interactive:
        return InteractiveSlideSpec(
            slide_id=slide_id,
            slide_number=slide.slide_number,
            title=title,
            module_id=slide.module_id,
            module_key=slide.module_key,
            learning_objective=learning_objective,
            content_bucket=bucket,
            visual_strategy=visual_strategy,
            interaction_strategies=[],
            selection_rationale=rationale,
            criticality_level=crit,
            criticality_basis=crit_basis,
            complexity_level=comp,
            complexity_basis=comp_basis,
            training_rigor=rigor,
            is_interactive=False,
            static_only_reason=static_reason,
            mandatory_visible_content=mandatory_items,
            mandatory_safety_warnings=warnings,
            protected_numerical_limits=all_limits,
            source_citations=all_citations,
            visual_scene=None,
            interactions=[],
            state_transitions=[],
            guided_conversation=None,
            navigation=SlideNavigation(home=True, previous=True, next=True, replay=False, auto_advance=False),
            navigation_bindings={
                "Previous": "Action button 'BTN_Prev' -> Action Settings -> Hyperlink to Previous Slide",
                "Next": "Action button 'BTN_Next' -> Action Settings -> Hyperlink to Next Slide",
                "Home": "Action button 'BTN_Home' -> Action Settings -> Hyperlink to Slide 1 (Document Control)",
            },
            fallback=FallbackSpec(
                implementation="static_visual_explanation",
                return_to_parent=False,
                linked_detail_slides=[],
                limitation_note="Static layout chosen intentionally; no interactive overlay required.",
            ),
            vendor_capability_notes=cap_notes,
        )

    # Create distinct InteractiveObjects and ObjectInteractions grounded in slide requirements.
    objects: list[InteractiveObject] = []
    interactions: list[ObjectInteraction] = []
    linked_fallbacks: list[LinkedDetailSlideSpec] = []
    nav_bindings: dict[str, str] = {
        "Previous": "Action button 'BTN_Prev' -> Action Settings -> Hyperlink to Previous Slide",
        "Next": "Action button 'BTN_Next' -> Action Settings -> Hyperlink to Next Slide",
        "Home": "Action button 'BTN_Home' -> Action Settings -> Hyperlink to Slide 1 (Document Control)",
        "Replay_Reset": (
            f"Action button 'BTN_Replay_Reset' (Slide {slide.slide_number}) -> "
            "Trigger Reset: clears highlights, resets any checked boxes back to unchecked (☐), "
            "returns sequential simulations to Step 1, and hides active overlays (or hyperlinks to initial visual state)."
        ),
    }

    group_counts: dict[str, int] = {}
    for req in slide.requirements:
        gk = (req.group_label or "").strip().casefold()
        group_counts[gk] = group_counts.get(gk, 0) + 1

    raw_labels = [
        _extract_object_label(
            req,
            bucket,
            title,
            shared_group_count=group_counts.get((req.group_label or "").strip().casefold(), 1),
        )
        for req in slide.requirements
    ]
    label_counts: dict[str, int] = {}
    labels: list[str] = []
    for raw_lbl in raw_labels:
        seen_n = label_counts.get(raw_lbl, 0) + 1
        label_counts[raw_lbl] = seen_n
        labels.append(f"{raw_lbl} ({seen_n})" if raw_labels.count(raw_lbl) > 1 else raw_lbl)
    characters: list[SceneCharacter] = []

    # Discover concrete physical/conceptual hotspots inside the scene illustration and link to requirements.
    discovered_hotspots = _extract_illustration_hotspots(slide, strategies)
    hotspot_objs_by_req_idx: dict[int, list[InteractiveObject]] = {}
    hotspot_tuples: list[tuple[InteractiveObject, RequirementItem, str]] = []
    seen_obj_ids: set[str] = set()
    req_labels_lower = {lbl.casefold() for lbl in labels}

    filtered_hotspots = [
        (h_label, h_type, h_req, h_phrase)
        for h_label, h_type, h_req, h_phrase in discovered_hotspots
        if h_label.casefold() not in req_labels_lower
    ]
    total_hs_count = max(1, len(filtered_hotspots))
    for h_idx, (h_label, h_type, h_req, h_phrase) in enumerate(filtered_hotspots, start=1):
        # Match all requirements referencing this component phrase for reciprocal pairing.
        matched_req_indices = [
            r_i
            for r_i, cand_req in enumerate(slide.requirements, start=1)
            if h_phrase.casefold() in f"{cand_req.statement} {' '.join(cand_req.exceptions)}".casefold()
        ]
        base_hid = f"{slide_id.lower()}_hs_{h_idx:02d}_{_slug(h_label, 18)}"
        hid = base_hid
        suffix = 2
        while hid in seen_obj_ids:
            hid = f"{base_hid}_{suffix}"
            suffix += 1
        seen_obj_ids.add(hid)
        h_pos = _HOTSPOT_POSITIONS[(h_idx - 1) % len(_HOTSPOT_POSITIONS)]
        hs_obj = InteractiveObject(
            object_id=hid,
            object_type=h_type,  # type: ignore[arg-type]
            label=h_label,
            position=h_pos,
            relationships=[f"Illustrated component referenced in {h_req.group_label}"],
            clickable=True,
            initial_state="normal",
            subsequent_states=["highlighted_in_scene", "explanation_visible"],
            visual_indicators=[*(h_req.verbatim_limits[:2]), "Transparent Clickable Hotspot"],
            is_illustration_hotspot=True,
            illustration_region=f"Main instructional scene — {h_pos} ({h_label})",
            hotspot_bounds=_assign_hotspot_bounds(h_idx, total_hs_count, zone_kind="illustration"),
            source_requirement_ids=[h_req.req_id],
            initial_visual_cue=f"Selectable illustrated element '{h_label}' with subtle callout boundary and transparent hit shape.",
            subsequent_visual_cue=f"High-contrast glow/zoom on '{h_label}' inside illustration + anchored SOP popup overlay.",
        )
        hotspot_tuples.append((hs_obj, h_req, h_phrase))
        for r_i in matched_req_indices:
            hotspot_objs_by_req_idx.setdefault(r_i, []).append(hs_obj)

    checklist_item_ids: list[str] = []
    scenario_branches: list[ScenarioBranchSpec] = []
    primary_objects: list[InteractiveObject] = []
    total_primary_count = max(1, len(slide.requirements))

    has_table_rows = any(parse_table_fields(r.statement) for r in slide.requirements)
    for idx, (req, label) in enumerate(zip(slide.requirements, labels), start=1):
        # Do not create redundant 'Inspect gauge' or empty interactive cards for bare table lead-in text.
        if (
            has_table_rows
            and not parse_table_fields(req.statement)
            and not req.verbatim_limits
            and re.search(r"\b(?:defined\s+below|listed\s+below|tabulated\s+below|as\s+follows)\b", req.statement, re.I)
        ):
            continue
        base_oid = f"{slide_id.lower()}_{idx:02d}_{_slug(label)}"
        oid = base_oid
        suffix = 2
        while oid in seen_obj_ids:
            oid = f"{base_oid}_{suffix}"
            suffix += 1
        seen_obj_ids.add(oid)

        # Pick best strategy for this individual requirement among selected strategies.
        item_strategy = primary_strategy
        if "I08" in strategies and req.verbatim_limits and "I07" not in strategies:
            item_strategy = "I08"
        elif "I06" in strategies and req.exceptions and "I07" not in strategies:
            item_strategy = "I06"
        elif "I09" in strategies and _PROHIBITION_CUE_RE.search(req.statement):
            item_strategy = "I09"
        elif "I05" in strategies and _SIMULATION_CUE_RE.search(req.statement) and "I07" not in strategies:
            item_strategy = "I05"

        obj_type = _object_type_for_bucket(bucket, item_strategy)
        pos = _POSITIONS[(idx - 1) % len(_POSITIONS)]
        paired_hs = hotspot_objs_by_req_idx.get(idx, [])
        paired_ids = [h.object_id for h in paired_hs]
        paired_lbls = [h.label for h in paired_hs]

        if item_strategy == "I07":
            init_state = "unchecked"
            subsequent = ["highlighted_checked", "explanation_visible"]
            init_cue = "Unchecked box (☐), neutral slate card border; NO static pre-ticked green checkmarks."
            subseq_cue = (
                "Card accent highlight, ☐ → ☑ green check animation, SOP instructor panel"
                + (f", and illustrated {', '.join(paired_lbls)} glow" if paired_lbls else "")
                + "."
            )
            checklist_item_ids.append(oid)
        elif item_strategy in {"I04", "I05"}:
            init_state = f"pending_step_{idx}"
            subsequent = ["demonstration_running", "completed", "explanation_visible"]
            init_cue = f"Step {idx} numbered stage badge ({'active ready' if idx == 1 else 'locked until prior step'})."
            subseq_cue = f"Stage {idx} illuminated, directional connector arrow animated, and state indicator updated."
        else:
            init_state = "normal"
            subsequent = ["highlighted", "explanation_visible"]
            init_cue = f"Selectable neutral visual object/card '{label}'."
            subseq_cue = f"Highlighted '{label}' with anchored explanation popup open."

        is_primary_hotspot = obj_type in {"equipment_component", "hazard_zone", "gauge_indicator", "facility_zone"}
        obj_spec = InteractiveObject(
            object_id=oid,
            object_type=obj_type,  # type: ignore[arg-type]
            label=label,
            position=pos,
            relationships=[
                f"Grouped under {req.group_label}",
                *([f"Pairs with scene hotspot: {', '.join(paired_lbls)}"] if paired_lbls else []),
                *([f"Linked to {req.visual_asset_ids[0]}"] if req.visual_asset_ids else []),
            ],
            clickable=True,
            initial_state=init_state,
            subsequent_states=subsequent,
            visual_indicators=[
                *(req.verbatim_limits[:2]),
                *(["Unchecked (☐) initial state"] if item_strategy == "I07" else []),
                "Training Simulation Badge",
            ],
            is_illustration_hotspot=is_primary_hotspot,
            illustration_region=f"{pos} ({label})" if is_primary_hotspot else "",
            hotspot_bounds=_assign_hotspot_bounds(idx, total_primary_count, zone_kind="card"),
            paired_object_ids=paired_ids,
            source_requirement_ids=[req.req_id],
            initial_visual_cue=init_cue,
            subsequent_visual_cue=subseq_cue,
        )
        objects.append(obj_spec)
        primary_objects.append(obj_spec)
        for hs_obj in paired_hs:
            if oid not in hs_obj.paired_object_ids:
                hs_obj.paired_object_ids.append(oid)

        if obj_type == "character" or ("I03" in strategies and _ROLE_NAME_RE.search(f"{label} {req.statement}")):
            role_match = _ROLE_NAME_RE.search(f"{label} {req.statement}")
            char_role = role_match.group(0) if role_match else label
            if not any(c.role == char_role for c in characters):
                characters.append(
                    SceneCharacter(
                        character_id=f"char_{len(characters) + 1:02d}_{_slug(char_role, 16)}",
                        role=char_role,
                        appearance_and_context=f"Illustrated {char_role} in GMP workplace attire beside topic panel.",
                    )
                )

        rendered_stmt = " ".join(tp_by_req[req.req_id]) if req.req_id in tp_by_req else req.statement
        req_warnings = [w for w in (req.exceptions or []) if w.strip()]
        if (
            slide.slide_kind not in {"definitions", "references", "purpose_scope"}
            and _WARNING_CUE_RE.search(req.statement)
        ):
            req_warnings.insert(0, "Critical GxP control: follow exact stated boundary.")

        src_ref = SourceLocationRef(
            section=req.source.section,
            page=req.source.page,
            page_end=req.source.page_end,
        )
        trigger_shape = f"BTN_{slide_id}_{idx:02d}_{_slug(label, 14)}"
        close_shape = f"CLS_{slide_id}_{idx:02d}_{_slug(label, 12)}"
        popup_id = f"POP_{slide_id}_{idx:02d}"
        resp_visual_state = "highlighted_checked" if item_strategy == "I07" else "highlighted"
        anim = _animation_for_strategy(
            item_strategy,
            req,
            trigger_shape_name=trigger_shape,
            close_trigger_shape=close_shape,
            popup_id=popup_id,
            paired_labels=paired_lbls or None,
        )
        int_id = f"INT-{slide_id}-{len(interactions) + 1:03d}"
        explanation_msg, feedback_msg = _strategy_coaching_and_feedback(
            item_strategy,
            label,
            rendered_stmt,
            req,
            idx,
            paired_labels=paired_lbls or None,
        )

        interactions.append(
            ObjectInteraction(
                interaction_id=int_id,
                strategy_id=item_strategy,
                click_interaction_modes=_click_modes_for_strategy(
                    item_strategy,
                    is_illustration_hotspot=is_primary_hotspot,
                ),
                target_object=oid,
                learner_action=_strategy_learner_action(item_strategy, label, pos, idx),
                trigger="on_click",
                animation=anim,
                response=InteractionResponse(
                    visual_state=resp_visual_state,
                    display_type=_display_type_for_strategy(item_strategy),  # type: ignore[arg-type]
                    instruction=rendered_stmt,
                    instructor_explanation=explanation_msg,
                    applicable_limits=list(req.verbatim_limits),
                    warnings=list(dict.fromkeys(req_warnings)),
                    feedback_message=feedback_msg,
                    next_available_actions=[
                        f"Click '{close_shape}' (Close [X]) on popup '{popup_id}' to return to overview",
                        "Select next object/item or click Replay / Reset",
                    ],
                ),
                popup_spec=_build_popup_spec(
                    popup_id,
                    label,
                    close_shape,
                    is_hotspot=is_primary_hotspot,
                    strategy=item_strategy,
                ),
                state_lifecycle=_build_interaction_lifecycle(item_strategy, init_state, resp_visual_state),
                close_action="return_to_initial_scene",
                return_action=f"Return to {title} scene",
                replay_action="Reset all highlights/checkmarks and replay initial scene",
                repeatable=True,
                paired_visual_object_ids=paired_ids,
                source_reference=src_ref,
                source_requirement_ids=[req.req_id],
            )
        )
        fb_ref = f"{slide_id}-D{idx:02d}"
        fb_cit = f"{req.source.section} | {_format_page(req)}"
        fb_summary = f"{label}: {'; '.join(req.verbatim_limits)} ({fb_cit})" if req.verbatim_limits else f"{label} ({fb_cit})"
        linked_fallbacks.append(
            LinkedDetailSlideSpec(
                fallback_slide_ref=fb_ref,
                title=f"{title} — {label}",
                trigger_label=f"Open detail state: {label}",
                visible_summary=_safe_declarative(fb_summary),
                highlighted_target=label,
                state_description=subseq_cue,
                instructor_callout=explanation_msg,
                limits_and_warnings=[*req.verbatim_limits, *req.exceptions],
                source_citation=fb_cit,
                return_link_label=f"Return to Slide {slide.slide_number} ({title})",
            )
        )

        # Build explicit ScenarioBranchSpec rows when I06 is active on this slide/item.
        if "I06" in strategies and (bucket == "deviations_and_exceptions" or req.exceptions):
            imm_action, esc_target = _extract_escalation_and_action(req)
            scenario_branches.append(
                ScenarioBranchSpec(
                    branch_id=f"BR-{slide_id}-{idx:02d}",
                    target_object_id=oid,
                    condition_label=label,
                    condition_trigger=_safe_declarative(
                        _clean_excerpt(req.exceptions[0] if req.exceptions else req.statement, 180)
                    ),
                    immediate_action=imm_action,
                    escalation_target_and_sla=esc_target,
                    visual_state_change=(
                        f"Highlight '{label}' condition card, illuminate red/amber branch connector path, "
                        "and open SOP hold/quarantine/escalation card."
                    ),
                    linked_fallback_slide_ref=fb_ref,
                    return_and_compare_action=f"Return to Slide {slide.slide_number} condition selector to explore remaining scenarios",
                    source_reference=src_ref,
                )
            )

    # Append distinct illustrated hotspot objects and their ObjectInteractions inside the visual scene.
    hotspot_labels: list[str] = []
    next_int_idx = len(interactions) + 1
    for hs_obj, h_req, _phrase in hotspot_tuples:
        objects.append(hs_obj)
        hotspot_labels.append(hs_obj.label)
        hs_shape = f"HS_{slide_id}_{next_int_idx:02d}_{_slug(hs_obj.label, 14)}"
        hs_close = f"CLS_{slide_id}_{next_int_idx:02d}_{_slug(hs_obj.label, 12)}"
        hs_pop = f"POP_{slide_id}_{next_int_idx:02d}"
        hs_cit = f"{h_req.source.section} | {_format_page(h_req)}"
        hs_stmt = " ".join(tp_by_req[h_req.req_id]) if h_req.req_id in tp_by_req else h_req.statement
        hs_paired_labels = [
            o.label for o in primary_objects if o.object_id in hs_obj.paired_object_ids
        ] or None
        hs_expl, hs_fb = _strategy_coaching_and_feedback(
            "I02",
            hs_obj.label,
            hs_stmt,
            h_req,
            next_int_idx,
            paired_labels=hs_paired_labels,
        )
        interactions.append(
            ObjectInteraction(
                interaction_id=f"INT-{slide_id}-{next_int_idx:03d}",
                strategy_id="I02",
                click_interaction_modes=_click_modes_for_strategy("I02", is_illustration_hotspot=True),
                target_object=hs_obj.object_id,
                learner_action=_strategy_learner_action(
                    "I02",
                    hs_obj.label,
                    hs_obj.position,
                    next_int_idx,
                    is_illustration_hotspot=True,
                    slide_title=title,
                ),
                trigger="on_click",
                animation=_animation_for_strategy(
                    "I02",
                    h_req,
                    trigger_shape_name=hs_shape,
                    close_trigger_shape=hs_close,
                    popup_id=hs_pop,
                    paired_labels=hs_paired_labels,
                ),
                response=InteractionResponse(
                    visual_state="highlighted_in_scene",
                    display_type="explanation_panel",
                    instruction=hs_stmt,
                    instructor_explanation=hs_expl,
                    applicable_limits=list(h_req.verbatim_limits),
                    warnings=list(h_req.exceptions),
                    feedback_message=hs_fb,
                    next_available_actions=[
                        f"Click '{hs_close}' (Close [X]) on '{hs_pop}' to dim callout and explore next component",
                        "Select Replay / Reset to restore clean scene overview",
                    ],
                ),
                popup_spec=_build_popup_spec(
                    hs_pop,
                    hs_obj.label,
                    hs_close,
                    is_hotspot=True,
                    strategy="I02",
                ),
                state_lifecycle=_build_interaction_lifecycle("I02", "normal", "highlighted_in_scene"),
                close_action="return_to_initial_scene",
                return_action=f"Return to {title} scene",
                replay_action="Reset illustration hotspot highlights",
                repeatable=True,
                paired_visual_object_ids=list(hs_obj.paired_object_ids),
                source_reference=SourceLocationRef(
                    section=h_req.source.section,
                    page=h_req.source.page,
                    page_end=h_req.source.page_end,
                ),
                source_requirement_ids=[h_req.req_id],
            )
        )
        next_int_idx += 1

    if not characters and "I03" in strategies:
        characters.append(
            SceneCharacter(
                character_id=f"char_{slide_id.lower()}_trainer",
                role="GMP SOP Trainer",
                appearance_and_context="Illustrated SME trainer guiding the learner from the right margin.",
            )
        )

    # Interactive Checklist (I07) state & progress specification.
    checklist_spec: ChecklistStateSpec | None = None
    if "I07" in strategies and checklist_item_ids:
        total_chk = len(checklist_item_ids)
        checklist_spec = ChecklistStateSpec(
            initially_unchecked=True,
            replace_static_checkmarks_rule=(
                "NEVER draw static pre-ticked green checkmarks. Render every checklist item initially unchecked (☐) "
                "with a muted border until the learner clicks it in Slide Show mode."
            ),
            item_object_ids=checklist_item_ids,
            progress_indicator_enabled=True,
            initial_progress_label=f"0 of {total_chk} verification checks reviewed (Training Simulation Only)",
            subsequent_progress_states=[
                f"{k} of {total_chk} verification checks reviewed (Training Simulation Only)"
                for k in range(1, total_chk + 1)
            ],
            progress_implementation_note=(
                "Native arbitrary-order dynamic counters are UNVERIFIED in PowerPoint without VBA macros; "
                "implement the Training Progress Indicator via sequential checklist milestone bars or linked visual-state slides "
                "(`0 of N` -> `1 of N` -> ... -> `N of N`) with working Return/Reset links."
            ),
            reset_behaviour=(
                f"Replay/Reset clears all checkmarks (☑ → ☐), removes illustration highlights, closes explanation overlays, "
                f"and restores progress badge to '0 of {total_chk} verification checks reviewed'."
            ),
        )

    # Sequential Animation / Interactive Simulation explicit state chain (I04 / I05).
    state_transitions: list[ProcedureState] = []
    if any(s in strategies for s in ("I04", "I05")) and primary_objects:
        all_oids = [obj.object_id for obj in primary_objects]
        total_steps = len(slide.requirements)
        for step_idx, (req, obj) in enumerate(zip(slide.requirements, primary_objects), start=1):
            status_map = {
                oid: (
                    "completed"
                    if i < step_idx - 1
                    else ("active_in_progress" if i == step_idx - 1 else "locked_pending")
                )
                for i, oid in enumerate(all_oids)
            }
            next_state_id = f"{slide_id}-ST{step_idx + 1:02d}" if step_idx < total_steps else f"{slide_id}-DONE"
            rendered_stmt = " ".join(tp_by_req[req.req_id]) if req.req_id in tp_by_req else req.statement
            sop_timing = (
                f"SOP timing/limits: {'; '.join(req.verbatim_limits)}"
                if req.verbatim_limits
                else "No separate timed wait specified; follow exact SOP sequence"
            )
            state_transitions.append(
                ProcedureState(
                    state_id=f"{slide_id}-ST{step_idx:02d}",
                    step_order=step_idx,
                    visible_objects=all_oids,
                    object_positions_and_status=status_map,
                    allowed_learner_actions=[
                        f"Click '{obj.label}' to execute Step {step_idx} in sequence"
                    ],
                    transition_condition=(
                        "Initial scene ready; Step 1 unlocked"
                        if step_idx == 1
                        else f"Step {step_idx - 1} completed and verified; forward-only order locked"
                    ),
                    animation_behaviour=(
                        f"Highlight '{obj.label}', animate connector arrow to stage {step_idx} (400 ms), "
                        "and update stage badge to active."
                    ),
                    instructor_response=_safe_declarative(
                        f"Step {step_idx} ({obj.label}): {rendered_stmt}"
                    ),
                    next_state=next_state_id,
                    reset_behaviour=f"Replay Sequence resets all stages to {slide_id}-ST01",
                    mandatory_order_locked=True,
                    accelerated_demo_vs_sop_timing=(
                        f"Slide animation transitions in 400 ms for instruction only. {sop_timing}."
                    ),
                    source_reference=SourceLocationRef(
                        section=req.source.section,
                        page=req.source.page,
                        page_end=req.source.page_end,
                    ),
                )
            )

    # Guided Instructor Conversation (I03) — strictly non-evaluative, declarative inquiry topics.
    guided_conv: GuidedConversation | None = None
    if "I03" in strategies and slide.requirements:
        lead_char = characters[0].role
        branches: list[ConversationBranch] = []
        for b_idx, (req, obj) in enumerate(zip(slide.requirements, primary_objects), start=1):
            rendered_stmt = " ".join(tp_by_req[req.req_id]) if req.req_id in tp_by_req else req.statement
            branches.append(
                ConversationBranch(
                    branch_id=f"CONV-{slide_id}-{b_idx:02d}",
                    topic_label=_safe_declarative(f"Role & Rule Inquiry: {obj.label}"),
                    learner_prompt=_safe_declarative(
                        f"Ask {lead_char} to explain requirements and boundaries for {obj.label}."
                    ),
                    instructor_response=_safe_declarative(rendered_stmt),
                    visual_explanation=f"Highlights '{obj.label}' and links its workflow responsibility card.",
                    warnings_and_limits=[*req.verbatim_limits, *req.exceptions],
                    follow_up_options=[
                        f"Explore {other.label}"
                        for other in primary_objects
                        if other.object_id != obj.object_id
                    ][:2]
                    + ["Return to initial topic menu"],
                    source_reference=SourceLocationRef(
                        section=req.source.section,
                        page=req.source.page,
                        page_end=req.source.page_end,
                    ),
                )
            )
        guided_conv = GuidedConversation(
            instructor_character=characters[0].character_id,
            instructor_role=lead_char,
            initial_message=_safe_declarative(
                f"Select any operational topic below to review {title} responsibilities and SOP rules."
            ),
            branches=branches,
            return_and_reset_behaviour="Return to Topics button restores the initial dialogue menu.",
        )

    bg_desc, fg_desc, asset_prompt = _scene_backdrop_for_bucket(
        bucket,
        environment,
        title,
        labels,
        config,
        has_checklist=("I07" in strategies),
        hotspot_labels=hotspot_labels or None,
    )
    all_visual_labels = list(dict.fromkeys([*labels, *hotspot_labels, *all_limits[:4]]))
    initial_state_text = (
        "All checklist items start UNCHECKED (☐), training progress shows 0 reviewed, scene components appear neutral without static checkmarks, and mandatory SOP safety/limits are visible."
        if "I07" in strategies
        else "All interactive objects and scene components visible in neutral initial state; mandatory SOP summary and warnings displayed."
    )
    visual_scene = VisualSceneSpec(
        scene_type=f"{bucket}_interactive_scene",
        environment=environment,
        instructional_purpose=learning_objective,
        background=bg_desc,
        foreground=fg_desc,
        characters=characters,
        equipment_and_materials=list(dict.fromkeys([*labels, *hotspot_labels])),
        visual_hierarchy=(
            "Top: Slide title + concise objective; Center: Clean grid of clickable term cards (term visible on card face); "
            "Side/Bottom Margin: Initially hidden compact definition panel (max one-third width/height) + Previous/Next/Home/Reset controls."
            if bucket == "references_and_definitions"
            else (
                "Top: Slide title + mandatory warning/limit strip; Center (70 percent area): Interactive visual scene with selectable components; "
                "Right/Bottom (30 percent area): Concise always-visible rules, initially closed compact explanation panel, progress/navigation controls."
            )
        ),
        labels_and_indicators=all_visual_labels,
        initial_visual_state=initial_state_text,
        subsequent_visual_states=[
            f"{obj.label}: {obj.subsequent_visual_cue or 'highlighted with SOP explanation panel open'}"
            for obj in objects
        ],
        sop_references=all_citations,
        asset_generation_prompt=asset_prompt,
        target_visual_ratio_pct=70,
        objects=objects,
    )

    fallback_impl = vendor_profile.preferred_fallback
    limitation_note: str | None = None
    if unsupported_caps:
        limitation_note = (
            f"Vendor '{vendor_profile.display_name}' marks {', '.join(sorted(set(unsupported_caps)))} as unsupported; "
            f"use '{fallback_impl}' with explicit Return links instead of native triggers."
        )
    elif unverified_caps:
        limitation_note = (
            f"Vendor '{vendor_profile.display_name}' marks {', '.join(sorted(set(unverified_caps)))} as unverified; "
            f"pair scene with '{fallback_impl}' slides so every interaction works reliably."
        )

    all_slide_click_modes = list(
        dict.fromkeys(
            mode
            for inter in interactions
            for mode in inter.click_interaction_modes
        )
    )
    return InteractiveSlideSpec(
        slide_id=slide_id,
        slide_number=slide.slide_number,
        title=title,
        module_id=slide.module_id,
        module_key=slide.module_key,
        learning_objective=learning_objective,
        content_bucket=bucket,
        visual_strategy=visual_strategy,
        interaction_strategies=strategies,
        interaction_modes_summary=all_slide_click_modes,
        selection_rationale=rationale,
        criticality_level=crit,
        criticality_basis=crit_basis,
        complexity_level=comp,
        complexity_basis=comp_basis,
        training_rigor=rigor,
        is_interactive=True,
        static_only_reason=None,
        mandatory_visible_content=mandatory_items,
        mandatory_safety_warnings=warnings,
        protected_numerical_limits=all_limits,
        source_citations=all_citations,
        visual_scene=visual_scene,
        interactions=interactions,
        state_transitions=state_transitions,
        scenario_branches=scenario_branches,
        checklist_spec=checklist_spec,
        guided_conversation=guided_conv,
        navigation=SlideNavigation(home=True, previous=True, next=True, replay=True, auto_advance=False),
        navigation_bindings=nav_bindings,
        fallback=FallbackSpec(
            implementation=fallback_impl,
            return_to_parent=True,
            linked_detail_slides=linked_fallbacks,
            limitation_note=limitation_note,
        ),
        vendor_capability_notes=cap_notes,
    )


def _build_title_slide_spec(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    rigor: TrainingRigor,
) -> InteractiveSlideSpec:
    """Create the static Slide 1 Title & Document Control entry in the storyboard."""
    meta = package.document_metadata
    return InteractiveSlideSpec(
        slide_id="S1",
        slide_number=1,
        title=f"{meta.sop_id}: {meta.title}",
        module_id=None,
        module_key=None,
        learning_objective="Orient learners to controlled SOP scope, version, approval posture, and navigation.",
        content_bucket="references_and_definitions",
        visual_strategy="Controlled document cover",
        interaction_strategies=[],
        selection_rationale="Title & Document Control slide stays clean and static per GxP governance rules.",
        criticality_level="K1",
        criticality_basis="Document control metadata orientation.",
        complexity_level="X1",
        complexity_basis="Single cover slide.",
        training_rigor=rigor,
        is_interactive=False,
        static_only_reason="Document control cover slide should not be obscured by interactive mechanics.",
        mandatory_visible_content=[
            MandatoryContentItem(
                group_label="Document Control",
                statement=f"{meta.sop_id}: {meta.title} (Version {meta.version}, Department: {meta.department})",
                verbatim_limits=[],
                exceptions=[],
                source_citation=f"Cover | p. 1-{meta.total_pages}",
            )
        ],
        mandatory_safety_warnings=([slide_plan.watermark_banner] if slide_plan.watermark_banner else []),
        protected_numerical_limits=[],
        source_citations=[f"Cover | p. 1-{meta.total_pages}"],
        visual_scene=None,
        interactions=[],
        state_transitions=[],
        guided_conversation=None,
        navigation=SlideNavigation(home=True, previous=False, next=True, replay=False, auto_advance=False),
        navigation_bindings={
            "Next": "Action button 'BTN_Next' -> Action Settings -> Hyperlink to Slide 2",
            "Home": "Current slide (Slide 1 Cover)",
        },
        fallback=FallbackSpec(
            implementation="static_cover_slide",
            return_to_parent=False,
            linked_detail_slides=[],
            limitation_note=None,
        ),
        vendor_capability_notes={},
    )


def _build_annexure_slide_spec(
    slide: AnnexureSlide,
    rigor: TrainingRigor,
    vendor_profile: VendorCapabilityProfile,
) -> InteractiveSlideSpec:
    """Build an interactive document-index spec for an AnnexureSlide."""
    slide_id = f"S{slide.slide_number}"
    objects: list[InteractiveObject] = []
    interactions: list[ObjectInteraction] = []
    mandatory: list[MandatoryContentItem] = []
    linked: list[LinkedDetailSlideSpec] = []
    citations: list[str] = []

    total_annex = max(1, len(slide.annexures))
    for idx, annex in enumerate(slide.annexures, start=1):
        cit = (
            f"{annex.source.section} | p. {annex.source.page}"
            if annex.source.page_end is None or annex.source.page_end == annex.source.page
            else f"{annex.source.section} | p. {annex.source.page}-{annex.source.page_end}"
        )
        citations.append(cit)
        mandatory.append(
            MandatoryContentItem(
                group_label=annex.annexure_id,
                statement=f"{annex.annexure_id} ({annex.annexure_type}) — {annex.title}: {annex.purpose}",
                verbatim_limits=[],
                exceptions=[],
                source_citation=cit,
            )
        )
        oid = f"{slide_id.lower()}_{idx:02d}_{_slug(annex.annexure_id)}"
        annex_label = f"{annex.annexure_id}: {annex.title}"
        annex_trigger = f"BTN_{slide_id}_{idx:02d}_{_slug(annex.annexure_id, 14)}"
        annex_close = f"CLS_{slide_id}_{idx:02d}_{_slug(annex.annexure_id, 12)}"
        annex_pop = f"POP_{slide_id}_{idx:02d}"
        objects.append(
            InteractiveObject(
                object_id=oid,
                object_type="document_field",
                label=annex_label,
                position=_POSITIONS[(idx - 1) % len(_POSITIONS)],
                relationships=[f"Linked to modules {', '.join(annex.related_module_ids) or 'General'}"],
                clickable=True,
                initial_state="normal",
                subsequent_states=["highlighted", "explanation_visible"],
                visual_indicators=[annex.annexure_type, "Training Illustration Only"],
                hotspot_bounds=_assign_hotspot_bounds(idx, total_annex, zone_kind="card"),
                source_requirement_ids=[annex.annexure_id],
            )
        )
        interactions.append(
            ObjectInteraction(
                interaction_id=f"INT-{slide_id}-{idx:03d}",
                strategy_id="I10",
                click_interaction_modes=_click_modes_for_strategy("I10"),
                target_object=oid,
                learner_action=f"Click '{annex.annexure_id}' form preview card",
                trigger="on_click",
                animation=AnimationSpec(
                    effect="highlight_and_fade_in",
                    execution_mode="learner_triggered_only",
                    animation_categories=["emphasis", "entrance", "exit"],
                    trigger="on_click",
                    duration_ms=300,
                    visual_state_change="Highlight controlled form preview and reveal usage purpose.",
                    trigger_shape_name=annex_trigger,
                    close_trigger_shape=annex_close,
                    initial_visibility="visible_neutral",
                    powerpoint_animation_sequence=[
                        f"1. Trigger On Click of '{annex_trigger}': Highlight controlled form card (250 ms)",
                        f"2. Entrance (Fade In) form usage popup '{annex_pop}' & citation overlay (300 ms, After Previous)",
                    ],
                    exit_animation_sequence=[
                        f"1. Trigger On Click of '{annex_close}': Exit (Fade Out) '{annex_pop}' (250 ms)",
                        "2. Clear active highlight on form preview card (200 ms, With Previous)",
                    ],
                ),
                response=InteractionResponse(
                    visual_state="highlighted",
                    display_type="document_field_callout",
                    instruction=f"{annex.annexure_id} — {annex.title}: {annex.purpose}",
                    instructor_explanation=_safe_declarative(
                        f"Use {annex.annexure_id} ({annex.annexure_type}) for: {annex.purpose}. "
                        "Interactive preview is for training orientation only and is not a live GMP record."
                    ),
                    applicable_limits=[],
                    warnings=[],
                    feedback_message=_safe_declarative(f"Form reference verified at {cit}."),
                    next_available_actions=[f"Click '{annex_close}' (Close [X])", "Inspect next controlled form"],
                ),
                popup_spec=_build_popup_spec(
                    annex_pop,
                    annex_label,
                    annex_close,
                    is_hotspot=False,
                    strategy="I10",
                ),
                state_lifecycle=_build_interaction_lifecycle("I10", "normal", "highlighted"),
                close_action="return_to_initial_scene",
                return_action="Return to Annexures overview",
                replay_action="Reset form highlights",
                repeatable=True,
                source_reference=SourceLocationRef(
                    section=annex.source.section,
                    page=annex.source.page,
                    page_end=annex.source.page_end,
                ),
                source_requirement_ids=[annex.annexure_id],
            )
        )
        linked.append(
            LinkedDetailSlideSpec(
                fallback_slide_ref=f"{slide_id}-D{idx:02d}",
                title=f"Form Orientation — {annex.annexure_id}",
                trigger_label=f"Open {annex.annexure_id}",
                visible_summary=_safe_declarative(f"{annex.title}: {annex.purpose}"),
                highlighted_target=f"{annex.annexure_id}: {annex.title}",
                state_description="Selected controlled form thumbnail highlighted with purpose and source page overlay.",
                instructor_callout=_safe_declarative(
                    f"Use {annex.annexure_id} ({annex.annexure_type}) for: {annex.purpose}. Training orientation only."
                ),
                source_citation=cit,
                return_link_label="Return to Annexures overview",
            )
        )

    return InteractiveSlideSpec(
        slide_id=slide_id,
        slide_number=slide.slide_number,
        title=slide.slide_title,
        module_id=None,
        module_key=None,
        learning_objective="Locate controlled blank forms, checklists, and logbook templates referenced by the SOP.",
        content_bucket="records_and_logs",
        visual_strategy="Illustrated documents",
        interaction_strategies=["I10"],
        selection_rationale="Controlled annexure forms suit Interactive Document (I10) field/purpose preview.",
        criticality_level="K2",
        criticality_basis="Controlled GxP documentation index.",
        complexity_level="X2" if len(slide.annexures) > 1 else "X1",
        complexity_basis="Form preview and cross-reference orientation.",
        training_rigor=rigor,
        is_interactive=bool(objects),
        static_only_reason=None if objects else "No annexures present.",
        mandatory_visible_content=mandatory,
        mandatory_safety_warnings=[],
        protected_numerical_limits=[],
        source_citations=list(dict.fromkeys(citations)),
        visual_scene=VisualSceneSpec(
            scene_type="annexure_document_preview",
            environment="conceptual_gmp_documentation_station",
            instructional_purpose="Orient learners to official controlled forms and log templates.",
            background="Clean document review desk backdrop.",
            foreground="Labeled thumbnail cards for each indexed blank form or logbook.",
            characters=[],
            equipment_and_materials=[a.annexure_id for a in slide.annexures],
            visual_hierarchy="Left/Center: Controlled form thumbnail cards; Right: Purpose & citation overlay.",
            labels_and_indicators=[a.annexure_id for a in slide.annexures],
            initial_visual_state="All annexure form cards visible with IDs and citations.",
            subsequent_visual_states=["Selected form card enlarged with usage guidance panel."],
            sop_references=list(dict.fromkeys(citations)),
            asset_generation_prompt=(
                "Create a conceptual GMP documentation illustration displaying clean, schematic blank-form "
                f"preview cards labeled {', '.join(a.annexure_id for a in slide.annexures)} with a visible "
                "'Training Illustration Only' watermark and space for purpose callouts."
            ),
            target_visual_ratio_pct=70,
            objects=objects,
        ),
        interactions=interactions,
        state_transitions=[],
        guided_conversation=None,
        navigation=SlideNavigation(home=True, previous=True, next=True, replay=True, auto_advance=False),
        navigation_bindings={
            "Previous": "Action button 'BTN_Prev' -> Action Settings -> Hyperlink to Previous Slide",
            "Next": "Action button 'BTN_Next' -> Action Settings -> Hyperlink to Next Slide",
            "Home": "Action button 'BTN_Home' -> Action Settings -> Hyperlink to Slide 1 (Document Control)",
            "Replay_Reset": "Action button 'BTN_Replay_Reset' -> Reset form preview highlights and close open overlays",
        },
        fallback=FallbackSpec(
            implementation=vendor_profile.preferred_fallback,
            return_to_parent=True,
            linked_detail_slides=linked,
            limitation_note=None,
        ),
        vendor_capability_notes={
            cap: vendor_profile.capabilities.get(cap, "unverified")
            for cap in ("ai_generated_illustrations", "click_triggered_animations", "linked_detail_slides")
        },
    )


def _llm_proposal_is_safe(
    spec: InteractiveSlideSpec,
    proposal: _LLMInteractiveSlideProposal,
) -> bool:
    """Verify LLM enrichment did not invent unsupported quantities, violate No-Question Rule, or drop objects."""
    if proposal.slide_id != spec.slide_id or len(proposal.asset_generation_prompt.strip()) < 20:
        return False
    combined = " ".join(
        [
            proposal.learning_objective,
            proposal.scene_type,
            proposal.visual_hierarchy,
            proposal.asset_generation_prompt,
            *(
                f"{e.label} {e.position} {e.instructor_explanation} {e.feedback_message}"
                for e in proposal.object_enrichments
            ),
        ]
    )
    if _PROHIBITED_NO_QUESTION_WORDS_RE.search(combined):
        return False
    for line in combined.splitlines():
        if line.strip().endswith("?"):
            return False

    allowed_q = {
        quantity_key(m.group())
        for item in spec.mandatory_visible_content
        for txt in (item.statement, *item.verbatim_limits, *item.exceptions)
        for m in QUANTITY_RE.finditer(txt)
    }
    found_q = {quantity_key(m.group()) for m in QUANTITY_RE.finditer(combined)}
    if not found_q.issubset(allowed_q):
        return False
    return True


def _apply_llm_enrichment(
    spec: InteractiveSlideSpec,
    proposal: _LLMInteractiveSlideProposal,
) -> InteractiveSlideSpec:
    """Merge verified LLM visual/storytelling enrichments into a deterministic slide spec."""
    updated = spec.model_copy(deep=True)
    updated.learning_objective = _safe_declarative(proposal.learning_objective)
    if updated.visual_scene is not None:
        updated.visual_scene.scene_type = _safe_declarative(proposal.scene_type)
        updated.visual_scene.visual_hierarchy = _safe_declarative(proposal.visual_hierarchy)
        llm_prompt = _safe_declarative(proposal.asset_generation_prompt)
        # Preserve mandatory clickable hotspot boundaries and unchecked-checklist instructions.
        hotspot_names = [
            obj.label for obj in updated.visual_scene.objects if obj.is_illustration_hotspot
        ]
        supplements: list[str] = []
        if hotspot_names and not all(h.casefold() in llm_prompt.casefold() for h in hotspot_names[:2]):
            supplements.append(
                f"Render independently clickable visual elements with clean hit-zone boundaries for: {', '.join(hotspot_names)}."
            )
        if updated.checklist_spec is not None and "unchecked" not in llm_prompt.casefold():
            supplements.append(
                "Ensure checklist graphics start UNCHECKED with no pre-drawn static green checkmarks."
            )
        if "space" not in llm_prompt.casefold() and "overlay" not in llm_prompt.casefold():
            supplements.append("Reserve clean open space for interactive explanation overlays.")
        updated.visual_scene.asset_generation_prompt = (
            f"{llm_prompt} {' '.join(supplements)}".strip()
        )

    enrich_by_id = {e.object_id: e for e in proposal.object_enrichments}
    if updated.visual_scene is not None:
        for obj in updated.visual_scene.objects:
            if obj.object_id in enrich_by_id and not obj.is_illustration_hotspot:
                e = enrich_by_id[obj.object_id]
                obj.label = _safe_declarative(e.label)
                obj.position = _safe_declarative(e.position)
    for inter in updated.interactions:
        if inter.target_object in enrich_by_id:
            e = enrich_by_id[inter.target_object]
            enriched_expl = _safe_declarative(e.instructor_explanation)
            enriched_fb = _safe_declarative(e.feedback_message)
            if enriched_expl != enriched_fb:
                inter.response.instructor_explanation = enriched_expl
                inter.response.feedback_message = enriched_fb
    return updated


def build_interactive_storyboard(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    settings: Settings,
    *,
    training_content: TrainingContentPackage | None = None,
    vendor_id: VendorId = "microsoft_powerpoint_copilot",
    use_llm: bool = False,
    config_path: str | None = None,
) -> InteractiveStoryboard:
    """Build a validated vendor-neutral InteractiveStoryboard from SlidePlan + TrainingContent."""
    config = load_interaction_config(config_path)
    vendor_profile = config.get_vendor_profile(vendor_id)
    rigor: TrainingRigor = package.classification.training_rigor or "TR3"

    slides: list[InteractiveSlideSpec] = [_build_title_slide_spec(package, slide_plan, rigor)]
    for mod_slide in slide_plan.module_slides:
        slides.append(
            _build_deterministic_slide_spec(
                package,
                mod_slide,
                training_content,
                config,
                vendor_profile,
            )
        )
    for annex_slide in slide_plan.annexure_slides:
        slides.append(_build_annexure_slide_spec(annex_slide, rigor, vendor_profile))

    llm_attempted = 0
    llm_accepted = 0
    llm_fallback = 0
    if use_llm and settings.llm_api_key.strip():
        client = create_instructor_client(settings)
        interactive_indices = [
            (idx, spec)
            for idx, spec in enumerate(slides)
            if spec.is_interactive and spec.visual_scene is not None
        ]
        batch_size = 5
        for start in range(0, len(interactive_indices), batch_size):
            batch = interactive_indices[start : start + batch_size]
            llm_attempted += len(batch)
            batch_payload = [
                {
                    "slide_id": spec.slide_id,
                    "title": spec.title,
                    "content_bucket": spec.content_bucket,
                    "strategies": spec.interaction_strategies,
                    "mandatory_facts": [m.model_dump(mode="json") for m in spec.mandatory_visible_content],
                    "protected_limits": spec.protected_numerical_limits,
                    "objects": [
                        {"object_id": o.object_id, "label": o.label, "position": o.position}
                        for o in spec.visual_scene.objects  # type: ignore[union-attr]
                    ],
                }
                for _, spec in batch
            ]
            try:
                batch_resp: _LLMInteractiveBatchProposal = call_structured_completion(
                    client,
                    settings=settings,
                    response_model=_LLMInteractiveBatchProposal,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are a Pharmaceutical GxP Interactive Instructional Designer. "
                                "For each slide in `slides`, return a rich, unique visual scene type, "
                                "detailed illustration generation prompt, learning objective, and per-object "
                                "instructor_explanation + feedback_message grounded strictly in the provided SOP facts. "
                                "Do not repeat identical boilerplate across slides. Never invent numbers, equipment specs, "
                                "or quiz/assessment questions."
                            ),
                        },
                        {"role": "user", "content": json.dumps({"slides": batch_payload}, ensure_ascii=False)},
                    ],
                )
                proposal_by_id = {p.slide_id: p for p in batch_resp.slides}
                for idx, spec in batch:
                    proposal = proposal_by_id.get(spec.slide_id)
                    if proposal is not None and _llm_proposal_is_safe(spec, proposal):
                        slides[idx] = _apply_llm_enrichment(spec, proposal)
                        llm_accepted += 1
                    else:
                        llm_fallback += 1
            except (LLMProviderError, LLMRateLimitError, ValueError):
                llm_fallback += len(batch)

    # Ensure every learner_action across the deck is globally distinct without altering SOP terms.
    seen_actions: set[str] = set()
    for spec in slides:
        for inter in spec.interactions:
            if inter.learner_action in seen_actions:
                inter.learner_action = f"{inter.learner_action} [{spec.slide_id}: {spec.title}]"
            seen_actions.add(inter.learner_action)

    interactive_count = sum(1 for s in slides if s.is_interactive)
    static_count = len(slides) - interactive_count
    total_objects = sum(len(s.visual_scene.objects) for s in slides if s.visual_scene is not None)
    total_interactions = sum(len(s.interactions) for s in slides)
    total_states = sum(len(s.state_transitions) for s in slides)
    total_conv_branches = sum(
        len(s.guided_conversation.branches) for s in slides if s.guided_conversation is not None
    )

    return InteractiveStoryboard(
        sop_id=package.document_metadata.sop_id,
        sop_title=package.document_metadata.title,
        subcategory_code=package.classification.subcategory_code,
        training_rigor=rigor,
        vendor_id=vendor_id,
        watermark_banner=slide_plan.watermark_banner,
        generation_mode="hybrid_llm" if (use_llm and llm_accepted > 0) else "deterministic",
        slides=slides,
        summary_stats={
            "total_slides": len(slides),
            "interactive_slides": interactive_count,
            "static_slides": static_count,
            "total_interactive_objects": total_objects,
            "total_object_interactions": total_interactions,
            "total_procedure_states": total_states,
            "total_conversation_branches": total_conv_branches,
        },
        llm_telemetry={
            "llm_requested": use_llm,
            "llm_attempted": llm_attempted,
            "llm_accepted": llm_accepted,
            "llm_fallback": llm_fallback,
        },
    )
