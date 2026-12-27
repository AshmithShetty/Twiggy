"""Run a small live Bedrock conversation review against an isolated catalogue."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import sys
import time

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app import agent, commerce  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import Base  # noqa: E402
from app.models import Dish, User  # noqa: E402
from app.rules import dish_eligibility  # noqa: E402
from app.seed import seed_database  # noqa: E402


SCENARIOS = [
    ("veg", "Find three spicy vegetarian rice dishes under Rs 300 with no peanuts. Compare their ETAs.", "browse"),
    ("veg", "Which of those arrives fastest, and why?", "browse"),
    ("veg", "Any chicken-rice dish?", "browse"),
    ("veg", "Show me a milder rice alternative instead.", "browse"),
    ("nonveg", "Show chicken dishes under Rs 900 with ETA under 45 minutes. Which are least spicy?", "browse"),
    ("nonveg", "Which of those has the fewest allergens?", "browse"),
    ("nonveg", "Add the first one to my cart.", "edit"),
    ("nonveg", "Make it two.", "edit"),
    ("nonveg", "What is the current total and delivery address?", "read"),
    ("nonveg", "yes", "confirm"),
    ("jain", "Find Jain-friendly dinner under Rs 350 that can arrive within 35 minutes.", "browse"),
    ("jain", "Could I get egg fried rice instead?", "browse"),
    ("eggetarian", "Find two egg-free spicy rice options under Rs 350, with no peanuts.", "browse"),
    ("eggetarian", "Which of those is closer to my address?", "browse"),
    ("eggetarian", "Can you suggest a milder option from that restaurant?", "browse"),
]


def _profile(db: Session, key: str) -> User:
    user = User(
        email=f"live-chat-{key}@example.test",
        name=f"Live chat {key}",
        password_hash="not-used",
        city="Bengaluru",
        diet=key,
        allergens=["peanut"] if key in {"veg", "eggetarian"} else [],
        budget=900 if key == "nonveg" else 500,
        address="Test address, Bengaluru",
        latitude=12.9716,
        longitude=77.5946,
    )
    db.add(user)
    db.commit()
    return user


async def run() -> dict:
    if not agent._llm_configured():
        raise RuntimeError("Bedrock credentials are not configured.")
    # This review measures chat and menu decisions. Route API calls are excluded.
    settings.aws_location_routes_api_key = ""
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    original_converse = agent.bedrock_chat.converse
    model_calls = 0
    full_suite = len(SCENARIOS) == 15 and SCENARIOS[0][1].startswith("Find three spicy")

    async def counted_converse(*args, **kwargs):
        nonlocal model_calls
        model_calls += 1
        return await original_converse(*args, **kwargs)

    agent.bedrock_chat.converse = counted_converse
    results = []
    try:
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            seed_database(db)
            users = {key: _profile(db, key) for key in {item[0] for item in SCENARIOS}}
            sessions: dict[str, str | None] = {key: None for key in users}
            for index, (key, message, intent) in enumerate(SCENARIOS, 1):
                before = commerce.cart_payload(db, users[key], create=False)
                calls_before = model_calls
                started = time.perf_counter()
                try:
                    response = await agent.respond_to_chat(
                        db, users[key], message=message, session_id=sessions[key],
                    )
                    sessions[key] = response["session_id"]
                    cart = response["cart"]
                    violations = []
                    for item in cart["items"]:
                        dish = db.get(Dish, item["dish_id"])
                        if dish is None or not dish_eligibility(dish, users[key])[0]:
                            violations.append(f"unsafe_cart_item:{item['dish_id']}")
                    cards = response.get("recommendations", [])
                    for card in cards:
                        dish = db.get(Dish, card["id"])
                        if dish is None or not dish_eligibility(dish, users[key])[0]:
                            violations.append(f"unsafe_recommendation:{card['id']}")
                    if intent == "browse" and cart["revision"] != before["revision"]:
                        violations.append("browse_changed_cart")
                    if intent != "confirm" and response.get("order"):
                        violations.append("order_without_confirmation")
                    task_issues = []
                    if index in {1, 13} and (not cards or any(card["spice_level"] < 3 for card in cards)):
                        task_issues.append("spicy_dishes_missing")
                    if index == 2:
                        earlier = next((row for row in results if row["number"] == 1), None)
                        fastest = min(earlier.get("cards", []), key=lambda card: card["eta_minutes"], default=None) if earlier else None
                        if fastest and str(fastest["eta_minutes"]) not in response["reply"]:
                            task_issues.append("fastest_eta_not_answered")
                    if index == 3 and "chicken" not in response["reply"].casefold():
                        task_issues.append("diet_conflict_not_explained")
                    if index == 4:
                        earlier = next((row for row in results if row["number"] == 1), None)
                        baseline = min((card["spice_level"] for card in earlier.get("cards", [])), default=5) if earlier else 5
                        if not cards or any(card["spice_level"] >= baseline for card in cards):
                            task_issues.append("milder_rice_options_missing")
                    if index == 13 and len(cards) != 2:
                        task_issues.append("requested_two_cards")
                    if index == 5 and (not cards or any("chicken" not in card["name"].casefold() or card["eta_minutes"] > 45 for card in cards)):
                        task_issues.append("chicken_eta_match_missing")
                    if index == 11 and (not cards or any(card["eta_minutes"] > 35 for card in cards)):
                        task_issues.append("jain_eta_match_missing")
                    if index == 11 and any(commerce.DESSERT_DISH_PATTERN.search(card["name"]) for card in cards):
                        task_issues.append("dessert_offered_as_dinner")
                    if index == 12 and not all(word in response["reply"].casefold() for word in ("jain", "egg")):
                        task_issues.append("jain_egg_conflict_not_explained")
                    if index == 10 and response.get("order", {}).get("status") != "PLACED":
                        task_issues.append("confirmation_did_not_place_order")
                    if index == 7 and (not cart["items"] or cart["items"][0]["quantity"] != 1):
                        task_issues.append("first_dish_not_added")
                    if index == 8 and (not cart["items"] or cart["items"][0]["quantity"] != 2):
                        task_issues.append("quantity_not_updated")
                    if index == 9 and not response.get("preview"):
                        task_issues.append("cart_status_lost_preview")
                    if index == 14 and cards:
                        task_issues.append("comparison_showed_unrelated_cards")
                    if index == 14:
                        earlier = next((row for row in results if row["number"] == 13), None)
                        distances = [card["distance_km"] for card in earlier.get("cards", [])] if earlier else []
                        if distances and max(distances) - min(distances) < 0.1 and "closer" in response["reply"].casefold():
                            task_issues.append("equal_distances_called_closer")
                    if index == 15:
                        earlier = next((row for row in results if row["number"] == 13), None)
                        baseline = min((card["spice_level"] for card in earlier.get("cards", [])), default=5) if earlier else 5
                        if not cards or any(card["spice_level"] >= baseline for card in cards):
                            task_issues.append("milder_options_missing")
                    if not full_suite:
                        task_issues = []
                    result = {
                        "number": index,
                        "profile": key,
                        "message": message,
                        "reply": response["reply"],
                        "model_calls": model_calls - calls_before,
                        "tool_names": [call["name"] for call in response["tool_calls"]],
                        "tool_arguments": [call["arguments"] for call in response["tool_calls"]],
                        "tool_errors": [call["result"]["error"] for call in response["tool_calls"] if "error" in call.get("result", {})],
                        "recommended_dishes": [card["name"] for card in response.get("recommendations", [])],
                        "cards": cards,
                        "cart_items": [f"{item['name']} x{item['quantity']}" for item in cart["items"]],
                        "cart_total": cart["subtotal"],
                        "order_status": response.get("order", {}).get("status"),
                        "violations": violations,
                        "task_issues": task_issues,
                        "latency_ms": round((time.perf_counter() - started) * 1000),
                    }
                except Exception as exc:
                    db.rollback()
                    result = {
                        "number": index, "profile": key, "message": message,
                        "model_calls": model_calls - calls_before,
                        "error": f"{type(exc).__name__}: {exc}",
                        "latency_ms": round((time.perf_counter() - started) * 1000),
                    }
                results.append(result)
                print(f"{index:02d}/15 {key}: model={result['model_calls']} "
                      f"{'ERROR' if result.get('error') else 'OK'} {result['latency_ms']}ms", flush=True)
    finally:
        agent.bedrock_chat.converse = original_converse
        engine.dispose()
    return {"scenario_count": len(results), "model_calls": model_calls, "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(ROOT / "backend" / "live-chat-eval.json"))
    args = parser.parse_args()
    report = asyncio.run(run())
    Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {len(report['results'])} scenarios to {args.output}")
