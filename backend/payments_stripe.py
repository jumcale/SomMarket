"""Thin adapter over the official Stripe SDK: Checkout Sessions, refunds, webhooks.

All Stripe SDK usage lives here so the routes deal only in plain dataclasses and
tests can replace these functions without network access.

Configuration:
    STRIPE_API_KEY         secret key (sk_test_... / sk_live_...)
    STRIPE_WEBHOOK_SECRET  signing secret of the webhook endpoint (whsec_...)
"""
import logging
import os
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

import stripe

from core import utcnow

logger = logging.getLogger("somtech.stripe")

CURRENCY = "usd"
# Stripe's minimum Checkout Session lifetime. Stock for card orders is reserved
# slightly longer so a session can never be paid after its reservation expired.
SESSION_TTL_MINUTES = 30


class StripeNotConfigured(RuntimeError):
    """A required Stripe setting is missing."""


class WebhookVerificationError(ValueError):
    """Payload or signature failed verification."""


@dataclass(frozen=True)
class CheckoutSession:
    id: str
    url: Optional[str]
    status: Optional[str]           # open | complete | expired
    payment_status: Optional[str]   # paid | unpaid | no_payment_required
    amount_total: Optional[int]
    currency: Optional[str]
    payment_intent_id: Optional[str]


@dataclass(frozen=True)
class RefundResult:
    id: str
    status: Optional[str]           # pending | requires_action | succeeded | failed | canceled
    amount: Optional[int]
    currency: Optional[str]
    payment_intent_id: Optional[str]
    failure_reason: Optional[str]
    metadata_refund_id: Optional[str]  # our refunds.id, set when the refund was created


@dataclass(frozen=True)
class WebhookEvent:
    id: str
    type: str
    session: Optional[CheckoutSession] = None  # checkout.session.* events
    refund: Optional[RefundResult] = None      # refund.* events


_client: Optional[stripe.StripeClient] = None
_client_key: Optional[str] = None


def is_configured() -> bool:
    return bool(os.environ.get("STRIPE_API_KEY"))


def get_client() -> stripe.StripeClient:
    global _client, _client_key
    key = os.environ.get("STRIPE_API_KEY")
    if not key:
        raise StripeNotConfigured("STRIPE_API_KEY is not set")
    if _client is None or _client_key != key:
        _client = stripe.StripeClient(key, http_client=stripe.HTTPXClient(),
                                      max_network_retries=2)
        _client_key = key
    return _client


def _session_from(obj) -> CheckoutSession:
    payment_intent = obj.get("payment_intent")
    if payment_intent is not None and not isinstance(payment_intent, str):
        payment_intent = payment_intent.get("id")
    return CheckoutSession(
        id=obj["id"], url=obj.get("url"), status=obj.get("status"),
        payment_status=obj.get("payment_status"), amount_total=obj.get("amount_total"),
        currency=obj.get("currency"), payment_intent_id=payment_intent)


def _refund_from(obj) -> RefundResult:
    payment_intent = obj.get("payment_intent")
    if payment_intent is not None and not isinstance(payment_intent, str):
        payment_intent = payment_intent.get("id")
    metadata = obj.get("metadata") or {}
    return RefundResult(
        id=obj["id"], status=obj.get("status"), amount=obj.get("amount"),
        currency=obj.get("currency"), payment_intent_id=payment_intent,
        failure_reason=obj.get("failure_reason"),
        metadata_refund_id=metadata.get("refund_id"))


async def create_refund(payment_intent_id: str, amount_cents: int, idempotency_key: str,
                        metadata: dict) -> RefundResult:
    refund = await get_client().v1.refunds.create_async(
        params={"payment_intent": payment_intent_id, "amount": int(amount_cents),
                "reason": "requested_by_customer", "metadata": metadata},
        options={"idempotency_key": idempotency_key})
    return _refund_from(refund)


async def create_checkout_session(order: dict, origin_url: str) -> CheckoutSession:
    """One line item for the order total, so discounts and shipping always match."""
    origin = origin_url.rstrip("/")
    metadata = {"order_number": order["order_number"], "order_id": order["id"]}
    params = {
        "mode": "payment",
        "payment_method_types": ["card"],
        "line_items": [{
            "quantity": 1,
            "price_data": {
                "currency": CURRENCY,
                "unit_amount": int(order["total_cents"]),
                "product_data": {"name": f"SomTech order {order['order_number']}"},
            },
        }],
        "customer_email": order["customer_email"],
        "client_reference_id": order["order_number"],
        "metadata": metadata,
        "payment_intent_data": {"metadata": metadata},
        "success_url": (f"{origin}/order-confirmation?order={order['order_number']}"
                        "&session_id={CHECKOUT_SESSION_ID}"),
        "cancel_url": f"{origin}/checkout?cancelled=1",
        "expires_at": int((utcnow() + timedelta(minutes=SESSION_TTL_MINUTES)).timestamp()),
    }
    session = await get_client().v1.checkout.sessions.create_async(
        params=params, options={"idempotency_key": f"checkout-{order['id']}"})
    return _session_from(session)


async def retrieve_checkout_session(session_id: str) -> CheckoutSession:
    session = await get_client().v1.checkout.sessions.retrieve_async(session_id)
    return _session_from(session)


def parse_webhook(payload: bytes, signature: Optional[str]) -> WebhookEvent:
    secret = os.environ.get("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise StripeNotConfigured("STRIPE_WEBHOOK_SECRET is not set")
    if not signature:
        raise WebhookVerificationError("Missing Stripe-Signature header")
    try:
        event = stripe.Webhook.construct_event(payload, signature, secret)
    except (ValueError, stripe.SignatureVerificationError) as exc:
        raise WebhookVerificationError(str(exc)) from exc
    obj = event["data"]["object"]
    kind = obj.get("object")
    return WebhookEvent(
        id=event["id"], type=event["type"],
        session=_session_from(obj) if kind == "checkout.session" else None,
        refund=_refund_from(obj) if kind == "refund" else None)
