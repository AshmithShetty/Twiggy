import asyncio
import json

from app import agent
from app.models import ChatSession, User
from app import main
from app.schemas import PlaceOrderInput
from app.request_constraints import apply_chat_constraints, constraints_from_message
from app.tool_service import execute_tool
from fastapi import HTTPException
import pytest
from app import commerce
from app.models import Dish


def test_ambiguous_sample_requests_get_one_clarifying_question(db):
    customer = db.get(User, "user-1")

    async def run():
        vague = await agent.respond_to_chat(db, customer, message="something nice", session_id=None)
        follow_up = await agent.respond_to_chat(db, customer, message="make it two", session_id=None)
        return vague, follow_up

    vague, follow_up = asyncio.run(run())
    assert vague["reply"].count("?") == 1
    assert follow_up["reply"] == "Which dish should I make two of?"
    assert vague["tool_calls"] == []
    assert vague["choices"] == ["South Indian", "North Indian", "Chinese", "Healthy"]
    detail = main.get_chat_session(vague["session_id"], user=customer, db=db)
    assert detail["messages"][-1]["choices"] == vague["choices"]
    with pytest.raises(HTTPException) as forbidden:
        main.get_chat_session(vague["session_id"], user=db.get(User, "user-2"), db=db)
    assert forbidden.value.status_code == 404


def test_recommendation_cards_use_safe_catalog_results(db):
    customer = db.get(User, "user-3")
    result = commerce.search_catalog(db, customer, query="", limit=10)
    cards = agent._recommendation_cards([{"name": "search_restaurants", "result": result}], customer)
    assert 1 <= len(cards) <= 3
    assert all(card["price"] <= customer.budget and "peanut" not in card["allergens"] for card in cards)
    assert all(card["restaurant_name"] and card["eta_minutes"] >= 0 for card in cards)


def test_sidebar_confirmation_uses_same_chat_preview(db):
    customer = db.get(User, "user-2")
    response = asyncio.run(agent.respond_to_chat(
        db, customer, message="I am vegetarian. Order Vegetable Dosa", session_id=None,
    ))
    preview = response["preview"]
    assert preview is not None
    resumed = main.get_chat_session(response["session_id"], user=customer, db=db)
    assert resumed["preview"]["confirmation_id"] == preview["confirmation_id"]
    placed = main.order_place(PlaceOrderInput(
        confirmation_id=preview["confirmation_id"], user_confirmed=True,
        session_id=response["session_id"],
    ), user=customer, db=db)
    assert placed["status"] == "PLACED"
    assert main.get_chat_session(response["session_id"], user=customer, db=db)["preview"] is None


def test_genie_streams_final_model_text(monkeypatch, db):
    customer = db.get(User, "user-1")
    emitted: list[str] = []
    sessions: list[str] = []

    async def fake_converse(messages, system, tools):
        assert messages[-1] == {"role": "user", "content": [{"text": "Find a mild dinner"}]}
        assert system[0]["text"] == agent.SYSTEM_PROMPT
        assert tools["tools"][0]["toolSpec"]["name"] == "search_restaurants"
        return agent.bedrock_chat.NovaResponse(
            {"role": "assistant", "content": [{"text": "A safe option."}]},
            {"input_tokens": 20, "output_tokens": 5},
        )

    monkeypatch.setattr(agent.settings, "aws_bearer_token_bedrock", "test-key")
    monkeypatch.setattr(agent.bedrock_chat, "converse", fake_converse)

    async def fake_text_stream(messages, system, on_delta):
        assert "toolConfig" not in messages[-1]
        await on_delta("A safe ")
        await on_delta("option.")
        return agent.bedrock_chat.NovaResponse(
            {"role": "assistant", "content": [{"text": "A safe option."}]},
            {"input_tokens": 10, "output_tokens": 5},
        )

    monkeypatch.setattr(agent.bedrock_chat, "converse_text_stream", fake_text_stream)

    async def receive_delta(text: str) -> None:
        emitted.append(text)

    async def run():
        return await agent.respond_to_chat(
            db,
            customer,
            message="Find a mild dinner",
            session_id=None,
            on_delta=receive_delta,
            on_session=_record_session,
        )

    async def _record_session(session_id: str) -> None:
        sessions.append(session_id)

    result = asyncio.run(run())
    assert result["reply"] == "A safe option."
    assert "".join(emitted) == result["reply"]
    assert result["usage"] == {"input_tokens": 30, "output_tokens": 10}
    assert result["streamed_text"] is True
    assert sessions == [result["session_id"]]


def test_final_bedrock_stream_uses_text_only_history_after_tools(monkeypatch, db):
    customer = db.get(User, "user-1")
    calls = 0
    deltas: list[str] = []

    async def fake_converse(messages, system, tools):
        nonlocal calls
        calls += 1
        if calls == 1:
            content = [{"toolUse": {"toolUseId": "search-1", "name": "search_restaurants", "input": {"query": "dosa", "limit": 3}}}]
        else:
            content = [{"text": "Vegetable Dosa is available."}]
        return agent.bedrock_chat.NovaResponse(
            {"role": "assistant", "content": content},
            {"input_tokens": 10, "output_tokens": 5},
        )

    async def fake_text_stream(messages, system, on_delta):
        assert len(messages) == 1
        assert all(set(block) == {"text"} for item in messages for block in item["content"])
        context = json.loads(messages[0]["content"][0]["text"])
        assert context["validated_tool_results"][0]["name"] == "search_restaurants"
        assert context["validated_tool_results"][0]["result"]["dishes"][0]["id"] == "D0001"
        await on_delta("Vegetable Dosa is available.")
        return agent.bedrock_chat.NovaResponse(
            {"role": "assistant", "content": [{"text": "Vegetable Dosa is available."}]},
            {"input_tokens": 7, "output_tokens": 5},
        )

    monkeypatch.setattr(agent.settings, "aws_bearer_token_bedrock", "test-key")
    monkeypatch.setattr(agent.bedrock_chat, "converse", fake_converse)
    monkeypatch.setattr(agent.bedrock_chat, "converse_text_stream", fake_text_stream)

    async def capture(text: str) -> None:
        deltas.append(text)

    result = asyncio.run(agent.respond_to_chat(
        db, customer, message="Is there a dosa available?", session_id=None, on_delta=capture,
    ))
    assert result["reply"] == "Vegetable Dosa is available."
    assert deltas == [result["reply"]]
    assert calls == 2


def test_recommendation_cards_and_reply_cannot_disagree(db):
    customer = db.get(User, "user-1")
    search = commerce.search_catalog(db, customer, query="dosa", limit=3)
    menu = commerce.get_menu(db, customer, "R001")
    cards = agent._recommendation_cards([
        {"name": "search_restaurants", "result": search},
        {"name": "get_menu", "result": menu},
    ], customer)
    assert cards[0]["id"] == "D0001"
    assert agent._is_recommendation_request("Chinese")
    assert "matching dishes" in agent._recommendation_reply(cards)


def test_catalog_recommendation_uses_card_facts_instead_of_model_list(monkeypatch, db):
    customer = db.get(User, "user-1")
    calls = 0
    emitted: list[str] = []

    async def fake_converse(messages, system, tools):
        nonlocal calls
        calls += 1
        content = ([{"toolUse": {"toolUseId": "search-1", "name": "search_restaurants", "input": {"query": "dosa", "limit": 3}}}]
                   if calls == 1 else [{"text": "Egg Fried Rice is my top recommendation."}])
        return agent.bedrock_chat.NovaResponse(
            {"role": "assistant", "content": content}, {"input_tokens": 10, "output_tokens": 5},
        )

    async def capture(text: str) -> None:
        emitted.append(text)

    monkeypatch.setattr(agent.settings, "aws_bearer_token_bedrock", "test-key")
    monkeypatch.setattr(agent.bedrock_chat, "converse", fake_converse)
    result = asyncio.run(agent.respond_to_chat(
        db, customer, message="Find a vegetarian dosa", session_id=None, on_delta=capture,
    ))
    assert result["recommendations"][0]["id"] == "D0001"
    assert "Egg Fried Rice" not in result["reply"]
    assert "matching dishes" in result["reply"]
    assert emitted == []


def test_named_multi_item_follow_up_uses_displayed_cards_and_budget(db):
    customer = db.get(User, "user-1")
    customer.budget = 1000
    db.add_all([
        Dish(id="D0462", restaurant_id="R001", name="Chilli Paneer (Regular)", veg_type="veg", jain_friendly=False, spice_level=4, allergens=["dairy"], price=343, prep_minutes=20, rating=4.1),
        Dish(id="D0466", restaurant_id="R001", name="Chilli Paneer (Combo)", veg_type="veg", jain_friendly=False, spice_level=4, allergens=["dairy"], price=343, prep_minutes=20, rating=4.2),
    ])
    cards = [{"id": "D0466", "name": "Chilli Paneer (Combo)"}, {"id": "D0462", "name": "Chilli Paneer (Regular)"}]
    chat = ChatSession(user_id=customer.id, state={"max_total": 600}, messages=[
        {"role": "user", "content": "Chinese food under Rs 600"},
        {"role": "assistant", "content": "Here are the menu cards.", "recommendations": cards},
    ])
    db.add(chat)
    db.commit()

    ordinal = agent._named_cart_addition(
        db, customer, "Add the second one to my cart", chat.messages,
        commerce.cart_payload(db, customer), 600,
    )
    assert ordinal is not None and ordinal[0][0][0].id == "D0462"

    requested = "Add chili paneer combo and chili paneer regular to my cart."
    over_budget = asyncio.run(agent.respond_to_chat(db, customer, message=requested, session_id=chat.id))
    assert over_budget["cart"]["items"] == []
    assert "686" in over_budget["reply"] and "600" in over_budget["reply"]
    assert "couldn't find" not in over_budget["reply"].casefold()

    chat.state = {"max_total": 700}
    db.commit()
    added = asyncio.run(agent.respond_to_chat(db, customer, message=requested, session_id=chat.id))
    assert {item["dish_id"] for item in added["cart"]["items"]} == {"D0462", "D0466"}
    assert added["cart"]["subtotal"] == 686
    assert [call["name"] for call in added["tool_calls"]] == ["add_to_cart", "add_to_cart", "preview_order"]


def test_chat_stated_allergens_and_diet_restrict_commerce(db):
    customer = db.get(User, "user-2")
    allergens, diet = constraints_from_message("I am vegetarian and allergic to peanuts. No egg, please.")
    assert allergens == {"peanut", "egg"}
    constrained = apply_chat_constraints(customer, {"extra_allergens": sorted(allergens), "diet_constraint": diet})
    assert constrained.diet == "veg"
    with pytest.raises(HTTPException):
        execute_tool(db, constrained, "add_to_cart", {"dish_id": "D0002"})
    with pytest.raises(HTTPException):
        execute_tool(db, constrained, "add_to_cart", {"dish_id": "D0003"})
    assert constraints_from_message("I am vegetarian; no non-veg food")[1] == "veg"


def test_genie_forces_visible_preview_and_waits_for_yes(monkeypatch, db):
    customer = db.get(User, "user-1")
    emitted: list[str] = []

    calls = 0

    async def fake_converse(messages, system, tools):
        nonlocal calls
        calls += 1
        if calls == 1:
            content = [{"toolUse": {"toolUseId": "call-1", "name": "add_to_cart", "input": {"dish_id": "D0001", "quantity": 1}}}]
        else:
            assert messages[-1]["content"][0]["toolResult"]["toolUseId"] == "call-1"
            content = [{"text": "I already placed the order."}]
        return agent.bedrock_chat.NovaResponse(
            {"role": "assistant", "content": content},
            {"input_tokens": 10, "output_tokens": 5},
        )

    monkeypatch.setattr(agent.settings, "aws_bearer_token_bedrock", "test-key")
    monkeypatch.setattr(agent.bedrock_chat, "converse", fake_converse)

    async def emit_delta(text: str):
        emitted.append(text)

    async def run():
        first = await agent.respond_to_chat(db, customer, message="Order vegetable dosa", session_id=None, on_delta=emit_delta)
        second = await agent.respond_to_chat(db, customer, message="yes", session_id=first["session_id"])
        return first, second

    first, second = asyncio.run(run())
    assert "Vegetable Dosa x1" in first["reply"]
    assert "Subtotal: ₹250" in first["reply"]
    assert "Reply yes" in first["reply"]
    assert "I already placed" not in first["reply"]
    assert emitted == []
    assert [call["name"] for call in first["tool_calls"]] == ["add_to_cart", "preview_order"]
    assert first["preview"]["confirmation_id"] == first["tool_calls"][-1]["result"]["confirmation_id"]
    assert first["preview"]["delivery_address"] == customer.address
    assert [call["name"] for call in second["tool_calls"]] == ["place_order"]


def test_chat_only_allergy_blocks_requested_dish_without_model(db):
    customer = db.get(User, "user-2")
    result = asyncio.run(agent.respond_to_chat(
        db, customer, message="I am vegetarian. No peanuts. Order Peanut Chutney Rice", session_id=None
    ))
    assert result["cart"]["items"] == []
    assert "can't safely add" in result["reply"]


def test_new_chat_allergy_removes_conflicting_cart_item(db):
    customer = db.get(User, "user-2")
    commerce.add_to_cart(db, customer, "D0003")
    result = asyncio.run(agent.respond_to_chat(db, customer, message="No peanuts", session_id=None))
    assert result["cart"]["items"] == []
    assert [call["name"] for call in result["tool_calls"]] == ["remove_from_cart"]


def test_multi_turn_quantity_and_less_spicy_swap(db):
    customer = db.get(User, "user-1")
    dish = db.get(Dish, "D0004")
    dish.spice_level = 4
    db.commit()
    commerce.add_to_cart(db, customer, dish.id)

    async def run():
        doubled = await agent.respond_to_chat(db, customer, message="make it two", session_id=None)
        swapped = await agent.respond_to_chat(db, customer, message="swap the paneer for something less spicy", session_id=doubled["session_id"])
        return doubled, swapped

    doubled, swapped = asyncio.run(run())
    assert doubled["cart"]["items"][0]["quantity"] == 2
    assert doubled["tool_calls"][-1]["name"] == "preview_order"
    assert swapped["cart"]["items"][0]["dish_id"] != "D0004"
    assert swapped["cart"]["items"][0]["quantity"] == 2
    assert swapped["tool_calls"][-1]["name"] == "preview_order"


def test_usual_suggestion_can_rebuild_cart(db):
    customer = db.get(User, "user-1")
    commerce.add_to_cart(db, customer, "D0001")
    preview = commerce.preview_order(db, customer)
    commerce.place_order(db, customer, preview["confirmation_id"], user_confirmed=True)

    async def run():
        suggestion = await agent.respond_to_chat(db, customer, message="my usual", session_id=None)
        accepted = await agent.respond_to_chat(db, customer, message="yes", session_id=suggestion["session_id"])
        return suggestion, accepted

    suggestion, accepted = asyncio.run(run())
    assert "Vegetable Dosa from Test Kitchen" in suggestion["reply"]
    assert accepted["cart"]["items"][0]["dish_id"] == "D0001"
    assert accepted["tool_calls"][-1]["name"] == "preview_order"

