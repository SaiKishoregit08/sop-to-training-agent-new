"""Public entry points for deterministic, editable PowerPoint export."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.ppt_builder.builder import PPTX_MEDIA_TYPE, PowerPointResult, build_powerpoint, generate_pptx

__all__ = ["PPTX_MEDIA_TYPE", "PowerPointResult", "build_powerpoint", "generate_pptx"]


def __getattr__(name: str):
    # Shared wording helpers must load without importing the designer back into training_content.
    if name not in __all__:
        raise AttributeError(name)
    from src.ppt_builder import builder

    return getattr(builder, name)
