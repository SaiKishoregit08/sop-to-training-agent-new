"""Prepare and verify local English TTS input using ordered spans of approved text."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import re
from typing import Iterable

from .contracts import PronunciationEntry

SPEECH_VERSION = "2.0"
_DIGITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_SMALL = (*_DIGITS, "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
          "eighteen", "nineteen")
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_SCALES = ("", "thousand", "million", "billion", "trillion", "quadrillion", "quintillion")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December")
_ORDINALS = dict(zip(
    ("one", "two", "three", "five", "eight", "nine", "twelve", "twenty", "thirty"),
    ("first", "second", "third", "fifth", "eighth", "ninth", "twelfth", "twentieth", "thirtieth"),
))
_NUMBER = r"[+\-\u2212]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+\-\u2212]?\.\d+"
_MANTISSA = rf"(?:{_NUMBER})"
_NUMERIC = rf"{_MANTISSA}(?:[eE][+\-\u2212]?\d+)?"
_CURRENCIES = {"$": "dollar", "\u20b9": "rupee", "\u20ac": "euro", "\u00a3": "pound", "USD": "U S dollar",
               "EUR": "euro", "GBP": "British pound", "INR": "Indian rupee"}
_CURRENCY = r"[$\u20b9\u20ac\u00a3]|USD|EUR|GBP|INR"
_COMPARISONS = {"<": "less than", ">": "greater than", "<=": "at most", "\u2264": "at most",
                ">=": "at least", "\u2265": "at least", "NMT": "at most", "NLT": "at least",
                "\u00b1": "plus or minus", "+/-": "plus or minus"}
_INCLUSIVE_LIMIT = r"<=|>=|\u2264|\u2265|\b(?:NMT|NLT)\b|(?i:at\s+(?:most|least))\b"
_LIMIT = rf"{_INCLUSIVE_LIMIT}|[<>]|\u00b1|\+/-"
_RANGE = r"[\u2013-]|\b(?i:to)\b"
_JOIN = rf"{_RANGE}|\u00b1|\+/-"
_UNITS = {
    "kg": "kilogram", "g": "gram", "mg": "milligram", "mg/mL": "milligram per milliliter",
    "L": "liter", "mL": "milliliter", "\u00b5L": "microliter", "\u03bcL": "microliter",
    "s": "second", "sec": "second", "min": "minute",
    "h": "hour", "hr": "hour", "m": "meter", "cm": "centimeter", "mm": "millimeter", "\u00b5m": "micrometer",
    "\u03bcm": "micrometer", "um": "micrometer", "nm": "nanometer", "kPa": "kilopascal", "Pa": "pascal", "bar": "bar",
    "mbar": "millibar", "hPa": "hectopascal", "MPa": "megapascal",
    "psi": "P S I", "rpm": "R P M", "V": "volt", "mV": "millivolt", "A": "ampere", "mA": "milliampere",
    "W": "watt", "kW": "kilowatt", "kWh": "kilowatt hour", "Hz": "hertz", "kHz": "kilohertz", "MHz": "megahertz",
    "ms": "millisecond", "GB": "gigabyte", "MB": "megabyte", "km": "kilometer", "N": "newton",
    "N\u00b7m": "newton meter", "N\u22c5m": "newton meter", "Nm": "newton meter",
    "\u00b0C": "degree Celsius", "\u00b0F": "degree Fahrenheit", "\u00b0K": "degree kelvin",
    "K": "kelvin", "CFU": "colony forming unit",
}
# Compound units are composed from symbols. Case distinguishes units such as m and M.
_UNIT_SYMBOL = r"(?:\u00b0\s*[CFK]|N\s*[\u00b7\u22c5]\s*m|" + "|".join(
    re.escape(unit) for unit in sorted(_UNITS, key=len, reverse=True) if unit.isalnum()
) + r")(?!\w)"
_UNIT = rf"(?:%\s*(?:[vw]\s*/\s*[vw])(?!\w)|%|{_UNIT_SYMBOL}(?:\s*/\s*{_UNIT_SYMBOL})?)"
_QUANTITY = re.compile(
    rf"(?:(?i:at)\s+(?=(?:{_INCLUSIVE_LIMIT})))?"
    rf"(?:(?P<comparison>{_LIMIT})\s*)?(?:(?P<currency>{_CURRENCY})\s*)?"
    rf"(?P<value>{_NUMERIC})(?P<unit>\s*{_UNIT})?"
    rf"(?:\s*(?P<join>{_JOIN})\s*(?:(?P<end_currency>{_CURRENCY})\s*)?"
    rf"(?P<end_value>{_NUMERIC})(?P<end_unit>\s*{_UNIT})?)?(?![\w]|\.\d|,\d)"
)
_COLON_CLOCK = r"(?:[01]?\d|2[0-3]):[0-5]\d"
_CLOCK_HOUR = r"(?:0?[1-9]|1[0-2])(?::[0-5]\d)?"
_AM_PM = r"(?i:[ap]\.\s*m\.?|[ap]\s*m)"
_TIME_ZONE = r"(?:UTC|GMT)(?:[+\-]\d{1,2}(?::[0-5]\d)?)?|[ECMP][SD]?T|IST|CET|CEST|JST|Z"
_TIME = re.compile(
    rf"(?:(?P<start>{_CLOCK_HOUR})(?:\s*(?P<start_period>{_AM_PM}))?\s*(?:{_RANGE})\s*)?"
    rf"(?P<end>{_CLOCK_HOUR})\s*(?P<period>{_AM_PM})(?:\s+(?P<zone>{_TIME_ZONE})\b)?(?!\w)"
)
_MONTH = "(?i:" + "|".join(_MONTHS) + ")"
_NAMED_DATE = rf"(?:\d{{1,2}}\s+{_MONTH}\s+\d{{4}}|{_MONTH}\s+\d{{1,2}},?\s+\d{{4}}|{_MONTH}\s+\d{{4}})"
_ISO_TIMESTAMP = re.compile(
    rf"(?P<day>\d{{4}}-\d{{2}}-\d{{2}})T(?P<clock>{_COLON_CLOCK})(?::(?P<seconds>\d{{2}})(?P<fraction>\.\d+)?)?"
    r"(?P<timestamp_zone>Z|[+-]\d{2}:?\d{2})?"
)
_DATE = r"\d{4}-\d{2}-\d{2}|\d{1,2}(?P<date_separator>[/.-])\d{1,2}(?P=date_separator)\d{2,4}"
_PERIOD = rf"(?:Q[1-4]\s+\d{{4}}|FY\s+\d{{4}}(?:\s*(?:{_RANGE})\s*\d{{4}})?)"
_CODE = r"(?:[A-Z][A-Z0-9]{0,11}(?:-[A-Z0-9]{1,16})+|[A-Z]{2,}[0-9]+[A-Z0-9]*|[A-Z][0-9]+)"
_CODE_LABEL = r"(?i:(?:serial|model|batch|form|reference|equipment|item|part|account|document|order|employee)\s+(?:number|ID|code)|ID|SKU|code)"
_LABELED_NUMBER = rf"(?P<code_label>{_CODE_LABEL})(?P<separator>\s+(?:[:#]\s*)?|[:#]\s*)(?P<code_number>\d+(?:-\d+)*)"
_STANDARD = r"(?:ISO(?:/IEC)?|IEC|IEEE|ASTM|ANSI|DIN|EN|NSF|SS|USP)\s+[A-Z]?\d{2,}(?::\d{4})?|NSF\s+[A-Z]\d+"
_TOKEN = r"(?:[A-Z]{2,10}[0-9]?|[A-Z][a-z][A-Z]{1,7}|[a-z][A-Z]{2,8})"
_LITERAL_WORDS = {"ALL", "AND", "ARE", "AT", "BE", "BY", "DO", "FOR", "GET", "IF", "IN", "IS", "MAY", "MUST", "NO",
                  "NOT", "OF", "ON", "OR", "OUT", "SEE", "SET", "STOP", "THE", "TO", "USE", "WITH", "YES"}
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
_CONNECTIVES = {"a", "an", "and", "for", "in", "of", "on", "the", "to"}
# Recognize a bounded expression once, in precedence order. The replacements are never scanned.
_SPANS = re.compile(
    r"(?<![\w.])(?:"
    rf"(?P<labeled_code>{_LABELED_NUMBER})|(?P<timestamp>{_ISO_TIMESTAMP.pattern})|(?P<date>{_DATE}|{_NAMED_DATE})|"
    rf"(?P<calendar_period>{_PERIOD})|(?P<time>{_TIME.pattern})|"
    rf"(?P<classification>\b(?i:class)\s+(?:{'|'.join(_ROMAN)}))|(?P<standard>{_STANDARD})|(?P<code>{_CODE})|"
    rf"(?P<version>\b(?i:version)\s+v?\d+(?:\.\d+)+)|"
    rf"(?P<ratio>[+\-\u2212]?\d+\s*[:/]\s*\d+)(?P<ratio_unit>\s*{_UNIT})?|(?P<quantity>{_QUANTITY.pattern})|"
    rf"(?P<acronym>{_TOKEN})"
    r")(?![\w]|\.\d|,\d)"
)


@dataclass(frozen=True)
class Definition:
    token: str
    phrase: str
    start: int
    end: int


def _words(text: str) -> list[re.Match[str]]:
    return list(re.finditer(r"[^\W\d_]+(?:-[^\W\d_]+)*", text))


def _plausible(token: str, phrase: str) -> bool:
    words = re.findall(r"[^\W\d_]+", phrase)
    if len(words) < 2 or token.casefold() == phrase.casefold() or not token.isalpha():
        return False
    all_initials = "".join(word[0] for word in words).casefold()
    key_initials = "".join(word[0] for word in words if word.casefold() not in _CONNECTIVES).casefold()
    return token.casefold() in (all_initials, key_initials)


def _definitions(text: str, acronyms: Iterable[re.Match[str]]) -> Iterable[Definition]:
    for match in acronyms:
        token = match["acronym"]
        before = text[max(0, match.start() - 160):match.start()]
        after = text[match.end():match.end() + 160]
        if (lead := re.search(r"(?P<open>\(\s*|,\s+(?i:or)\s+)$", before)) and (
            not lead["open"].startswith("(") or re.match(r"\s*\)", after)
        ):
            phrase_text = before[:lead.start()].rstrip()
            words = _words(re.split(r"[.!?;:()\n]", phrase_text)[-1])
            tail = re.split(r"[.!?;:()\n]", phrase_text)[-1]
            for word in reversed(words[-12:]):
                phrase = tail[word.start():].strip()
                if _plausible(token, phrase):
                    yield Definition(token, phrase, match.start(), match.end())
                    break
        else:
            right = re.match(r"\s*\(([^()\n]+)\)", after)
            if right and _plausible(token, right[1]):
                yield Definition(token, right[1].strip(), match.start(), match.end())
            elif right := re.match(r"\s+(?i:stands for)\s+([^.!?;:()\n]+)", after):
                for word in _words(right[1])[:12]:
                    phrase = right[1][:word.end()].strip()
                    if _plausible(token, phrase):
                        yield Definition(token, phrase, match.start(), match.end())
                        break


def _index(texts: Iterable[str]) -> dict[str, frozenset[str]]:
    values: dict[str, set[str]] = defaultdict(set)
    for text in texts:
        for item in _definitions(text, (match for match in _SPANS.finditer(text) if match["acronym"])):
            values[item.token].add(item.phrase.casefold())
    return {key: frozenset(phrases) for key, phrases in values.items()}


@dataclass(frozen=True)
class SpeechContext:
    locale: str | None = None
    local: dict[str, frozenset[str]] | None = None
    presentation: dict[str, frozenset[str]] | None = None
    introduced: frozenset[str] = frozenset()

    def for_script(self, text: str) -> SpeechContext:
        acronyms = [match for match in _SPANS.finditer(text) if match["acronym"]]
        introduced = self.introduced | _introduced_terms(text, self, acronyms)
        return SpeechContext(self.locale, self.local, self.presentation, introduced)


def _introduced_terms(text: str, context: SpeechContext, acronyms: list[re.Match[str]]) -> frozenset[str]:
    terms = {item.token for item in _definitions(text, acronyms)}
    folded = text.casefold()
    seen: set[str] = set()
    for match in acronyms:
        token = match["acronym"]
        phrases = (context.local or {}).get(token) or (context.presentation or {}).get(token, ())
        if token in seen or any(phrase in folded for phrase in phrases):
            terms.add(token)
        seen.add(token)
    return frozenset(terms)


def build_speech_contexts(slides: dict[int, list[str]], locale: str | None = None,
                          descriptions: dict[int, str] | None = None) -> dict[int, SpeechContext]:
    local = {number: _index(lines) for number, lines in slides.items()}
    deck: dict[str, set[str]] = defaultdict(set)
    for definitions in local.values():
        for token, phrases in definitions.items():
            deck[token].update(phrases)
    shared = {token: frozenset(phrases) for token, phrases in deck.items()}
    for number, description in (descriptions or {}).items():
        if number in local:
            for token, phrases in _index((description,)).items():
                local[number][token] = local[number].get(token, frozenset()) | phrases
    return {number: SpeechContext(locale, definitions, shared) for number, definitions in local.items()}


def _letters(value: str) -> str:
    return " ".join(_DIGITS[int(char)] if char.isdecimal() else char.upper() for char in value)


def _integer(value: int) -> str:
    if value < 20:
        return _SMALL[value]
    if value < 100:
        tens, rest = divmod(value, 10)
        return _TENS[tens] + (f"-{_SMALL[rest]}" if rest else "")
    if value < 1000:
        hundreds, rest = divmod(value, 100)
        return f"{_SMALL[hundreds]} hundred" + (f" {_integer(rest)}" if rest else "")
    parts = []
    for scale in _SCALES:
        value, group = divmod(value, 1000)
        if group:
            parts.append(f"{_integer(group)} {scale}".rstrip())
        if not value:
            break
    return " ".join(reversed(parts))


def _number(raw: str) -> str:
    raw = raw.replace("\u2212", "-").replace(",", "")
    if "e" in raw.casefold():
        base, exponent = raw.casefold().split("e")
        return f"{_number(base)} times ten to the power of {_number(exponent)}"
    sign = {"-": "minus ", "+": "plus "}.get(raw[:1], "")
    whole, point, decimal = raw.lstrip("+-").partition(".")
    spoken = _integer(int(whole or "0")) if len(whole) <= 21 else _letters(whole)
    return sign + spoken + (f" point {_letters(decimal)}" if point else "")


def _year(value: int) -> str:
    first, last = divmod(value, 100)
    if 1100 <= value <= 1999 or 2010 <= value <= 2099:
        return f"{_integer(first)} {'hundred' if last == 0 else 'oh ' + _integer(last) if last < 10 else _integer(last)}"
    return _integer(value)


def _ordinal(value: int) -> str:
    prefix, split, word = _integer(value).rpartition("-")
    return prefix + split + _ORDINALS.get(word, word + "th")


def _unit(raw: str, value: str) -> str:
    raw = "".join(raw.split())
    if raw.startswith("%"):
        basis = {"v/v": "volume per volume", "w/v": "weight per volume", "w/w": "weight per weight", "v/w": "volume per weight"}
        return "percent" + (" " + basis[raw[1:]] if raw[1:] else "")
    primary, slash, denominator = raw.partition("/")
    unit = _UNITS[primary]
    if Decimal(value.replace(",", "").replace("\u2212", "-")).copy_abs() != 1 and unit not in {"P S I", "R P M", "hertz", "kilohertz", "megahertz"}:
        head, sep, tail = unit.partition(" ") if unit.startswith("degree ") else ("", "", unit)
        unit = head + "s" + sep + tail if head else unit + "s"
    return unit + (" per " + _UNITS[denominator] if slash else "")


def _speak_quantity(match: re.Match[str]) -> tuple[str, str]:
    left_unit, right_unit = (match[key].strip() if match[key] else "" for key in ("unit", "end_unit"))
    currency, end_currency = match["currency"], match["end_currency"]
    value, end_value, join = match["value"], match["end_value"], match["join"]
    words = []
    if comparison := match["comparison"]:
        words.append(_COMPARISONS.get(comparison, " ".join(comparison.lower().split())))
    words.append(_number(value))
    if left_unit:
        words.append(_unit(left_unit, value))
    # A trailing unit applies to the whole expression. A leading currency applies to both bounds.
    if currency and (not join or end_currency or left_unit or right_unit):
        words.append(_currency_unit(currency, value))
    if join:
        words.extend(("plus or minus" if join in {"\u00b1", "+/-"} else "to", _number(end_value)))
        if right_unit:
            words.append(_unit(right_unit, end_value))
        if end_currency or (currency and not left_unit and not right_unit):
            words.append(_currency_unit(end_currency or currency, end_value))
    category = "currency" if currency or end_currency else "unit" if left_unit or right_unit else "number"
    return " ".join(words), category


def _currency_unit(currency: str, value: str) -> str:
    unit = _CURRENCIES[currency]
    return unit if Decimal(value.replace(",", "").replace("\u2212", "-")).copy_abs() == 1 else unit + "s"


def _clock(value: str) -> str:
    hour, separator, minute = value.partition(":")
    words = _integer(int(hour))
    if separator and minute != "00":
        words += (" oh " if int(minute) < 10 else " ") + _integer(int(minute))
    elif separator:
        words += " o'clock"
    return words


def _speak_time(match: re.Match[str]) -> str:
    def period(value: str) -> str:
        return _letters(re.sub(r"[^a-z]", "", value, flags=re.I))

    words = []
    if start := match["start"]:
        words.append(_clock(start))
        if match["start_period"]:
            words.append(period(match["start_period"]))
        words.append("to")
    words.extend((_clock(match["end"]), period(match["period"])))
    if zone := match["zone"]:
        letters, sign, offset = re.fullmatch(r"([A-Z]+)([+-]?)([\d:]*)", zone).groups()
        words.append(_letters(letters))
        if offset:
            hour, separator, minute = offset.partition(":")
            words.extend(("minus" if sign == "-" else "plus", _number(hour)))
            if separator:
                words.append(_number(minute))
    return " ".join(words)


def _speak_timestamp(match: re.Match[str]) -> str:
    day, _ = _speak_date(match["day"], None)
    words = [day, "at", _clock(match["clock"])]
    if seconds := match["seconds"]:
        words.extend(("and", _number(seconds + (match["fraction"] or "")), "seconds"))
    if zone := match["timestamp_zone"]:
        if zone == "Z":
            words.append("U T C")
        else:
            digits = zone[1:].replace(":", "")
            words.extend(("plus" if zone[0] == "+" else "minus", _number(digits[:2]), "hours", _number(digits[2:]), "minutes"))
    return " ".join(words)


def _speak_date(raw: str, locale: str | None) -> tuple[str, str]:
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        year, month, day = map(int, raw.split("-"))
    elif first := re.match(rf"(\d{{1,2}})\s+({_MONTH})\s+(\d{{4}})$", raw):
        day, name, year = first.groups()
        month = next(i for i, label in enumerate(_MONTHS, 1) if label.casefold() == name.casefold())
        if _valid_date(int(year), month, int(day)):
            return f"{_ordinal(int(day))} of {name.capitalize()}, {_year(int(year))}", "named calendar date"
        return raw, "unresolved calendar date"
    elif first := re.match(rf"({_MONTH})(?:\s+(\d{{1,2}}),?)?\s+(\d{{4}})$", raw):
        name, day, year = first.groups()
        if day is None:
            return f"{name.capitalize()} {_year(int(year))}", "month and year"
        month = next(i for i, label in enumerate(_MONTHS, 1) if label.casefold() == name.casefold())
        day, year = int(day), int(year)
    else:
        a, b, c = re.split(r"[/.-]", raw)
        if len(c) != 4 or not locale:
            return _spell_date_digits(raw), "numeric date order preserved"
        month, day = map(int, (a, b) if locale == "en-US" else (b, a))
        year = int(c)
    if not _valid_date(year, month, day):
        return _spell_date_digits(raw), "invalid calendar date kept in original order"
    return f"{_MONTHS[month - 1]} {_ordinal(day)}, {_year(year)}", "calendar date"


def _valid_date(year: int, month: int, day: int) -> bool:
    try:
        date(year, month, day)
        return True
    except ValueError:
        return False


def _spell_date_digits(raw: str) -> str:
    separators = {"/": "slash", "-": "dash", ".": "dot"}
    return " ".join(_letters(part) if part.isdecimal() else separators[part] for part in re.findall(r"\d+|[/.-]", raw))


def _speak_acronym(raw: str, text: str, position: int, context: SpeechContext,
                   introduced: frozenset[str]) -> tuple[str, str] | None:
    if raw in _LITERAL_WORDS:
        return None
    before, after = text[max(0, position - 80):position], text[position + len(raw):position + len(raw) + 80]
    if raw == "IT" and not re.match(r"\s+(?:department|team|systems?|support|services?|security|infrastructure)\b", after, re.I):
        return None
    if raw == "US" and not re.match(r"\s+(?:sales|market|office|operations|customers|dollars|team)\b", after, re.I):
        return None
    local = (context.local or {}).get(raw, frozenset())
    candidates = local or (context.presentation or {}).get(raw, frozenset())
    if raw in introduced or raw in context.introduced:
        return _letters(raw), "initials retain terminology already introduced"
    if len(candidates) == 1:
        phrase = next(iter(candidates))
        return phrase, "explicit slide definition" if local else "unambiguous presentation definition"
    if not candidates and len(raw) >= 4 and re.search(r"[AEIOU]", raw):
        clause = re.split(r"[.!?;\n]", before)[-1] + raw + re.split(r"[.!?;\n]", after, maxsplit=1)[0]
        # Uppercase can be typography, including in prohibitions. Preserve ordinary-looking words.
        if clause.isupper() and (len(_words(clause)) > 1 or len(raw) >= 5):
            return None
    return _letters(raw), "initials preserve unresolved or conflicting terminology"


def _authorized_entries(text: str, context: SpeechContext) -> Iterable[PronunciationEntry]:
    spans = list(_SPANS.finditer(text))
    introduced = _introduced_terms(text, context, [match for match in spans if match["acronym"]])
    for match in spans:
        raw = match[0]
        category, reason = "number", "ordered numeric expression"
        if match["labeled_code"]:
            label = re.sub(r"\b(?:ID|SKU)\b", lambda item: _letters(item[0]), match["code_label"])
            digits = ", ".join(_letters(part) for part in match["code_number"].split("-"))
            join = ": " if ":" in match["separator"] else " number " if "#" in match["separator"] else " "
            spoken, category, reason = f"{label}{join}{digits}", "identifier", "explicit identifier label"
        elif match["timestamp"]:
            spoken, category, reason = _speak_timestamp(match), "date", "ISO timestamp and time-zone offset"
        elif match["date"]:
            spoken, reason = _speak_date(raw, context.locale)
            category = "date"
        elif match["calendar_period"]:
            years = " to ".join(_year(int(year)) for year in re.findall(r"\d{4}", raw))
            spoken = f"quarter {_number(raw[1])}, {years}" if raw.startswith("Q") else f"fiscal year {years}"
            category, reason = "date", "calendar quarter or fiscal-year notation"
        elif match["time"]:
            spoken, category, reason = _speak_time(_TIME.fullmatch(raw)), "time", "clock expression with time suffix"
            if raw.endswith(".") and not re.match(r"\s+[a-z]", text[match.end():]):
                spoken += "."
        elif match["classification"]:
            label, roman = raw.split()
            spoken, category, reason = f"{label} {_integer(_ROMAN[roman])}", "identifier", "Roman numeral in explicit classification"
        elif match["code"] or match["standard"]:
            parts = re.split(r"[-:/\s]+", raw)
            if match["code"] and not any(part.isdecimal() or any(ch.isdigit() for ch in part) for part in parts):
                continue
            spoken, category, reason = ", ".join(map(_letters, parts)), "identifier", "protected identifier components"
        elif match["version"]:
            text_part, value = raw.split()
            components = value.lstrip("v").split(".")
            version = " point ".join(_letters(part) if len(part) > 1 and part.startswith("0") else _number(part)
                                     for part in components)
            spoken, category, reason = f"{text_part} {version}", "identifier", "explicit version components"
        elif match["ratio"]:
            pair = match["ratio"]
            left, right = re.split(r"\s*[:/]\s*", pair)
            if ":" in pair and not match["ratio_unit"] and re.fullmatch(_COLON_CLOCK, pair) and re.search(
                r"\b(?:at|from|before|until|after)\s*$", text[max(0, match.start() - 30):match.start()], re.I,
            ):
                spoken, category, reason = _clock(pair), "time", "24-hour clock in explicit time context"
            else:
                fraction = "/" in pair
                spoken = f"{_number(left)} {'over' if fraction else 'to'} {_number(right)}"
                reason = "ordered fraction" if fraction else "ordered ratio"
                if match["ratio_unit"]:
                    spoken = f"{spoken}, {_unit(match['ratio_unit'], right)}"
                    category = "unit"
        elif match["quantity"]:
            try:
                spoken, category = _speak_quantity(match)
            except ArithmeticError:
                # Extremely large exponents remain literal rather than dropping operands or units.
                continue
        else:
            choice = _speak_acronym(raw, text, match.start(), context, introduced)
            if choice is None:
                continue
            spoken, reason = choice
            category = "acronym"
        if spoken != raw:
            yield PronunciationEntry(token=raw, spoken_form=spoken, category=category, reason=reason,
                                     start=match.start(), end=match.end(), verified=True)


def _render(raw: str, entries: Iterable[PronunciationEntry]) -> str:
    parts, cursor = [], 0
    for entry in entries:
        start, end = entry.start, entry.end
        if start is None or end is None or not cursor <= start < end <= len(raw) or raw[start:end] != entry.token:
            raise ValueError("Pronunciation trace does not match the original script spans.")
        parts.extend((raw[cursor:start], entry.spoken_form))
        cursor = end
    parts.append(raw[cursor:])
    return " ".join("".join(parts).split())


def verify_spoken_script(raw: str, spoken: str, entries: Iterable[PronunciationEntry],
                         context: SpeechContext = SpeechContext()) -> bool:
    """Check every occurrence against the original expression, authorized rendering and context."""
    records = list(entries)
    if records != list(_authorized_entries(raw, context)):
        return False
    return _render(raw, records) == spoken


def normalize_for_tts(raw: str, context: SpeechContext = SpeechContext()) -> tuple[str, list[PronunciationEntry]]:
    entries = list(_authorized_entries(raw, context))
    return _render(raw, entries), entries
