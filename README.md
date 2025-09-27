# AI Manager (Backend)

Personal AI manager with document-centric retrieval, hierarchical memory, and an intelligent orchestrator. Stack: Django REST Framework, Postgres, Redis/Celery, Qdrant (vector DB), OpenAI (embeddings + generation only).

## Architecture (concise)
- Django 5 + DRF: REST API, JWT (SimpleJWT)
- Postgres: users, docs, chunks, memories, retrieval logs
- Redis + Celery: background ingestion/summarization
- Qdrant: vectors for doc-descriptions/chunks
- OpenAI: embeddings + chat completions (no file_search)

## Data model (key)
- `docs.Document`: title, owner/null (personal|global), metadata, description(+tokens)
- `docs.DocChunk`: per-document chunks with tokens, precomputed summary, embedding
- `memory.MemoryEntry`: SHORT_TERM, BLOCK, EPISODIC (+conversation_id), salience, embedding
- `retrieval.RetrievalLog`: query, intent, used docs/chunks, memories, latency, usage
- `accounts.User`: auth, roles

## Core workflows
1) Ingestion
- Upload `/api/docs/upload` (file or text; scope=personal|global)
- Create `Document`; compute description; 800-token chunks with 100 overlap; per-chunk ~160-token summaries; embed description/chunks; upsert to Qdrant.

2) Retrieval (Entity-led)
- Intent classification (incl. `rewrite_transform_document`)
- Target documents via description similarity (Qdrant)
- Top‑k chunk search within target docs; budget-aware context: use full chunks if fit, else summaries
- Whole‑doc rewrite: ordered full chunks, summary fallback under budget

3) Memory
- Intra-chat: BLOCK (decisions/actions), rolling EPISODIC per conversation with recency emphasis; SHORT_TERM per turn + roll-up
- Inter-chat: current episodic prioritized; add relevant cross‑chat episodic(s) under a memory budget

4) Generation
- Single pass with explicit evidence + budgeted memories; clarifier question if query is vague and no usable context
- Streaming: final text emitted in small chunks

## API surface (minimal)
- POST `/api/auth/register` | `/api/auth/login` | GET `/api/auth/me`
- GET/PUT `/api/persona`
- POST `/api/docs/upload` | GET `/api/docs` | POST `/api/docs/reindex/<id>` | DELETE `/api/docs/<id>`
- POST `/api/query/run` body: `{ query, mode?: blended|personal|global, agentic?: bool, conversation_id?: uuid }`
- POST `/api/query/stream` same body; SSE-like chunks of final text
- GET `/api/health/`

## Environment
- `OPENAI_API_KEY` (required)
- `GEN_MODEL` (default `gpt-4o`), `EMBEDDING_MODEL` (default `text-embedding-3-small`), `EMBEDDING_DIM=1536`
- `GEN_TOTAL_BUDGET_TOKENS` (e.g., 6000)
- Qdrant: `QDRANT_URL=http://qdrant:6333`
- Postgres: `POSTGRES_*`, Redis: `REDIS_URL`
- Memory tuning: `MEMORY_ALPHA`, `MEMORY_BETA`, `MEMORY_GAMMA`, `MEMORY_SHORT_TERM_LIMIT`, `MEMORY_SHORT_TERM_CHAR_BUDGET`

## Run (Docker)
1) Build & start
```bash
docker-compose build --no-cache backend worker beat
docker-compose up -d postgres redis qdrant
docker-compose up -d backend worker beat
```
2) Migrate & health
```bash
docker-compose exec backend python manage.py migrate
curl http://localhost:8000/api/health/
```

## Quick verification
1) Upload a personal text doc
```bash
TOKEN=<jwt>
curl -X POST http://localhost:8000/api/docs/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F scope=personal -F text='Project plan: milestones A, B, C. Budget 10k. Owner: Me.'
```
2) Ask a question (personal)
```bash
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"query":"what are our milestones?", "mode":"personal"}'
```
Expect: targeted doc → top-k chunks → concise answer citing [Doc: Title].

3) Whole-doc rewrite
```bash
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"query":"rewrite the uploaded plan into a 3-step actionable roadmap", "mode":"personal"}'
```
Expect: ordered chunks; summaries only if over budget; complete rewritten draft.

4) Clarifier behavior
```bash
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"query":"do it", "mode":"personal"}'
```
Expect: one short clarifying question if no usable context.

5) Inter-chat memory
Use a `conversation_id` across turns; expect BLOCKs captured (decisions) and a rolling episodic; future turns should include current episodic and relevant cross‑chat episodic under budget.

## Operational notes
- Logs: `docker-compose logs -f backend | cat` and `worker`
- Reindex a document: `POST /api/docs/reindex/<id>`
- Delete a document: `DELETE /api/docs/<id>`

## How requirements are met
- Personal KB: document targeting via description embeddings; chunk‑level evidence; summaries for budget
- Global KB: simple Qdrant semantic reference path
- Main Entity: smart intent (incl. whole‑doc rewrite), clarifier, budget manager, single pass
- Memory: BLOCK + episodic (intra), inter‑chat episodic referencing; conversation‑scoped updates

## License
Proprietary – internal use.