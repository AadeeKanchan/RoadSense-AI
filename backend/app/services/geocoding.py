"""Reverse geocoding service using OpenStreetMap Nominatim.

Complies with Nominatim Usage Policy:
- Descriptive User-Agent header (never sent from browser)
- Minimum 1.1s interval between outbound Nominatim API requests
- In-memory TTL cache keyed by rounded coordinates (~1.1 m precision)
- Never fabricates missing address components
"""

import os
import threading
import time
import requests

NOMINATIM_URL = os.getenv(
    "NOMINATIM_REVERSE_URL", "https://nominatim.openstreetmap.org/reverse"
)
NOMINATIM_SEARCH_URL = os.getenv(
    "NOMINATIM_SEARCH_URL", "https://nominatim.openstreetmap.org/search"
)
NOMINATIM_USER_AGENT = os.getenv(
    "NOMINATIM_USER_AGENT",
    "RoadSenseAI/1.0 (BTech Road Infrastructure Monitoring Project)",
)
CACHE_TTL_SECONDS = 24 * 60 * 60
MAX_CACHE_ENTRIES = 512
MIN_REQUEST_INTERVAL_SECONDS = 1.1

_cache: dict[tuple[float, float], tuple[float, dict]] = {}
_search_cache: dict[str, tuple[float, list[dict]]] = {}
_lock = threading.Lock()
_last_request_ts = 0.0


class GeocodingError(RuntimeError):
    pass


def clear_geocoding_cache() -> None:
    with _lock:
        _cache.clear()
        _search_cache.clear()


def extract_nominatim_address(payload: dict) -> dict:
    addr = payload.get("address") or {}
    if not isinstance(addr, dict):
        addr = {}

    house_number = addr.get("house_number") or None
    road = (
        addr.get("road")
        or addr.get("pedestrian")
        or addr.get("footway")
        or addr.get("path")
        or addr.get("cycleway")
        or addr.get("residential")
        or None
    )
    neighbourhood = (
        addr.get("neighbourhood")
        or addr.get("quarter")
        or addr.get("hamlet")
        or None
    )
    suburb = (
        addr.get("suburb")
        or addr.get("city_district")
        or addr.get("borough")
        or None
    )
    city = (
        addr.get("city")
        or addr.get("town")
        or addr.get("village")
        or addr.get("municipality")
        or None
    )
    district = addr.get("state_district") or addr.get("county") or None
    state = addr.get("state") or None
    postcode = addr.get("postcode") or None
    country = addr.get("country") or None

    missing = []
    if not road:
        missing.append("road")
    if not postcode:
        missing.append("postcode")

    return {
        "house_number": house_number,
        "road": road,
        "neighbourhood": neighbourhood,
        "suburb": suburb,
        "city": city,
        "district": district,
        "state": state,
        "postcode": postcode,
        "country": country,
        "display_name": payload.get("display_name") or None,
        "missing_fields": missing,
        "provider": "OpenStreetMap Nominatim",
        "attribution": "Address data © OpenStreetMap contributors",
    }


def reverse_geocode(latitude: float, longitude: float) -> dict:
    global _last_request_ts
    cache_key = (round(float(latitude), 5), round(float(longitude), 5))
    now = time.time()

    with _lock:
        cached = _cache.get(cache_key)
        if cached and (now - cached[0]) < CACHE_TTL_SECONDS:
            return {**cached[1], "cached": True}

        # Enforce Nominatim 1 request/sec policy across concurrent requests
        elapsed = now - _last_request_ts
        if elapsed < MIN_REQUEST_INTERVAL_SECONDS:
            time.sleep(MIN_REQUEST_INTERVAL_SECONDS - elapsed)

        try:
            resp = requests.get(
                NOMINATIM_URL,
                params={
                    "format": "jsonv2",
                    "lat": f"{latitude:.6f}",
                    "lon": f"{longitude:.6f}",
                    "addressdetails": 1,
                    "zoom": 18,
                },
                headers={
                    "User-Agent": NOMINATIM_USER_AGENT,
                    "Accept": "application/json",
                    "Accept-Language": "en",
                },
                timeout=8,
            )
            _last_request_ts = time.time()
        except requests.RequestException as exc:
            raise GeocodingError(
                "Reverse geocoding service is unreachable. Enter address manually."
            ) from exc

        if resp.status_code == 429:
            raise GeocodingError(
                "Reverse geocoding rate limit reached. Please wait a moment or enter address manually."
            )
        if not resp.ok:
            raise GeocodingError(
                f"Reverse geocoding provider returned HTTP {resp.status_code}."
            )

        try:
            payload = resp.json()
        except ValueError as exc:
            raise GeocodingError("Invalid response from geocoding provider.") from exc

        if isinstance(payload, dict) and payload.get("error"):
            raise GeocodingError(
                f"No address found for these coordinates ({payload.get('error')})."
            )

        parsed = extract_nominatim_address(payload if isinstance(payload, dict) else {})
        if len(_cache) >= MAX_CACHE_ENTRIES:
            # Evict oldest cached entry
            oldest_key = min(_cache.items(), key=lambda item: item[1][0])[0]
            _cache.pop(oldest_key, None)
        _cache[cache_key] = (time.time(), parsed)
        return {**parsed, "cached": False}


def search_addresses(query: str, limit: int = 5) -> list[dict]:
    """Forward-search OpenStreetMap Nominatim addresses with rate limiting & cache."""
    global _last_request_ts
    cleaned = (query or "").strip()
    if len(cleaned) < 2:
        return []

    norm_key = cleaned.lower()
    now = time.time()
    with _lock:
        cached = _search_cache.get(norm_key)
        if cached and (now - cached[0]) < CACHE_TTL_SECONDS:
            return cached[1][:limit]

        elapsed = now - _last_request_ts
        if elapsed < MIN_REQUEST_INTERVAL_SECONDS:
            time.sleep(MIN_REQUEST_INTERVAL_SECONDS - elapsed)

        try:
            resp = requests.get(
                NOMINATIM_SEARCH_URL,
                params={
                    "format": "jsonv2",
                    "q": cleaned,
                    "addressdetails": 1,
                    "limit": min(max(int(limit), 1), 8),
                },
                headers={
                    "User-Agent": NOMINATIM_USER_AGENT,
                    "Accept": "application/json",
                    "Accept-Language": "en",
                },
                timeout=8,
            )
            _last_request_ts = time.time()
        except requests.RequestException as exc:
            raise GeocodingError(
                "Address search service is unreachable right now. Enter coordinates or road name manually."
            ) from exc

        if resp.status_code == 429:
            raise GeocodingError(
                "Address search rate limit reached. Wait a moment or enter details manually."
            )
        if not resp.ok:
            raise GeocodingError(f"Address search returned HTTP {resp.status_code}.")

        try:
            payload = resp.json()
        except ValueError as exc:
            raise GeocodingError("Invalid response from address search provider.") from exc

        results: list[dict] = []
        if isinstance(payload, list):
            for item in payload:
                try:
                    lat = float(item["lat"])
                    lon = float(item["lon"])
                except (KeyError, TypeError, ValueError):
                    continue
                parsed = extract_nominatim_address(item)
                results.append(
                    {
                        "latitude": round(lat, 6),
                        "longitude": round(lon, 6),
                        "display_name": parsed.get("display_name") or item.get("display_name"),
                        "address": parsed,
                    }
                )

        if len(_search_cache) >= MAX_CACHE_ENTRIES:
            oldest_key = min(_search_cache.items(), key=lambda item: item[1][0])[0]
            _search_cache.pop(oldest_key, None)
        _search_cache[norm_key] = (time.time(), results)
        return results[:limit]
