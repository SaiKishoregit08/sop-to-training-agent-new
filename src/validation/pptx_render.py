"""Optional local rendering QA and a preview of the actual delivered slides."""

import os
import re
import shutil
import subprocess
import unicodedata
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw
from pptx import Presentation

from src.validation.final_pptx import DeckIssue


def _renderer(configured: str | None) -> str | None:
    if configured:
        return configured
    binary = shutil.which("soffice")
    if binary:
        return binary
    if os.name == "nt":
        candidate = Path(os.getenv("ProgramFiles", "C:/Program Files")) / "LibreOffice/program/soffice.com"
        if candidate.is_file():
            return str(candidate)
    return None


def _normalize(text: str) -> str:
    return re.sub(r"\s+|\u00ad", "", unicodedata.normalize("NFKC", text))


def inspect_rendered_deck(
    content: bytes, directory: Path, executable: str | None,
) -> tuple[str, list[DeckIssue], bytes | None]:
    binary = _renderer(executable)
    if not binary:
        return "unavailable", [DeckIssue(code="RENDERER_UNAVAILABLE", severity="review",
                                          message="Open the deck in PowerPoint and check slide readability.")], None
    directory.mkdir(parents=True, exist_ok=True)
    deck_path = directory / "training.pptx"
    deck_path.write_bytes(content)
    pdf_path = directory / "training.pdf"
    try:
        subprocess.run(
            [binary, f"-env:UserInstallation={(directory / 'profile').resolve().as_uri()}",
             "--headless", "--convert-to", "pdf", "--outdir", str(directory), str(deck_path)],
            capture_output=True, timeout=90, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        rendered = pymupdf.open(pdf_path)
    except (OSError, subprocess.SubprocessError, RuntimeError):
        return "unavailable", [DeckIssue(code="RENDERING_UNAVAILABLE", severity="review",
                                          message="Local rendering did not complete. Review the deck manually.")], None

    deck = Presentation(BytesIO(content))
    issues = []
    tiles: dict[str, tuple[int, Image.Image]] = {}
    with rendered:
        if len(rendered) != len(deck.slides):
            return "failed", [DeckIssue(code="RENDERED_SLIDE_COUNT",
                                        message="Rendered slide count differs from the saved deck.")], None
        for index, (slide, page) in enumerate(zip(deck.slides, rendered, strict=True), 1):
            actual = _normalize(page.get_text())
            expected = []
            for shape in slide.shapes:
                if shape.has_text_frame:
                    expected.extend(p.text for p in shape.text_frame.paragraphs)
                if shape.has_table:
                    expected.extend(p.text for cell in shape.table.iter_cells() for p in cell.text_frame.paragraphs)
            if any(token not in actual for text in expected if (token := _normalize(text))):
                issues.append(DeckIssue(code="RENDERED_TEXT_MISSING", slide=index,
                                        message="Rendered output is missing some editable slide text."))
            label = next((shape.text_frame.text.split("/")[0].strip() for shape in slide.shapes
                          if shape.name == "Chrome: layout label" and shape.has_text_frame), "")
            if label not in tiles and len(tiles) < 12:
                scale = 420 / page.rect.width
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                tiles[label] = (index, Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples))

    if not tiles:
        return "failed", [DeckIssue(code="PREVIEW_EMPTY", message="No rendered slides were available.")], None
    cols = min(len(tiles), 3)
    tile_height = max(image.height for _, image in tiles.values()) + 28
    montage = Image.new("RGB", (440 * cols + 10, tile_height * ((len(tiles) + cols - 1) // cols) + 10), "#e9eff2")
    draw = ImageDraw.Draw(montage)
    for i, (label, (slide, image)) in enumerate(tiles.items()):
        x, y = 10 + (i % cols) * 440, 10 + (i // cols) * tile_height
        montage.paste(image, (x, y))
        draw.text((x, y + image.height + 4), f"{slide:02d}  {label}", fill="#132b42")
    preview = BytesIO()
    montage.save(preview, "PNG")
    return "failed" if issues else "passed", issues, preview.getvalue()
