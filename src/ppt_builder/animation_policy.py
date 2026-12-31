"""Choose a restrained, deterministic animation sequence from semantic names."""

from dataclasses import dataclass
import math
import re
from typing import Literal

from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.ppt_builder.animation_metadata import SlideState

_NUMBERED_TARGET = re.compile(r"(Procedure_Step|Flow_Node|Flow_Connector|Critical_Accent)_(\d+)$")
_TEXT_KINDS = {MSO_SHAPE_TYPE.TEXT_BOX, MSO_SHAPE_TYPE.AUTO_SHAPE}


@dataclass(frozen=True)
class AnimationOptions:
    fade_seconds: float = 0.25
    emphasis_seconds: float = 0.35
    transition_seconds: float = 0.30
    animate_tables: bool = False

    def __post_init__(self):
        for name in ("fade_seconds", "emphasis_seconds", "transition_seconds"):
            seconds = getattr(self, name)
            minimum = 0 if name == "transition_seconds" else 0.1
            if not math.isfinite(seconds) or not minimum <= seconds <= 2:
                raise ValueError(f"{name} must be between {minimum} and 2 seconds.")


@dataclass(frozen=True)
class Effect:
    shape: str
    preset: Literal["fade", "appear"]
    trigger: Literal["click", "with_previous"]
    seconds: float


def is_managed_name(name: str) -> bool:
    return name in {"Cover_Title", "Section_Title", "Technical_Table"} or bool(_NUMBERED_TARGET.fullmatch(name))


def slide_effects(slide: SlideState, options: AnimationOptions) -> tuple[Effect, ...]:
    names = [shape.name for shape in slide.shapes if is_managed_name(shape.name)]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate semantic shape names on one slide.")
    # Keep original artwork slides entirely static apart from the slide transition.
    if any(shape.kind == MSO_SHAPE_TYPE.PICTURE for shape in slide.shapes):
        return ()
    effects = []
    numbered = []
    for shape in slide.shapes:
        name = shape.name
        if shape.hidden:
            continue
        if name in {"Cover_Title", "Section_Title"} and shape.kind in _TEXT_KINDS:
            effects.append(Effect(name, "fade", "with_previous", options.fade_seconds))
        elif name == "Technical_Table" and shape.kind == MSO_SHAPE_TYPE.TABLE and options.animate_tables:
            effects.append(Effect(name, "fade", "click", options.fade_seconds))
        elif (match := _NUMBERED_TARGET.fullmatch(name)) and shape.kind in _TEXT_KINDS:
            role, digit = match.groups()
            number = int(digit)
            if role == "Flow_Connector":
                numbered.append((number + 1, 1, Effect(name, "appear", "with_previous", 0)))
            elif role == "Critical_Accent":
                numbered.append((number, 0, Effect(name, "fade", "with_previous", options.emphasis_seconds)))
            else:
                numbered.append((number, 0, Effect(name, "fade", "click", options.fade_seconds)))
    effects.extend(effect for _, _, effect in sorted(numbered, key=lambda entry: entry[:2]))
    return tuple(effects)
