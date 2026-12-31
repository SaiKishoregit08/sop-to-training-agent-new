"""Conservative structural hints over the authoritative PowerPoint evidence."""

import re
from typing import Literal, TYPE_CHECKING

from pydantic import Field

from ..core.schemas import StrictContractModel
from .contracts import PresenterFact
from .presenter import _UNIT_RE, measurements

if TYPE_CHECKING:
    from .presentation import PresentationSlide, SlideEvidence


class ShapeAnchor(StrictContractModel):
    shape_id: int
    group_path: tuple[int, ...] = ()
    left: int
    top: int
    width: int
    height: int


class SourceShape(StrictContractModel):
    anchor: ShapeAnchor
    paragraphs: list[str]
    levels: list[int]


class TableCell(StrictContractModel):
    column: int
    text: str
    row_span: int = 1
    column_span: int = 1
    covered: bool = False


class TableRow(StrictContractModel):
    row: int
    cells: list[TableCell]
    evidence_id: str | None = None
    source_columns: list[int] = Field(default_factory=list)


class NativeTable(StrictContractModel):
    table_id: str
    anchor: ShapeAnchor
    header_status: Literal["declared", "inferred", "unresolved"]
    headers: list[str]
    column_roles: list[str]
    rows: list[TableRow]


class SlideContentGroup(StrictContractModel):
    kind: Literal["table", "grouped_shapes", "column", "steps", "notes", "content"]
    evidence_ids: list[str]


class ContentRelationship(StrictContractModel):
    kind: Literal["label_value", "display_repeat", "possible_table_repeat", "nested_under"]
    evidence_ids: tuple[str, str]


class ContentValue(StrictContractModel):
    evidence_id: str
    expression: str
    subject: str | None = None
    column: str | None = None


class SlideUnderstanding(StrictContractModel):
    topic: str | None
    key_message: str | None
    reading_order: list[str]
    groups: list[SlideContentGroup]
    teaching_fact_ids: list[str]
    mandatory_fact_ids: list[str]
    procedural_steps: dict[str, int]
    facets: dict[str, list[str]]
    prose_segments: dict[str, list[str]]
    technical_values: list[ContentValue]
    tables: list[NativeTable]
    relationships: list[ContentRelationship]
    source_reference_ids: list[str]
    metadata_ids: list[str]
    unresolved_visual_ids: list[str]
    unresolved_relationship_ids: list[str]
    review_state: Literal["readable", "review_required", "empty"]


STEP = re.compile(r"^(?:Step\s+)?(\d+)[.):]\s+", re.I)
STEP_MARKER = re.compile(r"^Step\s+\d+$", re.I)
STEP_PREFIX = re.compile(r"^(?:Step\s+)?\d+[.):]$", re.I)
SUMMARY = re.compile(r"^(?:summary|recap|callout|key point|at a glance)\s*:\s*", re.I)
LABEL = re.compile(r"[\w][\w &/()-]{0,55}:\s*$")
NUMBER = re.compile(r"(?<!\w)[+−-]?\d")
SCOPED = re.compile(r"\b(?:if|unless|except|provided that|when|while|before|after|during|only|until|otherwise)\b", re.I)
LIMIT_SUBJECT = re.compile(
    r"^(?P<subject>[A-Za-z][\w /()-]{1,65}?)(?:\s*:\s*|\s+(?:must be|is|must)\s+)"
    r"(?P<value>(?:not exceed\s+|(?:at (?:most|least)|no (?:more|less) than)\s+|[<>≤≥=]{1,2}\s*)?"
    rf"[+−-]?\d+(?:\.\d+)?\s*(?:{_UNIT_RE}))\.?$", re.I,
)
DISPLAY_VALUE = re.compile(
    rf"(?:[<>≤≥±=]{{1,2}}\s*)?[+−-]?\d+(?:\.\d+)?"
    rf"(?:\s*(?:[-–—]|to)\s*[+−-]?\d+(?:\.\d+)?)?\s*(?:{_UNIT_RE})\.?$", re.I,
)
ROW_LABEL = re.compile(
    r"\b(?:item|category|parameter|criterion|check|equipment|component|material|aid|zone|role|position|name|"
    r"metric|measure|region|segment|department|product|project|period|quarter|year|date|time|session|topic|"
    r"module|activity|task|option|plan|scenario|hazard|risk|rule|area|location|team|account|cost center|term|step|sku)\b", re.I,
)
SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
CONTINUED_SENTENCE = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof|No|Fig|e\.g|i\.e|(?:[A-Z]\.)+[A-Z])\.$", re.I)


def column_role(header: str) -> str:
    """Map common schema words without assuming a topic or an industry."""
    header = header.casefold().strip()
    if re.search(r"\b(?:exception|condition|trigger)\b", header):
        return "condition"
    if re.search(r"\b(?:scope|applies|applicable)\b", header):
        return "scope"
    if re.search(r"\b(?:responsibilit\w*|instruction|action|response|control requirement|operational control|dut(?:y|ies))\b", header):
        return "action"
    if re.search(r"\b(?:limit|range|threshold|tolerance|acceptance)\b", header):
        return "limit"
    if re.search(r"\b(?:specification|specs?|criteria|description)\b", header):
        return "specification"
    if re.fullmatch(r"(?:fy\s*)?\d{4}|q[1-4]|(?:week|month|quarter)\s+\d+|quarter\s+(?:one|two|three|four)", header):
        return "comparison_period"
    return "attribute"


def _prose_segments(text: str) -> list[str]:
    """Expose candidate sentences while keeping one authoritative fact for coverage."""
    parts = []
    start = 0
    for boundary in SENTENCE_BOUNDARY.finditer(text):
        part = text[start:boundary.start()]
        if part.strip() and not STEP_PREFIX.fullmatch(part.strip()) and not CONTINUED_SENTENCE.search(part):
            parts.append(part)
            start = boundary.end()
    return [*parts, text[start:]] if parts else []


def row_subject(table: NativeTable, row: TableRow) -> str | None:
    """A nonempty leading label anchors attributes only in an unambiguous native data row."""
    if not table.headers or row.row <= 1 or len(row.cells) < 2:
        return None
    first, *rest = row.cells
    text = " ".join(first.text.split())
    if (first.covered or not re.match(r"[A-Za-z]", text) or len(text.split()) > 14
            or any(cell.covered or cell.row_span > 1 or cell.column_span > 1 for cell in row.cells)
            or first.column in row.source_columns or column_role(table.headers[0]) != "attribute" or not ROW_LABEL.search(table.headers[0])
            or not any(cell.text.strip() for cell in rest)):
        return None
    return text


def _reading_groups(evidence: list["SlideEvidence"]) -> list[SlideContentGroup]:
    groups = []
    pending = []

    def flush() -> None:
        if not pending:
            return
        anchors = {item.anchor.shape_id: item.anchor for item in pending}
        columns = sorted(anchors.values(), key=lambda box: box.left)
        splits = []
        for index in range(2, len(columns) - 1):
            left, right = columns[:index], columns[index:]
            if (max(box.left + box.width for box in left) <= right[0].left
                    and max(min(box.top for box in panel) for panel in (left, right))
                    < min(max(box.top + box.height for box in panel) for panel in (left, right))):
                splits.append((left, right))
        if len(splits) == 1:
            for panel in splits[0]:
                ids = {anchor.shape_id for anchor in panel}
                members = sorted((item for item in pending if item.anchor.shape_id in ids), key=lambda item: item.anchor.top)
                groups.append(SlideContentGroup(kind="column", evidence_ids=[item.evidence_id for item in members]))
        else:
            groups.append(SlideContentGroup(kind="content", evidence_ids=[item.evidence_id for item in pending]))
        pending.clear()

    last_key = None
    for item in evidence:
        anchor = item.anchor
        numbered = item.kind == "text" and (STEP.match(item.text) or STEP_MARKER.fullmatch(item.text))
        if item.kind == "text" and anchor and not anchor.group_path and not numbered:
            pending.append(item)
            last_key = None
            continue
        flush()
        if item.kind == "table":
            key = ("table", anchor.shape_id if anchor else item.evidence_id)
        elif item.kind == "notes":
            key = ("notes", None)
        elif numbered:
            key = ("steps", None)
        elif anchor and anchor.group_path:
            key = ("grouped_shapes", anchor.group_path)
        else:
            key = ("content", item.evidence_id)
        if key == last_key:
            groups[-1].evidence_ids.append(item.evidence_id)
        else:
            groups.append(SlideContentGroup(kind=key[0], evidence_ids=[item.evidence_id]))
        last_key = key
    flush()
    return groups


def _bound_signature(text: str):
    match = LIMIT_SUBJECT.fullmatch(text)
    if not match or SCOPED.search(text):
        return None
    subject = re.sub(r"^the\s+", "", match["subject"].casefold(), flags=re.I)
    bounds = measurements(re.sub(r"^not exceed\s+", "at most ", match["value"], flags=re.I))
    if len(bounds) != 1 or sum(bounds.values()) != 1:
        return None
    bound, = bounds
    if bound[0] != "value" or not bound[1] or not bound[-1]:
        return None
    return subject, bound


def _text_key(text: str) -> str:
    return " ".join(text.casefold().rstrip(". ").split())


def _relationships(evidence: list["SlideEvidence"], tables: list[NativeTable],
                   groups: list[SlideContentGroup]) -> tuple[list[ContentRelationship], list[str]]:
    relations = []
    unresolved = []
    text_items = [item for item in evidence if item.kind == "text"]
    scopes = {key: index for index, group in enumerate(groups) if group.kind in {"column", "grouped_shapes"}
              for key in group.evidence_ids}
    for cue, body in zip(evidence, evidence[1:]):
        if (cue.kind == body.kind == "text" and cue.anchor and cue.anchor == body.anchor
                and DISPLAY_VALUE.fullmatch(cue.text) and not DISPLAY_VALUE.fullmatch(body.text)):
            bounds = measurements(cue.text)
            if sum(bounds.values()) == 1:
                bound, = bounds
                if measurements(body.text)[bound] == 1:
                    relations.append(ContentRelationship(kind="display_repeat", evidence_ids=(body.evidence_id, cue.evidence_id)))
    for item in text_items:
        if not (summary := SUMMARY.match(item.text)):
            continue
        details = item.text[summary.end():]
        signature = _bound_signature(details)
        matches = []
        for primary in text_items:
            if primary is item or SUMMARY.match(primary.text):
                continue
            scope, primary_scope = scopes.get(item.evidence_id), scopes.get(primary.evidence_id)
            if scope is not None and primary_scope is not None and scope != primary_scope:
                continue
            same_shape = item.anchor and primary.anchor and item.anchor.shape_id == primary.anchor.shape_id
            if (same_shape and _text_key(details) == _text_key(primary.text)) or (signature and signature == _bound_signature(primary.text)):
                matches.append(primary)
        if len(matches) == 1:
            relations.append(ContentRelationship(kind="display_repeat", evidence_ids=(matches[0].evidence_id, item.evidence_id)))

    candidates = {}
    # Associate only an explicit label with a unique value in its own coordinate space.
    for label in text_items:
        a = label.anchor
        if not a or not LABEL.fullmatch(label.text):
            continue
        matches = [item.evidence_id for item in text_items if (b := item.anchor) and b.group_path == a.group_path
                   and b.shape_id != a.shape_id and re.match(r"^(?:[<>≤≥±$€£]\s*)?[+−-]?\d", item.text)
                   and ((abs(a.top - b.top) <= 91440 and 0 <= b.left - (a.left + a.width) <= 365760)
                        or (abs(a.left - b.left) <= 91440 and 0 <= b.top - (a.top + a.height) <= 182880))]
        if len(matches) == 1:
            candidates[label.evidence_id] = matches[0]
        elif matches:
            unresolved.append(label.evidence_id)
    for label, value in candidates.items():
        if list(candidates.values()).count(value) == 1:
            relations.append(ContentRelationship(kind="label_value", evidence_ids=(label, value)))
        else:
            unresolved.append(label)

    parents = {}
    for item in text_items:
        if not item.anchor or item.paragraph_level is None:
            continue
        stack = parents.setdefault(item.anchor.shape_id, [])
        while stack and stack[-1].paragraph_level >= item.paragraph_level:
            stack.pop()
        if stack:
            relations.append(ContentRelationship(kind="nested_under", evidence_ids=(stack[-1].evidence_id, item.evidence_id)))
        stack.append(item)

    seen_tables, seen_rows = {}, {}
    for table in tables:
        data_rows = [row for row in table.rows if row.evidence_id]
        read_rows = [row for row in data_rows if row_subject(table, row)]
        table_key = tuple(table.headers), tuple(tuple(cell.text for cell in row.cells) for row in table.rows)
        for row in read_rows if len(data_rows) == len(read_rows) else ():
            row_key = table.table_id, tuple(cell.text for cell in row.cells)
            if duplicate := seen_rows.get(row_key):
                relations.append(ContentRelationship(kind="display_repeat", evidence_ids=(duplicate, row.evidence_id)))
            else:
                seen_rows[row_key] = row.evidence_id
        if read_rows:
            if first := seen_tables.get(table_key):
                # A repeated table can be governed by a different surrounding condition.
                relations.append(ContentRelationship(kind="possible_table_repeat", evidence_ids=(first, read_rows[0].evidence_id)))
            else:
                seen_tables[table_key] = read_rows[0].evidence_id
    return relations, unresolved


def understand_slide(slide: "PresentationSlide", facts: list[PresenterFact], *, topic: str | None,
                     description: str) -> SlideUnderstanding:
    groups = _reading_groups(slide.evidence)
    relations, unresolved = _relationships(slide.evidence, slide.native_tables, groups)
    if topic and (signature := _bound_signature(SUMMARY.sub("", topic))):
        matches = [item.evidence_id for item in slide.evidence if item.kind == "text" and signature == _bound_signature(item.text)]
        if len(matches) == 1:
            relations.append(ContentRelationship(kind="display_repeat", evidence_ids=(matches[0], f"slide-{slide.slide_number:03d}:title")))
    values = []
    for table in slide.native_tables:
        for row in table.rows:
            if not row.evidence_id:
                continue
            subject = row_subject(table, row)
            if subject is None and len(row.cells) > 1:
                unresolved.append(row.evidence_id)
            for cell in row.cells:
                if cell.covered or cell.column in row.source_columns or not NUMBER.search(cell.text):
                    continue
                header = table.headers[cell.column - 1] if table.headers else None
                values.append(ContentValue(evidence_id=row.evidence_id, expression=cell.text, subject=subject, column=header or None))
    for fact in facts:
        if fact.kind in {"text", "title", "notes"} and (signature := _bound_signature(SUMMARY.sub("", fact.text))):
            values.append(ContentValue(evidence_id=fact.fact_id, expression=fact.text, subject=signature[0]))
    by_id = {item.evidence_id: item for item in slide.evidence}
    for relationship in relations:
        if relationship.kind == "label_value":
            label, value = (by_id[key] for key in relationship.evidence_ids)
            values.append(ContentValue(evidence_id=value.evidence_id, expression=value.text, subject=label.text.rstrip(": ")))
    required = [fact for fact in facts if fact.role == "instruction"]
    key_message = next((item.text.partition(":")[2].strip() for item in slide.evidence
                        if re.match(r"^(?:learning objective|objective|key message|main takeaway)\s*:\s*\S", item.text, re.I)), None)
    if key_message is None and len(required) == 1 and required[0].kind in {"text", "title", "topic"}:
        key_message = required[0].text
    missing = [item.evidence_id for item in slide.evidence if item.kind == "visual" and not item.text]
    unresolved_table = any(table.header_status == "unresolved" and len(table.rows) > 1 for table in slide.native_tables)
    return SlideUnderstanding(
        topic=topic, key_message=key_message, reading_order=[key for group in groups for key in group.evidence_ids], groups=groups,
        teaching_fact_ids=[fact.fact_id for fact in required], mandatory_fact_ids=[fact.fact_id for fact in required],
        procedural_steps={fact.fact_id: int(step[1]) for fact in required if (step := STEP.match(fact.text))},
        facets={fact.fact_id: fact.facets for fact in required if fact.facets}, technical_values=values,
        prose_segments={fact.fact_id: parts for fact in required if fact.kind in {"text", "notes"}
                        and (parts := _prose_segments(fact.text))},
        tables=slide.native_tables, relationships=relations,
        source_reference_ids=[fact.fact_id for fact in facts if fact.role == "source_validation"],
        metadata_ids=[fact.fact_id for fact in facts if fact.role == "presentation_metadata"],
        unresolved_visual_ids=missing if not description else [], unresolved_relationship_ids=unresolved,
        review_state="review_required" if (missing and not description) or unresolved_table or unresolved else "readable" if required else "empty",
    )
