"""Opt-in visual composition of certified SOP teaching topics."""

from dataclasses import dataclass, replace
from hashlib import sha256
from io import BytesIO
import re

from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

from src.core.requirement_text import has_instruction
from src.first_stage.source_obligations import normalized_text
from src.ppt_builder import styles
from src.ppt_builder.layouts import line_count, line_height
from src.ppt_builder.rendering import _rectangle, _text
from src.ppt_builder.training_redesign import (
    LessonPage, REVIEW, _draw_rows, _sources,
)
from src.validation.traceability_gate import enforce_no_question_rule

LEFT, RIGHT = .60, 12.73
TOP, BOTTOM = 1.62, 6.76
WIDTH = RIGHT - LEFT
MIN_TYPE = 18
PROCESS = {"numbered_flow", "vertical_flow", "action_flow"}
CHECKLIST = {"inspection_board", "inspection_path"}
QUALIFIED = {"exception_gate", "exception_bands"}
PATTERNS = (
    ("procedure", PROCESS),
    ("failure_response", {"response_branch", "response_stack"}),
    ("inspection", CHECKLIST),
    ("technical_limit", {"scope_and_limit", "limit_then_action"}),
    ("rule_exception", QUALIFIED),
)


@dataclass(frozen=True)
class Node:
    key: str
    x: float
    y: float
    w: float
    h: float
    text: str = ""
    size: int = 18
    color: str = "INK"
    bold: bool = False
    shape: str = ""
    fill: str = ""
    highlights: tuple[str, ...] = ()


@dataclass(frozen=True)
class Link:
    origin: str
    target: str
    relationship: str


@dataclass(frozen=True)
class VisualLesson:
    page: LessonPage
    pattern: str
    nodes: tuple[Node, ...]
    links: tuple[Link, ...] = ()
    alternatives: tuple[str, ...] = ()


def _label(row):
    return re.sub(r"^\d+\.\s+", "", row.cells[0]).strip() if len(row.cells) == 2 else row.cells[0]


def _ordered(rows, page, requirements, headings):
    if page.kind != "procedure" or len(rows) < 2 or any(row.connector or len(row.cells) != 2 for row in rows):
        return False
    # A numbered activity with its own applicability is a different scope.
    # Its source ordinal remains visible, but the ordinal alone cannot link it.
    if any(re.match(r"^(?:for|if|when|whenever|unless)\b", row.cells[1], re.I) for row in rows):
        return False
    numbers, sections = [], set()
    for row in rows:
        if not row.source_ids:
            return False
        item = requirements[row.source_ids[0]]
        cue = headings.get(item.req_id, {})
        match = re.match(r"^(\d+)\.\s", cue.get("cue", ""))
        if (item.presentation != "step_sequence" or cue.get("kind") != "numbered_step"
                or not match or cue["cue"] != row.cells[0]):
            return False
        numbers.append(int(match[1]))
        sections.add(item.source.section)
    return len(sections) == 1 and numbers == list(range(numbers[0], numbers[0] + len(rows)))


def _terms(text):
    return {(re.sub(r"(ch|sh|ss|x|z)es$", r"\1", term) if re.search(r"(ch|sh|ss|x|z)es$", term)
             else term.removesuffix("s")).removesuffix("ed") for term in
            re.findall(r"\b[a-z]{4,}\b", normalized_text(text))
            if term not in {"this", "that", "only", "with", "from", "each", "must", "their", "under", "shall"}}


def qualified_pair(rows, requirements, headings):
    """Require an explicit exception label, a restrictive rule, and a shared source subject."""
    if len(rows) != 2 or any(row.connector or len(row.cells) != 2 or not row.source_ids for row in rows):
        return False
    normal, exception = rows
    a, b = (requirements[row.source_ids[0]] for row in rows)
    return bool(
        a.source.section == b.source.section
        and headings.get(b.req_id, {}).get("cue") == exception.cells[0]
        and re.search(r"\bexception\b", b.group_label, re.I)
        and re.search(r"\b(?:only|exempt|provided|unless)\b", b.statement, re.I)
        and re.search(r"\b(?:strictly|only|must|shall|never|prohibited)\b", a.statement, re.I)
        and len(_terms(a.statement) & _terms(b.statement)) >= 2
    )


def _text_height(text, width, size, bold=False):
    return line_count(text, width - .08, size, bold) * line_height(size) + .19


def _text_node(key, text, x, y, w, size, *, color="INK", bold=False, highlights=()):
    return Node(key, x, y, w, _text_height(text, w, size, bold), text, size, color,
                bold, highlights=highlights)


def _box(key, x, y, w, h, fill, shape="rectangle"):
    return Node(key, x, y, w, h, shape=shape, fill=fill)


def _tag(key, text, x, y, w, color):
    return Node(key, x, y, w, .32, text, 13, color, True)


def _fits(nodes):
    return bool(nodes) and all(
        LEFT - .01 <= n.x and n.x + n.w <= RIGHT + .01 and
        TOP - .01 <= n.y and n.y + n.h <= BOTTOM + .01
        for n in nodes
    )


def _row_text(row, cell, x, y, w, size, **style):
    return _text_node(f"{row.key}/cell/{cell}", row.cells[cell], x, y, w, size,
                      highlights=row.highlights if cell else (), **style)


def _process(page, pattern, size):
    rows = page.rows
    across = pattern == "numbered_flow"
    gap = .36
    width = (WIDTH - (len(rows) - 1) * gap) / len(rows) if across else WIDTH - 1.02
    if width < 2.90:
        return (), ()
    y = TOP + .32
    nodes, edges = [], []
    for i, row in enumerate(rows):
        x = LEFT + i * (width + gap) if across else LEFT + .86
        cue = _row_text(row, 0, x + .10, y + .20, width - .20, 19, color="NAVY", bold=True)
        body = _row_text(row, 1, x + .10, cue.y + cue.h + .09, width - .20, size)
        height = body.y + body.h - y + .14
        nodes.extend((_box(f"{row.key}/panel", x, y, width, height, "LIGHT"),
                      _box(f"{row.key}/rail", x, y, width, .06, "TEAL"), cue, body))
        if i:
            edges.append(Link(f"{rows[i-1].key}/panel", f"{row.key}/panel", "source_numbered_order"))
        if not across:
            y += height + gap
    if across:
        height = max(node.h for node in nodes if node.key.endswith("/panel"))
        nodes = [replace(node, h=height) if node.key.endswith("/panel") else node for node in nodes]
    return tuple(nodes), tuple(edges)


def _action_flow(page, size):
    row = page.rows[0]
    lines = row.cells[1].splitlines()
    gap = .34
    width = (WIDTH - (len(lines) - 1) * gap) / len(lines)
    y = TOP + .79
    cue = _row_text(row, 0, LEFT, TOP + .06, WIDTH, 19, color="NAVY", bold=True)
    nodes = [cue]
    edges = []
    blocks = []
    for i, line in enumerate(lines):
        x = LEFT + i * (width + gap)
        blocks.append(_text_node(f"{row.key}/action/{i}", line, x + .11, y + .53, width - .22,
                                 size, highlights=row.highlights))
    height = max(block.y + block.h - y for block in blocks) + .18
    for i, block in enumerate(blocks):
        x = LEFT + i * (width + gap)
        key = f"{row.key}/action panel/{i}"
        nodes.extend((_box(key, x, y, width, height, "LIGHT"),
                      _tag(f"{row.key}/number/{i}", f"ACTION {i + 1:02}", x + .11, y + .12, width - .22, "TEAL"),
                      block))
        if i:
            edges.append(Link(f"{row.key}/action panel/{i-1}", key, "certified_action_order"))
    return tuple(nodes), tuple(edges)


def _checklist(page, pattern, size):
    cols = 2 if pattern == "inspection_board" else 1
    w, y, nodes = (WIDTH - .32 * (cols - 1)) / cols, TOP + .12, []
    for start in range(0, len(page.rows), cols):
        feet = []
        for col, row in enumerate(page.rows[start:start + cols]):
            x = LEFT + col * (w + .32)
            cue = _row_text(row, 0, x + .48, y, w - .48, 19, color="NAVY", bold=True)
            body = _row_text(row, 1, cue.x, cue.y + cue.h, cue.w, size)
            nodes.extend((_box(f"{row.key}/check", x + .12, y + .11, .24, .24, "TEAL", "check"),
                          cue, body, _box(f"{row.key}/rule", x, body.y + body.h, w, .014, "RULE")))
            feet.append(body.y + body.h + .15)
        y = max(feet)
    return tuple(nodes), ()


def _decision(page, pattern, size):
    row = page.rows[0]
    stacked = pattern == "response_stack"
    left = WIDTH if stacked else 4.74
    right = WIDTH if stacked else WIDTH - left - .62
    x, y = LEFT, TOP + .15
    cue_label = "CHECKPOINT AND TRIGGER" if row.trigger_prefix else "TRIGGER"
    condition = _row_text(row, 0, x + .14, y + .43, left - .28, size, color="NAVY", bold=True)
    lh = .55 + condition.h
    rx, ry = (LEFT, y + lh + .39) if stacked else (x + left + .62, y)
    actions = []
    by = ry + .43
    for i, text in enumerate(row.cells[1].splitlines()):
        item = _text_node(f"{row.key}/response/{i}", text, rx + .17, by, right - .34,
                          size, highlights=row.highlights)
        actions.append(item)
        by += item.h + .03
    rh = by - ry + .11
    nodes = (
        _box(f"{row.key}/trigger", x, y, left, lh, "LIGHT"),
        _tag("trigger label", cue_label, x + .14, y + .08, left - .28, "TEAL"),
        condition,
        _box(f"{row.key}/response", rx, ry, right, rh, "AMBER"),
        _tag("response label", "REQUIRED ACTIONS", rx + .17, ry + .08, right - .34, "RED"),
        *actions,
    )
    return nodes, (Link(f"{row.key}/trigger", f"{row.key}/response", "certified_trigger_response"),)


def _limit(page, pattern, size):
    row = page.rows[0]
    stacked = pattern == "limit_then_action"
    lw = WIDTH if stacked else 4.34
    x, y = LEFT, TOP + .15
    hero = _text_node(f"{row.key}/threshold", row.scoped_value, x + .15, y + .87, lw - .30, 28,
                      color="WHITE", bold=True)
    left_h = hero.y + hero.h - y + .18
    rx, ry = (LEFT, y + left_h + .23) if stacked else (x + lw + .33, y)
    rw = WIDTH if stacked else WIDTH - lw - .33
    cue = _row_text(row, 0, rx + .11, ry + .16, rw - .22, 20, color="NAVY", bold=True)
    body = _row_text(row, 1, rx + .11, cue.y + cue.h + .08, rw - .22, size)
    return (
        _box("scope panel", x, y, lw, left_h, "TEAL"),
        _text_node("scope label", "LIMIT AND APPLICABILITY", x + .15, y + .14, lw - .30, 14,
                   color="WHITE", bold=True),
        hero, cue, body,
    ), ()


def _exception(page, pattern, size):
    if pattern == "exception_gate":
        normal, exception = page.rows
        parts = re.split(r"(?<=,)\s+(?=provided\b)", exception.cells[1], maxsplit=1, flags=re.I)
        if len(parts) != 2:
            return (), ()
        top = TOP + .09
        rule = _row_text(normal, 1, LEFT + .13, top + .43, WIDTH - .26, size)
        rule_h = rule.y + rule.h - top + .10
        bottom = rule.y + rule.h + .27
        scope_w = 7.31
        rx, rw = LEFT + scope_w + .24, WIDTH - scope_w - .24
        scope = _text_node(f"{exception.key}/cell/1", parts[0], LEFT + .12, bottom + .43, scope_w - .24,
                           size, highlights=exception.highlights)
        gate = _text_node(f"{exception.key}/qualification", parts[1], rx + .12, bottom + .43, rw - .24,
                          size, color="NAVY", bold=True)
        h = max(scope.h, gate.h) + .56
        if (not _fits((rule, scope, gate)) or bottom + h > BOTTOM):
            return (), ()
        return (
            _box("default rule panel", LEFT, top, WIDTH, rule_h, "LIGHT"),
            _tag(f"{normal.key}/cell/0", normal.cells[0], LEFT + .13, top + .08, WIDTH - .26, "TEAL"),
            rule,
            _box("exception scope panel", LEFT, bottom, scope_w, h, "AMBER"),
            _tag(f"{exception.key}/cell/0", exception.cells[0], LEFT + .12, bottom + .08, scope_w - .24, "RED"),
            scope,
            _box("qualification panel", rx, bottom, rw, h, "AMBER"),
            _tag("binding qualification", "ADDITIONAL QUALIFICATION", rx + .12, bottom + .08, rw - .24, "RED"),
            gate,
        ), ()
    nodes = []
    gap = .25
    x, y = LEFT, TOP + .13
    for i, row in enumerate(page.rows):
        w = WIDTH
        label = "NORMAL RULE" if i == 0 else "QUALIFIED EXCEPTION"
        color = "TEAL" if i == 0 else "RED"
        cue = _row_text(row, 0, x + .11, y + .43, w - .22, 19, color="NAVY", bold=True)
        body = _row_text(row, 1, x + .11, cue.y + cue.h + .06, w - .22, size)
        h = body.y + body.h - y + .14
        nodes.extend((_box(f"{row.key}/rule", x, y, w, h, "LIGHT" if i == 0 else "AMBER"),
                      _tag(f"{row.key}/rule type", label, x + .11, y + .08, w - .22, color), cue, body))
        y += h + gap
    return tuple(nodes), ()


def _topics_as_panels(page, pattern, size):
    cols = 2 if pattern in {"responsibility_map", "instruction_panels"} else 1
    nodes, y = [], TOP + .12
    width = (WIDTH - .30 * (cols - 1)) / cols
    for first in range(0, len(page.rows), cols):
        bottom = y
        for col, row in enumerate(page.rows[first:first + cols]):
            x = LEFT + col * (width + .30)
            cue = _row_text(row, 0, x + .08, y + .08, width - .16, 20, color="TEAL", bold=True)
            body = _row_text(row, 1, x + .08, cue.y + cue.h, width - .16, size)
            bottom = max(bottom, body.y + body.h)
            nodes.extend((_box(f"{row.key}/group rule", x, y, width, .025, "RULE"), cue, body))
        y = bottom + .10
    return tuple(nodes), ()


def _patterns(page, requirements, headings):
    rows = page.rows
    if page.asset_id:
        return ("source_artwork",)
    if page.kind in {"equipment_table", "parameter_table", "form_checks", "references"}:
        return ("exact_lookup",)
    if page.context or any(len(row.cells) != 2 for row in rows):
        return ()
    result = []
    if (page.kind == "procedure" and len(rows) == 1 and not rows[0].connector
            and 2 <= len(rows[0].cells[1].splitlines()) <= 4
            and rows[0].presentations[0] == "walkthrough" and rows[0].source_ids):
        result.append("action_flow")
    if _ordered(rows, page, requirements, headings):
        result.extend(("numbered_flow", "vertical_flow"))
    if len(rows) == 1 and rows[0].connector:
        result.extend(("response_branch", "response_stack"))
    if page.kind == "readiness" and all(row.cells[0] for row in rows):
        result.extend(("inspection_board", "inspection_path"))
    if len(rows) == 1 and rows[0].scoped_value:
        result.extend(("scope_and_limit", "limit_then_action"))
    if qualified_pair(rows, requirements, headings):
        result.extend(("exception_gate", "exception_bands"))
    if page.kind == "roles" and all(row.cells[0] for row in rows):
        result.append("responsibility_map")
    if len(rows) > 1:
        result.append("instruction_panels")
    result.append("reading_page")
    return tuple(result)


def choices(page, requirements, headings):
    """Enumerate physically eligible treatments from the learning content."""
    result = []
    for pattern in _patterns(page, requirements, headings):
        if pattern in {"source_artwork", "exact_lookup"}:
            result.append(VisualLesson(page, pattern, ()))
            continue
        # A known trigger must never take an ambiguous generic layout.
        if any(row.connector for row in page.rows) and pattern not in {"response_branch", "response_stack"}:
            continue
        family = (
            _process if pattern in PROCESS else _checklist if pattern in CHECKLIST else
            _decision if pattern in {"response_branch", "response_stack"} else
            _limit if pattern in {"scope_and_limit", "limit_then_action"} else
            _exception if pattern in QUALIFIED else _topics_as_panels
        )
        for size in (20, MIN_TYPE):
            nodes, links = _action_flow(page, size) if pattern == "action_flow" else family(page, pattern, size)
            if _fits(nodes):
                result.append(VisualLesson(page, pattern, nodes, links))
                break
    alternatives = tuple(candidate.pattern for candidate in result)
    return tuple(replace(candidate, alternatives=alternatives) for candidate in result)


def lesson_objective(page, requirements):
    rows = page.rows
    if not rows or page.kind not in {"procedure", "readiness", "control", "safety", "records"}:
        return page.objective
    focus = _label(rows[0])
    if not focus or focus == rows[0].cells[-1]:
        return page.objective
    task = {
        "procedure": "Carry out the actions for",
        "readiness": "Perform the readiness checks starting with",
        "control": "Apply the rule or response defined under",
        "safety": "Apply the precautions starting with",
        "records": "Follow the recording requirements starting with",
    }[page.kind]
    if rows[0].connector:
        focus = requirements[rows[0].source_ids[0]].group_label
        task = "Identify the trigger and carry out the response for"
    elif rows[0].scoped_value:
        task = "Apply the limit and required handling stated under"
    elif len(rows) == 2 and re.search(r"\bexception\b", _label(rows[-1]), re.I):
        task = "Determine when the documented exception applies to"
    objective = f'{task} “{focus}”.'
    return objective if line_count(objective, WIDTH - .30, 15, False) == 1 else page.objective


def _retitle(page, rows, *, part=None, requirements):
    if part is None:
        name = page.title
    else:
        name = " / ".join(filter(None, (_label(rows[0]), _label(rows[-1]) if len(rows) > 1 else "")))
        if len(name) > 86 or not name:
            title = re.sub(r" \(\d+/\d+\)$", "", page.title)
            name = f"{title} · {part}"
    if len(rows) == 1 and rows[0].connector:
        if rows[0].source_ids:
            name = requirements[rows[0].source_ids[0]].group_label
    elif len(rows) == 1 and rows[0].scoped_value:
        name = _label(rows[0]) or name
    lesson = replace(page, rows=tuple(rows), title=name)
    return replace(lesson, objective=lesson_objective(lesson, requirements))


def _topic_name(page):
    return re.sub(r" \(\d+/\d+\)$", "", page.title)


def preserve_shared_object(page, requirements):
    """Restore an intact clause if a legacy split leaves a bare verb after a semicolon."""
    rows = []
    for row in page.rows:
        if row.source_ids and len(row.cells) == 2 and not row.connector and any(
                re.search(r"[;:]\s*[A-Za-z-]+\.$", line)
                for line in row.cells[1].splitlines()[:-1]):
            req = requirements[row.source_ids[0]]
            extra = tuple(dict.fromkeys(value for value in (*req.verbatim_limits, *req.exceptions)
                                        if has_instruction(value) and value not in req.statement))
            row = replace(row, cells=(row.cells[0], "\n".join((req.statement, *extra))),
                          presentations=("exact_source",))
        rows.append(row)
    return replace(page, rows=tuple(rows))


def _topics(base):
    topics = []
    for page in base.pages:
        if (topics and not page.asset_id and not page.kind.endswith("_table") and page.kind not in {"references", "form_checks"}
                and (page.kind, page.headers, _topic_name(page)) ==
                (topics[-1].kind, topics[-1].headers, _topic_name(topics[-1])) and not page.context):
            previous = topics[-1]
            topics[-1] = replace(previous, title=_topic_name(previous), rows=(*previous.rows, *page.rows))
        else:
            topics.append(page)
    return topics


def _partition(page, requirements, headings):
    """Choose among compatible visual partitions without stranding a final step."""
    rows = page.rows
    # Preserve a full action diagram when a short run of three or more
    # certified actions would otherwise be compressed into a stage paragraph.
    action_topics = {
        row.key for row in rows if len(row.cells[-1].splitlines()) >= 3 and
        any(option.pattern == "action_flow" for option in choices(
            replace(page, rows=(row,)), requirements, headings))
    }
    candidates = {len(rows): (0, 0, ())}
    for start in range(len(rows) - 1, -1, -1):
        eligible = []
        for stop in range(start + 1, min(start + 5, len(rows)) + 1):
            if stop not in candidates:
                continue
            group = rows[start:stop]
            if len(group) != 1 and any(row.connector or row.scoped_value for row in group):
                continue
            if page.kind == "procedure" and len(group) > 1 and not _ordered(group, page, requirements, headings):
                continue
            visible = _retitle(page, group, part=None if len(group) == len(rows) else start + 1, requirements=requirements)
            for choice in choices(visible, requirements, headings):
                if choice.pattern in {"inspection_board", "inspection_path"} and len(group) < 2:
                    continue
                penalty, slides, existing = candidates[stop]
                prose = choice.pattern in {"reading_page", "instruction_panels"}
                compressed = sum(row.key in action_topics for row in group) if choice.pattern != "action_flow" else 0
                cost = penalty + (len(group) if prose else 0) + compressed
                eligible.append((cost, slides + 1, (choice, *existing)))
        if eligible:
            candidates[start] = min(eligible, key=lambda value: value[:2])
    if 0 not in candidates:
        raise ValueError(f"No legible source-bound treatment for {page.title}.")
    return candidates[0][2]


def compose_visual_lessons(base, requirements):
    result = []
    for original in _topics(base):
        page = preserve_shared_object(original, requirements)
        if page.asset_id or page.kind in {"equipment_table", "parameter_table", "form_checks", "references"}:
            result.extend(choices(page, requirements, base.headings)[:1])
            continue
        result.extend(_partition(page, requirements, base.headings))
    return tuple(result)


def _anchor(shape, site):
    if site in {"right", "left"}:
        return (shape.left + (shape.width if site == "right" else 0), shape.top + shape.height // 2)
    return (shape.left + shape.width // 2, shape.top + (shape.height if site == "bottom" else 0))


def _draw_connector(slide, edge, placed, *, horizontal):
    start, end = placed[edge.origin], placed[edge.target]
    begin_site, end_site = ("right", "left") if horizontal else ("bottom", "top")
    ax, ay = _anchor(start, begin_site)
    bx, by = _anchor(end, end_site)
    wire = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, ax, ay, bx, by)
    wire.name = f"Relationship {edge.relationship} {edge.origin} => {edge.target}"
    wire.begin_connect(start, 3 if horizontal else 2)
    wire.end_connect(end, 1 if horizontal else 0)
    wire.line.color.rgb = styles.RED if edge.relationship == "certified_trigger_response" else styles.TEAL
    wire.line.width = Pt(2.2)
    arrow = OxmlElement("a:tailEnd")
    arrow.set("type", "triangle")
    wire.line._get_or_add_ln().append(arrow)


def _body(slide, design):
    placed = {}
    for node in design.nodes:
        if node.shape == "check":
            shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(node.x), Inches(node.y), Inches(node.w), Inches(node.h))
            shape.fill.background()
            shape.line.color.rgb = styles.TEAL
            shape.line.width = Pt(1.55)
            shape.name = node.key
        elif node.shape:
            shape = _rectangle(slide, node.key, node.x, node.y, node.w, node.h, getattr(styles, node.fill))
        else:
            shape = _text(slide, node.key, node.x, node.y, node.w, node.h, node.text,
                          size=node.size, color=getattr(styles, node.color), bold=node.bold, highlights=node.highlights)
        placed[node.key] = shape
    for link in design.links:
        _draw_connector(slide, link, placed, horizontal=design.pattern in {"numbered_flow", "action_flow", "response_branch"})


def _chrome(slide, package, page, n, citation):
    info = package.document_metadata
    _text(slide, "Deck identity", LEFT, .04, WIDTH, .29, f"{info.sop_id}   /   REV {info.version}",
          size=11, color=styles.TEAL, bold=True)
    title = page.title
    font = next((p for p in (30, 27, 24, 21) if line_count(title, WIDTH - .32, p, True) == 1), 20)
    _text(slide, "Training title", LEFT, .41 if font != 20 else .35, WIDTH, .72, title,
          size=font, color=styles.NAVY, bold=True)
    _text(slide, "Learning objective", LEFT, 1.13, WIDTH, .39, page.objective, size=15)
    _rectangle(slide, "Page rule", LEFT, 1.55, WIDTH, .014, styles.RULE)
    _text(slide, "Visible citation", LEFT, 6.95, 9.30, .37, citation, size=11, color=styles.MUTED)
    _text(slide, "Review status", 10.05, 6.95, 2.68, .37, f"{REVIEW}  /  {n:02}", size=11, color=styles.RED, bold=True)


def render_lessons(entries):
    """Render certified native objects. Entries may reference separate SOPs for prototypes."""
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
    deck.core_properties.subject = REVIEW
    for i, (context, design) in enumerate(entries, 1):
        package, base, reqs, criterion, artwork = context
        page = design.page
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        citation = _sources(page, reqs, base.artwork_index, criterion)
        _chrome(slide, package, page, i, citation)
        if design.pattern == "source_artwork":
            item = base.artwork_index[page.asset_id]
            image = artwork[page.asset_id]
            if sha256(image).hexdigest() != item["sha256"]:
                raise ValueError("Source visual bytes differ from the certified inventory.")
            w, h = item["width"], item["height"]
            scale = min(11.90 / w, (BOTTOM - TOP - .15) / h)
            pic = slide.shapes.add_picture(BytesIO(image), Inches((13.333333 - w * scale) / 2), Inches(TOP),
                                           width=Inches(w * scale), height=Inches(h * scale))
            pic.name = f"Original artwork {page.asset_id}"
        elif design.pattern == "exact_lookup":
            _draw_rows(slide, page)
        else:
            _body(slide, design)
        refs = [REVIEW, f"Source PDF SHA-256 {package.document_metadata.source_sha256}", page.objective, citation]
        for row in ((*page.rows, page.context) if page.context else page.rows):
            for key in row.source_ids:
                location = reqs[key].source
                refs.extend((f"{key} {location.section} p. {location.page}–{location.page_end or location.page}", reqs[key].statement))
            if row.key in criterion:
                refs.append(criterion[row.key].citation)
        slide.notes_slide.notes_text_frame.text = "\n".join(refs)
        enforce_no_question_rule("\n".join(shape.text for shape in slide.shapes if shape.has_text_frame))
    result = BytesIO()
    deck.save(result)
    return result.getvalue()
