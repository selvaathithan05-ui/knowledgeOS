# KnowledgeOS — Production Deployment, Backup & Operations Guide

## 1. Architecture Overview
KnowledgeOS consists of four containerized services:
- **Frontend (`frontend`)**: Next.js 16 (standalone Node 22 server) on port `3000`.
- **Backend (`backend`)**: FastAPI + Uvicorn on port `8000`.
- **PostgreSQL (`postgres`)**: Relational metadata (users, workspaces, documents, ingestion/embedding status) persisted in `postgres_data`.
- **Qdrant (`qdrant`)**: Vector embeddings + payload metadata (`owner_id`, `document_id`, `chunk_id`, `page_number`) persisted in `qdrant_data`.
- **Document Storage (`document_storage`)**: Original uploaded PDF/TXT files persisted at `/app/storage`.

---

## 2. Production Startup with Docker Compose

1. Copy `.env.example` to `.env` and set **strong, unique** values for all required secrets:
   - `POSTGRES_PASSWORD`
   - `JWT_SECRET_KEY` (generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`)
   - `QDRANT_API_KEY` (recommended if Qdrant is exposed outside an internal Docker network)
   - `OPENAI_API_KEY` and/or `GOOGLE_API_KEY`
   - `AUTH_COOKIE_SECURE=true` (when served over HTTPS)
   - `CORS_ORIGINS=["https://your-domain.com"]`
   - `NEXT_PUBLIC_API_URL=https://api.your-domain.com`

2. Build and start the production stack:
   ```powershell
   docker compose up -d --build
   ```

3. For local Docker development (exposes Postgres `5432`, Qdrant `6333`, hot-reload):
   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
   ```

---

## 3. Database Migrations
Migrations run automatically on backend container startup (`alembic upgrade head`). To run manually:
```powershell
docker compose exec backend alembic upgrade head
```

---

## 4. Backup & Recovery Procedures

> **Important:** A PostgreSQL dump alone does **not** back up Qdrant vector indexes or original uploaded files in `document_storage`. Back up all three plus `.env`.

### 4.1 PostgreSQL Backup & Restore
- **Backup:**
  ```powershell
  docker compose exec -T postgres pg_dump -U knowledgeos knowledgeos > backup_postgres.sql
  ```
- **Restore (to a clean/target DB):**
  ```powershell
  Get-Content backup_postgres.sql | docker compose exec -T postgres psql -U knowledgeos -d knowledgeos
  ```
- **Verify:**
  ```powershell
  docker compose exec postgres psql -U knowledgeos -d knowledgeos -c "\dt" -c "SELECT count(*) FROM documents;"
  ```

### 4.2 Qdrant Snapshot Backup & Restore
- **Create collection snapshot:**
  ```powershell
  Invoke-RestMethod -Uri "http://127.0.0.1:6333/collections/knowledgeos_chunks/snapshots" -Method Post
  ```
- **Download snapshot** from `/collections/knowledgeos_chunks/snapshots/<snapshot_name>` or back up the `qdrant_data` Docker volume.
- **Verify:** Query `GET /collections/knowledgeos_chunks` and confirm `points_count` matches expected embedded chunks.

### 4.3 Uploaded Documents Volume Backup
- **Archive the `document_storage` volume:**
  ```powershell
  docker run --rm -v knowledgeos_document_storage:/data -v ${PWD}:/backup alpine tar czf /backup/document_storage.tar.gz -C /data .
  ```
- **Restore:**
  ```powershell
  docker run --rm -v knowledgeos_document_storage:/data -v ${PWD}:/backup alpine tar xzf /backup/document_storage.tar.gz -C /data
  ```

---

## 5. HTTPS, Domain & Reverse Proxy
Place a reverse proxy (Caddy, Nginx, or cloud load balancer) in front of `frontend` (`:3000`) and `backend` (`:8000`) to terminate TLS:
- Serve frontend at `https://app.example.com` and backend at `https://api.example.com` (or `/api/*` on the same domain).
- Keep `AUTH_COOKIE_SECURE=true` so `HttpOnly` JWT cookies are transmitted exclusively over HTTPS.
- Set `CORS_ORIGINS=["https://app.example.com"]`.

---

## 6. Hosting Options Comparison (Small Initial SaaS)
> **Note:** Cloud pricing below reflects general ballpark ranges (estimates, not live verified quotes); verify current provider pricing before provisioning.

| Option | Persistent Volumes (PG + Qdrant + Files) | Estimated Monthly Cost | Notes |
| --- | --- | --- | --- |
| **Single VPS (Hetzner / DigitalOcean / Lightsail, 2 vCPU, 4 GB RAM)** | Full Docker volumes on local SSD | ~$12–$24/mo (estimated) | Best value for running all 4 containers + persistent volumes together. |
| **Railway / Render (Managed services)** | Managed PG + persistent disk for Qdrant & storage | ~$20–$45/mo (estimated) | Easier Git-push deploys; free tiers generally lack persistent Qdrant/file disks. |
| **Vercel (Frontend) + Managed Backend/PG + Qdrant Cloud** | Managed DB + Qdrant Cloud + S3/disk | ~$25–$60+/mo (estimated) | Lowest ops overhead; note local `storage/` must move to S3-compatible object storage if backend is ephemeral. |

---

## 7. Troubleshooting
- **Backend exits on startup with `Invalid production configuration`:** Ensure `ENVIRONMENT=production` has explicit `JWT_SECRET_KEY`, non-default `POSTGRES_PASSWORD`, and `AUTH_COOKIE_SECURE=true`.
- **`503` on `/api/v1/health/databases`:** Check `docker compose ps` and logs for `postgres` and `qdrant` containers.
- **401 loop on frontend:** Verify `CORS_ORIGINS` matches the exact browser origin (`localhost` vs `127.0.0.1` vs HTTPS domain) so `HttpOnly` cookies are sent.
