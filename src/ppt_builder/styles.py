"""PowerPoint dimensions, palette, and shared editable text styling."""

import re

from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.text.text import TextFrame
from pptx.util import Inches, Pt

from src.ppt_builder.layouts import CELL_MARGIN, FONT_SIZE, line_height

SLIDE_WIDTH = 40 / 3
SLIDE_HEIGHT = 7.5
LEFT = 0.60
NAVY = RGBColor.from_string("102A43")
TEAL = RGBColor.from_string("006B67")
INK = RGBColor.from_string("203548")
WHITE = RGBColor.from_string("FFFFFF")
LIGHT = RGBColor.from_string("EDF5F5")
AMBER = RGBColor.from_string("FFF7E8")
AMBER_RULE = RGBColor.from_string("AC6100")
RED = RGBColor.from_string("9E2529")
MUTED = RGBColor.from_string("536879")
RULE = RGBColor.from_string("D8E2E8")


def style_text(
    frame: TextFrame,
    text: str,
    *,
    size: int = FONT_SIZE,
    color: RGBColor = INK,
    bold: bool = False,
    emphasize_lines: bool = False,
    emphasize_heading: bool = True,
    highlights: tuple[str, ...] = (),
    bullet_lines: tuple[int, ...] = (),
) -> None:
    frame.text = text
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.margin_left = frame.margin_right = Inches(CELL_MARGIN)
    frame.margin_top = frame.margin_bottom = Inches(0.08)
    highlight = re.compile(r"(" + "|".join(re.escape(value) for value in sorted(
        highlights, key=len, reverse=True
    )) + r")") if highlights else None
    for index, paragraph in enumerate(frame.paragraphs):
        if index in bullet_lines:
            properties = paragraph._p.get_or_add_pPr()
            properties.set("marL", str(Inches(0.22)))
            properties.set("indent", str(-Inches(0.16)))
            marker = OxmlElement("a:buChar")
            marker.set("char", "•")
            properties.append(marker)
        citation = paragraph.text.startswith("Source: ")
        paragraph_size = 11 if citation else size
        paragraph.space_before = paragraph.space_after = Pt(0)
        paragraph.line_spacing = Pt(line_height(paragraph_size) * 72)
        paragraph.font.name = "Arial"
        paragraph.font.size = Pt(paragraph_size)
        paragraph.font.bold = bold or (
            emphasize_lines and (
                (index == 0 and emphasize_heading) or paragraph.text.startswith(("Limit: ", "Exception: "))
            )
        )
        paragraph.font.color.rgb = (
            RED if emphasize_lines and paragraph.text.startswith("Exception: ")
            else TEAL if emphasize_lines and paragraph.text.startswith("Limit: ")
            else MUTED if citation
            else color
        )
        if highlight and not paragraph.text.startswith("Source: "):
            parts = highlight.split(paragraph.text)
            if len(parts) > 1:
                paragraph.clear()
                for index, part in enumerate(parts):
                    if part:
                        run = paragraph.add_run()
                        run.text = part
                        if index % 2:
                            run.font.bold = True
                            run.font.color.rgb = TEAL
