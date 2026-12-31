"""Configurable Interaction Strategy Library and Vendor Capability Registry."""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from src.core.schemas import StrictContractModel

DEFAULT_INTERACTIVE_CONFIG_PATH = Path(__file__).resolve().parent / "interactive_config.json"

StrategyId = Literal["I01", "I02", "I03", "I04", "I05", "I06", "I07", "I08", "I09", "I10"]
ContentBucket = Literal[
    "responsibilities",
    "procedure_steps",
    "safety_and_precautions",
    "materials_and_consumables",
    "parameters_and_limits",
    "records_and_logs",
    "deviations_and_exceptions",
    "frequency_and_schedule",
    "acceptance_criteria",
    "references_and_definitions",
]
CriticalityLevel = Literal["K1", "K2", "K3", "K4"]
ComplexityLevel = Literal["X1", "X2", "X3", "X4"]
CapabilitySupport = Literal["supported", "unsupported", "unverified"]
VendorId = Literal[
    "microsoft_powerpoint_copilot",
    "copilot_create_interactive_slide",
    "gamma_ppt_api",
    "python_pptx_direct",
]


class InteractionStrategy(StrictContractModel):
    """Reusable definition of one learner-responsive interaction pattern."""

    strategy_id: StrategyId
    name: str
    description: str
    applicable_content_buckets: list[ContentBucket] = Field(min_length=1)
    suitable_learning_objectives: list[str] = Field(min_length=1)
    applicable_criticality: list[CriticalityLevel] = Field(min_length=1)
    applicable_complexity: list[ComplexityLevel] = Field(min_length=1)
    required_visual_elements: list[str] = Field(min_length=1)
    supported_learner_actions: list[str] = Field(min_length=1)
    click_modes: list[str] = Field(default_factory=list)
    expected_visual_responses: list[str] = Field(min_length=1)
    animation_behaviour: str
    feedback_behaviour: str
    navigation_and_reset_behaviour: str
    vendor_capability_requirements: list[str] = Field(min_length=1)
    supported_fallback_implementation: str


class ContentBucketMapping(StrictContractModel):
    """Configurable visual and interaction strategy mapping for a content bucket."""

    visual_strategy: str
    preferred_strategies: list[StrategyId] = Field(min_length=1)
    secondary_strategies: list[StrategyId] = Field(default_factory=list)
    allow_static_when_simple: bool = False


class VendorCapabilityProfile(StrictContractModel):
    """Capability matrix and honest fallback posture for a target PPT vendor."""

    vendor_id: VendorId
    display_name: str
    capabilities: dict[str, CapabilitySupport]
    preferred_fallback: str
    notes: str = ""


class InteractionConfig(StrictContractModel):
    """Validated top-level configuration for interactive instructional design."""

    schema_version: str
    strategies: list[InteractionStrategy] = Field(min_length=10)
    content_bucket_mappings: dict[ContentBucket, ContentBucketMapping]
    vendor_profiles: dict[VendorId, VendorCapabilityProfile]

    def strategy_map(self) -> dict[StrategyId, InteractionStrategy]:
        """Return strategies indexed by StrategyId."""
        return {item.strategy_id: item for item in self.strategies}

    def get_strategy(self, strategy_id: StrategyId) -> InteractionStrategy:
        """Look up a single strategy by ID."""
        return self.strategy_map()[strategy_id]

    def get_vendor_profile(self, vendor_id: VendorId = "microsoft_powerpoint_copilot") -> VendorCapabilityProfile:
        """Return the requested vendor capability profile."""
        return self.vendor_profiles[vendor_id]


@lru_cache(maxsize=4)
def load_interaction_config(config_path: str | None = None) -> InteractionConfig:
    """Load and validate the configurable interaction library from JSON."""
    resolved = Path(config_path) if config_path else DEFAULT_INTERACTIVE_CONFIG_PATH
    payload = json.loads(resolved.read_text(encoding="utf-8"))
    return InteractionConfig.model_validate(payload)
