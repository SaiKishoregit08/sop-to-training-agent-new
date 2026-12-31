"""Versioned, local shadow orchestration contracts."""
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from src.assessment.shadow import Scope
from src.branding.schemas import BrandingSnapshot
from src.prompt_engine.training_intelligence.contracts import Frozen
from src.voice_generator.src.voice_engine.shadow_audio import AudioOptions
from src.voice_generator.src.voice_engine.shadow_narration import NarrationOptions


Stage = Literal["source", "selection", "instruction", "presentation", "static", "interactive", "assessment", "narration", "audio"]
Output = Literal["static", "interactive", "assessment", "narration", "audio"]
State = Literal["pending", "ready", "running", "validating", "correction_required", "correcting",
                "verified", "verified_fallback", "waiting_review", "blocked", "skipped", "cancelled", "failed"]
Status = Literal["running", "verified", "partial", "blocked", "cancelled"]
Digest = str

RELEASE_BLOCKERS = (
    "Phase 2.1 qualified instructional review",
    "Phase 3 qualified presentation review",
    "Seven-case slide optimization direction remains 36 versus 27",
    "Live global arrangement choice exercised on one multi-option case",
    "Phase 5 narration and Phase 6 assessment intelligence verification",
    "Phase 7 acceptance and separate production authorization",
)


class ResourceBudget(Frozen):
    stage_attempts: int = Field(18, ge=1, le=64)
    correction_attempts: int = Field(3, ge=0, le=8)
    advisory_requests: int = Field(0, ge=0, le=1)
    estimated_input: int = Field(0, ge=0, le=10000)
    reserved_output: int = Field(0, ge=0, le=1000)


class Request(Frozen):
    version: Literal["1.0", "1.1", "1.2"] = "1.0"
    mode: Literal["shadow"] = "shadow"
    outputs: tuple[Output, ...] = ()
    description: str = Field("", max_length=250)
    reuse: UUID | None = None
    allow_draft: bool = False
    max_per_slide: int = Field(5, ge=1, le=5)
    assessment_count: int | None = Field(None, ge=1, le=100)
    assessment_scope: Scope = "sop_knowledge"
    branding: BrandingSnapshot | None = None
    budget: ResourceBudget = ResourceBudget()
    narration: NarrationOptions | None = None
    audio: AudioOptions | None = None

    @model_validator(mode="after")
    def distinct_outputs(self):
        if len(set(self.outputs)) != len(self.outputs):
            raise ValueError("Requested outputs must be distinct")
        if self.version != "1.2" and self.assessment_scope != "sop_knowledge":
            raise ValueError("Training-aligned assessment requires shadow request version 1.2")
        if self.version=="1.0" and ("audio" in self.outputs or self.narration or self.audio):
            raise ValueError("Narration configuration requires shadow request version 1.1")
        if ("audio" in self.outputs) != (self.audio is not None):
            raise ValueError("Select audio and provide explicit local audio settings together")
        return self


class Capability(Frozen):
    stage: Stage
    roles: tuple[int, ...]
    contract: str
    dependencies: tuple[Stage, ...] = ()
    version: Literal["1.0", "1.1", "1.2"] = "1.0"
    policy: str
    legacy: bool = False


class ExecutionPlan(Frozen):
    version: Literal["1.0"] = "1.0"
    outputs: tuple[Output, ...]
    stages: tuple[Capability, ...]
    skipped: tuple[Stage, ...]
    rationale: str


class Finding(Frozen):
    stage: Stage
    validator: str
    code: str
    exception: str | None = None
    severity: Literal["error", "review"] = "error"
    correction_owner: Stage | None = None
    scope: tuple[Stage, ...] = ()
    evidence_ids: tuple[str, ...] = ()


class Artifact(Frozen):
    version: Literal["1.0"] = "1.0"
    stage: Stage
    compatibility: Digest
    digest: Digest
    parents: tuple[Digest, ...]


class StageResult(Frozen):
    state: State = "pending"
    history: tuple[State, ...] = ("pending",)
    findings: tuple[Finding, ...] = ()
    artifact: Artifact | None = None
    reuse: Literal["same_execution", "compatible_execution", "verified_import"] | None = None
    reuse_denials: tuple[str, ...] = ()
    seconds: float = 0
    attempts: int = 0


class Usage(Frozen):
    stage_attempts: int = 0
    correction_attempts: int = 0
    advisory_requests: int = 0
    estimated_input: int = 0
    reserved_output: int = 0
    paid_requests: Literal[0] = 0
    automatic_retries: Literal[0] = 0


class Execution(Frozen):
    version: Literal["1.0"] = "1.0"
    mode: Literal["shadow"] = "shadow"
    id: UUID
    input_fingerprint: Digest
    plan: ExecutionPlan
    request: Request
    stages: dict[Stage, StageResult]
    usage: Usage = Usage()
    status: Status = "running"
    delivered: tuple[Output, ...] = ()
    approval: str = "UNVERIFIED"
    release_blockers: tuple[str, ...] = RELEASE_BLOCKERS
