"""Refunds: Stripe card refunds and manually paid-out refunds.

Money model
-----------
* `orders.refunded_cents` is the amount committed to refunds (in flight + succeeded).
  It is reserved atomically before contacting Stripe, so two concurrent requests can
  never refund more than the order total.
* `orders.refund_settled_cents` is the amount Stripe (or staff) actually paid back.
* Every refund is a `refunds` document; its status drives both totals:
      creating -> pending -> succeeded
                         \\-> failed   (amount released from refunded_cents again)
* Stripe may finish a refund asynchronously; `refund.*` webhooks call
  `apply_stripe_refund_update`, which finds the record by the id stored in the Stripe
  refund's metadata (it is written before the API call, so a fast webhook can't miss it).
"""
import logging
from typing import Optional

from fastapi import HTTPException

import payments_stripe
from core import (db, new_id, iso, utcnow, NO_ID, to_cents, can_transition,
                  transition_order, record_movement, audit)

logger = logging.getLogger("somtech.refunds")

REFUNDABLE_STATUSES = ("PAID", "PROCESSING", "PACKED", "SHIPPED", "OUT_FOR_DELIVERY",
                       "DELIVERED", "REFUND_PENDING")
CAPTURED_PAYMENT_STATUSES = ("paid", "partially_refunded", "refund_pending",
                             "paid_requires_refund")
# Statuses whose amount counts towards orders.refunded_cents.
COMMITTED = ("creating", "pending", "succeeded", "processed")
SUCCEEDED = ("succeeded", "processed")  # "processed" = records written before Stripe refunds


def stripe_status(status: Optional[str]) -> str:
    if status == "succeeded":
        return "succeeded"
    if status in ("failed", "canceled"):
        return "failed"
    return "pending"  # pending | requires_action


async def _payment_intent_for(order: dict) -> str:
    txn = await db.payment_transactions.find_one(
        {"order_id": order["id"], "payment_status": "paid"}, NO_ID)
    if not txn:
        raise HTTPException(status_code=409, detail="No captured card payment for this order")
    if txn.get("payment_intent_id"):
        return txn["payment_intent_id"]
    session = await payments_stripe.retrieve_checkout_session(txn["session_id"])
    if not session.payment_intent_id:
        raise HTTPException(status_code=409, detail="Stripe session has no payment intent")
    await db.payment_transactions.update_one(
        {"id": txn["id"]}, {"$set": {"payment_intent_id": session.payment_intent_id}})
    return session.payment_intent_id


async def _set_status(refund: dict, new_status: str, **fields) -> bool:
    """Move a refund to new_status exactly once, keeping refunded_cents consistent."""
    old_status = refund["status"]
    if old_status == new_status:
        if fields:
            await db.refunds.update_one({"id": refund["id"]}, {"$set": fields})
        return False
    result = await db.refunds.update_one(
        {"id": refund["id"], "status": old_status},
        {"$set": {"status": new_status, "updated_at": iso(utcnow()), **fields}})
    if not result.modified_count:
        return False  # someone else moved it first
    delta = refund["amount_cents"] * (int(new_status in COMMITTED) - int(old_status in COMMITTED))
    if delta:
        await db.orders.update_one({"id": refund["order_id"]},
                                   {"$inc": {"refunded_cents": delta}})
    refund["status"] = new_status
    return True


async def settle_order(order_id: str) -> dict:
    """Recompute payment_status from refund records; close fully refunded orders."""
    order = await db.orders.find_one({"id": order_id}, NO_ID)
    refunds = await db.refunds.find({"order_id": order_id}, NO_ID).to_list(100)
    settled = sum(r["amount_cents"] for r in refunds if r["status"] in SUCCEEDED)
    in_flight = any(r["status"] in ("creating", "pending") for r in refunds)
    if in_flight:
        payment_status = "refund_pending"
    elif settled >= order["total_cents"]:
        payment_status = "refunded"
    elif settled > 0:
        payment_status = "partially_refunded"
    else:
        payment_status = order.get("payment_status_before_refund", "paid")
    await db.orders.update_one({"id": order_id}, {"$set": {
        "payment_status": payment_status, "refund_settled_cents": settled,
        "updated_at": iso(utcnow())}})
    order["payment_status"] = payment_status
    order["refund_settled_cents"] = settled
    if payment_status == "refunded" and order["status"] == "REFUND_PENDING":
        await transition_order(order, "REFUNDED", note="Refund settled")
    return order


async def _restock(order: dict):
    for item in order["items"]:
        await db.products.update_one({"id": item["product_id"]}, {"$inc": {
            "stock_quantity": item["quantity"],
            "available_quantity": item["quantity"],
            "units_sold": -item["quantity"],
            "revenue_cents": -item["line_total_cents"]}})
        await record_movement(item["product_id"], "RESTOCK_REFUND", item["quantity"],
                              order["order_number"])


async def refund_order(order_number: str, amount: Optional[float], reason: str,
                       restock: Optional[bool], actor: dict) -> dict:
    order = await db.orders.find_one({"order_number": order_number}, NO_ID)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    # A card payment that arrived after the order was cancelled: money in, no goods out.
    paid_after_close = order.get("payment_status") == "paid_requires_refund"
    if not paid_after_close and order["status"] not in REFUNDABLE_STATUSES:
        raise HTTPException(status_code=409,
                            detail=f"Cannot refund an order in status {order['status']}")
    if order.get("payment_status") not in CAPTURED_PAYMENT_STATUSES:
        raise HTTPException(status_code=409,
                            detail="No captured payment to refund (cancel the order instead)")

    total = order["total_cents"]
    already = order.get("refunded_cents", 0)
    remaining = total - already
    if remaining <= 0:
        raise HTTPException(status_code=409, detail="Order is already fully refunded")
    amount_cents = to_cents(amount) if amount is not None else remaining
    if amount_cents <= 0:
        raise HTTPException(status_code=400, detail="Refund amount must be positive")
    if amount_cents > remaining:
        raise HTTPException(status_code=400,
                            detail=f"Refund exceeds refundable balance of ${remaining/100:.2f}")
    full = amount_cents == remaining

    if restock is None:
        restock = full and not paid_after_close
    if restock and not full:
        raise HTTPException(status_code=400, detail="Restocking requires a full refund")
    if restock and paid_after_close:
        raise HTTPException(status_code=400,
                            detail="Nothing to restock: the order's stock was already released")
    if (full and not paid_after_close and order["status"] != "REFUND_PENDING"
            and not can_transition(order["status"], "REFUND_PENDING")):
        raise HTTPException(status_code=409,
                            detail=f"Cannot refund an order in status {order['status']}")

    # Reserve the amount atomically: concurrent requests cannot over-refund.
    reserved = await db.orders.update_one(
        {"id": order["id"], "$or": [{"refunded_cents": {"$exists": False}},
                                    {"refunded_cents": {"$lte": total - amount_cents}}]},
        {"$inc": {"refunded_cents": amount_cents}})
    if not reserved.modified_count:
        raise HTTPException(status_code=409,
                            detail="Another refund changed this order. Reload and retry.")
    await db.orders.update_one(
        {"id": order["id"], "payment_status_before_refund": {"$exists": False}},
        {"$set": {"payment_status_before_refund": order["payment_status"]}})

    now = iso(utcnow())
    refund = {
        "id": new_id("ref"), "order_id": order["id"], "order_number": order_number,
        "amount_cents": amount_cents, "currency": "usd", "reason": reason,
        "method": "stripe" if order["payment_method"] == "card" else "manual",
        "status": "creating", "restock": restock, "stripe_refund_id": None,
        "created_by": actor["email"], "created_at": now, "updated_at": now,
    }
    await db.refunds.insert_one(dict(refund))

    if refund["method"] == "stripe":
        try:
            payment_intent = await _payment_intent_for(order)
            result = await payments_stripe.create_refund(
                payment_intent, amount_cents,
                # Same logical request -> same key, so double submits refund once.
                idempotency_key=f"refund-{order['id']}-{already}-{amount_cents}",
                metadata={"refund_id": refund["id"], "order_number": order_number})
        except Exception as exc:
            await _set_status(refund, "failed", failure_reason=str(exc)[:300])
            await settle_order(order["id"])
            await audit(actor, "order.refund_failed", "order", order["id"],
                        {"amount_cents": amount_cents, "error": str(exc)[:300]})
            if isinstance(exc, HTTPException):
                raise
            if isinstance(exc, payments_stripe.StripeNotConfigured):
                raise HTTPException(status_code=503, detail="Stripe is not configured")
            logger.exception("stripe refund failed for %s", order_number)
            message = getattr(exc, "user_message", None) or "Stripe rejected the refund"
            raise HTTPException(status_code=502, detail=f"Refund failed: {message}")
        await _set_status(refund, stripe_status(result.status), stripe_refund_id=result.id,
                          failure_reason=result.failure_reason)
    else:
        # Cash / mobile money / bank refunds are paid out by staff; the manager
        # recording it attests that the money was returned.
        await _set_status(refund, "succeeded")

    if refund["status"] != "failed":
        if full and not paid_after_close and order["status"] != "REFUND_PENDING":
            await transition_order(order, "REFUND_PENDING", actor, reason)
        if restock:
            await _restock(order)
    order = await settle_order(order["id"])
    await audit(actor, "order.refund", "order", order["id"],
                {"refund_id": refund["id"], "amount_cents": amount_cents,
                 "method": refund["method"], "status": refund["status"]})
    if refund["status"] == "failed":
        raise HTTPException(status_code=502,
                            detail=f"Refund failed: {refund.get('failure_reason') or 'declined'}")
    order["refund"] = {k: refund[k] for k in ("id", "amount_cents", "method", "status")}
    return order


async def apply_stripe_refund_update(update: "payments_stripe.RefundResult") -> bool:
    """Handle refund.* webhooks. Returns False for refunds this app did not create."""
    query = ({"id": update.metadata_refund_id} if update.metadata_refund_id
             else {"stripe_refund_id": update.id})
    refund = await db.refunds.find_one(query, NO_ID)
    if not refund:
        logger.info("ignoring stripe refund %s not created by this app", update.id)
        return False
    if refund["amount_cents"] != update.amount:
        logger.error("stripe refund %s amount %s differs from record %s",
                     update.id, update.amount, refund["amount_cents"])
    new_status = stripe_status(update.status)
    changed = await _set_status(refund, new_status, stripe_refund_id=update.id,
                                failure_reason=update.failure_reason)
    if changed and new_status == "failed":
        await db.notifications.insert_one({
            "id": new_id("ntf"), "template": "admin_refund_failed", "to": "admin",
            "order_number": refund["order_number"], "status": "queued",
            "created_at": iso(utcnow())})
        await audit(None, "order.refund_failed", "order", refund["order_id"],
                    {"refund_id": refund["id"], "reason": update.failure_reason})
    await settle_order(refund["order_id"])
    return True
