import pytest
from fastapi import HTTPException

from app import main
from app.models import ChatSession, User


def test_discover_search_and_menu_respect_active_chat_restrictions(db):
    customer = db.get(User, "user-2")
    chat = ChatSession(user_id=customer.id, state={
        "diet_constraint": "veg",
        "extra_allergens": ["peanut"],
        "max_total": 260,
    })
    db.add(chat)
    db.commit()

    results = main.restaurant_search(
        query="", cuisine=None, veg_only=False, jain_only=False,
        max_price=500, min_rating=None, max_eta=None, max_spice=None,
        open_only=True, session_id=chat.id, user=customer, db=db,
    )
    assert {dish["id"] for dish in results["dishes"]} == {"D0001"}

    menu = main.menu("R001", session_id=chat.id, user=customer, db=db)
    assert {dish["id"] for dish in menu["dishes"]} == {"D0001"}

    with pytest.raises(HTTPException) as forbidden:
        main.menu("R001", session_id=chat.id, user=db.get(User, "user-1"), db=db)
    assert forbidden.value.status_code == 404
