# AI Manager (Backend-Only)

Personal AI manager for music artists with robust retrieval, memory, and agentic reasoning – built on Django REST Framework and OpenAI Vector Stores + File Search.

## Highlights
- OpenAI File Search RAG (no self-hosted vector DB)
- Per-artist private vector stores + global store
- Inter- and intra-session memory with embeddings, salience, and roll-up
- Query management (rewrite, slots) + optional agentic validation/healing
- Clean DRF API, Celery ingestion, Postgres, Redis

---

## Architecture
- Django 5 + DRF: REST API, admin, JWT (SimpleJWT)
- Postgres: users, docs, memories, retrieval logs
- Redis: Celery broker/result backend
- Celery: background tasks (ingestion, remote delete)
- OpenAI: Vector Stores + Files (File Search), Embeddings, Chat Completions

No frontend in this repo. A minimal React/Vite UI can be added later.

---

## Data model (key tables)
- `accounts.User`: email login, role flags, `openai_vector_store_id` (personal store id)
- `docs.Document`: id, title, owner (null for global), scope (global|personal), mime, size, sha256, tags[], metadata, `openai_file_id`, `openai_vector_store_id`, status
- `docs.VectorStoreBinding`: scope + owner → `vector_store_id` (owner null = global)
- `memory.MemoryEntry`: type (short_term|episodic|long_term), content, metadata, `embedding_vector`, `salience_score`
- `retrieval.RetrievalLog`: query, intent, used stores/memories, token usage, latency, `agentic_score`, `agentic_pass`
- `accounts.Persona`: per-artist persona JSON (tone, risk profile, etc.)

---

## Core workflows
### 1) Ingestion (global or personal)
- Client calls `/api/docs/upload` with `scope` and a file or text.
- System:
  - Computes sha256 and creates `docs.Document` (status `uploaded`).
  - Uploads to OpenAI Files and attaches to the correct vector store:
    - Global: one shared store (created on first use and persisted).
    - Personal: per-artist store `artist_{userId}` (created on demand and persisted).
  - Saves `openai_file_id` and `openai_vector_store_id`, marks status `indexed`.
- Delete `/api/docs/<id>`: enqueues a task to detach file from store and delete it in OpenAI; then deletes the DB record.
- Reindex `/api/docs/reindex/<id>`: re-attaches or re-uploads if needed.

### 2) Retrieval (RAG via File Search)
- Endpoint: `POST /api/query/run` body: `{ query, mode, agentic? }`
  - `mode`: `global` | `personal` | `blended` (default)
- Orchestrator:
  - Classifies intent, rewrites query (canonical), selects vector stores by mode.
  - Calls Chat Completions with `tools=[{"type":"file_search"}]` and `attachments=[{vector_store_id}]`.
  - Fetches relevant memories (embedding + salience) and includes them.
  - Agentic (optional): self-grades the draft; if below threshold and enabled, runs one healing pass.
  - Logs to `RetrievalLog`; persists episodic + short-term memories.

### 3) Memory
- Intra-session: creates short-term memory for each turn; auto roll-up into an episodic summary when caps exceed thresholds.
- Inter-session: persists 2–4 sentence episodic summary after answers.
- Salience: `score = α*recency + β*frequency + γ*importance` (weights configurable).
- Retrieval ranks by similarity + salience.

---

## API
Auth
- POST `/api/auth/register`
- POST `/api/auth/login` (JWT)
- GET `/api/auth/me`

Persona
- GET/PUT `/api/persona`

Documents
- POST `/api/docs/upload` (JWT)
  - multipart: `file`, `scope` (global|personal), optional `tags` (JSON), `metadata` (JSON)
  - or JSON: `text`, `scope`, `tags`, `metadata`
- GET `/api/docs` (JWT) – filter by `scope`, `status`, `tag`
- POST `/api/docs/reindex/<uuid:id>` (JWT)
- DELETE `/api/docs/<uuid:id>` (JWT)
  - Global ops require admin

Query
- POST `/api/query/run`
  - `{ "query": "...", "mode": "blended|global|personal", "agentic": true|false }`

Memory
- CRUD `/api/memory/` (JWT)
- GET `/api/memory/relevant?q=...&top_m=3`

Health
- GET `/api/health/` – checks DB, Redis, and OpenAI; returns a brief list of vector stores.

---

## Environment
- `OPENAI_API_KEY` (required)
- `EMBEDDING_MODEL` (default `text-embedding-3-small`)
- `GEN_MODEL` (default `gpt-4o`)
- `RAG_PROVIDER=openai_file_search`
- `AGENTIC_ENABLED=false`
- `AGENTIC_THRESHOLD=75`
- Memory: `MEMORY_ALPHA`, `MEMORY_BETA`, `MEMORY_GAMMA`, `MEMORY_SHORT_TERM_LIMIT`, `MEMORY_SHORT_TERM_CHAR_BUDGET`
- Postgres: `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT`
- Redis: `REDIS_URL` (e.g., `redis://redis:6379/0`)

---

## Run (Docker)
- Build and start:
  - `docker-compose build --no-cache backend worker beat`
  - `docker-compose up -d postgres redis`
  - `docker-compose up -d backend worker beat`
- Logs:
  - `docker-compose logs -f backend | cat`
  - `docker-compose logs -f worker | cat`
- Health:
  - `curl http://localhost:8000/api/health/`

---

## Quick tests
- Upload personal DOCX/PDF/TXT:
```bash
curl -X POST http://localhost:8000/api/docs/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F scope=personal -F file=@contract.docx
```
- Run query (personal):
```bash
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"query":"what is my current and only contract?", "mode":"personal"}'
```
- Delete document:
```bash
curl -X DELETE http://localhost:8000/api/docs/<id> \
  -H "Authorization: Bearer $TOKEN"
```

---

## Why these choices
- OpenAI File Search: production-grade retrieval with citations; minimal ops burden.
- Per-artist vector stores: strict tenant isolation and simple governance.
- DRF + Celery + Postgres/Redis: proven stack for APIs and background work.
- Memory with embeddings + salience: robust recall without extra services.
- Agentic (opt-in): improves low-score answers with bounded latency/cost.

---

## Operations & maintenance
- Background tasks: ingestion and remote delete via Celery
- Health: `/api/health/` checks DB/Redis/OpenAI
- Logs: Django + Celery logs via `docker-compose logs`
- Migrations: `docker-compose exec backend python manage.py migrate`

---

## Roadmap (optional)
- Optional query fusion (subqueries fan-out and fusion) for hard queries
- Admin tooling for store/file introspection and cleanup

---

## License
Proprietary – internal use.
