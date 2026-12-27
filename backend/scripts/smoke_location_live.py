"""Small opt-in check of the configured Amazon Location keys."""

from __future__ import annotations

import httpx
from math import asinh, pi, radians, tan

from app.config import settings


def check(response: httpx.Response, name: str) -> dict:
    print(f"{name}: HTTP {response.status_code}")
    response.raise_for_status()
    return response.json()


def main() -> None:
    if not settings.aws_location_web_api_key or not settings.aws_location_routes_api_key:
        raise RuntimeError("Set both AWS_LOCATION keys before running this check.")
    region = settings.aws_region
    web_key = settings.aws_location_web_api_key
    routes_key = settings.aws_location_routes_api_key
    places = f"https://places.geo.{region}.amazonaws.com/v2"
    maps = f"https://maps.geo.{region}.amazonaws.com/v2"
    routes = f"https://routes.geo.{region}.amazonaws.com/v2"
    headers = {"Referer": "https://twiggy-beta-gules.vercel.app/"}

    with httpx.Client(timeout=12) as client:
        check(client.get(f"{maps}/styles/Standard/descriptor", params={"key": web_key}, headers=headers), "Maps style")
        zoom = 11
        tile_x = int((77.5946 + 180) / 360 * 2**zoom)
        tile_y = int((1 - asinh(tan(radians(12.9716))) / pi) / 2 * 2**zoom)
        tile = client.get(f"{maps}/tiles/vector.basemap/{zoom}/{tile_x}/{tile_y}", params={"key": web_key}, headers=headers)
        print(f"Maps tile: HTTP {tile.status_code}; bytes: {len(tile.content)}")
        tile.raise_for_status()
        results = check(client.post(
            f"{places}/autocomplete", params={"key": web_key}, headers=headers,
            json={"QueryText": "MG Road Bengaluru", "BiasPosition": [77.5946, 12.9716], "Filter": {"IncludeCountries": ["IND"]}},
        ), "Places autocomplete")
        items = results.get("ResultItems", [])
        print(f"Autocomplete results: {len(items)}")
        if items and items[0].get("PlaceId"):
            place_id = items[0]["PlaceId"]
            place = check(client.get(f"{places}/place/{place_id}", params={"key": web_key}, headers=headers), "Places get-place")
            print(f"Get-place coordinates present: {bool(place.get('Position'))}")
        reverse = check(client.post(
            f"{places}/reverse-geocode", params={"key": web_key}, headers=headers,
            json={"QueryPosition": [77.5946, 12.9716], "MaxResults": 1},
        ), "Places reverse-geocode")
        print(f"Reverse-geocode results: {len(reverse.get('ResultItems', []))}")
        search = check(client.post(
            f"{places}/search-text", params={"key": web_key}, headers=headers,
            json={"QueryText": "MG Road Bengaluru", "BiasPosition": [77.5946, 12.9716], "Filter": {"IncludeCountries": ["IND"]}, "MaxResults": 5},
        ), "Places search-text")
        print(f"Search-text results: {len(search.get('ResultItems', []))}")
        matrix = check(client.post(
            f"{routes}/route-matrix", params={"key": routes_key},
            json={
                "Origins": [{"Position": [77.60, 12.97]}],
                "Destinations": [{"Position": [77.61, 12.98]}],
                "TravelMode": "Car",
                "RoutingBoundary": {"Unbounded": True},
            },
        ), "Routes matrix")
        entry = matrix.get("RouteMatrix", [[{}]])[0][0]
        print(f"Route distance metres: {entry.get('Distance')}; duration seconds: {entry.get('Duration')}")


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPStatusError as exc:
        print(f"Amazon Location check stopped at HTTP {exc.response.status_code}.")
        raise SystemExit(1) from None
    except httpx.RequestError as exc:
        print(f"Amazon Location check stopped: {type(exc).__name__}.")
        raise SystemExit(1) from None
