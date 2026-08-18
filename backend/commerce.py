"""Cart, coupon and order total logic. Prices are always read from the DB."""
from typing import Optional
from fastapi import HTTPException
from core import db, NO_ID, new_id, iso, utcnow, parse_dt
from engine import payment_fee_cents, cost_breakdown

FREE_SHIPPING_THRESHOLD_CENTS = 7500


async def get_or_create_cart(token: Optional[str], user: Optional[dict]) -> dict:
    cart = None
    if user:
        cart = await db.carts.find_one({"user_id": user["id"], "status": "active"}, NO_ID)
    if not cart and token:
        cart = await db.carts.find_one({"token": token, "status": "active"}, NO_ID)
        if cart and user and not cart.get("user_id"):
            await db.carts.update_one({"id": cart["id"]}, {"$set": {"user_id": user["id"]}})
            cart["user_id"] = user["id"]
    if not cart:
        cart = {
            "id": new_id("crt"), "token": token or new_id("ctk"),
            "user_id": user["id"] if user else None, "items": [],
            "coupon_code": None, "status": "active",
            "created_at": iso(utcnow()), "updated_at": iso(utcnow()),
        }
        await db.carts.insert_one(dict(cart))
    return cart


async def hydrate_cart(cart: dict) -> dict:
    """Rebuild every line from authoritative product data."""
    lines, removed = [], []
    for item in cart.get("items", []):
        product = await db.products.find_one(
            {"id": item["product_id"], "status": "published"}, NO_ID)
        if not product:
            removed.append(item.get("name", item["product_id"]))
            continue
        unit = product.get("sale_price_cents") or product["price_cents"]
        qty = min(item["quantity"], max(0, product["available_quantity"]))
        if qty <= 0:
            removed.append(product["name"])
            continue
        lines.append({
            "product_id": product["id"], "sku": product["sku"], "name": product["name"],
            "slug": product["slug"], "image": product["images"][0] if product["images"] else None,
            "variant": item.get("variant"),
            "unit_price_cents": unit, "quantity": qty,
            "line_total_cents": unit * qty,
            "available_quantity": product["available_quantity"],
            "weight_g": product["weight_g"], "category": product["category"],
            "landed_cost_cents": product["landed_cost_cents"],
            "capped": qty != item["quantity"],
        })
    if len(lines) != len(cart.get("items", [])):
        await db.carts.update_one({"id": cart["id"]}, {"$set": {
            "items": [{"product_id": l["product_id"], "quantity": l["quantity"],
                       "variant": l.get("variant")} for l in lines],
            "updated_at": iso(utcnow())}})
    cart["lines"] = lines
    cart["removed"] = removed
    return cart


async def validate_coupon(code: str, subtotal_cents: int, categories: list,
                          user: Optional[dict]) -> dict:
    coupon = await db.coupons.find_one({"code": code.upper(), "active": True}, NO_ID)
    if not coupon:
        raise HTTPException(status_code=400, detail="Coupon not found or inactive")
    if coupon.get("expires_at") and parse_dt(coupon["expires_at"]) < utcnow():
        raise HTTPException(status_code=400, detail="Coupon has expired")
    if coupon.get("usage_limit") is not None and coupon["used_count"] >= coupon["usage_limit"]:
        raise HTTPException(status_code=400, detail="Coupon usage limit reached")
    if subtotal_cents < coupon.get("min_order_cents", 0):
        raise HTTPException(
            status_code=400,
            detail=f"Order must be at least ${coupon['min_order_cents']/100:.2f} for this coupon")
    if coupon.get("categories"):
        if not set(coupon["categories"]) & set(categories):
            raise HTTPException(status_code=400, detail="Coupon does not apply to these products")
    if user:
        used = await db.orders.count_documents(
            {"customer_email": user["email"], "coupon_code": coupon["code"],
             "status": {"$nin": ["CANCELLED", "FAILED"]}})
        if used >= coupon.get("per_customer_limit", 5):
            raise HTTPException(status_code=400, detail="You have already used this coupon")
        if coupon.get("first_order_only"):
            prior = await db.orders.count_documents(
                {"customer_email": user["email"], "status": {"$nin": ["CANCELLED", "FAILED"]}})
            if prior > 0:
                raise HTTPException(status_code=400, detail="Coupon is for first orders only")
    return coupon


def apply_coupon(coupon: dict, subtotal_cents: int, shipping_cents: int,
                 lines: list) -> tuple:
    """Returns (discount_cents, shipping_cents)."""
    if not coupon:
        return 0, shipping_cents
    if coupon["type"] == "percentage":
        eligible = subtotal_cents
        if coupon.get("categories"):
            eligible = sum(l["line_total_cents"] for l in lines
                           if l["category"] in coupon["categories"])
        return int(eligible * coupon["value"] / 100), shipping_cents
    if coupon["type"] == "fixed":
        return min(coupon["value"], subtotal_cents), shipping_cents
    if coupon["type"] == "free_shipping":
        return 0, 0
    return 0, shipping_cents


async def compute_totals(lines: list, shipping_code: str, payment_method: str,
                         coupon_code: Optional[str], user: Optional[dict]) -> dict:
    if not lines:
        raise HTTPException(status_code=400, detail="Cart is empty")
    subtotal = sum(l["line_total_cents"] for l in lines)
    method = await db.shipping_methods.find_one({"code": shipping_code, "active": True}, NO_ID)
    if not method:
        raise HTTPException(status_code=400, detail="Invalid shipping method")
    shipping = method["cost_cents"]
    if shipping_code in ("local_delivery", "domestic") and subtotal >= FREE_SHIPPING_THRESHOLD_CENTS:
        shipping = 0
    coupon = None
    if coupon_code:
        coupon = await validate_coupon(coupon_code, subtotal,
                                       [l["category"] for l in lines], user)
    discount, shipping = apply_coupon(coupon, subtotal, shipping, lines)
    fee = payment_fee_cents(subtotal - discount + shipping, payment_method)
    total = subtotal - discount + shipping
    landed = sum(l["landed_cost_cents"] * l["quantity"] for l in lines)
    weight = sum(l["weight_g"] * l["quantity"] for l in lines)
    econ = cost_breakdown(landed, max(1, total), lines[0]["category"], weight,
                          shipping, payment_method)
    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "shipping_cents": shipping,
        "shipping_method": method["code"],
        "shipping_method_name": method["name"],
        "estimated_delivery": method["eta"],
        "payment_fee_cents": fee,
        "total_cents": total,
        "currency": "USD",
        "coupon_code": coupon["code"] if coupon else None,
        "free_shipping_threshold_cents": FREE_SHIPPING_THRESHOLD_CENTS,
        "internal_economics": {
            "landed_cost_cents": landed,
            "contribution_profit_cents": econ["contribution_profit_cents"],
            "contribution_margin_pct": econ["contribution_margin_pct"],
        },
    }
