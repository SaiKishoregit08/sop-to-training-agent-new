"""Fail-closed approval and training eligibility gate for the Prompt Engine."""

from src.core.config import Settings
from src.core.schemas import (
    IntermediateJSONPackage,
    RequirementItem,
    StrictContractModel,
)

DRAFT_WATERMARK_BANNER = "NOT APPROVED / INTERNAL REVIEW"


class EligibilityError(ValueError):
    """Raised when an SOP fails the fail-closed training eligibility gate."""


class EligibilityDecision(StrictContractModel):
    """Deterministic eligibility output consumed by paginator and validation gate."""

    allowed: bool
    is_draft_override: bool
    watermark_banner: str
    eligible_requirements_by_module: dict[str, list[RequirementItem]]
    excluded_req_ids: list[str]


def evaluate_eligibility(
    package: IntermediateJSONPackage,
    settings: Settings,
) -> EligibilityDecision:
    """Evaluate GxP approval status and filter eligible requirements per module."""
    review = package.review_status
    is_approved = review.approval_status == "APPROVED" and review.is_training_eligible

    if is_approved:
        is_draft_override = False
        watermark_banner = ""
    elif settings.allow_unapproved_draft_review:
        is_draft_override = True
        watermark_banner = DRAFT_WATERMARK_BANNER
    else:
        reasons = "; ".join(review.blocking_reasons) if review.blocking_reasons else "None provided"
        raise EligibilityError(
            f"SOP '{package.document_metadata.sop_id}' blocked by fail-closed eligibility gate: "
            f"approval_status='{review.approval_status}', "
            f"is_training_eligible={review.is_training_eligible}, "
            f"blocking_reasons=[{reasons}]."
        )

    eligible_by_module: dict[str, list[RequirementItem]] = {}
    excluded_req_ids: list[str] = []

    for module in package.modules:
        included: list[RequirementItem] = []
        for req in module.requirements:
            if req.eligibility.include_in_ppt:
                included.append(req)
            else:
                excluded_req_ids.append(req.req_id)
        eligible_by_module[module.module_id] = included

    return EligibilityDecision(
        allowed=True,
        is_draft_override=is_draft_override,
        watermark_banner=watermark_banner,
        eligible_requirements_by_module=eligible_by_module,
        excluded_req_ids=excluded_req_ids,
    )
