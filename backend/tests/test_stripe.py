"""Stripe card payments: SDK adapter, checkout, webhooks, status polling.

Network calls to Stripe are replaced; webhook signatures are generated with a real
HMAC so the official SDK's verification code is exercised.
"""
import hashlib
import hmac
import json
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

import core
import payments_stripe
import routes_checkout
from payments_stripe import CheckoutSession
from tests.test_api import ADDRESS, add_to_cart

WEBHOOK_SECRET = "whsec_test_secret"


@pytest.fixture
def stripe_env(monkeypatch):
    monkeypatch.setenv("STRIPE_API_KEY", "sk_test_dummy")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)


def sign(payload: bytes, secret: str = WEBHOOK_SECRET, timestamp: int = None) -> str:
    ts = timestamp or int(time.time())
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def event_payload(event_type, session_id, payment_status="paid", amount_total=1599,
                  currency="usd", event_id="evt_1") -> bytes:
    return json.dumps({
        "id": event_id, "object": "event", "type": event_type,
        "data": {"object": {
            "id": session_id, "object": "checkout.session", "status": "complete",
            "payment_status": payment_status, "amount_total": amount_total,
            "currency": currency, "payment_intent": "pi_123", "url": None}},
    }).encode()


# ------------------------------------------------------------------------------ adapter
class FakeSessions:
    def __init__(self):
        self.calls = []

    async def create_async(self, params=None, options=None):
        self.calls.append((params, options))
        return {"id": "cs_test_1", "url": "https://checkout.stripe.test/cs_test_1",
                "status": "open", "payment_status": "unpaid",
                "amount_total": params["line_items"][0]["price_data"]["unit_amount"],
                "currency": "usd", "payment_intent": None}


class TestAdapter:
    async def test_checkout_session_params(self, monkeypatch, stripe_env):
        sessions = FakeSessions()
        fake = SimpleNamespace(v1=SimpleNamespace(checkout=SimpleNamespace(sessions=sessions)))
        monkeypatch.setattr(payments_stripe, "get_client", lambda: fake)
        order = {"id": "ord_1", "order_number": "ST-2612-ABCDEFGH", "total_cents": 4599,
                 "customer_email": "buyer@test.example"}

        session = await payments_stripe.create_checkout_session(order, "https://shop.test/")

        params, options = sessions.calls[0]
        assert session.id == "cs_test_1"
        assert params["mode"] == "payment"
        assert params["line_items"][0]["price_data"]["unit_amount"] == 4599
        assert isinstance(params["line_items"][0]["price_data"]["unit_amount"], int)
        assert params["client_reference_id"] == "ST-2612-ABCDEFGH"
        assert params["metadata"] == {"order_number": "ST-2612-ABCDEFGH", "order_id": "ord_1"}
        assert params["success_url"].startswith("https://shop.test/order-confirmation?")
        assert "{CHECKOUT_SESSION_ID}" in params["success_url"]
        ttl = params["expires_at"] - int(core.utcnow().timestamp())
        assert 29 * 60 <= ttl <= 30 * 60
        assert options == {"idempotency_key": "checkout-ord_1"}

    def test_client_requires_key(self, monkeypatch):
        monkeypatch.delenv("STRIPE_API_KEY", raising=False)
        with pytest.raises(payments_stripe.StripeNotConfigured):
            payments_stripe.get_client()

    def test_parse_valid_webhook(self, stripe_env):
        payload = event_payload("checkout.session.completed", "cs_1")
        event = payments_stripe.parse_webhook(payload, sign(payload))
        assert (event.id, event.type) == ("evt_1", "checkout.session.completed")
        assert event.session.payment_status == "paid"
        assert event.session.amount_total == 1599
        assert event.session.payment_intent_id == "pi_123"

    @pytest.mark.parametrize("signature", [
        None, "t=1,v1=deadbeef", "garbage",
    ])
    def test_invalid_signature_rejected(self, stripe_env, signature):
        payload = event_payload("checkout.session.completed", "cs_1")
        with pytest.raises(payments_stripe.WebhookVerificationError):
            payments_stripe.parse_webhook(payload, signature)

    def test_wrong_secret_and_stale_timestamp_rejected(self, stripe_env):
        payload = event_payload("checkout.session.completed", "cs_1")
        with pytest.raises(payments_stripe.WebhookVerificationError):
            payments_stripe.parse_webhook(payload, sign(payload, secret="whsec_other"))
        with pytest.raises(payments_stripe.WebhookVerificationError):
            payments_stripe.parse_webhook(payload, sign(payload, timestamp=int(time.time()) - 3600))

    def test_tampered_payload_rejected(self, stripe_env):
        payload = event_payload("checkout.session.completed", "cs_1")
        header = sign(payload)
        tampered = payload.replace(b'"amount_total": 1599', b'"amount_total": 1')
        with pytest.raises(payments_stripe.WebhookVerificationError):
            payments_stripe.parse_webhook(tampered, header)

    def test_missing_webhook_secret(self, monkeypatch):
        monkeypatch.delenv("STRIPE_WEBHOOK_SECRET", raising=False)
        with pytest.raises(payments_stripe.StripeNotConfigured):
            payments_stripe.parse_webhook(b"{}", "t=1,v1=x")


# ------------------------------------------------------------------------------ routes
@pytest.fixture
def fake_stripe(monkeypatch, stripe_env):
    """Replace network calls; return a dict to control retrieve_checkout_session."""
    state = {"retrieved": None}

    async def create(order, origin_url):
        return CheckoutSession(id=f"cs_{order['order_number']}", url="https://checkout.test/x",
                               status="open", payment_status="unpaid",
                               amount_total=order["total_cents"], currency="usd",
                               payment_intent_id=None)

    async def retrieve(session_id):
        return state["retrieved"]

    monkeypatch.setattr(payments_stripe, "create_checkout_session", create)
    monkeypatch.setattr(payments_stripe, "retrieve_checkout_session", retrieve)
    return state


async def card_checkout(client):
    token = await add_to_cart(client, "prd_test1", 1)
    r = await client.post("/api/checkout", headers={"X-Cart-Token": token}, json={
        "email": "buyer@test.example", "address": ADDRESS, "shipping_method": "local_delivery",
        "payment_method": "card", "origin_url": "http://localhost:3000"})
    assert r.status_code == 200, r.text
    return r.json()


async def post_webhook(client, payload, signature=None):
    return await client.post("/api/webhook/stripe", content=payload,
                             headers={"Stripe-Signature": signature or sign(payload)})


async def stock(db):
    p = await db.products.find_one({"id": "prd_test1"})
    return p["stock_quantity"], p["reserved_quantity"], p["available_quantity"]


@pytest.mark.usefixtures("catalogue")
class TestCardAvailability:
    async def test_card_hidden_without_key(self, client, monkeypatch):
        monkeypatch.delenv("STRIPE_API_KEY", raising=False)
        methods = (await client.get("/api/payment-methods")).json()["methods"]
        assert "card" not in [m["code"] for m in methods]

    async def test_card_checkout_rejected_without_key(self, client, monkeypatch):
        monkeypatch.delenv("STRIPE_API_KEY", raising=False)
        token = await add_to_cart(client, "prd_test1", 1)
        r = await client.post("/api/checkout", headers={"X-Cart-Token": token}, json={
            "email": "b@test.example", "address": ADDRESS, "shipping_method": "local_delivery",
            "payment_method": "card", "origin_url": "http://localhost:3000"})
        assert r.status_code == 400

    async def test_card_listed_with_key(self, client, stripe_env):
        methods = (await client.get("/api/payment-methods")).json()["methods"]
        assert "card" in [m["code"] for m in methods]


@pytest.mark.usefixtures("catalogue")
class TestCardFlow:
    async def test_checkout_creates_session_and_long_reservation(self, client, db, fake_stripe):
        data = await card_checkout(client)
        order = data["order"]
        assert data["payment"]["next_action"] == "redirect_to_stripe"
        assert data["payment"]["checkout_url"] == "https://checkout.test/x"
        assert order["status"] == "PAYMENT_PENDING"
        txn = await db.payment_transactions.find_one({"order_id": order["id"]})
        assert txn["amount_cents"] == order["total_cents"]
        res = await db.inventory_reservations.find_one({"order_id": order["id"]})
        minutes = (core.parse_dt(res["expires_at"]) - core.utcnow()) / timedelta(minutes=1)
        assert minutes > payments_stripe.SESSION_TTL_MINUTES
        assert await stock(db) == (10, 1, 9)

    async def test_stripe_failure_releases_stock(self, client, db, monkeypatch, stripe_env):
        async def boom(order, origin_url):
            raise RuntimeError("stripe down")
        monkeypatch.setattr(payments_stripe, "create_checkout_session", boom)
        token = await add_to_cart(client, "prd_test1", 1)
        r = await client.post("/api/checkout", headers={"X-Cart-Token": token}, json={
            "email": "b@test.example", "address": ADDRESS, "shipping_method": "local_delivery",
            "payment_method": "card", "origin_url": "http://localhost:3000"})
        assert r.status_code == 502
        assert await stock(db) == (10, 0, 10)
        assert (await db.orders.find_one({}))["status"] == "FAILED"

    async def test_paid_webhook_confirms_order(self, client, db, fake_stripe):
        await core.ensure_indexes()
        order = (await card_checkout(client))["order"]
        sid = f"cs_{order['order_number']}"
        payload = event_payload("checkout.session.completed", sid,
                                amount_total=order["total_cents"])

        r = await post_webhook(client, payload)
        assert r.json() == {"status": "ok"}
        stored = await db.orders.find_one({"id": order["id"]})
        assert stored["status"] == "PAID"
        assert stored["payment_status"] == "paid"
        assert stored["payment_reference"] == "pi_123"
        assert await stock(db) == (9, 0, 9)

        again = await post_webhook(client, payload)
        assert again.json() == {"status": "duplicate_ignored"}
        assert await stock(db) == (9, 0, 9)

    async def test_amount_mismatch_is_not_accepted(self, client, db, fake_stripe):
        order = (await card_checkout(client))["order"]
        sid = f"cs_{order['order_number']}"
        await post_webhook(client, event_payload("checkout.session.completed", sid,
                                                 amount_total=1))
        assert (await db.orders.find_one({"id": order["id"]}))["status"] == "PAYMENT_PENDING"
        txn = await db.payment_transactions.find_one({"session_id": sid})
        assert txn["status"] == "amount_mismatch"

    async def test_unpaid_completion_does_not_confirm(self, client, db, fake_stripe):
        order = (await card_checkout(client))["order"]
        sid = f"cs_{order['order_number']}"
        await post_webhook(client, event_payload("checkout.session.completed", sid,
                                                 payment_status="unpaid",
                                                 amount_total=order["total_cents"]))
        assert (await db.orders.find_one({"id": order["id"]}))["status"] == "PAYMENT_PENDING"

    async def test_expired_session_fails_order(self, client, db, fake_stripe):
        order = (await card_checkout(client))["order"]
        sid = f"cs_{order['order_number']}"
        await post_webhook(client, event_payload("checkout.session.expired", sid,
                                                 payment_status="unpaid"))
        assert (await db.orders.find_one({"id": order["id"]}))["status"] == "FAILED"

    async def test_payment_after_cancellation_flags_refund(self, client, db, fake_stripe):
        order = (await card_checkout(client))["order"]
        await db.orders.update_one({"id": order["id"]}, {"$set": {"status": "CANCELLED"}})
        sid = f"cs_{order['order_number']}"
        await post_webhook(client, event_payload("checkout.session.completed", sid,
                                                 amount_total=order["total_cents"]))
        stored = await db.orders.find_one({"id": order["id"]})
        assert stored["status"] == "CANCELLED"
        assert stored["payment_status"] == "paid_requires_refund"
        assert await db.notifications.find_one({"template": "admin_refund_required"})

    async def test_bad_signature_is_400(self, client, fake_stripe):
        payload = event_payload("checkout.session.completed", "cs_x")
        r = await post_webhook(client, payload, signature="t=1,v1=bad")
        assert r.status_code == 400

    async def test_unconfigured_webhook_is_503(self, client, monkeypatch):
        monkeypatch.delenv("STRIPE_WEBHOOK_SECRET", raising=False)
        payload = event_payload("checkout.session.completed", "cs_x")
        assert (await post_webhook(client, payload)).status_code == 503

    async def test_status_polling_confirms_paid_session(self, client, db, fake_stripe):
        order = (await card_checkout(client))["order"]
        sid = f"cs_{order['order_number']}"
        fake_stripe["retrieved"] = CheckoutSession(
            id=sid, url=None, status="complete", payment_status="paid",
            amount_total=order["total_cents"], currency="usd", payment_intent_id="pi_9")
        r = await client.get(f"/api/payments/status/{sid}")
        assert r.json()["payment_status"] == "paid"
        assert (await db.orders.find_one({"id": order["id"]}))["status"] == "PAID"
