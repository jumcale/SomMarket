"""HTTP-level tests: auth, password reset, checkout and payment submission."""
import logging
import re

import pytest

import routes_auth
import routes_checkout

pytestmark = pytest.mark.usefixtures("db")

ADDRESS = {"full_name": "Amina Ali", "phone": "+252634000000", "city": "Hargeisa",
           "region": "Maroodi Jeex", "country": "Somaliland", "line1": "Road No.1, house 5"}


async def register(client, email="amina@test.example", password="Correct-Horse-9"):
    return await client.post("/api/auth/register",
                             json={"name": "Amina", "email": email, "password": password})


# ------------------------------------------------------------------------------ auth
class TestAuth:
    async def test_register_login_me(self, client):
        assert (await register(client)).status_code == 200
        client.cookies.clear()
        login = await client.post("/api/auth/login", json={
            "email": "amina@test.example", "password": "Correct-Horse-9"})
        assert login.status_code == 200
        assert "password_hash" not in login.json()
        me = await client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["email"] == "amina@test.example"

    async def test_me_requires_auth(self, client):
        assert (await client.get("/api/auth/me")).status_code == 401

    async def test_lockout_after_repeated_failures(self, client):
        await register(client)
        client.cookies.clear()
        for _ in range(routes_auth.MAX_ATTEMPTS):
            r = await client.post("/api/auth/login", json={
                "email": "amina@test.example", "password": "wrong-password"})
            assert r.status_code == 401
        r = await client.post("/api/auth/login", json={
            "email": "amina@test.example", "password": "Correct-Horse-9"})
        assert r.status_code == 429

    async def test_customer_cannot_reach_admin_routes(self, client):
        await register(client)
        assert (await client.get("/api/admin/dashboard")).status_code == 403


class TestPasswordReset:
    async def test_reset_flow_stores_hash_and_never_logs_token(self, client, db, monkeypatch,
                                                               caplog):
        await register(client)
        monkeypatch.setattr(routes_auth.secrets, "token_urlsafe", lambda n: "RAW-RESET-TOKEN")
        with caplog.at_level(logging.DEBUG):
            r = await client.post("/api/auth/forgot-password",
                                  json={"email": "amina@test.example"})
        assert r.status_code == 200
        assert "RAW-RESET-TOKEN" not in caplog.text

        stored = await db.password_reset_tokens.find_one({})
        assert "token" not in stored
        assert stored["token_hash"] != "RAW-RESET-TOKEN"
        assert await db.notifications.find_one({"template": "password_reset"})

        r = await client.post("/api/auth/reset-password",
                              json={"token": "RAW-RESET-TOKEN", "password": "New-Password-77"})
        assert r.status_code == 200
        again = await client.post("/api/auth/reset-password",
                                  json={"token": "RAW-RESET-TOKEN", "password": "Other-Pass-88"})
        assert again.status_code == 400

        client.cookies.clear()
        login = await client.post("/api/auth/login", json={
            "email": "amina@test.example", "password": "New-Password-77"})
        assert login.status_code == 200

    async def test_unknown_email_gives_same_answer(self, client, db):
        r = await client.post("/api/auth/forgot-password", json={"email": "nobody@test.example"})
        assert r.status_code == 200
        assert await db.password_reset_tokens.count_documents({}) == 0

    async def test_dev_flag_logs_link(self, client, monkeypatch, caplog):
        await register(client)
        monkeypatch.setenv("DEV_LOG_RESET_LINKS", "true")
        monkeypatch.setattr(routes_auth.secrets, "token_urlsafe", lambda n: "DEV-TOKEN")
        with caplog.at_level(logging.WARNING):
            await client.post("/api/auth/forgot-password", json={"email": "amina@test.example"})
        assert "DEV-TOKEN" in caplog.text


class TestAdminSeeding:
    async def test_demo_accounts_not_seeded_by_default(self, db):
        await routes_auth.seed_admin()
        emails = {u["email"] async for u in db.users.find({})}
        assert emails == {"admin@test.example"}

    async def test_demo_accounts_seeded_when_enabled(self, db, monkeypatch):
        monkeypatch.setenv("SEED_DEMO_USERS", "true")
        await routes_auth.seed_admin()
        assert await db.users.count_documents({}) == 4


class TestCors:
    async def test_unknown_origin_is_not_allowed(self, client):
        r = await client.options("/api/settings", headers={
            "Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
        assert r.headers.get("access-control-allow-origin") != "https://evil.example"

    async def test_local_frontend_is_allowed_with_credentials(self, client):
        r = await client.options("/api/settings", headers={
            "Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
        assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
        assert r.headers["access-control-allow-credentials"] == "true"


# ------------------------------------------------------------------------------ checkout
async def add_to_cart(client, product_id, quantity, token=None):
    headers = {"X-Cart-Token": token} if token else {}
    r = await client.post("/api/cart/items", headers=headers,
                          json={"product_id": product_id, "quantity": quantity})
    assert r.status_code == 200, r.text
    return r.headers["X-Cart-Token"]


async def checkout(client, token, payment_method="cod", email="buyer@test.example"):
    return await client.post("/api/checkout", headers={"X-Cart-Token": token}, json={
        "email": email, "address": ADDRESS, "shipping_method": "local_delivery",
        "payment_method": payment_method, "origin_url": "http://localhost:3000"})


async def product(db, product_id):
    return await db.products.find_one({"id": product_id}, {"_id": 0})


@pytest.mark.usefixtures("catalogue")
class TestCheckout:
    async def test_cod_checkout_commits_stock(self, client, db):
        token = await add_to_cart(client, "prd_test1", 2)
        r = await checkout(client, token)
        assert r.status_code == 200, r.text
        order = r.json()["order"]
        assert re.fullmatch(r"ST-\d{4}-[A-HJ-NP-Z2-9]{8}", order["order_number"])
        assert order["subtotal_cents"] == 2 * 1299
        assert order["total_cents"] == 2 * 1299 + 300
        assert "internal_economics" not in order
        p = await product(db, "prd_test1")
        assert (p["stock_quantity"], p["reserved_quantity"], p["available_quantity"]) == (8, 0, 8)

    async def test_order_numbers_are_unique(self, client):
        numbers = set()
        for _ in range(3):
            token = await add_to_cart(client, "prd_test1", 1)
            numbers.add((await checkout(client, token)).json()["order"]["order_number"])
        assert len(numbers) == 3

    async def test_mobile_money_keeps_stock_reserved(self, client, db):
        token = await add_to_cart(client, "prd_test1", 3)
        r = await checkout(client, token, payment_method="mobile_money")
        assert r.status_code == 200
        assert r.json()["order"]["status"] == "PAYMENT_PENDING"
        p = await product(db, "prd_test1")
        assert (p["stock_quantity"], p["reserved_quantity"], p["available_quantity"]) == (10, 3, 7)

    async def test_failed_reservation_rolls_back_earlier_lines(self, client, db, monkeypatch):
        token = await add_to_cart(client, "prd_test1", 2)
        await add_to_cart(client, "prd_test2", 1, token)
        real_reserve = routes_checkout.reserve_stock

        async def sold_out_power_bank(product_id, quantity):
            if product_id == "prd_test2":
                return False
            return await real_reserve(product_id, quantity)

        monkeypatch.setattr(routes_checkout, "reserve_stock", sold_out_power_bank)
        r = await checkout(client, token)
        assert r.status_code == 409
        p = await product(db, "prd_test1")
        assert (p["reserved_quantity"], p["available_quantity"]) == (0, 10)
        assert await db.orders.count_documents({}) == 0

    async def test_unknown_payment_method_rejected(self, client):
        token = await add_to_cart(client, "prd_test1", 1)
        assert (await checkout(client, token, payment_method="bitcoin")).status_code == 400

    async def test_cannot_add_more_than_available(self, client):
        r = await client.post("/api/cart/items", json={"product_id": "prd_test2", "quantity": 5})
        assert r.status_code == 409


@pytest.mark.usefixtures("catalogue")
class TestMobileMoneySubmission:
    async def place_order(self, client):
        token = await add_to_cart(client, "prd_test1", 1)
        r = await checkout(client, token, payment_method="mobile_money")
        return r.json()["order"]["order_number"]

    async def submit(self, client, number, email):
        return await client.post("/api/payments/mobile-money/submit", json={
            "order_number": number, "email": email, "transaction_reference": "ZAAD-123456"})

    async def test_requires_matching_email(self, client, db):
        number = await self.place_order(client)
        assert (await self.submit(client, number, "attacker@test.example")).status_code == 404
        assert (await db.orders.find_one({"order_number": number})).get("payment_reference") \
            is None

    async def test_owner_can_submit_reference(self, client, db):
        number = await self.place_order(client)
        r = await self.submit(client, number.lower(), "BUYER@test.example")
        assert r.status_code == 200
        order = await db.orders.find_one({"order_number": number})
        assert order["payment_reference"] == "ZAAD-123456"
        assert order["payment_status"] == "awaiting_verification"

    async def test_rejected_once_paid(self, client, db):
        number = await self.place_order(client)
        await db.orders.update_one({"order_number": number},
                                   {"$set": {"payment_status": "paid", "status": "PAID"}})
        assert (await self.submit(client, number, "buyer@test.example")).status_code == 409


INTERNAL_FIELDS = {"supplier_cost_cents", "landed_cost_cents", "opportunity_score",
                   "revenue_cents", "units_sold", "views", "cart_adds",
                   "competitor_price_cents", "stock_quantity", "reserved_quantity",
                   "reorder_point", "signals"}


@pytest.mark.usefixtures("catalogue")
class TestPublicCatalogue:
    async def test_listing_hides_internal_fields(self, client, db):
        await db.products.update_many({}, {"$set": {
            "revenue_cents": 5000, "units_sold": 3, "competitor_price_cents": 1500,
            "reorder_point": 4, "signals": {"demand": 7}, "opportunity_score": 80}})
        items = (await client.get("/api/products")).json()["items"]
        assert items
        for item in items:
            assert not INTERNAL_FIELDS & set(item), INTERNAL_FIELDS & set(item)
            assert "available_quantity" in item and "price_cents" in item

    async def test_detail_hides_internal_fields(self, client):
        data = (await client.get("/api/products/usb-c-cable")).json()
        assert not INTERNAL_FIELDS & set(data["product"])
