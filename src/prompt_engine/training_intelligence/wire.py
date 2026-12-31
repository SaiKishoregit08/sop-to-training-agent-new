"""Use opaque local keys for short provider responses. Expand only after schema validation."""
import json
from typing import Literal
from pydantic import create_model, Field, ValidationError

from .contracts import Batch, Frozen, Interpretation, Objective, Proposal, Link, Relevance, Disposition, Role


Reason = Literal["EXPLICIT_OPERATIONAL_DUTY", "REQUIRED_APPLICABILITY", "REQUIRED_DEPENDENCY",
                 "TECHNICAL_CONTROL", "SUPPORTED_LEARNING_CONTEXT", "REFERENCE_LOOKUP",
                 "ADMINISTRATIVE_INFORMATION", "HISTORICAL_INFORMATION", "INSUFFICIENT_EVIDENCE",
                 "CONFLICTING_EVIDENCE"]


class Selection(Frozen):
    # Positional order matches Relevance. Unknown is distinct from no.
    flags: str = Field(pattern="^[YNU]{6}$")
    basis: str = Field(min_length=1)
    disposition: Disposition
    reason: Reason
    role: Role
    audience: str = "unknown"
    concepts: tuple[Interpretation.model_fields["kind"].annotation, ...] = ()
    skill: Objective.model_fields["skill"].annotation | None = None


def request(data):
    targets = data["targets"]
    names = {t["id"]: f"E{i}" for i, t in enumerate(targets, 1)}
    allowed = Literal[tuple(names.values())]
    # A skill is a pedagogical choice. The model cannot rewrite the duty.
    item = create_model("AnalysisAndChoice", __base__=Proposal, id=(allowed, ...),
                        concepts=(tuple[Interpretation.model_fields["kind"].annotation, ...], ...),
                        skill=(Objective.model_fields["skill"].annotation | None, ...))
    if data.get("phase") == "profile":
        item = create_model("Profile", __base__=Frozen, id=(allowed, ...), audience=(str, ...),
                            concepts=(item.model_fields["concepts"].annotation, ...),
                            skill=(item.model_fields["skill"].annotation, ...))
    elif data.get("phase"):
        item = create_model("Choice", __base__=Selection, id=(allowed, ...))
    edge = create_model("Relation", __base__=Link, source=(allowed, ...), target=(allowed, ...))
    schema = create_model("Group", __base__=Frozen, items=(tuple[item, ...], ...),
                          links=(tuple[edge, ...], ()))
    compact = dict(data, targets=[dict(t, id=names[t["id"]]) for t in targets])
    if data["repair"]:
        compact["repair"] = {names[k]: dict(v, previous=dict(v["previous"], id=names[k])
                                            if v["previous"] else None) for k, v in data["repair"].items()}
    mapped = {names[t["id"]]: t for t in targets}

    def expand(raw):
        analysis, objectives, choices = [], [], []
        for entry in schema.model_validate(raw).items:
            source = mapped[entry.id]
            key = source["id"]
            if isinstance(entry, Selection):
                dimensions = Relevance(**dict(zip(Relevance.model_fields, entry.flags)), basis=entry.basis)
                choices.append(Proposal(id=key, roles=(entry.role,), audience=entry.audience,
                                        disposition=entry.disposition, reason=entry.reason,
                                        uncertain=dimensions.uncertain != "N", relevance=dimensions))
            elif data.get("phase") != "profile":
                choices.append(dict(entry.model_dump(exclude={"concepts", "skill"}), id=key))
            for kind in entry.concepts:
                quote = entry.audience if kind == "audience" else source["text"]
                analysis.append(dict(evidence=key, kind=kind, quote=quote))
            if entry.skill:
                objectives.append(dict(evidence=key, skill=entry.skill, outcome=source["text"]))
        links = [dict(source=mapped[e.source]["id"], target=mapped[e.target]["id"], kind=e.kind)
                 for e in raw.links]
        return Batch(analysis=analysis, objectives=objectives, decisions=choices, links=links)
    return schema, compact, expand



def recover_items(schema, expand, arguments, row):
    """Salvage independently valid items only when errors are local to known item IDs."""
    try:
        data = json.loads(arguments)
        schema.model_validate(data)
    except (TypeError, ValueError) as exc:
        if not isinstance(exc, ValidationError):
            row["malformed_json"] = True
            return None
        errors = exc.errors()
        row["validation"] = [dict(type=e["type"], field=list(e["loc"])) for e in errors]
        bad = set()
        for e in errors:
            loc = e["loc"]
            if len(loc) < 3 or loc[0] != "items" or not isinstance(loc[1], int) or loc[2] == "id":
                return None
            bad.add(loc[1])
        items = data["items"]
        if len(bad) >= len(items) or len({i["id"] for i in items}) != len(items):
            return None
        data["items"] = [item for i,item in enumerate(items) if i not in bad]
        row["salvaged"] = len(data["items"])
        return expand(schema.model_validate(data))
    return None


class CoreDecision(Frozen):
    disposition: Disposition
    basis: str = Field(min_length=1)


def request_v2(data, *, indexed=False):
    """Use a typed tool schema and recover decisions by their independently valid identity."""
    names = {f"E{i}": target for i, target in enumerate(data["targets"], 1)}
    ids = {target["id"]: key for key, target in names.items()}
    span_ids = tuple(t["span_id"] for t in names.values()) if indexed else ()
    evidence_fields = {"span_id": (Literal[span_ids], ...)} if indexed else {}
    item = create_model("EvidenceDecision", __base__=Frozen if indexed else CoreDecision,
                        id=(Literal[tuple(names)], ...),
                        **({"disposition": (Disposition, ...), **evidence_fields} if indexed else {}))
    schema = create_model("IndexedTrainingSelection" if indexed else "TrainingSelectionV2",
                          __base__=Frozen, items=(tuple[item, ...], ...))
    compact = dict(data, selection_contract="2.1" if indexed else "2.0",
                   targets=[dict(target, id=key) for key, target in names.items()])
    if data["repair"]:
        compact["repair"] = {
            ids[key]: dict(value, previous=dict(value["previous"], id=ids[key]) if value.get("previous") else None)
            for key, value in data["repair"].items()
        }
    def expand(raw, ledger):
        from collections import Counter
        from .reconciliation import CORE_ROLES
        from .contracts import WireFinding

        data = raw.model_dump() if isinstance(raw, Frozen) else raw
        if not isinstance(data, dict) or not isinstance(data.get("items"), (list, tuple)):
            raise ValueError("Invalid selection envelope")
        entries = [entry for entry in data["items"] if isinstance(entry, dict)]
        counts = Counter(entry["id"] for entry in entries if isinstance(entry.get("id"), str))
        foreign = set(counts) - names.keys()
        if foreign and compact["repair"]:
            raise ValueError("Foreign repair target")
        decisions, findings = [], []
        ledger["unidentified_items"] = len(data["items"]) - sum(counts.values())
        ledger["foreign_items"] = len(foreign)
        for entry in entries:
            key = entry.get("id")
            if not isinstance(key, str) or key not in names:
                continue
            source_id = names[key]["id"]
            if counts[key] != 1:
                findings.append(WireFinding(id=source_id, code="duplicate_decision"))
                continue
            fields = {k: entry[k] for k in item.model_fields if k in entry}
            try:
                choice = item.model_validate(fields)
            except ValidationError:
                findings.append(WireFinding(id=source_id, code="invalid_core_fields"))
                continue
            if fields.keys() != entry.keys() or data.keys() - {"items"}:
                findings.append(WireFinding(id=source_id, code="dropped_optional_metadata"))
            role, reason = CORE_ROLES[choice.disposition]
            decisions.append(Proposal(id=source_id, roles=(role,), reason=reason, audience="unknown",
                                      disposition=choice.disposition, uncertain=False,
                                      basis=getattr(choice, "basis", None), span_id=getattr(choice, "span_id", None)))
        ledger["usable_decisions"] = len(decisions)
        return Batch(analysis=(), objectives=(), links=(), decisions=tuple(decisions),
                     wire_findings=tuple(dict.fromkeys(findings)))
    return schema, compact, expand
