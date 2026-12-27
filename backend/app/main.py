from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import asyncio
import json
import logging
import secrets
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi import Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import commerce
from app.agent import respond_to_chat
from app.config import settings
from app.db import Base, SessionLocal, engine, get_db
from app.mcp_server import mcp, transport_security
from app.models import (
    ChatSession,
    Confirmation,
    Dish,
    GroupOrder,
    GroupOrderItem,
    Order,
    Restaurant,
    User,
    now_utc,
)
from app.rules import CITY_CENTERS, dish_eligibility, distance_km
from app.request_constraints import apply_chat_constraints
from app.schemas import (
    AddCartInput,
    AuthOut,
    ChatInput,
    LoginInput,
    PlaceOrderInput,
    PreviewInput,
    ProfileInput,
    ProfileUpdate,
    RestoreCartInput,
    SetQuantityInput,
    SignupInput,
    UserOut,
)
from app.security import create_access_token, decode_access_token, hash_password, verify_password
from app.seed import seed_database
from app.demo_accounts import seed_demo_accounts
from app.schema_migrations import migrate_catalogue_schema

MAX_TRANSCRIPTION_UPLOAD_BYTES = 25 * 1024 * 1024
AUDIO_MIME_TYPES = {
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".mp4": "audio/mp4",
    ".oga": "audio/ogg",
    ".ogg": "audio/ogg",
    ".wav": "audio/wav",
    ".webm": "audio/webm",
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.app_env.casefold() == "production" and (
        len(settings.app_secret_key) < 32 or settings.app_secret_key.casefold().startswith(("replace-", "your-"))
    ):
        raise RuntimeError("APP_SECRET_KEY must be changed before production startup.")
    migrate_catalogue_schema(engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db)
        if settings.demo_accounts_enabled:
            seed_demo_accounts(db)
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie API", version="1.0.0", lifespan=lifespan)
logger = logging.getLogger(__name__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Last-Event-ID"],
    expose_headers=["Content-Type"],
)


def _normalize_city(city: str) -> str:
    cities = {name.casefold(): name for name in CITY_CENTERS}
    normalized = cities.get(city.strip().casefold())
    if normalized is None:
        raise HTTPException(status_code=422, detail=f"Unsupported city. Choose one of: {', '.join(CITY_CENTERS)}.")
    return normalized


def _validate_delivery_point(city: str, latitude: float | None, longitude: float | None) -> None:
    if latitude is None and longitude is None:
        return
    if latitude is None or longitude is None:
        raise HTTPException(status_code=422, detail="latitude and longitude must be provided together.")
    if distance_km(CITY_CENTERS[city], (latitude, longitude)) > 60:
        raise HTTPException(status_code=422, detail=f"The selected pin is outside the {city} delivery area.")


@app.get("/api/location/config")
def location_config() -> dict[str, Any]:
    """The web key is restricted to approved website referrers in AWS."""
    key = settings.aws_location_web_api_key
    return {
        "available": bool(key),
        "region": settings.aws_region,
        "web_api_key": key,
        "cities": {city: {"latitude": point[0], "longitude": point[1]} for city, point in CITY_CENTERS.items()},
    }


def _user_payload(user: User) -> UserOut:
    return UserOut.model_validate(user)


def _make_auth_response(user: User) -> AuthOut:
    return AuthOut(access_token=create_access_token(user.id), user=_user_payload(user))


def require_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="A bearer access token is required.")
    token = authorization.removeprefix("Bearer ").strip()
    payload = decode_access_token(token)
    if payload is None:
        raise HTTPException(status_code=401, detail="The access token is invalid or expired.")
    user = db.get(User, payload["sub"])
    if user is None:
        raise HTTPException(status_code=401, detail="The token user no longer exists.")
    return user


def _user_chat(db: Session, user: User, session_id: str) -> ChatSession:
    chat = db.scalar(select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user.id))
    if chat is None:
        raise HTTPException(status_code=404, detail="Chat session not found.")
    return chat


def _chat_profile(user: User, chat: ChatSession) -> Any:
    return apply_chat_constraints(user, dict(chat.state or {}))


@app.get("/api/healthz")
def healthz(db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        db.execute(text("SELECT 1"))
        restaurant_count = db.scalar(select(func.count()).select_from(Restaurant)) or 0
        dish_count = db.scalar(select(func.count()).select_from(Dish)) or 0
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database is still starting or unavailable.") from exc
    if restaurant_count != 120 or dish_count != 3000:
        raise HTTPException(status_code=503, detail="Dataset seeding is incomplete.")
    return {"status": "ready", "service": "twiggy-genie", "restaurants": restaurant_count, "dishes": dish_count}


@app.post("/api/auth/signup", response_model=AuthOut, status_code=status.HTTP_201_CREATED)
def signup(body: SignupInput, db: Session = Depends(get_db)) -> AuthOut:
    if not body.address.strip():
        raise HTTPException(status_code=422, detail="A delivery address is required.")
    email = str(body.email).casefold()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    city = _normalize_city(body.city)
    _validate_delivery_point(city, body.latitude, body.longitude)
    user = User(
        email=email,
        name=body.name.strip(),
        password_hash=hash_password(body.password),
        city=city,
        diet=body.diet,
        allergens=sorted({item.strip().casefold().replace(" ", "_") for item in body.allergens if item.strip()}),
        budget=body.budget,
        address=body.address.strip(),
        latitude=body.latitude,
        longitude=body.longitude,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _make_auth_response(user)


@app.post("/api/auth/login", response_model=AuthOut)
def login(body: LoginInput, db: Session = Depends(get_db)) -> AuthOut:
    user = db.scalar(select(User).where(User.email == str(body.email).casefold()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    return _make_auth_response(user)


@app.post("/api/eval/token")
def create_eval_token(profile: ProfileInput, db: Session = Depends(get_db)) -> dict[str, str]:
    if not settings.eval_token_enabled:
        raise HTTPException(status_code=404, detail="Evaluation-token creation is disabled.")
    city = _normalize_city(profile.city)
    _validate_delivery_point(city, profile.latitude, profile.longitude)
    random_identity = uuid4().hex
    user = User(
        email=f"eval-{random_identity}@twiggy.invalid",
        name="Evaluation user",
        password_hash=hash_password(secrets.token_urlsafe(32)),
        city=city,
        diet=profile.diet,
        allergens=sorted({item.strip().casefold().replace(" ", "_") for item in profile.allergens if item.strip()}),
        budget=profile.budget,
        address=profile.address.strip() or f"{city} city center (evaluation address)",
        latitude=profile.latitude,
        longitude=profile.longitude,
    )
    db.add(user)
    db.commit()
    return {"token": create_access_token(user.id)}


@app.get("/api/me", response_model=UserOut)
def get_profile(user: User = Depends(require_user)) -> UserOut:
    return _user_payload(user)


@app.patch("/api/me", response_model=UserOut)
def update_profile(
    body: ProfileUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
) -> UserOut:
    updates = body.model_dump(exclude_unset=True)
    if ("latitude" in updates) != ("longitude" in updates):
        raise HTTPException(status_code=422, detail="latitude and longitude must be updated together.")
    if "city" in updates and updates["city"] is not None:
        updates["city"] = _normalize_city(updates["city"])
        if updates["city"] != user.city and "latitude" not in updates:
            updates["latitude"] = None
            updates["longitude"] = None
    _validate_delivery_point(
        updates.get("city") or user.city,
        updates.get("latitude", user.latitude),
        updates.get("longitude", user.longitude),
    )
    if "allergens" in updates and updates["allergens"] is not None:
        updates["allergens"] = sorted({item.strip().casefold().replace(" ", "_") for item in updates["allergens"] if item.strip()})
    for key, value in updates.items():
        setattr(user, key, value)
    db.commit()
    db.refresh(user)
    return _user_payload(user)


@app.get("/api/restaurants/search")
def restaurant_search(
    query: str = "",
    cuisine: str | None = None,
    veg_only: bool = False,
    jain_only: bool = False,
    max_price: int | None = Query(default=None, ge=1),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta: int | None = Query(default=None, ge=1),
    max_spice: int | None = Query(default=None, ge=1, le=5),
    open_only: bool = True,
    session_id: str | None = None,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    chat = _user_chat(db, user, session_id) if session_id else None
    effective_user = _chat_profile(user, chat) if chat else user
    chat_limit = (chat.state or {}).get("max_total") if chat else None
    price_limit = min(value for value in (max_price, chat_limit) if value is not None) if max_price is not None or chat_limit is not None else None
    return commerce.search_catalog(
        db,
        effective_user,
        query=query,
        cuisine=cuisine,
        veg_only=veg_only,
        jain_only=jain_only or effective_user.diet == "jain",
        max_price=price_limit,
        min_rating=min_rating,
        max_eta=max_eta,
        max_spice=max_spice,
        open_only=open_only,
    )


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(
    restaurant_id: str,
    session_id: str | None = None,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    chat = _user_chat(db, user, session_id) if session_id else None
    effective_user = _chat_profile(user, chat) if chat else user
    result = commerce.get_menu(db, effective_user, restaurant_id)
    chat_limit = (chat.state or {}).get("max_total") if chat else None
    if chat_limit is not None:
        result["dishes"] = [dish for dish in result["dishes"] if dish["price"] <= chat_limit]
        result["restaurant"]["eta_minutes"] = min((dish["eta_minutes"] for dish in result["dishes"]), default=None)
    return result


@app.get("/api/cart")
def view_cart(user: User = Depends(require_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    result = commerce.cart_payload(db, user)
    db.commit()
    return result


@app.post("/api/cart/items")
def add_cart_item(
    body: AddCartInput,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    chat = _user_chat(db, user, body.session_id) if body.session_id else None
    effective_user = _chat_profile(user, chat) if chat else user
    chat_limit = (chat.state or {}).get("max_total") if chat else None
    limit = min(value for value in (body.max_total, chat_limit) if value is not None) if body.max_total is not None or chat_limit is not None else None
    return commerce.add_to_cart(db, effective_user, body.dish_id, body.quantity, limit)


@app.post("/api/cart/restore")
def restore_cart(
    body: RestoreCartInput,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    chat = _user_chat(db, user, body.session_id) if body.session_id else None
    effective_user = _chat_profile(user, chat) if chat else user
    chat_limit = (chat.state or {}).get("max_total") if chat else None
    return commerce.restore_cart(
        db, effective_user, expected_revision=body.expected_revision,
        items=[item.model_dump() for item in body.items], max_total=chat_limit,
    )


@app.put("/api/cart/items/{dish_id}")
def set_cart_item(
    dish_id: str,
    body: SetQuantityInput,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    chat = _user_chat(db, user, body.session_id) if body.session_id else None
    effective_user = _chat_profile(user, chat) if chat else user
    return commerce.update_cart_item(db, effective_user, dish_id, body.quantity)


@app.delete("/api/cart/items/{dish_id}")
def delete_cart_item(
    dish_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.remove_from_cart(db, user, dish_id)


@app.post("/api/orders/preview")
def order_preview(
    body: PreviewInput,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    chat = _user_chat(db, user, body.session_id) if body.session_id else None
    effective_user = _chat_profile(user, chat) if chat else user
    chat_limit = (chat.state or {}).get("max_total") if chat else None
    limit = min(value for value in (body.max_total, chat_limit) if value is not None) if body.max_total is not None or chat_limit is not None else None
    preview = commerce.preview_order(db, effective_user, limit)
    if chat is not None:
        state = dict(chat.state or {})
        state["pending_confirmation_id"] = preview["confirmation_id"]
        state["pending_confirmation_total"] = preview["subtotal"]
        state["pending_high_value_confirmation"] = False
        chat.state = state
        db.commit()
    return preview


@app.get("/api/orders/preview/current")
def current_order_preview(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any] | None:
    confirmation = db.scalar(select(Confirmation).where(
        Confirmation.user_id == user.id, Confirmation.used_at.is_(None),
    ).order_by(Confirmation.created_at.desc()))
    if confirmation is None:
        return None
    for chat in db.scalars(select(ChatSession).where(ChatSession.user_id == user.id)):
        if (chat.state or {}).get("pending_confirmation_id") == confirmation.id:
            active = commerce.active_preview(db, _chat_profile(user, chat), confirmation.id)
            return {**active, "session_id": chat.id} if active is not None else None
    return commerce.active_preview(db, user, confirmation.id)


@app.post("/api/orders/place")
def order_place(
    body: PlaceOrderInput,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    chat = _user_chat(db, user, body.session_id) if body.session_id else None
    matching_chat = chat is not None and (chat.state or {}).get("pending_confirmation_id") == body.confirmation_id
    effective_user = _chat_profile(user, chat) if matching_chat else user
    order = commerce.place_order(
        db,
        effective_user,
        body.confirmation_id,
        user_confirmed=body.user_confirmed,
        high_value_confirmed=body.high_value_confirmed,
    )
    if matching_chat and chat is not None:
        messages = list(chat.messages or [])
        messages.extend([
            {"role": "user", "content": "Yes, place this order."},
            {"role": "assistant", "content": f"Order placed. Your order number is {order['id']}. Current status: {order['status']}."},
        ])
        chat.messages = messages[-40:]
        db.commit()
    return order


@app.get("/api/chat/sessions")
def list_chat_sessions(
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    chats = db.scalars(select(ChatSession).where(ChatSession.user_id == user.id).order_by(ChatSession.updated_at.desc()).limit(20))
    return [
        {
            "id": chat.id,
            "title": next((item.get("content", "")[:72] for item in (chat.messages or []) if item.get("role") == "user"), "New conversation"),
            "updated_at": chat.updated_at.isoformat(),
        }
        for chat in chats
    ]


@app.get("/api/chat/sessions/{session_id}")
def get_chat_session(
    session_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    chat = _user_chat(db, user, session_id)
    active = commerce.active_preview(db, _chat_profile(user, chat), (chat.state or {}).get("pending_confirmation_id"))
    return {
        "id": chat.id,
        "messages": [item for item in (chat.messages or []) if item.get("role") in {"user", "assistant"}],
        "preview": {**active, "session_id": chat.id} if active is not None else None,
        "updated_at": chat.updated_at.isoformat(),
    }


@app.get("/api/orders")
def orders(user: User = Depends(require_user), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return commerce.list_orders(db, user)


@app.get("/api/orders/{order_id}")
def track_order(
    order_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    order = commerce.get_order_for_user(db, user, order_id)
    return commerce.order_payload(db, user, order)


@app.post("/api/orders/{order_id}/cancel")
def cancel_order(
    order_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.cancel_order(db, user, order_id)


@app.get("/api/orders/{order_id}/events")
async def order_event_stream(
    order_id: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    order = commerce.get_order_for_user(db, user, order_id, advance=False)

    async def stream():
        last_status = None
        for _ in range(90):
            db.refresh(order)
            commerce.advance_order(db, order)
            db.refresh(order)
            if order.status != last_status:
                last_status = order.status
                event = {"order_id": order.id, "status": order.status, "updated_at": order.updated_at.isoformat()}
                yield f"event: order_status\ndata: {json.dumps(event)}\n\n"
            if order.status in {"DELIVERED", "CANCELLED"}:
                return
            yield ": keep-alive\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/chat")
async def chat(
    body: ChatInput,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return await respond_to_chat(db, user, message=body.message, session_id=body.session_id)


@app.post("/api/speech/transcribe")
async def transcribe_speech(
    file: UploadFile = File(...),
    user: User = Depends(require_user),
) -> dict[str, str]:
    try:
        filename = file.filename or ""
        extension = filename.rsplit(".", 1)[-1].casefold() if "." in filename else ""
        suffix = f".{extension}"
        content_type = AUDIO_MIME_TYPES.get(suffix)
        if content_type is None:
            raise HTTPException(status_code=415, detail="Unsupported audio format. Record audio as WebM, MP4, WAV, OGG, MP3, or FLAC.")
        if not settings.groq_api_key.strip() or settings.groq_api_key.casefold().startswith(("replace-", "your-")):
            raise HTTPException(status_code=503, detail="Speech transcription is not configured. Set GROQ_API_KEY on the backend.")

        audio_data = await file.read(MAX_TRANSCRIPTION_UPLOAD_BYTES + 1)
        if not audio_data:
            raise HTTPException(status_code=422, detail="The audio recording is empty.")
        if len(audio_data) > MAX_TRANSCRIPTION_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Audio recordings must be 25 MB or smaller.")

        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    f"{settings.groq_base_url.rstrip('/')}/audio/transcriptions",
                    headers={"Authorization": f"Bearer {settings.groq_api_key}"},
                    data={"model": settings.groq_transcription_model, "response_format": "json"},
                    files={"file": (f"recording{suffix}", audio_data, content_type)},
                )
                response.raise_for_status()
                transcript = response.json()["text"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            logger.exception("Groq speech transcription request failed.")
            raise HTTPException(status_code=502, detail="Speech transcription failed. Please try recording again.") from exc
        return {"text": transcript.strip()}
    finally:
        await file.close()


@app.post("/api/chat/stream")
async def chat_stream(
    body: ChatInput,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    async def stream():
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        async def emit_tool(tool: dict[str, Any]) -> None:
            await queue.put({"event": "tool", "data": tool})

        async def emit_delta(text_part: str) -> None:
            await queue.put({"event": "delta", "data": {"text": text_part}})

        async def emit_stage(label: str) -> None:
            await queue.put({"event": "stage", "data": {"label": label}})

        async def emit_session(session_id: str) -> None:
            await queue.put({"event": "session", "data": {"session_id": session_id}})

        task = asyncio.create_task(
            respond_to_chat(
                db,
                user,
                message=body.message,
                session_id=body.session_id,
                on_tool_call=emit_tool,
                on_delta=emit_delta,
                on_stage=emit_stage,
                on_session=emit_session,
            )
        )
        yield "event: thinking\ndata: {}\n\n"
        try:
            while not task.done():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.5)
                    yield f"event: {event['event']}\ndata: {json.dumps(event['data'], ensure_ascii=False, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
            while not queue.empty():
                event = queue.get_nowait()
                yield f"event: {event['event']}\ndata: {json.dumps(event['data'], ensure_ascii=False, default=str)}\n\n"
            result = await task
            reply = result.get("reply", "")
            result.pop("reply", None)
            yield f"event: done\ndata: {json.dumps({'reply': reply, **result}, ensure_ascii=False, default=str)}\n\n"
        except HTTPException as exc:
            yield f"event: error\ndata: {json.dumps({'status': exc.status_code, 'detail': exc.detail}, ensure_ascii=False)}\n\n"
        except Exception:
            logger.exception("Streaming Genie request failed.")
            yield f"event: error\ndata: {json.dumps({'status': 500, 'detail': 'Genie could not complete this request. Check the API logs and provider configuration.'})}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/groups")
def create_group_order(user: User = Depends(require_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    group = GroupOrder(
        token=secrets.token_urlsafe(24),
        owner_id=user.id,
        expires_at=now_utc() + timedelta(hours=12),
    )
    db.add(group)
    db.commit()
    return {"token": group.token, "expires_at": group.expires_at.isoformat(), "status": group.status}


def _active_group(db: Session, token: str) -> GroupOrder:
    group = db.scalar(select(GroupOrder).where(GroupOrder.token == token))
    if group is None:
        raise HTTPException(status_code=404, detail="Group link not found.")
    expiry = group.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if expiry <= now_utc() or group.status != "OPEN":
        raise HTTPException(status_code=410, detail="This group link has expired or is closed.")
    return group


@app.get("/api/groups/{token}")
def read_group(token: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    group = _active_group(db, token)
    items = list(db.scalars(select(GroupOrderItem).where(GroupOrderItem.group_id == group.id)))
    content = []
    for item in items:
        dish = db.get(Dish, item.dish_id)
        if dish:
            content.append({"participant_name": item.participant_name, "dish_id": dish.id, "name": dish.name, "quantity": item.quantity, "price": dish.price})
    return {"status": group.status, "items": content, "expires_at": group.expires_at.isoformat()}


@app.get("/api/groups/{token}/search")
def search_group_menu(
    token: str,
    query: str = "",
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    group = _active_group(db, token)
    owner = db.get(User, group.owner_id)
    if owner is None:
        raise HTTPException(status_code=404, detail="Group host account not found.")
    return commerce.search_catalog(db, owner, query=query, limit=12)


@app.post("/api/groups/{token}/items")
def add_group_item(
    token: str,
    body: AddCartInput,
    participant_name: str = Query(default="Guest", min_length=1, max_length=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    group = _active_group(db, token)
    owner = db.get(User, group.owner_id)
    dish = db.get(Dish, body.dish_id)
    restaurant = db.get(Restaurant, dish.restaurant_id) if dish else None
    if owner is None or dish is None or restaurant is None or restaurant.city != owner.city:
        raise HTTPException(status_code=404, detail="Dish is not available for this group order.")
    if not restaurant.is_open:
        raise HTTPException(status_code=409, detail="This restaurant is closed.")
    allowed, reason = dish_eligibility(dish, owner)
    if not allowed:
        raise HTTPException(status_code=422, detail=reason)
    if any(item.dish_id != dish.id for item in db.scalars(select(GroupOrderItem).where(GroupOrderItem.group_id == group.id))):
        existing_restaurant_ids = {
            existing.restaurant_id
            for existing in db.scalars(
                select(Dish).join(GroupOrderItem, GroupOrderItem.dish_id == Dish.id).where(GroupOrderItem.group_id == group.id)
            )
        }
        if existing_restaurant_ids and restaurant.id not in existing_restaurant_ids:
            raise HTTPException(status_code=409, detail="A group order can contain items from one restaurant.")
    line = GroupOrderItem(group_id=group.id, participant_name=participant_name.strip(), dish_id=dish.id, quantity=body.quantity)
    db.add(line)
    db.commit()
    return read_group(token, db)


@app.post("/api/groups/{token}/merge")
def merge_group_order(
    token: str,
    user: User = Depends(require_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    group = _active_group(db, token)
    if group.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Only the group host can merge the group cart.")
    items = list(db.scalars(select(GroupOrderItem).where(GroupOrderItem.group_id == group.id)))
    if not items:
        raise HTTPException(status_code=409, detail="The group cart is empty.")
    for item in items:
        commerce.add_to_cart(db, user, item.dish_id, item.quantity)
    group.status = "MERGED"
    db.commit()
    return commerce.cart_payload(db, user)


@app.get("/api/suggestions")
async def suggestions(user: User = Depends(require_user)) -> dict[str, Any]:
    local_now = datetime.now(ZoneInfo("Asia/Kolkata"))
    hour = local_now.hour
    if hour < 11:
        time_label, cuisines = "breakfast", ["South Indian", "Healthy"]
    elif hour < 16:
        time_label, cuisines = "lunch", ["North Indian", "South Indian"]
    elif hour < 22:
        time_label, cuisines = "dinner", ["Chinese", "North Indian"]
    else:
        time_label, cuisines = "late night", ["Fast Food", "Desserts"]
    latitude = user.latitude if user.latitude is not None else CITY_CENTERS.get(user.city, CITY_CENTERS["Bengaluru"])[0]
    longitude = user.longitude if user.longitude is not None else CITY_CENTERS.get(user.city, CITY_CENTERS["Bengaluru"])[1]
    weather = None
    try:
        async with httpx.AsyncClient(timeout=4) as client:
            response = await client.get(
                settings.weather_api_url,
                params={"latitude": latitude, "longitude": longitude, "current": "temperature_2m,precipitation"},
            )
            response.raise_for_status()
            weather = response.json().get("current")
    except httpx.RequestError:
        weather = None
    except httpx.HTTPStatusError:
        weather = None
    return {
        "time_of_day": time_label,
        "suggested_cuisines": cuisines,
        "weather": weather,
        "message": f"Suggestions for {time_label}" + (" based on current weather." if weather else "."),
    }


app.mount("/", mcp.streamable_http_app(transport_security=transport_security))

