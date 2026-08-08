# Weather Intelligence App

A semantic search application for weather data using Flask, Lakebase PostgreSQL, and pgvector.

## Overview

This application harvests unstructured weather text from the National Weather Service (NWS) API, vectorizes it using sentence transformers, stores it in Lakebase with pgvector, and provides a REST API for semantic search over weather documents.

## Architecture

```
NWS API → Flask API (/weather/sync) → Lakebase (weather_documents)
                                            ↓
                              Embedding Script (ingest_weather_embeddings.py)
                                            ↓
                            Lakebase (weather_embeddings with vector(384))
                                            ↓
                        Flask API (/weather/search) → Semantic Search Results
```

## Data Source Choice: National Weather Service API

**Why NWS API?**
- **Free & No API Key Required**: No authentication needed, generous rate limits
- **Rich Unstructured Text**: Provides narrative weather descriptions perfect for embedding
- **Multiple Data Types**: 
  - Active weather alerts with detailed descriptions and instructions
  - Multi-day forecasts with narrative `detailedForecast` per period
  - Hourly narrative forecasts
- **Reliable & Official**: Government API with high uptime
- **Location-Based**: Supports both lat/lon coordinates and state-level queries

**API Endpoints Used**:
1. `GET /points/{lat},{lon}` - Resolve location to grid point
2. `GET /gridpoints/{office}/{x},{y}/forecast` - Get narrative forecasts
3. `GET /alerts/active?area={state}` - Get active weather alerts

## Database Schema

### `weather_documents` Table

Stores raw weather data harvested from the API:

```sql
CREATE TABLE weather_documents (
    id TEXT PRIMARY KEY,                    -- Stable dedup key (alert ID or hash)
    location TEXT NOT NULL,                 -- City/state or lat,lon
    source_type TEXT NOT NULL,              -- 'alert' or 'forecast'
    headline TEXT,                          -- Short title (e.g., "Flash Flood Warning")
    event TEXT,                             -- Event type (e.g., "Flash Flood Warning")
    narrative_text TEXT NOT NULL,           -- Free-text body to embed
    issued_at TIMESTAMP,                    -- When issued/effective
    effective_at TIMESTAMP,                 -- When takes effect
    payload JSONB,                          -- Raw API response for provenance
    synced_at TIMESTAMP DEFAULT NOW(),      -- When synced to DB
    created_at TIMESTAMP DEFAULT NOW()
);
```

**Indexes**:
- `idx_weather_documents_synced_at` on `synced_at DESC`
- `idx_weather_documents_location` on `location`

### `weather_embeddings` Table

Stores vector embeddings for semantic search:

```sql
CREATE TABLE weather_embeddings (
    id SERIAL PRIMARY KEY,
    document_id TEXT REFERENCES weather_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,           -- Chunk number within document
    chunk_text TEXT NOT NULL,               -- The chunked text
    embedding vector(384),                  -- 384-dim embedding from all-MiniLM-L6-v2
    model_name TEXT DEFAULT 'sentence-transformers/all-MiniLM-L6-v2',
    created_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(document_id, chunk_index)
);
```

**Indexes**:
- `idx_weather_embeddings_vector` - HNSW index on `embedding` with `vector_cosine_ops`
- `idx_weather_embeddings_document_id` on `document_id`

## Chunking & Embedding Strategy

**Model**: `sentence-transformers/all-MiniLM-L6-v2`
- **Dimensions**: 384
- **Why**: Lightweight, fast, good balance of quality/performance, matches existing conventions

**Chunking Parameters**:
- `CHUNK_SIZE`: 800 characters
- `CHUNK_OVERLAP`: 100 characters
- **Strategy**: Sliding window with sentence-boundary detection
  - Attempts to break at periods or newlines when near the end
  - Only breaks if past 50% of chunk size (avoids tiny chunks)
  - Most NWS text is short enough that chunking rarely activates

**Why These Values?**
- 800 chars ≈ 150-200 tokens, well within model's context window
- 100-char overlap preserves context across chunk boundaries
- NWS alerts/forecasts are typically 200-1500 chars, so 1-3 chunks per document

## Installation & Setup

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Set Environment Variables

```bash
export DB_HOST="ep-bitter-union-d811868l.database.us-east-2.cloud.databricks.com"
export DB_NAME="databricks_postgres"
export DB_USER="STUDENT2"
export DB_PASSWORD="npg_vnkjJ8mALZ1X"
export DB_PORT="5432"
```

Or use `app.yaml` for Databricks Apps deployment.

### 3. Initialize Database Schema

```bash
python lakebase.py
```

This creates the `weather_documents` and `weather_embeddings` tables with proper indexes.

## Usage: End-to-End Pipeline

### Step 1: Sync Weather Data

Fetch weather documents from NWS API and store in `weather_documents`:

```bash
curl -X POST http://localhost:8000/weather/sync \
  -H "Content-Type: application/json" \
  -d '{
    "locations": ["Chicago, IL", "Austin, TX", "Miami, FL"],
    "limit": 50
  }'
```

**Response**:
```json
{
  "message": "Successfully synced 42 weather documents",
  "synced": 42,
  "locations": ["Chicago, IL", "Austin, TX", "Miami, FL"]
}
```

**Supported Location Formats**:
- `"City, State"` - e.g., `"Chicago, IL"`, `"Austin, TX"`
- `"lat,lon"` - e.g., `"41.8781,-87.6298"`

### Step 2: Generate Embeddings

Run the embedding ingestion script to chunk text and generate vectors:

```bash
python ingest_weather_embeddings.py
```

**What it does**:
1. Fetches unembedded documents from `weather_documents`
2. Chunks long text (800-char chunks, 100-char overlap)
3. Generates 384-dim embeddings using `all-MiniLM-L6-v2`
4. Writes embeddings to `weather_embeddings` via batched `psycopg2` inserts
5. Processes in batches of 50 documents until all are embedded

**Output**:
```
============================================================
Weather Document Embedding Ingestion
============================================================
Chunk size: 800 chars
Chunk overlap: 100 chars
Model: sentence-transformers/all-MiniLM-L6-v2
Batch size: 50 documents

Loading embedding model...
✓ Model loaded

Fetching up to 50 unembedded documents...
Found 42 documents to process

  Document abc123: 2 chunk(s)
  Document def456: 1 chunk(s)
  ...

  Inserting 67 embeddings...
  ✓ Inserted 67 embeddings

✓ No more unembedded documents found.
============================================================
Ingestion complete!
  Documents processed: 42
  Total chunks embedded: 67
============================================================
```

### Step 3: Semantic Search

Query the weather data using natural language:

```bash
curl -X POST http://localhost:8000/weather/search \
  -H "Content-Type: application/json" \
  -d '{
    "query": "flash flood risk this weekend",
    "top_k": 5
  }'
```

**Response**:
```json
{
  "query": "flash flood risk this weekend",
  "top_k": 5,
  "results": [
    {
      "document_id": "urn:oid:2.49.0.1.840.0.abc123",
      "location": "Chicago, IL",
      "source_type": "alert",
      "headline": "Flash Flood Warning",
      "event": "Flash Flood Warning",
      "chunk_text": "...FLASH FLOOD WARNING IN EFFECT UNTIL 8 PM CDT THIS EVENING... A Flash Flood Warning means flooding is imminent or occurring...",
      "chunk_index": 0,
      "similarity": 0.847,
      "issued_at": "2026-08-07T14:23:00+00:00"
    },
    ...
  ]
}
```

**Search Parameters**:
- `query` (required): Natural language query string
- `top_k` (optional): Number of results, default 5, clamped to 1-20

**Similarity Scoring**:
- Uses pgvector's `<=>` cosine distance operator
- Returns `1 - distance` as similarity (higher = more relevant)
- Results ranked by similarity (closest vectors first)

### Additional Endpoints

#### Health Check
```bash
curl http://localhost:8000/health
```

#### Database Stats
```bash
curl http://localhost:8000/stats
```

**Response**:
```json
{
  "document_count": 42,
  "source_types": 2,
  "embedding_count": 67,
  "documents_with_embeddings": 42,
  "last_sync": "2026-08-07T16:45:23+00:00"
}
```

## Running the App

### Local Development

```bash
python app.py
```

App runs on `http://localhost:8000`

### Databricks Apps Deployment

```bash
databricks apps deploy weather-intelligence \
  --source-code-path /Workspace/Users/vamsi.341@gmail.com/databricks-lakebase-app-day-2/weather-intelligence-app
```

## Project Structure

```
weather-intelligence-app/
├── app.py                          # Flask REST API (sync + search endpoints)
├── weather_client.py               # NWS API client
├── lakebase.py                     # Database connection & schema
├── ingest_weather_embeddings.py    # Embedding pipeline script
├── requirements.txt                # Python dependencies
├── app.yaml                        # Databricks Apps config
└── README_WEATHER.md               # This file
```

## Technical Decisions & Rationale

### 1. **psycopg2 for Database Operations (Not Spark JDBC)**
- Lakebase does not support Spark's JDBC writes reliably in this environment
- `psycopg2` with `execute_values` provides efficient bulk inserts
- Direct SQL control for pgvector-specific operations (HNSW index, `<=>` operator)

### 2. **HNSW Index for Vector Search**
- Approximate nearest neighbor (ANN) index for fast similarity search
- `vector_cosine_ops` optimizes for cosine distance (our similarity metric)
- Tradeoff: slightly less accurate than exact search, but 10-100x faster

### 3. **Single Embedding Model**
- Load `all-MiniLM-L6-v2` once at app startup (not per-request)
- Same model for ingestion and query embedding ensures compatibility
- 384 dimensions: good balance of quality, speed, and storage

### 4. **Document Deduplication**
- Alert documents use NWS-provided `id` field (stable)
- Forecast documents hash `location + timestamp` for dedup
- `ON CONFLICT` upsert ensures idempotency (safe to re-sync)

### 5. **Chunking Strategy**
- Only chunks documents > 800 chars (most NWS text doesn't need it)
- Sentence-boundary detection prevents mid-sentence breaks
- Overlap preserves context for semantic coherence

## Known Limitations & Future Improvements

### Limitations

1. **Limited City Coverage**
   - Hardcoded city→coordinates mapping for ~8 cities
   - **Fix**: Add geocoding service (e.g., Nominatim) or expand city dictionary

2. **No Incremental Sync**
   - `/weather/sync` re-fetches all data (relies on dedup)
   - **Fix**: Track `last_sync` per location, only fetch new alerts/forecasts

3. **No Real-Time Updates**
   - Manual trigger required for sync + embedding
   - **Fix**: Add scheduled job (cron/Airflow) to auto-sync every hour

4. **Single-Batch Embedding**
   - Embedding script processes all documents sequentially
   - **Fix**: Add parallel processing with `ThreadPoolExecutor` or multiprocessing

5. **No Query Caching**
   - Every search re-embeds the query
   - **Fix**: Cache embeddings for common queries (TTL-based)

### Potential Enhancements

1. **Multi-Location Search**: Filter results by location (`WHERE location IN (...)` before vector search)
2. **Time-Range Filters**: Filter by `issued_at` (e.g., "floods this weekend" → time filter + vector search)
3. **Hybrid Search**: Combine keyword (full-text) and vector search for better precision
4. **Result Reranking**: Use a cross-encoder model to rerank top-K results
5. **User Feedback Loop**: Let users mark results as relevant/irrelevant to improve embeddings
6. **Alert Notifications**: Push critical alerts (e.g., tornado warnings) to users via webhook

## Performance Notes

- **Ingestion**: ~50 docs/minute (embedding generation is the bottleneck)
- **Search Latency**: < 100ms for top-5 search (with HNSW index)
- **Database Size**: ~1KB per document, ~2KB per embedding chunk
  - 1000 documents ≈ 1MB documents + 2-3MB embeddings

## Troubleshooting

### "No weather embeddings found"
**Cause**: `/weather/search` called before embeddings ingested  
**Fix**: Run `python ingest_weather_embeddings.py` first

### "API error 404"
**Cause**: Invalid lat/lon or unsupported city  
**Fix**: Use valid coordinates or add city to `city_coords` dict in `weather_client.py`

### "Embedding dimension mismatch"
**Cause**: Using different model for query vs. ingestion  
**Fix**: Ensure both use `all-MiniLM-L6-v2` (384 dims)

### "Slow vector search"
**Cause**: Missing HNSW index  
**Fix**: Run `python lakebase.py` to create index

## License

Educational use only. NWS data is public domain.

---

**Built with**: Flask, Lakebase PostgreSQL, pgvector, sentence-transformers, NWS API