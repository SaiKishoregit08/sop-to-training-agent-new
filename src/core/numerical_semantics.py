"""Generic, context-aware semantic classification of quantities extracted from SOPs.

No SOP-specific values, IDs, or hardcoded thresholds live here. Classification uses
surrounding operational context, table column headers, comparators, and units.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import re

NumericCategory = str  # One of the canonical category labels below.

CATEGORY_DISPLAY_LABELS: dict[str, str] = {
    "acceptance_criterion": "Acceptance Criteria",
    "escalation_trigger": "Escalation Triggers & Timelines",
    "maximum_duration": "Maximum Permitted Duration",
    "retention_period": "Record Retention",
    "qualification_interval": "Qualification Intervals",
    "monitoring_frequency": "Monitoring Frequencies",
    "required_concentration": "Required Concentrations",
    "operating_parameter": "Operating Parameters",
    "process_duration": "Process Durations",
    "sampling_volume": "Sampling Volumes",
    "measurement_category": "Measurement Categories",
    "material_specification": "Material Specifications",
    "equipment_specification": "Equipment Specifications",
    "numeric_detail": "Technical Details",
}

_LIMIT_CATEGORIES = frozenset({
    "acceptance_criterion",
    "maximum_duration",
})

_RETENTION_CTX_RE = re.compile(
    r"\b(?:archive|retain|retention|keep\s+records?|expiry\s+of|whichever\s+is\s+longer)\b", re.I
)
_QUAL_CTX_RE = re.compile(
    r"\b(?:requalif\w*|qualification|re-?certif\w*|re-?assess\w*|calibration\s+interval)\b", re.I
)
_FREQ_CTX_RE = re.compile(
    r"\b(?:frequency|interval|every\s+working\s+shift|every\s+shift|per\s+shift|"
    r"daily|weekly|monthly|quarterly|semiannual\w*|annual\w*|schedule)\b", re.I
)
_ESCALATION_CTX_RE = re.compile(
    r"\b(?:escalat\w*|deviation|qms\s+event|capa|retrain\w*|reassess\w*|"
    r"rolling\s+period|alert[- ]level|excursions?|within\s+\d+\s*(?:hours?|minutes?|days?))\b", re.I
)
_CONC_UNIT_RE = re.compile(
    r"%(?:\s*(?:v/v|w/v|w/w))\b|\b(?:mg/mL|µg/mL|ug/mL|g/L|mg/L|mg/kg|µg/kg|ug/kg|concentration)\b", re.I
)
_PARTICLE_SIZE_RE = re.compile(r"(?:µm|μm|um)\b", re.I)
_PARTICLE_CTX_RE = re.compile(r"\b(?:particle|size|channel|micron|threshold\s+size)\b", re.I)
_PLATE_OR_MAT_RE = re.compile(
    r"\b(?:plate|dish|filter|membrane|gasket|o-?ring|tubing|hose|wipe|swab|vial|"
    r"container|diameter|radius|width|length|thickness|aperture|pore|mesh)\b", re.I
)
_EQUIP_FLOW_OR_SPEC_RE = re.compile(
    r"(?:m³/hr?|m³/min|µL/min|L/min|mL/min|mL/hr?|L/hr?|lpm|rpm|Hz|wash\s+cycles?|capacity|readability|range)\b", re.I
)
_SAMPLE_VOL_RE = re.compile(r"(?:m³|m3|\bL\b|\bmL\b)", re.I)
_SAMPLE_VOL_CTX_RE = re.compile(r"\b(?:sample\s+volume|air\s+sample|active\s+air|sampling\s+volume|volume)\b", re.I)
_ACCEPT_UNIT_RE = re.compile(
    r"(?:\bCFU\b|\bACPH\b|\bNMT\b|\bNLT\b|\bPa\b|\bkPa\b|\bbar\b|\bmbar\b|\bpsi\b|"
    r"±|\+/-|minimum\b|maximum\b|at\s+most|no\s+more\s+than)", re.I
)
_TEMP_UNIT_RE = re.compile(r"°\s*[CF]\b|deg\s*[CF]\b", re.I)
_RH_RE = re.compile(r"\bRH\b|relative\s+humidity", re.I)
_DURATION_UNIT_RE = re.compile(r"\b(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?)\b", re.I)
_MAX_DUR_CUE_RE = re.compile(r"(?:≤|<=|\bNMT\b|no\s+more\s+than|not\s+exceed\w*|at\s+most|maximum(?:\s+of)?)", re.I)
_DIM_UNIT_RE = re.compile(r"\b(?:mm|cm)\b", re.I)
_COMPARATOR_RE = re.compile(r"(?:<=|>=|≤|≥|<|>|\bNMT\b|\bNLT\b)", re.I)


@dataclass(frozen=True)
class ClassifiedQuantity:
    value: str
    category: NumericCategory
    display_label: str
    is_acceptance_limit: bool


def classify_quantity(
    value: str,
    context_text: str = "",
    *,
    table_header: str = "",
    group_label: str = "",
    section: str = "",
) -> ClassifiedQuantity:
    """Classify a numeric phrase semantically using its operational context and units."""
    val = " ".join(value.split()).strip()
    local = " ".join(part for part in (table_header, group_label, section, context_text) if part).strip()
    local_low = local.casefold()
    val_low = val.casefold()

    def make(cat: NumericCategory) -> ClassifiedQuantity:
        return ClassifiedQuantity(
            value=val,
            category=cat,
            display_label=CATEGORY_DISPLAY_LABELS[cat],
            is_acceptance_limit=cat in _LIMIT_CATEGORIES,
        )

    # 1. Retention periods (e.g., "minimum of 5 years", "1 year past expiry")
    if re.search(r"\byears?\b", val_low) and _RETENTION_CTX_RE.search(local):
        return make("retention_period")

    # 2. Material concentration (e.g., % v/v, mg/mL, g/L) — NOT RH limits
    if _CONC_UNIT_RE.search(val) and not _RH_RE.search(local_low) and not re.search(r"\b(?:NMT|NLT|≤|≥|<|>)\b", val):
        return make("required_concentration")
    if re.search(r"%\s*(?:v/v|w/v|w/w)|\b(?:mg/mL|µg/mL|ug/mL|g/L|mg/L|mg/kg|µg/kg|ug/kg)\b", val_low):
        return make("required_concentration")

    # 3. Measurement category (e.g., particle size "≥ 0.5 µm", "≥ 5.0 µm")
    if _PARTICLE_SIZE_RE.search(val) and (_PARTICLE_CTX_RE.search(local) or not re.search(r"\bCFU\b|\bNMT\b|\bNLT\b", val)):
        return make("measurement_category")

    # 4. Material specification / physical dimension (e.g., "90 mm settle plate", "55 mm contact plate")
    if _DIM_UNIT_RE.search(val) and _PLATE_OR_MAT_RE.search(local) and not re.search(
        r"\b(?:torque|clearance|deflection|tolerance|gap|alignment)\b", local_low
    ) and not re.search(r"\b(?:NMT|NLT)\b", val):
        return make("material_specification")

    # 5. Equipment specification (flow rates, wash cycles, capacities)
    if _EQUIP_FLOW_OR_SPEC_RE.search(val):
        return make("equipment_specification")

    # 5b. Torque / mechanical operating parameter (e.g., N·m, Nm)
    if re.search(r"\bN[·-]?m\b", val):
        return make("operating_parameter")

    # 6. Sampling volume (e.g., "1 m³" in air sampler / sampling context, without CFU limit)
    if _SAMPLE_VOL_RE.search(val) and _SAMPLE_VOL_CTX_RE.search(local) and not re.search(r"\b(?:CFU|NMT|NLT|≤|≥)\b", val):
        return make("sampling_volume")

    # 7. Qualification intervals & passes (e.g., "365 days ±30 days", "3 consecutive passes")
    if _QUAL_CTX_RE.search(local) and (
        re.search(r"\b(?:days?|months?|years?|passes?)\b", val_low) or "±" in val
    ) and not re.search(r"\b(?:within\s+7\s+days|retrain|reassess)\b", local_low):
        return make("qualification_interval")

    # 8. Escalation trigger timing / rolling trend counts (e.g., "within 24 hours", "30-day rolling", "within 7 days")
    if _ESCALATION_CTX_RE.search(local) and (
        re.search(r"\bwithin\b|\brolling\b|\bexcursions?\b|\bor\s+more\b", f"{val_low} {local_low}")
        and _DURATION_UNIT_RE.search(val)
        and not re.search(r"\b(?:exposure|expose|incubat\w*|wash|hold(?:ing)?\s+time)\b", local_low)
    ):
        return make("escalation_trigger")
    if re.search(r"\b(?:within\s+\d+\s*(?:hours?|minutes?|days?)|30-day|90-day|excursions?)\b", val_low):
        return make("escalation_trigger")

    # 9. Maximum permitted duration (e.g., "≤ 4 hours", "no more than 4 hours", "not exceeding 4 hours")
    if _DURATION_UNIT_RE.search(val):
        if _MAX_DUR_CUE_RE.search(val):
            return make("maximum_duration")
        if context_text and re.search(
            rf"(?:≤|<=|\bNMT\b|no\s+more\s+than|not\s+exceed\w*|at\s+most|maximum(?:\s+of)?)\s+{re.escape(val)}",
            context_text,
            re.I,
        ):
            return make("maximum_duration")

    # 10. Operating parameters (e.g., incubation temperature/duration "30–35 °C", "3–5 days" without acceptance/limit framing)
    if _TEMP_UNIT_RE.search(val) and re.search(r"\bincubat\w*", local_low):
        return make("operating_parameter")
    if _DURATION_UNIT_RE.search(val) and re.search(r"\bincubat\w*", local_low):
        return make("process_duration")

    # 11. Monitoring frequency (e.g., "every working shift", "weekly")
    if _FREQ_CTX_RE.search(val_low) and not _COMPARATOR_RE.search(val):
        return make("monitoring_frequency")

    # 12. Process duration (e.g., "at least 30 seconds" handwashing, "15-minute trial")
    if _DURATION_UNIT_RE.search(val) and not re.search(
        r"\b(?:acceptance|limit|criterion|criteria|grace\s+window|tolerance|±)\b", local_low
    ) and not _MAX_DUR_CUE_RE.search(val):
        if re.search(r"\b(?:wash|hand\s*wash|rinse|equilibrat\w*|scrub|mix|agitat\w*|run|trial|expose|dry|contact\s+time)\b", local_low):
            return make("process_duration")

    # 13. Acceptance criteria (CFU, NMT, NLT, Pa, ACPH, % RH, non-incubation temperatures/tolerances)
    if _ACCEPT_UNIT_RE.search(val) or _RH_RE.search(val) or (
        _TEMP_UNIT_RE.search(val) and not re.search(r"\bincubat\w*", local_low)
    ):
        return make("acceptance_criterion")
    if _COMPARATOR_RE.search(val) and re.search(r"\b(?:limit|criteri\w*|acceptance|allowable|permitted|pressure|rh|humidity|cfu|count|temp\w*)\b", local_low):
        return make("acceptance_criterion")

    # 14. Remaining durations / counts
    if _DURATION_UNIT_RE.search(val):
        return make("process_duration")
    if _DIM_UNIT_RE.search(val):
        return make("material_specification")
    return make("numeric_detail")


def group_quantities_by_label(
    values: list[str],
    context_text: str = "",
    *,
    table_header: str = "",
    group_label: str = "",
    section: str = "",
) -> list[tuple[str, list[str]]]:
    """Return ordered (display_label, [values...]) groups — never mislabeling specs as 'Limits'."""
    grouped: OrderedDict[str, list[str]] = OrderedDict()
    for raw in values:
        val = " ".join(raw.split()).strip()
        if not val:
            continue
        cls = classify_quantity(
            val, context_text, table_header=table_header, group_label=group_label, section=section
        )
        bucket = grouped.setdefault(cls.display_label, [])
        if val not in bucket:
            bucket.append(val)
    return list(grouped.items())


def format_labeled_quantities(
    values: list[str],
    context_text: str = "",
    *,
    table_header: str = "",
    group_label: str = "",
    section: str = "",
) -> list[tuple[str, str]]:
    """Return list of (label, semicolon_joined_values) preserving exact semantic labels."""
    return [
        (label, "; ".join(items))
        for label, items in group_quantities_by_label(
            values, context_text, table_header=table_header, group_label=group_label, section=section
        )
    ]
