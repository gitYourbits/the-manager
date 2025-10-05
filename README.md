# AI Manager

**Personal AI assistant with document-centric retrieval, hierarchical memory, and an intelligent orchestrator.**

Four-pillar architecture: **Personal KB** (primary), **Global KB** (reference), **Memory** (intra/inter-chat), **Entity** (orchestrator).

**Stack**: Django 5 + DRF, Postgres, Redis/Celery, Qdrant (vector DB), OpenAI (embeddings + generation only, no file_search/tools).

## Architecture Overview
- **Django 5 + DRF**: REST API, JWT authentication (SimpleJWT)
- **Postgres**: System of record for users, documents, chunks, memories, retrieval logs
- **Redis + Celery**: Background ingestion, chunking, summarization tasks
- **Qdrant**: Vector DB with two collections (`doc_descriptions`, `doc_chunks`)
- **OpenAI**: Embeddings (`text-embedding-3-small`) + Chat Completions (`gpt-4o`) only

## Data model (key)
- `docs.Document`: title, owner/null (personal|global), metadata, description(+tokens)
- `docs.DocChunk`: per-document chunks with tokens, precomputed summary, embedding
- `memory.MemoryEntry`: SHORT_TERM, BLOCK, EPISODIC (+conversation_id), salience, embedding
- `retrieval.RetrievalLog`: query, intent, used docs/chunks, memories, latency, usage
- `accounts.User`: auth, roles

## Core Workflows

### 1. Document Ingestion (Celery Background Tasks)
**Endpoint**: `POST /api/docs/upload` (file or text; `scope=personal|global`)

**Process**:
1. Create `Document` record (Postgres)
2. Generate document description from first 1200 chars → embed → upsert to Qdrant `doc_descriptions`
3. Chunk text using tiktoken:
   - **800 tokens per chunk** (target)
   - **100 tokens overlap** between chunks
   - Fallback: word-based if tiktoken unavailable
4. For each chunk:
   - Generate **~160-token summary** via LLM
   - Compute embedding (OpenAI `text-embedding-3-small`)
   - Store `DocChunk` (Postgres) with `chunk_text`, `summary_text`, token counts, embedding
   - Upsert to Qdrant `doc_chunks` with `document_id`, `owner_id`, `scope`, `ordinal`, `section`
5. Mark document as `STATUS_INDEXED`

### 2. Retrieval (Entity-Led, Document-Centric)
**Endpoint**: `POST /api/query/run` (primary, non-streaming) or `POST /api/query/stream` (optional SSE)

**Process**:
1. **Intent Classification**: LLM classifies query intent (e.g., `info`, `contract_review`, `rewrite_transform_document`, `unknown`)
2. **Query Rewriting**: LLM expands/clarifies vague queries for better retrieval
3. **Memory Retrieval**: Fetch top-5 BLOCK memories + current conversation's episodic + relevant cross-chat episodic (if `conversation_id` provided)
4. **Document Targeting**: Qdrant similarity search on `doc_descriptions` → top-3 documents (personal + global auto-blended)
5. **Chunk Selection**:
   - **Standard queries**: Qdrant similarity search on `doc_chunks` within targeted docs → top-16 chunks
   - **Whole-doc rewrite** (`rewrite_transform_document`): Fetch ALL chunks in ordinal order
6. **Token Budget Allocation**:
   - Total: 6000 tokens (configurable via `GEN_TOTAL_BUDGET_TOKENS`)
   - Evidence: 60% (3600 tokens)
   - Memories: 20% (1200 tokens)
   - System prompt + output: 20%
7. **Context Materialization**:
   - Prefer full `chunk_text` if within budget
   - Fallback to precomputed `summary_text` when budget exceeded
   - Format: `[Doc: Title] chunk_or_summary_text`
8. **Clarification Check**: If query is vague (e.g., "do it", "fix it") AND no context/memories → ask clarifying question
9. **Generation**: Single-pass Chat Completions with system prompt + evidence + memories → final answer

### 3. Memory System (Hierarchical, Conversation-Scoped)
**Types**:
- **SHORT_TERM**: Per-turn memory with roll-up for importance tracking
- **BLOCK**: Key decisions, actions, or insights (intra-chat, conversation-scoped)
- **EPISODIC**: Rolling summary of conversation with recency emphasis (2-4 sentences)

**Intra-Chat**:
- **BLOCK memories**: Extracted dynamically by LLM during conversations (e.g., "user decided to fix clause 3.2 in contract")
- **EPISODIC summary**: Updated after each turn, combining previous summary + new turn (favors recent context, older events fade)

**Inter-Chat**:
- Retrieval prioritizes current conversation's episodic
- Adds relevant cross-chat episodics via similarity × salience scoring (limit: 1-2)

**Retrieval**: Top-5 BLOCKs + current episodic + cross-chat episodic(s), all under memory token budget

### 4. Generation & Clarification
**Single-Pass Generation**:
- Explicit context (evidence + memories) passed to Chat Completions
- Citations: `[Doc: Title]` format
- No OpenAI file_search or tools

**Clarification Logic**:
- **NEVER clarifies**: Greetings (`hello`, `hi`), meta-queries (`what can you do`, `introduce yourself`), general knowledge questions
- **CLARIFIES ONLY**: Truly vague actions with no context (e.g., `do it`, `fix it`, `change it`)
- **Self-Aware**: Can introduce itself, explain capabilities, answer from domain knowledge when no docs uploaded

**Streaming** (Optional, `/api/query/stream`):
- Emits status messages (`__STATUS__:...`) for workflow steps
- Final text emitted in 500-char chunks
- Same logic as non-streaming (no OpenAI streaming tools)

## API Endpoints

### Authentication
- **POST** `/api/auth/register` - Register new user (body: `username`, `password`, `email`)
- **POST** `/api/auth/login` - Login (body: `username`, `password`) → returns JWT access/refresh tokens
- **GET** `/api/auth/me` - Get current user profile (requires auth)

### Persona Management
- **GET** `/api/persona` - Get user's persona settings
- **PUT** `/api/persona` - Update persona (body: JSON object with persona fields)

### Documents
- **POST** `/api/docs/upload` - Upload document (multipart: `file` or `text`, `scope=personal|global`, `metadata`, `tags`)
- **GET** `/api/docs` - List documents (query: `scope`, `status`, `tag`, `page`)
- **POST** `/api/docs/reindex/<uuid:id>` - Re-index existing document
- **DELETE** `/api/docs/<uuid:id>` - Delete document (also deletes from Qdrant)

### Query / Conversation
- **POST** `/api/query/run` ⭐ **Primary** - Non-streaming query
  - Body: `{ "query": "...", "conversation_id": "uuid-optional", "agentic": false }`
  - Returns: `{ "text": "...", "intent": "...", "latency_ms": 123, ... }`
- **POST** `/api/query/stream` - Streaming query (SSE)
  - Body: same as `/api/query/run`
  - Returns: `text/event-stream` with `__STATUS__:...` for workflow steps + text chunks
  - **Note**: Optional; frontend uses `/api/query/run` by default

### Memory & Conversations
- **GET** `/api/conversations` - List user's conversations
- **GET** `/api/conversations/<uuid:id>` - Get conversation details
- **DELETE** `/api/conversations/<uuid:id>` - Delete conversation
- **GET** `/api/memory` - List user's memories (filters: `type`, `conversation_id`)
- **DELETE** `/api/memory/<uuid:id>` - Delete memory

### Health
- **GET** `/api/health/` - Health check (returns `{ "ok": true }`)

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

## Testing & Verification

### Prerequisites
1. **Qdrant** running (local or cloud URL in `.env`)
2. **Postgres** and **Redis** running
3. **OpenAI API key** set in `.env`
4. Backend, worker, beat containers started

### Test 1: Document Upload & Ingestion
```bash
# Login and get JWT token
TOKEN=$(curl -s -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"testuser","password":"testpass"}' | jq -r '.access')

# Upload a personal document
curl -X POST http://localhost:8000/api/docs/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F scope=personal \
  -F text='Project Alpha: Milestones: (1) Research phase, (2) Development, (3) Launch. Budget: $50k. Owner: Alice.'

# Wait ~30s for ingestion (check worker logs)
# Verify document is indexed
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/docs
```
**Expected**: Document with `status=indexed`, chunks in Qdrant

### Test 2: Basic Query (Document Targeting)
```bash
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"What are the milestones for Project Alpha?"}'
```
**Expected**: 
- Response cites `[Doc: Project Alpha]`
- Lists all 3 milestones accurately
- Latency < 5s

### Test 3: Whole-Document Rewrite
```bash
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"Rewrite Project Alpha plan as a 3-bullet executive summary"}'
```
**Expected**:
- Intent: `rewrite_transform_document`
- All chunks retrieved in order
- Complete rewrite (not excerpt)

### Test 4: Clarification Behavior
```bash
# Vague query with no context
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"do it"}'
```
**Expected**: Short clarifying question (e.g., "Could you clarify what you'd like me to do?")

```bash
# Greeting (should NOT clarify)
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"hello, introduce yourself"}'
```
**Expected**: Friendly intro explaining capabilities (no clarifying question)

### Test 5: Memory & Conversation Continuity
```bash
# First turn with conversation_id
CONV_ID=$(uuidgen)
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"query\":\"What's our budget for Project Alpha?\",\"conversation_id\":\"$CONV_ID\"}"

# Second turn (same conversation)
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d "{\"query\":\"Can we reduce it by 20%?\",\"conversation_id\":\"$CONV_ID\"}"
```
**Expected**:
- Second turn references first turn's context (knows "it" = Project Alpha budget)
- Episodic memory updated after each turn
- Check memories: `curl -H "Authorization: Bearer $TOKEN" "http://localhost:8000/api/memory?conversation_id=$CONV_ID"`

### Test 6: Streaming Endpoint (Optional)
```bash
curl -N -X POST http://localhost:8000/api/query/stream \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"Explain Project Alpha goals"}' | cat
```
**Expected**:
- Status messages: `__STATUS__:Understanding your request…`, `__STATUS__:Retrieving documents…`, etc.
- Text chunks streamed progressively
- No hang or freeze

### Test 7: Global KB (Admin-Only Upload)
```bash
# Upload global document (requires staff user)
curl -X POST http://localhost:8000/api/docs/upload \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -F scope=global \
  -F text='Music industry standard: Album rollout takes 3-6 months. Singles release 2-4 weeks apart.'

# Query (auto-blends personal + global)
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"What's the standard album rollout timeline?"}'
```
**Expected**: Cites global document + any relevant personal docs

### Test 8: No Documents Uploaded
```bash
# Query with no uploaded docs
curl -X POST http://localhost:8000/api/query/run \
  -H "Authorization: Bearer $NEW_USER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"What is my contract with XYZ?"}'
```
**Expected**: "I don't have access to that document yet. Could you upload it so I can help you analyze it?"

## Operational notes
- Logs: `docker-compose logs -f backend | cat` and `worker`
- Reindex a document: `POST /api/docs/reindex/<id>`
- Delete a document: `DELETE /api/docs/<id>`

## Architecture Requirements Alignment

| Requirement | Implementation | Status |
|-------------|----------------|--------|
| **Personal KB** | Document targeting via description embeddings → chunk-level evidence → precomputed summaries for budget | ✅ 100% |
| **Global KB** | Simple Qdrant semantic search; auto-blended with personal when `artist_id` present | ✅ 100% |
| **Main Entity** | Smart intent classification (incl. `rewrite_transform_document`), query rewriting, token budget manager, clarifier (only for vague queries), single-pass generation, self-aware | ✅ 100% |
| **Memory System** | BLOCK + rolling episodic (intra-chat), cross-chat episodic referencing (inter-chat), conversation-scoped updates, budget-aware retrieval | ✅ 100% |
| **Qdrant** | Two collections (`doc_descriptions`, `doc_chunks`) with structured payloads; resilient to missing collections | ✅ 100% |
| **OpenAI Usage** | Embeddings + chat completions only; no file_search/tools/streaming APIs | ✅ 100% |
| **Error Handling** | All embedding/Qdrant/generation calls wrapped; safe fallbacks; top-level 500 prevention | ✅ 100% |
| **Documentation** | Complete workflow explanations, API reference, testing guide, ADR | ✅ 100% |

## Key Features
- **Document-Centric Retrieval**: Target documents first, then select best chunks → higher accuracy
- **Precomputed Summaries**: Zero-latency fallback when context exceeds budget
- **Hierarchical Memory**: BLOCK (key decisions) + episodic (rolling summary) + cross-chat referencing
- **Intelligent Clarification**: Only for truly vague queries; self-aware for greetings/capabilities
- **Token Budget Management**: 60% evidence, 20% memories, 20% system/output
- **Production-Ready**: Robust error handling, comprehensive logging, Docker-ready, migration-managed

## License
Proprietary – internal use.