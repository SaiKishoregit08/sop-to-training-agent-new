"""Request-bound tool schema and independent decoding for the shadow adviser."""
from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Literal


PROTOCOL = "1.4"
TOOL_NAME = "select_presentation_options"
Finding = Literal["tool_response", "invalid_json", "stale_request", "response_fields",
                  "missing_scope", "duplicate_scope", "foreign_scope", "invalid_option"]


class _Object(dict):
    def __init__(self, pairs):
        super().__init__(pairs)
        seen = set()
        self.duplicates = set()
        for key, _ in pairs:
            if key in seen:
                self.duplicates.add(key)
            seen.add(key)


@dataclass(frozen=True)
class BoundResponse:
    request_id: str
    accepted: dict[str, str]
    findings: tuple[tuple[str, Finding], ...]
    raw_arguments: str | None = None

    @property
    def complete(self):
        return not self.findings


class BoundRequest:
    def __init__(self, payload):
        blocks = payload["blocks"]
        if not blocks or any(not options for options in blocks.values()):
            raise ValueError("A presentation decision requires at least one scope and option")
        if payload["repair"] and set(payload["repair"]) != set(blocks):
            raise ValueError("Repair findings must match the requested scopes")
        context = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.id = sha256(context.encode()).hexdigest()[:20]
        self.options = {scope: {f"{scope}:{option}": option for option in options}
                        for scope, options in blocks.items()}

    @property
    def tool(self):
        decisions = {scope: {"type": "string", "enum": list(options)}
                     for scope, options in self.options.items()}
        return {"type": "function", "function": {
            "name": TOOL_NAME, "strict": True,
            "description": "Return one certified option per required scope.",
            "parameters": {
                "type": "object", "additionalProperties": False,
                "properties": {
                    "request_id": {"type": "string", "enum": [self.id]},
                    "decisions": {"type": "object", "additionalProperties": False,
                                  "properties": decisions, "required": list(decisions)},
                },
                "required": ["request_id", "decisions"],
            },
        }}

    def failure(self, finding: Finding, raw=None):
        return BoundResponse(self.id, {}, (("", finding),), raw)

    def decode_completion(self, completion):
        if len(completion.choices) != 1:
            return self.failure("tool_response")
        choice = completion.choices[0]
        calls = choice.message.tool_calls or ()
        if (choice.finish_reason not in {"tool_calls", "stop"} or choice.message.refusal
                or len(calls) != 1 or calls[0].type != "function" or calls[0].function.name != TOOL_NAME):
            return self.failure("tool_response")
        return self.decode(calls[0].function.arguments)

    def decode(self, raw):
        try:
            data = json.loads(raw, object_pairs_hook=_Object)
        except (TypeError, ValueError):
            return self.failure("invalid_json", raw)
        if not isinstance(data, _Object) or data.duplicates or set(data) != {"request_id", "decisions"}:
            return self.failure("response_fields", raw)
        if data["request_id"] != self.id:
            return self.failure("stale_request", raw)
        decisions = data["decisions"]
        if not isinstance(decisions, _Object):
            return self.failure("response_fields", raw)
        accepted, findings = {}, []
        for scope in sorted(decisions.keys() - self.options.keys()):
            findings.append((scope, "foreign_scope"))
        for scope, options in self.options.items():
            value = decisions.get(scope)
            if scope in decisions.duplicates:
                findings.append((scope, "duplicate_scope"))
            elif scope not in decisions:
                findings.append((scope, "missing_scope"))
            elif not isinstance(value, str) or value not in options:
                findings.append((scope, "invalid_option"))
            else:
                accepted[scope] = options[value]
        return BoundResponse(self.id, accepted, tuple(findings), raw)
