from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import commerce
from app.models import User


def execute_tool(
    db: Session,
    user: User,
    name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    if name == "search_restaurants":
        args = dict(arguments)
        max_total = args.pop("max_total", None)
        args["max_price"] = args.get("max_price") if args.get("max_price") is not None else max_total
        args["jain_only"] = bool(args.get("jain_only")) or user.diet == "jain"
        result = commerce.search_catalog(db, user, **args)
        for restaurant in result["restaurants"]:
            restaurant["description"] = ""
        return result
    if name == "get_menu":
        result = commerce.get_menu(db, user, arguments["restaurant_id"])
        result["restaurant"]["description"] = ""
        return result
    if name == "add_to_cart":
        return commerce.add_to_cart(
            db,
            user,
            arguments["dish_id"],
            arguments.get("quantity", 1),
            arguments.get("max_total"),
        )
    if name == "update_cart_item":
        return commerce.update_cart_item(db, user, arguments["dish_id"], arguments["quantity"])
    if name == "remove_from_cart":
        return commerce.remove_from_cart(db, user, arguments["dish_id"])
    if name == "view_cart":
        return commerce.cart_payload(db, user)
    if name == "preview_order":
        return commerce.preview_order(db, user, arguments.get("max_total"))
    if name == "place_order":
        return commerce.place_order(
            db,
            user,
            arguments["confirmation_id"],
            user_confirmed=bool(arguments.get("user_confirmed", True)),
            high_value_confirmed=bool(arguments.get("high_value_confirmed", False)),
        )
    if name == "track_order":
        order = commerce.get_order_for_user(db, user, arguments["order_id"])
        return commerce.order_payload(db, user, order)
    if name == "cancel_order":
        return commerce.cancel_order(db, user, arguments["order_id"])
    raise HTTPException(status_code=400, detail=f"Unknown tool: {name}")

