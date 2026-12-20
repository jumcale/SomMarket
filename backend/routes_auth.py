"""Authentication: custom JWT email/password + Emergent-managed Google login."""
import os
import secrets
import logging
import requests
from datetime import timedelta
from typing import Optional
from fastapi import APIRouter, HTTPException, Request, Response, Depends
from pydantic import BaseModel, EmailStr, Field

from core import (db, NO_ID, new_id, iso, utcnow, parse_dt, hash_password,
                  verify_password, create_access_token, create_refresh_token,
                  set_auth_cookies, clear_auth_cookies, current_user, optional_user,
                  COOKIE, audit, require_admin, env_flag, hash_token)
import jwt
from core import get_jwt_secret, JWT_ALG

logger = logging.getLogger("somtech.auth")
router = APIRouter(prefix="/auth", tags=["auth"])

MAX_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
EMERGENT_SESSION_URL = "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data"


class RegisterBody(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    phone: Optional[str] = None


class LoginBody(BaseModel):
    email: EmailStr
    password: str


class ForgotBody(BaseModel):
    email: EmailStr


class ResetBody(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)


def public_user(user: dict) -> dict:
    return {k: v for k, v in user.items() if k not in ("password_hash",)}


async def _lockout_guard(identifier: str):
    doc = await db.login_attempts.find_one({"identifier": identifier}, NO_ID)
    if not doc:
        return
    if doc.get("locked_until") and parse_dt(doc["locked_until"]) > utcnow():
        raise HTTPException(status_code=429,
                            detail="Too many failed attempts. Try again in a few minutes.")


async def _record_failure(identifier: str):
    doc = await db.login_attempts.find_one({"identifier": identifier}, NO_ID)
    count = (doc.get("count", 0) if doc else 0) + 1
    update = {"identifier": identifier, "count": count, "updated_at": iso(utcnow())}
    if count >= MAX_ATTEMPTS:
        update["locked_until"] = iso(utcnow() + timedelta(minutes=LOCKOUT_MINUTES))
        update["count"] = 0
    await db.login_attempts.update_one({"identifier": identifier}, {"$set": update}, upsert=True)


@router.post("/register")
async def register(body: RegisterBody, response: Response):
    email = body.email.lower().strip()
    if await db.users.find_one({"email": email}):
        raise HTTPException(status_code=400, detail="An account with this email already exists")
    user = {
        "id": new_id("usr"), "name": body.name.strip(), "email": email,
        "phone": body.phone, "role": "customer", "auth_provider": "password",
        "password_hash": hash_password(body.password), "picture": None,
        "created_at": iso(utcnow()),
    }
    await db.users.insert_one(dict(user))
    set_auth_cookies(response, create_access_token(user["id"], email),
                     create_refresh_token(user["id"]))
    return public_user({k: v for k, v in user.items() if k != "password_hash"})


@router.post("/login")
async def login(body: LoginBody, request: Request, response: Response):
    email = body.email.lower().strip()
    identifier = f"{request.client.host if request.client else 'unknown'}:{email}"
    await _lockout_guard(identifier)
    user = await db.users.find_one({"email": email}, NO_ID)
    if not user or not user.get("password_hash") or not verify_password(
            body.password, user["password_hash"]):
        await _record_failure(identifier)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    await db.login_attempts.delete_one({"identifier": identifier})
    set_auth_cookies(response, create_access_token(user["id"], email),
                     create_refresh_token(user["id"]))
    return public_user(user)


@router.post("/session")
async def google_session(request: Request, response: Response):
    """Exchange an Emergent Google session_id for an app session cookie."""
    session_id = request.headers.get("X-Session-ID")
    if not session_id:
        body = await request.json()
        session_id = body.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="Missing session_id")
    try:
        upstream = requests.get(EMERGENT_SESSION_URL,
                                headers={"X-Session-ID": session_id}, timeout=15)
    except requests.RequestException:
        raise HTTPException(status_code=502, detail="Auth provider unreachable")
    if upstream.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    data = upstream.json()
    email = data["email"].lower()
    user = await db.users.find_one({"email": email}, NO_ID)
    if not user:
        user = {
            "id": new_id("usr"), "name": data.get("name") or email.split("@")[0],
            "email": email, "phone": None, "role": "customer",
            "auth_provider": "google", "picture": data.get("picture"),
            "created_at": iso(utcnow()),
        }
        await db.users.insert_one(dict(user))
    else:
        await db.users.update_one({"id": user["id"]}, {"$set": {
            "picture": data.get("picture") or user.get("picture"),
            "last_login_at": iso(utcnow())}})
    await db.user_sessions.insert_one({
        "id": new_id("ses"), "user_id": user["id"],
        "session_token": data["session_token"],
        "expires_at": iso(utcnow() + timedelta(days=7)),
        "created_at": iso(utcnow()),
    })
    response.set_cookie("session_token", data["session_token"], max_age=604800, **COOKIE)
    return public_user(user)


@router.post("/refresh")
async def refresh(request: Request, response: Response):
    token = request.cookies.get("refresh_token")
    if not token:
        raise HTTPException(status_code=401, detail="Missing refresh token")
    try:
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    if payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid token type")
    user = await db.users.find_one({"id": payload["sub"]}, NO_ID)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    response.set_cookie("access_token", create_access_token(user["id"], user["email"]),
                        max_age=3600, **COOKIE)
    return {"ok": True}


@router.get("/me")
async def me(user: dict = Depends(current_user)):
    return public_user(user)


@router.post("/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get("session_token")
    if token:
        await db.user_sessions.delete_many({"session_token": token})
    clear_auth_cookies(response)
    return {"ok": True}


@router.post("/forgot-password")
async def forgot_password(body: ForgotBody):
    user = await db.users.find_one({"email": body.email.lower()}, NO_ID)
    if user:
        token = secrets.token_urlsafe(32)
        # Only the hash is stored, so a DB leak does not expose usable reset links.
        await db.password_reset_tokens.insert_one({
            "id": new_id("prt"), "user_id": user["id"], "token_hash": hash_token(token),
            "used": False, "expires_at": utcnow() + timedelta(hours=1),
            "created_at": iso(utcnow())})
        await db.notifications.insert_one({
            "id": new_id("ntf"), "template": "password_reset", "to": user["email"],
            "status": "queued", "created_at": iso(utcnow())})
        # The raw token must never reach production logs: anyone with log access
        # could take over the account. Local development can opt in until an
        # email provider is wired to the "password_reset" notification.
        if env_flag("DEV_LOG_RESET_LINKS"):
            logger.warning("DEV ONLY reset link: /reset-password?token=%s", token)
        else:
            logger.info("Password reset requested for user %s", user["id"])
    return {"ok": True, "message": "If the account exists, a reset link has been sent."}


@router.post("/reset-password")
async def reset_password(body: ResetBody):
    token_hash = hash_token(body.token)
    doc = await db.password_reset_tokens.find_one({"token_hash": token_hash}, NO_ID)
    if not doc or doc.get("used"):
        raise HTTPException(status_code=400, detail="Invalid or used reset token")
    if parse_dt(doc["expires_at"]) < utcnow():
        raise HTTPException(status_code=400, detail="Reset token has expired")
    await db.users.update_one({"id": doc["user_id"]},
                             {"$set": {"password_hash": hash_password(body.password)}})
    await db.password_reset_tokens.update_one({"token_hash": token_hash},
                                             {"$set": {"used": True}})
    return {"ok": True}


class RoleBody(BaseModel):
    role: str


@router.patch("/users/{user_id}/role")
async def set_role(user_id: str, body: RoleBody, admin: dict = Depends(require_admin)):
    if body.role not in ("customer", "staff", "manager", "admin"):
        raise HTTPException(status_code=400, detail="Unknown role")
    result = await db.users.update_one({"id": user_id}, {"$set": {"role": body.role}})
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="User not found")
    await audit(admin, "role.update", "user", user_id, {"role": body.role})
    return {"ok": True}


async def seed_admin():
    email = os.environ["ADMIN_EMAIL"].lower()
    password = os.environ["ADMIN_PASSWORD"]
    existing = await db.users.find_one({"email": email}, NO_ID)
    if not existing:
        await db.users.insert_one({
            "id": new_id("usr"), "name": "Store Administrator", "email": email,
            "phone": "+252 63 000 0000", "role": "admin", "auth_provider": "password",
            "password_hash": hash_password(password), "picture": None,
            "created_at": iso(utcnow())})
    elif not verify_password(password, existing.get("password_hash") or ""):
        await db.users.update_one({"email": email},
                                 {"$set": {"password_hash": hash_password(password),
                                           "role": "admin"}})
    # Demo accounts have publicly known passwords: never create them unless
    # explicitly enabled (local development / preview environments only).
    if not env_flag("SEED_DEMO_USERS"):
        return
    for demo_email, name, role, pw in [
        ("manager@somtech.so", "Store Manager", "manager", "Manager@12345"),
        ("staff@somtech.so", "Fulfilment Staff", "staff", "Staff@12345"),
        ("customer@example.com", "Test Customer", "customer", "Customer@12345"),
    ]:
        if not await db.users.find_one({"email": demo_email}):
            await db.users.insert_one({
                "id": new_id("usr"), "name": name, "email": demo_email, "phone": None,
                "role": role, "auth_provider": "password",
                "password_hash": hash_password(pw), "picture": None,
                "created_at": iso(utcnow())})
