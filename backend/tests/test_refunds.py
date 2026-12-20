"""Admin refunds: Stripe card refunds, manual refunds, partials, webhooks, concurrency."""
import asyncio
import json
from types import SimpleNamespace

import pytest

import core
import payments_stripe
from payments_stripe import CheckoutSession, RefundResult
from tests.test_stripe import WEBHOOK_SECRET, sign  # noqa: F401  (stripe_env fixture below)

TOTAL = 2898  # 2 x 1299 + 300 shipping


@pytest.fixture
def stripe_env(monkeypatch):
    monkeypatch.setenv("STRIPE_API_KEY", "sk_test_dummy")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)


@pytest.fixture
def fake_refunds(monkeypatch, stripe_env):
    """Records create_refund calls; `next` controls the Stripe response."""
    state = SimpleNamespace(calls=[], status="succeeded", error=None, session_pi="pi_from_session")

    async def create_refund(payment_intent_id, amount_cents, idempotency_key, metadata):
        state.calls.append(dict(pi=payment_intent_id, amount=amount_cents,
                                key=idempotency_key, metadata=metadata))
        if state.error:
            raise state.error
        return RefundResult(id=f"re_{len(state.calls)}", status=state.status,
                            amount=amount_cents, currency="usd", payment_intent_id=payment_intent_id,
                            failure_reason="insufficient_funds" if state.status == "failed" else None,
                            metadata_refund_id=metadata["refund_id"])

    async def retrieve(session_id):
        return CheckoutSession(id=session_id, url=None, status="complete", payment_status="paid",
                               amount_total=TOTAL, currency="usd",
                               payment_intent_id=state.session_pi)

    monkeypatch.setattr(payments_stripe, "create_refund", create_refund)
    monkeypatch.setattr(payments_stripe, "retrieve_checkout_session", retrieve)
    return state


async def make_order(db, number="ST-2612-AAAAAAAA", method="card", status="DELIVERED",
                     payment_status="paid", payment_intent="pi_123"):
    order_id = f"ord_{number[-8:]}"
    await db.orders.insert_one({
        "id": order_id, "order_number": number, "customer_email": "buyer@test.example",
        "items": [{"product_id": "prd_test1", "quantity": 2, "line_total_cents": 2598}],
        "subtotal_cents": 2598, "shipping_cents": 300, "total_cents": TOTAL,
        "payment_fee_cents": 0, "discount_cents": 0, "payment_method": method,
        "payment_status": payment_status, "status": status, "created_at": core.iso(core.utcnow())})
    if method == "card":
        await db.payment_transactions.insert_one({
            "id": f"ptx_{order_id}", "order_id": order_id, "session_id": f"cs_{order_id}",
            "payment_status": "paid", "payment_intent_id": payment_intent,
            "amount_cents": TOTAL, "currency": "usd"})
    return order_id


@pytest.fixture
async def manager(db):
    await db.users.insert_one({"id": "usr_mgr", "email": "mgr@test.example", "role": "manager"})
    return {"Authorization": f"Bearer {core.create_access_token('usr_mgr', 'mgr@test.example')}"}


async def refund(client, headers, number="ST-2612-AAAAAAAA", **body):
    body.setdefault("reason", "Customer returned item")
    return await client.post(f"/api/admin/orders/{number}/refund", json=body, headers=headers)


async def order_of(db, order_id="ord_AAAAAAAA"):
    return await db.orders.find_one({"id": order_id}, {"_id": 0})


async def stock(db):
    return (await db.products.find_one({"id": "prd_test1"}))["stock_quantity"]


pytestmark = pytest.mark.usefixtures("catalogue")


# ------------------------------------------------------------------------------ adapter
async def test_adapter_create_refund_params(monkeypatch, stripe_env):
    calls = []

    async def create_async(params=None, options=None):
        calls.append((params, options))
        return {"id": "re_1", "status": "succeeded", "amount": params["amount"],
                "currency": "usd", "payment_intent": "pi_1", "metadata": params["metadata"]}

    fake = SimpleNamespace(v1=SimpleNamespace(refunds=SimpleNamespace(create_async=create_async)))
    monkeypatch.setattr(payments_stripe, "get_client", lambda: fake)
    result = await payments_stripe.create_refund("pi_1", 1500, "key-1", {"refund_id": "ref_1"})
    params, options = calls[0]
    assert params == {"payment_intent": "pi_1", "amount": 1500,
                      "reason": "requested_by_customer", "metadata": {"refund_id": "ref_1"}}
    assert options == {"idempotency_key": "key-1"}
    assert (result.id, result.status, result.metadata_refund_id) == ("re_1", "succeeded", "ref_1")


# ------------------------------------------------------------------------------ card
class TestCardRefunds:
    async def test_full_refund_through_stripe(self, client, db, manager, fake_refunds):
        await make_order(db)
        r = await refund(client, manager)
        assert r.status_code == 200, r.text
        call = fake_refunds.calls[0]
        assert (call["pi"], call["amount"]) == ("pi_123", TOTAL)
        assert call["key"] == f"refund-ord_AAAAAAAA-0-{TOTAL}"
        record = await db.refunds.find_one({})
        assert call["metadata"]["refund_id"] == record["id"]
        assert (record["status"], record["stripe_refund_id"]) == ("succeeded", "re_1")
        order = await order_of(db)
        assert (order["status"], order["payment_status"]) == ("REFUNDED", "refunded")
        assert order["refunded_cents"] == order["refund_settled_cents"] == TOTAL
        assert await stock(db) == 12  # 2 units returned by default on full refund

    async def test_partial_refunds_then_balance(self, client, db, manager, fake_refunds):
        await make_order(db)
        r = await refund(client, manager, amount=5.00)
        assert r.status_code == 200
        order = await order_of(db)
        assert (order["status"], order["payment_status"]) == ("DELIVERED", "partially_refunded")
        assert order["refunded_cents"] == 500
        assert await stock(db) == 10  # no restock on partial

        assert (await refund(client, manager, amount=30.00)).status_code == 400  # > balance
        r = await refund(client, manager)  # remaining balance
        assert r.status_code == 200
        assert fake_refunds.calls[1]["amount"] == TOTAL - 500
        order = await order_of(db)
        assert (order["status"], order["payment_status"]) == ("REFUNDED", "refunded")
        assert (await refund(client, manager)).status_code == 409  # nothing left

    async def test_partial_with_restock_rejected(self, client, db, manager, fake_refunds):
        await make_order(db)
        r = await refund(client, manager, amount=5, restock=True)
        assert r.status_code == 400
        assert fake_refunds.calls == []

    async def test_amount_uses_exact_cents(self, client, db, manager, fake_refunds):
        await make_order(db)
        await refund(client, manager, amount=10.07)
        assert fake_refunds.calls[0]["amount"] == 1007

    async def test_stripe_error_releases_reservation(self, client, db, manager, fake_refunds):
        await make_order(db)
        fake_refunds.error = RuntimeError("card network down")
        r = await refund(client, manager)
        assert r.status_code == 502
        order = await order_of(db)
        assert order["refunded_cents"] == 0
        assert (order["status"], order["payment_status"]) == ("DELIVERED", "paid")
        assert (await db.refunds.find_one({}))["status"] == "failed"
        assert await stock(db) == 10
        fake_refunds.error = None
        assert (await refund(client, manager)).status_code == 200  # can retry

    async def test_immediate_stripe_failure(self, client, db, manager, fake_refunds):
        await make_order(db)
        fake_refunds.status = "failed"
        r = await refund(client, manager)
        assert r.status_code == 502
        order = await order_of(db)
        assert (order["refunded_cents"], order["payment_status"]) == (0, "paid")

    async def test_unconfigured_stripe(self, client, db, manager, monkeypatch):
        monkeypatch.delenv("STRIPE_API_KEY", raising=False)
        await make_order(db)
        r = await refund(client, manager)
        assert r.status_code == 503
        assert (await order_of(db))["refunded_cents"] == 0

    async def test_legacy_transaction_resolves_payment_intent(self, client, db, manager,
                                                              fake_refunds):
        await make_order(db, payment_intent=None)
        assert (await refund(client, manager)).status_code == 200
        assert fake_refunds.calls[0]["pi"] == "pi_from_session"

    async def test_double_submit_refunds_once(self, client, db, manager, fake_refunds):
        await make_order(db)
        results = await asyncio.gather(refund(client, manager), refund(client, manager))
        assert sorted(r.status_code for r in results) == [200, 409]
        assert len(fake_refunds.calls) == 1
        assert (await order_of(db))["refunded_cents"] == TOTAL

    async def test_competing_refund_between_read_and_reserve(self, client, db, manager,
                                                            fake_refunds, monkeypatch):
        """Deterministic version of the race: another request reserves the balance after
        this one read the order but before it reserves. The atomic reservation must
        refuse to over-refund."""
        import refunds
        await make_order(db)

        class RacingOrders:
            def __init__(self, real):
                self._real, self._raced = real, False

            def __getattr__(self, name):
                return getattr(self._real, name)

            async def update_one(self, query, update, *args, **kwargs):
                if "$or" in query and not self._raced:  # the reservation query
                    self._raced = True
                    await self._real.update_one({"id": query["id"]},
                                                {"$inc": {"refunded_cents": TOTAL}})
                return await self._real.update_one(query, update, *args, **kwargs)

        class RacingDb:
            def __init__(self, real):
                self._real, self.orders = real, RacingOrders(real.orders)

            def __getattr__(self, name):
                return getattr(self._real, name)

        monkeypatch.setattr(refunds, "db", RacingDb(db))
        r = await refund(client, manager)
        assert r.status_code == 409
        assert fake_refunds.calls == []
        assert (await order_of(db))["refunded_cents"] == TOTAL  # only the competitor's

    async def test_packed_order_can_be_refunded(self, client, db, manager, fake_refunds):
        await make_order(db, status="PACKED")
        assert (await refund(client, manager)).status_code == 200
        assert (await order_of(db))["status"] == "REFUNDED"

    async def test_payment_after_cancellation(self, client, db, manager, fake_refunds):
        await make_order(db, status="CANCELLED", payment_status="paid_requires_refund")
        assert (await refund(client, manager, restock=True)).status_code == 400
        r = await refund(client, manager)
        assert r.status_code == 200
        order = await order_of(db)
        assert (order["status"], order["payment_status"]) == ("CANCELLED", "refunded")
        assert await stock(db) == 10  # stock was never committed


# ------------------------------------------------------------------------------ webhooks
def refund_event(refund_id, status, amount=TOTAL, event_id="evt_r1", failure=None,
                 event_type="refund.updated"):
    return json.dumps({"id": event_id, "object": "event", "type": event_type, "data": {"object": {
        "id": "re_1", "object": "refund", "status": status, "amount": amount, "currency": "usd",
        "payment_intent": "pi_123", "failure_reason": failure,
        "metadata": {"refund_id": refund_id}}}}).encode()


async def webhook(client, payload):
    return await client.post("/api/webhook/stripe", content=payload,
                             headers={"Stripe-Signature": sign(payload)})


class TestAsyncRefunds:
    async def test_pending_then_succeeded_via_webhook(self, client, db, manager, fake_refunds):
        await core.ensure_indexes()
        await make_order(db)
        fake_refunds.status = "pending"
        assert (await refund(client, manager)).status_code == 200
        order = await order_of(db)
        assert (order["status"], order["payment_status"]) == ("REFUND_PENDING", "refund_pending")
        assert order["refunded_cents"] == TOTAL and order["refund_settled_cents"] == 0

        record = await db.refunds.find_one({})
        assert (await webhook(client, refund_event(record["id"], "succeeded"))).status_code == 200
        order = await order_of(db)
        assert (order["status"], order["payment_status"]) == ("REFUNDED", "refunded")
        assert order["refund_settled_cents"] == TOTAL

    async def test_pending_then_failed_via_webhook(self, client, db, manager, fake_refunds):
        await make_order(db)
        fake_refunds.status = "pending"
        await refund(client, manager, amount=10)
        record = await db.refunds.find_one({})
        await webhook(client, refund_event(record["id"], "failed", amount=1000,
                                           failure="expired_or_canceled_card",
                                           event_type="refund.failed"))
        order = await order_of(db)
        assert (order["refunded_cents"], order["payment_status"]) == (0, "paid")
        stored = await db.refunds.find_one({})
        assert (stored["status"], stored["failure_reason"]) == ("failed",
                                                                "expired_or_canceled_card")
        assert await db.notifications.find_one({"template": "admin_refund_failed"})
        # a replayed failure does not release the amount twice
        await webhook(client, refund_event(record["id"], "failed", amount=1000, event_id="evt_r2"))
        assert (await order_of(db))["refunded_cents"] == 0

    async def test_late_success_after_local_failure_recommits(self, client, db, manager,
                                                              fake_refunds):
        """Timeout locally, but Stripe actually refunded: the webhook re-counts it."""
        await make_order(db)
        fake_refunds.error = TimeoutError("read timeout")
        await refund(client, manager)
        record = await db.refunds.find_one({})
        await webhook(client, refund_event(record["id"], "succeeded"))
        order = await order_of(db)
        assert order["refunded_cents"] == TOTAL
        assert order["payment_status"] == "refunded"

    async def test_unknown_refund_ignored(self, client, db, stripe_env):
        r = await webhook(client, refund_event("ref_not_ours", "succeeded"))
        assert r.status_code == 200


# ------------------------------------------------------------------------------ manual
class TestManualRefunds:
    async def test_delivered_cod_refund_recorded_without_stripe(self, client, db, manager,
                                                                fake_refunds):
        await make_order(db, method="cod")
        r = await refund(client, manager)
        assert r.status_code == 200
        assert fake_refunds.calls == []
        record = await db.refunds.find_one({})
        assert (record["method"], record["status"]) == ("manual", "succeeded")
        assert (await order_of(db))["status"] == "REFUNDED"

    async def test_unpaid_cod_order_cannot_be_refunded(self, client, db, manager):
        await make_order(db, method="cod", status="PROCESSING", payment_status="pending")
        assert (await refund(client, manager)).status_code == 409

    async def test_requires_manager(self, client, db):
        await make_order(db, method="cod")
        await db.users.insert_one({"id": "usr_s", "email": "s@test.example", "role": "staff"})
        staff = {"Authorization": f"Bearer {core.create_access_token('usr_s', 's@test.example')}"}
        assert (await refund(client, staff)).status_code == 403

    async def test_refund_listing_and_dashboard(self, client, db, manager, fake_refunds):
        await make_order(db)
        await refund(client, manager, amount=4)
        listing = (await client.get("/api/admin/orders/ST-2612-AAAAAAAA/refunds",
                                    headers=manager)).json()["items"]
        assert [r["amount_cents"] for r in listing] == [400]
        dash = (await client.get("/api/admin/dashboard", headers=manager)).json()
        assert dash["refunds_cents"] == 400
        assert dash["revenue_cents"] == TOTAL - 400


# ------------------------------------------------------------------------------ status bypass
class TestStatusEndpointGuards:
    """Money states must go through verify-payment / refund, never a bare status change."""

    @pytest.mark.parametrize("target,status", [
        ("PAID", "PAYMENT_PENDING"), ("REFUND_PENDING", "DELIVERED"), ("REFUNDED", "REFUND_PENDING"),
    ])
    async def test_money_states_rejected(self, client, db, manager, target, status):
        await make_order(db, method="mobile_money", status=status, payment_status="pending")
        r = await client.patch("/api/admin/orders/ST-2612-AAAAAAAA/status",
                               json={"status": target}, headers=manager)
        assert r.status_code == 409
        assert (await order_of(db))["status"] == status

    async def test_fulfilment_states_still_allowed(self, client, db, manager):
        await make_order(db, method="cod", status="PROCESSING")
        r = await client.patch("/api/admin/orders/ST-2612-AAAAAAAA/status",
                               json={"status": "PACKED"}, headers=manager)
        assert r.status_code == 200
        assert (await order_of(db))["status"] == "PACKED"
