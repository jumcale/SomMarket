"""Export a static snapshot of real API responses for the GitHub Pages preview.

The real FastAPI app runs in-process on an in-memory MongoDB (mongomock), seeds the
catalogue, then places SIMULATED orders through the real checkout and admin
endpoints so dashboards contain numbers computed by the real code. Every response
is written as JSON under frontend/public/demo/ and read by the frontend's demo mode.

    pip install -r backend/requirements-dev.txt
    python scripts/export_demo_data.py

Nothing here contacts a real database, Stripe or any external service.
"""
import asyncio
import json
import os
import random
import shutil
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "frontend" / "public" / "demo"
sys.path.insert(0, str(ROOT / "backend"))

os.environ.update({
    "MONGO_URL": "mongodb://unused", "DB_NAME": "demo",
    "JWT_SECRET": "demo-export-only-not-a-secret-0123456789",
    "ADMIN_EMAIL": "admin@demo.somtech.example", "ADMIN_PASSWORD": "demo-only-password",
})
for name in ("STRIPE_API_KEY", "STRIPE_WEBHOOK_SECRET", "SEED_DEMO_USERS"):
    os.environ.pop(name, None)

import logging  # noqa: E402

import httpx  # noqa: E402
from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import commerce, core, refunds, routes_admin, routes_auth  # noqa: E402,E401
import routes_checkout, routes_shop, seed_data, server  # noqa: E402,E401

ADDRESS = {"full_name": "", "phone": "+252634000000", "city": "Hargeisa",
           "region": "Maroodi Jeex", "country": "Somaliland", "line1": "Road No.1"}
CUSTOMERS = ["Amina Yusuf", "Mohamed Ali", "Hodan Farah", "Abdi Warsame", "Sahra Omar",
             "Liban Hassan", "Fadumo Jama", "Ahmed Nur", "Ifrah Aden", "Khadar Ismail",
             "Nimco Abdi", "Yusuf Dahir"]
SHIPPING = ["local_delivery", "local_delivery", "pickup", "domestic", "regional"]
PAYMENTS = ["cod", "cod", "mobile_money", "mobile_money", "bank_transfer"]


def write(path: str, data) -> None:
    target = OUT / f"{path}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=None, separators=(",", ":"), default=str))


async def ok(response: httpx.Response):
    if response.status_code >= 400:
        raise RuntimeError(f"{response.request.method} {response.request.url} -> "
                           f"{response.status_code}: {response.text}")
    return response.json()


async def simulate_orders(api, admin, db, products, rng):
    """Place orders through the real API, then move them through fulfilment."""
    for slug in rng.sample([p["slug"] for p in products], k=min(9, len(products))):
        for _ in range(rng.randint(3, 25)):  # product views feed conversion metrics
            await api.get(f"/products/{slug}")

    numbers = []
    for i in range(34):
        picks = rng.sample(products, k=rng.choice([1, 1, 2, 3]))
        token = None
        for p in picks:
            r = await api.post("/cart/items", json={"product_id": p["id"],
                                                    "quantity": rng.choice([1, 1, 2])},
                               headers={"X-Cart-Token": token} if token else {})
            if r.status_code == 200:
                token = r.headers["X-Cart-Token"]
        if not token:
            continue
        name = rng.choice(CUSTOMERS)
        email = name.lower().replace(" ", ".") + "@example.com"
        order = (await ok(await api.post("/checkout", headers={"X-Cart-Token": token}, json={
            "email": email, "address": {**ADDRESS, "full_name": name},
            "shipping_method": rng.choice(SHIPPING), "payment_method": rng.choice(PAYMENTS),
            "origin_url": "https://example.com"})))["order"]
        numbers.append(order["order_number"])

        # spread creation over the last 21 days so the charts have a shape
        created = core.iso(core.utcnow() - timedelta(days=rng.randint(0, 20),
                                                     hours=rng.randint(0, 23)))
        await db.orders.update_one({"id": order["id"]}, {"$set": {"created_at": created}})
        await db.order_status_history.update_many({"order_id": order["id"]},
                                                  {"$set": {"created_at": created}})

        roll = rng.random()
        path = f"/admin/orders/{order['order_number']}"
        if order["payment_method"] != "cod":
            if roll < 0.15:
                continue  # left awaiting manual payment verification
            await ok(await api.post(f"{path}/verify-payment", headers=admin,
                                    json={"reference": f"TX{rng.randint(10**6, 10**7)}"}))
            steps = ["PROCESSING", "PACKED", "SHIPPED", "DELIVERED"]
        else:
            steps = ["PROCESSING", "PACKED", "SHIPPED", "DELIVERED"]
        stop = rng.choice([1, 2, 3, 4, 4, 4])
        for status in steps[:stop]:
            await ok(await api.patch(f"{path}/status", headers=admin,
                                     json={"status": status, "note": "Simulated",
                                           "tracking_number": "SOM-TRK-%05d" % i
                                           if status == "SHIPPED" else None}))
        if stop == 4 and roll > 0.9:
            await ok(await api.post(f"{path}/refund", headers=admin,
                                    json={"reason": "Simulated return"}))
    return numbers


async def main():
    logging.getLogger("httpx").setLevel(logging.WARNING)
    rng = random.Random(7)
    db = AsyncMongoMockClient()["demo"]
    for module in (core, commerce, refunds, routes_auth, routes_shop, routes_checkout,
                   routes_admin, seed_data, server):
        module.db = db
    await routes_auth.seed_admin()
    await seed_data.seed_all()
    admin_user = await db.users.find_one({"role": "admin"})
    admin = {"Authorization": "Bearer " + core.create_access_token(admin_user["id"],
                                                                  admin_user["email"])}

    if OUT.exists():
        shutil.rmtree(OUT)
    transport = httpx.ASGITransport(app=server.app)
    async with httpx.AsyncClient(transport=transport,
                                 base_url="https://demo.local/api") as api:
        catalogue = (await ok(await api.get("/products", params={"limit": 60})))["items"]
        numbers = await simulate_orders(api, admin, db, catalogue, rng)

        write("settings", await ok(await api.get("/settings")))
        write("home", await ok(await api.get("/home")))
        write("categories", await ok(await api.get("/categories")))
        write("shipping-methods", await ok(await api.get("/shipping-methods")))
        write("payment-methods", await ok(await api.get("/payment-methods")))
        products = (await ok(await api.get("/products", params={"limit": 60})))["items"]
        write("products", products)
        for p in products:
            write(f"product/{p['slug']}", await ok(await api.get(f"/products/{p['slug']}")))

        for name in ("dashboard", "analytics", "profitability", "inventory", "alerts",
                     "rankings", "products"):
            write(f"admin/{name}", await ok(await api.get(f"/admin/{name}", headers=admin)))
        write("admin/orders", await ok(await api.get("/admin/orders", headers=admin)))
        for number in numbers:
            detail = await ok(await api.get(f"/admin/orders/{number}", headers=admin))
            detail["refunds"] = (await ok(await api.get(f"/admin/orders/{number}/refunds",
                                                        headers=admin)))["items"]
            write(f"admin/order/{number}", detail)

    write("meta", {"generated_at": core.iso(core.utcnow()), "orders_simulated": len(numbers),
                   "products": len(products),
                   "note": "Catalogue from seed data; orders are simulated for the preview."})
    print(f"wrote {sum(1 for _ in OUT.rglob('*.json'))} files to {OUT.relative_to(ROOT)} "
          f"({len(products)} products, {len(numbers)} simulated orders)")


if __name__ == "__main__":
    asyncio.run(main())
