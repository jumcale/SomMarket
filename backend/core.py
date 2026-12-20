"""Shared infrastructure: db, money, auth, RBAC, audit, order state machine."""
import os
import uuid
import hashlib
import jwt
import bcrypt
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, List
from fastapi import HTTPException, Request, Depends
from motor.motor_asyncio import AsyncIOMotorClient

logger = logging.getLogger("somtech")

client = AsyncIOMotorClient(os.environ["MONGO_URL"])
db = client[os.environ["DB_NAME"]]

NO_ID = {"_id": 0}
JWT_ALG = "HS256"
CURRENCY = os.environ.get("STORE_CURRENCY", "USD")

ROLES = ["customer", "staff", "manager", "admin"]
ROLE_RANK = {"customer": 0, "staff": 1, "manager": 2, "admin": 3}


def env_flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def parse_cors_origins(raw: Optional[str]) -> tuple:
    """Return (origins, allow_credentials).

    Browsers reject credentialed requests to a wildcard origin, and Starlette
    works around that by echoing back whatever Origin was sent - which would let
    any website make authenticated calls with the user's cookies. A wildcard
    therefore disables credentials instead of silently allowing every site.
    """
    origins = [o.strip().rstrip("/") for o in (raw or "").split(",") if o.strip()]
    if not origins:
        origins = ["http://localhost:3000"]
    if "*" in origins:
        logger.warning("CORS_ORIGINS contains '*': credentials (auth cookies) are disabled. "
                       "List explicit origins in production.")
        return ["*"], False
    return origins, True


def hash_token(token: str) -> str:
    """One-way hash for single-use secrets stored in the DB (reset tokens)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:14]}"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def parse_dt(value) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


# ---------------------------------------------------------------- money (integer minor units)
def to_cents(amount: float) -> int:
    """Deterministic conversion of a decimal amount to integer minor units."""
    from decimal import Decimal, ROUND_HALF_UP
    return int((Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def pct(numerator: int, denominator: int) -> float:
    if not denominator:
        return 0.0
    return round(numerator / denominator * 100, 2)


# ---------------------------------------------------------------- passwords / tokens
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def get_jwt_secret() -> str:
    return os.environ["JWT_SECRET"]


def create_access_token(user_id: str, email: str) -> str:
    return jwt.encode(
        {"sub": user_id, "email": email, "type": "access",
         "exp": utcnow() + timedelta(minutes=60)},
        get_jwt_secret(), algorithm=JWT_ALG)


def create_refresh_token(user_id: str) -> str:
    return jwt.encode(
        {"sub": user_id, "type": "refresh", "exp": utcnow() + timedelta(days=7)},
        get_jwt_secret(), algorithm=JWT_ALG)


COOKIE = dict(httponly=True, secure=True, samesite="none", path="/")


def set_auth_cookies(response, access: str, refresh: str):
    response.set_cookie("access_token", access, max_age=3600, **COOKIE)
    response.set_cookie("refresh_token", refresh, max_age=604800, **COOKIE)


def clear_auth_cookies(response):
    for name in ("access_token", "refresh_token", "session_token"):
        response.delete_cookie(name, path="/")


# ---------------------------------------------------------------- current user
def _bearer(request: Request) -> Optional[str]:
    header = request.headers.get("Authorization", "")
    return header[7:] if header.startswith("Bearer ") else None


async def _user_from_jwt(token: str) -> Optional[dict]:
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        return None
    if payload.get("type") != "access":
        return None
    return await db.users.find_one({"id": payload["sub"]}, NO_ID)


async def _user_from_session(token: str) -> Optional[dict]:
    doc = await db.user_sessions.find_one({"session_token": token}, NO_ID)
    if not doc:
        return None
    if parse_dt(doc["expires_at"]) < utcnow():
        return None
    return await db.users.find_one({"id": doc["user_id"]}, NO_ID)


async def optional_user(request: Request) -> Optional[dict]:
    token = request.cookies.get("access_token")
    user = await _user_from_jwt(token) if token else None
    if not user:
        token = request.cookies.get("session_token")
        user = await _user_from_session(token) if token else None
    if not user:
        token = _bearer(request)
        if token:
            user = await _user_from_jwt(token) or await _user_from_session(token)
    if user:
        user.pop("password_hash", None)
    return user


async def current_user(request: Request) -> dict:
    user = await optional_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def require_role(minimum: str):
    async def dependency(user: dict = Depends(current_user)) -> dict:
        if ROLE_RANK.get(user.get("role", "customer"), 0) < ROLE_RANK[minimum]:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user
    return dependency


require_staff = require_role("staff")
require_manager = require_role("manager")
require_admin = require_role("admin")


# ---------------------------------------------------------------- audit log
async def audit(actor: dict, action: str, entity: str, entity_id: str, meta: dict = None):
    await db.audit_logs.insert_one({
        "id": new_id("aud"),
        "actor_id": actor.get("id") if actor else None,
        "actor_email": actor.get("email") if actor else "system",
        "action": action,
        "entity": entity,
        "entity_id": entity_id,
        "meta": meta or {},
        "created_at": iso(utcnow()),
    })


# ---------------------------------------------------------------- order state machine
ORDER_STATES = [
    "PENDING", "PAYMENT_PENDING", "PAID", "PROCESSING", "PACKED", "SHIPPED",
    "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED", "REFUND_PENDING", "REFUNDED", "FAILED",
]

TRANSITIONS = {
    "PENDING": ["PAYMENT_PENDING", "PAID", "PROCESSING", "CANCELLED", "FAILED"],
    "PAYMENT_PENDING": ["PAID", "CANCELLED", "FAILED"],
    "PAID": ["PROCESSING", "REFUND_PENDING", "CANCELLED"],
    "PROCESSING": ["PACKED", "CANCELLED", "REFUND_PENDING"],
    "PACKED": ["SHIPPED", "CANCELLED", "REFUND_PENDING"],
    "SHIPPED": ["OUT_FOR_DELIVERY", "DELIVERED", "REFUND_PENDING"],
    "OUT_FOR_DELIVERY": ["DELIVERED", "REFUND_PENDING"],
    "DELIVERED": ["REFUND_PENDING"],
    "REFUND_PENDING": ["REFUNDED", "DELIVERED"],
    "REFUNDED": [],
    "CANCELLED": [],
    "FAILED": ["PAYMENT_PENDING", "CANCELLED"],
}


def can_transition(source: str, target: str) -> bool:
    return target in TRANSITIONS.get(source, [])


async def transition_order(order: dict, target: str, actor: dict = None, note: str = "") -> dict:
    source = order["status"]
    if source == target:
        return order
    if not can_transition(source, target):
        raise HTTPException(status_code=409, detail=f"Illegal transition {source} -> {target}")
    now = iso(utcnow())
    await db.orders.update_one({"id": order["id"]},
                               {"$set": {"status": target, "updated_at": now}})
    await db.order_status_history.insert_one({
        "id": new_id("osh"), "order_id": order["id"], "from_status": source,
        "to_status": target, "note": note,
        "actor_email": (actor or {}).get("email", "system"), "created_at": now,
    })
    order["status"] = target
    logger.info("order %s %s -> %s", order["id"], source, target)
    return order


# ---------------------------------------------------------------- inventory (atomic, DB is source of truth)
RESERVATION_MINUTES = 10


async def reserve_stock(product_id: str, quantity: int) -> bool:
    """Atomic conditional update. Returns False when insufficient available stock."""
    result = await db.products.update_one(
        {"id": product_id, "available_quantity": {"$gte": quantity}},
        {"$inc": {"available_quantity": -quantity, "reserved_quantity": quantity}},
    )
    return result.modified_count == 1


async def release_stock(product_id: str, quantity: int):
    await db.products.update_one(
        {"id": product_id},
        {"$inc": {"available_quantity": quantity, "reserved_quantity": -quantity}},
    )


async def commit_stock(product_id: str, quantity: int):
    """Reserved units leave the warehouse: reduce physical stock + reservation."""
    await db.products.update_one(
        {"id": product_id},
        {"$inc": {"stock_quantity": -quantity, "reserved_quantity": -quantity}},
    )


async def record_movement(product_id: str, kind: str, quantity: int, ref: str = ""):
    await db.inventory_movements.insert_one({
        "id": new_id("mov"), "product_id": product_id, "type": kind,
        "quantity": quantity, "reference": ref, "created_at": iso(utcnow()),
    })


async def release_expired_reservations() -> int:
    now = utcnow()
    released = 0
    cursor = db.inventory_reservations.find({"status": "ACTIVE"}, NO_ID)
    async for res in cursor:
        if parse_dt(res["expires_at"]) > now:
            continue
        for line in res["items"]:
            await release_stock(line["product_id"], line["quantity"])
            await record_movement(line["product_id"], "RESERVATION_EXPIRED",
                                  line["quantity"], res["id"])
        await db.inventory_reservations.update_one(
            {"id": res["id"]}, {"$set": {"status": "EXPIRED", "updated_at": iso(now)}})
        order = await db.orders.find_one({"id": res.get("order_id")}, NO_ID)
        if order and order["status"] in ("PENDING", "PAYMENT_PENDING"):
            await transition_order(order, "CANCELLED", note="Reservation expired")
        released += 1
    return released


# ---------------------------------------------------------------- indexes
async def ensure_indexes():
    await db.users.create_index("email", unique=True)
    await db.users.create_index("id", unique=True)
    await db.user_sessions.create_index("session_token")
    await db.login_attempts.create_index("identifier")
    await db.password_reset_tokens.create_index("expires_at", expireAfterSeconds=0)
    await db.products.create_index("slug", unique=True)
    await db.products.create_index("sku", unique=True)
    await db.products.create_index([("name", "text"), ("description", "text"),
                                    ("brand", "text"), ("tags", "text")])
    await db.products.create_index([("category", 1), ("status", 1)])
    await db.orders.create_index("order_number", unique=True)
    await db.orders.create_index("customer_email")
    await db.carts.create_index("token", unique=True)
    await db.payment_events.create_index([("provider", 1), ("event_id", 1)], unique=True)
    await db.inventory_reservations.create_index("status")
    await db.product_events.create_index([("product_id", 1), ("type", 1)])
