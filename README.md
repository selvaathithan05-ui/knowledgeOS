# KnowledgeOS

Enterprise AI knowledge assistant using Retrieval-Augmented Generation (RAG).

## Project Structure

```text
knowledgeos/
├── frontend/                  # Next.js (TypeScript + Tailwind CSS)
├── backend/                   # FastAPI (Python + Pydantic)
│   ├── app/
│   │   ├── api/
│   │   │   └── v1/
│   │   │       ├── router.py  # Versioned API router (/api/v1)
│   │   │       └── endpoints/
│   │   │           └── health.py
│   │   ├── core/
│   │   │   ├── config.py      # Pydantic Settings configuration
│   │   │   ├── logging.py     # Structured application logging
│   │   │   └── exceptions.py  # Global exception handlers
│   │   ├── schemas/
│   │   │   ├── common.py      # Shared response/error schemas
│   │   │   └── health.py      # Health-check response schema
│   │   ├── models/            # ORM models (future stage)
│   │   ├── services/          # Business logic (future stage)
│   │   ├── database/          # PostgreSQL & Qdrant clients (future stage)
│   │   ├── rag/               # RAG pipeline (future stage)
│   │   ├── ingestion/         # Document ingestion (future stage)
│   │   ├── evaluation/        # RAG evaluation (future stage)
│   │   └── main.py            # FastAPI application factory
│   ├── tests/
│   │   └── test_health.py     # Pytest endpoint, CORS & error tests
│   └── requirements.txt
├── docs/
├── .env.example
├── .gitignore
└── README.md
```

## Setup & Running (Windows 11 PowerShell)

### 1. Backend (FastAPI)

```powershell
cd C:\Users\bagav\RAG\knowledgeos\backend
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

- API root: `http://localhost:8000/`
- Health check: `http://localhost:8000/api/v1/health`
- Interactive docs: `http://localhost:8000/docs`

Run backend tests:
```powershell
cd C:\Users\bagav\RAG\knowledgeos\backend
.venv\Scripts\pytest.exe -v
```

### 2. Frontend (Next.js)

```powershell
cd C:\Users\bagav\RAG\knowledgeos\frontend
npm run dev
```

- Web app: `http://localhost:3000`


## Stage 4: Document Management & Ingestion Pipeline

### Endpoints
- `POST /api/v1/documents/upload` — Upload a `.pdf` or `.txt` file (`multipart/form-data`).
- `GET /api/v1/documents` — List uploaded documents.
- `GET /api/v1/documents/{document_id}` — Retrieve document metadata.
- `DELETE /api/v1/documents/{document_id}` — Delete document metadata and its stored file.

### Example PowerShell Commands
```powershell
# Upload a PDF or TXT file
curl.exe -X POST "http://127.0.0.1:8000/api/v1/documents/upload" -F "file=@sample.pdf"

# List documents
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/documents" -Method Get

# Get document metadata
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/documents/<document_id>" -Method Get

# Delete a document
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/documents/<document_id>" -Method Delete
```


## Stage 5: Embedding Generation Pipeline

### Configuration
Set your embedding provider and API key in `.env`:
```env
EMBEDDING_PROVIDER=openai          # "openai" or "gemini"
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSION=1536
OPENAI_API_KEY=your_openai_api_key
QDRANT_COLLECTION_NAME=knowledgeos_chunks
```

### Endpoint
- `POST /api/v1/documents/{document_id}/embed` — Generate embeddings for a processed document's chunks and store them in Qdrant.

### Example PowerShell Command
```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/documents/<document_id>/embed" -Method Post
```


## Stage 6: Semantic Search & Retrieval Engine

### Endpoint
- `POST /api/v1/search` — Embed a natural-language query using the Stage 5 embedding provider and retrieve top-K similar chunks from Qdrant with optional metadata filters (`document_id`, `workspace_id`, `file_type`) and `score_threshold`.

### Example PowerShell Command
```powershell
$body = @{
    query = "How does KnowledgeOS handle PDF extraction?"
    top_k = 5
    score_threshold = 0.5
} | ConvertTo-Json

Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/search" -Method Post -ContentType "application/json" -Body $body
```


## Stage 7: Complete RAG Pipeline & AI Answer Generation

### Architecture
`Question -> Query Validation -> Query Embedding -> Qdrant Retrieval -> Context Selection & Deduplication -> Prompt Construction -> LLM Generation -> Citation Validation -> Grounded Answer`

### Configuration
Set `LLM_PROVIDER` (`openai` or `gemini`), `LLM_MODEL` (`gpt-4o-mini` or `gemini-2.0-flash`), and your API key in `.env`.

### Endpoint
- `POST /api/v1/ask` — Generate a grounded answer with structured source citations (`sources`), `conversation_id`, `retrieval_info`, and `generation_metadata`.

### Example PowerShell Command
```powershell
$body = @{
    question = "How does KnowledgeOS extract text from PDFs?"
    conversation_id = "demo-session-1"
    response_config = @{
        top_k = 5
        score_threshold = 0.25
        response_style = "concise"
    }
} | ConvertTo-Json -Depth 3

Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/ask" -Method Post -ContentType "application/json" -Body $body
```

### Testing
```powershell
cd C:\Users\bagav\RAG\knowledgeos\backend
.\.venv\Scripts\pytest.exe tests/test_rag_pipeline.py tests/test_context_builder.py tests/test_citations.py tests/test_answer_generation.py -v
```


## Stage 8: Frontend UI & Full-Stack Integration

### Frontend Pages
- `/dashboard` — Live document, chunk, and service health overview.
- `/assistant` — Grounded RAG chat interface with conversation IDs, response styles, document filtering, and expandable source citations.
- `/documents` — Drag-and-drop PDF/TXT uploader with progress tracking, paginated document table, embedding trigger, and deletion.
- `/search` — Semantic search UI with Top-K slider, similarity score threshold, and metadata filters.
- `/collections` — Qdrant status and per-document embedding coverage.
- `/settings` — API URL configuration and live backend/database health diagnostics.

### Running Both Applications (Windows PowerShell)

**1. Start the Backend (FastAPI):**
```powershell
cd C:\Users\bagav\RAG\knowledgeos\backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

**2. Start the Frontend (Next.js):**
```powershell
cd C:\Users\bagav\RAG\knowledgeos\frontend
npm run dev
```
Open `http://localhost:3000` in your browser.


## Stage 9: Authentication & User Management

### Architecture
- **Password Hashing:** `bcrypt` (`hash_password`, `verify_password`).
- **Tokens & Cookies:** Signed HS256 JWTs (`PyJWT`) stored in HttpOnly cookies (`knowledgeos_access_token`, `SameSite=lax`), with `Authorization: Bearer <token>` also supported for API clients.
- **Logout Invalidation:** `POST /api/v1/auth/logout` clears the cookie and revokes the token `jti` in `TokenBlocklist`.
- **User Isolation:** All documents, workspaces, Qdrant vectors (`owner_id` payload + mandatory Qdrant filter), and conversations enforce `owner_id == current_user.id` at the backend service/API layer.

### Database Migrations
Run Alembic migrations against PostgreSQL:
```powershell
cd C:\Users\bagav\RAG\knowledgeos\backend
.\.venv\Scripts\alembic.exe upgrade head
```

### Auth Endpoints
- `POST /api/v1/auth/register` — Create an account and set session cookie.
- `POST /api/v1/auth/login` — Sign in and set session cookie.
- `POST /api/v1/auth/logout` — Revoke token and clear session cookie.
- `GET /api/v1/auth/me` — Get current authenticated user profile.
- `POST /api/v1/auth/change-password` — Update password for current user.

### Frontend Pages
- `/login` and `/register` — Public authentication pages.
- Protected routes (`/dashboard`, `/assistant`, `/documents`, `/search`, `/collections`, `/settings`) redirect unauthenticated visitors to `/login`.

### Auth Tests
```powershell
cd C:\Users\bagav\RAG\knowledgeos\backend
.\.venv\Scripts\pytest.exe tests/test_auth.py -v
```


## Stage 10: Production Readiness & Deployment

- **Dockerfiles & Compose:** [backend/Dockerfile](file:///C:/Users/bagav/RAG/knowledgeos/backend/Dockerfile), [frontend/Dockerfile](file:///C:/Users/bagav/RAG/knowledgeos/frontend/Dockerfile), [docker-compose.yml](file:///C:/Users/bagav/RAG/knowledgeos/docker-compose.yml), [docker-compose.dev.yml](file:///C:/Users/bagav/RAG/knowledgeos/docker-compose.dev.yml).
- **CI Workflow:** [.github/workflows/ci.yml](file:///C:/Users/bagav/RAG/knowledgeos/.github/workflows/ci.yml).
- **Security & Observability:** Request correlation IDs (`X-Request-ID`), HTTP security headers, per-IP sliding-window rate limiting on auth/AI/upload routes, SQLAlchemy pool settings, and production startup config validation.
- **Full Deployment, Backup & Hosting Guide:** See [docs/DEPLOYMENT.md](file:///C:/Users/bagav/RAG/knowledgeos/docs/DEPLOYMENT.md).


## Supabase Migration (Phase 2: Supabase PostgreSQL)

- Configuration supports `SUPABASE_DB_URL`, `SUPABASE_DIRECT_URL`, `DB_SSL_MODE=require`, and Supavisor transaction pooling (`:6543`, `prepare_threshold=None`).
- See [docs/SUPABASE_MIGRATION.md](file:///C:/Users/bagav/RAG/knowledgeos/docs/SUPABASE_MIGRATION.md) for backup, migration (`alembic upgrade head`), and rollback instructions.
