"""SomTech - data-driven technology commerce platform API."""
import asyncio
import logging
import os
import uuid
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

from fastapi import FastAPI, APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

from core import (db, ensure_indexes, release_expired_reservations, iso, utcnow,
                  parse_cors_origins)
import routes_auth
import routes_shop
import routes_checkout
import routes_admin
from seed_data import seed_all

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("somtech")

app = FastAPI(title="SomTech Commerce API", version="1.0.0")
api = APIRouter(prefix="/api")


@api.get("/")
async def root():
    return {"service": "SomTech Commerce API", "status": "ok",
            "currency": os.environ.get("STORE_CURRENCY", "USD"),
            "country": os.environ.get("STORE_COUNTRY", "SO")}


@api.get("/health")
async def health():
    await db.command("ping")
    return {"status": "healthy", "time": iso(utcnow())}


@api.get("/settings")
async def settings():
    return {
        "store_name": "SomTech",
        "tagline": "Technology that works where you are.",
        "country": os.environ.get("STORE_COUNTRY", "SO"),
        "currency": os.environ.get("STORE_CURRENCY", "USD"),
        "languages": [{"code": "en", "label": "English"},
                      {"code": "so", "label": "Soomaali"}],
        "whatsapp": "+252634455566",
        "phone": "+252 63 445 5566",
        "email": "sales@somtech.so",
        "address": "Road No.1, Hargeisa, Somaliland",
        "free_shipping_threshold_cents": 7500,
        "reservation_minutes": 10,
    }


api.include_router(routes_auth.router)
api.include_router(routes_shop.router)
api.include_router(routes_checkout.router)
api.include_router(routes_admin.router)
app.include_router(api)

CORS_ORIGINS, CORS_CREDENTIALS = parse_cors_origins(os.environ.get("CORS_ORIGINS"))
app.add_middleware(
    CORSMiddleware,
    allow_credentials=CORS_CREDENTIALS,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Cart-Token"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", uuid.uuid4().hex[:12])
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


async def reservation_sweeper():
    while True:
        try:
            released = await release_expired_reservations()
            if released:
                logger.info("released %s expired reservation(s)", released)
        except Exception:
            logger.exception("reservation sweeper failed")
        await asyncio.sleep(60)


@app.on_event("startup")
async def startup():
    await ensure_indexes()
    await routes_auth.seed_admin()
    result = await seed_all()
    logger.info("catalogue seed: %s", result)
    asyncio.create_task(reservation_sweeper())


@app.on_event("shutdown")
async def shutdown():
    pass
