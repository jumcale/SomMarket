"""Stock reservation, release, commit and expiry sweeping."""
import asyncio
from datetime import timedelta

import core
from core import commit_stock, release_stock, reserve_stock
from tests.conftest import make_product


async def stock(db, product_id="prd_test1"):
    p = await db.products.find_one({"id": product_id})
    return p["stock_quantity"], p["reserved_quantity"], p["available_quantity"]


async def test_reserve_moves_units_from_available_to_reserved(db):
    await db.products.insert_one(make_product())
    assert await reserve_stock("prd_test1", 3) is True
    assert await stock(db) == (10, 3, 7)


async def test_reserve_fails_without_side_effects_when_insufficient(db):
    await db.products.insert_one(make_product(available_quantity=2))
    assert await reserve_stock("prd_test1", 3) is False
    assert await stock(db) == (10, 0, 2)


async def test_concurrent_reservations_never_oversell(db):
    await db.products.insert_one(make_product(available_quantity=5))
    results = await asyncio.gather(*[reserve_stock("prd_test1", 1) for _ in range(12)])
    assert results.count(True) == 5
    assert await stock(db) == (10, 5, 0)


async def test_release_and_commit(db):
    await db.products.insert_one(make_product())
    await reserve_stock("prd_test1", 4)
    await release_stock("prd_test1", 1)
    assert await stock(db) == (10, 3, 7)
    await commit_stock("prd_test1", 3)
    assert await stock(db) == (7, 0, 7)


async def test_expired_reservations_are_released_and_orders_cancelled(db):
    await db.products.insert_one(make_product())
    await reserve_stock("prd_test1", 2)
    past = core.iso(core.utcnow() - timedelta(minutes=1))
    future = core.iso(core.utcnow() + timedelta(minutes=5))
    await db.orders.insert_many([{"id": "ord_old", "status": "PAYMENT_PENDING"},
                                 {"id": "ord_new", "status": "PAYMENT_PENDING"}])
    await db.inventory_reservations.insert_many([
        {"id": "res_old", "order_id": "ord_old", "status": "ACTIVE", "expires_at": past,
         "items": [{"product_id": "prd_test1", "quantity": 2}]},
        {"id": "res_new", "order_id": "ord_new", "status": "ACTIVE", "expires_at": future,
         "items": [{"product_id": "prd_test1", "quantity": 0}]},
    ])

    assert await core.release_expired_reservations() == 1

    assert await stock(db) == (10, 0, 10)
    assert (await db.inventory_reservations.find_one({"id": "res_old"}))["status"] == "EXPIRED"
    assert (await db.inventory_reservations.find_one({"id": "res_new"}))["status"] == "ACTIVE"
    assert (await db.orders.find_one({"id": "ord_old"}))["status"] == "CANCELLED"
    assert (await db.orders.find_one({"id": "ord_new"}))["status"] == "PAYMENT_PENDING"
    movement = await db.inventory_movements.find_one({"type": "RESERVATION_EXPIRED"})
    assert movement["quantity"] == 2
