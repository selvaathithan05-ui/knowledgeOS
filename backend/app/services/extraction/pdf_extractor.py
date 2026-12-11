from dataclasses import dataclass
from pathlib import Path
import fitz


class ExtractionError(Exception):
    """Raised when text extraction fails due to invalid or unreadable content."""


@dataclass(frozen=True)
class ExtractedPage:
    """Text extracted from a single page or logical unit."""

    page_number: int | None
    text: str


@dataclass(frozen=True)
class ExtractionResult:
    """Result of extracting text from a document."""

    pages: list[ExtractedPage]
    page_count: int


def extract_pdf_text(file_path: Path) -> ExtractionResult:
    """Extract text page-by-page from a PDF using PyMuPDF.

    Handles password-protected PDFs, corrupted files, empty documents,
    and pages without extractable text.
    """
    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        raise ExtractionError("Failed to open PDF file; it may be corrupted.") from exc

    try:
        if doc.needs_pass:
            raise ExtractionError("PDF is password-protected and cannot be processed.")

        page_count = len(doc)
        if page_count == 0:
            raise ExtractionError("PDF contains no pages.")

        pages: list[ExtractedPage] = []
        for idx in range(page_count):
            page = doc.load_page(idx)
            text = page.get_text("text") or ""
            if text.strip():
                pages.append(ExtractedPage(page_number=idx + 1, text=text))

        if not pages:
            raise ExtractionError("PDF contains no extractable text.")

        return ExtractionResult(pages=pages, page_count=page_count)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError("Failed to extract text from PDF.") from exc
    finally:
        doc.close()
