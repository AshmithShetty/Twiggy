"""Typed catalogue understanding shared by Genie and commerce search.

The model may help with conversation, but it is not the authority on which
catalogue rows satisfy a request. Unknown semantics fail closed.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any


VARIANT = re.compile(r"\s*\((?:regular|large|combo|special)\)$", re.IGNORECASE)
DESSERT = re.compile(r"\b(?:brownie|custard|gulab\s+jamun|rasmalai|chikki|ice\s+cream|kheer)\b", re.IGNORECASE)
FOOD_WORDS = {
    "aloo", "bhel", "bhature", "biryani", "bowl", "butter", "chaat", "chicken",
    "chilli", "chili", "chole", "crab", "curry", "dal", "dosa", "egg", "fish",
    "fried", "idli", "jamun", "khichdi", "mutton", "noodles", "paneer", "paratha",
    "pav", "prawn", "puri", "rice", "roll", "salad", "sambar", "tikka", "upma",
    "vada", "veg", "vegetable", "manchurian", "rasmalai", "brownie", "custard",
}
CUISINES = ("South Indian", "North Indian", "Street Food", "Chinese", "Biryani", "Healthy", "Seafood", "Desserts")
NEGATED_PROTEIN = re.compile(r"\b(?:no|without|avoid|free(?:\s+from)?)\s+(?:any\s+)?(?:egg|eggs|chicken|fish|prawn|mutton)\b|\b(?:egg|eggs)[ -]?free\b", re.IGNORECASE)


def base_name(name: str) -> str:
    return VARIANT.sub("", name).strip()


def category_for_name(name: str) -> str:
    base = base_name(name).casefold()
    if DESSERT.search(base):
        return "dessert"
    for token, category in (
        ("biryani", "biryani"), ("rice", "rice"), ("noodles", "noodles"),
        ("dosa", "dosa"), ("idli", "idli"), ("salad", "salad"),
        ("chaat", "chaat"), ("curry", "curry"), ("paratha", "bread"),
    ):
        if token in base:
            return category
    return "meal"


def tags_for_name(name: str) -> list[str]:
    base = base_name(name).casefold()
    tags = set(re.findall(r"[a-z]+", base))
    tags.add(category_for_name(name))
    if "chilli" in tags:
        tags.add("chili")
    if "biryani" in tags:
        tags.add("rice-based")
    return sorted(tags)


def detect_language(text: str) -> str:
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    if re.search(r"\b(?:mujhe|chahiye|kya|meetha|meethi|teekha|teekhi|jaldi)\b", text.casefold()):
        return "hinglish"
    return "en"


@dataclass(frozen=True)
class CatalogueRequest:
    action: str
    category: str | None
    required_words: tuple[str, ...]
    cuisine: str | None
    min_spice: int | None
    max_spice: int | None
    max_eta: int | None
    max_total: int | None
    quantity: int
    card_count: int
    sort_by: str
    restaurant_name: str | None
    language: str
    original: str

    @property
    def has_food_target(self) -> bool:
        return bool(self.category or self.required_words or self.cuisine or self.min_spice is not None or self.max_spice is not None)


def _money_limit(text: str) -> int | None:
    match = re.search(r"\b(?:under|below|less than|within|maximum|max|budget(?: of)?)\s*(?:₹|rs\.?\s*)?([0-9][0-9,]*)|(?:₹|rs\.?\s*)([0-9][0-9,]*)\s*(?:or less|max|maximum)", text, re.IGNORECASE)
    return int((match.group(1) or match.group(2)).replace(",", "")) if match else None


def understand(message: str, *, prior_cards: list[dict[str, Any]] | None = None, restaurant_names: list[str] | None = None) -> CatalogueRequest | None:
    lowered = message.casefold()
    restaurant_name = next((name for name in restaurant_names or [] if name.casefold() in lowered), None)
    semantic_text = lowered.replace(restaurant_name.casefold(), " ") if restaurant_name else lowered
    prior_cards = prior_cards or []
    language = detect_language(message)
    sweet = bool(re.search(r"\b(?:sweet|sweets|dessert|desserts|mithai|meetha|meethi)\b", semantic_text)) and not bool(re.search(r"\b(?:no|not|without)\s+(?:sweet|dessert)\b", semantic_text))
    meal = bool(re.search(r"\b(?:breakfast|lunch|dinner|meal|food)\b", lowered))
    category = "dessert" if sweet else None
    if category is None:
        for word, value in (("biryani", "biryani"), ("rice", "rice"), ("noodles", "noodles"), ("dosa", "dosa"), ("idli", "idli"), ("salad", "salad"), ("chaat", "chaat")):
            if re.search(rf"\b{word}s?\b", semantic_text):
                category = value
                break
    cuisine = next((item for item in CUISINES if re.search(rf"\b{re.escape(item.casefold())}\b", lowered)), None)
    if sweet and cuisine == "Desserts":
        cuisine = None
    clean = NEGATED_PROTEIN.sub(" ", semantic_text)
    words = set(re.findall(r"[a-z]+", clean)) & FOOD_WORDS
    words -= {"veg", "vegetable", "fried"}
    if category == "dessert":
        words -= {"sweet"}
    if "chili" in words:
        words.remove("chili")
        words.add("chilli")
    required_words = tuple(sorted(words))
    mild = bool(re.search(r"\b(?:mild|milder|least spicy|less spicy|not spicy)\b", lowered))
    spicy = bool(re.search(r"\b(?:spicy|teekha|teekhi)\b", lowered)) and not mild
    min_spice = 3 if spicy else None
    max_spice = 2 if mild and not prior_cards else None
    if mild and prior_cards:
        levels = [card.get("spice_level") for card in prior_cards if isinstance(card.get("spice_level"), int)]
        if levels:
            max_spice = max(0, min(levels) - 1)
    eta_match = re.search(r"\b(?:arriv\w*\s+in|within|under|in)\s+(\d{1,3})\s*(?:minutes?|mins?)\b", lowered)
    max_eta = int(eta_match.group(1)) if eta_match else None
    quantity_match = re.search(r"\b(?:order|get me|i want)\s+(\d{1,2})\b|\bfor\s+(two|three|four|\d{1,2})\b", lowered)
    quantity_text = (quantity_match.group(1) or quantity_match.group(2)) if quantity_match else "1"
    quantity = {"two": 2, "three": 3, "four": 4}.get(quantity_text, int(quantity_text) if quantity_text.isdigit() else 1)
    count_match = re.search(r"\b(?:find|show|suggest|recommend)\s+(?:me\s+)?(two|three|2|3)\b", lowered)
    count_text = count_match.group(1) if count_match else "3"
    card_count = {"two": 2, "three": 3}.get(count_text, int(count_text) if count_text.isdigit() else 3)
    if restaurant_name is None and prior_cards and re.search(r"\b(?:that|same) restaurant\b|\bfrom there\b", lowered):
        restaurant_name = prior_cards[0].get("restaurant_name")
    compare = bool(re.search(r"\b(?:which of those|which one|fastest|cheapest|closest|nearest|fewest allergens|least spicy)\b", lowered)) and bool(prior_cards) and not bool(re.search(r"\b(?:show|find|suggest|recommend|order|add)\b", lowered))
    browse = bool(re.search(r"\b(?:find|show|suggest|recommend|what|which|any|do you have|is there|are there|available|options|compare)\b", lowered)) or lowered.rstrip().endswith("?") or lowered.strip() in {item.casefold() for item in CUISINES}
    explicit_order = bool(re.search(r"\b(?:order|get me|i want|add|put)\b", lowered)) and not bool(re.search(r"\bi want to (?:know|see)\b", lowered))
    if compare:
        action = "compare"
    elif browse and not explicit_order:
        action = "browse"
    elif explicit_order or category or cuisine or required_words or spicy or mild or meal:
        action = "order"
    else:
        return None
    if action in {"order", "browse"} and not (category or cuisine or required_words or spicy or mild or meal or restaurant_name):
        return None
    sort_by = "distance" if re.search(r"\b(?:near|nearby|nearest|closest|closer)\b", lowered) else "eta" if re.search(r"\b(?:fast|fastest|quick|soon)\b", lowered) else "price" if re.search(r"\b(?:cheap|cheapest|lowest price)\b", lowered) else "spice" if "least spicy" in lowered else "rating"
    return CatalogueRequest(action, category, required_words, cuisine, min_spice, max_spice, max_eta, _money_limit(message), quantity, card_count, sort_by, restaurant_name, language, message)


def matches_dish(dish: dict[str, Any], request: CatalogueRequest, *, max_price: int | None = None) -> bool:
    name = str(dish.get("name", ""))
    tags = set(tags_for_name(name))
    if request.category and category_for_name(name) != request.category:
        return False
    if re.search(r"\b(?:lunch|dinner|food|meal)\b", request.original.casefold()) and category_for_name(name) == "dessert" and request.category != "dessert":
        return False
    if request.required_words and any(word not in tags for word in request.required_words):
        return False
    if re.search(r"\b(?:egg[ -]?free|no\s+egg|without\s+egg)\b", request.original.casefold()):
        if dish.get("veg_type") == "egg" or "egg" in dish.get("allergens", []):
            return False
    if request.restaurant_name and dish.get("restaurant_name") != request.restaurant_name:
        return False
    if request.min_spice is not None and dish.get("spice_level", 0) < request.min_spice:
        return False
    if request.max_spice is not None and dish.get("spice_level", 5) > request.max_spice:
        return False
    if request.max_eta is not None and dish.get("eta_minutes", 999) > request.max_eta:
        return False
    if max_price is not None and dish.get("price", 10**9) * request.quantity > max_price:
        return False
    return bool(dish.get("restaurant_is_open", True))


def rank_dishes(dishes: list[dict[str, Any]], request: CatalogueRequest) -> list[dict[str, Any]]:
    def key(dish: dict[str, Any]) -> tuple:
        if request.sort_by == "distance":
            return (dish.get("distance_km", 10**6), dish.get("eta_minutes", 10**6), -dish.get("rating", 0))
        if request.sort_by == "eta":
            return (dish.get("eta_minutes", 10**6), dish.get("distance_km", 10**6), -dish.get("rating", 0))
        if request.sort_by == "price":
            return (dish.get("price", 10**9), -dish.get("rating", 0), dish.get("eta_minutes", 10**6))
        if request.sort_by == "spice":
            return (dish.get("spice_level", 5), -dish.get("rating", 0), dish.get("price", 10**9))
        return (-dish.get("rating", 0), dish.get("price", 10**9), dish.get("eta_minutes", 10**6))

    return sorted(dishes, key=key)


def diverse_cards(dishes: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for dish in dishes:
        name = base_name(dish["name"]).casefold()
        if name not in seen:
            selected.append(dish)
            seen.add(name)
        if len(selected) == count:
            return selected
    for dish in dishes:
        if dish["id"] not in {item["id"] for item in selected}:
            selected.append(dish)
        if len(selected) == count:
            break
    return selected
