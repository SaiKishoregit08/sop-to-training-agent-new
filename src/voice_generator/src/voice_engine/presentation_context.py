"""Index a presentation once for source-bound narration continuity."""

from __future__ import annotations

from collections import defaultdict
import re
from typing import TYPE_CHECKING

from ..core.schemas import StrictContractModel
from .contracts import PresenterSlideContext
from .speech_preparation import SpeechContext

if TYPE_CHECKING:
    from .presentation import PresentationSource


class DeckSection(StrictContractModel):
    name: str
    first_slide: int
    last_slide: int


class DeckSlide(StrictContractModel):
    slide_number: int
    title: str | None
    section: str | None
    roles: list[str]
    previously_introduced: list[str]


class PresentationContext(StrictContractModel):
    topic: str | None
    objective: str | None
    audience: str | None
    domain: str | None
    sections: list[DeckSection]
    slides: list[DeckSlide]
    concept_index: dict[str, list[int]]
    terminology: dict[str, str]
    references: list[int]


_TOPIC_STOP = {"about", "after", "before", "during", "each", "first", "from", "into", "lesson", "overview", "part",
               "section", "slide", "that", "their", "then", "this", "those", "through", "training", "using", "when",
               "where", "with", "work", "also", "always", "here", "must", "only", "should", "will", "would"}


def topic_terms(text: str) -> set[str]:
    return {word.removesuffix("s") if not word.endswith("ss") else word
            for word in re.findall(r"[a-z]{4,}", text.casefold()) if word not in _TOPIC_STOP}


def topic_summary(number: int, title: str | None) -> PresenterSlideContext | None:
    if not title or len(title.split()) > 14 or re.search(r"\d|[≤≥<>±]", title):
        return None
    return PresenterSlideContext(slide_number=number, topic=title, objective_hint=f"Explain {title[0].lower() + title[1:]}")


def _slide_roles(title: str | None, slide) -> list[str]:
    heading = title or ""
    roles = []
    patterns = {
        "reference": r"\b(?:references?|appendix|resources?|further reading)\b",
        "recap": r"\b(?:recap|summary|key takeaways)\b",
        "overview": r"\b(?:overview|agenda|contents|roadmap)\b",
        "scope": r"\b(?:scope|applicability|exclusions?)\b",
        "closing": r"^(?:thank you|closing|wrap-up)\b",
    }
    roles.extend(role for role, pattern in patterns.items() if re.search(pattern, heading, re.I))
    if slide.native_charts:
        roles.append("data")
    if slide.native_connections:
        roles.append("process")
    if slide.native_tables:
        roles.append("table")
    return roles


def build_presentation_context(source: PresentationSource, titles: list[str | None],
                               speech_contexts: dict[int, SpeechContext]) -> PresentationContext:
    """Use immutable source evidence. Each recognized concept is indexed on its own slide."""
    overview = {}
    concepts: dict[str, list[int]] = defaultdict(list)
    slides, sections, references = [], [], []
    current_section = None
    labels = {"objective": "objective", "learning objective": "objective", "audience": "audience",
              "intended audience": "audience", "domain": "domain", "subject area": "domain"}
    for index, (slide, title) in enumerate(zip(source.slides, titles, strict=True)):
        number = slide.slide_number
        section = slide.section_name or (title if re.search(r"\bsection header\b", slide.layout_name or "", re.I) else None)
        if section and (current_section is None or current_section.name != section):
            current_section = DeckSection(name=section, first_slide=number, last_slide=number)
            sections.append(current_section)
        elif current_section:
            current_section.last_slide = number
        roles = _slide_roles(title, slide)
        if index == 0:
            roles.insert(0, "opening")
            for evidence in slide.evidence:
                label, separator, value = evidence.text.partition(":")
                if separator and value.strip() and (key := labels.get(label.casefold().strip())):
                    overview.setdefault(key, value.strip())
        if "reference" in roles:
            references.append(number)
        title_terms = topic_terms(title or "")
        body_terms = set()
        for evidence in slide.evidence:
            label, separator, _ = evidence.text.partition(":")
            if evidence.kind == "text" and not (separator and label.casefold().strip() in labels):
                body_terms.update(topic_terms(evidence.text))
        terms = title_terms | body_terms
        earlier = sorted(term for term in title_terms if concepts.get(term))
        earlier.extend(sorted(term for term in body_terms - title_terms if concepts.get(term)))
        for term in sorted(terms):
            concepts[term].append(number)
        slides.append(DeckSlide(slide_number=number, title=title, section=current_section.name if current_section else None,
                                roles=roles, previously_introduced=earlier[:8]))
    glossary = next(iter(speech_contexts.values())).presentation if speech_contexts else {}
    return PresentationContext(
        topic=next((title for title in titles if title), None), objective=overview.get("objective"),
        audience=overview.get("audience"), domain=overview.get("domain"), sections=sections, slides=slides,
        references=references, concept_index=dict(concepts),
        terminology={token: next(iter(phrases)) for token, phrases in (glossary or {}).items() if len(phrases) == 1},
    )
