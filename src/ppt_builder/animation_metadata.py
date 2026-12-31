"""Read stable animation targets and capture the content of a saved review deck."""

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn


@dataclass(frozen=True)
class ShapeState:
    name: str
    kind: MSO_SHAPE_TYPE
    bounds: tuple[int, int, int, int]
    rotation: float
    hidden: bool
    text: tuple[tuple[str, ...], ...]
    image_sha256: str | None
    crop: tuple[float, ...]


@dataclass(frozen=True)
class SlideState:
    shapes: tuple[ShapeState, ...]
    notes: str
    hidden: bool


@dataclass(frozen=True)
class DeckState:
    dimensions: tuple[int, int]
    subject: str
    title: str
    slides: tuple[SlideState, ...]


def _shape_state(shape) -> ShapeState:
    image_sha256, crop = None, ()
    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
        image_sha256 = sha256(shape.image.blob).hexdigest()
        crop = (shape.crop_left, shape.crop_top, shape.crop_right, shape.crop_bottom)
    if shape.has_table:
        text = tuple(tuple(cell.text for cell in row.cells) for row in shape.table.rows)
    else:
        text = ((shape.text_frame.text,),) if shape.has_text_frame else ()
    hidden = any(node.get("hidden") in {"1", "true"} for node in shape.element.iter(qn("p:cNvPr")))
    return ShapeState(shape.name, shape.shape_type, (shape.left, shape.top, shape.width, shape.height),
                      shape.rotation, hidden, text, image_sha256, crop)


def read_deck_state(content: bytes) -> DeckState:
    deck = Presentation(BytesIO(content))
    slides = []
    for slide in deck.slides:
        notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        slides.append(SlideState(tuple(_shape_state(shape) for shape in slide.shapes),
                                 notes.text if notes is not None else "",
                                 slide.element.get("show") in {"0", "false"}))
    return DeckState((deck.slide_width, deck.slide_height), deck.core_properties.subject,
                     deck.core_properties.title, tuple(slides))


def verify_deck_preserved(original: DeckState, animated: DeckState) -> None:
    if (original.subject, original.title, original.dimensions, len(original.slides)) != (
        animated.subject, animated.title, animated.dimensions, len(animated.slides)
    ):
        raise ValueError("PowerPoint changed document metadata, dimensions, or slide count.")
    for number, (source, candidate) in enumerate(zip(original.slides, animated.slides, strict=True), start=1):
        if (source.notes, source.hidden, len(source.shapes)) != (candidate.notes, candidate.hidden, len(candidate.shapes)):
            raise ValueError(f"PowerPoint changed speaker notes, slide visibility, or shape count on slide {number}.")
        for before, after in zip(source.shapes, candidate.shapes, strict=True):
            if (before.name, before.kind, before.text, before.image_sha256, before.crop, before.hidden) != (
                after.name, after.kind, after.text, after.image_sha256, after.crop, after.hidden
            ):
                raise ValueError(f"PowerPoint changed content, visibility, or original artwork on slide {number} ({before.name}).")
            # PowerPoint stores geometry internally as point-valued singles.
            if (any(abs(a - b) > 127 for a, b in zip(before.bounds, after.bounds, strict=True))
                    or abs(before.rotation - after.rotation) > 0.01):
                raise ValueError(f"PowerPoint moved or resized a shape on slide {number} ({before.name}).")
