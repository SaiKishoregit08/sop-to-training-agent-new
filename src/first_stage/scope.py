"""Optional scope for prompt generation: an outline of a parsed SOP, a suggested chapter split and a filter.

Nothing here reads a PDF or calls a model. The outline describes the parsed document. The filter keeps complete
statements of a validated Intermediate JSON package, so citations, IDs and approval stay unchanged.
"""
import re

from src.core.schemas import IntermediateJSONPackage
from src.first_stage.source_obligations import section_key
from src.ingestion.parser import ParsedSOPDocument

SMALL, LARGE = 3, 25  # lines of content: below SMALL a chapter joins its neighbour, a long procedure splits at LARGE
_APPENDED = re.compile(r"^(?:related\s+|reference\s+)?(?:references?|documents)\b", re.I)
_GROUPS = (
    ("Safety", re.compile(r"\b(?:safety|precautions?|hazards?|ppe|protective|warnings?)\b", re.I)),
    ("Introduction and responsibilities", re.compile(
        r"\b(?:purpose|scope|objectives?|introduction|background|definitions?|abbreviations?|glossary|terminology|"
        r"responsibilit\w+|roles?|references?)\b", re.I)),
    ("Deviations and records", re.compile(
        r"\b(?:records?|documentation|deviations?|exceptions?|excursions?|troubleshooting|non-?conformances?|"
        r"revision history|change history)\b", re.I)),
)


def _content_lines(text):
    return sum(1 for line in map(str.strip, text.splitlines())
               if line and not line.startswith(("#", "[Page ")) and not re.fullmatch(r"[|\s:-]+", line))


def outline(parsed: ParsedSOPDocument) -> dict:
    """List the pages and sections of a parsed SOP and suggest chapters of consecutive sections."""
    sections = []
    for chunk in parsed.chunks:
        if chunk.section_number.upper() == "FRONT_MATTER":
            continue
        lines = _content_lines(chunk.content_markdown)
        if sections and sections[-1]["number"] == chunk.section_number:  # a long section continues in another chunk
            sections[-1]["page_end"] = max(sections[-1]["page_end"], chunk.page_end)
            sections[-1]["lines"] += lines
            continue
        sections.append(dict(
            number=chunk.section_number, title=chunk.section_title.strip() or chunk.section_number,
            key=section_key(f"{chunk.section_number} {chunk.section_title}"), page_start=chunk.page_start,
            page_end=chunk.page_end, lines=lines, annexure=chunk.is_likely_annexure))
    total = parsed.quality_report.total_pages
    pages = [dict(page=page, sections=[row["title"] for row in sections if row["page_start"] <= page <= row["page_end"]])
             for page in range(1, total + 1)]
    return dict(pages=pages, sections=sections, chapters=_chapters(sections))


def _chapters(sections):
    groups = []  # [label or None, top-level number, sections]
    for row in sections:
        top = match[0] if (match := re.match(r"\d+", row["number"])) else row["number"]
        label = next((name for name, words in _GROUPS if words.search(row["title"])), None)
        if (row["annexure"] or _APPENDED.search(row["title"])) and groups:
            groups[-1][2].append(row)  # forms and reference lists stay with the chapter before them
        elif groups and (groups[-1][1] == top or (label and groups[-1][0] == label)):
            groups[-1][2].append(row)
        else:
            groups.append([label, top, [row]])
    parts = []
    for label, _, rows in groups:
        attached = [row for row in rows if row["annexure"] or _APPENDED.search(row["title"])]
        if label is None and len(rows) - len(attached) > 2 and sum(row["lines"] for row in rows) >= 2 * LARGE:
            pieces = [[]]
            for row in rows:  # split a long procedure at its subsections
                if sum(item["lines"] for item in pieces[-1]) >= LARGE and row not in attached:
                    pieces.append([])
                pieces[-1].append(row)
            head = rows[0]["title"]
            parts.extend((f"{head}: {piece[0]['title']}" if index else head, piece) for index, piece in enumerate(pieces))
        else:
            parts.append((label or rows[0]["title"], rows))
    merged = []
    for title, rows in parts:  # a few lines do not make a presentation
        if merged and sum(row["lines"] for row in rows) < SMALL:
            merged[-1][1].extend(rows)
        else:
            merged.append([title, list(rows)])
    if len(merged) > 1 and sum(row["lines"] for row in merged[0][1]) < SMALL:
        merged[1][1][:0] = merged.pop(0)[1]
    return [dict(title=title, sections=[row["key"] for row in rows],
                 pages=sorted({page for row in rows for page in range(row["page_start"], row["page_end"] + 1)}),
                 lines=sum(row["lines"] for row in rows)) for title, rows in merged]


def _pages(source):
    return range(source.page, (source.page_end or source.page) + 1)


def _scoped(package, keep):
    """Copy the package with the statements, forms and pictures that `keep` accepts."""
    modules = [module.model_copy(update={"requirements": [row for row in module.requirements if keep(row.source)]})
               for module in package.modules]
    used = {asset for module in modules for row in module.requirements for asset in row.visual_asset_ids}
    return package.model_copy(update={
        "modules": modules, "annexures": [row for row in package.annexures if keep(row.source)],
        "visual_asset_manifest": [row for row in package.visual_asset_manifest if row.asset_id in used or keep(row.source)]})


def select_pages(package: IntermediateJSONPackage, pages) -> IntermediateJSONPackage:
    """Keep every statement that stands on a chosen page, complete, including one that continues from or onto it."""
    chosen = set(pages)
    return _scoped(package, lambda source: any(page in chosen for page in _pages(source)))


def split_chapters(package: IntermediateJSONPackage, chapters) -> list[IntermediateJSONPackage]:
    """Give every statement to exactly one chapter: by its cited section, otherwise by its page."""
    def owner(source):
        key = section_key(source.section)
        by_section = next((index for index, chapter in enumerate(chapters) if key in chapter["sections"]), None)
        if by_section is not None:
            return by_section
        return min(range(len(chapters)), key=lambda index: min(
            (abs(page - source.page) for page in chapters[index]["pages"]), default=10**6))

    return [_scoped(package, lambda source, index=index: owner(source) == index) for index in range(len(chapters))]


def teachable(package: IntermediateJSONPackage, module_id=None) -> int:
    return sum(row.eligibility.include_in_ppt for module in package.modules for row in module.requirements
               if module_id in (None, module.module_id))
