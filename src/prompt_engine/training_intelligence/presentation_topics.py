"""Conservative topic witnesses for the existing shadow planner."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Topic:
    kind: str
    event: str = ""
    object: str = ""


_EVENT = {
    "moving": "movement", "move": "movement", "movement": "movement",
    "transfer": "transfer", "transferring": "transfer",
    "aligning": "alignment", "alignment": "alignment",
    "inspecting": "inspection", "inspection": "inspection",
    "loading": "loading", "returning": "return", "return": "return",
    "starting": "start", "operating": "operation", "operation": "operation",
}
_BEFORE = re.compile(r"\bbefore (?:starting (?:the )?)?(?P<event>" +
                     "|".join(_EVENT) + r")\b(?: (?:the|a|an) (?P<object>[\w -]+?))?(?=[,.;]|$)", re.I)
_CHECK = re.compile(r"\b(?:verify|consult|check|inspect|isolate|confirm|review|ensure)\b", re.I)
_NEGATIVE = re.compile(r"\b(?:do not|never|must not|shall not|prohibited)\b", re.I)
_EXCEPTION = re.compile(r"\b(?:unless|except|only if)\b", re.I)
_ACTION_OBJECT = re.compile(
    r"\b(?:lift|move|stop|hold|release|load|open|close|remove|inspect|verify|consult|record|log|"
    r"raise|lower|transfer|notify|isolate) (?:the|a|an) (?P<object>[\w -]+?)"
    r"(?= (?:above|below|at|while|until|before|after|when|and|in|on|for|unless)\b|[,.;]|$)", re.I)
_GENERIC = re.compile(r"(?:section\s+)?[\d.]+|procedure|safety|decision|concept explanation|"
                      r"form walkthrough|important information|overview|general", re.I)


def topic_for(point, strategy):
    text = point.original
    negative = _NEGATIVE.search(text)
    trigger = re.match(r"(?:If|When) [^,]+,", text)
    obj = _ACTION_OBJECT.search(text)
    subject = obj["object"].strip().lower() if obj else ""
    if negative:
        # An exception-bearing or object-free warning must remain visible on its own.
        return Topic("isolated_warning" if _EXCEPTION.search(text) or not subject else "warning", object=subject)
    if trigger:
        return Topic("response", object=subject)
    match = _BEFORE.search(text)
    if match and _CHECK.search(text) and not (_EXCEPTION.search(text) or re.search(r"\b(?:after|until|while|if|or)\b",text,re.I)):
        return Topic("preparation", _EVENT[match["event"].lower()], (match["object"] or "").strip().lower())
    if strategy == "technical_control":
        return Topic("measurement")
    return Topic(strategy)


def compatible(left, right, left_topic, right_topic, groups, links):
    if "isolated_warning" in (left_topic.kind, right_topic.kind):
        return None
    if left.visual_ids or right.visual_ids:
        return None
    if any(frozenset((a,b)) in links for a in left.evidence_ids for b in right.evidence_ids):
        return "verified definition or exception relationship"
    if left_topic.kind == right_topic.kind == "preparation" and left_topic.event == right_topic.event:
        if left_topic.object == right_topic.object or not (left_topic.object and right_topic.object):
            return "required checks share an explicit pre-operation event; relative execution order unspecified"
    if {left_topic.kind,right_topic.kind} == {"warning","response"}:
        if left_topic.object and left_topic.object == right_topic.object and left.module_id == right.module_id:
            return "distinct safety instructions govern the same named object; no causal or chronological link"
    label = groups[left.requirement_id]
    source_topic = (left.module_id == right.module_id and label and label == groups[right.requirement_id]
                    and not _GENERIC.fullmatch(label))
    if (source_topic and left_topic.kind == right_topic.kind
            and left_topic.kind not in {"warning","response","preparation"}):
        # A controlled source heading plus compatible instructional category licenses a shared
        # slide, without implying equivalence, shared roles, or any operational relationship.
        return "same named source topic and compatible instructional purpose"
    compatible_functions = {"procedure","measurement","responsibility","form_walkthrough"}
    if (source_topic and left.citation == right.citation
            and {left_topic.kind,right_topic.kind} <= compatible_functions):
        return "same specific source section with separate action, measurement, role or record blocks"
    return None


def group_points(entries, groups, edges):
    links = {frozenset((e.source,e.target)) for e in edges if e.kind in {"definition","exception"}}
    linked_ids = {key for e in edges for key in (e.source,e.target)}
    topics = {p.requirement_id: topic_for(p,u.strategy) for u,p,_ in entries}
    blocks = []
    for entry in entries:
        unit, point, _ = entry
        topic = topics[point.requirement_id]
        # Only explicitly preparatory checks with no edge of their own can move forward.
        # An earlier operative check and an unambiguous named event anchor the move.
        anchors = [i for i, block in enumerate(blocks) for _, prior, _ in block
                   if topics[prior.requirement_id].kind == "preparation"
                   and topics[prior.requirement_id].event == topic.event
                   and prior.module_id == point.module_id
                   and compatible(prior,point,topics[prior.requirement_id],topic,groups,links)]
        can_move = (
            topic.kind == "preparation" and len(anchors) == 1 and len(unit.points) == 1
            and anchors[0] != len(blocks)-1 and not (set(point.evidence_ids) & linked_ids)
            and not point.visual_ids and not point.exceptions
            and not any(f[1] in {"numerical_limit","escalation_trigger"} for f in point.protected_facts)
            and not re.search(r"\b(?:again|repeat|recheck|second|following)\b",point.original,re.I)
        )
        if can_move:
            blocks[anchors[0]].append(entry)
            continue
        previous = blocks[-1] if blocks else []
        if previous and any(compatible(prior,point,topics[prior.requirement_id],topic,groups,links)
                            for _,prior,_ in previous):
            previous.append(entry)
        else:
            blocks.append([entry])
    return blocks, topics, links


def subject_title(points, topics, heading):
    kinds = {topics[p.requirement_id].kind for p in points}
    preparations = [topics[p.requirement_id] for p in points if topics[p.requirement_id].kind == "preparation"]
    if preparations and kinds <= {"preparation","concept_explanation"}:
        return f"Checks before {preparations[0].event}"
    if kinds == {"warning","response"}:
        subject = next(topics[p.requirement_id].object for p in points if topics[p.requirement_id].object)
        return f"{subject.capitalize()} safety limits and abnormal conditions"
    if heading and not _GENERIC.fullmatch(heading) and len(heading) <= 65:
        return heading
    first = points[0].original
    trigger = re.match(r"(?:If|When) ([^,]+),", first)
    if trigger:
        return f"Response when {trigger[1]}"
    if " means " in first:
        return first.split(" means ",1)[0]
    if kinds == {"form_walkthrough"}:
        record = re.search(r"\b(?:in|on) (?:the )?([^.;]{4,48})[.;]?$",first,re.I)
        if record:
            return f"Recording in the {record[1]}"
    # Retain verb, subject and qualifiers or use a neutral scope label for long source.
    if len(first.strip(". ")) <= 72:
        return first.strip(". ")
    return f"Requirements in {points[0].citation.section}"[:72]
