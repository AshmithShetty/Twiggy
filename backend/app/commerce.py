from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
import secrets
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Cart,
    CartItem,
    Confirmation,
    Dish,
    Order,
    OrderItem,
    OrderStatusEvent,
    Restaurant,
    User,
    now_utc,
    new_id,
)
from app.rules import dish_eligibility, effective_allergens, estimated_eta

CONFIRMATION_TTL = timedelta(minutes=5)
ORDER_STAGES = [
    ("ACCEPTED", 5),
    ("PREPARING", 15),
    ("OUT_FOR_DELIVERY", 30),
    ("DELIVERED", 55),
]
SEARCH_STOP_WORDS = {
    "a", "an", "and", "any", "anything", "below", "can", "dish", "dishes", "food",
    "for", "good", "in", "less", "me", "of", "option", "options", "please", "show",
    "some", "something", "than", "the", "under", "want", "within",
}


def dish_dict(
    dish: Dish,
    restaurant: Restaurant | None = None,
    user: User | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": dish.id,
        "restaurant_id": dish.restaurant_id,
        "name": dish.name,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": sorted(effective_allergens(dish)),
        "price": dish.price,
        "prep_minutes": dish.prep_minutes,
        "rating": dish.rating,
    }
    if restaurant is not None:
        result["restaurant_name"] = restaurant.name
        result["restaurant_is_open"] = restaurant.is_open
        if user is not None:
            result["eta_minutes"] = estimated_eta(user, restaurant, dish.prep_minutes)
    return result


def restaurant_dict(restaurant: Restaurant, user: User, prep_minutes: int = 0) -> dict[str, Any]:
    return {
        "id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        "description": restaurant.description,
        "rating": restaurant.rating,
        "is_open": restaurant.is_open,
        "eta_minutes": estimated_eta(user, restaurant, prep_minutes),
    }


def search_catalog(
    db: Session,
    user: User,
    *,
    query: str = "",
    cuisine: str | None = None,
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    max_spice: int | None = None,
    open_only: bool = True,
    limit: int = 20,
) -> dict[str, Any]:
    if max_price is None:
        max_price = user.budget
    restaurants = list(db.scalars(select(Restaurant).where(Restaurant.city == user.city)))
    lowered_query = query.casefold().strip()
    query_terms = [
        term
        for term in re.findall(r"[a-z0-9]+", lowered_query)
        if term not in SEARCH_STOP_WORDS and not term.isdigit()
    ]
    nonveg_query = re.search(r"\bnon[\s-]*veg(?:etarian)?\b", lowered_query) is not None
    if nonveg_query:
        query_terms = [term for term in query_terms if term not in {"non", "nonveg", "nonvegetarian", "veg", "vegetarian"}]
    else:
        if any(term in {"veg", "vegetarian"} for term in query_terms):
            veg_only = True
            query_terms = [term for term in query_terms if term not in {"veg", "vegetarian"}]
        if "jain" in query_terms:
            jain_only = True
            query_terms = [term for term in query_terms if term != "jain"]
    if "egg" in query_terms:
        query_terms = [term for term in query_terms if term != "egg"]
    lowered_cuisine = (cuisine or "").casefold().strip()
    eligible_restaurants: dict[str, Restaurant] = {}
    found_dishes: list[dict[str, Any]] = []

    dish_rows = list(
        db.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Restaurant.city == user.city)
        )
    )
    for restaurant in restaurants:
        if open_only and not restaurant.is_open:
            continue
        if min_rating is not None and restaurant.rating < min_rating:
            continue
        if lowered_cuisine and lowered_cuisine not in restaurant.cuisine.casefold():
            continue
        eligible_restaurants[restaurant.id] = restaurant

    for dish, restaurant in dish_rows:
        if restaurant.id not in eligible_restaurants:
            continue
        allowed, _ = dish_eligibility(dish, user)
        if not allowed or (veg_only and dish.veg_type != "veg") or (jain_only and not dish.jain_friendly):
            continue
        if nonveg_query and dish.veg_type != "nonveg":
            continue
        if max_price is not None and dish.price > max_price:
            continue
        if max_spice is not None and dish.spice_level > max_spice:
            continue
        searchable_text = f"{dish.name} {restaurant.name} {restaurant.cuisine}".casefold()
        if any(
            term not in searchable_text and not (term == "egg" and dish.veg_type == "egg")
            for term in query_terms
        ):
            continue
        if re.search(r"\begg\b", lowered_query) and dish.veg_type != "egg" and "egg" not in searchable_text:
            continue
        eta = estimated_eta(user, restaurant, dish.prep_minutes)
        if max_eta is not None and eta > max_eta:
            continue
        found_dishes.append(dish_dict(dish, restaurant, user))

    found_dishes.sort(key=lambda item: (-item["rating"], item["price"], item["eta_minutes"]))
    restaurant_ids_with_dishes = {dish["restaurant_id"] for dish in found_dishes}
    if lowered_query or max_price is not None or max_spice is not None or max_eta is not None or veg_only or jain_only:
        selected_restaurants = [eligible_restaurants[item] for item in restaurant_ids_with_dishes]
    else:
        selected_restaurants = list(eligible_restaurants.values())
    selected_restaurants.sort(key=lambda item: (-item.rating, item.name))
    selected_restaurants = selected_restaurants[:limit]
    selected_ids = {item.id for item in selected_restaurants}
    found_dishes = [dish for dish in found_dishes if dish["restaurant_id"] in selected_ids][: limit * 4]
    return {
        "restaurants": [restaurant_dict(item, user) for item in selected_restaurants],
        "dishes": found_dishes,
        "count": len(selected_restaurants),
    }


def get_menu(db: Session, user: User, restaurant_id: str) -> dict[str, Any]:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None or restaurant.city != user.city:
        raise HTTPException(status_code=404, detail="Restaurant not found in your city.")
    dishes = list(db.scalars(select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.name)))
    visible = []
    for dish in dishes:
        allowed, _ = dish_eligibility(dish, user)
        if allowed:
            visible.append(dish_dict(dish))
    return {"restaurant": restaurant_dict(restaurant, user), "dishes": visible}


def get_or_create_cart(db: Session, user: User, *, create: bool = True) -> Cart | None:
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id))
    if cart is None and create:
        cart = Cart(user_id=user.id)
        db.add(cart)
        db.flush()
    return cart


def cart_payload(db: Session, user: User, *, create: bool = True) -> dict[str, Any]:
    cart = get_or_create_cart(db, user, create=create)
    if cart is None:
        return {"cart_id": None, "restaurant_id": None, "revision": 0, "items": [], "subtotal": 0, "currency": "INR"}
    lines = list(db.execute(select(CartItem, Dish).join(Dish, Dish.id == CartItem.dish_id).where(CartItem.cart_id == cart.id)))
    items = [
        {
            "dish_id": dish.id,
            "restaurant_id": dish.restaurant_id,
            "name": dish.name,
            "quantity": line.quantity,
            "unit_price": dish.price,
            "line_total": dish.price * line.quantity,
            "allergens": sorted(effective_allergens(dish)),
        }
        for line, dish in lines
    ]
    return {
        "cart_id": cart.id,
        "restaurant_id": cart.restaurant_id,
        "revision": cart.revision,
        "items": items,
        "subtotal": sum(item["line_total"] for item in items),
        "currency": "INR",
        "max_total": cart.max_total,
    }


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    max_total: int | None = None,
) -> dict[str, Any]:
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise HTTPException(status_code=404, detail="Dish not found.")
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None or restaurant.city != user.city:
        raise HTTPException(status_code=404, detail="Dish is not available in your city.")
    if not restaurant.is_open:
        raise HTTPException(status_code=409, detail="This restaurant is closed and cannot accept orders.")
    allowed, reason = dish_eligibility(dish, user)
    if not allowed:
        raise HTTPException(status_code=422, detail=reason)
    cart = get_or_create_cart(db, user)
    assert cart is not None
    if cart.restaurant_id and cart.restaurant_id != restaurant.id:
        raise HTTPException(status_code=409, detail="A cart can contain items from one restaurant. Clear it before switching restaurants.")
    cart.restaurant_id = restaurant.id
    if max_total is not None:
        cart.max_total = max_total
    line = db.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id))
    if line is None:
        line = CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity)
        db.add(line)
    else:
        line.quantity += quantity
        if line.quantity > 30:
            raise HTTPException(status_code=422, detail="A cart line cannot exceed 30 items.")
    db.flush()
    payload = cart_payload(db, user)
    if cart.max_total is not None and payload["subtotal"] > cart.max_total:
        raise HTTPException(status_code=422, detail=f"Cart total ₹{payload['subtotal']} exceeds the requested limit of ₹{cart.max_total}.")
    cart.revision += 1
    db.commit()
    return cart_payload(db, user)


def update_cart_item(db: Session, user: User, dish_id: str, quantity: int) -> dict[str, Any]:
    cart = get_or_create_cart(db, user, create=False)
    if cart is None:
        raise HTTPException(status_code=404, detail="Cart is empty.")
    line = db.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id))
    if line is None:
        raise HTTPException(status_code=404, detail="Item is not in the cart.")
    line.quantity = quantity
    db.flush()
    payload = cart_payload(db, user)
    if cart.max_total is not None and payload["subtotal"] > cart.max_total:
        raise HTTPException(status_code=422, detail=f"Cart total exceeds the requested limit of ₹{cart.max_total}.")
    cart.revision += 1
    db.commit()
    return cart_payload(db, user)


def remove_from_cart(db: Session, user: User, dish_id: str) -> dict[str, Any]:
    cart = get_or_create_cart(db, user, create=False)
    if cart is None:
        raise HTTPException(status_code=404, detail="Cart is empty.")
    line = db.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id))
    if line is None:
        raise HTTPException(status_code=404, detail="Item is not in the cart.")
    db.delete(line)
    db.flush()
    remaining = db.scalar(select(CartItem.id).where(CartItem.cart_id == cart.id).limit(1))
    if remaining is None:
        cart.restaurant_id = None
        cart.max_total = None
    cart.revision += 1
    db.commit()
    return cart_payload(db, user)


def _cart_digest(db: Session, user: User, cart: Cart) -> str:
    payload = cart_payload(db, user)
    state = {
        "cart_id": cart.id,
        "revision": cart.revision,
        "items": sorted(payload["items"], key=lambda item: item["dish_id"]),
        "user_id": user.id,
        "diet": user.diet,
        "allergens": sorted(user.allergens or []),
        "city": user.city,
        "address": user.address,
        "latitude": user.latitude,
        "longitude": user.longitude,
        "budget": user.budget,
        "subtotal": payload["subtotal"],
    }
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode("utf-8")).hexdigest()


def preview_order(db: Session, user: User, max_total: int | None = None) -> dict[str, Any]:
    cart = get_or_create_cart(db, user, create=False)
    if cart is None or cart.restaurant_id is None:
        raise HTTPException(status_code=409, detail="Add an item before previewing the order.")
    if max_total is not None:
        cart.max_total = max_total
    payload = cart_payload(db, user)
    if not payload["items"]:
        raise HTTPException(status_code=409, detail="Your cart is empty.")
    if cart.max_total is not None and payload["subtotal"] > cart.max_total:
        raise HTTPException(status_code=422, detail=f"Cart total exceeds the requested limit of ₹{cart.max_total}.")
    restaurant = db.get(Restaurant, cart.restaurant_id)
    if restaurant is None or not restaurant.is_open:
        raise HTTPException(status_code=409, detail="This restaurant is closed and cannot accept orders.")
    for line in payload["items"]:
        dish = db.get(Dish, line["dish_id"])
        if dish is None:
            raise HTTPException(status_code=409, detail="A cart item is no longer available.")
        allowed, reason = dish_eligibility(dish, user)
        if not allowed:
            raise HTTPException(status_code=422, detail=reason)
    now = now_utc()
    db.query(Confirmation).filter(Confirmation.user_id == user.id, Confirmation.used_at.is_(None)).delete()
    high_value = payload["subtotal"] > 2000
    confirmation = Confirmation(
        id=secrets.token_urlsafe(32),
        user_id=user.id,
        cart_id=cart.id,
        cart_revision=cart.revision,
        cart_digest=_cart_digest(db, user, cart),
        total=payload["subtotal"],
        high_value_confirmed=False,
        expires_at=now + CONFIRMATION_TTL,
    )
    db.add(confirmation)
    db.commit()
    return {
        "confirmation_id": confirmation.id,
        "expires_at": confirmation.expires_at.isoformat(),
        "subtotal": payload["subtotal"],
        "item_count": sum(item["quantity"] for item in payload["items"]),
        "requires_high_value_confirmation": high_value,
        "message": "Review this cart and reply yes to place the order." if not high_value else "This is over ₹2,000. Review the cart; you will be asked for a second yes before placement.",
        "cart": payload,
        "restaurant": restaurant_dict(restaurant, user),
    }


def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    *,
    user_confirmed: bool,
    high_value_confirmed: bool = False,
) -> dict[str, Any]:
    if not user_confirmed:
        raise HTTPException(status_code=409, detail="Explicit user confirmation is required.")
    confirmation = db.scalar(
        select(Confirmation).where(Confirmation.id == confirmation_id).with_for_update()
    )
    now = now_utc()
    if confirmation is None or confirmation.user_id != user.id:
        raise HTTPException(status_code=404, detail="Confirmation not found.")
    expiry = confirmation.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if confirmation.used_at is not None or expiry <= now:
        raise HTTPException(status_code=409, detail="Confirmation is expired or already used.")
    cart = db.get(Cart, confirmation.cart_id)
    if cart is None or cart.user_id != user.id or cart.revision != confirmation.cart_revision:
        raise HTTPException(status_code=409, detail="The cart changed after preview; preview it again.")
    if _cart_digest(db, user, cart) != confirmation.cart_digest:
        raise HTTPException(status_code=409, detail="The cart or delivery profile changed after preview.")
    if confirmation.total > 2000 and not high_value_confirmed:
        raise HTTPException(status_code=409, detail="A second explicit confirmation is required for orders above ₹2,000.")
    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    if restaurant is None or not restaurant.is_open:
        raise HTTPException(status_code=409, detail="This restaurant is closed and cannot accept orders.")
    payload = cart_payload(db, user)
    if payload["subtotal"] != confirmation.total:
        raise HTTPException(status_code=409, detail="The cart total changed after preview.")
    for line in payload["items"]:
        dish = db.get(Dish, line["dish_id"])
        if dish is None:
            raise HTTPException(status_code=409, detail="A cart item is no longer available.")
        allowed, reason = dish_eligibility(dish, user)
        if not allowed:
            raise HTTPException(status_code=422, detail=reason)
    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        status="PLACED",
        total=payload["subtotal"],
        delivery_address=user.address,
    )
    db.add(order)
    db.flush()
    for line in payload["items"]:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=line["dish_id"],
                dish_name=line["name"],
                quantity=line["quantity"],
                unit_price=line["unit_price"],
            )
        )
    db.add(OrderStatusEvent(order_id=order.id, status="PLACED"))
    confirmation.used_at = now
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    cart.restaurant_id = None
    cart.max_total = None
    cart.revision += 1
    db.commit()
    return order_payload(db, user, order)


def order_payload(db: Session, user: User, order: Order) -> dict[str, Any]:
    items = list(db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)))
    return {
        "id": order.id,
        "status": order.status,
        "restaurant_id": order.restaurant_id,
        "total": order.total,
        "delivery_address": order.delivery_address,
        "created_at": order.created_at.isoformat(),
        "items": [
            {
                "dish_id": item.dish_id,
                "restaurant_id": order.restaurant_id,
                "name": item.dish_name,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "line_total": item.quantity * item.unit_price,
                "allergens": [],
            }
            for item in items
        ],
    }


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def advance_order(db: Session, order: Order) -> Order:
    if order.status in {"DELIVERED", "CANCELLED"}:
        return order
    age_seconds = (now_utc() - _aware(order.created_at)).total_seconds()
    next_status = "PLACED"
    for stage, threshold in ORDER_STAGES:
        if age_seconds >= threshold:
            next_status = stage
    if next_status != order.status:
        order.status = next_status
        order.updated_at = now_utc()
        db.add(OrderStatusEvent(order_id=order.id, status=next_status))
        db.commit()
    return order


def get_order_for_user(db: Session, user: User, order_id: str, *, advance: bool = True) -> Order:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if advance:
        advance_order(db, order)
        db.refresh(order)
    return order


def list_orders(db: Session, user: User) -> list[dict[str, Any]]:
    orders = list(db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc()).limit(30)))
    return [order_payload(db, user, advance_order(db, order)) for order in orders]


def cancel_order(db: Session, user: User, order_id: str) -> dict[str, Any]:
    order = get_order_for_user(db, user, order_id)
    if order.status not in {"PLACED", "ACCEPTED"}:
        raise HTTPException(status_code=409, detail=f"Orders in {order.status} cannot be cancelled.")
    order.status = "CANCELLED"
    order.updated_at = now_utc()
    db.add(OrderStatusEvent(order_id=order.id, status="CANCELLED"))
    db.commit()
    return order_payload(db, user, order)


def order_events(db: Session, order_id: str) -> list[dict[str, Any]]:
    events = db.scalars(
        select(OrderStatusEvent).where(OrderStatusEvent.order_id == order_id).order_by(OrderStatusEvent.created_at)
    )
    return [{"status": event.status, "created_at": event.created_at.isoformat()} for event in events]

