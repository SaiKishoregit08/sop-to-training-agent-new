"""Layout selection and physical pagination for editable PowerPoint slides."""

from dataclasses import dataclass, replace
from functools import lru_cache
from math import ceil
import os
from pathlib import Path
import re
from textwrap import wrap
from typing import Literal

from PIL import ImageFont

from src.core.schemas import RequirementItem
from src.ppt_builder.composition import Lesson, table_fields
from src.validation.traceability_gate import TraceabilityGateError

CONTENT_WIDTH = 12.13
BODY_TOP = 1.48
BODY_HEIGHT = 5.32
CELL_MARGIN = 0.13
FONT_SIZE = 16
ROW_GAP = 0.12
TABLE_HEADER_HEIGHT = 0.64
TRACK_WIDTH = 0.38
LayoutKind = Literal[
    "title", "scope", "standard", "checklist", "procedure", "flow", "table", "roles",
    "warning", "safety", "timeline", "visual", "decision",
]


@dataclass(frozen=True)
class Layout:
    label: str
    widths: tuple[float, ...] = (CONTENT_WIDTH,)
    headers: tuple[str, ...] = ()
    warning: bool = False
    kind: LayoutKind = "standard"
    font_size: int = FONT_SIZE
    gap: float = ROW_GAP
    max_rows: int = 5
    word_target: int | None = None


@dataclass(frozen=True)
class Row:
    cells: tuple[str, ...]
    audit: str = ""
    emphasis: bool = False
    font_size: int | None = None
    highlights: tuple[str, ...] = ()
    bullet_lines: tuple[int, ...] = ()


def row_word_count(row: Row) -> int:
    return sum(len(cell.split()) for cell in row.cells)


def select_layout(lesson: Lesson) -> Layout:
    kind = lesson.kind
    if kind.endswith("_table"):
        headers = tuple(header for header, _ in table_fields(lesson.entries[0].primary))
        if len(headers) == 2:
            return Layout("Technical specifications", (3.0, 6.98, 2.15),
                          (*headers, "Source"), kind="table")
        response = "Required response" if headers[-1].casefold() == "escalation trigger" else headers[-1]
        return Layout("Technical specifications", (2.60, 4.82, 2.70, 2.01),
                      (headers[0], "Criteria and conditions" if len(headers) > 3 else headers[1],
                       response, "Source"), kind="table", font_size=17)
    if kind == "decision":
        return Layout("Source decisions", (4.22, 5.76, 2.15),
                      ("Source condition / context", "Required response", "Source"), kind="decision")
    if kind in {"safety", "control"}:
        label = "Safety warnings and controls" if kind == "safety" else "Deviations and escalation"
        return Layout(label, warning=True, kind="safety" if kind == "safety" else "warning")
    if kind in {"roles", "definitions"}:
        headings = ("Role", "Responsibilities") if kind == "roles" else ("Term", "Definition")
        return Layout(lesson.title, (2.75, 9.38), headings, kind="roles")
    if kind in {"procedure", "readiness"}:
        if kind == "procedure" and _is_ordered_flow(tuple(entry.primary for entry in lesson.entries)):
            return Layout("Procedure flow", kind="flow", gap=0.26)
        label = "Procedure" if kind == "procedure" else "Readiness checklist"
        return Layout(label, (CONTENT_WIDTH - TRACK_WIDTH,), kind="procedure", gap=0.18)
    if all(entry.primary.presentation == "timeline_sla" for entry in lesson.entries):
        return Layout("Timing and intervals", (CONTENT_WIDTH - TRACK_WIDTH,), kind="timeline", gap=0.20)
    return Layout(lesson.title)


def _is_ordered_flow(requirements: tuple[RequirementItem, ...]) -> bool:
    if len(requirements) < 2 or any(req.presentation != "step_sequence" for req in requirements):
        return False
    keys = []
    for req in requirements:
        match = re.match(r"(?:Section\s+)?(\d+(?:\.\d+)*)\b", req.source.section, re.I)
        if match is None:
            return False
        order = re.search(r"-(\d+)$", req.req_id)
        if order is None:
            return False
        keys.append((req.source.page, tuple(map(int, match[1].split("."))), int(order[1])))
    section_families = {section[:2] for _, section, _ in keys}
    return len(section_families) == 1 and keys == sorted(keys)


@lru_cache(maxsize=16)
def _measure_font(size: int, bold: bool) -> ImageFont.FreeTypeFont | None:
    filename = "arialbd.ttf" if bold else "arial.ttf"
    paths = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename,
             Path("/usr/share/fonts/truetype/liberation2")
             / ("LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf")]
    for path in paths:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size * 4)
            except OSError:
                continue
    return None


@lru_cache(maxsize=4096)
def line_count(text: str, width: float, size: int, bold: bool = False) -> int:
    available = max(1.0, (width - 2 * CELL_MARGIN) * 72 * 4 * 0.93)
    font = _measure_font(size, bold)
    count = 0
    for paragraph in text.split("\n"):
        if not paragraph:
            count += 1
        elif font is None:
            count += max(1, len(wrap(paragraph, width=max(1, int(available / (4 * size * 0.78))))))
        else:
            line_width = 0.0
            count += 1
            for word in re.findall(r"\S+\s*|\s+", paragraph):
                measured = font.getlength(word)
                if line_width and line_width + measured > available:
                    count += 1
                    line_width = 0.0
                if measured > available:
                    wrapped = ceil(measured / available) - 1
                    count += wrapped
                    measured -= wrapped * available
                line_width += measured
    return count


def line_height(size: int) -> float:
    return (size + 4) / 72


def row_height(row: Row, layout: Layout) -> float:
    size = row.font_size or layout.font_size
    heights = []
    for index, (text, width) in enumerate(zip(row.cells, layout.widths, strict=True)):
        cell_size = 11 if layout.kind in {"table", "decision"} and index == len(row.cells) - 1 else size
        heights.append(sum(
            line_count(part, width - (0.22 if line in row.bullet_lines else 0), part_size, True)
            * line_height(part_size)
            for line, part in enumerate(text.split("\n"))
            for part_size in (11 if part.startswith("Source: ") else cell_size,)
        ))
    return max(heights) + 0.22


_SENTENCE_END = re.compile(
    r'(?<!\b[A-Z]\.)(?<!\b[A-Z][a-z]\.)(?<!\betc\.)(?<=[.!?]) +'
    r'(?!(?:If|Then|When|Unless|Otherwise|However|This|That|It|These|They|Only|For)\b)(?=[A-Z])'
)


def _whole_rows(row: Row, layout: Layout, capacity: float) -> list[Row]:
    if row_height(row, layout) <= capacity:
        return [row]
    # Structured fields and procedure steps carry their conditions as one block.
    if layout.headers or layout.warning or layout.kind in {"procedure", "flow", "title"}:
        raise TraceabilityGateError(f"One intact training block exceeds the slide area ({row.audit}).")
    text = row.cells[0]
    boundaries = [m.end() for m in _SENTENCE_END.finditer(text)] + [len(text)]
    pieces = []
    start = last_fit = 0
    for end in boundaries:
        candidate = replace(row, cells=(text[start:end],), emphasis=row.emphasis and start == 0)
        if row_height(candidate, layout) <= capacity:
            last_fit = end
            continue
        if last_fit == start:
            raise TraceabilityGateError(f"An intact source sentence exceeds the slide area ({row.audit}).")
        pieces.append(replace(row, cells=(text[start:last_fit],), emphasis=row.emphasis and start == 0))
        start = last_fit
        candidate = replace(row, cells=(text[start:end],), emphasis=False)
        if row_height(candidate, layout) > capacity:
            raise TraceabilityGateError(f"An intact source sentence exceeds the slide area ({row.audit}).")
        last_fit = end
    if start < len(text):
        pieces.append(replace(row, cells=(text[start:],), emphasis=row.emphasis and start == 0))
    return pieces


def paginate_rows(rows: list[Row], layout: Layout, *, first_page_reserve: float = 0,
                  first_page_rows: int = 0, first_page_words: int = 0, title_words: int = 0) -> list[list[Row]]:
    capacity = BODY_HEIGHT - (TABLE_HEADER_HEIGHT if layout.headers else 0)
    gap = 0 if layout.headers else layout.gap
    pages: list[list[Row]] = [[]]
    used = 0.0
    word_count = 0
    header_words = title_words + sum(len(header.split()) for header in layout.headers)
    for row in rows:
        for part in _whole_rows(row, layout, capacity):
            height = row_height(part, layout)
            first = len(pages) == 1
            room = capacity - (first_page_reserve if first else 0)
            cap = layout.max_rows - (first_page_rows if first else 0)
            words = row_word_count(part)
            over_target = layout.word_target is not None and (
                word_count + words + header_words + (first_page_words if first else 0) > layout.word_target
            )
            if pages[-1] and (used + gap + height > room or len(pages[-1]) >= cap or over_target):
                pages.append([])
                used = 0.0
                word_count = 0
            used += (gap if pages[-1] else 0) + height
            word_count += words
            pages[-1].append(part)
    if len(pages) > 1 and len(pages[-1]) == 1 and len(pages[-2]) >= 3:
        candidate = [pages[-2][-1], *pages[-1]]
        fits_words = layout.word_target is None or (
            sum(row_word_count(row) for row in candidate) + header_words <= layout.word_target
        )
        if fits_words and sum(row_height(row, layout) for row in candidate) + gap <= capacity:
            pages[-2].pop()
            pages[-1] = candidate
    return pages
