# ADR-0001: Four-Pillar Architecture (Personal KB, Global KB, Memory, Entity)

Status: accepted

## Context

We refactor the system to prioritize accuracy, reliability, and low latency. We remove OpenAI File Search and external vector stores. Postgres remains system-of-record; Qdrant is the vector DB.

Pillars:
- Personal KB (primary). Document-centric: description embeddings for doc targeting; per-chunk embeddings; precomputed summaries and token counts for budget-aware retrieval.
- Global KB (reference-only). Simple semantic search in Qdrant; only used when the Entity decides domain clarification is needed.
- Memory. Intra-chat blocks + rolling episodic with recency decay; inter-chat is referential (episodic pointers). Retrieval returns top-5 blocks + current episodic; optionally 1–2 cross-chat episodics.
- Entity (LLM orchestrator). Classifies intent, rewrites queries, manages token budget, calls KBs, handles errors and clarifies vague queries; assembles final answer with citations.

## Decisions

1) Qdrant as vector DB. Two collections: `doc_descriptions` (one point/doc) and `doc_chunks` (one point/chunk). Payload includes `document_id`, `owner_id`, `scope`, `ordinal`, `section`.

2) Ingestion:
   - Compute high-quality document description and embedding; upsert to `doc_descriptions`.
   - Chunk source, store `DocChunk` rows with chunk/summary text, token counts, chunk embeddings; upsert to `doc_chunks`.

3) Retrieval:
   - Entity embeds the canonicalized query.
   - Target documents by description similarity (scoped by mode).
   - Retrieve top-k chunks from targeted docs by similarity.
   - Materialize with a budget: full chunks if they fit; otherwise summaries.

4) Global KB:
   - Simple Qdrant semantic search; only when Entity classifies domain clarification.

5) Memory:
   - Add BLOCK type and conversation linkage; maintain episodic summary; retrieve top-5 + episodics under the same budget manager.

6) Generation:
   - Single-pass Chat Completions with explicit context; no file_search/tools streaming. Streaming emits the final text in small chunks.

## Consequences

- Lower latency; fewer external dependencies during retrieval.
- Deterministic, document-aware evidence selection; better accuracy.
- Streaming endpoint emits the final text in small chunks (no OpenAI file_search).


