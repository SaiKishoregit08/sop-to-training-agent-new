"""A scripted stand-in for the model, reached through the real OpenAI SDK and Instructor.

It proves request shapes, budgets, decoding and correction. It says nothing about how well a real model performs.
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

import httpx

from src.core.config import Settings
from src.shadow.provider_ledger import MODEL, ProviderAccess
from . import build_pdfs, holdout

HERE = Path(__file__).parent
LABELS = json.loads((HERE / "LABELS.json").read_text("utf-8"))["documents"]
HOLDOUT = json.loads((holdout.HERE / "LABELS.json").read_text("utf-8"))["documents"]
ALL_LABELS = {**LABELS, **HOLDOUT}
MODULE = {"Purpose": "M01", "Definitions": "M01", "Safety": "M02", "Operating Procedure": "M04", "Handover Procedure": "M04",
          "Cleaning Procedure": "M04", "Operating Parameters": "M05", "Storage": "M05", "Deviations": "M06",
          "Temperature Excursions": "M06", "Records": "M07"}
# (number, title, module, rows) for both sets. The first set names its module by title.
DOCUMENTS = {**{name: {**row, "sections": [(number, title, next(value for key, value in MODULE.items() if key in title), rows)
                                           for number, title, rows in row["sections"]]}
                for name, row in build_pdfs.DOCUMENTS.items()}, **holdout.DOCUMENTS}
AGENT = {"LLMClassificationResponse": "first_stage", "HeaderExtractionResponse": "first_stage",
         "ChunkRequirementsResponse": "first_stage", "ChunkAnnexuresResponse": "first_stage",
         "IndexedTrainingSelection": "selection", "DesignResponses": "instruction"}


def pdf(name):
    if name in HOLDOUT:
        return holdout.pdf(name)
    data = (HERE / f"{name}.pdf").read_bytes()
    assert sha256(data).hexdigest() == json.loads((HERE / "SHA256SUMS.json").read_text())[f"{name}.pdf"]
    return data


def unnumbered(statement):
    return re.sub(r"^\d+\. ", "", statement)


def agent_of(tool, body):
    """Presentation, narration and assessment share one tool. Their payload names the phase."""
    if tool in AGENT:
        return AGENT[tool]
    phase = json.loads(body["messages"][1]["content"])["lesson"]["phase"]
    return next((name for name in ("narration", "assessment") if phase.startswith(name)), "presentation")


class ScriptedModel:
    """`faults` maps (tool or agent name, occurrence) to a named failure. Occurrences start at one."""
    def __init__(self, faults=None, *, omit=(), model=MODEL):
        self.faults, self.omit, self.model = dict(faults or {}), tuple(omit), model
        self.sent, self.seen, self.replies = [], Counter(), []

    def access(self):
        return ProviderAccess(Settings(_env_file=None, llm_api_key="offline", llm_model=MODEL,
                                       llm_base_url="https://offline.invalid/v1"), httpx.MockTransport(self))

    def __call__(self, request):
        body = json.loads(request.content)
        tool = body["tools"][0]["function"]["name"]
        agent = agent_of(tool, body)
        self.seen[tool] += 1
        self.seen[agent] += 1
        self.sent.append((tool, body))
        assert body["model"] == MODEL and body["reasoning_effort"] == "none" and "temperature" not in body
        assert body["max_completion_tokens"] >= 1 and request.url.host == "offline.invalid"
        fault = next((self.faults[key] for name in (tool, agent) for key in ((name, self.seen[name]), (name, "*"))
                      if key in self.faults), None)
        if fault == "timeout":
            raise httpx.ReadTimeout("scripted timeout", request=request)
        if isinstance(fault, int):
            return httpx.Response(fault, request=request, json={"error": {"message": "scripted failure"}})
        answer = json.dumps(self.answer(tool, body, fault), ensure_ascii=False)
        if fault == "invalid_json":
            answer = answer[:-2]
        self.replies.append((tool, fault, answer))
        message = {"role": "assistant", "tool_calls": [{"id": "call", "type": "function",
                                                        "function": {"name": tool, "arguments": answer}}]}
        if fault == "refusal":
            message = {"role": "assistant", "content": None, "refusal": "scripted refusal"}
        return httpx.Response(200, request=request, json={
            "id": "scripted", "object": "chat.completion", "created": 0,
            "model": "another-model" if fault == "wrong_model" else self.model,
            "choices": [{"index": 0, "finish_reason": "stop" if fault == "refusal" else "tool_calls", "message": message}],
            "usage": {"prompt_tokens": len(request.content) // 4, "completion_tokens": len(answer) // 4 + 1,
                      "total_tokens": len(request.content) // 4 + len(answer) // 4 + 1}})

    def answer(self, tool, body, fault):
        text = body["messages"][1]["content"]
        if tool == "LLMClassificationResponse":
            name = next(key for key, row in ALL_LABELS.items() if row["sop_id"] in text)
            data = dict(is_in_scope=True, subcategory_code=ALL_LABELS[name]["category"], matched_topics=["scripted"],
                        confidence=0.93, rationale="Scripted classification from the document title and procedure.")
            if fault == "out_of_scope":
                data.update(is_in_scope=False, subcategory_code=None, out_of_scope_reason="Scripted out of scope.")
            if fault == "schema":
                data.pop("confidence")
            return data
        if tool == "HeaderExtractionResponse":
            rows = dict(line.split(": ", 1) for line in next(doc for key, doc in DOCUMENTS.items()
                                                             if ALL_LABELS[key]["sop_id"] in text)["cover"])
            return dict(sop_id=rows["SOP ID"], title=rows["Title"], version=rows["Version"], department=rows["Department"],
                        approval_status="APPROVED" if fault == "approve" else rows["Approval Status"], approval_date=rows.get("Approval Date"),
                        effective_date=rows.get("Effective Date"), blocking_reasons=[],
                        approved_by=[rows["Approved By"]] if "Approved By" in rows else [])
        if tool == "ChunkRequirementsResponse":
            requirements, flat = [], " ".join(text.split())
            for number, title, module, rows in (row for document in DOCUMENTS.values() for row in document["sections"]):
                # Table rows are mapped by the application itself, so the prompt asks for prose only.
                for wording in (unnumbered(row) for row in rows if isinstance(row, str)) if f"{number} — {title}" in flat else ():
                    if wording not in flat:
                        continue
                    if fault == "ungrounded":
                        wording = wording.replace("5.0 mbar", "50 mbar").replace("8 °C", "18 °C")
                    elif fault == "wrong_number":  # ten times the first documented quantity
                        wording = re.sub(r"(?<![\w.-])(\d+(?:\.\d+)?)(?= ?[°%A-Za-zµ])", lambda m: f"{float(m[1]) * 10:g}", wording, count=1)
                    requirements.append(dict(
                        module_id=module, group_label=title, statement=wording, verbatim_limits=[], exceptions=[],
                        source_section=number, source_page=1, presentation="checklist", visual_asset_ids=[],
                        **(dict(include_in_ppt=False, exclusion_reason="Scripted exclusion") if fault == "exclude" else {})))
            return dict(requirements=[] if fault == "empty" else requirements, annexures=[])
        if tool == "ChunkAnnexuresResponse":
            number, heading, _ = next(row["annexure"] for row in DOCUMENTS.values()
                                      if "annexure" in row and row["annexure"][1].split(":")[0] in text)
            form, title = heading.split(": ", 1)
            return dict(annexures=[dict(annexure_id=form, title=title, annexure_type="blank_form", purpose=title,
                                        source=dict(section=number, page=int(re.search(r"Page Range: (\d+)", text)[1])),
                                        related_module_ids=["M07"])])
        payload = json.loads(text)
        if tool == "IndexedTrainingSelection":
            rows = [dict(id=row["id"], span_id=row["span_id"],
                         disposition="SUPPORTING_REFERENCE" if row["module"] == "annex" else "TEACH_DIRECTLY")
                    for row in payload["targets"]]
            for row, target in zip(rows, payload["targets"], strict=True):
                if any(part in target["text"] for part in self.omit):
                    row["disposition"] = "EXCLUDE_NON_INSTRUCTIONAL"
            if fault == "missing":
                rows.pop()
            elif fault == "foreign":
                rows[0]["id"] = "E99"
            return {"items": rows}
        if tool == "DesignResponses":
            rows = [dict(requirement_id=row["requirement_id"], evidence_ids=row["evidence_ids"],
                         objective=row["objective_options"][-1], strategy=row["strategy_options"][0],
                         lines=row["verified_concise_option"], join_previous=False, introduce_early=False)
                    for row in payload["targets"]]
            if fault == "changed_number":
                rows[0]["lines"] = ["Operate within 99 mbar."]
            elif fault == "missing":
                rows.pop()
            elif fault == "foreign":
                rows[0]["requirement_id"] = "M99-REQ-001"
            return {"items": rows}
        spec = body["tools"][0]["function"]["parameters"]["properties"]
        decisions = {key: row["enum"][-1] for key, row in spec["decisions"]["properties"].items()}
        first = next(iter(decisions))
        if fault == "missing":
            decisions.pop(first)
        elif fault == "foreign":
            decisions["FOREIGN"] = "FOREIGN:A"
        elif fault == "invalid_option":
            decisions[first] = f"{first}:INVENTED"
        return {"request_id": "stale" if fault == "stale" else spec["request_id"]["enum"][0], "decisions": decisions}
