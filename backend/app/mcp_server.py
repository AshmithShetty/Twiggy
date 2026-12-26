from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AnyHttpUrl, Field
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import User
from app.security import decode_access_token
from app.schemas import CartOut, MenuOutput, OrderOut, PreviewOutput, SearchOutput
from app.tool_service import execute_tool


class JwtVerifier(TokenVerifier):
    async def verify_token(self, token: str) -> AccessToken | None:
        payload = decode_access_token(token)
        if payload is None:
            return None
        user_id = payload["sub"]
        with SessionLocal() as db:
            if db.get(User, user_id) is None:
                return None
        return AccessToken(
            token=token,
            client_id=user_id,
            subject=user_id,
            scopes=["twiggy:access"],
            resource=settings.mcp_resource_url,
            claims={"user_id": user_id},
        )


@contextmanager
def user_session() -> Iterator[tuple[Session, User]]:
    access_token = get_access_token()
    user_id = access_token.subject if access_token is not None else None
    if not user_id:
        raise PermissionError("A valid Twiggy bearer token is required.")
    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        if user is None:
            raise PermissionError("The token user no longer exists.")
        yield db, user
    finally:
        db.close()


mcp = MCPServer(
    "Twiggy Genie",
    token_verifier=JwtVerifier(),
    auth=AuthSettings(
        issuer_url=AnyHttpUrl(settings.mcp_issuer_url),
        resource_server_url=AnyHttpUrl(settings.mcp_resource_url),
        required_scopes=["twiggy:access"],
        validate_token_resource=False,
    ),
)


@mcp.tool()
def search_restaurants(
    query: Annotated[str, Field(description="Dish, restaurant, or cuisine words to search for.")] = "",
    cuisine: Annotated[str | None, Field(description="Optional cuisine filter.")] = None,
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: Annotated[int | None, Field(ge=1, le=100000)] = None,
    max_total: Annotated[int | None, Field(ge=1, le=100000)] = None,
    min_rating: Annotated[float | None, Field(ge=0, le=5)] = None,
    max_eta: Annotated[int | None, Field(ge=1, le=240)] = None,
    max_spice: Annotated[int | None, Field(ge=1, le=5)] = None,
    limit: Annotated[int, Field(ge=1, le=30)] = 20,
) -> SearchOutput:
    """Search open restaurants and dishes in the authenticated user's city. Allergens and diet are always enforced."""
    with user_session() as (db, user):
        result = execute_tool(
            db,
            user,
            "search_restaurants",
            {
                "query": query,
                "cuisine": cuisine,
                "veg_only": veg_only,
                "jain_only": jain_only,
                "max_price": max_price if max_price is not None else (max_total if max_total is not None else user.budget),
                "min_rating": min_rating,
                "max_eta": max_eta,
                "max_spice": max_spice,
                "limit": limit,
            },
        )
        return SearchOutput(**result)


@mcp.tool()
def get_menu(
    restaurant_id: Annotated[str, Field(description="Dataset restaurant ID, for example R001.")],
) -> MenuOutput:
    """Get a restaurant menu filtered for the authenticated user's diet and allergens."""
    with user_session() as (db, user):
        return MenuOutput(**execute_tool(db, user, "get_menu", {"restaurant_id": restaurant_id}))


@mcp.tool()
def add_to_cart(
    dish_id: Annotated[str, Field(description="Dataset dish ID, for example D0001.")],
    quantity: Annotated[int, Field(ge=1, le=30)] = 1,
    max_total: Annotated[int | None, Field(ge=1, le=100000)] = None,
) -> CartOut:
    """Add an eligible dish to the user's single-restaurant cart; allergen, diet, restaurant, and budget checks run in code."""
    with user_session() as (db, user):
        return CartOut(**execute_tool(db, user, "add_to_cart", {"dish_id": dish_id, "quantity": quantity, "max_total": max_total}))


@mcp.tool()
def update_cart_item(
    dish_id: Annotated[str, Field(description="Dataset dish ID already in the cart.")],
    quantity: Annotated[int, Field(ge=1, le=30)],
) -> CartOut:
    """Set a cart item's quantity after checking the cart's saved total limit."""
    with user_session() as (db, user):
        return CartOut(**execute_tool(db, user, "update_cart_item", {"dish_id": dish_id, "quantity": quantity}))


@mcp.tool()
def remove_from_cart(
    dish_id: Annotated[str, Field(description="Dataset dish ID currently in the cart.")],
) -> CartOut:
    """Remove a dish from the user's cart."""
    with user_session() as (db, user):
        return CartOut(**execute_tool(db, user, "remove_from_cart", {"dish_id": dish_id}))


@mcp.tool()
def view_cart() -> CartOut:
    """View the authenticated user's current cart and subtotal."""
    with user_session() as (db, user):
        return CartOut(**execute_tool(db, user, "view_cart", {}))


@mcp.tool()
def preview_order(
    max_total: Annotated[int | None, Field(ge=1, le=100000)] = None,
) -> PreviewOutput:
    """Validate and preview the cart. Returns an expiring confirmation ID; it does not place an order."""
    with user_session() as (db, user):
        return PreviewOutput(**execute_tool(db, user, "preview_order", {"max_total": max_total}))


@mcp.tool()
def place_order(
    confirmation_id: Annotated[str, Field(description="Unexpired ID returned by preview_order.")],
    user_confirmed: bool = True,
    high_value_confirmed: bool = False,
) -> OrderOut:
    """Place only the exact previewed cart after explicit user consent; orders above ₹2,000 require a second consent."""
    with user_session() as (db, user):
        result = execute_tool(
            db,
            user,
            "place_order",
            {
                "confirmation_id": confirmation_id,
                "user_confirmed": user_confirmed,
                "high_value_confirmed": high_value_confirmed,
            },
        )
        return OrderOut(**result)


@mcp.tool()
def track_order(
    order_id: Annotated[str, Field(description="ID returned by place_order.")],
) -> OrderOut:
    """Get the current status of an order belonging to the authenticated user."""
    with user_session() as (db, user):
        return OrderOut(**execute_tool(db, user, "track_order", {"order_id": order_id}))


@mcp.tool()
def cancel_order(
    order_id: Annotated[str, Field(description="ID returned by place_order.")],
) -> OrderOut:
    """Cancel the authenticated user's order while it is still PLACED or ACCEPTED."""
    with user_session() as (db, user):
        return OrderOut(**execute_tool(db, user, "cancel_order", {"order_id": order_id}))


transport_security = TransportSecuritySettings(
    allowed_hosts=settings.mcp_hosts,
    allowed_origins=settings.mcp_origins,
)

