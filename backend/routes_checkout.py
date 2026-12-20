"""Checkout, inventory reservation, provider-agnostic payments, webhooks."""
import os
import logging
import hashlib
import json
import secrets
from abc import ABC, abstractmethod
from datetime import timedelta
from typing import Optional
from fastapi import APIRouter, HTTPException, Request, Response, Depends
from pydantic import BaseModel, EmailStr, Field
from pymongo.errors import DuplicateKeyError

from core import (db, new_id, iso, utcnow, optional_user, current_user, parse_dt,
                  reserve_stock, release_stock, commit_stock, record_movement,
                  transition_order, RESERVATION_MINUTES, audit)
from engine import cost_breakdown
from commerce import get_or_create_cart, hydrate_cart, compute_totals
import payments_stripe
import refunds

logger = logging.getLogger("somtech.checkout")
router = APIRouter(tags=["checkout"])
CART_HEADER = "X-Cart-Token"

MOBILE_MONEY_ACCOUNTS = {
    "zaad": os.environ.get("ZAAD_MERCHANT", "*880*  SomTech Merchant 63-4455566"),
    "edahab": os.environ.get("EDAHAB_MERCHANT", "*770*  SomTech Merchant 65-7788990"),
}


# ------------------------------------------------------------------ payment providers
class PaymentProvider(ABC):
    code: str
    label: str
    requires_online_capture: bool = False
    reservation_minutes: int = RESERVATION_MINUTES

    def is_available(self) -> bool:
        return True

    @abstractmethod
    async def initiate(self, order: dict, origin_url: str) -> dict:
        ...


class CashOnDeliveryProvider(PaymentProvider):
    code = "cod"
    label = "Cash on Delivery"

    async def initiate(self, order: dict, origin_url: str) -> dict:
        return {"status": "PENDING", "instructions":
                "Pay the courier in cash when your order arrives. "
                "Please have the exact amount ready.", "next_action": "await_delivery"}


class MobileMoneyProvider(PaymentProvider):
    code = "mobile_money"
    label = "Mobile Money (Zaad / eDahab)"

    async def initiate(self, order: dict, origin_url: str) -> dict:
        wallet = order.get("payment_wallet", "zaad")
        return {
            "status": "PAYMENT_PENDING",
            "instructions": (
                f"Send {order['total_cents']/100:.2f} USD to "
                f"{MOBILE_MONEY_ACCOUNTS.get(wallet, MOBILE_MONEY_ACCOUNTS['zaad'])} "
                f"using reference {order['order_number']}, then submit the transaction ID "
                "below. Our team verifies every transfer manually before dispatch."),
            "reference": order["order_number"],
            "wallet": wallet,
            "next_action": "submit_transaction_reference",
        }


class ManualBankTransferProvider(PaymentProvider):
    code = "bank_transfer"
    label = "Bank Transfer (manual verification)"

    async def initiate(self, order: dict, origin_url: str) -> dict:
        return {"status": "PAYMENT_PENDING",
                "instructions": ("Contact us on WhatsApp with reference "
                                 f"{order['order_number']} and we will share bank details "
                                 "for your region. Orders ship after funds clear."),
                "reference": order["order_number"],
                "next_action": "submit_transaction_reference"}


class StripeProvider(PaymentProvider):
    """Card payments for diaspora / international customers via Stripe Checkout.

    Stripe cannot onboard a Somaliland (SO) merchant account, so this provider runs
    on an international Stripe account and is only offered on international orders.
    """
    code = "card"
    label = "Card (Visa / Mastercard)"
    requires_online_capture = True
    # Outlive the Checkout Session so it can never be paid after stock was released.
    reservation_minutes = payments_stripe.SESSION_TTL_MINUTES + 2

    def is_available(self) -> bool:
        return payments_stripe.is_configured()

    async def initiate(self, order: dict, origin_url: str) -> dict:
        session = await payments_stripe.create_checkout_session(order, origin_url)
        await db.payment_transactions.insert_one({
            "id": new_id("ptx"), "session_id": session.id,
            "order_id": order["id"], "order_number": order["order_number"],
            "amount_cents": order["total_cents"], "currency": payments_stripe.CURRENCY,
            "status": "initiated", "payment_status": "pending",
            "created_at": iso(utcnow()), "updated_at": iso(utcnow())})
        return {"status": "PAYMENT_PENDING", "checkout_url": session.url,
                "session_id": session.id, "next_action": "redirect_to_stripe"}


PROVIDERS = {p.code: p for p in [CashOnDeliveryProvider(), MobileMoneyProvider(),
                                 ManualBankTransferProvider(), StripeProvider()]}


@router.get("/payment-methods")
async def payment_methods(region: Optional[str] = None):
    methods = [
        {"code": "cod", "label": "Cash on Delivery",
         "description": "Pay the courier when your order arrives. Somaliland & Somalia only.",
         "available_regions": ["Hargeisa", "Somaliland", "Somalia"]},
        {"code": "mobile_money", "label": "Mobile Money (Zaad / eDahab)",
         "description": "Send from your wallet and submit the transaction ID. Verified manually.",
         "available_regions": ["Hargeisa", "Somaliland", "Somalia", "East Africa"]},
        {"code": "bank_transfer", "label": "Bank Transfer",
         "description": "For business and larger orders. Verified manually.",
         "available_regions": ["Hargeisa", "Somaliland", "Somalia", "East Africa",
                               "International"]},
        {"code": "card", "label": "Card (Visa / Mastercard)",
         "description": "Secure hosted card checkout. Best for diaspora and international orders.",
         "available_regions": ["East Africa", "International"]},
    ]
    methods = [m for m in methods if PROVIDERS[m["code"]].is_available()]
    if region:
        methods = [m for m in methods if region in m["available_regions"]]
    return {"methods": methods,
            "note": "Stripe does not onboard merchants in Somaliland/Somalia, so card "
                    "payments run through our international processing account."}


# ------------------------------------------------------------------ checkout
class Address(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=6, max_length=25)
    city: str = Field(min_length=2, max_length=60)
    region: str = Field(min_length=2, max_length=60)
    country: str = Field(min_length=2, max_length=60)
    line1: str = Field(min_length=3, max_length=140)
    line2: Optional[str] = None
    instructions: Optional[str] = Field(None, max_length=300)


class CheckoutBody(BaseModel):
    email: EmailStr
    address: Address
    shipping_method: str
    payment_method: str
    payment_wallet: Optional[str] = None
    coupon_code: Optional[str] = None
    origin_url: str


ORDER_NUMBER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I ambiguity


async def _order_number() -> str:
    """Random, non-sequential order number.

    A count-based sequence raced under concurrent checkouts (duplicate key on the
    unique index) and let anyone enumerate other customers' orders.
    """
    for _ in range(5):
        suffix = "".join(secrets.choice(ORDER_NUMBER_ALPHABET) for _ in range(8))
        number = f"ST-{utcnow().strftime('%y%m')}-{suffix}"
        if not await db.orders.find_one({"order_number": number}, {"_id": 1}):
            return number
    raise HTTPException(status_code=503, detail="Could not allocate an order number")


@router.post("/checkout")
async def create_checkout(body: CheckoutBody, request: Request, response: Response,
                          user: Optional[dict] = Depends(optional_user)):
    provider = PROVIDERS.get(body.payment_method)
    if not provider or not provider.is_available():
        raise HTTPException(status_code=400, detail="Unsupported payment method")
    cart = await get_or_create_cart(request.headers.get(CART_HEADER), user)
    cart = await hydrate_cart(cart)
    if not cart["lines"]:
        raise HTTPException(status_code=400, detail="Your cart is empty")

    totals = await compute_totals(cart["lines"], body.shipping_method,
                                  body.payment_method,
                                  body.coupon_code or cart.get("coupon_code"), user)

    # ---- atomic reservation; roll back everything on partial failure
    reserved = []
    for line in cart["lines"]:
        if await reserve_stock(line["product_id"], line["quantity"]):
            reserved.append(line)
            await record_movement(line["product_id"], "RESERVED", line["quantity"])
        else:
            for done in reserved:
                await release_stock(done["product_id"], done["quantity"])
            raise HTTPException(
                status_code=409,
                detail=f"{line['name']} just sold out. Please adjust your cart.")

    order_number = await _order_number()
    now = iso(utcnow())
    landed_total = sum(l["landed_cost_cents"] * l["quantity"] for l in cart["lines"])
    order = {
        "id": new_id("ord"), "order_number": order_number,
        "customer_email": body.email.lower(), "user_id": user["id"] if user else None,
        "customer_name": body.address.full_name, "customer_phone": body.address.phone,
        "shipping_address": body.address.model_dump(),
        "items": [{"product_id": l["product_id"], "sku": l["sku"], "name": l["name"],
                   "slug": l["slug"], "image": l["image"],
                   "unit_price_cents": l["unit_price_cents"], "quantity": l["quantity"],
                   "line_total_cents": l["line_total_cents"],
                   "landed_cost_cents": l["landed_cost_cents"],
                   "category": l["category"]} for l in cart["lines"]],
        "subtotal_cents": totals["subtotal_cents"],
        "discount_cents": totals["discount_cents"],
        "shipping_cents": totals["shipping_cents"],
        "payment_fee_cents": totals["payment_fee_cents"],
        "total_cents": totals["total_cents"],
        "currency": "USD",
        "coupon_code": totals["coupon_code"],
        "shipping_method": totals["shipping_method"],
        "shipping_method_name": totals["shipping_method_name"],
        "estimated_delivery": totals["estimated_delivery"],
        "payment_method": body.payment_method,
        "payment_wallet": body.payment_wallet or "zaad",
        "payment_status": "pending",
        "status": "PENDING",
        "tracking_number": None, "carrier": None,
        "shipped_at": None, "delivered_at": None,
        "internal_economics": {
            "landed_cost_cents": landed_total,
            **{k: v for k, v in cost_breakdown(
                landed_total, max(1, totals["total_cents"]),
                cart["lines"][0]["category"],
                sum(l["weight_g"] * l["quantity"] for l in cart["lines"]),
                totals["shipping_cents"], body.payment_method).items()},
        },
        "created_at": now, "updated_at": now,
    }
    await db.orders.insert_one(dict(order))
    await db.order_status_history.insert_one({
        "id": new_id("osh"), "order_id": order["id"], "from_status": None,
        "to_status": "PENDING", "note": "Order created",
        "actor_email": body.email.lower(), "created_at": now})

    reservation = {
        "id": new_id("res"), "order_id": order["id"], "cart_id": cart["id"],
        "status": "ACTIVE",
        "items": [{"product_id": l["product_id"], "quantity": l["quantity"]}
                  for l in cart["lines"]],
        "expires_at": iso(utcnow() + timedelta(minutes=provider.reservation_minutes)),
        "created_at": now,
    }
    await db.inventory_reservations.insert_one(dict(reservation))

    try:
        result = await provider.initiate(order, body.origin_url.rstrip("/"))
    except Exception as exc:  # provider failure must not strand inventory
        logger.exception("payment initiation failed")
        for line in cart["lines"]:
            await release_stock(line["product_id"], line["quantity"])
        await db.inventory_reservations.update_one(
            {"id": reservation["id"]}, {"$set": {"status": "CANCELLED"}})
        await transition_order(order, "FAILED", note=f"Payment init failed: {exc}")
        raise HTTPException(status_code=502, detail="Could not start payment. Please retry.")

    await db.payments.insert_one({
        "id": new_id("pay"), "order_id": order["id"], "order_number": order_number,
        "provider": provider.code, "amount_cents": order["total_cents"],
        "currency": "USD", "status": "pending",
        "idempotency_key": hashlib.sha256(order_number.encode()).hexdigest(),
        "session_id": result.get("session_id"),
        "created_at": now, "updated_at": now})

    if result["status"] == "PAYMENT_PENDING":
        await transition_order(order, "PAYMENT_PENDING", note="Awaiting payment")

    if body.payment_method == "cod":
        # COD commits stock immediately: the goods leave with the courier.
        for line in cart["lines"]:
            await commit_stock(line["product_id"], line["quantity"])
            await record_movement(line["product_id"], "COMMITTED_COD", line["quantity"],
                                  order_number)
        await db.inventory_reservations.update_one(
            {"id": reservation["id"]}, {"$set": {"status": "CONVERTED"}})

    await db.carts.update_one({"id": cart["id"]},
                             {"$set": {"status": "converted", "items": [],
                                       "coupon_code": None, "updated_at": now}})
    if totals["coupon_code"]:
        await db.coupons.update_one({"code": totals["coupon_code"]},
                                   {"$inc": {"used_count": 1}})
    await db.notifications.insert_one({
        "id": new_id("ntf"), "template": "order_confirmation",
        "to": order["customer_email"], "order_number": order_number,
        "status": "queued", "created_at": now})

    order.pop("internal_economics", None)
    return {"order": order, "payment": result}


class MobileMoneyBody(BaseModel):
    order_number: str
    email: EmailStr
    transaction_reference: str = Field(min_length=4, max_length=60)


@router.post("/payments/mobile-money/submit")
async def submit_mobile_money(body: MobileMoneyBody):
    # The order number alone is not proof of ownership: require the checkout email
    # too (same rule as /track-order) and give one answer for "missing" and "wrong email".
    order = await db.orders.find_one({"order_number": body.order_number.strip().upper(),
                                      "customer_email": body.email.lower()},
                                     {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if order["payment_method"] not in ("mobile_money", "bank_transfer"):
        raise HTTPException(status_code=400, detail="Order does not use manual payment")
    if order.get("payment_status") == "paid" or order["status"] not in (
            "PENDING", "PAYMENT_PENDING"):
        raise HTTPException(status_code=409, detail="This order is no longer awaiting payment")
    await db.payments.update_one({"order_id": order["id"]}, {"$set": {
        "customer_reference": body.transaction_reference,
        "status": "awaiting_verification", "updated_at": iso(utcnow())}})
    await db.orders.update_one({"id": order["id"]}, {"$set": {
        "payment_reference": body.transaction_reference,
        "payment_status": "awaiting_verification", "updated_at": iso(utcnow())}})
    return {"ok": True, "message":
            "Thank you. Our team will verify the transfer and confirm your order."}


@router.get("/payments/status/{session_id}")
async def payment_status(session_id: str):
    record = await db.payment_transactions.find_one({"session_id": session_id}, {"_id": 0})
    if not record:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if record.get("payment_status") != "paid":
        # Webhooks are authoritative; polling only shortens the wait on the
        # confirmation page if the webhook has not arrived yet.
        try:
            session = await payments_stripe.retrieve_checkout_session(session_id)
            if session.payment_status == "paid":
                await _mark_paid(session)
                record = await db.payment_transactions.find_one({"session_id": session_id},
                                                                {"_id": 0})
        except Exception:
            logger.warning("stripe status check failed for %s", session_id, exc_info=True)
    return {"session_id": record["session_id"], "status": record["status"],
            "payment_status": record["payment_status"],
            "order_number": record.get("order_number")}


async def _mark_paid(session: "payments_stripe.CheckoutSession"):
    """Idempotently record a paid Checkout Session and confirm its order.

    The amount Stripe collected must equal the amount we asked for, and a payment
    that lands on an order which is no longer awaiting payment is flagged for a
    refund instead of silently reviving the order.
    """
    txn = await db.payment_transactions.find_one({"session_id": session.id}, {"_id": 0})
    if not txn or txn.get("payment_status") == "paid":
        return
    now = iso(utcnow())
    if (session.amount_total != txn["amount_cents"]
            or (session.currency or "").lower() != txn.get("currency", "usd")):
        logger.error("stripe amount mismatch for %s: expected %s %s, got %s %s",
                     session.id, txn["amount_cents"], txn.get("currency"),
                     session.amount_total, session.currency)
        await db.payment_transactions.update_one({"session_id": session.id}, {"$set": {
            "status": "amount_mismatch", "received_amount_cents": session.amount_total,
            "updated_at": now}})
        return
    result = await db.payment_transactions.update_one(
        {"session_id": session.id, "payment_status": {"$ne": "paid"}},
        {"$set": {"status": "completed", "payment_status": "paid",
                  "payment_intent_id": session.payment_intent_id, "updated_at": now}})
    if not result.modified_count:
        return  # a concurrent webhook/poll already handled it
    order = await db.orders.find_one({"id": txn["order_id"]}, {"_id": 0})
    if not order:
        return
    if order["status"] not in ("PENDING", "PAYMENT_PENDING", "FAILED"):
        logger.error("payment %s received for order %s in status %s: refund required",
                     session.id, order["order_number"], order["status"])
        await db.orders.update_one({"id": order["id"]}, {"$set": {
            "payment_status": "paid_requires_refund",
            "payment_reference": session.payment_intent_id or session.id,
            "updated_at": now}})
        await db.notifications.insert_one({
            "id": new_id("ntf"), "template": "admin_refund_required",
            "to": "admin", "order_number": order["order_number"],
            "status": "queued", "created_at": now})
        await audit(None, "payment.paid_after_close", "order", order["id"],
                    {"session_id": session.id, "status": order["status"]})
        return
    await confirm_order_payment(order, provider="card",
                                reference=session.payment_intent_id or session.id)


async def confirm_order_payment(order: dict, provider: str, reference: str,
                                actor: dict = None):
    """Idempotent: commits reserved inventory and advances the order to PAID."""
    if order.get("payment_status") == "paid":
        return order
    reservation = await db.inventory_reservations.find_one(
        {"order_id": order["id"], "status": "ACTIVE"}, {"_id": 0})
    if reservation:
        for line in reservation["items"]:
            await commit_stock(line["product_id"], line["quantity"])
            await record_movement(line["product_id"], "COMMITTED_SALE",
                                  line["quantity"], order["order_number"])
        await db.inventory_reservations.update_one(
            {"id": reservation["id"]},
            {"$set": {"status": "CONVERTED", "updated_at": iso(utcnow())}})
    for item in order["items"]:
        await db.products.update_one({"id": item["product_id"]}, {"$inc": {
            "units_sold": item["quantity"],
            "revenue_cents": item["line_total_cents"]}})
    await db.orders.update_one({"id": order["id"]}, {"$set": {
        "payment_status": "paid", "payment_reference": reference,
        "paid_at": iso(utcnow()), "updated_at": iso(utcnow())}})
    await db.payments.update_one({"order_id": order["id"]}, {"$set": {
        "status": "paid", "provider_reference": reference, "updated_at": iso(utcnow())}})
    order["payment_status"] = "paid"
    if order["status"] in ("PENDING", "PAYMENT_PENDING", "FAILED"):
        await transition_order(order, "PAID", actor, note=f"Payment confirmed via {provider}")
    await db.notifications.insert_one({
        "id": new_id("ntf"), "template": "payment_confirmation",
        "to": order["customer_email"], "order_number": order["order_number"],
        "status": "queued", "created_at": iso(utcnow())})
    return order


PAID_EVENTS = ("checkout.session.completed", "checkout.session.async_payment_succeeded")
FAILED_EVENTS = ("checkout.session.expired", "checkout.session.async_payment_failed")
REFUND_EVENTS = ("refund.created", "refund.updated", "refund.failed")


@router.post("/webhook/stripe")
async def stripe_webhook(request: Request):
    body = await request.body()
    try:
        event = payments_stripe.parse_webhook(body, request.headers.get("Stripe-Signature"))
    except payments_stripe.StripeNotConfigured:
        logger.error("stripe webhook received but STRIPE_WEBHOOK_SECRET is not set")
        raise HTTPException(status_code=503, detail="Webhook not configured")
    except payments_stripe.WebhookVerificationError as exc:
        logger.warning("webhook verification failed: %s", exc)
        raise HTTPException(status_code=400, detail="Invalid webhook signature")

    try:
        await db.payment_events.insert_one({
            "id": new_id("pev"), "provider": "stripe", "event_id": event.id,
            "event_type": event.type, "payload_hash": hashlib.sha256(body).hexdigest(),
            "received_at": iso(utcnow()), "processed_at": None,
            "processing_status": "received"})
    except DuplicateKeyError:
        logger.info("duplicate webhook event %s ignored", event.id)
        return {"status": "duplicate_ignored"}

    session = event.session
    if event.refund and event.type in REFUND_EVENTS:
        await refunds.apply_stripe_refund_update(event.refund)
    elif session and event.type in PAID_EVENTS and session.payment_status == "paid":
        await _mark_paid(session)
    elif session and event.type in FAILED_EVENTS:
        txn = await db.payment_transactions.find_one({"session_id": session.id}, {"_id": 0})
        if txn and txn.get("payment_status") != "paid":
            await db.payment_transactions.update_one(
                {"session_id": session.id},
                {"$set": {"status": "failed", "payment_status": "failed",
                          "updated_at": iso(utcnow())}})
            order = await db.orders.find_one({"id": txn["order_id"]}, {"_id": 0})
            if order and order["status"] in ("PENDING", "PAYMENT_PENDING"):
                await transition_order(order, "FAILED", note=f"Stripe: {event.type}")

    await db.payment_events.update_one(
        {"provider": "stripe", "event_id": event.id},
        {"$set": {"processed_at": iso(utcnow()), "processing_status": "processed"}})
    return {"status": "ok"}
