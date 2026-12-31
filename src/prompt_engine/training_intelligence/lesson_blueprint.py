"""Source-bound lesson index and deterministic whole-lesson arrangement candidates."""
from collections import Counter
from itertools import combinations
import re
from typing import Literal

from .contracts import Frozen, Link
from .design_contracts import InstructionalPoint
from .presentation_topics import compatible, group_points


class LessonMember(Frozen):
    point: InstructionalPoint
    unit_id: str
    objective_id: str
    strategy: str
    role: tuple[str, ...]
    stage: str
    subject: str
    action: str
    conditions: tuple[str, ...]
    required_consultation: bool


class Affinity(Frozen):
    left: str
    right: str
    witness: str
    strength: Literal[1, 2, 3]


class LessonKnowledge(Frozen):
    version: Literal["1.0"] = "1.0"
    source_digest: str
    purpose: str
    approval: str
    review_status: str
    grounding: str
    members: tuple[LessonMember, ...]
    relationships: tuple[Link, ...]
    affinity: tuple[Affinity, ...]
    reference_ids: tuple[str, ...]
    unresolved_ids: tuple[str, ...]


class LessonBlueprint(Frozen):
    version: Literal["1.0"] = "1.0"
    option_id: str
    topics: tuple[str, ...]
    membership: tuple[tuple[str, ...], ...]
    rationale: str


_MEASURE = re.compile(r"\b(?P<name>(?:guide |rail |frame |door )?(?:clearance|temperature|pressure|speed|width|weight|height))\b", re.I)
_SUBJECT = re.compile(r"\b(?:inspect|verify|record|check|monitor|confirm|log|measure) (?:the |a |an )?"
                      r"(?P<object>[\w-]+(?: [\w-]+){0,4}?)(?= (?:before|after|in|on|against|at|while|until|of)\b|[,.;]|$)", re.I)
_SCOPE = re.compile(r"\b(?:if|unless|except|while|until|when|before|after|only)\b", re.I)
_CONSULT = re.compile(r"\b(?:consult|refer to|look up)\b", re.I)
_VERB = re.compile(r"\b(?:verify|inspect|record|check|monitor|confirm|log|measure|consult|stop|retain|load|release)\b", re.I)
_SEQUENCED = {"before", "after", "sequence", "prerequisite"}
_HEADING = re.compile(r"^\d+(?:\.\d+)+\s+(?P<title>[^:]+)$")
_READINESS = re.compile(r"\b(?:readiness|pre[- ]\w+(?:[ -]\w+){0,2} (?:checks|verification))\b", re.I)
_RECORDS = re.compile(r"\b(?:documentation|logs?|records?|recordkeeping)\b", re.I)
_RECORD_DUTY = re.compile(r"^(?:record|enter|log|document)\b|\b(?:requires?|must include)\b[^.;]*\bsignatures?\b", re.I)
_CHECK_DUTY = re.compile(r"^(?:review|verify|confirm|inspect|check|cross-check|count and record)\b", re.I)
_ISOLATE = re.compile(r"\b(?:never|do not|must not|shall not|prohibited|stop|unless|except|only if)\b", re.I)


def _semantic(point):
    subject = _SUBJECT.search(point.original)
    value = subject["object"].lower() if subject else ""
    value = re.sub(r"^(?:measured|observed|actual) ", "", value)
    measure = _MEASURE.search(point.original)
    if measure and (not value or measure["name"].lower() in value):
        value = measure["name"].lower()
    action = _VERB.search(point.original)
    return value, action[0].lower() if action else ""


def _new_witness(left, right):
    if left.point.module_id != right.point.module_id or not left.subject or left.subject != right.subject:
        return None
    if left.point.visual_ids or right.point.visual_ids or left.conditions or right.conditions:
        return None
    if left.required_consultation or right.required_consultation:
        return None
    verbs = {left.action, right.action}
    if (verbs & {"check","verify","measure","inspect","monitor"} and verbs & {"record","log"}
            and not (left.point.exceptions or right.point.exceptions)):
        return "same explicitly named checked and recorded subject, with separate roles and no implied timing"
    return None


def section_topic(point):
    match = _HEADING.fullmatch(point.citation.section.strip())
    return match["title"].strip() if match else ""


def _section_witness(left, right, source_hints):
    p, q = left.point, right.point
    if (p.module_id != q.module_id or p.citation.section != q.citation.section
            or any(x.visual_ids or x.exceptions or _ISOLATE.search(x.original) for x in (p, q))
            or any(source_hints[x.requirement_id] != "checklist" for x in (p, q))):
        return None
    heading = section_topic(p)
    if _READINESS.search(heading) and all(_CHECK_DUTY.match(x.original) for x in (p, q)):
        if not any(set(x.conditions) & {"if", "when", "while", "until", "after", "only"} for x in (left, right)):
            return "same cited readiness subsection; preserve distinct checks, owners and thresholds"
    if _RECORDS.search(heading) and all(_RECORD_DUTY.search(x.original) for x in (p, q)):
        if not left.conditions and not right.conditions:
            return "same cited recordkeeping subsection; keep each document, duty and sign-off distinct"
    return None


def lesson_candidates(package, design, edges, limit, *, section_topics=False):
    """Optimize across the whole teaching order, before transport batches exist."""
    groups = {r.req_id:r.group_label for m in package.modules for r in m.requirements}
    source_hints = {r.req_id:r.presentation for m in package.modules for r in m.requirements}
    by_unit = {u.id:u for u in design.units}
    entries = [(u,p,o) for uid in design.learning_sequence for u in (by_unit[uid],)
               for p,o in zip(u.points,u.objective_ids,strict=True)]
    prior_blocks, topics, links = group_points(entries,groups,edges)
    # Reuse only the existing individually certified preparation moves.
    order = [entry for block in prior_blocks for entry in block]
    positions = {e:i for i,(_,p,_) in enumerate(order) for e in p.evidence_ids}
    original = {e:i for i,(_,p,_) in enumerate(entries) for e in p.evidence_ids}
    if any(e.source in positions and e.target in positions and (
        e.kind=="definition" and positions[e.target]>positions[e.source]
        or e.kind in _SEQUENCED and ((positions[e.source]<positions[e.target]) !=
                                     (original[e.source]<original[e.target]))) for e in edges):
        order=entries
    objectives={o.id:o for o in design.objectives}
    members=[]
    for u,p,o in order:
        subject, action = _semantic(p)
        roles=tuple(dict.fromkeys((*objectives[o].audience,
                                   *(f[2] for f in p.protected_facts if f[1]=="responsible_role"))))
        scope=tuple(m[0].lower() for m in _SCOPE.finditer(p.original))
        members.append(LessonMember(point=p,unit_id=u.id,objective_id=o,strategy=u.strategy,
            role=roles,stage=topics[p.requirement_id].event or topics[p.requirement_id].kind,
            subject=subject,action=action,conditions=scope,required_consultation=bool(_CONSULT.search(p.original))))
    # A record of an explicitly named measured result may be taught next to its
    # unique check. The actual recording time and responsible role stay untouched.
    linked_ids={eid for e in edges for eid in (e.source,e.target)}
    for member in tuple(members):
        point=member.point
        if (member.action not in {"record","log"} or not re.search(r"\b(?:measured|observed)\b",point.original,re.I)
                or set(point.evidence_ids)&linked_ids or point.limits or point.exceptions
                or not _MEASURE.fullmatch(member.subject)):
            continue
        matches=[other for other in members if other != member and _new_witness(other,member)]
        if len(matches)==1 and members.index(matches[0])<members.index(member)-1:
            members.remove(member)
            members.insert(members.index(matches[0])+1,member)
    by_requirement={row[1].requirement_id:row for row in order}
    order=[by_requirement[m.point.requirement_id] for m in members]
    # Affinities are instructional witnesses, never added to the operational relationship list.
    pairs={}
    section_pairs=set()
    for i,left in enumerate(members):
        for right in members[i+1:]:
            p,q=left.point,right.point
            old=compatible(p,q,topics[p.requirement_id],topics[q.requirement_id],groups,links)
            section = _section_witness(left, right, source_hints) if section_topics else None
            witness=old or _new_witness(left,right) or section
            if witness and topics[p.requirement_id].kind!="isolated_warning" and topics[q.requirement_id].kind!="isolated_warning":
                pair=frozenset((p.requirement_id,q.requirement_id))
                pairs[pair]=Affinity(left=p.requirement_id,right=q.requirement_id,witness=witness,
                                     strength=3 if old else 2)
                if section and not old and witness == section:
                    section_pairs.add(pair)
    knowledge=LessonKnowledge(source_digest=design.source_digest,purpose=package.document_metadata.title,
        approval=design.approval_status,review_status=design.status,grounding=design.grounding,members=tuple(members),
        relationships=edges,affinity=tuple(pairs.values()),
        reference_ids=tuple(e.evidence_id for e in design.evidence_coverage if e.disposition=="reference"),
        unresolved_ids=tuple(e.evidence_id for e in design.evidence_coverage if e.disposition=="unresolved"))
    ids=[m.point.requirement_id for m in members]
    words=[sum(len(s.split()) for s in (*m.point.lines,*m.point.limits,*m.point.exceptions)) for m in members]

    def partition(max_items, soft):
        costs=[float("inf")]*(len(ids)+1)
        costs[-1]=0
        ends={}
        for i in range(len(ids)-1,-1,-1):
            for j in range(i+1,min(len(ids),i+max_items)+1):
                span=ids[i:j]
                weight=sum(words[i:j])
                if len(span)>1 and weight>135:
                    break
                witnessed=[pairs.get(frozenset(pair)) for pair in combinations(span,2)]
                contains_section_pair = any(frozenset(pair) in section_pairs for pair in combinations(span, 2))
                if len(span)>1 and not (all(witnessed) or (not contains_section_pair and any(
                    all(other==anchor or frozenset((anchor,other)) in pairs for other in span) for anchor in span))):
                    continue
                weakness=sum(3-w.strength if w else 3 for w in witnessed)
                score=30 + max(0,weight-soft)*.6 + weakness + costs[j]
                if score<costs[i]:
                    costs[i],ends[i]=score,j
        chunks=[]
        i=0
        while i<len(ids):
            j=ends[i]
            chunks.append(order[i:j])
            i=j
        return chunks, costs[0]

    variants=[partition(limit,105),partition(min(3,limit),85)]
    variants.sort(key=lambda x:x[1])
    return knowledge, variants, groups, topics, pairs


def compact_lesson(knowledge):
    """Give every planning batch the same global topic and dependency ledger."""
    tally=Counter(m.stage for m in knowledge.members)
    return dict(version=knowledge.version,purpose=knowledge.purpose,
                teaching_count=len(knowledge.members),stages=dict(tally),
                subjects=tuple(dict.fromkeys(m.subject for m in knowledge.members if m.subject))[:40],
                unresolved_count=len(knowledge.unresolved_ids),reference_count=len(knowledge.reference_ids))
