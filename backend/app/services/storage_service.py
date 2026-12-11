from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import tempfile
from typing import Iterator
import uuid

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_CONTENT_TYPES = {
    "pdf": "application/pdf",
    "txt": "text/plain; charset=utf-8",
}


class StorageError(Exception):
    """Raised when document storage operations fail or are misconfigured."""


def build_object_path(
    owner_id: uuid.UUID | None,
    document_id: uuid.UUID,
    safe_filename: str,
) -> str:
    """Build a collision-free, owner-scoped object path with path-traversal protection."""
    clean_name = Path(safe_filename).name
    if not clean_name or clean_name in {".", ".."} or "/" in clean_name or "\\" in clean_name:
        raise StorageError("Invalid filename for storage.")
    prefix = str(owner_id) if owner_id is not None else "unassigned"
    return f"{prefix}/{document_id}_{clean_name}"


def assert_object_ownership(object_path: str, owner_id: uuid.UUID | None) -> None:
    """Verify object_path is scoped under the authenticated owner's folder when owner_id is set."""
    if ".." in object_path or object_path.startswith("/"):
        raise StorageError("Invalid storage object path.")
    if owner_id is not None:
        expected_prefix = f"{owner_id}/"
        if not object_path.startswith(expected_prefix):
            raise StorageError("Access denied to storage object.")


@dataclass
class SupabaseStorageBackend:
    """Server-side client for private Supabase Storage bucket operations."""

    supabase_url: str
    service_role_key: str
    bucket: str
    timeout: float = 30.0

    def __post_init__(self) -> None:
        self.supabase_url = self.supabase_url.rstrip("/")

    def _require_configured(self) -> None:
        if not self.supabase_url or not self.service_role_key or not self.bucket:
            raise StorageError(
                "Supabase Storage is not configured (SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY missing)."
            )

    def _headers(self, content_type: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.service_role_key,
            "Authorization": f"Bearer {self.service_role_key}",
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def ensure_private_bucket(self) -> None:
        """Ensure the configured Supabase Storage bucket exists and is private."""
        self._require_configured()
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(
                    f"{self.supabase_url}/storage/v1/bucket/{self.bucket}",
                    headers=self._headers(),
                )
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("public") is True:
                        raise StorageError("Configured Supabase Storage bucket must be private, not public.")
                    return

                if resp.status_code in (400, 404):
                    create_resp = client.post(
                        f"{self.supabase_url}/storage/v1/bucket",
                        headers=self._headers("application/json"),
                        json={"id": self.bucket, "name": self.bucket, "public": False},
                    )
                    if create_resp.status_code in (200, 201):
                        logger.info("Created private Supabase Storage bucket '%s'.", self.bucket)
                        return
                    raise StorageError(
                        f"Failed to create private Supabase Storage bucket (HTTP {create_resp.status_code})."
                    )

                raise StorageError(
                    f"Failed to inspect Supabase Storage bucket (HTTP {resp.status_code})."
                )
        except httpx.RequestError as exc:
            raise StorageError(f"Supabase Storage network error: {exc.__class__.__name__}") from exc

    def upload_bytes(
        self,
        object_path: str,
        content: bytes,
        content_type: str = "application/octet-stream",
    ) -> None:
        self._require_configured()
        self.ensure_private_bucket()
        headers = self._headers(content_type)
        headers["x-upsert"] = "false"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    f"{self.supabase_url}/storage/v1/object/{self.bucket}/{object_path}",
                    headers=headers,
                    content=content,
                )
            if resp.status_code not in (200, 201):
                raise StorageError(
                    f"Supabase Storage upload failed (HTTP {resp.status_code})."
                )
        except httpx.RequestError as exc:
            raise StorageError(f"Supabase Storage upload network error: {exc.__class__.__name__}") from exc

    def download_bytes(self, object_path: str, bucket: str | None = None) -> bytes:
        self._require_configured()
        target_bucket = bucket or self.bucket
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.get(
                    f"{self.supabase_url}/storage/v1/object/{target_bucket}/{object_path}",
                    headers=self._headers(),
                )
            if resp.status_code != 200:
                raise StorageError(
                    f"Supabase Storage download failed (HTTP {resp.status_code})."
                )
            return resp.content
        except httpx.RequestError as exc:
            raise StorageError(f"Supabase Storage download network error: {exc.__class__.__name__}") from exc

    def delete_object(self, object_path: str, bucket: str | None = None) -> bool:
        self._require_configured()
        target_bucket = bucket or self.bucket
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.request(
                    "DELETE",
                    f"{self.supabase_url}/storage/v1/object/{target_bucket}",
                    headers=self._headers("application/json"),
                    json={"prefixes": [object_path]},
                )
            if resp.status_code in (200, 204):
                return True
            if resp.status_code == 404:
                return False
            raise StorageError(f"Supabase Storage delete failed (HTTP {resp.status_code}).")
        except httpx.RequestError as exc:
            raise StorageError(f"Supabase Storage delete network error: {exc.__class__.__name__}") from exc

    def create_signed_url(
        self,
        object_path: str,
        expires_in: int = 60,
        bucket: str | None = None,
    ) -> str:
        self._require_configured()
        target_bucket = bucket or self.bucket
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    f"{self.supabase_url}/storage/v1/object/sign/{target_bucket}/{object_path}",
                    headers=self._headers("application/json"),
                    json={"expiresIn": expires_in},
                )
            if resp.status_code != 200:
                raise StorageError(
                    f"Failed to create signed URL (HTTP {resp.status_code})."
                )
            data = resp.json()
            signed_path = data.get("signedURL") or data.get("signedUrl")
            if not signed_path:
                raise StorageError("Supabase Storage did not return a signed URL.")
            if signed_path.startswith("http"):
                return signed_path
            return f"{self.supabase_url}/storage/v1{signed_path}" if signed_path.startswith("/") else f"{self.supabase_url}/storage/v1/{signed_path}"
        except httpx.RequestError as exc:
            raise StorageError(f"Supabase Storage signed URL network error: {exc.__class__.__name__}") from exc


class StorageService:
    """Manages local or private Supabase Storage with collision-free naming and ownership safety."""

    def __init__(
        self,
        base_dir: str | None = None,
        provider: str | None = None,
        supabase_backend: SupabaseStorageBackend | None = None,
    ) -> None:
        self.base_dir = Path(base_dir or settings.STORAGE_DIR).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        # Explicit base_dir in tests defaults to local unless provider is explicitly passed
        if provider is not None:
            self.provider = provider.lower().strip()
        elif base_dir is not None and supabase_backend is None:
            self.provider = "local"
        else:
            self.provider = settings.STORAGE_PROVIDER.lower().strip()

        self._supabase = supabase_backend

    def _get_supabase_backend(self) -> SupabaseStorageBackend:
        if self._supabase is not None:
            return self._supabase
        return SupabaseStorageBackend(
            supabase_url=settings.SUPABASE_URL or "",
            service_role_key=settings.SUPABASE_SERVICE_ROLE_KEY or "",
            bucket=settings.SUPABASE_STORAGE_BUCKET,
            timeout=settings.SUPABASE_STORAGE_TIMEOUT,
        )

    def _resolve_safe_path(self, stored_filename: str) -> Path:
        target = (self.base_dir / stored_filename).resolve()
        if target.parent != self.base_dir:
            raise ValueError("Invalid storage path.")
        return target

    def save_file(self, document_id: uuid.UUID, safe_filename: str, content: bytes) -> str:
        """Persist file bytes locally under a unique filename and return stored_filename."""
        stored_filename = f"{document_id}_{safe_filename}"
        target = self._resolve_safe_path(stored_filename)
        target.write_bytes(content)
        return stored_filename

    def store_document(
        self,
        document_id: uuid.UUID,
        safe_filename: str,
        content: bytes,
        owner_id: uuid.UUID | None = None,
        file_type: str | None = None,
    ) -> tuple[str, str | None, str | None]:
        """Store uploaded document in Supabase Storage or local disk.

        Returns (stored_filename, storage_bucket, storage_path).
        """
        stored_filename = f"{document_id}_{safe_filename}"
        if self.provider == "supabase":
            backend = self._get_supabase_backend()
            object_path = build_object_path(owner_id, document_id, safe_filename)
            content_type = _CONTENT_TYPES.get((file_type or "").lower(), "application/octet-stream")
            backend.upload_bytes(object_path=object_path, content=content, content_type=content_type)
            return stored_filename, backend.bucket, object_path

        self.save_file(document_id, safe_filename, content)
        return stored_filename, None, None

    def get_file_path(self, stored_filename: str) -> Path:
        """Return the resolved local path for a stored file."""
        return self._resolve_safe_path(stored_filename)

    @contextmanager
    def open_local_copy(
        self,
        stored_filename: str,
        storage_bucket: str | None = None,
        storage_path: str | None = None,
        owner_id: uuid.UUID | None = None,
        suffix: str = "",
    ) -> Iterator[Path]:
        """Yield a readable local Path for extraction/embedding, downloading from Supabase if remote."""
        if storage_bucket and storage_path:
            assert_object_ownership(storage_path, owner_id)
            raw = self._get_supabase_backend().download_bytes(
                object_path=storage_path,
                bucket=storage_bucket,
            )
            tmp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
            tmp_path = Path(tmp_file.name)
            try:
                tmp_file.write(raw)
                tmp_file.close()
                yield tmp_path
            finally:
                tmp_path.unlink(missing_ok=True)
            return

        yield self.get_file_path(stored_filename)

    def delete_file(self, stored_filename: str) -> bool:
        """Delete a local stored file if it exists. Returns True if deleted."""
        target = self._resolve_safe_path(stored_filename)
        if target.exists() and target.is_file():
            target.unlink()
            return True
        return False

    def delete_document_file(
        self,
        stored_filename: str,
        storage_bucket: str | None = None,
        storage_path: str | None = None,
        owner_id: uuid.UUID | None = None,
    ) -> bool:
        """Delete document from Supabase Storage (if remote) and/or local disk."""
        deleted = False
        if storage_bucket and storage_path:
            assert_object_ownership(storage_path, owner_id)
            deleted = self._get_supabase_backend().delete_object(
                object_path=storage_path,
                bucket=storage_bucket,
            )
        if self.delete_file(stored_filename):
            deleted = True
        return deleted

    def create_download_url(
        self,
        storage_bucket: str | None,
        storage_path: str | None,
        owner_id: uuid.UUID | None = None,
        expires_in: int = 60,
    ) -> str:
        """Issue a short-lived signed download URL for an owner-verified Supabase Storage object."""
        if not storage_bucket or not storage_path:
            raise StorageError("Document is stored locally and does not have a Supabase signed URL.")
        assert_object_ownership(storage_path, owner_id)
        return self._get_supabase_backend().create_signed_url(
            object_path=storage_path,
            expires_in=expires_in,
            bucket=storage_bucket,
        )
