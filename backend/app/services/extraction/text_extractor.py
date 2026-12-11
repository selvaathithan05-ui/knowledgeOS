from pathlib import Path

from app.services.extraction.pdf_extractor import ExtractedPage, ExtractionError, ExtractionResult

FALLBACK_ENCODINGS = ("utf-8-sig", "utf-8", "cp1252", "latin-1")


def extract_txt_text(file_path: Path) -> ExtractionResult:
    """Extract text from a plain-text file with encoding fallback."""
    raw = file_path.read_bytes()
    if not raw:
        raise ExtractionError("Text file is empty.")

    text: str | None = None
    for encoding in FALLBACK_ENCODINGS:
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    if text is None:
        raise ExtractionError("Unable to decode text file with supported encodings.")

    if not text.strip():
        raise ExtractionError("Text file contains only whitespace.")

    return ExtractionResult(
        pages=[ExtractedPage(page_number=None, text=text)],
        page_count=1,
    )
