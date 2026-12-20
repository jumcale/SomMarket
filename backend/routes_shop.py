"""Storefront: catalogue, search, cart, wishlist, reviews, rankings, tracking."""
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Request, Response, Depends, Query
from pydantic import BaseModel, Field, EmailStr

from core import (db, new_id, iso, utcnow, optional_user, current_user)
from engine import (performance_score, days_of_inventory, stock_alert, cost_breakdown)
from commerce import (get_or_create_cart, hydrate_cart, compute_totals, validate_coupon)

router = APIRouter(tags=["shop"])

PUBLIC_HIDE = {"_id": 0, "supplier_name": 0, "supplier_sku": 0, "supplier_cost_cents": 0,
               "inbound_shipping_cents": 0, "landed_cost_cents": 0, "signals": 0,
               "component_scores": 0, "risk_index": 0, "target_margin_pct": 0,
               "pricing_flags": 0, "opportunity_score": 0, "opportunity_classification": 0,
               "opportunity_decision": 0, "risk_level": 0, "confidence": 0,
               "demand_score": 0, "signal_evidence": 0,
               # sales performance and operations data are internal too
               "revenue_cents": 0, "units_sold": 0, "views": 0, "cart_adds": 0,
               "competitor_price_cents": 0, "competitor_price_evidence": 0,
               "stock_quantity": 0, "reserved_quantity": 0, "reorder_point": 0,
               "lifecycle_status": 0}

SORTS = {
    "relevance": [("featured", -1), ("created_at", -1)],
    "newest": [("created_at", -1)],
    "price_asc": [("price_cents", 1)],
    "price_desc": [("price_cents", -1)],
    "popularity": [("units_sold", -1), ("views", -1)],
    "rating": [("rating_average", -1)],
}


# ------------------------------------------------------------------ catalogue
@router.get("/categories")
async def list_categories():
    cats = await db.categories.find({}, {"_id": 0}).to_list(100)
    for c in cats:
        c["product_count"] = await db.products.count_documents(
            {"category": c["slug"], "status": "published"})
    return cats


@router.get("/products")
async def list_products(
    q: Optional[str] = None,
    category: Optional[str] = None,
    brand: Optional[str] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    in_stock: Optional[bool] = None,
    min_rating: Optional[float] = None,
    tag: Optional[str] = None,
    sort: str = "relevance",
    page: int = Query(1, ge=1),
    limit: int = Query(24, ge=1, le=60),
):
    query = {"status": "published"}
    if category:
        query["category"] = category
    if brand:
        query["brand"] = {"$in": brand.split(",")}
    if tag:
        query["tags"] = tag
    if in_stock:
        query["available_quantity"] = {"$gt": 0}
    if min_price is not None or max_price is not None:
        price = {}
        if min_price is not None:
            price["$gte"] = int(min_price * 100)
        if max_price is not None:
            price["$lte"] = int(max_price * 100)
        query["price_cents"] = price
    if min_rating:
        query["rating_average"] = {"$gte": min_rating}
    if q:
        query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"brand": {"$regex": q, "$options": "i"}},
            {"tags": {"$regex": q, "$options": "i"}},
            {"short_description": {"$regex": q, "$options": "i"}},
            {"sku": {"$regex": q, "$options": "i"}},
        ]
    total = await db.products.count_documents(query)
    cursor = db.products.find(query, PUBLIC_HIDE).sort(
        SORTS.get(sort, SORTS["relevance"])).skip((page - 1) * limit).limit(limit)
    items = await cursor.to_list(limit)

    facet_query = {k: v for k, v in query.items()
                   if k not in ("brand", "price_cents", "available_quantity")}
    brands = await db.products.distinct("brand", facet_query)
    cats = await db.products.distinct("category", facet_query)
    prices = await db.products.find(facet_query, {"_id": 0, "price_cents": 1}).to_list(500)
    price_values = [p["price_cents"] for p in prices] or [0]
    return {
        "items": items, "total": total, "page": page, "limit": limit,
        "pages": max(1, (total + limit - 1) // limit),
        "facets": {
            "brands": sorted(brands), "categories": sorted(cats),
            "price_min_cents": min(price_values), "price_max_cents": max(price_values),
        },
    }


@router.get("/products/{slug}")
async def get_product(slug: str):
    product = await db.products.find_one({"slug": slug, "status": "published"}, PUBLIC_HIDE)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    await db.products.update_one({"slug": slug}, {"$inc": {"views": 1}})
    await db.product_events.insert_one({
        "id": new_id("evt"), "product_id": product["id"], "type": "view",
        "created_at": iso(utcnow())})

    related = await db.products.find(
        {"category": product["category"], "status": "published",
         "id": {"$ne": product["id"]}}, PUBLIC_HIDE).limit(4).to_list(4)
    # Rule-based "frequently bought together": complementary categories
    complements = {
        "phone-accessories": ["chargers-power", "cables-adapters", "power-banks"],
        "chargers-power": ["cables-adapters", "power-banks", "phone-accessories"],
        "cables-adapters": ["chargers-power", "laptop-accessories"],
        "laptop-accessories": ["keyboards-mice", "cables-adapters", "storage"],
        "keyboards-mice": ["laptop-accessories", "gaming"],
        "audio": ["cables-adapters", "chargers-power"],
        "webcams-microphones": ["laptop-accessories", "audio"],
        "storage": ["laptop-accessories", "cables-adapters"],
        "networking": ["cables-adapters", "chargers-power"],
        "gaming": ["keyboards-mice", "audio"],
        "power-banks": ["cables-adapters", "chargers-power"],
        "smart-home": ["networking", "chargers-power"],
    }.get(product["category"], ["cables-adapters"])
    fbt = await db.products.find(
        {"category": {"$in": complements}, "status": "published",
         "available_quantity": {"$gt": 0}}, PUBLIC_HIDE
    ).sort([("featured", -1), ("views", -1)]).limit(3).to_list(3)

    reviews = await db.reviews.find({"product_id": product["id"], "published": True},
                                    {"_id": 0}).sort([("created_at", -1)]).limit(20).to_list(20)
    bundles = await db.bundles.find({"product_ids": product["id"], "active": True},
                                    {"_id": 0}).to_list(5)
    return {"product": product, "related": related, "frequently_bought_together": fbt,
            "reviews": reviews, "bundles": bundles,
            "review_count": len(reviews),
            "rating_average": round(sum(r["rating"] for r in reviews) / len(reviews), 2)
            if reviews else None}


@router.get("/home")
async def homepage():
    published = {"status": "published"}
    featured = await db.products.find({**published, "featured": True}, PUBLIC_HIDE
                                      ).limit(8).to_list(8)
    new_arrivals = await db.products.find(published, PUBLIC_HIDE).sort(
        [("created_at", -1)]).limit(8).to_list(8)
    deals = await db.products.find(
        {**published, "compare_at_cents": {"$ne": None}}, PUBLIC_HIDE
    ).sort([("price_cents", 1)]).limit(8).to_list(8)
    # Best sellers require real order data. Falls back to "Popular Pick" signal.
    best = await db.products.find({**published, "units_sold": {"$gt": 0}}, PUBLIC_HIDE
                                  ).sort([("units_sold", -1)]).limit(8).to_list(8)
    trending = await db.products.find({**published, "views": {"$gt": 0}}, PUBLIC_HIDE
                                      ).sort([("views", -1)]).limit(8).to_list(8)
    categories = await list_categories()
    bundles = await db.bundles.find({"active": True}, {"_id": 0}).to_list(10)
    return {
        "featured": featured, "new_arrivals": new_arrivals, "deals": deals,
        "best_sellers": best, "best_sellers_available": bool(best),
        "trending": trending, "categories": categories, "bundles": bundles,
        "labels": {"best_sellers_note":
                   "Best sellers are ranked from real completed orders only." if best
                   else "No sales history yet - showing Popular Picks based on catalogue signals."},
    }


@router.get("/bundles")
async def list_bundles():
    return await db.bundles.find({"active": True}, {"_id": 0}).to_list(20)


@router.get("/bundles/{slug}")
async def get_bundle(slug: str):
    bundle = await db.bundles.find_one({"slug": slug, "active": True}, {"_id": 0})
    if not bundle:
        raise HTTPException(status_code=404, detail="Bundle not found")
    return bundle


@router.get("/shipping-methods")
async def shipping_methods():
    return await db.shipping_methods.find({"active": True}, {"_id": 0}).sort(
        [("cost_cents", 1)]).to_list(20)


# ------------------------------------------------------------------ cart
CART_HEADER = "X-Cart-Token"


class CartItemBody(BaseModel):
    product_id: str
    quantity: int = Field(1, ge=1, le=25)
    variant: Optional[str] = None


class QtyBody(BaseModel):
    quantity: int = Field(ge=0, le=25)


async def _cart_response(cart: dict, response: Response) -> dict:
    cart = await hydrate_cart(cart)
    response.headers[CART_HEADER] = cart["token"]
    subtotal = sum(l["line_total_cents"] for l in cart["lines"])
    return {
        "token": cart["token"], "lines": cart["lines"], "removed": cart["removed"],
        "coupon_code": cart.get("coupon_code"),
        "subtotal_cents": subtotal,
        "item_count": sum(l["quantity"] for l in cart["lines"]),
        "free_shipping_threshold_cents": 7500,
    }


@router.get("/cart")
async def get_cart(request: Request, response: Response,
                   user: Optional[dict] = Depends(optional_user)):
    cart = await get_or_create_cart(request.headers.get(CART_HEADER), user)
    return await _cart_response(cart, response)


@router.post("/cart/items")
async def add_to_cart(body: CartItemBody, request: Request, response: Response,
                      user: Optional[dict] = Depends(optional_user)):
    product = await db.products.find_one(
        {"id": body.product_id, "status": "published"}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="Product not available")
    cart = await get_or_create_cart(request.headers.get(CART_HEADER), user)
    items = cart.get("items", [])
    for item in items:
        if item["product_id"] == body.product_id and item.get("variant") == body.variant:
            item["quantity"] = min(25, item["quantity"] + body.quantity)
            break
    else:
        items.append({"product_id": body.product_id, "quantity": body.quantity,
                      "variant": body.variant})
    if sum(i["quantity"] for i in items if i["product_id"] == body.product_id) > \
            product["available_quantity"]:
        raise HTTPException(
            status_code=409,
            detail=f"Only {product['available_quantity']} unit(s) available")
    await db.carts.update_one({"id": cart["id"]},
                             {"$set": {"items": items, "updated_at": iso(utcnow())}})
    cart["items"] = items
    await db.products.update_one({"id": body.product_id}, {"$inc": {"cart_adds": 1}})
    await db.product_events.insert_one({
        "id": new_id("evt"), "product_id": body.product_id, "type": "cart_add",
        "created_at": iso(utcnow())})
    return await _cart_response(cart, response)


@router.patch("/cart/items/{product_id}")
async def update_cart_item(product_id: str, body: QtyBody, request: Request,
                           response: Response,
                           user: Optional[dict] = Depends(optional_user)):
    cart = await get_or_create_cart(request.headers.get(CART_HEADER), user)
    items = [i for i in cart.get("items", []) if i["product_id"] != product_id]
    if body.quantity > 0:
        product = await db.products.find_one({"id": product_id}, {"_id": 0})
        if not product:
            raise HTTPException(status_code=404, detail="Product not found")
        if body.quantity > product["available_quantity"]:
            raise HTTPException(status_code=409,
                                detail=f"Only {product['available_quantity']} available")
        items.append({"product_id": product_id, "quantity": body.quantity, "variant": None})
    await db.carts.update_one({"id": cart["id"]},
                             {"$set": {"items": items, "updated_at": iso(utcnow())}})
    cart["items"] = items
    return await _cart_response(cart, response)


@router.delete("/cart/items/{product_id}")
async def remove_cart_item(product_id: str, request: Request, response: Response,
                           user: Optional[dict] = Depends(optional_user)):
    cart = await get_or_create_cart(request.headers.get(CART_HEADER), user)
    items = [i for i in cart.get("items", []) if i["product_id"] != product_id]
    await db.carts.update_one({"id": cart["id"]},
                             {"$set": {"items": items, "updated_at": iso(utcnow())}})
    cart["items"] = items
    return await _cart_response(cart, response)


class CouponBody(BaseModel):
    code: Optional[str] = None


@router.post("/cart/coupon")
async def set_cart_coupon(body: CouponBody, request: Request, response: Response,
                          user: Optional[dict] = Depends(optional_user)):
    cart = await get_or_create_cart(request.headers.get(CART_HEADER), user)
    cart = await hydrate_cart(cart)
    code = (body.code or "").strip().upper()
    if code:
        subtotal = sum(l["line_total_cents"] for l in cart["lines"])
        await validate_coupon(code, subtotal, [l["category"] for l in cart["lines"]], user)
    await db.carts.update_one({"id": cart["id"]},
                             {"$set": {"coupon_code": code or None}})
    cart["coupon_code"] = code or None
    return await _cart_response(cart, response)


class QuoteBody(BaseModel):
    shipping_method: str = "local_delivery"
    payment_method: str = "cod"
    coupon_code: Optional[str] = None


@router.post("/cart/quote")
async def cart_quote(body: QuoteBody, request: Request,
                     user: Optional[dict] = Depends(optional_user)):
    cart = await get_or_create_cart(request.headers.get(CART_HEADER), user)
    cart = await hydrate_cart(cart)
    totals = await compute_totals(cart["lines"], body.shipping_method,
                                  body.payment_method, body.coupon_code or cart.get("coupon_code"),
                                  user)
    totals.pop("internal_economics", None)
    return {"lines": cart["lines"], **totals}


# ------------------------------------------------------------------ wishlist
@router.get("/wishlist")
async def get_wishlist(user: dict = Depends(current_user)):
    doc = await db.wishlists.find_one({"user_id": user["id"]}, {"_id": 0})
    ids = doc["product_ids"] if doc else []
    products = await db.products.find({"id": {"$in": ids}}, PUBLIC_HIDE).to_list(100)
    return {"items": products}


@router.post("/wishlist/{product_id}")
async def toggle_wishlist(product_id: str, user: dict = Depends(current_user)):
    doc = await db.wishlists.find_one({"user_id": user["id"]}, {"_id": 0})
    ids = doc["product_ids"] if doc else []
    added = product_id not in ids
    ids = ids + [product_id] if added else [i for i in ids if i != product_id]
    await db.wishlists.update_one({"user_id": user["id"]},
                                 {"$set": {"user_id": user["id"], "product_ids": ids,
                                           "updated_at": iso(utcnow())}}, upsert=True)
    if added:
        await db.products.update_one({"id": product_id}, {"$inc": {"wishlist_adds": 1}})
    return {"in_wishlist": added, "product_ids": ids}


# ------------------------------------------------------------------ reviews
class ReviewBody(BaseModel):
    product_id: str
    rating: int = Field(ge=1, le=5)
    title: str = Field(min_length=3, max_length=100)
    body: str = Field(min_length=10, max_length=1500)


@router.post("/reviews")
async def create_review(body: ReviewBody, user: dict = Depends(current_user)):
    """Only genuine buyers may review. No synthetic reviews are ever created."""
    purchased = await db.orders.count_documents({
        "customer_email": user["email"], "status": "DELIVERED",
        "items.product_id": body.product_id})
    if not purchased:
        raise HTTPException(
            status_code=403,
            detail="Only verified buyers of a delivered order can review this product")
    if await db.reviews.find_one({"product_id": body.product_id, "user_id": user["id"]}):
        raise HTTPException(status_code=400, detail="You already reviewed this product")
    review = {
        "id": new_id("rev"), "product_id": body.product_id, "user_id": user["id"],
        "author_name": user["name"], "rating": body.rating, "title": body.title,
        "body": body.body, "verified_purchase": True, "published": True,
        "helpful_votes": 0, "created_at": iso(utcnow()),
    }
    await db.reviews.insert_one(dict(review))
    all_reviews = await db.reviews.find({"product_id": body.product_id}, {"_id": 0}).to_list(1000)
    await db.products.update_one({"id": body.product_id}, {"$set": {
        "rating_average": round(sum(r["rating"] for r in all_reviews) / len(all_reviews), 2),
        "review_count": len(all_reviews)}})
    return review


@router.post("/reviews/{review_id}/helpful")
async def vote_review(review_id: str, user: dict = Depends(current_user)):
    if await db.review_votes.find_one({"review_id": review_id, "user_id": user["id"]}):
        raise HTTPException(status_code=400, detail="Already voted")
    await db.review_votes.insert_one({"id": new_id("rvv"), "review_id": review_id,
                                      "user_id": user["id"], "created_at": iso(utcnow())})
    await db.reviews.update_one({"id": review_id}, {"$inc": {"helpful_votes": 1}})
    return {"ok": True}


# ------------------------------------------------------------------ rankings
RANKINGS = ["best_sellers", "highest_revenue", "highest_profit", "trending",
            "most_viewed", "most_added_to_cart", "best_conversion", "best_margin",
            "low_stock", "potential_winners"]


async def build_rankings() -> dict:
    products = await db.products.find({}, {"_id": 0}).to_list(1000)
    rows = []
    for p in products:
        views = p.get("views", 0)
        units = p.get("units_sold", 0)
        revenue = p.get("revenue_cents", 0)
        econ = cost_breakdown(p["landed_cost_cents"], p["price_cents"], p["category"],
                             p["weight_g"])
        contribution = econ["contribution_profit_cents"] * units
        metrics = {"units_30d": units, "revenue_cents": revenue,
                   "contribution_cents": contribution, "views": views,
                   "cart_adds": p.get("cart_adds", 0),
                   "contribution_margin_pct": econ["contribution_margin_pct"]}
        rows.append({
            "id": p["id"], "sku": p["sku"], "name": p["name"], "slug": p["slug"],
            "category": p["category"], "image": p["images"][0] if p["images"] else None,
            "price_cents": p["price_cents"], "units_sold": units,
            "revenue_cents": revenue, "views": views, "cart_adds": p.get("cart_adds", 0),
            "available_quantity": p["available_quantity"],
            "reorder_point": p.get("reorder_point", 0),
            "contribution_profit_cents": contribution,
            "unit_contribution_cents": econ["contribution_profit_cents"],
            "contribution_margin_pct": econ["contribution_margin_pct"],
            "gross_margin_pct": econ["gross_margin_pct"],
            "conversion_rate_pct": round(units / views * 100, 2) if views else None,
            "cart_rate_pct": round(p.get("cart_adds", 0) / views * 100, 2) if views else None,
            "days_of_inventory": days_of_inventory(p["available_quantity"], units),
            "stock_alert": stock_alert(p["available_quantity"], p.get("reorder_point", 0), units),
            "opportunity_score": p.get("opportunity_score"),
            "opportunity_decision": p.get("opportunity_decision"),
            "performance_score": performance_score(metrics),
        })
    def top(key, filt=None, reverse=True):
        pool = [r for r in rows if (filt(r) if filt else True)]
        return sorted(pool, key=lambda r: (r[key] is None, r[key] or 0),
                      reverse=reverse)[:12]
    return {
        "best_sellers": top("performance_score", lambda r: r["units_sold"] > 0),
        "highest_revenue": top("revenue_cents", lambda r: r["revenue_cents"] > 0),
        "highest_profit": top("contribution_profit_cents", lambda r: r["units_sold"] > 0),
        "trending": top("views", lambda r: r["views"] > 0),
        "most_viewed": top("views", lambda r: r["views"] > 0),
        "most_added_to_cart": top("cart_adds", lambda r: r["cart_adds"] > 0),
        "best_conversion": top("conversion_rate_pct", lambda r: r["views"] >= 5),
        "best_margin": top("contribution_margin_pct"),
        "low_stock": [r for r in rows if r["stock_alert"] in
                      ("LOW_STOCK", "CRITICAL_STOCK", "REORDER_RECOMMENDED")][:12],
        "potential_winners": top("opportunity_score", lambda r: r["units_sold"] == 0),
        "all": rows,
    }


@router.get("/rankings/{kind}")
async def get_ranking(kind: str):
    if kind not in RANKINGS:
        raise HTTPException(status_code=404, detail="Unknown ranking")
    data = await build_rankings()
    return {"kind": kind, "items": data[kind],
            "note": "Rankings use real order and behaviour data only. Empty means no data yet."}


# ------------------------------------------------------------------ orders (customer)
@router.get("/account/orders")
async def my_orders(user: dict = Depends(current_user)):
    orders = await db.orders.find({"customer_email": user["email"]}, {"_id": 0}).sort(
        [("created_at", -1)]).to_list(100)
    return {"items": orders}


@router.get("/account/orders/{order_number}")
async def my_order(order_number: str, user: dict = Depends(current_user)):
    order = await db.orders.find_one(
        {"order_number": order_number, "customer_email": user["email"]}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    order["history"] = await db.order_status_history.find(
        {"order_id": order["id"]}, {"_id": 0}).sort([("created_at", 1)]).to_list(50)
    return order


@router.get("/track-order")
async def track_order(order_number: str, email: EmailStr):
    order = await db.orders.find_one(
        {"order_number": order_number.strip().upper(),
         "customer_email": email.lower()},
        {"_id": 0, "internal_economics": 0})
    if not order:
        raise HTTPException(status_code=404,
                            detail="No order found for that number and email")
    order["history"] = await db.order_status_history.find(
        {"order_id": order["id"]}, {"_id": 0}).sort([("created_at", 1)]).to_list(50)
    return order
