"""PDF readability, integrity, SHA-256 hashing, and pre-parse quality checks."""

import hashlib
import re
from pathlib import Path

from pydantic import Field

from src.core.schemas import ProcessingWarning, StrictContractModel

_CHUNK_SIZE_BYTES = 65536
_PDF_HEADER = b"%PDF-"
_PAGE_REGEX = re.compile(rb"/Type\s*/Page(?!s)\b")


class PDFQualityError(ValueError):
    """Raised when an input SOP PDF fails pre-parse integrity or readability checks."""


class PDFQualityReport(StrictContractModel):
    """Pre-parse audit report emitted by Stage 1 quality checks."""

    source_filename: str
    file_path: str
    file_size_bytes: int = Field(..., ge=1)
    source_sha256: str = Field(..., min_length=64, max_length=64)
    total_pages: int = Field(..., ge=1)
    warnings: list[ProcessingWarning]


def compute_sha256(pdf_path: Path) -> str:
    """Compute lowercase SHA-256 hex digest using 64 KB chunked binary reads."""
    digest = hashlib.sha256()
    with pdf_path.open("rb") as handle:
        while chunk := handle.read(_CHUNK_SIZE_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _count_pdf_pages(pdf_path: Path) -> int:
    """Count pages using pypdfium2 (or regex fallback) and reject corrupt PDFs."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raw = pdf_path.read_bytes()
        matches = len(_PAGE_REGEX.findall(raw))
        if matches < 1:
            raise PDFQualityError(f"Unable to determine page count for '{pdf_path.name}'.")
        return matches

    doc = None
    try:
        doc = pdfium.PdfDocument(str(pdf_path))
        page_count = int(len(doc))
    except Exception as exc:
        raise PDFQualityError(
            f"Corrupted or unreadable PDF '{pdf_path.name}': {exc}"
        ) from exc
    finally:
        if doc is not None:
            doc.close()

    if page_count < 1:
        raise PDFQualityError(f"PDF '{pdf_path.name}' contains zero pages.")
    return page_count


def check_pdf_quality(pdf_path: Path, max_pages: int = 500) -> PDFQualityReport:
    """Validate SOP PDF existence, header, readability, page count, and SHA-256."""
    path = Path(pdf_path)
    if not path.exists() or not path.is_file():
        raise PDFQualityError(f"PDF file not found: '{path}'.")
    if path.suffix.lower() != ".pdf":
        raise PDFQualityError(f"Expected a .pdf file, got '{path.name}'.")

    file_size = path.stat().st_size
    if file_size <= 0:
        raise PDFQualityError(f"PDF file '{path.name}' is empty (0 bytes).")

    with path.open("rb") as handle:
        header = handle.read(len(_PDF_HEADER))
    if header != _PDF_HEADER:
        raise PDFQualityError(
            f"File '{path.name}' does not start with a valid '%PDF-' header."
        )

    total_pages = _count_pdf_pages(path)
    source_sha256 = compute_sha256(path)

    warnings: list[ProcessingWarning] = []
    if total_pages > max_pages:
        warnings.append(
            ProcessingWarning(
                code="LARGE_SOP_PAGE_COUNT",
                severity="warning",
                message=(
                    f"SOP '{path.name}' has {total_pages} pages, exceeding the "
                    f"soft threshold of {max_pages} pages."
                ),
                source=None,
            )
        )

    return PDFQualityReport(
        source_filename=path.name,
        file_path=str(path.resolve()),
        file_size_bytes=file_size,
        source_sha256=source_sha256,
        total_pages=total_pages,
        warnings=warnings,
    )
