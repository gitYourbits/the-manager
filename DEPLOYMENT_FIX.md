# Critical Fix: Qdrant Embedding Dimension Mismatch

## Root Cause
Your `.env` file is missing `EMBEDDING_DIM`, causing a mismatch between:
- **Embeddings created**: 1536 dims (text-embedding-3-small default)
- **Qdrant collections**: 3072 dims (from previous setup or memory system)

This causes **404 Not Found** during search because collections either:
1. Don't exist (never created), OR
2. Exist with wrong dimensions (3072) and embeddings can't be inserted/searched

## Fix Steps

### 1. Check Current Embedding Model Dimensions
```bash
# On production server
grep -E "EMBEDDING_MODEL|EMBEDDING_DIM" .env
```

**If using `text-embedding-3-small`**: Dimensions are **1536**  
**If using `text-embedding-3-large`**: Dimensions are **3072**

### 2. Update `.env` File
Add the correct `EMBEDDING_DIM` to your `.env` file:

```bash
# For text-embedding-3-small (RECOMMENDED for speed/cost)
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIM=1536

# OR for text-embedding-3-large (better quality, slower, more expensive)
EMBEDDING_MODEL=text-embedding-3-large
EMBEDDING_DIM=3072
```

### 3. Delete Existing Qdrant Collections (Fresh Start)
```bash
# On Qdrant Cloud dashboard or via API
curl -X DELETE 'https://00356b1a-fc69-46a0-949e-5c942ae34bc4.us-west-1-0.aws.cloud.qdrant.io:6333/collections/doc_descriptions' \
  -H "api-key: YOUR_QDRANT_API_KEY"

curl -X DELETE 'https://00356b1a-fc69-46a0-949e-5c942ae34bc4.us-west-1-0.aws.cloud.qdrant.io:6333/collections/doc_chunks' \
  -H "api-key: YOUR_QDRANT_API_KEY"
```

OR use Qdrant Cloud UI to delete collections manually.

### 4. Restart Backend/Worker
```bash
docker compose -f docker-compose.prod.yml build --no-cache backend worker
docker compose -f docker-compose.prod.yml up -d backend worker
```

The system will now:
- Create collections with **correct dimensions** (1536 or 3072 based on `.env`)
- Re-upload documents to trigger re-indexing with correct embeddings

### 5. Re-upload Documents
Since collections are fresh, you need to re-upload all documents:

```bash
# Example: Upload personal doc
curl -X POST https://aiworldsystem.com/api/docs/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F scope=personal \
  -F file=@contract.docx
```

### 6. Verify Collections Created
```bash
# Check collections
curl 'https://00356b1a-fc69-46a0-949e-5c942ae34bc4.us-west-1-0.aws.cloud.qdrant.io:6333/collections' \
  -H "api-key: YOUR_QDRANT_API_KEY"

# Should show:
# {
#   "result": {
#     "collections": [
#       {"name": "doc_descriptions"},
#       {"name": "doc_chunks"}
#     ]
#   }
# }
```

### 7. Test Query
```bash
curl -X POST https://aiworldsystem.com/api/query/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"what is my contract with philip molica?"}'

# Expected: Relevant context retrieved and answer provided
```

## Why This Happened
1. Qdrant collections are created on **first ingestion** or when `ensure_collections()` is called
2. If `EMBEDDING_DIM` is not set, it defaults to **1536** in `retrieval/qdrant_client.py:54`
3. But memory embeddings were created with 3072 dims (visible in logs: `vec_dim=3072`)
4. This suggests an earlier version used `text-embedding-3-large` or a different model
5. When you switched to `text-embedding-3-small`, the dimensions mismatched

## Recommendation
**Use `text-embedding-3-small` (1536 dims)** unless you need the highest quality:
- ✅ **Faster** embedding generation
- ✅ **Lower cost** (tokens)
- ✅ **Lower latency** for users
- ❌ Slightly lower retrieval quality (but still excellent)

For production AI assistant, **speed matters** more than marginal quality gains.

