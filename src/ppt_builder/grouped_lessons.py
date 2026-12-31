"""Plan source-certified teaching groups before assigning slides."""

from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import re

from pptx import Presentation
from pptx.util import Inches

from src.ppt_builder import styles
from src.ppt_builder.training_redesign import LessonPage, REVIEW, _draw_rows, _height, _sources, _topic
from src.ppt_builder.visual_lessons import (
    BOTTOM, LEFT, TOP, WIDTH, Link, VisualLesson, _body, _box, _chrome, _label, _tag,
    _ordered, _text_node, _topics, _topic_name, choices, lesson_objective, preserve_shared_object, qualified_pair,
)


LOOKUP = {"equipment_table", "parameter_table", "references", "form_checks"}
STOP = re.compile(r"\b(?:for|before|after|while|when|using|with|without|under|within|into|onto|from|is|are|has|have|must|and|or)\b", re.I)
BRIEF = (
    (r"\bprior to\b", "before"),
    (r"\bconducted in\b", "in"),
    (r"\bsubsequent to\b", "after"),
    (r"\bat the time of\b", "during"),
    (r"\bin cases where\b", "if"),
)


@dataclass(frozen=True)
class TeachingBlock:
    page: LessonPage
    treatment: str


@dataclass(frozen=True)
class GroupedLesson:
    page: LessonPage
    blocks: tuple[TeachingBlock, ...]
    visuals: tuple[VisualLesson, ...] = ()
    native_lookup: bool = False


def teaching_text(text, req):
    """Offer only bounded connective changes, with lexical source protection."""
    if not req:
        return text
    result = text
    for pattern, replacement in BRIEF:
        result = re.sub(pattern, replacement, result, flags=re.I)
    if any(value in text and value not in result for value in (*req.verbatim_limits, *req.exceptions)):
        return text
    return result


def action_lead(text):
    """Use the actual action's opening words as its label and show the remainder."""
    start = (match.end() if (match := re.match(r"^(?:On|Before|After|When|If|For)\b[^,]+,\s+", text, re.I)) else 0)
    boundary = re.compile(r"[.,;:!?()]|\s(?:[<>≤≥±]?\s*\d)").search(text, start)
    stop = STOP.search(text, max(start, 1))
    end = min((match.start() for match in (boundary, stop) if match), default=len(text))
    prefix = text[:end].strip()
    words = list(re.finditer(r"\S+", prefix))
    if not words or end == len(text) and len(words) <= 5:
        return text, ""
    if len(words) == 1:
        return prefix, text[len(prefix):].strip()
    selected = min(max(5, len(text[:start].split()) + 3), len(words))
    head = prefix[:words[selected - 1].end()]
    if head.endswith((" a", " an", " the")):
        head = head.rsplit(" ", 1)[0]
    return head, text[len(head):].strip()


def _norm(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def _aliases(text):
    return [f" {_norm(part)} " for part in re.split(r"[()]", text)
            if len(_norm(part)) >= 4 or re.fullmatch(r"[A-Z]{3}", part.strip())]


def _definitions(pages, requirements):
    """Embeds an exact glossary term at the strongest matching teaching topic."""
    candidates, remaining = {}, []
    for page in pages:
        if page.kind != "references":
            continue
        for row in page.rows:
            if len(row.cells) != 2 or not row.source_ids:
                remaining.append(row)
                continue
            req = requirements[row.source_ids[0]]
            if not re.search(r"\b(?:definitions?|glossary|abbreviations?)\b", req.source.section, re.I):
                remaining.append(row)
                continue
            terms = _aliases(row.cells[0])
            ranked = []
            for i, target in enumerate(pages):
                if target.kind not in {"procedure", "readiness", "safety", "control", "records"}:
                    continue
                block = " ".join([target.title, *(item.group_label for r in target.rows
                                                  for key in r.source_ids if (item := requirements.get(key)))])
                body = " ".join(rowtext for r in target.rows for rowtext in r.cells)
                scores = [len(term) * (3 if term in f" {_norm(block)} " else 1)
                          for term in terms if term in f" {_norm(block + ' ' + body)} "]
                if scores:
                    ranked.append((max(scores), i))
            if ranked:
                _, owner = max(ranked, key=lambda pair: (pair[0], -pair[1]))
                candidates.setdefault(owner, []).append(row)
            else:
                remaining.append(row)
    return candidates, remaining


def _blocks(page, reqs, headings):
    """Keep conditional responses, qualified rules and scoped limits intact."""
    rows = page.rows
    i = 0
    while i < len(rows):
        row = rows[i]
        single = replace(page, rows=(row,), context=None)
        if row.connector:
            block = TeachingBlock(single, "response_branch")
        elif row.scoped_value:
            block = TeachingBlock(single, "scoped_limit")
        elif qualified_pair(rows[i:i+2], reqs, headings):
            block = TeachingBlock(replace(single, rows=rows[i:i+2]), "qualified_rule")
        elif page.kind == "procedure" and any(c.pattern == "action_flow" for c in choices(single, reqs, headings)):
            block = TeachingBlock(single, "action_flow")
        elif page.kind == "readiness":
            block = TeachingBlock(single, "check")
        else:
            block = TeachingBlock(single, "stage" if page.kind == "procedure" else "text")
        yield block
        i += len(block.page.rows)


def _node(key, text, x, y, w, size, *, bold=False, color="INK", highlights=()):
    return _text_node(key, text, x, y, w, size, bold=bold, color=color, highlights=highlights)


def _body_text(row, reqs):
    return teaching_text(row.cells[-1], reqs.get(row.source_ids[0]) if row.source_ids else None)


def _plain(block, nouns, x, y, w, size):
    row = block.page.rows[0]
    indent = .36 if block.treatment == "check" else .05
    cue = _node(f"{row.key}/cell/0", row.cells[0], x + indent, y, w - indent, 17, bold=True, color="TEAL")
    body = _node(f"{row.key}/cell/1", _body_text(row, nouns), cue.x, cue.y + cue.h - .018, cue.w, size,
                 highlights=row.highlights)
    marker = (_box(f"{row.key}/check", x + .04, y + .12, .18, .18, "TEAL", "check"),) if indent == .36 else ()
    return (*marker, cue, body), ()


def _flow(block, reqs, x, y, w, size):
    row = block.page.rows[0]
    lines = _body_text(row, reqs).splitlines()
    gap = .25
    width = (w - gap * (len(lines) - 1)) / len(lines)
    if width < 2.3:
        return (), ()
    cue = _node(f"{row.key}/cell/0", row.cells[0], x, y, w, 17, bold=True, color="NAVY")
    top = cue.y + cue.h - .02
    actions, ends, links = [], [], []
    for i, line in enumerate(lines):
        lead, _ = action_lead(line)
        left = x + i * (width + gap)
        body = _node(f"{row.key}/action/{i}", line, left + .10, top + .075, width - .20, size,
                     highlights=(lead, *row.highlights))
        actions.append(body)
        ends.append(actions[-1].y + actions[-1].h)
        if i:
            links.append(Link(f"{row.key}/action panel/{i-1}", f"{row.key}/action panel/{i}", "certified_action_order"))
    panels = [_box(f"{row.key}/action panel/{i}", x+i*(width+gap), top, width, max(ends)-top+.04, "LIGHT")
              for i in range(len(lines))]
    return (cue, *panels, *actions), tuple(links)


def _response(block, reqs, x, y, w, size):
    row = block.page.rows[0]
    left = w * .42
    gap = .38
    right = w - left - gap
    condition = _node(f"{row.key}/cell/0", row.cells[0], x + .12, y + .40, left - .24, size, bold=True)
    rx = x + left + gap
    response = _node(f"{row.key}/cell/1", row.cells[1], rx + .12, y + .40, right - .24, size, highlights=row.highlights)
    height = max(condition.h, response.h) + .47
    nodes = (
        _box(f"{row.key}/trigger", x, y, left, height, "LIGHT"),
        _tag(f"{row.key}/trigger caption", "CHECKPOINT AND TRIGGER" if row.trigger_prefix else "TRIGGER",
             x + .12, y + .047, left - .24, "TEAL"),
        condition,
        _box(f"{row.key}/response", rx, y, right, height, "AMBER"),
        _tag(f"{row.key}/response caption", "REQUIRED RESPONSE", rx + .12, y + .047, right - .24, "RED"),
        response,
    )
    return nodes, (Link(f"{row.key}/trigger", f"{row.key}/response", "certified_trigger_response"),)


def _limit(block, reqs, x, y, w, size):
    row = block.page.rows[0]
    left = w * .34
    parts = re.fullmatch(r"(.+?\b(?:is|are) restricted to(?: a| an)?) " + re.escape(row.scoped_value) + r"(\.)\s+(.+)",
                         _body_text(row, reqs), flags=re.S)
    prefix = ()
    below = y + .09
    if parts:
        cap = _node(f"{row.key}/limit lead", parts[1], x + .12, below, left - .24, 15, color="WHITE")
        prefix = (cap,)
        below = cap.y + cap.h - .018
    hero = _node(f"{row.key}/threshold", row.scoped_value + (parts[2] if parts else ""), x + .12, below,
                 left - .24, 27, bold=True, color="WHITE")
    nodes, _ = _plain(block, reqs, x + left + .20, y, w - left - .20, size)
    if parts:
        body = nodes[-1]
        nodes = (*nodes[:-1], _node(body.key, parts[3], body.x, body.y, body.w, size, highlights=row.highlights))
    return (_box(f"{row.key}/scope", x, y, left, hero.y + hero.h - y + .08, "TEAL"), *prefix, hero, *nodes), ()


def _rule(block, reqs, x, y, w, size, companion=None):
    rule, exception = block.page.rows
    main_width = (w-.28)/2 if companion else w
    r_label = _node(f"{rule.key}/cell/0", rule.cells[0], x+.10, y+.075, main_width-.20, 16, bold=True, color="TEAL")
    r_body = _node(f"{rule.key}/cell/1", _body_text(rule, reqs), r_label.x, r_label.y+r_label.h-.018, r_label.w, size)
    rule_end = r_body.y+r_body.h+.06
    extra = _plain(companion, reqs, x, rule_end+.21, main_width, size)[0] if companion else ()
    left, top, span = (x+main_width+.28, y, main_width) if companion else (x, rule_end+.12, w)
    qualifier = re.split(r"(?<=,)\s+(?=provided\b)", _body_text(exception, reqs), maxsplit=1, flags=re.I)
    base, *gate = qualifier
    narrow = re.split(r"\s+(?=ONLY\s+for\b)", base, maxsplit=1)
    main = _node(f"{exception.key}/cell/0", exception.cells[0], left+.10, top+.075, span-.20, 16, bold=True, color="RED")
    body = _node(f"{exception.key}/cell/1", narrow[0], main.x, main.y+main.h-.018, main.w, size)
    nodes = [main, body]
    groups = ([("eligibility", "ELIGIBILITY", narrow[1])] if len(narrow) == 2 else []) + [
        ("qualification", "ADDITIONAL QUALIFICATION", item) for item in gate]
    if groups:
        floor = body.y + body.h + .07
        detail_width = span-.20 if companion else (span-.20-(len(groups)-1)*.27)/len(groups)
        for i, (key, label, text) in enumerate(groups):
            dx = 0 if companion else i*(detail_width+.27)
            cap = _tag(f"{exception.key}/{key} label", label, body.x+dx, floor, detail_width, "RED")
            detail = _node(f"{exception.key}/{key}", text, cap.x, cap.y+cap.h+.025, detail_width, size,
                           highlights=exception.highlights)
            nodes.extend((cap, detail))
            if companion:
                floor = detail.y+detail.h+.06
    primary = (
        _box(f"{rule.key}/normal", x, y, main_width, rule_end-y, "LIGHT"), r_label, r_body,
        _box(f"{exception.key}/exception", left, top, span, max(n.y+n.h for n in nodes)-top+.055, "AMBER"),
        *nodes,
    )
    return primary, extra


def _draw(block, reqs, x, y, w, size):
    draw = {"action_flow": _flow, "response_branch": _response, "scoped_limit": _limit}
    if block.treatment == "qualified_rule":
        return _rule(block, reqs, x, y, w, size)[0], ()
    return draw.get(block.treatment, _plain)(block, reqs, x, y, w, size)


def _bands(blocks, reqs, headings, pattern, size):
    columns = 2 if pattern != "linear" else 1
    y, visuals = TOP + .08, []
    cursor = 0
    while cursor < len(blocks):
        current = blocks[cursor]
        group = [current]
        compact = {"stage", "check", "text", "definition"}
        if columns == 2 and current.treatment in compact:
            limit = 3 if pattern == "check_grid" and current.treatment == "check" else 2
            for other in blocks[cursor+1:cursor+limit]:
                if other.treatment != current.treatment and other.treatment != "definition":
                    break
                group.append(other)
        width = (WIDTH - .28 * (len(group)-1)) / len(group)
        feet = []
        stage_page = replace(current.page, rows=tuple(row for block in group for row in block.page.rows))
        if all(item.treatment == "stage" for item in group) and _ordered(stage_page.rows, stage_page, reqs, headings):
            nodes = tuple(node for i, item in enumerate(group) for node in
                          _plain(item, reqs, LEFT+i*(width+.28)+.08, y+.04, width-.16, size)[0])
            height = max(node.y+node.h for node in nodes)-y+.08
            keys = [f"{row.key}/panel" for row in stage_page.rows]
            panels = tuple(_box(key, LEFT+i*(width+.28), y, width, height, "LIGHT") for i, key in enumerate(keys))
            links = tuple(Link(a, b, "source_numbered_order") for a, b in zip(keys, keys[1:]))
            visuals.append(VisualLesson(stage_page, "numbered_flow", (*panels, *nodes), links))
            y += height + .14
            cursor += len(group)
            continue
        for i, item in enumerate(group):
            x = LEFT + i*(width+.28)
            nodes, edges = _draw(item, reqs, x, y, width, size)
            if not nodes:
                return ()
            visuals.append(VisualLesson(item.page, item.treatment, nodes, edges))
            feet.extend(node.y+node.h for node in nodes)
        y = max(feet) + .14
        cursor += len(group)
    if y - .14 > BOTTOM:
        return ()
    return tuple(visuals)


def _simple_columns(blocks, reqs, size):
    """Balance related standalone checks or text across ordered reading columns."""
    if len(blocks) < 4 or any(b.treatment not in {"text", "definition", "check"} for b in blocks):
        return ()
    available = (WIDTH-.30)/2
    candidates = []
    for pivot in range(2,len(blocks)-1):
        panels, bottoms = [], []
        for col, members in enumerate((blocks[:pivot],blocks[pivot:])):
            y = TOP + .08
            for member in members:
                nodes, _ = _plain(member, reqs, LEFT+col*(available+.30), y, available, size)
                panels.append(VisualLesson(member.page, member.treatment, nodes))
                y = max(n.y+n.h for n in nodes) + .10
            bottoms.append(y-.10)
        if max(bottoms) <= BOTTOM:
            candidates.append((max(bottoms), tuple(panels)))
    return min(candidates, key=lambda item: item[0])[1] if candidates else ()


def _key_count(blocks):
    return len({key for item in blocks for row in item.page.rows for key in row.source_ids})


def _layout(page, blocks, reqs, headings):
    for size in (19, 18, 17):
        if len(blocks) == 2 and tuple(b.treatment for b in blocks) == ("stage", "qualified_rule"):
            step, policy = blocks
            nodes, extra = _rule(policy, reqs, LEFT, TOP+.08, WIDTH, size, step)
            if max(n.y+n.h for n in (*nodes,*extra)) <= BOTTOM:
                return GroupedLesson(page, blocks, (VisualLesson(step.page,"stage",extra),
                                                     VisualLesson(policy.page,"qualified_rule",nodes)))
        if panels := _simple_columns(blocks, reqs, size):
            return GroupedLesson(page, blocks, panels)
        for pattern in ("bands", "check_grid", "linear"):
            panels = _bands(blocks, reqs, headings, pattern, size)
            if panels:
                return GroupedLesson(page, blocks, panels)
    return None


def _retitle(page, blocks, reqs):
    rows = tuple(row for item in blocks for row in item.page.rows)
    binding = [item for item in blocks if item.treatment != "definition"]
    heading = _topic_name(page)
    if page.kind in {"procedure", "control", "safety", "records"}:
        first, last = binding[0], binding[-1]
        lead = _label(first.page.rows[0])
        if first.treatment == "response_branch":
            lead = first.page.title
        elif first.treatment == "qualified_rule":
            lead = _label(first.page.rows[-1])
        tail = _label(last.page.rows[-1]) if last.treatment not in {"response_branch", "qualified_rule"} else ""
        if lead and len(lead) <= 72:
            heading = lead if not tail or lead == tail or len(lead) + len(tail) > 70 else f"{lead} / {tail}"
    lesson = replace(page, title=heading, rows=rows, context=None)
    return replace(lesson, objective=lesson_objective(lesson, reqs))


def _paginate(page, blocks, reqs, headings):
    joined = {
        i for i in range(1, len(blocks))
        if page.kind == "procedure" and blocks[i].treatment in {"response_branch", "qualified_rule"}
        and blocks[i-1].treatment in {"stage", "action_flow"}
        and _layout(page, blocks[i-1:i+1], reqs, headings)
    }

    @lru_cache(maxsize=None)
    def search(start):
        if start == len(blocks):
            return (0, 0, 0, ())
        options = []
        for stop in range(start+1, len(blocks)+1):
            selected = blocks[start:stop]
            if _key_count(selected) > 5 or len(selected) > 5:
                break
            if selected[0].treatment == "definition" or stop in joined:
                continue
            lesson = _layout(_retitle(page, selected, reqs), selected, reqs, headings)
            if lesson is None or (tail := search(stop)) is None:
                continue
            single = _key_count(selected) == 1
            unused = round((BOTTOM - max(n.y+n.h for panel in lesson.visuals for n in panel.nodes))*100)
            options.append((tail[0]+single, tail[1]+1, tail[2]+unused**2, (lesson, *tail[3])))
        return min(options, key=lambda row: row[:3]) if options else None

    if (plan := search(0)) is None:
        raise ValueError(f"No readable grouped lesson for {page.title}.")
    result = plan[3]
    titles = [item.page.title for item in result]
    return tuple(replace(item, page=replace(item.page,
                         title=f"{item.page.title} ({titles[:i+1].count(item.page.title)}/{titles.count(item.page.title)})"))
                 if titles.count(item.page.title) > 1 else item for i, item in enumerate(result))


def _lookup_group(pages):
    initial = pages[0]
    rows = tuple(row for p in pages for row in p.rows)
    if initial.kind == "form_checks":
        return [GroupedLesson(p, (), native_lookup=True) for p in pages]
    remaining, results = rows, []
    while remaining:
        max_rows = min(5-int(not results and initial.context is not None), len(remaining))
        for count in range(max_rows, 0, -1):
            page = _topic(initial.kind, _topic_name(initial), initial.headers, remaining[:count],
                          initial.context if not results else None)
            covered = (*page.rows, page.context) if page.context else page.rows
            if sum(len(row.source_ids) for row in covered) <= 5 and _height(page) <= BOTTOM - TOP:
                results.append(GroupedLesson(page, (), native_lookup=True))
                remaining = remaining[count:]
                break
        else:
            raise ValueError(f"No readable technical lookup for {initial.title}.")
    return [replace(item, page=replace(item.page, title=f"{item.page.title} ({i}/{len(results)})"))
            for i, item in enumerate(results, 1)] if len(results) > 1 else results


def _same_lesson(previous, page, requirements):
    if previous.kind != page.kind or previous.asset_id or page.asset_id:
        return False
    if previous.kind in LOOKUP:
        return _topic_name(previous) == _topic_name(page) and previous.headers == page.headers
    if previous.kind in {"records", "control", "safety", "readiness"}:
        def family(p):
            key = p.rows[0].source_ids[0]
            section = re.match(r"^(\d+)(?:\.(\d+))?", requirements[key].source.section)
            return section.groups() if section else ()
        a, b = family(previous), family(page)
        return bool(a and b and (a == b or page.kind == "safety" and a[0] == b[0]))
    return False


def _related_policy(step, rule):
    """Require an exact shared subject phrase in both headings and in the exception."""
    stage = _norm(step.page.rows[0].cells[0]).split()
    exception = rule.page.rows[-1]
    cue = _norm(exception.cells[0]).split()
    shared = {" ".join(pair) for pair in zip(cue,cue[1:])} & {" ".join(pair) for pair in zip(stage,stage[1:])}
    return any(len(phrase.replace(" ","")) >= 10 and f" {phrase} " in f" {_norm(exception.cells[1])} " for phrase in shared)


def compose_grouped_lessons(base, requirements):
    """Assemble related teaching blocks, then allocate space from content and fit."""
    sections = []
    glossary = []
    for original in _topics(base):
        page = preserve_shared_object(original, requirements)
        if page.kind in {"control", "references"}:
            terms = tuple(row for row in page.rows if row.source_ids and len(row.cells) == 2 and
                          re.search(r"\b(?:definitions?|glossary|abbreviations?)\b",
                                    requirements[row.source_ids[0]].source.section, re.I))
            if terms:
                glossary.extend(terms)
                page = replace(page, rows=tuple(row for row in page.rows if row not in terms))
                if not page.rows:
                    continue
        if sections and _same_lesson(sections[-1][-1], page, requirements):
            sections[-1].append(page)
        else:
            sections.append([page])
    # Expose a combined chapter and its source cues to the glossary matcher.
    chapters = [replace(group[0], rows=tuple(row for p in group for row in p.rows)) for group in sections]
    reference = _topic("references", "Definitions and controlled references", ("Term", "Reference"),
                       tuple(glossary) or tuple(rows for p in chapters if p.kind == "references" for rows in p.rows))
    definitions, unused = _definitions([*chapters, replace(reference, rows=tuple(glossary))], requirements)
    groups = {i: list(_blocks(page, requirements, base.headings))
              for i, page in enumerate(chapters) if not page.asset_id and page.kind not in LOOKUP}
    for i, page in enumerate(chapters):
        if page.kind != "control":
            continue
        for policy in tuple(groups[i]):
            if policy.treatment != "qualified_rule":
                continue
            targets = [(chapter, step) for chapter, group in groups.items() if chapters[chapter].kind == "procedure"
                       for step in group if step.treatment == "stage" and _related_policy(step, policy)]
            if len(targets) == 1:
                chapter, step = targets[0]
                if _layout(chapters[chapter], (step,policy), requirements, base.headings):
                    group = groups[chapter]
                    group.insert(group.index(step)+1, policy)
                    groups[i].remove(policy)
    lessons, unplaced = [], list(unused)
    for i, (page, original) in enumerate(zip(chapters, sections, strict=True)):
        if page.asset_id:
            lessons.append(GroupedLesson(page, ()))
        elif page.kind == "references":
            continue
        elif page.kind in LOOKUP:
            lessons.extend(_lookup_group(original))
        else:
            blocks = groups[i]
            if not blocks:
                continue
            # Put each term with the teaching block that actually uses it.
            for row in definitions.get(i, ()):
                cues = _aliases(row.cells[0])
                matched = []
                for idx, block in enumerate(blocks):
                    if block.treatment == "definition":
                        continue
                    text = " ".join(cell for r in block.page.rows for cell in r.cells)
                    text += " " + " ".join(requirements[key].group_label for r in block.page.rows for key in r.source_ids)
                    if any(cue in f" {_norm(text)} " for cue in cues):
                        matched.append(idx)
                if not matched:
                    unplaced.append(row)
                    continue
                idx = matched[0]
                ref = _topic("references", "Term used in this lesson", ("Term", "Definition"), (row,))
                blocks.insert(idx+1, TeachingBlock(ref, "definition"))
            while True:
                try:
                    lessons.extend(_paginate(page, tuple(blocks), requirements, base.headings))
                    break
                except ValueError:
                    idx = next((j for j, b in reversed(list(enumerate(blocks))) if b.treatment == "definition"), None)
                    if idx is None:
                        raise
                    unplaced.extend(blocks.pop(idx).page.rows)
    if unplaced:
        blocks = tuple(TeachingBlock(replace(reference, rows=(r,)), "text") for r in unplaced)
        supporting = _paginate(reference, blocks, requirements, base.headings)
        insert = next((i for i, lesson in enumerate(lessons) if lesson.page.asset_id), len(lessons))
        lessons[insert:insert] = supporting
    return tuple(lessons)


def render_grouped_lessons(entries):
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(styles.SLIDE_WIDTH), Inches(styles.SLIDE_HEIGHT)
    deck.core_properties.subject = REVIEW
    for number, (context, lesson) in enumerate(entries, 1):
        package, base, requirements, criteria, artwork = context
        page = lesson.page
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        citation = _sources(page, requirements, base.artwork_index, criteria)
        _chrome(slide, package, page, number, citation)
        if page.asset_id:
            asset = base.artwork_index[page.asset_id]
            data = artwork[page.asset_id]
            if sha256(data).hexdigest() != asset["sha256"]:
                raise ValueError("The certified artwork digest changed.")
            w, h = asset["width"], asset["height"]
            scale = min(WIDTH / w, (BOTTOM - TOP) / h)
            picture = slide.shapes.add_picture(BytesIO(data), Inches((styles.SLIDE_WIDTH - w*scale)/2), Inches(TOP),
                                               width=Inches(w*scale), height=Inches(h*scale))
            picture.name = f"Original artwork {page.asset_id}"
        elif lesson.native_lookup:
            _draw_rows(slide, page)
        else:
            for visual in lesson.visuals:
                _body(slide, visual)
        rows = (*page.rows, page.context) if page.context else page.rows
        evidence = [REVIEW, citation, f"Source SHA-256 {package.document_metadata.source_sha256}"]
        for row in rows:
            for key in row.source_ids:
                req = requirements[key]
                evidence.extend((f"{key} {req.source.section} p. {req.source.page}", req.statement))
            if row.key in criteria:
                evidence.append(criteria[row.key].citation)
        slide.notes_slide.notes_text_frame.text = "\n".join(evidence)
    output = BytesIO()
    deck.save(output)
    return output.getvalue()
