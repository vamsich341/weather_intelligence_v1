"""Weather Intelligence Flask API."""
import os
import json
from flask import Flask, request, jsonify
from psycopg2.extras import RealDictCursor, execute_values
from sentence_transformers import SentenceTransformer
from datetime import datetime

from lakebase import get_connection, init_schema
from weather_client import WeatherClient

app = Flask(__name__)

# Initialize database schema on startup
try:
    init_schema()
    print("✓ Database schema initialized")
except Exception as e:
    print(f"⚠ Schema initialization warning: {e}")

# Load embedding model once at startup (not per-request)
print("Loading embedding model...")
embedding_model = SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')
print("✓ Embedding model loaded")

# Initialize weather client
weather_client = WeatherClient()

@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint."""
    return jsonify({"status": "healthy", "service": "weather-intelligence"}), 200

@app.route('/weather/sync', methods=['POST'])
def sync_weather():
    """Sync weather data from NWS API.
    
    POST /weather/sync
    Body: {"locations": ["Chicago, IL", "Austin, TX"], "limit": 50}
    """
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "Request body required"}), 400
        
        locations = data.get('locations', [])
        if not locations:
            return jsonify({"error": "'locations' field required (list of city/state or lat,lon)"}), 400
        
        limit = data.get('limit', 50)
        if not isinstance(limit, int) or limit < 1 or limit > 500:
            return jsonify({"error": "'limit' must be between 1 and 500"}), 400
        
        # Fetch weather documents from API
        print(f"Fetching weather data for {len(locations)} locations...")
        documents = weather_client.fetch_weather_documents(locations, limit)
        
        if not documents:
            return jsonify({
                "message": "No weather data found for the specified locations",
                "synced": 0
            }), 200
        
        # Insert/update into database
        with get_connection() as conn:
            with conn.cursor() as cur:
                for doc in documents:
                    # Convert datetime to string for JSON storage
                    payload_json = json.dumps(doc.get('payload', {}))
                    
                    cur.execute("""
                        INSERT INTO weather_documents 
                        (id, location, source_type, headline, event, narrative_text, 
                         issued_at, effective_at, payload, synced_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, NOW())
                        ON CONFLICT (id) DO UPDATE SET
                            location = EXCLUDED.location,
                            source_type = EXCLUDED.source_type,
                            headline = EXCLUDED.headline,
                            event = EXCLUDED.event,
                            narrative_text = EXCLUDED.narrative_text,
                            issued_at = EXCLUDED.issued_at,
                            effective_at = EXCLUDED.effective_at,
                            payload = EXCLUDED.payload,
                            synced_at = NOW()
                    """, (
                        doc['id'],
                        doc.get('location', 'Unknown'),
                        doc['source_type'],
                        doc.get('headline'),
                        doc.get('event'),
                        doc['narrative_text'],
                        doc.get('issued_at'),
                        doc.get('effective_at'),
                        payload_json
                    ))
                
                conn.commit()
        
        return jsonify({
            "message": f"Successfully synced {len(documents)} weather documents",
            "synced": len(documents),
            "locations": locations
        }), 200
    
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/weather/search', methods=['POST'])
def search_weather():
    """Semantic search over weather documents.
    
    POST /weather/search
    Body: {"query": "flash flood risk this weekend", "top_k": 5}
    """
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "Request body required"}), 400
        
        query = data.get('query', '').strip()
        if not query:
            return jsonify({"error": "'query' field required"}), 400
        
        top_k = data.get('top_k', 5)
        if not isinstance(top_k, int):
            top_k = 5
        top_k = max(1, min(top_k, 20))  # Clamp between 1-20
        
        # Check if we have any embeddings
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) as cnt FROM weather_embeddings")
                count = cur.fetchone()[0]
                if count == 0:
                    return jsonify({
                        "message": "No weather embeddings found. Please run /weather/sync first and then run the embedding ingestion script.",
                        "results": []
                    }), 200
        
        # Embed the query
        query_embedding = embedding_model.encode(query).tolist()
        embedding_str = '[' + ','.join(map(str, query_embedding)) + ']'
        
        # Perform vector similarity search
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("""
                    SELECT 
                        d.id,
                        d.location,
                        d.source_type,
                        d.headline,
                        d.event,
                        d.narrative_text,
                        d.issued_at,
                        e.chunk_text,
                        e.chunk_index,
                        1 - (e.embedding <=> %s::vector) AS similarity
                    FROM weather_embeddings e
                    JOIN weather_documents d ON d.id = e.document_id
                    ORDER BY e.embedding <=> %s::vector
                    LIMIT %s
                """, (embedding_str, embedding_str, top_k))
                
                results = cur.fetchall()
        
        # Format results
        formatted_results = []
        for row in results:
            formatted_results.append({
                'document_id': row['id'],
                'location': row['location'],
                'source_type': row['source_type'],
                'headline': row['headline'],
                'event': row['event'],
                'chunk_text': row['chunk_text'],
                'chunk_index': row['chunk_index'],
                'similarity': float(row['similarity']),
                'issued_at': row['issued_at'].isoformat() if row['issued_at'] else None
            })
        
        return jsonify({
            "query": query,
            "top_k": top_k,
            "results": formatted_results
        }), 200
    
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/stats', methods=['GET'])
def get_stats():
    """Get database statistics."""
    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("""
                    SELECT 
                        (SELECT COUNT(*) FROM weather_documents) as document_count,
                        (SELECT COUNT(DISTINCT source_type) FROM weather_documents) as source_types,
                        (SELECT COUNT(*) FROM weather_embeddings) as embedding_count,
                        (SELECT COUNT(DISTINCT document_id) FROM weather_embeddings) as documents_with_embeddings,
                        (SELECT MAX(synced_at) FROM weather_documents) as last_sync
                """)
                stats = dict(cur.fetchone())
                
                # Format last_sync as ISO string
                if stats['last_sync']:
                    stats['last_sync'] = stats['last_sync'].isoformat()
                
                return jsonify(stats), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8000))
    app.run(host='0.0.0.0', port=port, debug=False)