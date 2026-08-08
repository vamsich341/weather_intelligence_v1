"""Embedding ingestion script for weather documents.

Reads unembedded documents from weather_documents, chunks text,
generates embeddings, and writes to weather_embeddings table.

Usage:
    python ingest_weather_embeddings.py
"""
import sys
from sentence_transformers import SentenceTransformer
from psycopg2.extras import execute_values, RealDictCursor
from lakebase import get_connection
import time

# Chunking parameters
CHUNK_SIZE = 800  # characters
CHUNK_OVERLAP = 100  # characters
MODEL_NAME = 'sentence-transformers/all-MiniLM-L6-v2'
BATCH_SIZE = 50  # Process this many documents at a time

def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP):
    """Split text into overlapping chunks."""
    if len(text) <= chunk_size:
        return [text]
    
    chunks = []
    start = 0
    
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        
        # Try to break at sentence boundary if possible
        if end < len(text):
            last_period = chunk.rfind('.')
            last_newline = chunk.rfind('\n')
            break_point = max(last_period, last_newline)
            
            if break_point > chunk_size * 0.5:  # Only break if we're past halfway
                chunk = chunk[:break_point + 1]
                end = start + break_point + 1
        
        chunks.append(chunk.strip())
        start = end - overlap
    
    return chunks

def get_unembedded_documents(limit: int = 1000):
    """Fetch documents that don't have embeddings yet."""
    with get_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT d.id, d.narrative_text
                FROM weather_documents d
                LEFT JOIN weather_embeddings e ON d.id = e.document_id
                WHERE e.document_id IS NULL
                LIMIT %s
            """, (limit,))
            return cur.fetchall()

def insert_embeddings(embeddings_batch):
    """Insert a batch of embeddings into the database."""
    if not embeddings_batch:
        return 0
    
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Prepare data for bulk insert
            values = []
            for emb in embeddings_batch:
                # Convert embedding list to PostgreSQL vector format
                vector_str = '[' + ','.join(map(str, emb['embedding'])) + ']'
                values.append((
                    emb['document_id'],
                    emb['chunk_index'],
                    emb['chunk_text'],
                    vector_str,
                    MODEL_NAME
                ))
            
            # Use execute_values for efficient bulk insert
            execute_values(
                cur,
                """
                INSERT INTO weather_embeddings 
                (document_id, chunk_index, chunk_text, embedding, model_name)
                VALUES %s
                ON CONFLICT (document_id, chunk_index) DO UPDATE SET
                    chunk_text = EXCLUDED.chunk_text,
                    embedding = EXCLUDED.embedding::vector,
                    model_name = EXCLUDED.model_name,
                    created_at = CURRENT_TIMESTAMP
                """,
                values,
                template="(%s, %s, %s, %s::vector, %s)"
            )
            conn.commit()
    
    return len(embeddings_batch)

def main():
    """Main embedding ingestion pipeline."""
    print("=" * 60)
    print("Weather Document Embedding Ingestion")
    print("=" * 60)
    print(f"Chunk size: {CHUNK_SIZE} chars")
    print(f"Chunk overlap: {CHUNK_OVERLAP} chars")
    print(f"Model: {MODEL_NAME}")
    print(f"Batch size: {BATCH_SIZE} documents")
    print()
    
    # Load embedding model
    print("Loading embedding model...")
    model = SentenceTransformer(MODEL_NAME)
    print("✓ Model loaded\n")
    
    total_processed = 0
    total_chunks = 0
    
    while True:
        # Fetch unembedded documents
        print(f"Fetching up to {BATCH_SIZE} unembedded documents...")
        documents = get_unembedded_documents(limit=BATCH_SIZE)
        
        if not documents:
            print("\n✓ No more unembedded documents found.")
            break
        
        print(f"Found {len(documents)} documents to process\n")
        
        # Process each document
        embeddings_batch = []
        
        for doc in documents:
            doc_id = doc['id']
            text = doc['narrative_text']
            
            # Chunk the text
            chunks = chunk_text(text)
            print(f"  Document {doc_id}: {len(chunks)} chunk(s)")
            
            # Generate embeddings for each chunk
            for chunk_idx, chunk_text in enumerate(chunks):
                try:
                    embedding = model.encode(chunk_text).tolist()
                    embeddings_batch.append({
                        'document_id': doc_id,
                        'chunk_index': chunk_idx,
                        'chunk_text': chunk_text,
                        'embedding': embedding
                    })
                except Exception as e:
                    print(f"    ⚠ Error embedding chunk {chunk_idx}: {e}")
        
        # Insert embeddings in bulk
        if embeddings_batch:
            print(f"\n  Inserting {len(embeddings_batch)} embeddings...")
            try:
                inserted = insert_embeddings(embeddings_batch)
                total_processed += len(documents)
                total_chunks += inserted
                print(f"  ✓ Inserted {inserted} embeddings\n")
            except Exception as e:
                print(f"  ⚠ Error inserting embeddings: {e}\n")
                break
        
        # Rate limiting / pause
        time.sleep(0.5)
    
    print("=" * 60)
    print(f"Ingestion complete!")
    print(f"  Documents processed: {total_processed}")
    print(f"  Total chunks embedded: {total_chunks}")
    print("=" * 60)

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n⚠ Interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n⚠ Fatal error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)