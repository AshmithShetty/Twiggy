import asyncio
import json
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app import agent, catalogue_intent
from app.models import Dish, Restaurant, User
from app.schema_migrations import migrate_catalogue_schema


def test_taxonomy_covers_complete_dataset():
    path = Path(__file__).resolve().parents[2] / "1797832421911-twiggy_genie_v1" / "twiggy_genie_v1" / "dishes.json"
    dishes = json.loads(path.read_text(encoding="utf-8"))
    assert len(dishes) == 3000
    assert all(catalogue_intent.category_for_name(dish["name"]) in {
        "meal", "biryani", "dessert", "rice", "noodles", "dosa", "idli", "salad", "chaat", "curry", "bread",
    } for dish in dishes)
    assert all(catalogue_intent.tags_for_name(dish["name"]) for dish in dishes)
    assert catalogue_intent.category_for_name("Rasmalai (Large)") == "dessert"
    assert catalogue_intent.category_for_name("Egg Fried Rice") == "rice"


def test_typed_request_distinguishes_ambiguous_food_and_named_restaurant():
    request = catalogue_intent.understand(
        "order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"
    )
    assert request.action == "order"
    assert (request.min_spice, request.max_eta, request.max_total) == (3, 30, 300)
    assert catalogue_intent.understand("How does Genie work?") is None
    named = catalogue_intent.understand("Show me Sweet Corner 85", restaurant_names=["Sweet Corner 85"])
    assert named.restaurant_name == "Sweet Corner 85"
    assert named.category is None


def test_order_and_browse_use_verified_catalogue_and_confirmation(db):
    customer = db.get(User, "user-3")
    db.add(Dish(id="D0006", restaurant_id="R001", name="Rasmalai", veg_type="veg", jain_friendly=True,
                spice_level=0, allergens=["dairy"], price=124, prep_minutes=10, rating=5.0))
    db.commit()

    async def run():
        browse = await agent.respond_to_chat(db, customer, message="something sweet near me?", session_id=None)
        order = await agent.respond_to_chat(db, customer, message="I want something sweet", session_id=browse["session_id"])
        return browse, order

    browse, order = asyncio.run(run())
    assert [card["name"] for card in browse["recommendations"]] == ["Rasmalai"]
    assert browse["cart"]["items"] == []
    assert order["cart"]["items"][0]["name"] == "Rasmalai"
    assert order["preview"]["confirmation_id"]
    assert [call["name"] for call in order["tool_calls"]] == ["search_restaurants", "add_to_cart", "preview_order"]


def test_unavailable_named_restaurant_is_not_fabricated(db):
    customer = db.get(User, "user-2")
    result = asyncio.run(agent.respond_to_chat(
        db, customer, message="order from Spice House 7, whatever they recommend", session_id=None
    ))
    assert "couldn't find Spice House 7" in result["reply"]
    assert result["cart"]["items"] == []
    assert result["tool_calls"] == []


def test_chat_service_outage_preserves_safe_catalogue_flow(monkeypatch, db):
    monkeypatch.setattr(agent, "_llm_configured", lambda: False)
    customer = db.get(User, "user-1")
    help_result = asyncio.run(agent.respond_to_chat(
        db, customer, message="How does Genie work?", session_id=None
    ))
    order_result = asyncio.run(agent.respond_to_chat(
        db, customer, message="Order vegetable dosa", session_id=help_result["session_id"]
    ))
    assert "temporarily unavailable" in help_result["reply"]
    assert order_result["preview"]["confirmation_id"]
    assert order_result["cart"]["items"][0]["name"] == "Vegetable Dosa"


def test_legacy_catalogue_migration_is_idempotent(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE dishes (id VARCHAR(8) PRIMARY KEY, name VARCHAR(180))"))
        connection.execute(text("INSERT INTO dishes (id, name) VALUES ('D1', 'Rasmalai')"))
    migrate_catalogue_schema(engine)
    migrate_catalogue_schema(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("dishes")}
    assert {"category", "search_tags"} <= columns
    with engine.connect() as connection:
        assert connection.execute(text("SELECT category FROM dishes WHERE id='D1'")).scalar_one() == "meal"
    engine.dispose()
