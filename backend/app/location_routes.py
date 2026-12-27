"""Road travel estimates from Amazon Location, with a bounded local fallback."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from math import ceil
from threading import Lock
from typing import Iterable

import httpx

from app.config import settings
from app.models import Restaurant, User


_CACHE_TTL = timedelta(minutes=10)
_MAX_UNBOUNDED_ORIGINS = 15
_cache: dict[tuple[float, float, str], tuple[datetime, float, int]] = {}
_cache_lock = Lock()
_retry_after: datetime | None = None
logger = logging.getLogger(__name__)
# httpx otherwise logs the full route URL, including its API key query parameter.
logging.getLogger("httpx").setLevel(logging.WARNING)


def _cache_key(user: User, restaurant: Restaurant) -> tuple[float, float, str]:
    return (round(float(user.latitude), 4), round(float(user.longitude), 4), restaurant.id)


def road_metrics(user: User, restaurant: Restaurant) -> tuple[float, int] | None:
    """Return road distance in kilometres and travel minutes when available."""
    if user.latitude is None or user.longitude is None or not settings.aws_location_routes_api_key:
        return None
    key = _cache_key(user, restaurant)
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > datetime.now(timezone.utc):
            return cached[1], cached[2]
    prime_road_metrics(user, [restaurant])
    with _cache_lock:
        cached = _cache.get(key)
        return (cached[1], cached[2]) if cached and cached[0] > datetime.now(timezone.utc) else None


def prime_road_metrics(user: User, restaurants: Iterable[Restaurant]) -> None:
    """Resolve missing restaurant-to-user routes in one matrix request."""
    global _retry_after
    key = settings.aws_location_routes_api_key
    if not key or user.latitude is None or user.longitude is None:
        return
    now = datetime.now(timezone.utc)
    restaurants = list(restaurants)
    with _cache_lock:
        if _retry_after is not None and _retry_after > now:
            return
        missing = [restaurant for restaurant in restaurants if not (
            (cached := _cache.get(_cache_key(user, restaurant))) and cached[0] > now
        )]
    if not missing:
        return
    url = f"https://routes.geo.{settings.aws_region}.amazonaws.com/v2/route-matrix"
    try:
        with httpx.Client(timeout=4.0) as client:
            for offset in range(0, len(missing), _MAX_UNBOUNDED_ORIGINS):
                batch = missing[offset:offset + _MAX_UNBOUNDED_ORIGINS]
                payload = {
                    "Origins": [{"Position": [restaurant.longitude, restaurant.latitude]} for restaurant in batch],
                    "Destinations": [{"Position": [user.longitude, user.latitude]}],
                    "TravelMode": "Car",
                    "RoutingBoundary": {"Unbounded": True},
                }
                response = client.post(url, params={"key": key}, json=payload)
                response.raise_for_status()
                rows = response.json()["RouteMatrix"]
                expiry = datetime.now(timezone.utc) + _CACHE_TTL
                with _cache_lock:
                    for restaurant, row in zip(batch, rows):
                        entry = row[0] if row else {}
                        if isinstance(entry, dict) and isinstance(entry.get("Distance"), (float, int)) and isinstance(entry.get("Duration"), (float, int)):
                            distance = max(0.0, float(entry["Distance"]) / 1000)
                            minutes = max(5, ceil(float(entry["Duration"]) / 60))
                            _cache[_cache_key(user, restaurant)] = (expiry, distance, minutes)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as exc:
        # Catalog search and checkout remain usable if Location is unavailable.
        with _cache_lock:
            _retry_after = datetime.now(timezone.utc) + timedelta(minutes=1)
        logger.warning("Amazon Location route matrix unavailable (%s).", type(exc).__name__)
        return
