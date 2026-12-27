import json
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT, settings
from app.catalogue_intent import category_for_name, tags_for_name
from app.models import Dish, Restaurant


def _dataset_path() -> Path:
    path = Path(settings.dataset_dir)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def seed_database(db: Session) -> dict[str, int]:
    existing = db.scalar(select(func.count()).select_from(Restaurant)) or 0
    if existing:
        dish_count = db.scalar(select(func.count()).select_from(Dish)) or 0
        if existing != 120 or dish_count != 3000:
            raise RuntimeError(f"Existing catalogue is incomplete: found {existing} restaurants and {dish_count} dishes.")
        _backfill_dish_taxonomy(db)
        return {"restaurants": existing, "dishes": dish_count}
    path = _dataset_path()
    restaurants: list[dict[str, Any]] = json.loads((path / "restaurants.json").read_text(encoding="utf-8"))
    dishes: list[dict[str, Any]] = json.loads((path / "dishes.json").read_text(encoding="utf-8"))
    if len(restaurants) != 120 or len(dishes) != 3000:
        raise RuntimeError(f"Dataset count mismatch: expected 120 restaurants and 3000 dishes, found {len(restaurants)} and {len(dishes)}.")
    db.add_all(
        [
            Restaurant(
                id=item["id"],
                name=item["name"],
                city=item["city"],
                cuisine=item["cuisine"],
                description=item["description"],
                latitude=item["lat"],
                longitude=item["lng"],
                rating=item["rating"],
                open_hours=item["open_hours"],
                is_open=item["is_open"],
                price_band=item["price_band"],
            )
            for item in restaurants
        ]
    )
    db.flush()
    db.add_all(
        [
            Dish(
                id=item["id"],
                restaurant_id=item["restaurant_id"],
                name=item["name"],
                veg_type=item["veg_type"],
                jain_friendly=item["jain_friendly"],
                spice_level=item["spice_level"],
                allergens=item["allergens"],
                price=item["price"],
                prep_minutes=item["prep_minutes"],
                rating=item["rating"],
                category=category_for_name(item["name"]),
                search_tags=tags_for_name(item["name"]),
            )
            for item in dishes
        ]
    )
    db.commit()
    return {"restaurants": len(restaurants), "dishes": len(dishes)}


def _backfill_dish_taxonomy(db: Session) -> None:
    changed = False
    for dish in db.scalars(select(Dish)):
        category = category_for_name(dish.name)
        tags = tags_for_name(dish.name)
        if dish.category != category or dish.search_tags != tags:
            dish.category = category
            dish.search_tags = tags
            changed = True
    if changed:
        db.commit()

