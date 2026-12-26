from math import asin, ceil, cos, radians, sin, sqrt
import re
from typing import Any

from app.models import Dish, User


CITY_CENTERS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

ALLERGEN_PATTERNS: dict[str, tuple[str, ...]] = {
    "egg": ("egg", "omelette"),
    "shellfish": ("prawn", "shrimp", "crab", "lobster", "shellfish"),
    "peanut": ("peanut", "groundnut"),
    "tree_nut": ("almond", "cashew", "pistachio", "walnut", "hazelnut", "tree nut"),
    "dairy": ("milk", "butter", "paneer", "cheese", "cream", "curd", "yogurt", "ghee"),
    "soy": ("soy", "soya", "tofu"),
    "gluten": ("wheat", "flour", "bread", "roti", "naan", "paratha", "gluten"),
}


def normalized_allergen(value: str) -> str:
    value = re.sub(r"[\s-]+", "_", value.strip().casefold())
    aliases = {
        "tree_nuts": "tree_nut",
        "nuts": "tree_nut",
        "groundnuts": "peanut",
        "soya": "soy",
        "milk": "dairy",
    }
    return aliases.get(value, value)


def effective_allergens(dish: Dish) -> set[str]:
    allergens = {normalized_allergen(value) for value in (dish.allergens or [])}
    name = dish.name.casefold()
    if dish.veg_type == "egg":
        allergens.add("egg")
    for allergen, patterns in ALLERGEN_PATTERNS.items():
        if any(pattern in name for pattern in patterns):
            allergens.add(allergen)
    return allergens


def dish_eligibility(dish: Dish, user: User) -> tuple[bool, str | None]:
    diet = user.diet.casefold()
    if diet == "veg" and dish.veg_type != "veg":
        return False, "This dish does not match the vegetarian profile."
    if diet == "jain" and (dish.veg_type != "veg" or not dish.jain_friendly):
        return False, "This dish is not marked Jain-friendly."
    if diet == "eggetarian" and dish.veg_type == "nonveg":
        return False, "This dish does not match the eggetarian profile."
    restricted = {normalized_allergen(item) for item in (user.allergens or [])}
    conflict = restricted.intersection(effective_allergens(dish))
    if conflict:
        return False, f"This dish contains or may contain a restricted allergen: {', '.join(sorted(conflict))}."
    return True, None


def distance_km(origin: tuple[float, float], destination: tuple[float, float]) -> float:
    lat1, lon1 = origin
    lat2, lon2 = destination
    earth_radius_km = 6371.0
    delta_lat = radians(lat2 - lat1)
    delta_lon = radians(lon2 - lon1)
    haversine = sin(delta_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(delta_lon / 2) ** 2
    return 2 * earth_radius_km * asin(sqrt(haversine))


def user_coordinates(user: User) -> tuple[float, float]:
    if user.latitude is not None and user.longitude is not None:
        return user.latitude, user.longitude
    return CITY_CENTERS.get(user.city, CITY_CENTERS["Bengaluru"])


def estimated_eta(user: User, restaurant: Any, prep_minutes: int = 0) -> int:
    origin = user_coordinates(user)
    road_distance = distance_km(origin, (restaurant.latitude, restaurant.longitude)) * 1.35
    travel_minutes = max(5, ceil(road_distance / 25 * 60))
    return prep_minutes + travel_minutes


def is_explicit_affirmative(message: str) -> bool:
    normalized = re.sub(r"[^a-z0-9 ]", "", message.casefold()).strip()
    return normalized in {
        "yes",
        "yes please",
        "y",
        "yeah",
        "yep",
        "confirm",
        "confirm order",
        "place order",
        "go ahead",
        "do it",
    }


def is_explicit_negative(message: str) -> bool:
    normalized = re.sub(r"[^a-z0-9 ]", "", message.casefold()).strip()
    return normalized in {"no", "no thanks", "cancel", "dont", "do not", "stop"}

