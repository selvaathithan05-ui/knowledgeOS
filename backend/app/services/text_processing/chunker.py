import hashlib
import uuid

from app.core.config import settings
from app.schemas.document import DocumentChunk
from app.services.extraction.pdf_extractor import ExtractedPage

# Stable fallback namespace used when chunk_pages is called without a document_id.
_DEFAULT_CHUNK_NAMESPACE = uuid.UUID("7f3c8e2a-91d4-4b5a-a8e2-3c1f09b7d4e1")


def build_deterministic_chunk_id(
    document_id: uuid.UUID | str | None,
    chunk_index: int,
    content: str = "",
) -> str:
    """Generate a deterministic UUID5 from document identity, chunk index, and content hash.

    - Identical (document_id, chunk_index, content) inputs always produce the same UUID5.
    - Different documents use isolated UUID namespaces so IDs cannot collide across documents.
    - Changing chunk order (chunk_index) or chunk content produces a fresh ID rather than reusing an old one.
    """
    if isinstance(document_id, uuid.UUID):
        doc_namespace = document_id
    elif document_id:
        try:
            doc_namespace = uuid.UUID(str(document_id))
        except ValueError:
            doc_namespace = uuid.uuid5(_DEFAULT_CHUNK_NAMESPACE, str(document_id))
    else:
        doc_namespace = _DEFAULT_CHUNK_NAMESPACE

    content_digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    return str(uuid.uuid5(doc_namespace, f"{chunk_index}:{content_digest}"))


def chunk_pages(
    pages: list[ExtractedPage],
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    document_id: uuid.UUID | str | None = None,
) -> list[DocumentChunk]:
    """Split cleaned pages into ordered, overlapping chunks with deterministic UUID5 IDs.

    Strategy:
    - Processes each page independently to preserve accurate `page_number` metadata.
    - Uses a sliding character window with configurable `chunk_size` and `chunk_overlap`,
      preferring to break on whitespace boundaries when possible so words are not split mid-token.
    - Assigns a sequential `chunk_index` and a deterministic UUID5 `chunk_id` derived from
      `document_id`, `chunk_index`, and chunk content.
    - Skips empty/whitespace-only chunks.
    """
    size = chunk_size if chunk_size is not None else settings.CHUNK_SIZE
    overlap = chunk_overlap if chunk_overlap is not None else settings.CHUNK_OVERLAP

    if size <= 0:
        raise ValueError("chunk_size must be positive.")
    if overlap < 0 or overlap >= size:
        raise ValueError("chunk_overlap must be >= 0 and < chunk_size.")

    chunks: list[DocumentChunk] = []
    chunk_index = 0

    for page in pages:
        text = page.text.strip()
        if not text:
            continue

        start = 0
        text_len = len(text)

        while start < text_len:
            end = min(start + size, text_len)

            # Try to snap `end` back to a whitespace boundary if we're not at the end
            if end < text_len:
                window = text[start:end]
                last_space = max(window.rfind(" "), window.rfind("\n"))
                if last_space > size // 2:
                    end = start + last_space

            piece = text[start:end].strip()
            if piece:
                chunks.append(
                    DocumentChunk(
                        chunk_id=build_deterministic_chunk_id(
                            document_id=document_id,
                            chunk_index=chunk_index,
                            content=piece,
                        ),
                        chunk_index=chunk_index,
                        content=piece,
                        page_number=page.page_number,
                        char_count=len(piece),
                    )
                )
                chunk_index += 1

            if end >= text_len:
                break

            next_start = end - overlap
            if next_start <= start:
                next_start = end
            start = next_start

    return chunks
