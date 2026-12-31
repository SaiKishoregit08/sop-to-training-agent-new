"""C05/T05 subcategory classifier (T05-01 through T05-08) and template loader."""

import json
import os
from pathlib import Path
import re
import time
from typing import Any, TypeVar

from pydantic import BaseModel, Field, ValidationError

from src.core.config import Settings
from src.core.llm_options import completion_options
from src.core.schemas import (
    Classification,
    IntermediateJSONPackage,
    StrictContractModel,
    SubcategoryCode,
    SUBCATEGORY_NAMES,
    TrainingRigor,
)
from src.ingestion.parser import ParsedSOPDocument

TEMPLATE_FILENAMES: dict[SubcategoryCode, str] = {
    "T05-01": "t05_01_equipment_operation.json",
    "T05-02": "t05_02_equipment_cleaning.json",
    "T05-03": "t05_03_laboratory_testing.json",
    "T05-04": "t05_04_sample_handling.json",
    "T05-05": "t05_05_manufacturing_operations.json",
    "T05-06": "t05_06_area_cleaning.json",
    "T05-07": "t05_07_maintenance.json",
    "T05-08": "t05_08_material.json",
}

DEFAULT_TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates" / "categories"

_CLASSIFICATION_SYSTEM_PROMPT = """You are a Pharmaceutical & Life Sciences GxP SOP classifier.
Classify each SOP into exactly one active C05/T05 subcategory below, or mark it out of scope.
Choose the category describing the SOP's primary controlled procedure, not incidental mentions.

ACTIVE SUBCATEGORIES:
- T05-01 — Equipment Operation: routine operation of laboratory or production equipment, such as centrifuges, incubators, and autoclaves.
- T05-02 — Equipment Cleaning and Disinfection: cleaning, disinfection, and sanitization of equipment and glassware.
- T05-03 — Laboratory Testing and Analysis: laboratory and analytical testing, including reagent preparation directly supporting analysis.
- T05-04 — Sample Collection and Handling: sample collection, sample preparation, and sample transportation.
- T05-05 — Manufacturing and Production Operations: batch manufacturing, material dispensing, mixing, and granulation.
- T05-06 — Production and Laboratory Area Cleaning: cleanroom, production-area, and laboratory-area cleaning and housekeeping.
- T05-07 — Equipment Routine Maintenance: routine equipment inspection, preventive maintenance, and readiness checks.
- T05-08 — Material and Product Handling: receiving, staging, storage, transfer, and handling of raw materials or products.

DISAMBIGUATION:
- Routine equipment use is T05-01; equipment cleaning is T05-02; equipment inspection/maintenance is T05-07.
- Cleaning an instrument or glassware is T05-02; cleaning a room, cleanroom, or production/lab area is T05-06.
- Analytical testing and analysis is T05-03; collecting/preparing/transferring samples as samples is T05-04.
- Manufacturing execution (dispensing, mixing, granulation, batch operations) is T05-05; material/product receiving, storage, or transfer outside manufacturing execution is T05-08.
- For a multi-topic SOP, classify by its primary controlled procedure and cite the evidence. If no primary category is clear, or evidence is insufficient/conflicting, set is_in_scope=false and subcategory_code=null. Do not guess.
- SOPs outside these eight categories (including clinical, pharmacovigilance, IT/CSV, and other non-T05 procedures) are out of scope. For out-of-scope cases set is_in_scope=false, subcategory_code=null, and explain in out_of_scope_reason."""


TModel = TypeVar("TModel", bound=BaseModel)

_RETRY_DELAY_RE = re.compile(
    r"retry(?:\s+in|Delay['\":\s]+)\s*(\d+(?:\.\d+)?)\s*s",
    flags=re.IGNORECASE,
)
_RATE_LIMIT_ERROR_NAMES = frozenset(
    {"RateLimitError", "InstructorRetryException", "APIStatusError"}
)


class ClassificationError(ValueError):
    """Raised when an SOP is out of Phase 1 scope or below confidence threshold."""


class LLMRateLimitError(RuntimeError):
    """Raised when upstream LLM rate-limit (HTTP 429) retries are exhausted."""


class LLMProviderError(RuntimeError):
    """Raised when an LLM provider request fails for a non-rate-limit reason."""


class LLMResponseValidationError(LLMProviderError):
    """Raised when the provider repeatedly returns content that fails the requested schema."""


def _iter_exception_chain(exc: BaseException) -> list[BaseException]:
    """Flatten cause, context, and Instructor failed_attempts exceptions for inspection."""
    seen: set[int] = set()
    queue: list[BaseException] = [exc]
    collected: list[BaseException] = []
    while queue:
        current = queue.pop(0)
        obj_id = id(current)
        if obj_id in seen:
            continue
        seen.add(obj_id)
        collected.append(current)
        for nested in (current.__cause__, current.__context__):
            if nested is not None:
                queue.append(nested)
        for attempt in getattr(current, "failed_attempts", None) or ():
            attempt_exc = getattr(attempt, "exception", None)
            if isinstance(attempt_exc, BaseException):
                queue.append(attempt_exc)
    return collected


def _is_rate_limit_error(exc: BaseException) -> bool:
    """Return True when exc or any wrapped cause represents an HTTP 429 rate limit."""
    for err in _iter_exception_chain(exc):
        if getattr(err, "status_code", None) == 429:
            return True
        if type(err).__name__ == "RateLimitError":
            return True
        if type(err).__name__ in _RATE_LIMIT_ERROR_NAMES:
            lowered = str(err).lower()
            if "429" in lowered or "rate limit" in lowered or "ratelimit" in lowered or "resource_exhausted" in lowered:
                return True
    return False


def _upstream_status_code(exc: BaseException) -> int | None:
    """Find an HTTP status code in wrapped Instructor/OpenAI exceptions."""
    for err in _iter_exception_chain(exc):
        status = getattr(err, "status_code", None)
        if isinstance(status, int):
            return status
    return None


def _structured_validation_failure(exc: BaseException) -> str | None:
    """Describe nested Pydantic validation failures without including rejected input values."""
    chain = _iter_exception_chain(exc)
    validation_error = next(
        (err for err in chain if isinstance(err, ValidationError)),
        None,
    )
    if validation_error is not None:
        issue_messages: list[str] = []
        for issue in validation_error.errors(include_input=False, include_context=False):
            location = ".".join(str(part) for part in issue.get("loc", ())) or "response"
            issue_messages.append(f"{location}: {issue.get('msg', 'invalid value')}")
            if len(issue_messages) == 5:
                break
        return "; ".join(issue_messages) or "response did not satisfy the schema"

    if any(
        "validationerror" in f"{type(err).__name__} {err}".casefold()
        for err in chain
    ):
        return "Instructor exhausted its retries after structured response validation failures"
    return None


def _extract_retry_delay_seconds(
    exc: BaseException,
    attempt: int,
    base_delay_seconds: float,
) -> float:
    """Determine wait duration from Retry-After headers, error text, or exponential backoff."""
    for err in _iter_exception_chain(exc):
        response = getattr(err, "response", None)
        headers = getattr(response, "headers", None)
        if headers is not None:
            retry_after = headers.get("retry-after") or headers.get("Retry-After")
            if retry_after is not None:
                try:
                    parsed = float(str(retry_after).strip())
                    if parsed > 0:
                        return min(parsed + 1.0, 90.0)
                except ValueError:
                    pass
        match = _RETRY_DELAY_RE.search(str(err))
        if match:
            parsed = float(match.group(1))
            if parsed > 0:
                return min(parsed + 1.0, 90.0)
    if base_delay_seconds <= 0:
        return 0.0
    return min(base_delay_seconds * (2**attempt), 60.0)


def call_structured_completion(
    client: Any,
    *,
    settings: Settings,
    response_model: type[TModel],
    messages: list[dict[str, str]],
) -> TModel:
    """Execute a structured Instructor completion with exponential backoff on HTTP 429."""
    max_retries = settings.llm_rate_limit_max_retries
    base_delay = settings.llm_rate_limit_base_delay_seconds
    request_options = completion_options(settings.llm_provider, settings.llm_model)

    for attempt in range(max_retries + 1):
        try:
            return client.chat.completions.create(
                model=settings.llm_model,
                response_model=response_model,
                messages=messages,
                **request_options,
            )
        except Exception as exc:
            if not _is_rate_limit_error(exc):
                validation_detail = _structured_validation_failure(exc)
                if validation_detail is not None:
                    raise LLMResponseValidationError(
                        f"LLM provider output failed structured validation for "
                        f"'{response_model.__name__}' after Instructor retries: {validation_detail}. "
                        "Check the model's structured-output support and the requested response schema."
                    ) from exc
                status = _upstream_status_code(exc)
                if status in (401, 403):
                    message = f"LLM provider rejected authentication (HTTP {status}); check LLM_API_KEY."
                elif status == 400:
                    message = (
                        "LLM provider rejected the structured request (HTTP 400); "
                        "check that LLM_MODEL and LLM_BASE_URL match the selected provider."
                    )
                elif status == 404:
                    message = (
                        "LLM provider could not find the configured model or endpoint (HTTP 404); "
                        "check LLM_MODEL and LLM_BASE_URL."
                    )
                elif status is not None:
                    message = f"LLM provider request failed with HTTP {status}."
                else:
                    message = "Could not connect to the configured LLM provider; check LLM_BASE_URL and network access."
                raise LLMProviderError(message) from exc
            if attempt >= max_retries:
                raise LLMRateLimitError(
                    f"LLM rate limit (429) persisted after {max_retries + 1} attempts "
                    "for the configured model."
                ) from exc
            delay = _extract_retry_delay_seconds(exc, attempt, base_delay)
            if delay > 0:
                time.sleep(delay)

    raise AssertionError("Unreachable rate-limit retry loop exit.")


class LLMClassificationResponse(StrictContractModel):
    """Structured Instructor response model for SOP classification."""

    is_in_scope: bool
    subcategory_code: SubcategoryCode | None
    matched_topics: list[str]
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str
    training_rigor: TrainingRigor | None = None
    out_of_scope_reason: str | None = None


def create_instructor_client(settings: Settings, *, http_client: Any = None) -> Any:
    """Create an Instructor-wrapped OpenAI or AzureOpenAI client lazily."""
    if not settings.llm_api_key.strip():
        raise ValueError("LLM_API_KEY must be configured before constructing an LLM client.")

    import instructor
    from openai import AzureOpenAI, OpenAI

    if settings.llm_provider.lower() == "azure":
        if not settings.llm_base_url:
            raise ValueError("LLM_BASE_URL (azure_endpoint) is required for Azure OpenAI.")
        raw_client = AzureOpenAI(
            api_key=settings.llm_api_key,
            azure_endpoint=settings.llm_base_url,
            api_version=os.getenv("LLM_API_VERSION", "2024-10-21"),
            http_client=http_client,
        )
    else:
        raw_client = OpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            http_client=http_client,
        )
    return instructor.from_openai(raw_client)


def load_category_template(
    subcategory_code: SubcategoryCode,
    templates_dir: Path | None = None,
) -> IntermediateJSONPackage:
    """Load and validate the category JSON skeleton selected by subcategory code."""
    resolved_dir = templates_dir or DEFAULT_TEMPLATES_DIR
    template_path = resolved_dir / TEMPLATE_FILENAMES[subcategory_code]
    with template_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    template = IntermediateJSONPackage.model_validate(payload)
    if template.classification.subcategory_code != subcategory_code:
        raise ValueError(
            f"Category template '{template_path.name}' declares "
            f"{template.classification.subcategory_code}; expected {subcategory_code}."
        )
    return template


def _build_classification_user_prompt(parsed_doc: ParsedSOPDocument) -> str:
    """Build bounded classification evidence from metadata, headings, and section excerpts."""
    headings: list[str] = []
    seen_headings: set[tuple[str, str]] = set()
    for chunk in parsed_doc.chunks:
        pair = (chunk.section_number, chunk.section_title)
        if pair not in seen_headings:
            seen_headings.add(pair)
            headings.append(f"- {chunk.section_number}: {chunk.section_title}")

    headings_block = "\n".join(headings) if headings else "- (No numbered headings detected)"
    front_matter = parsed_doc.front_matter_markdown.strip() or "(Empty front matter)"

    chunks = [chunk for chunk in parsed_doc.chunks if chunk.content_markdown.strip()]
    if len(chunks) > 8:
        indices = [round(i * (len(chunks) - 1) / 7) for i in range(8)]
        evidence_chunks = [chunks[index] for index in dict.fromkeys(indices)]
    else:
        evidence_chunks = chunks
    excerpt_blocks: list[str] = []
    remaining_chars = 9000
    for chunk in evidence_chunks:
        if remaining_chars <= 0:
            break
        excerpt = chunk.content_markdown.strip()[: min(1100, remaining_chars)]
        excerpt_blocks.append(
            f"[{chunk.section_number}: {chunk.section_title}; pages "
            f"{chunk.page_start}-{chunk.page_end}]\n{excerpt}"
        )
        remaining_chars -= len(excerpt)
    excerpts = "\n\n".join(excerpt_blocks) or "(No section excerpts available)"

    return (
        f"Source Filename: {parsed_doc.quality_report.source_filename}\n"
        f"Total Pages: {parsed_doc.quality_report.total_pages}\n\n"
        f"=== SECTION HEADINGS ===\n{headings_block}\n\n"
        f"=== FRONT MATTER ===\n{front_matter}\n\n"
        f"=== REPRESENTATIVE SECTION EXCERPTS (classification evidence only) ===\n{excerpts}"
    )


def classify_sop(
    parsed_doc: ParsedSOPDocument,
    settings: Settings,
    llm_client: Any = None,
    min_confidence: float = 0.6,
) -> Classification:
    """Classify a parsed SOP into T05-01..T05-08, failing closed if out of scope."""
    client = llm_client if llm_client is not None else create_instructor_client(settings)
    user_prompt = _build_classification_user_prompt(parsed_doc)

    response: LLMClassificationResponse = call_structured_completion(
        client,
        settings=settings,
        response_model=LLMClassificationResponse,
        messages=[
            {"role": "system", "content": _CLASSIFICATION_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    )

    if not response.is_in_scope or response.subcategory_code is None:
        reason = response.out_of_scope_reason or response.rationale
        raise ClassificationError(
            f"SOP '{parsed_doc.quality_report.source_filename}' rejected as out of Phase 1 "
            f"(T05-01 through T05-08) scope: {reason}"
        )

    if response.confidence < min_confidence:
        raise ClassificationError(
            f"Classification confidence {response.confidence:.2f} is below minimum threshold "
            f"{min_confidence:.2f} for '{parsed_doc.quality_report.source_filename}': "
            f"{response.rationale}"
        )

    return Classification(
        category_code="C05",
        structure_code="T05",
        category_name="Manufacturing and Laboratory",
        subcategory_code=response.subcategory_code,
        subcategory_name=SUBCATEGORY_NAMES[response.subcategory_code],
        matched_topics=response.matched_topics,
        confidence=response.confidence,
        rationale=response.rationale,
        training_rigor=response.training_rigor,
    )
