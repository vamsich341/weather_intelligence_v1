"""Weather data client for National Weather Service API."""
import requests
import hashlib
import json
from datetime import datetime
from typing import List, Dict, Optional
import time

class WeatherClient:
    """Client for fetching weather data from NWS API."""
    
    BASE_URL = "https://api.weather.gov"
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': '(WeatherIntelligenceApp, contact@example.com)',
            'Accept': 'application/geo+json'
        })
    
    def _make_request(self, url: str, retries: int = 3) -> Optional[Dict]:
        """Make API request with retry logic."""
        for attempt in range(retries):
            try:
                response = self.session.get(url, timeout=10)
                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 429:  # Rate limit
                    wait_time = 2 ** attempt
                    print(f"Rate limited, waiting {wait_time}s...")
                    time.sleep(wait_time)
                else:
                    print(f"API error {response.status_code}: {url}")
                    return None
            except Exception as e:
                print(f"Request error (attempt {attempt + 1}/{retries}): {e}")
                if attempt < retries - 1:
                    time.sleep(1)
        return None
    
    def get_grid_point(self, lat: float, lon: float) -> Optional[Dict]:
        """Resolve lat/lon to NWS grid point."""
        url = f"{self.BASE_URL}/points/{lat},{lon}"
        data = self._make_request(url)
        if data and 'properties' in data:
            return data['properties']
        return None
    
    def get_forecast(self, grid_point: Dict) -> List[Dict]:
        """Get forecast for a grid point."""
        forecast_url = grid_point.get('forecast')
        if not forecast_url:
            return []
        
        data = self._make_request(forecast_url)
        if not data or 'properties' not in data:
            return []
        
        periods = data['properties'].get('periods', [])
        documents = []
        
        for period in periods:
            doc_id = hashlib.md5(
                f"{forecast_url}_{period.get('number')}_{period.get('startTime')}".encode()
            ).hexdigest()
            
            narrative = period.get('detailedForecast', '')
            if not narrative:
                continue
            
            documents.append({
                'id': doc_id,
                'source_type': 'forecast',
                'headline': period.get('name', 'Forecast'),
                'event': 'forecast',
                'narrative_text': narrative,
                'issued_at': datetime.fromisoformat(period['startTime'].replace('Z', '+00:00')),
                'effective_at': datetime.fromisoformat(period['startTime'].replace('Z', '+00:00')),
                'payload': period
            })
        
        return documents
    
    def get_alerts(self, state: str) -> List[Dict]:
        """Get active weather alerts for a state."""
        url = f"{self.BASE_URL}/alerts/active?area={state}"
        data = self._make_request(url)
        
        if not data or 'features' not in data:
            return []
        
        documents = []
        for feature in data['features']:
            props = feature.get('properties', {})
            alert_id = props.get('id')
            if not alert_id:
                continue
            
            # Combine description and instruction for full narrative
            description = props.get('description', '')
            instruction = props.get('instruction', '')
            narrative = f"{description}\n\n{instruction}" if instruction else description
            
            if not narrative.strip():
                continue
            
            # Extract location from areaDesc
            location = props.get('areaDesc', state)
            
            issued_str = props.get('sent') or props.get('effective')
            issued_at = None
            if issued_str:
                try:
                    issued_at = datetime.fromisoformat(issued_str.replace('Z', '+00:00'))
                except:
                    pass
            
            documents.append({
                'id': alert_id,
                'source_type': 'alert',
                'headline': props.get('headline', 'Weather Alert'),
                'event': props.get('event', 'Unknown'),
                'narrative_text': narrative,
                'issued_at': issued_at,
                'effective_at': issued_at,
                'payload': props
            })
        
        return documents
    
    def fetch_weather_documents(self, locations: List[str], limit: int = 50) -> List[Dict]:
        """Fetch weather documents for given locations.
        
        Args:
            locations: List of "City, State" or "lat,lon" strings
            limit: Maximum documents to return
        
        Returns:
            List of normalized weather documents
        """
        all_documents = []
        
        # Common US city coordinates (extend as needed)
        city_coords = {
            'chicago, il': (41.8781, -87.6298),
            'austin, tx': (30.2672, -97.7431),
            'new york, ny': (40.7128, -74.0060),
            'los angeles, ca': (34.0522, -118.2437),
            'seattle, wa': (47.6062, -122.3321),
            'miami, fl': (25.7617, -80.1918),
            'denver, co': (39.7392, -104.9903),
            'boston, ma': (42.3601, -71.0589),
        }
        
        for location_str in locations:
            location_str = location_str.strip().lower()
            
            # Try to parse as lat,lon
            try:
                if ',' in location_str and len(location_str.split(',')) == 2:
                    parts = location_str.split(',')
                    lat, lon = float(parts[0].strip()), float(parts[1].strip())
                    if -90 <= lat <= 90 and -180 <= lon <= 180:
                        # Valid coordinates
                        grid_point = self.get_grid_point(lat, lon)
                        if grid_point:
                            forecast_docs = self.get_forecast(grid_point)
                            for doc in forecast_docs:
                                doc['location'] = f"{lat},{lon}"
                            all_documents.extend(forecast_docs)
            except:
                pass
            
            # Try city lookup
            if location_str in city_coords:
                lat, lon = city_coords[location_str]
                
                # Get forecast
                grid_point = self.get_grid_point(lat, lon)
                if grid_point:
                    forecast_docs = self.get_forecast(grid_point)
                    for doc in forecast_docs:
                        doc['location'] = location_str.title()
                    all_documents.extend(forecast_docs)
                
                # Get alerts for the state
                state_abbr = location_str.split(',')[-1].strip().upper()
                alert_docs = self.get_alerts(state_abbr)
                for doc in alert_docs:
                    if 'location' not in doc or not doc['location']:
                        doc['location'] = location_str.title()
                all_documents.extend(alert_docs)
                
                time.sleep(0.5)  # Rate limit courtesy
            
            if len(all_documents) >= limit:
                break
        
        return all_documents[:limit]