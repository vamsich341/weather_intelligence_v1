"""Lakebase PostgreSQL connection and schema management."""
import os
import psycopg2
from psycopg2.extras import RealDictCursor
from contextlib import contextmanager

# Database configuration
DB_HOST = os.environ.get('DB_HOST', 'ep-bitter-union-d811868l.database.us-east-2.cloud.databricks.com')
DB_NAME = os.environ.get('DB_NAME', 'databricks_postgres')
DB_USER = os.environ.get('DB_USER', 'STUDENT2')
DB_PORT = os.environ.get('DB_PORT', '5432')
DB_PASSWORD = os.environ.get('DB_PASSWORD', 'npg_vnkjJ8mALZ1X')

CONNECTION_STRING = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}?sslmode=require"

@contextmanager
def get_connection():
    """Context manager for database connections."""
    conn = psycopg2.connect(CONNECTION_STRING)
    try:
        yield conn
    finally:
        conn.close()

def init_schema():
    """Initialize database schema for weather intelligence app."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Enable pgvector extension
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            
            # Create weather_documents table
            cur.execute("""
                CREATE TABLE IF NOT EXISTS weather_documents (
                    id TEXT PRIMARY KEY,
                    location TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    headline TEXT,
                    event TEXT,
                    narrative_text TEXT NOT NULL,
                    issued_at TIMESTAMP,
                    effective_at TIMESTAMP,
                    payload JSONB,
                    synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            
            # Create index on synced_at for efficient querying
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_weather_documents_synced_at 
                ON weather_documents(synced_at DESC);
            """)
            
            # Create index on location
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_weather_documents_location 
                ON weather_documents(location);
            """)
            
            # Create weather_embeddings table with vector column
            cur.execute("""
                CREATE TABLE IF NOT EXISTS weather_embeddings (
                    id SERIAL PRIMARY KEY,
                    document_id TEXT NOT NULL REFERENCES weather_documents(id) ON DELETE CASCADE,
                    chunk_index INTEGER NOT NULL,
                    chunk_text TEXT NOT NULL,
                    embedding vector(384),
                    model_name TEXT NOT NULL DEFAULT 'sentence-transformers/all-MiniLM-L6-v2',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(document_id, chunk_index)
                );
            """)
            
            # Create HNSW index for fast vector similarity search
            # Using cosine distance operator
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_weather_embeddings_vector 
                ON weather_embeddings 
                USING hnsw (embedding vector_cosine_ops);
            """)
            
            # Create index on document_id for joins
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_weather_embeddings_document_id 
                ON weather_embeddings(document_id);
            """)
            
            conn.commit()
            print("✓ Database schema initialized successfully")

def get_stats():
    """Get database statistics."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT 
                    (SELECT COUNT(*) FROM weather_documents) as document_count,
                    (SELECT COUNT(*) FROM weather_embeddings) as embedding_count,
                    (SELECT COUNT(DISTINCT document_id) FROM weather_embeddings) as documents_with_embeddings
            """)
            return dict(cur.fetchone())

if __name__ == '__main__':
    print("Initializing Lakebase schema...")
    init_schema()
    stats = get_stats()
    print(f"\nCurrent stats:")
    print(f"  Documents: {stats['document_count']}")
    print(f"  Embeddings: {stats['embedding_count']}")
    print(f"  Documents with embeddings: {stats['documents_with_embeddings']}")