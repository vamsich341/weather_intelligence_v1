"""Quick test script to verify Weather Intelligence App setup."""
import sys

def test_imports():
    """Test that all required packages are installed."""
    print("Testing package imports...")
    try:
        import flask
        print("  ✓ Flask")
        import psycopg2
        print("  ✓ psycopg2")
        import requests
        print("  ✓ requests")
        import sentence_transformers
        print("  ✓ sentence-transformers")
        import torch
        print("  ✓ torch")
        return True
    except ImportError as e:
        print(f"  ✗ Import failed: {e}")
        return False

def test_database_connection():
    """Test database connection."""
    print("\nTesting database connection...")
    try:
        from lakebase import get_connection
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT version();")
                version = cur.fetchone()[0]
                print(f"  ✓ Connected to PostgreSQL: {version[:50]}...")
        return True
    except Exception as e:
        print(f"  ✗ Connection failed: {e}")
        return False

def test_schema():
    """Test that required tables exist."""
    print("\nTesting database schema...")
    try:
        from lakebase import get_connection
        with get_connection() as conn:
            with conn.cursor() as cur:
                # Check for weather_documents table
                cur.execute("""
                    SELECT EXISTS (
                        SELECT FROM information_schema.tables 
                        WHERE table_name = 'weather_documents'
                    )
                """)
                if cur.fetchone()[0]:
                    print("  ✓ weather_documents table exists")
                else:
                    print("  ✗ weather_documents table missing")
                    return False
                
                # Check for weather_embeddings table
                cur.execute("""
                    SELECT EXISTS (
                        SELECT FROM information_schema.tables 
                        WHERE table_name = 'weather_embeddings'
                    )
                """)
                if cur.fetchone()[0]:
                    print("  ✓ weather_embeddings table exists")
                else:
                    print("  ✗ weather_embeddings table missing")
                    return False
                
                # Check for pgvector extension
                cur.execute("""
                    SELECT EXISTS (
                        SELECT FROM pg_extension WHERE extname = 'vector'
                    )
                """)
                if cur.fetchone()[0]:
                    print("  ✓ pgvector extension enabled")
                else:
                    print("  ✗ pgvector extension missing")
                    return False
        
        return True
    except Exception as e:
        print(f"  ✗ Schema check failed: {e}")
        return False

def test_nws_api():
    """Test NWS API connection."""
    print("\nTesting NWS API connection...")
    try:
        import requests
        response = requests.get(
            'https://api.weather.gov/alerts/active?area=IL&limit=1',
            headers={'User-Agent': '(TestApp, test@example.com)'},
            timeout=10
        )
        if response.status_code == 200:
            print(f"  ✓ NWS API accessible (status {response.status_code})")
            return True
        else:
            print(f"  ✗ NWS API returned status {response.status_code}")
            return False
    except Exception as e:
        print(f"  ✗ NWS API test failed: {e}")
        return False

def test_embedding_model():
    """Test loading embedding model."""
    print("\nTesting embedding model...")
    try:
        from sentence_transformers import SentenceTransformer
        print("  Loading sentence-transformers/all-MiniLM-L6-v2...")
        model = SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')
        
        # Test encoding
        test_text = "This is a test sentence."
        embedding = model.encode(test_text)
        print(f"  ✓ Model loaded, embedding dimension: {len(embedding)}")
        
        if len(embedding) != 384:
            print(f"  ⚠ Warning: Expected 384 dimensions, got {len(embedding)}")
        
        return True
    except Exception as e:
        print(f"  ✗ Model loading failed: {e}")
        return False

def main():
    print("=" * 60)
    print("Weather Intelligence App - Setup Test")
    print("=" * 60)
    
    results = [
        test_imports(),
        test_database_connection(),
        test_schema(),
        test_nws_api(),
        test_embedding_model()
    ]
    
    print("\n" + "=" * 60)
    if all(results):
        print("✓ ALL TESTS PASSED - Setup is complete!")
        print("\nNext steps:")
        print("  1. python app.py              # Start Flask app")
        print("  2. POST /weather/sync         # Fetch weather data")
        print("  3. python ingest_weather_embeddings.py  # Generate embeddings")
        print("  4. POST /weather/search       # Semantic search")
    else:
        print("✗ SOME TESTS FAILED - Please fix issues above")
        print("\nTo initialize schema, run: python lakebase.py")
        sys.exit(1)
    print("=" * 60)

if __name__ == '__main__':
    main()