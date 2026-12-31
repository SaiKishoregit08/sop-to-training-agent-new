"""One spending ledger and transport boundary for every agent in a hybrid execution.

Requests are reserved on disk before dispatch and settled from the provider's reported usage. The
ledger is enforced at the HTTP transport, so no agent, SDK or repair path can bypass it.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import perf_counter
from typing import Callable, Literal

import httpx
from pydantic import AwareDatetime, Field

from src.core.config import Settings
from src.core.llm_options import completion_options
from src.first_stage.classifier import (
    LLMResponseValidationError, _structured_validation_failure, create_instructor_client,
)
from src.prompt_engine.training_intelligence.contracts import Frozen
from src.prompt_engine.training_intelligence.design_contracts import DesignBudget
from .master_contracts import Agent, Digest, ProviderBudget, ProviderReport


MODEL = "gpt-5.6-luna"
# Worst-case output reserved for one response of each agent.
OUTPUT_LIMIT = {"first_stage": 4000, "selection": 3600, "instruction": 1800,
                "presentation": 900, "narration": 900, "assessment": 900}
Phase = Literal["initial", "repair"]


class ProviderDenied(PermissionError):
    """The request was refused locally. Nothing was sent."""


class LiveAuthorization(Frozen):
    """Written approval for one frozen candidate, named documents and an exact ceiling."""
    version: Literal["1.0"] = "1.0"
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{2,63}$")
    model: Literal["gpt-5.6-luna"]
    candidate: Digest = Field(pattern=r"^[a-f0-9]{64}$")
    documents: tuple[Digest, ...] = Field(min_length=1)
    budget: ProviderBudget
    expires_at: AwareDatetime
    approved_by: str = Field(min_length=2, max_length=120)

    def check(self, *, candidate, documents, now=None):
        if self.candidate != candidate:
            raise ProviderDenied("live_authorization_candidate_changed")
        if self.expires_at <= (now or datetime.now(timezone.utc)):
            raise ProviderDenied("live_authorization_expired")
        if not documents or set(documents) - set(self.documents):
            raise ProviderDenied("document_not_authorized_for_transmission")


@dataclass(frozen=True)
class ProviderAccess:
    """How AI agents may reach a model. A supplied transport is a local mock. None means the network."""
    settings: Settings
    transport: httpx.BaseTransport | None = None
    authorization: LiveAuthorization | None = None
    meter: Path | None = None

    @property
    def kind(self):
        return "sdk_mock" if self.transport is not None else "live"


def _replace(path, value):
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=1).encode())
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if temp and temp.exists():
            temp.unlink()


@contextmanager
def _exclusive(path):
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield


_FIELDS = ("requests", "repair_requests", "estimated_input", "max_output")


class AuthorizationMeter:
    """Worst-case reservations against one authorization, shared by concurrent executions."""
    def __init__(self, folder, authorization):
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"authorization-{authorization.id}.json"
        self.authorization = authorization

    def charge(self, amounts):
        with _exclusive(self.path.with_suffix(".lock")):
            used = json.loads(self.path.read_bytes()) if self.path.exists() else dict.fromkeys(_FIELDS, 0)
            total = {key: used[key] + amounts[key] for key in _FIELDS}
            if any(total[key] > getattr(self.authorization.budget, key) for key in _FIELDS):
                raise ProviderDenied("authorized_budget_exhausted")
            _replace(self.path, total)


@dataclass
class ExecutionLedger:
    """Durable per-execution reservations. A resumed run replays answers it already paid for."""
    path: Path
    ceiling: ProviderBudget
    kind: Literal["sdk_mock", "live"]
    meter: AuthorizationMeter | None = None
    cancelled: Callable[[], bool] = lambda: False
    rows: list[dict] = field(default_factory=list)
    allotments: dict[str, ProviderBudget] = field(default_factory=dict)
    denied: int = 0
    replayed: int = 0
    stopped: str | None = None

    def __post_init__(self):
        if self.path.exists():
            saved = json.loads(self.path.read_bytes())
            if saved["ceiling"] != self.ceiling.model_dump() or saved["kind"] != self.kind:
                raise ValueError("Resume does not match the execution ledger")
            self.rows, self.denied = saved["rows"], saved["denied"]
            self.replayed, self.stopped = saved["replayed"], saved["stopped"]
            for row in self.rows:
                # The process ended after dispatch. The outcome and its cost are unknown.
                if row["status"] == "reserved":
                    row["status"] = "unknown"

    def save(self):
        _replace(self.path, dict(ceiling=self.ceiling.model_dump(), kind=self.kind, rows=self.rows,
                                 denied=self.denied, replayed=self.replayed, stopped=self.stopped))

    def allot(self, agent: Agent, budget: ProviderBudget):
        """Size one agent's share from the verified artifact it is about to process."""
        self.allotments[agent] = budget

    def _spent(self, agent=None):
        rows = [row for row in self.rows if agent is None or row["agent"] == agent]
        return dict(requests=len(rows), repair_requests=sum(row["phase"] == "repair" for row in rows),
                    # Reported usage replaces the reservation. Unknown usage keeps the full reservation.
                    estimated_input=sum(row["estimated_input"] if row["input_tokens"] is None
                                        else row["input_tokens"] for row in rows),
                    max_output=sum(row["reserved_output"] if row["output_tokens"] is None
                                   else row["output_tokens"] for row in rows))

    def remaining(self, agent=None):
        limits = [(self.ceiling, self._spent())]
        if agent is not None:
            limits.append((self.allotments[agent], self._spent(agent)))
        return {key: max(0, min(getattr(limit, key) - spent[key] for limit, spent in limits)) for key in _FIELDS}

    def deny(self, reason):
        self.denied += 1
        self.save()
        raise ProviderDenied(reason)

    def reserve(self, agent, phase, digest, estimated, limit):
        """Return a saved answer for an identical request, or a durable reservation for a new one."""
        for row in self.rows:
            if row["request_digest"] == digest:
                if row["status"] != "settled":
                    self.deny("duplicate_dispatch")
                self.replayed += 1
                self.save()
                return row, json.loads(self._body(digest).read_bytes())
        if self.stopped:
            self.deny(self.stopped)
        if self.cancelled():
            self.deny("execution_cancelled")
        amounts = dict(requests=1, repair_requests=int(phase == "repair"), estimated_input=estimated, max_output=limit)
        left = self.remaining(agent)
        if any(amounts[key] > left[key] for key in _FIELDS):
            self.deny("execution_budget_exhausted")
        if self.meter:
            try:
                self.meter.charge(amounts)
            except ProviderDenied as exc:
                self.deny(str(exc))
        row = dict(sequence=len(self.rows) + 1, agent=agent, phase=phase, request_digest=digest,
                   estimated_input=estimated, reserved_output=limit, status="reserved", http_status=None,
                   returned_model=None, input_tokens=None, output_tokens=None, seconds=None)
        self.rows.append(row)
        self.save()
        return row, None

    def _body(self, digest):
        return self.path.with_name(f"provider-response-{digest}.json")

    def settle(self, row, status, body, seconds):
        row.update(http_status=status, seconds=round(seconds, 4), status="settled" if status == 200 else "failed")
        if isinstance(body, dict):
            row["returned_model"] = body.get("model")
            usage = body.get("usage")
            if isinstance(usage, dict) and all(type(usage.get(key)) is int and usage[key] >= 0
                                               for key in ("prompt_tokens", "completion_tokens")):
                row.update(input_tokens=usage["prompt_tokens"], output_tokens=usage["completion_tokens"])
        elif status == 200:
            row["status"] = "failed"
        if status == 200 and row["returned_model"] != MODEL:
            row["status"], self.stopped = "failed", "provider_model_mismatch"
        elif 400 <= status < 500:
            self.stopped = f"provider_rejected_{status}"
        self._stop_after_repeated_failure()
        if row["status"] == "settled":
            _replace(self._body(row["request_digest"]), body)
        self.save()

    def lost(self, row, seconds):
        row.update(status="unknown", seconds=round(seconds, 4))
        self._stop_after_repeated_failure()
        self.save()

    def _stop_after_repeated_failure(self):
        if not self.stopped and len(self.rows) > 1 and all(r["status"] in {"failed", "unknown"} for r in self.rows[-2:]):
            self.stopped = "provider_unavailable"

    def report(self):
        agents = {}
        for row in self.rows:
            entry = agents.setdefault(row["agent"], dict(requests=0, repairs=0, input_tokens=0, output_tokens=0))
            entry["requests"] += 1
            entry["repairs"] += row["phase"] == "repair"
            entry["input_tokens"] += row["input_tokens"] or 0
            entry["output_tokens"] += row["output_tokens"] or 0
        return ProviderReport(
            transport=self.kind, requests=len(self.rows), repairs=sum(r["phase"] == "repair" for r in self.rows),
            replayed=self.replayed, denied=self.denied, stopped=self.stopped, by_agent=agents,
            reserved_input=sum(r["estimated_input"] for r in self.rows),
            reserved_output=sum(r["reserved_output"] for r in self.rows),
            input_tokens=sum(r["input_tokens"] or 0 for r in self.rows),
            output_tokens=sum(r["output_tokens"] or 0 for r in self.rows),
            unknown_usage=sum(r["input_tokens"] is None for r in self.rows))


class LedgerTransport(httpx.BaseTransport):
    """Reserve, dispatch once and settle. Identical requests are answered from the ledger."""
    def __init__(self, inner, ledger, agent, phase):
        self.inner, self.ledger, self.agent, self.phase = inner, ledger, agent, phase

    def handle_request(self, request):
        content = request.read()
        body = json.loads(content)
        limit = body.get("max_completion_tokens", body.get("max_tokens"))
        if body.get("model") != MODEL or type(limit) is not int or limit < 1:
            self.ledger.deny("unapproved_model_or_unbounded_output")
        digest = sha256(json.dumps([request.url.host, request.url.path, body], sort_keys=True).encode()).hexdigest()
        row, saved = self.ledger.reserve(self.agent, self.phase(), digest, (len(content) + 1) // 2 + 300, limit)
        if saved is not None:
            return httpx.Response(200, json=saved, request=request)
        started = perf_counter()
        try:
            response = self.inner.handle_request(request)
            response.read()
        except Exception:
            self.ledger.lost(row, perf_counter() - started)
            raise
        try:
            parsed = response.json()
        except ValueError:
            parsed = None
        self.ledger.settle(row, response.status_code, parsed, perf_counter() - started)
        if self.ledger.stopped == "provider_model_mismatch":
            raise ProviderDenied(self.ledger.stopped)
        return httpx.Response(response.status_code, content=response.content, request=request,
                              headers={"content-type": response.headers.get("content-type", "application/json")})

    def close(self):
        self.inner.close()


class FirstStageClient:
    """Instructor-compatible client for the production classifier and mapper, without hidden retries."""
    def __init__(self, client, state, *, repairs):
        self._client, self._state, self._repairs = client, state, repairs
        self.chat = self.completions = self

    def create(self, *, response_model, messages, **options):
        options.update(completion_options("openai", MODEL, limit=OUTPUT_LIMIT["first_stage"]))
        self._state["phase"] = "initial"
        try:
            return self._client.chat.completions.create(
                response_model=response_model, messages=messages, timeout=75, max_retries=0, **options)
        except Exception as exc:
            problem = _structured_validation_failure(exc)
            if problem is None or self._repairs < 1:
                raise
            self._repairs -= 1
            self._state["phase"] = "repair"
            correction = {"role": "user", "content": (
                f"The previous {response_model.__name__} did not satisfy its schema: {problem}. "
                "Return the complete corrected object. Use only the source evidence above.")}
            try:
                return self._client.chat.completions.create(
                    response_model=response_model, messages=[*messages, correction], timeout=75,
                    max_retries=0, **options)
            except Exception as final:
                if _structured_validation_failure(final) is None:
                    raise
                raise LLMResponseValidationError(
                    f"{response_model.__name__} remained invalid after one scoped correction.") from final


class Gateway:
    """Construct the existing agent providers on the shared ledger."""
    def __init__(self, access: ProviderAccess, ledger: ExecutionLedger):
        self.access, self.ledger = access, ledger
        self.settings = access.settings.model_copy(update={
            "llm_model": MODEL, "llm_provider": "openai", "llm_rate_limit_max_retries": 0})

    def _client(self, agent, phase):
        inner = self.access.transport or httpx.HTTPTransport()
        http = httpx.Client(transport=LedgerTransport(inner, self.ledger, agent, phase),
                            timeout=75, follow_redirects=False)
        client = create_instructor_client(self.settings, http_client=http)
        client.client.max_retries = 0
        return client

    def allot(self, agent, *, requests, repairs, items_per_call=4):
        """Dynamic share: measured work for this document, limited by what the execution has left."""
        left = {key: getattr(self.ledger.ceiling, key) - value for key, value in self.ledger._spent().items()}
        total = min(requests + repairs, left["requests"])
        repairs = min(repairs, left["repair_requests"], total)
        if total < 1 or min(left["estimated_input"], left["max_output"]) < 1:
            return None
        self.ledger.allot(agent, ProviderBudget(
            requests=total, repair_requests=repairs, estimated_input=left["estimated_input"],
            max_output=min(left["max_output"], total * OUTPUT_LIMIT[agent])))
        budget = self.ledger.allotments[agent]
        return DesignBudget(requests=total, repair_requests=repairs, estimated_input=budget.estimated_input,
                            max_output=budget.max_output, output_per_call=OUTPUT_LIMIT[agent],
                            items_per_call=items_per_call)

    def first_stage(self, *, repairs):
        state = {"phase": "initial"}
        return FirstStageClient(self._client("first_stage", lambda: state["phase"]), state, repairs=repairs)

    def provider(self, agent, factory):
        """`factory(settings, client)` returns one of the existing providers."""
        holder = {}
        client = self._client(agent, lambda: "repair" if holder["provider"].phase == "repair" else "initial")
        holder["provider"] = factory(self.settings, client)
        return holder["provider"]


def redacted_error(exc):
    """Name the failure without echoing provider text, prompts or credentials."""
    text = str(exc)
    return text if isinstance(exc, ProviderDenied) and re.fullmatch(r"[a-z0-9_]{3,64}", text) else type(exc).__name__
