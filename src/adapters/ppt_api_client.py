"""Async httpx adapter client for the external PPT generation API."""

from typing import Any

import httpx
from pydantic import Field

from src.core.config import Settings
from src.core.schemas import (
    IntermediateJSONPackage,
    StrictContractModel,
    SubcategoryCode,
    VisualAsset,
)
from src.prompt_engine.paginator import SlidePlan


class PPTClientConfigError(ValueError):
    """Raised fail-closed when required external PPT API configuration is missing."""


class PPTAPIError(RuntimeError):
    """Raised when the external PPT API returns an error status or exhausts retries."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class PPTGenerationRequest(StrictContractModel):
    """Outbound payload sent to the external PPT generation API."""

    sop_id: str
    sop_title: str
    subcategory_code: SubcategoryCode
    total_slides: int = Field(..., ge=1)
    watermark_banner: str
    prompt_markdown: str
    fetch_images: bool = False
    visual_assets: list[VisualAsset]


class PPTGenerationResponse(StrictContractModel):
    """Normalized response returned by the external PPT generation API."""

    status: str
    job_id: str | None = None
    download_url: str | None = None
    slides_requested: int = Field(..., ge=1)
    provider_response: dict[str, Any]


def build_ppt_request(
    package: IntermediateJSONPackage,
    slide_plan: SlidePlan,
    compiled_prompt: str,
) -> PPTGenerationRequest:
    """Construct a Guardrail #6 compliant PPTGenerationRequest (fetch_images=False)."""
    return PPTGenerationRequest(
        sop_id=package.document_metadata.sop_id,
        sop_title=package.document_metadata.title,
        subcategory_code=package.classification.subcategory_code,
        total_slides=slide_plan.total_slides,
        watermark_banner=slide_plan.watermark_banner,
        prompt_markdown=compiled_prompt,
        fetch_images=False,
        visual_assets=package.visual_asset_manifest,
    )


class ExternalPPTAPIClient:
    """Fail-closed asynchronous httpx client for external PPT generation."""

    def __init__(
        self,
        settings: Settings,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_url = (settings.ppt_api_url or "").strip()
        self._api_key = (settings.ppt_api_key or "").strip()
        self._timeout_seconds = timeout_seconds
        self._max_retries = max(0, max_retries)
        self._transport = transport

    def validate_config(self) -> None:
        """Fail closed if PPT API URL or API key is missing."""
        if not self._api_url or not self._api_key:
            raise PPTClientConfigError(
                "External PPT API is not configured: both PPT_API_URL and PPT_API_KEY are required."
            )

    async def generate_presentation(
        self,
        request: PPTGenerationRequest,
    ) -> PPTGenerationResponse:
        """POST a compiled prompt payload to the external PPT API with bounded retries."""
        self.validate_config()
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = request.model_dump(mode="json")

        async with httpx.AsyncClient(
            timeout=self._timeout_seconds,
            transport=self._transport,
        ) as client:
            last_exc: Exception | None = None
            for attempt in range(self._max_retries + 1):
                try:
                    response = await client.post(
                        self._api_url,
                        json=payload,
                        headers=headers,
                    )
                except httpx.RequestError as exc:
                    last_exc = exc
                    if attempt < self._max_retries:
                        continue
                    raise PPTAPIError(
                        f"External PPT API request failed after {self._max_retries + 1} "
                        f"attempts: {exc}",
                        status_code=None,
                    ) from exc

                if 200 <= response.status_code < 300:
                    return self._parse_success_response(response, request.total_slides)

                is_transient = response.status_code == 429 or 500 <= response.status_code < 600
                if is_transient and attempt < self._max_retries:
                    continue

                raise PPTAPIError(
                    f"External PPT API returned HTTP {response.status_code}: {response.text}",
                    status_code=response.status_code,
                )

        raise PPTAPIError(
            f"External PPT API exhausted retries: {last_exc}",
            status_code=None,
        )

    @staticmethod
    def _parse_success_response(
        response: httpx.Response,
        slides_requested: int,
    ) -> PPTGenerationResponse:
        """Parse and normalize a 2xx JSON response from the external PPT API."""
        try:
            raw_data = response.json()
        except ValueError as exc:
            raise PPTAPIError(
                "External PPT API returned invalid JSON payload.",
                status_code=response.status_code,
            ) from exc

        data = raw_data if isinstance(raw_data, dict) else {"raw_response": raw_data}
        raw_job_id = data.get("job_id") if data.get("job_id") is not None else data.get("id")
        raw_url = data.get("download_url") if data.get("download_url") is not None else data.get("url")

        return PPTGenerationResponse(
            status=str(data.get("status") or "submitted"),
            job_id=str(raw_job_id) if raw_job_id is not None else None,
            download_url=str(raw_url) if raw_url is not None else None,
            slides_requested=slides_requested,
            provider_response=data,
        )
