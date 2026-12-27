"""Conservative constraints explicitly stated in a Genie chat request."""

import re
from types import SimpleNamespace
from typing import Any

from app.models import User


ALLERGEN_WORDS: dict[str, str] = {
    "peanut": "peanut", "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "dairy": "dairy", "milk": "dairy", "cheese": "dairy", "paneer": "dairy",
    "egg": "egg", "eggs": "egg",
    "soy": "soy", "soya": "soy", "tofu": "soy",
    "gluten": "gluten", "wheat": "gluten",
    "shellfish": "shellfish", "prawn": "shellfish", "prawns": "shellfish",
    "shrimp": "shellfish", "shrimps": "shellfish", "crab": "shellfish",
    "tree nut": "tree_nut", "tree nuts": "tree_nut", "cashew": "tree_nut",
    "cashews": "tree_nut", "almond": "tree_nut", "almonds": "tree_nut",
    "walnut": "tree_nut", "walnuts": "tree_nut", "pistachio": "tree_nut",
    "pistachios": "tree_nut",
}

DIET_RANK = {"nonveg": 0, "eggetarian": 1, "veg": 2, "jain": 3}


def constraints_from_message(message: str) -> tuple[set[str], str | None]:
    text = message.casefold()
    allergens: set[str] = set()
    restricted_phrases = re.findall(
        r"\b(?:no|without|avoid|allergic to|allergy to|free from|free of)\s+([^.,;!?]+)", text
    )
    restricted_phrases.extend(
        match.group(1) for match in re.finditer(
            r"\b([a-z]+(?:\s+[a-z]+)?)\s*[- ]free\b", text
        )
    )
    for phrase in restricted_phrases:
        for word, canonical in ALLERGEN_WORDS.items():
            if re.search(rf"\b{re.escape(word)}\b", phrase):
                allergens.add(canonical)
        if re.search(r"\bnuts?\b", phrase):
            allergens.update({"peanut", "tree_nut"})

    diet: str | None = None
    if re.search(r"\bjain\b", text):
        diet = "jain"
    elif re.search(r"\b(?:vegetarian|veg)\b", re.sub(r"\bnon[ -]?veg(?:etarian)?\b", "", text)):
        diet = "veg"
    elif re.search(r"\beggetarian\b", text):
        diet = "eggetarian"
    return allergens, diet


def apply_chat_constraints(user: User, state: dict[str, Any]) -> SimpleNamespace:
    requested_diet = state.get("diet_constraint")
    diet = user.diet
    if requested_diet in DIET_RANK and DIET_RANK[requested_diet] > DIET_RANK.get(diet, 0):
        diet = requested_diet
    return SimpleNamespace(
        id=user.id,
        city=user.city,
        diet=diet,
        allergens=sorted(set(user.allergens or []) | set(state.get("extra_allergens", []))),
        budget=user.budget,
        address=user.address,
        latitude=user.latitude,
        longitude=user.longitude,
    )
