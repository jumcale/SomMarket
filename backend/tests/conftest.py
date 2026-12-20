"""Shared fixtures.

The API modules bind `db` at import time (`from core import db`), so the fixture
swaps that name in every module for a fresh in-memory mongomock database per test.
mongomock does not reproduce real MongoDB concurrency; it verifies query logic.
"""
import os

os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ.setdefault("DB_NAME", "somtech_test")
os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production-0123456789")
os.environ.setdefault("ADMIN_EMAIL", "admin@test.example")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPass!2345")
os.environ.pop("CORS_ORIGINS", None)
os.environ.pop("SEED_DEMO_USERS", None)
os.environ.pop("DEV_LOG_RESET_LINKS", None)

import httpx  # noqa: E402
import pytest  # noqa: E402
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import commerce  # noqa: E402
import core  # noqa: E402
import routes_admin  # noqa: E402
import routes_auth  # noqa: E402
import routes_checkout  # noqa: E402
import refunds  # noqa: E402
import routes_shop  # noqa: E402
import seed_data  # noqa: E402
import server  # noqa: E402

DB_MODULES = (core, commerce, refunds, routes_auth, routes_shop, routes_checkout, routes_admin,
              seed_data, server)


@pytest.fixture
def db(monkeypatch):
    database = AsyncMongoMockClient()["somtech_test"]
    for module in DB_MODULES:
        monkeypatch.setattr(module, "db", database)
    return database


@pytest.fixture
async def client(db):
    # https base URL: auth cookies are set with Secure=True.
    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as c:
        yield c


def make_product(**overrides) -> dict:
    product = {
        "id": "prd_test1", "sku": "SKU-1", "name": "USB-C Cable", "slug": "usb-c-cable",
        "brand": "Acme", "category": "cables-adapters", "images": ["https://img/1.jpg"],
        "price_cents": 1299, "sale_price_cents": None, "landed_cost_cents": 500,
        "weight_g": 80, "stock_quantity": 10, "reserved_quantity": 0,
        "available_quantity": 10, "status": "published",
    }
    product.update(overrides)
    return product


@pytest.fixture
async def catalogue(db):
    await db.products.insert_many([
        make_product(),
        make_product(id="prd_test2", sku="SKU-2", name="Power Bank", slug="power-bank",
                     category="power-banks", price_cents=2999, landed_cost_cents=1400,
                     weight_g=300, stock_quantity=4, available_quantity=4),
    ])
    await db.shipping_methods.insert_one({
        "code": "local_delivery", "name": "Hargeisa delivery", "cost_cents": 300,
        "eta": "Same day", "active": True})
    return db
