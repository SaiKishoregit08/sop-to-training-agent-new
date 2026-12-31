"""Technical GxP terminology, unit, tolerance, and identifier pronunciation normalization."""

from __future__ import annotations

import re

from .speech_preparation import normalize_for_tts as normalize_for_tts

_UNIT_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\s*°\s*C\b"), "°C", " degrees Celsius"),
    (re.compile(r"\s*°\s*F\b"), "°F", " degrees Fahrenheit"),
    (re.compile(r"\s*°\s*K\b"), "°K", " degrees kelvin"),
    (re.compile(r"(?<!\w)CFU/mL(?!\w)", re.I), "CFU/mL", " colony forming units per milliliter"),
    (re.compile(r"(?<!\w)mg/mL(?!\w)", re.I), "mg/mL", " milligrams per milliliter"),
    (re.compile(r"(?<!\w)kg/h(?!\w)", re.I), "kg/h", " kilograms per hour"),
    (re.compile(r"(?<!\w)L/min(?!\w)", re.I), "L/min", " liters per minute"),
    (re.compile(r"(?<!\w)m/s(?!\w)", re.I), "m/s", " meters per second"),
    (re.compile(r"(?<!\w)v/v(?!\w)", re.I), "v/v", " volume per volume"),
    (re.compile(r"(?<!\w)w/v(?!\w)", re.I), "w/v", " weight per volume"),
    (re.compile(r"(?<!\w)w/w(?!\w)", re.I), "w/w", " weight per weight"),
    (re.compile(r"(?<=\d)\s*Nm\b"), "Nm", " Newton meters"),
    (re.compile(r"(?<=\d)\s*kPa\b"), "kPa", " kilopascals"),
    (re.compile(r"(?<=\d)\s*psi\b", re.I), "psi", " P S I"),
    (re.compile(r"(?<=\d)\s*rpm\b", re.I), "rpm", " R P M"),
    (re.compile(r"(?<=\d)\s*mL\b"), "mL", " milliliters"),
    (re.compile(r"(?<=\d)\s*(?:µm|um)\b"), "µm", " micrometers"),
    (re.compile(r"(?<=\d)\s*mg\b"), "mg", " milligrams"),
    (re.compile(r"(?<=\d)\s*kg\b"), "kg", " kilograms"),
    (re.compile(r"\s*%"), "%", " percent"),
)

_SYMBOL_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\+/-|±"), "+/-", "plus or minus "),
    (re.compile(r"≥|>="), ">=", "greater than or equal to "),
    (re.compile(r"≤|<="), "<=", "less than or equal to "),
    (re.compile(r"\s*[—–]\s*"), "—", ", "),
)

_ACRONYM_MAP: dict[str, str] = {
    "SOP": "S O P",
    "GMP": "G M P",
    "cGMP": "current G M P",
    "GxP": "G x P",
    "QA": "Q A",
    "QC": "Q C",
    "PPE": "P P E",
    "LOTO": "lockout tagout",
    "PM": "preventive maintenance",
    "IQ/OQ/PQ": "I Q, O Q, and P Q",
    "IQ": "I Q",
    "OQ": "O Q",
    "PQ": "P Q",
    "OOS": "out of specification",
    "CAPA": "CAPA",
    "SLA": "S L A",
    "OSD": "O S D",
    "OEM": "O E M",
    "NSF": "N S F",
    "HVAC": "H V A C",
    "HEPA": "HEPA",
    "SDS": "S D S",
}

_IDENTIFIER_RE = re.compile(r"\b([A-Z]{2,5})-([A-Z0-9]{2,5})-(\d{2,5})\b")
_ACRONYM_RE = re.compile(
    r"\b(" + "|".join(re.escape(key) for key in sorted(_ACRONYM_MAP, key=len, reverse=True)) + r")\b"
)


def _format_identifier_spoken(match: re.Match[str]) -> str:
    prefix, middle, digits = match.group(1), match.group(2), match.group(3)
    p_spoken = _ACRONYM_MAP.get(prefix, " ".join(prefix))
    m_spoken = _ACRONYM_MAP.get(middle, " ".join(middle) if middle.isalpha() and len(middle) <= 4 else middle)
    d_spoken = " ".join(digits)
    return f"{p_spoken}, {m_spoken}, {d_spoken}"


def legacy_source_normalization(text: str) -> str:
    """Keep historical presenter coverage tokenization independent of audio preparation."""
    spoken = _IDENTIFIER_RE.sub(_format_identifier_spoken, " ".join(text.split()))
    for pattern, _, replacement in (*_SYMBOL_PATTERNS, *_UNIT_PATTERNS):
        spoken = pattern.sub(replacement, spoken)
    spoken = _ACRONYM_RE.sub(lambda match: _ACRONYM_MAP[match[1]], spoken)
    spoken = re.sub(r"\s+([,.;:!?])", r"\1", spoken)
    return re.sub(r"\s{2,}", " ", spoken).strip()
