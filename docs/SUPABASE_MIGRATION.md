# KnowledgeOS — Supabase PostgreSQL Migration Plan & Backup Strategy (Phase 2)

## 1. Pre-Migration Backup Strategy (Mandatory Before Any Live Cutover)

Never execute migrations against a live database without completing all three backups first:

1. **PostgreSQL Data & Schema Backup:**
   ```powershell
   pg_dump -h <source_host> -U <source_user> -d <source_db> --format=custom --file=knowledgeos_pre_supabase.dump
   ```
   Verify dump integrity:
   ```powershell
   pg_restore --list knowledgeos_pre_supabase.dump | Select-Object -First 20
   ```
2. **Qdrant Snapshot Backup:**
   ```powershell
   Invoke-RestMethod -Uri "http://127.0.0.1:6333/collections/knowledgeos_chunks/snapshots" -Method Post
   ```
3. **Local Uploaded Files Backup:**
   Compress `backend/storage/` before modifying any storage layer (handled in Phase 4).

---

## 2. Supabase PostgreSQL Connection Configuration

Set these environment variables in `backend/.env` (never commit `.env`):

```env
# Runtime connection (Supavisor Transaction Pooler port 6543 or Session Pooler 5432)
SUPABASE_DB_URL=postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:6543/postgres
DB_SSL_MODE=require
DB_POOLER_TRANSACTION_MODE=true

# Direct / Session connection (port 5432) used by Alembic migrations
SUPABASE_DIRECT_URL=postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres
```

### How KnowledgeOS Handles Supabase Poolers
- `Settings.sqlalchemy_database_url` automatically normalizes `postgres://` and `postgresql://` to `postgresql+psycopg://` and appends `?sslmode=require` when `DB_SSL_MODE=require`.
- When `:6543` or `DB_POOLER_TRANSACTION_MODE=true` is active, SQLAlchemy passes `connect_args={"prepare_threshold": None}` to `psycopg` v3 to prevent prepared-statement errors under Supavisor/PgBouncer transaction pooling.
- `alembic/env.py` uses `Settings.migration_database_url`, which prefers `SUPABASE_DIRECT_URL` (port `5432`) for transactional DDL migrations.

---

## 3. Non-Destructive Migration Sequence

1. **Verify target Supabase DB connectivity:**
   ```powershell
   cd C:\Users\bagav\RAG\knowledgeos\backend
   .\.venv\Scripts\python.exe -c "from app.database.session import check_postgres_connection; print(check_postgres_connection())"
   ```
2. **Apply Alembic migrations (`0001` → `0004`):**
   ```powershell
   .\.venv\Scripts\alembic.exe upgrade head
   ```
   - `0001_initial_schema`: creates `workspaces` and `documents`.
   - `0002_add_embedding_status`: adds `embedding_status`, `embedded_chunk_count`, `embedding_error`.
   - `0003_add_users_and_ownership`: creates `users` and adds `owner_id` FKs/indexes.
   - `0004_supabase_postgres_readiness`: makes `users.hashed_password` nullable (for upcoming Phase 3 Supabase Auth users) and adds `documents.storage_bucket` and `documents.storage_path` without altering or deleting any existing rows.
3. **Transfer Existing Data (if migrating from a populated local PostgreSQL DB):**
   ```powershell
   pg_dump -h localhost -U knowledgeos -d knowledgeos --data-only --column-inserts --exclude-table=alembic_version --file=data_only.sql
   psql "<SUPABASE_DIRECT_URL>" -f data_only.sql
   ```
4. **Rollback Plan:**
   To revert schema changes from migration `0004` only:
   ```powershell
   .\.venv\Scripts\alembic.exe downgrade 0003_add_users_and_ownership
   ```
   *(Note: Downgrading `0004` drops `storage_bucket` and `storage_path` columns; take a backup before downgrading.)*


---

## 5. Phase 4: Private Supabase Storage Configuration & Migration

- **Bucket:** Private bucket (`public: false`) named `knowledgeos-documents` (`SUPABASE_STORAGE_BUCKET`).
- **Object Key Layout:** `<owner_id>/<document_id>_<safe_filename>`.
- **Backend-Only Credentials:** `SUPABASE_SERVICE_ROLE_KEY` is used strictly server-side by `SupabaseStorageBackend` and never exposed to the frontend.
- **Activation Steps:**
  1. Add `SUPABASE_SERVICE_ROLE_KEY=<your_service_role_key>` to `backend/.env` and switch `STORAGE_PROVIDER=supabase`.
  2. Run a dry-run local-to-Supabase file copy check:
     ```powershell
     .\.venv\Scripts\python.exe -c "from app.database.session import SessionLocal; from app.services.storage_service import StorageService; from app.services.storage_migration import migrate_local_documents_to_supabase; db=SessionLocal(); print(migrate_local_documents_to_supabase(db, StorageService(provider='supabase'), dry_run=True)); db.close()"
     ```
  3. Run with `dry_run=False` to copy legacy local files to Supabase Storage without deleting local files.
