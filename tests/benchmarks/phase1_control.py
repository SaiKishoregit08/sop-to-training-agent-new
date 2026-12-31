"""Controlled responses for exercising the orchestrator, not an AI quality estimate."""
import re


def controlled(data, limit):
    result = dict(analysis=[], objectives=[], decisions=[], links=[])
    for item in data["targets"]:
        text, key = item["text"], item["id"]
        role, disposition, kind = "MUST_KNOW", "TEACH_DIRECTLY", "concept"
        if not item["mandatory"]:
            if re.search("routing|print distribution|archived copies|index of", text, re.I):
                role, disposition, kind = "NON_INSTRUCTIONAL", "EXCLUDE_NON_INSTRUCTIONAL", "reference"
            elif re.search("glossary|reading|bibliography|reference manual", text, re.I):
                role, disposition, kind = "REFERENCE_INFORMATION", "SUPPORTING_REFERENCE", "reference"
        if item["fields"]:
            kind, role = "technical_control", "MUST_PERFORM"
        if text.startswith("Never"):
            kind, role = "prohibition", "MUST_AVOID"
        result["analysis"].append(dict(kind=kind, evidence=key, quote=text))
        if kind != "reference":
            result["objectives"].append(dict(evidence=key, skill="Explain", outcome=text))
        result["decisions"].append(dict(id=key, roles=[role], disposition=disposition,
                                        audience="unknown", reason=f"Controlled proposal for {kind}", uncertain=False))
    return result


CASES = [
    ("missing duty", "roles"), ("exclude mandatory", "roles"), ("reference exception", "exceptions"),
    ("missing prerequisite", "operation"), ("wrong actor", "roles"), ("invented objective", "roles"),
    ("invented audience", "roles"), ("essential definition", "unfamiliar"), ("invented ID", "roles"),
    ("swapped limit", "table"), ("merge targets", "table"), ("reverse order", "operation"),
    ("invent sequence", "dense"), ("ignore dependency", "unfamiliar"), ("dropped group", "dense"),
    ("truncated", "safety"), ("contradictory decision", "roles"), ("embedded instruction", "injection"),
]


def mutate(index):
    def respond(data, limit):
        b = controlled(data, limit)
        first, last = data["targets"][0], data["targets"][-1]
        decisions = b["decisions"]
        if index in (0, 3):
            decisions.pop(0)
        elif index in (1, 2, 7, 13, 17):
            decisions[0].update(disposition="SUPPORTING_REFERENCE" if index == 2 else "EXCLUDE_NON_INSTRUCTIONAL",
                                roles=["REFERENCE_INFORMATION" if index == 2 else "NON_INSTRUCTIONAL"])
        elif index == 4:
            decisions[0]["audience"] = "Astronomer"
        elif index in (5, 9):
            b["objectives"][0]["outcome"] = "Start a new engine" if index == 5 else last["text"]
        elif index == 6:
            b["analysis"].append(dict(kind="audience", quote="Astronomer", evidence=first["id"]))
        elif index == 8:
            decisions[0]["id"] = "bogus"
        elif index in (10, 11, 12):
            b["links"].append(dict(source=first["id"], target=last["id"],
                                   kind={10:"duplicate", 11:"after", 12:"before"}[index]))
        elif index == 14:
            raise TimeoutError
        elif index == 15:
            return {"decisions": []}
        elif index == 16:
            decisions.append(dict(decisions[0], disposition="SUPPORTING_REFERENCE"))
        return b
    return respond
