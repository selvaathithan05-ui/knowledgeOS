from dataclasses import dataclass
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.database.models.document import Document
from app.services.storage_service import StorageService, build_object_path

logger = get_logger(__name__)

_CONTENT_TYPES = {
    "pdf": "application/pdf",
    "txt": "text/plain; charset=utf-8",
}


@dataclass(frozen=True)
class StorageMigrationReport:
    """Summary of a non-destructive local-to-Supabase Storage migration run."""

    scanned: int
    migrated: int
    missing_local_files: int
    dry_run: bool


def migrate_local_documents_to_supabase(
    db: Session,
    storage: StorageService,
    dry_run: bool = True,
) -> StorageMigrationReport:
    """Copy existing local documents into private Supabase Storage without deleting local files."""
    stmt = select(Document).where(Document.storage_path.is_(None))
    docs = list(db.scalars(stmt).all())

    migrated = 0
    missing = 0
    backend = storage._get_supabase_backend()

    for doc in docs:
        local_path = storage.get_file_path(doc.stored_filename)
        if not local_path.exists() or not local_path.is_file():
            missing += 1
            continue

        # stored_filename is already '<uuid>_<safe_filename>'; scope under owner_id
        prefix = str(doc.owner_id) if doc.owner_id is not None else "unassigned"
        object_path = f"{prefix}/{doc.stored_filename}"

        if not dry_run:
            content = local_path.read_bytes()
            content_type = _CONTENT_TYPES.get(doc.file_type.lower(), "application/octet-stream")
            backend.upload_bytes(object_path=object_path, content=content, content_type=content_type)
            doc.storage_bucket = backend.bucket
            doc.storage_path = object_path
            db.commit()
            db.refresh(doc)
        migrated += 1

    return StorageMigrationReport(
        scanned=len(docs),
        migrated=migrated,
        missing_local_files=missing,
        dry_run=dry_run,
    )
