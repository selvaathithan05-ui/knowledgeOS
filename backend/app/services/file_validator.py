from dataclasses import dataclass
import inspect
import os
import re

from fastapi import HTTPException, UploadFile, status

from app.core.config import settings

ALLOWED_EXTENSIONS = {".pdf": "pdf", ".txt": "txt"}
ALLOWED_MIME_TYPES = {
    "pdf": {"application/pdf", "application/x-pdf"},
    "txt": {"text/plain", "application/octet-stream"},
}

SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class ValidatedFile:
    """Result of validating an uploaded file."""

    original_filename: str
    safe_filename: str
    file_type: str
    file_size: int
    content: bytes


def sanitize_filename(filename: str | None) -> str:
    """Strip directory components and unsafe characters to prevent path traversal."""
    if not filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename is required.",
        )

    # Reject explicit path traversal attempts before basename extraction
    if ".." in filename or "/" in filename or "\\" in filename:
        base = os.path.basename(filename.replace("\\", "/"))
        if not base or base in {".", ".."}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid filename.",
            )
    else:
        base = filename

    sanitized = SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not sanitized:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename contains no valid characters.",
        )
    return sanitized[:200]


def _verify_file_signature(file_type: str, content: bytes) -> None:
    """Verify actual file content matches the declared extension/MIME type."""
    if file_type == "pdf":
        if not content.lstrip().startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content does not match a valid PDF signature.",
            )
    elif file_type == "txt":
        # Reject binary files masquerading as .txt (null bytes are a strong indicator)
        if b"\x00" in content[:4096]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File content appears to be binary, not plain text.",
            )


async def _read_upload_bounded(
    file: UploadFile,
    max_bytes: int,
    chunk_size: int = 64 * 1024,
) -> bytes:
    """Read an UploadFile in bounded chunks and abort immediately when max_bytes is exceeded."""
    accepts_size = True
    try:
        accepts_size = len(inspect.signature(file.read).parameters) > 0
    except (TypeError, ValueError):
        accepts_size = True

    buffer = bytearray()
    total = 0
    try:
        while True:
            if accepts_size:
                read_size = min(chunk_size, (max_bytes - total) + 1)
                chunk = await file.read(read_size)
            else:
                chunk = await file.read()

            if not chunk:
                break

            total += len(chunk)
            if total > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"File exceeds maximum allowed size of {max_bytes} bytes.",
                )
            buffer.extend(chunk)
            if not accepts_size:
                break
    finally:
        close_fn = getattr(file, "close", None)
        if callable(close_fn):
            res = close_fn()
            if inspect.isawaitable(res):
                await res

    return bytes(buffer)


async def validate_upload_file(file: UploadFile) -> ValidatedFile:
    """Validate extension, MIME type, size, non-emptiness, and file signature."""
    safe_name = sanitize_filename(file.filename)
    _, ext = os.path.splitext(safe_name.lower())

    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext}'. Allowed: .pdf, .txt.",
        )

    file_type = ALLOWED_EXTENSIONS[ext]
    content_type = (file.content_type or "").lower().split(";")[0].strip()
    if content_type and content_type not in ALLOWED_MIME_TYPES[file_type]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported MIME type '{content_type}' for {file_type.upper()} file.",
        )

    content = await _read_upload_bounded(file, max_bytes=settings.MAX_UPLOAD_SIZE_BYTES)
    file_size = len(content)

    if file_size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    _verify_file_signature(file_type, content)

    return ValidatedFile(
        original_filename=os.path.basename((file.filename or safe_name).replace("\\", "/"))[:255],
        safe_filename=safe_name,
        file_type=file_type,
        file_size=file_size,
        content=content,
    )
