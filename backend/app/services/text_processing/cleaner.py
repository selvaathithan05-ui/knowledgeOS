import re
import unicodedata

# Matches control characters except newline (\n) and tab (\t)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# Matches 3 or more consecutive newlines
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
# Matches horizontal whitespace runs (spaces/tabs)
_HORIZONTAL_SPACE_RE = re.compile(r"[^\S\n]+")


def clean_text(text: str) -> str:
    """Clean extracted text while preserving meaningful paragraph boundaries.

    - Normalises CRLF/CR line endings to LF.
    - Removes unwanted control characters.
    - Collapses excessive horizontal whitespace per line.
    - Collapses 3+ consecutive newlines into a single blank line (paragraph break).
    """
    if not text:
        return ""

    # Normalize Unicode compatibility characters (e.g., non-breaking spaces)
    normalized = unicodedata.normalize("NFKC", text)
    # Normalize line breaks
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    # Remove control characters
    normalized = _CONTROL_CHARS_RE.sub("", normalized)

    # Clean each line's horizontal whitespace while keeping line structure
    lines = [_HORIZONTAL_SPACE_RE.sub(" ", line).strip() for line in normalized.split("\n")]
    cleaned = "\n".join(lines)

    # Preserve paragraph boundaries (max 2 newlines)
    cleaned = _MULTI_NEWLINE_RE.sub("\n\n", cleaned)
    return cleaned.strip()
