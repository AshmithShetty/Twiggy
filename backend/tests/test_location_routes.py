from fastapi import HTTPException
import httpx
import pytest

from app import location_routes
from app.config import settings
from app.main import _validate_delivery_point
from app.models import Restaurant, User
from app.rules import estimated_distance_km, estimated_eta


def test_route_matrix_supplies_road_distance_and_eta(db, monkeypatch):
    user = db.get(User, "user-1")
    restaurant = db.get(Restaurant, "R001")
    user.latitude = 12.98
    user.longitude = 77.60
    monkeypatch.setattr(settings, "aws_location_routes_api_key", "test-route-key")
    location_routes._cache.clear()
    monkeypatch.setattr(location_routes, "_retry_after", None)
    requests = []

    class FakeClient:
        def __init__(self, timeout):
            assert timeout <= 4

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def post(self, url, *, params, json):
            requests.append((url, params, json))
            return httpx.Response(200, request=httpx.Request("POST", url), json={"RouteMatrix": [[{"Distance": 2400, "Duration": 480}]]})

    monkeypatch.setattr(location_routes.httpx, "Client", FakeClient)
    assert estimated_eta(user, restaurant, 10) == 18
    assert estimated_distance_km(user, restaurant) == 2.4
    assert estimated_eta(user, restaurant, 15) == 23
    assert len(requests) == 1
    assert requests[0][2]["Origins"][0]["Position"] == [restaurant.longitude, restaurant.latitude]
    assert requests[0][2]["Destinations"][0]["Position"] == [user.longitude, user.latitude]
    location_routes._cache.clear()


def test_route_matrix_batches_at_aws_unbounded_limit(db, monkeypatch):
    user = db.get(User, "user-1")
    user.latitude = 12.98
    user.longitude = 77.60
    restaurants = [db.get(Restaurant, "R001")]
    restaurants.extend(Restaurant(
        id=f"B{index:03d}", name=f"Kitchen {index}", city="Bengaluru",
        cuisine="South Indian", description="", latitude=12.97, longitude=77.59,
        rating=4.0, open_hours="10:00-23:00", is_open=True, price_band=2,
    ) for index in range(16))
    db.add_all(restaurants[1:])
    db.commit()
    monkeypatch.setattr(settings, "aws_location_routes_api_key", "test-route-key")
    monkeypatch.setattr(location_routes, "_retry_after", None)
    location_routes._cache.clear()
    batch_sizes: list[int] = []

    class FakeClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def post(self, url, *, params, json):
            size = len(json["Origins"])
            batch_sizes.append(size)
            rows = [[{"Distance": 2400, "Duration": 480}] for _ in range(size)]
            return httpx.Response(200, request=httpx.Request("POST", url), json={"RouteMatrix": rows})

    monkeypatch.setattr(location_routes.httpx, "Client", FakeClient)
    location_routes.prime_road_metrics(user, restaurants)
    assert batch_sizes == [15, 2]
    assert len(location_routes._cache) == 17
    location_routes._cache.clear()


def test_route_fallback_when_key_is_missing(db, monkeypatch):
    monkeypatch.setattr(settings, "aws_location_routes_api_key", "")
    user = db.get(User, "user-1")
    restaurant = db.get(Restaurant, "R001")
    user.latitude = 12.98
    user.longitude = 77.60
    assert estimated_eta(user, restaurant, 10) >= 15
    assert estimated_distance_km(user, restaurant) > 0


def test_route_failure_uses_fallback_without_retrying_every_dish(db, monkeypatch):
    user = db.get(User, "user-1")
    restaurant = db.get(Restaurant, "R001")
    user.latitude = 12.98
    user.longitude = 77.60
    monkeypatch.setattr(settings, "aws_location_routes_api_key", "test-route-key")
    monkeypatch.setattr(location_routes, "_retry_after", None)
    location_routes._cache.clear()
    attempts = []

    class FailingClient:
        def __init__(self, timeout):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def post(self, url, *, params, json):
            attempts.append(url)
            return httpx.Response(403, request=httpx.Request("POST", url))

    monkeypatch.setattr(location_routes.httpx, "Client", FailingClient)
    assert estimated_eta(user, restaurant, 10) >= 15
    assert estimated_eta(user, restaurant, 15) >= 20
    assert len(attempts) == 1


def test_delivery_pin_must_match_selected_city():
    _validate_delivery_point("Bengaluru", 12.9716, 77.5946)
    with pytest.raises(HTTPException, match="outside the Bengaluru delivery area"):
        _validate_delivery_point("Bengaluru", 19.076, 72.8777)
