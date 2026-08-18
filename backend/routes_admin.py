"""Admin: BI dashboard, catalogue management, inventory, orders, research, suppliers."""
import csv
import io
import logging
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Query
from pydantic import BaseModel, Field

from core import (db, new_id, iso, utcnow, require_staff, require_manager,
                  require_admin, audit, transition_order, release_stock,
                  record_movement, parse_dt, ORDER_STATES, TRANSITIONS)
from engine import (landed_cost, calculate_recommended_price, opportunity_score,
                    recommended_initial_quantity, cost_breakdown, target_margin,
                    days_of_inventory, stock_alert, performance_score,
                    MIN_ACCEPTABLE_MARGIN)
from routes_shop import build_rankings
from routes_checkout import confirm_order_payment
from seed_data import slugify

logger = logging.getLogger("somtech.admin")
router = APIRouter(prefix="/admin", tags=["admin"])


# ------------------------------------------------------------------ dashboard
@router.get("/dashboard")
async def dashboard(staff: dict = Depends(require_staff)):
    orders = await db.orders.find({}, {"_id": 0}).to_list(5000)
    paid = [o for o in orders if o.get("payment_status") == "paid"
            or o["status"] in ("PAID", "PROCESSING", "PACKED", "SHIPPED",
                               "OUT_FOR_DELIVERY", "DELIVERED")]
    revenue = sum(o["total_cents"] for o in paid)
    cogs = sum(o.get("internal_economics", {}).get("landed_cost_cents", 0) for o in paid)
    shipping = sum(o["shipping_cents"] for o in paid)
    fees = sum(o["payment_fee_cents"] for o in paid)
    discounts = sum(o["discount_cents"] for o in paid)
    refunded = [o for o in orders if o["status"] == "REFUNDED"]
    gross_profit = revenue - cogs
    contribution = gross_profit - shipping - fees
    customers = await db.users.count_documents({"role": "customer"})
    sessions = await db.product_events.count_documents({"type": "view"})
    products_total = await db.products.count_documents({})
    published = await db.products.count_documents({"status": "published"})
    rankings = await build_rankings()
    low_stock = rankings["low_stock"]
    failed = [o for o in orders if o["status"] == "FAILED"]
    inventory_value = sum(
        p["landed_cost_cents"] * p["stock_quantity"]
        for p in await db.products.find({}, {"_id": 0}).to_list(1000))
    return {
        "revenue_cents": revenue,
        "orders_count": len(orders),
        "paid_orders_count": len(paid),
        "aov_cents": int(revenue / len(paid)) if paid else 0,
        "gross_profit_cents": gross_profit,
        "gross_margin_pct": round(gross_profit / revenue * 100, 2) if revenue else 0,
        "contribution_profit_cents": contribution,
        "contribution_margin_pct": round(contribution / revenue * 100, 2) if revenue else 0,
        "discounts_cents": discounts,
        "shipping_cents": shipping,
        "payment_fees_cents": fees,
        "customers_count": customers,
        "product_views": sessions,
        "conversion_rate_pct": round(len(paid) / sessions * 100, 2) if sessions else None,
        "products_total": products_total,
        "products_published": published,
        "inventory_value_cents": inventory_value,
        "failed_payments": len(failed),
        "refunds_count": len(refunded),
        "refunds_cents": sum(o["total_cents"] for o in refunded),
        "low_stock": low_stock,
        "top_products": rankings["highest_profit"][:6] or rankings["potential_winners"][:6],
        "potential_winners": rankings["potential_winners"][:6],
        "recent_orders": sorted(orders, key=lambda o: o["created_at"], reverse=True)[:8],
        "data_notes": [
            "Revenue, orders and margins come exclusively from real order records.",
            "Opportunity scores are deterministic estimates from recorded signals, "
            "labelled ASSUMPTION until market evidence is attached.",
        ],
    }


@router.get("/analytics")
async def analytics(staff: dict = Depends(require_staff)):
    orders = await db.orders.find({}, {"_id": 0}).sort([("created_at", 1)]).to_list(5000)
    daily = {}
    for o in orders:
        day = o["created_at"][:10]
        row = daily.setdefault(day, {"date": day, "orders": 0, "revenue_cents": 0,
                                     "contribution_cents": 0})
        row["orders"] += 1
        row["revenue_cents"] += o["total_cents"]
        row["contribution_cents"] += o.get("internal_economics", {}).get(
            "contribution_profit_cents", 0)
    by_category = {}
    for o in orders:
        for item in o["items"]:
            row = by_category.setdefault(item["category"],
                                         {"category": item["category"], "units": 0,
                                          "revenue_cents": 0, "cogs_cents": 0})
            row["units"] += item["quantity"]
            row["revenue_cents"] += item["line_total_cents"]
            row["cogs_cents"] += item["landed_cost_cents"] * item["quantity"]
    funnel = {
        "views": await db.product_events.count_documents({"type": "view"}),
        "cart_adds": await db.product_events.count_documents({"type": "cart_add"}),
        "checkouts_started": await db.orders.count_documents({}),
        "orders_paid": await db.orders.count_documents({"payment_status": "paid"}),
    }
    repeat = {}
    for o in orders:
        repeat[o["customer_email"]] = repeat.get(o["customer_email"], 0) + 1
    repeat_customers = sum(1 for v in repeat.values() if v > 1)
    return {
        "daily": sorted(daily.values(), key=lambda r: r["date"]),
        "by_category": sorted(by_category.values(),
                              key=lambda r: r["revenue_cents"], reverse=True),
        "funnel": funnel,
        "customers": len(repeat),
        "repeat_customers": repeat_customers,
        "repeat_purchase_rate_pct": round(repeat_customers / len(repeat) * 100, 2)
        if repeat else 0,
        "payment_mix": {code: await db.orders.count_documents({"payment_method": code})
                        for code in ("cod", "mobile_money", "bank_transfer", "card")},
    }


@router.get("/profitability")
async def profitability(staff: dict = Depends(require_staff)):
    products = await db.products.find({}, {"_id": 0}).to_list(1000)
    orders = await db.orders.find({"payment_status": "paid"}, {"_id": 0}).to_list(5000)
    sold = {}
    for o in orders:
        share = o["discount_cents"] / max(1, len(o["items"]))
        for item in o["items"]:
            row = sold.setdefault(item["product_id"], {"units": 0, "revenue": 0,
                                                       "discount": 0})
            row["units"] += item["quantity"]
            row["revenue"] += item["line_total_cents"]
            row["discount"] += int(share)
    rows = []
    for p in products:
        actual = sold.get(p["id"], {"units": 0, "revenue": 0, "discount": 0})
        econ = cost_breakdown(p["landed_cost_cents"], p["price_cents"], p["category"],
                              p["weight_g"])
        rows.append({
            "id": p["id"], "sku": p["sku"], "name": p["name"], "category": p["category"],
            "image": p["images"][0] if p["images"] else None,
            "price_cents": p["price_cents"],
            "landed_cost_cents": p["landed_cost_cents"],
            "supplier_cost_cents": p["supplier_cost_cents"],
            "units_sold": actual["units"],
            "revenue_cents": actual["revenue"],
            "discount_cents": actual["discount"],
            "cogs_cents": p["landed_cost_cents"] * actual["units"],
            "shipping_cents": econ["outbound_shipping_cents"],
            "packaging_cents": econ["packaging_cents"] * max(1, actual["units"]),
            "payment_fee_cents": econ["payment_fee_cents"] * max(1, actual["units"]),
            "expected_return_cents": econ["expected_return_cents"] * max(1, actual["units"]),
            "unit_gross_profit_cents": econ["gross_profit_cents"],
            "unit_contribution_cents": econ["contribution_profit_cents"],
            "gross_margin_pct": econ["gross_margin_pct"],
            "contribution_margin_pct": econ["contribution_margin_pct"],
            "total_contribution_cents": econ["contribution_profit_cents"] * actual["units"],
            "stock_quantity": p["stock_quantity"],
            "available_quantity": p["available_quantity"],
            "capital_tied_cents": p["landed_cost_cents"] * p["stock_quantity"],
            "days_of_inventory": days_of_inventory(p["available_quantity"], actual["units"]),
            "stock_alert": stock_alert(p["available_quantity"], p.get("reorder_point", 0),
                                       actual["units"]),
            "margin_alert": econ["contribution_margin_pct"] < MIN_ACCEPTABLE_MARGIN * 100,
            "opportunity_score": p.get("opportunity_score"),
            "opportunity_decision": p.get("opportunity_decision"),
        })
    rows.sort(key=lambda r: r["total_contribution_cents"], reverse=True)
    total_capital = sum(r["capital_tied_cents"] for r in rows) or 1
    recommendations = []
    for r in rows:
        if r["stock_alert"] in ("CRITICAL_STOCK", "REORDER_RECOMMENDED") and r["units_sold"]:
            recommendations.append({"sku": r["sku"], "action": "REORDER",
                                    "reason": f"{r['stock_alert']} with real sales history"})
        elif r["units_sold"] == 0 and r["capital_tied_cents"] / total_capital > 0.06:
            recommendations.append({"sku": r["sku"], "action": "REDUCE_CAPITAL",
                                    "reason": "No sales yet but holding a large share of capital"})
        elif r["margin_alert"]:
            recommendations.append({"sku": r["sku"], "action": "REPRICE_OR_RESOURCE",
                                    "reason": "Contribution margin below minimum threshold"})
    return {"rows": rows, "capital_recommendations": recommendations[:15],
            "total_capital_cents": total_capital}


@router.get("/rankings")
async def admin_rankings(staff: dict = Depends(require_staff)):
    return await build_rankings()


# ------------------------------------------------------------------ products
class ProductBody(BaseModel):
    name: str
    sku: str
    brand: str
    category: str
    subcategory: Optional[str] = ""
    short_description: str = ""
    description: str = ""
    supplier_cost: float = Field(ge=0)
    inbound_shipping: float = Field(0, ge=0)
    price: Optional[float] = None
    stock_quantity: int = Field(0, ge=0)
    weight_g: int = Field(200, ge=1)
    images: List[str] = []
    tags: List[str] = []
    specifications: dict = {}
    includes: List[str] = []
    warranty: str = "12 months limited warranty"
    supplier_name: Optional[str] = None
    competitor_price: Optional[float] = None
    status: str = "candidate"
    signals: dict = {}


@router.get("/products")
async def admin_products(q: Optional[str] = None, status: Optional[str] = None,
                         staff: dict = Depends(require_staff)):
    query = {}
    if status:
        query["status"] = status
    if q:
        query["$or"] = [{"name": {"$regex": q, "$options": "i"}},
                        {"sku": {"$regex": q, "$options": "i"}}]
    items = await db.products.find(query, {"_id": 0}).sort(
        [("opportunity_score", -1)]).to_list(1000)
    return {"items": items, "total": len(items)}


def _derive(body: ProductBody) -> dict:
    cost_c = int(round(body.supplier_cost * 100))
    inbound_c = int(round(body.inbound_shipping * 100))
    landed = landed_cost(cost_c, inbound_c)
    competitor_c = int(round(body.competitor_price * 100)) if body.competitor_price else None
    provisional = calculate_recommended_price(
        landed, body.category, demand_score=body.signals.get("demand", 5),
        competitor_price_cents=competitor_c, weight_g=body.weight_g)
    score = opportunity_score(body.signals, provisional["contribution_margin_pct"],
                              body.weight_g)
    pricing = calculate_recommended_price(
        landed, body.category, demand_score=body.signals.get("demand", 5),
        opportunity_score=score["opportunity_score"],
        competitor_price_cents=competitor_c, weight_g=body.weight_g,
        return_risk=body.signals.get("return_risk", 3))
    price = int(round(body.price * 100)) if body.price else pricing["recommended_price_cents"]
    econ = cost_breakdown(landed, price, body.category, body.weight_g)
    return {"landed": landed, "score": score, "pricing": pricing, "price": price,
            "econ": econ, "cost_c": cost_c, "inbound_c": inbound_c,
            "competitor_c": competitor_c}


@router.post("/products")
async def create_product(body: ProductBody, manager: dict = Depends(require_manager)):
    if await db.products.find_one({"sku": body.sku}):
        raise HTTPException(status_code=400, detail="SKU already exists")
    d = _derive(body)
    now = iso(utcnow())
    product = {
        "id": new_id("prd"), "sku": body.sku, "name": body.name,
        "slug": slugify(body.name), "brand": body.brand, "category": body.category,
        "subcategory": body.subcategory, "short_description": body.short_description,
        "description": body.description or body.short_description,
        "specifications": body.specifications or {"Specifications": "Specification not provided by supplier"},
        "includes": body.includes, "compatibility": "Specification not provided by supplier",
        "warranty": body.warranty, "images": body.images, "tags": body.tags,
        "weight_g": body.weight_g, "supplier_name": body.supplier_name,
        "supplier_sku": body.sku + "-SUP",
        "supplier_cost_cents": d["cost_c"], "inbound_shipping_cents": d["inbound_c"],
        "landed_cost_cents": d["landed"], "price_cents": d["price"],
        "compare_at_cents": d["competitor_c"], "sale_price_cents": None,
        "competitor_price_cents": d["competitor_c"],
        "competitor_price_evidence": "ESTIMATE" if d["competitor_c"] else "UNKNOWN",
        "signal_evidence": "ASSUMPTION", "signals": body.signals,
        "stock_quantity": body.stock_quantity, "reserved_quantity": 0,
        "available_quantity": body.stock_quantity,
        "reorder_point": max(3, body.stock_quantity // 4),
        "opportunity_score": d["score"]["opportunity_score"],
        "opportunity_classification": d["score"]["classification"],
        "opportunity_decision": d["score"]["decision"],
        "risk_level": d["score"]["risk_level"], "risk_index": d["score"]["risk_index"],
        "confidence": d["score"]["confidence"],
        "component_scores": d["score"]["component_scores"],
        "demand_score": body.signals.get("demand"),
        "target_margin_pct": round(target_margin(body.category) * 100, 2),
        "pricing_flags": d["pricing"]["flags"],
        "lifecycle_status": "Researching", "status": body.status,
        "featured": False,
        "seo": {"title": f"{body.name} | SomTech",
                "description": body.short_description[:155], "keywords": body.tags},
        "created_at": now, "updated_at": now,
    }
    await db.products.insert_one(dict(product))
    await audit(manager, "product.create", "product", product["id"], {"sku": body.sku})
    return product


@router.patch("/products/{product_id}")
async def update_product(product_id: str, payload: dict,
                         manager: dict = Depends(require_manager)):
    product = await db.products.find_one({"id": product_id}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    allowed = {"name", "brand", "category", "subcategory", "short_description",
               "description", "specifications", "includes", "warranty", "images",
               "tags", "status", "featured", "price_cents", "sale_price_cents",
               "reorder_point", "supplier_cost_cents", "inbound_shipping_cents",
               "lifecycle_status", "competitor_price_cents", "signals"}
    update = {k: v for k, v in payload.items() if k in allowed}
    if not update:
        raise HTTPException(status_code=400, detail="No updatable fields supplied")
    if "name" in update:
        update["slug"] = slugify(update["name"])
    if {"supplier_cost_cents", "inbound_shipping_cents"} & set(update):
        cost = update.get("supplier_cost_cents", product["supplier_cost_cents"])
        inbound = update.get("inbound_shipping_cents", product["inbound_shipping_cents"])
        new_landed = landed_cost(cost, inbound)
        update["landed_cost_cents"] = new_landed
        econ = cost_breakdown(new_landed, update.get("price_cents", product["price_cents"]),
                              product["category"], product["weight_g"])
        if econ["contribution_margin_pct"] < MIN_ACCEPTABLE_MARGIN * 100:
            await db.alerts.insert_one({
                "id": new_id("alt"), "type": "MARGIN_ALERT", "product_id": product_id,
                "sku": product["sku"],
                "message": f"Contribution margin fell to {econ['contribution_margin_pct']}%",
                "created_at": iso(utcnow()), "resolved": False})
        await db.price_history.insert_one({
            "id": new_id("phs"), "product_id": product_id,
            "landed_cost_cents": new_landed,
            "price_cents": update.get("price_cents", product["price_cents"]),
            "created_at": iso(utcnow())})
    if "signals" in update:
        econ = cost_breakdown(product["landed_cost_cents"],
                              update.get("price_cents", product["price_cents"]),
                              product["category"], product["weight_g"])
        score = opportunity_score(update["signals"], econ["contribution_margin_pct"],
                                  product["weight_g"])
        update.update({"opportunity_score": score["opportunity_score"],
                       "opportunity_classification": score["classification"],
                       "opportunity_decision": score["decision"],
                       "risk_level": score["risk_level"],
                       "risk_index": score["risk_index"],
                       "confidence": score["confidence"],
                       "component_scores": score["component_scores"]})
    update["updated_at"] = iso(utcnow())
    await db.products.update_one({"id": product_id}, {"$set": update})
    await audit(manager, "product.update", "product", product_id,
                {"fields": list(update.keys())})
    return await db.products.find_one({"id": product_id}, {"_id": 0})


@router.delete("/products/{product_id}")
async def delete_product(product_id: str, admin: dict = Depends(require_admin)):
    product = await db.products.find_one({"id": product_id}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product.get("reserved_quantity", 0) > 0:
        raise HTTPException(status_code=409,
                            detail="Cannot delete a product with active reservations")
    await db.products.update_one({"id": product_id},
                                {"$set": {"status": "discontinued",
                                          "lifecycle_status": "Discontinued",
                                          "updated_at": iso(utcnow())}})
    await audit(admin, "product.discontinue", "product", product_id, {"sku": product["sku"]})
    return {"ok": True, "status": "discontinued"}


# ------------------------------------------------------------------ inventory
class StockBody(BaseModel):
    delta: int
    reason: str = "manual_adjustment"


@router.get("/inventory")
async def inventory(staff: dict = Depends(require_staff)):
    products = await db.products.find({}, {"_id": 0}).to_list(1000)
    rows = []
    for p in products:
        rows.append({
            "id": p["id"], "sku": p["sku"], "name": p["name"],
            "category": p["category"],
            "stock_quantity": p["stock_quantity"],
            "reserved_quantity": p["reserved_quantity"],
            "available_quantity": p["available_quantity"],
            "reorder_point": p.get("reorder_point", 0),
            "units_sold": p.get("units_sold", 0),
            "days_of_inventory": days_of_inventory(p["available_quantity"],
                                                   p.get("units_sold", 0)),
            "alert": stock_alert(p["available_quantity"], p.get("reorder_point", 0),
                                 p.get("units_sold", 0)),
            "capital_tied_cents": p["landed_cost_cents"] * p["stock_quantity"],
            "landed_cost_cents": p["landed_cost_cents"],
        })
    reservations = await db.inventory_reservations.find(
        {"status": "ACTIVE"}, {"_id": 0}).to_list(200)
    movements = await db.inventory_movements.find({}, {"_id": 0}).sort(
        [("created_at", -1)]).limit(50).to_list(50)
    return {"rows": rows, "active_reservations": reservations, "movements": movements}


@router.post("/inventory/{product_id}/adjust")
async def adjust_stock(product_id: str, body: StockBody,
                       manager: dict = Depends(require_manager)):
    product = await db.products.find_one({"id": product_id}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if product["stock_quantity"] + body.delta < product["reserved_quantity"]:
        raise HTTPException(status_code=409,
                            detail="Adjustment would take stock below reserved quantity")
    await db.products.update_one({"id": product_id}, {"$inc": {
        "stock_quantity": body.delta, "available_quantity": body.delta}})
    await record_movement(product_id, body.reason.upper(), body.delta, manager["email"])
    await audit(manager, "inventory.adjust", "product", product_id,
                {"delta": body.delta, "reason": body.reason})
    return await db.products.find_one({"id": product_id}, {"_id": 0})


# ------------------------------------------------------------------ orders
class StatusBody(BaseModel):
    status: str
    note: str = ""
    tracking_number: Optional[str] = None
    carrier: Optional[str] = None


@router.get("/orders")
async def admin_orders(status: Optional[str] = None, q: Optional[str] = None,
                       staff: dict = Depends(require_staff)):
    query = {}
    if status:
        query["status"] = status
    if q:
        query["$or"] = [{"order_number": {"$regex": q, "$options": "i"}},
                        {"customer_email": {"$regex": q, "$options": "i"}},
                        {"customer_name": {"$regex": q, "$options": "i"}}]
    items = await db.orders.find(query, {"_id": 0}).sort(
        [("created_at", -1)]).to_list(1000)
    return {"items": items, "total": len(items),
            "states": ORDER_STATES, "transitions": TRANSITIONS}


@router.get("/orders/{order_number}")
async def admin_order(order_number: str, staff: dict = Depends(require_staff)):
    order = await db.orders.find_one({"order_number": order_number}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    order["history"] = await db.order_status_history.find(
        {"order_id": order["id"]}, {"_id": 0}).sort([("created_at", 1)]).to_list(50)
    order["payment"] = await db.payments.find_one({"order_id": order["id"]}, {"_id": 0})
    return order


@router.patch("/orders/{order_number}/status")
async def set_order_status(order_number: str, body: StatusBody,
                           staff: dict = Depends(require_staff)):
    order = await db.orders.find_one({"order_number": order_number}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if body.status not in ORDER_STATES:
        raise HTTPException(status_code=400, detail="Unknown status")
    extra = {}
    if body.tracking_number:
        extra["tracking_number"] = body.tracking_number
    if body.carrier:
        extra["carrier"] = body.carrier
    if body.status == "SHIPPED":
        extra["shipped_at"] = iso(utcnow())
    if body.status == "DELIVERED":
        extra["delivered_at"] = iso(utcnow())
        if order["payment_method"] == "cod" and order.get("payment_status") != "paid":
            extra["payment_status"] = "paid"
            for item in order["items"]:
                await db.products.update_one({"id": item["product_id"]}, {"$inc": {
                    "units_sold": item["quantity"],
                    "revenue_cents": item["line_total_cents"]}})
    if body.status == "CANCELLED":
        reservation = await db.inventory_reservations.find_one(
            {"order_id": order["id"], "status": "ACTIVE"}, {"_id": 0})
        if reservation:
            for line in reservation["items"]:
                await release_stock(line["product_id"], line["quantity"])
                await record_movement(line["product_id"], "RELEASED_CANCELLED",
                                      line["quantity"], order_number)
            await db.inventory_reservations.update_one(
                {"id": reservation["id"]}, {"$set": {"status": "CANCELLED"}})
    if extra:
        await db.orders.update_one({"id": order["id"]}, {"$set": extra})
    await transition_order(order, body.status, staff, body.note)
    await audit(staff, "order.status", "order", order["id"], {"status": body.status})
    await db.notifications.insert_one({
        "id": new_id("ntf"), "template": f"order_{body.status.lower()}",
        "to": order["customer_email"], "order_number": order_number,
        "status": "queued", "created_at": iso(utcnow())})
    return await db.orders.find_one({"id": order["id"]}, {"_id": 0})


class VerifyPaymentBody(BaseModel):
    reference: str = ""


@router.post("/orders/{order_number}/verify-payment")
async def verify_payment(order_number: str, body: VerifyPaymentBody,
                         manager: dict = Depends(require_manager)):
    """Manual reconciliation for mobile money / bank transfer / COD."""
    order = await db.orders.find_one({"order_number": order_number}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    reference = body.reference or order.get("payment_reference") or "manual"
    updated = await confirm_order_payment(order, order["payment_method"], reference, manager)
    await audit(manager, "payment.verify", "order", order["id"], {"reference": reference})
    return updated


class RefundBody(BaseModel):
    amount: Optional[float] = None
    reason: str = Field(min_length=3, max_length=300)
    restock: bool = True


@router.post("/orders/{order_number}/refund")
async def refund_order(order_number: str, body: RefundBody,
                       manager: dict = Depends(require_manager)):
    order = await db.orders.find_one({"order_number": order_number}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    amount = int(round(body.amount * 100)) if body.amount else order["total_cents"]
    if amount > order["total_cents"]:
        raise HTTPException(status_code=400, detail="Refund exceeds order total")
    if order["status"] not in ("PAID", "PROCESSING", "PACKED", "SHIPPED",
                              "OUT_FOR_DELIVERY", "DELIVERED", "REFUND_PENDING"):
        raise HTTPException(status_code=409,
                            detail=f"Cannot refund an order in status {order['status']}")
    if order["status"] != "REFUND_PENDING":
        await transition_order(order, "REFUND_PENDING", manager, body.reason)
    await db.refunds.insert_one({
        "id": new_id("ref"), "order_id": order["id"], "order_number": order_number,
        "amount_cents": amount, "reason": body.reason, "status": "processed",
        "created_by": manager["email"], "created_at": iso(utcnow())})
    if body.restock:
        for item in order["items"]:
            await db.products.update_one({"id": item["product_id"]}, {"$inc": {
                "stock_quantity": item["quantity"],
                "available_quantity": item["quantity"],
                "units_sold": -item["quantity"],
                "revenue_cents": -item["line_total_cents"]}})
            await record_movement(item["product_id"], "RESTOCK_REFUND",
                                  item["quantity"], order_number)
    await db.orders.update_one({"id": order["id"]}, {"$set": {
        "payment_status": "refunded", "refunded_cents": amount}})
    await transition_order(order, "REFUNDED", manager, body.reason)
    await audit(manager, "order.refund", "order", order["id"], {"amount_cents": amount})
    return await db.orders.find_one({"id": order["id"]}, {"_id": 0})


# ------------------------------------------------------------------ product research
class ResearchBody(BaseModel):
    product_name: str
    category: str
    brand: Optional[str] = ""
    product_url: Optional[str] = None
    supplier_url: Optional[str] = None
    country_of_origin: Optional[str] = "CN"
    supplier_cost: float = Field(ge=0)
    shipping_estimate: float = Field(0, ge=0)
    weight_g: int = Field(200, ge=1)
    competitor_price: Optional[float] = None
    evidence_type: str = "ASSUMPTION"
    evidence_notes: Optional[str] = None
    evidence_source_url: Optional[str] = None
    signals: dict = {}


@router.post("/research/evaluate")
async def evaluate_research(body: ResearchBody, staff: dict = Depends(require_staff)):
    """Deterministic evaluation. No market data is invented anywhere."""
    cost_c = int(round(body.supplier_cost * 100))
    ship_c = int(round(body.shipping_estimate * 100))
    landed = landed_cost(cost_c, ship_c)
    competitor_c = int(round(body.competitor_price * 100)) if body.competitor_price else None
    provisional = calculate_recommended_price(
        landed, body.category, demand_score=body.signals.get("demand", 5),
        competitor_price_cents=competitor_c, weight_g=body.weight_g)
    score = opportunity_score(body.signals, provisional["contribution_margin_pct"],
                              body.weight_g)
    pricing = calculate_recommended_price(
        landed, body.category, demand_score=body.signals.get("demand", 5),
        opportunity_score=score["opportunity_score"],
        competitor_price_cents=competitor_c, weight_g=body.weight_g,
        return_risk=body.signals.get("return_risk", 3))
    econ = cost_breakdown(landed, pricing["recommended_price_cents"], body.category,
                          body.weight_g)
    qty = recommended_initial_quantity(score["opportunity_score"], landed,
                                       score["risk_index"])
    recommended_status = {"BUY": "Approved", "TEST": "Testing",
                          "WATCH": "Candidate", "REJECT": "Researching"}[score["decision"]]
    return {
        "input": body.model_dump(),
        "landed_cost_cents": landed,
        "recommended_price_cents": pricing["recommended_price_cents"],
        "applied_target_margin_pct": pricing["applied_target_margin_pct"],
        "gross_profit_cents": econ["gross_profit_cents"],
        "gross_margin_pct": econ["gross_margin_pct"],
        "contribution_profit_cents": econ["contribution_profit_cents"],
        "contribution_margin_pct": econ["contribution_margin_pct"],
        "estimated_net_profit_cents": econ["estimated_net_profit_cents"],
        "estimated_net_margin_pct": econ["estimated_net_margin_pct"],
        "cost_breakdown": econ,
        "flags": pricing["flags"],
        "requires_admin_approval": pricing["requires_admin_approval"],
        "recommended_stock_quantity": qty,
        "expected_profit_at_quantity_cents": econ["contribution_profit_cents"] * qty,
        "recommended_status": recommended_status,
        "evidence_type": body.evidence_type,
        "evidence_source_url": body.evidence_source_url,
        **score,
    }


@router.post("/research")
async def save_research(body: ResearchBody, staff: dict = Depends(require_staff)):
    result = await evaluate_research(body, staff)
    record = {"id": new_id("res"), "created_by": staff["email"],
              "status": result["recommended_status"],
              "created_at": iso(utcnow()), "updated_at": iso(utcnow()),
              "freshness_days": 30, **result}
    await db.product_research.insert_one(dict(record))
    await audit(staff, "research.create", "product_research", record["id"],
                {"product": body.product_name})
    return record


@router.get("/research")
async def list_research(staff: dict = Depends(require_staff)):
    items = await db.product_research.find({}, {"_id": 0}).sort(
        [("opportunity_score", -1)]).to_list(500)
    now = utcnow()
    for item in items:
        age_days = (now - parse_dt(item["created_at"])).days
        item["age_days"] = age_days
        item["data_freshness"] = "MARKET_DATA_STALE" if age_days > item.get(
            "freshness_days", 30) else "FRESH"
    return {"items": items}


class ResearchStatusBody(BaseModel):
    status: str


RESEARCH_STATES = ["Researching", "Candidate", "Approved", "Published", "Testing",
                   "Winning Product", "Slow Moving", "Discontinued"]


@router.patch("/research/{research_id}")
async def update_research(research_id: str, body: ResearchStatusBody,
                          manager: dict = Depends(require_manager)):
    if body.status not in RESEARCH_STATES:
        raise HTTPException(status_code=400, detail="Unknown research status")
    result = await db.product_research.update_one(
        {"id": research_id}, {"$set": {"status": body.status,
                                       "updated_at": iso(utcnow())}})
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="Research record not found")
    await audit(manager, "research.status", "product_research", research_id,
                {"status": body.status})
    return await db.product_research.find_one({"id": research_id}, {"_id": 0})


# ------------------------------------------------------------------ suppliers / coupons / misc
@router.get("/suppliers")
async def suppliers(staff: dict = Depends(require_staff)):
    items = await db.suppliers.find({}, {"_id": 0}).to_list(200)
    for s in items:
        s["product_count"] = await db.products.count_documents({"supplier_name": s["name"]})
    return {"items": items}


class SupplierBody(BaseModel):
    name: str
    country: str
    currency: str = "USD"
    rating: float = Field(4.0, ge=0, le=5)
    moq: int = 1
    lead_time_days: int = 14
    channel: str = "international"
    url: Optional[str] = None


@router.post("/suppliers")
async def create_supplier(body: SupplierBody, manager: dict = Depends(require_manager)):
    doc = {"id": new_id("sup"), **body.model_dump(),
           "last_verified_at": iso(utcnow()), "created_at": iso(utcnow())}
    await db.suppliers.insert_one(dict(doc))
    await audit(manager, "supplier.create", "supplier", doc["id"], {"name": body.name})
    return doc


@router.get("/coupons")
async def coupons(staff: dict = Depends(require_staff)):
    return {"items": await db.coupons.find({}, {"_id": 0}).to_list(200)}


class CouponBody(BaseModel):
    code: str
    type: str
    value: float = 0
    min_order: float = 0
    usage_limit: Optional[int] = None
    per_customer_limit: int = 1
    first_order_only: bool = False
    categories: List[str] = []


@router.post("/coupons")
async def create_coupon(body: CouponBody, manager: dict = Depends(require_manager)):
    if body.type not in ("percentage", "fixed", "free_shipping"):
        raise HTTPException(status_code=400, detail="Invalid coupon type")
    if await db.coupons.find_one({"code": body.code.upper()}):
        raise HTTPException(status_code=400, detail="Coupon code already exists")
    doc = {"id": new_id("cpn"), "code": body.code.upper(), "type": body.type,
           "value": int(body.value * 100) if body.type == "fixed" else body.value,
           "min_order_cents": int(body.min_order * 100),
           "usage_limit": body.usage_limit,
           "per_customer_limit": body.per_customer_limit,
           "first_order_only": body.first_order_only, "categories": body.categories,
           "used_count": 0, "active": True, "expires_at": None,
           "created_at": iso(utcnow())}
    await db.coupons.insert_one(dict(doc))
    await audit(manager, "coupon.create", "coupon", doc["id"], {"code": doc["code"]})
    return doc


@router.patch("/coupons/{coupon_id}/toggle")
async def toggle_coupon(coupon_id: str, manager: dict = Depends(require_manager)):
    coupon = await db.coupons.find_one({"id": coupon_id}, {"_id": 0})
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")
    await db.coupons.update_one({"id": coupon_id},
                               {"$set": {"active": not coupon["active"]}})
    return {"ok": True, "active": not coupon["active"]}


@router.get("/customers")
async def customers(staff: dict = Depends(require_staff)):
    users = await db.users.find({}, {"_id": 0, "password_hash": 0}).to_list(1000)
    for u in users:
        orders = await db.orders.find({"customer_email": u["email"]}, {"_id": 0}).to_list(200)
        paid = [o for o in orders if o.get("payment_status") == "paid"]
        u["orders_count"] = len(orders)
        u["lifetime_value_cents"] = sum(o["total_cents"] for o in paid)
        u["last_order_at"] = max((o["created_at"] for o in orders), default=None)
    return {"items": sorted(users, key=lambda u: u["lifetime_value_cents"], reverse=True)}


@router.get("/alerts")
async def alerts(staff: dict = Depends(require_staff)):
    margin_alerts = await db.alerts.find({"resolved": False}, {"_id": 0}).to_list(200)
    rankings = await build_rankings()
    return {"margin_alerts": margin_alerts, "stock_alerts": rankings["low_stock"]}


@router.get("/audit-logs")
async def audit_logs(limit: int = Query(100, le=500),
                     admin: dict = Depends(require_manager)):
    items = await db.audit_logs.find({}, {"_id": 0}).sort(
        [("created_at", -1)]).limit(limit).to_list(limit)
    return {"items": items}


@router.get("/notifications")
async def notifications(staff: dict = Depends(require_staff)):
    items = await db.notifications.find({}, {"_id": 0}).sort(
        [("created_at", -1)]).limit(200).to_list(200)
    return {"items": items}


# ------------------------------------------------------------------ CSV import
REQUIRED_CSV = ["SKU", "Name", "Category", "Brand", "Supplier Cost", "Stock"]


@router.post("/products/import")
async def import_products(dry_run: bool = True, file: UploadFile = File(...),
                          manager: dict = Depends(require_manager)):
    raw = (await file.read()).decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(raw))
    missing_headers = [h for h in REQUIRED_CSV if h not in (reader.fieldnames or [])]
    if missing_headers:
        raise HTTPException(status_code=400,
                            detail=f"Missing CSV columns: {', '.join(missing_headers)}")
    valid, invalid, warnings = [], [], []
    seen = set()
    for index, row in enumerate(reader, start=2):
        errors = []
        sku = (row.get("SKU") or "").strip()
        name = (row.get("Name") or "").strip()
        if not sku:
            errors.append("SKU is required")
        if sku in seen:
            errors.append("Duplicate SKU inside this file")
        if not name:
            errors.append("Name is required")
        if await db.products.find_one({"sku": sku}):
            errors.append("SKU already exists in the catalogue")
        try:
            cost = float(row.get("Supplier Cost") or 0)
            if cost <= 0:
                errors.append("Supplier Cost must be greater than 0")
        except ValueError:
            cost = 0
            errors.append("Supplier Cost is not a number")
        try:
            stock = int(float(row.get("Stock") or 0))
        except ValueError:
            stock = 0
            errors.append("Stock is not a number")
        category = (row.get("Category") or "").strip()
        if not await db.categories.find_one({"slug": category}):
            errors.append(f"Unknown category '{category}'")
        if not (row.get("Description") or "").strip():
            warnings.append({"row": index, "sku": sku,
                             "message": "No description supplied - product page will be thin"})
        if not (row.get("Image URL") or "").strip():
            warnings.append({"row": index, "sku": sku, "message": "No image URL supplied"})
        if errors:
            invalid.append({"row": index, "sku": sku, "errors": errors})
            continue
        seen.add(sku)
        valid.append({
            "row": index, "sku": sku, "name": name, "category": category,
            "brand": (row.get("Brand") or "Unbranded").strip(),
            "supplier_cost": cost,
            "shipping_cost": float(row.get("Shipping Cost") or 0),
            "stock": stock,
            "retail_price": float(row["Retail Price"]) if row.get("Retail Price") else None,
            "description": (row.get("Description") or "").strip(),
            "image_url": (row.get("Image URL") or "").strip(),
            "warranty": (row.get("Warranty") or "12 months limited warranty").strip(),
            "status": (row.get("Status") or "candidate").strip(),
        })
    imported = []
    if not dry_run and valid:
        for v in valid:
            body = ProductBody(
                name=v["name"], sku=v["sku"], brand=v["brand"], category=v["category"],
                short_description=v["description"][:200], description=v["description"],
                supplier_cost=v["supplier_cost"], inbound_shipping=v["shipping_cost"],
                price=v["retail_price"], stock_quantity=v["stock"],
                images=[v["image_url"]] if v["image_url"] else [],
                warranty=v["warranty"], status=v["status"])
            created = await create_product(body, manager)
            imported.append(created["sku"])
    return {"dry_run": dry_run, "valid_rows": valid, "invalid_rows": invalid,
            "warnings": warnings, "imported": imported,
            "summary": {"valid": len(valid), "invalid": len(invalid),
                        "warnings": len(warnings)}}
