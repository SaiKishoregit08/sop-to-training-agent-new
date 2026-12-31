"""Optional prompt scope for the workbench: outline an uploaded SOP, then compile prompts for chosen pages or chapters.

The existing prompt routes are unchanged. Nothing here runs unless the user asks for it, and nothing is saved.
"""
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import src.api.main as engine
from src.api.branding_settings import branding_for_prompt
from src.branding.schemas import BrandingSnapshot
from src.core.config import Settings, get_settings
from src.first_stage.scope import outline, select_pages, split_chapters, teachable
from src.prompt_engine.training_content import SummarizationMode
from src.prompt_engine.interaction_library import VendorId
from src.validation.traceability_gate import TraceabilityGateError

MAX_UPLOAD = 50 * 1024 * 1024
scope_routes = APIRouter(prefix="/workbench/prompt-scope", tags=["Prompt scope"])


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=160)
    pages: tuple[int, ...] = Field(min_length=1, max_length=2000)
    sections: tuple[str, ...] = Field(default=(), max_length=400)


class Scope(BaseModel):
    """Chosen pages, or chapters that together divide the SOP. Each part becomes one prompt."""
    model_config = ConfigDict(extra="forbid")
    mode: Literal["pages", "chapters"]
    parts: tuple[Part, ...] = Field(min_length=1, max_length=40)


def _pdf(file):
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "This file is larger than 50 MB.")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(422, "Upload the SOP as a PDF.")
    return data


def _ranges(pages):
    """[2, 3, 4, 7] reads as "2-4, 7"."""
    runs = []
    for page in sorted(set(pages)):
        if runs and runs[-1][1] == page - 1:
            runs[-1][1] = page
        else:
            runs.append([page, page])
    return ", ".join(str(first) if first == last else f"{first}-{last}" for first, last in runs)


def _plain(title):
    """A title is written into the prompt, so it stays one line of ordinary words."""
    return " ".join(re.sub(r"[^\w\s,.:;&()/%°+'-]", " ", title).split())[:120] or "Selected content"


@scope_routes.post("/outline")
def sop_outline(file: UploadFile = File(...), settings: Settings = Depends(get_settings)) -> dict:
    """Read the SOP on this computer and suggest chapters. No model is called and nothing is saved."""
    data = _pdf(file)
    # Headings and pages are all an outline needs, so it always uses the fast built-in reader.
    reader = settings.model_copy(update={"ingestion_provider": "pdf_reader"})
    with TemporaryDirectory(prefix="sop_outline_") as folder:
        path = Path(folder) / "source.pdf"
        path.write_bytes(data)
        parsed = engine.ingest_sop_pdf(path, reader, asset_directory=Path(folder) / "assets")
    return outline(parsed)


@scope_routes.post("/prompts")
def scoped_prompts(
    file: UploadFile = File(...),
    scope: str = Form(..., max_length=200_000),
    strict_grounding: bool = Query(default=False),
    summarize_mode: Literal["instructional", "verbatim"] = Query(default="instructional"),
    summarization_mode: SummarizationMode | None = Query(default=None),
    use_llm: bool = Query(default=False),
    interactive: bool = Query(default=False),
    vendor: VendorId = Query(default="microsoft_powerpoint_copilot"),
    batch_size: int | None = Query(default=None, ge=2, le=30),
    settings: Settings = Depends(get_settings),
    branding: BrandingSnapshot | None = Depends(branding_for_prompt),
) -> dict:
    """Extract the SOP once as the standard prompt route does, then compile one prompt for each chosen part."""
    try:
        chosen = Scope.model_validate_json(scope)
    except ValidationError as exc:
        raise HTTPException(422, "Choose at least one page or chapter.") from exc
    package, grounding, forms = engine.extract_uploaded_pdf(_pdf(file), file.filename, settings, strict_grounding)
    metadata = package.document_metadata
    if any(page < 1 or page > metadata.total_pages for part in chosen.parts for page in part.pages):
        raise HTTPException(422, f"This SOP has {metadata.total_pages} pages.")
    chapters = chosen.mode == "chapters"
    packages = (split_chapters(package, [part.model_dump() for part in chosen.parts]) if chapters
                else [select_pages(package, part.pages) for part in chosen.parts])
    sop, parts = engine._sanitize_sop_id(metadata.sop_id), []
    for index, (part, scoped) in enumerate(zip(chosen.parts, packages, strict=True), 1):
        title, pages = _plain(part.title), _ranges(part.pages)
        row = dict(index=index, title=title, pages=pages, statements=teachable(scoped), slides=0, prompt=None, problem=None,
                   safety_left_out=0 if chapters else teachable(package, "M02") - teachable(scoped, "M02"),
                   filename=f"{sop}_{'CHAPTER' if chapters else 'PAGES'}_{index:02d}_"
                            f"{re.sub(r'[^A-Za-z0-9]+', '_', title).strip('_')[:40]}_POWERPOINT_PROMPT.md")
        parts.append(row)
        if not row["statements"]:
            row["problem"] = "These pages hold nothing to teach." if not chapters else "This chapter holds nothing to teach."
            continue
        kept = {annexure.annexure_id for annexure in scoped.annexures}
        try:
            result = engine.run_deterministic_prompt_stages(
                scoped, settings, summarize_training_content=summarize_mode == "instructional", branding=branding,
                use_llm_summarization=summarization_mode == "mode_c_hybrid_llm" or (use_llm and summarization_mode is None),
                summarization_mode=summarization_mode, interactive=interactive, vendor_id=vendor,
                use_llm_interactive=use_llm, batch_size=batch_size,
                annexure_forms=tuple(form for form in forms if form.annexure_id in kept))
        except TraceabilityGateError:
            row["problem"] = "This part did not pass the traceability check, so no prompt was created for it."
            continue
        note = (f"> **Scope of this prompt.** Chapter {index} of {len(chosen.parts)}: {title} (SOP pages {pages}). "
                f"Create a separate presentation for this chapter only and name it "
                f"\"{_plain(metadata.title)} - Chapter {index}: {title}\". The other chapters have their own prompts."
                if chapters else
                f"> **Scope of this prompt.** This prompt covers SOP pages {pages} only. "
                "Content on the other pages of the SOP is not part of this presentation.")
        text = (result.compiled_interactive_prompt_markdown if interactive and result.compiled_interactive_prompt_markdown
                else result.compiled_prompt_markdown)
        row.update(slides=result.total_slides, prompt=f"{note}\n\n{text}", watermark=result.watermark_banner,
                   checks_passed=result.traceability_passed)
    return dict(sop_id=metadata.sop_id, title=metadata.title, total_pages=metadata.total_pages, mode=chosen.mode,
                grounding=grounding.status if grounding is not None else None, parts=parts)
