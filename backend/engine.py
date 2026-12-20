"""Margin engine, pricing algorithm, opportunity scoring, performance ranking.

All monetary values are integer minor units (cents). No floating point money.
Every derived number is labelled by evidence type so estimates are never
presented as facts.
"""
from typing import Optional
from core import to_cents

# --- configurable cost model (business assumptions, not market facts) --------
PAYMENT_FEE_RATE = 0.029          # card processing
PAYMENT_FEE_FIXED_CENTS = 30
MOBILE_MONEY_FEE_RATE = 0.01
COD_FEE_RATE = 0.015
CUSTOMS_RATE = 0.05              # import duty allocation on landed cost
PACKAGING_PER_100G_CENTS = 15
PACKAGING_MIN_CENTS = 40
OPERATING_ALLOCATION_RATE = 0.04
MARKETING_ALLOCATION_RATE = 0.05
WARRANTY_RESERVE_RATE = 0.02

# Default margin targets (starting hypotheses per the business plan)
MARGIN_TARGETS = {
    "cables-adapters": 0.48,
    "chargers-power": 0.36,
    "power-banks": 0.32,
    "phone-accessories": 0.45,
    "laptop-accessories": 0.40,
    "keyboards-mice": 0.28,
    "audio": 0.35,
    "webcams-microphones": 0.30,
    "storage": 0.18,
    "networking": 0.22,
    "smart-home": 0.38,
    "gaming": 0.32,
}
DEFAULT_TARGET_MARGIN = 0.30
MIN_ACCEPTABLE_MARGIN = 0.12

# Expected return rate per category (business assumption, refined by real data)
RETURN_RATES = {
    "cables-adapters": 0.02, "chargers-power": 0.03, "power-banks": 0.04,
    "phone-accessories": 0.02, "laptop-accessories": 0.02, "keyboards-mice": 0.03,
    "audio": 0.05, "webcams-microphones": 0.04, "storage": 0.03,
    "networking": 0.05, "smart-home": 0.05, "gaming": 0.04,
}


def target_margin(category: str) -> float:
    return MARGIN_TARGETS.get(category, DEFAULT_TARGET_MARGIN)


def packaging_cost_cents(weight_g: int) -> int:
    return max(PACKAGING_MIN_CENTS, int(weight_g / 100 * PACKAGING_PER_100G_CENTS))


def payment_fee_cents(price_cents: int, method: str = "card") -> int:
    if method == "mobile_money":
        return int(price_cents * MOBILE_MONEY_FEE_RATE)
    if method == "cod":
        return int(price_cents * COD_FEE_RATE)
    if method == "pickup":
        return 0
    return int(price_cents * PAYMENT_FEE_RATE) + PAYMENT_FEE_FIXED_CENTS


def landed_cost(supplier_cost_cents: int, inbound_shipping_cents: int,
                customs_rate: float = CUSTOMS_RATE) -> int:
    """COGS + inbound freight + customs/import allocation."""
    base = supplier_cost_cents + inbound_shipping_cents
    return base + int(base * customs_rate)


def cost_breakdown(landed_cents: int, price_cents: int, category: str,
                   weight_g: int, outbound_shipping_cents: int = 0,
                   payment_method: str = "card") -> dict:
    packaging = packaging_cost_cents(weight_g)
    fees = payment_fee_cents(price_cents, payment_method)
    returns = int(price_cents * RETURN_RATES.get(category, 0.03))
    warranty = int(landed_cents * WARRANTY_RESERVE_RATE)
    operating = int(price_cents * OPERATING_ALLOCATION_RATE)
    marketing = int(price_cents * MARKETING_ALLOCATION_RATE)
    gross_profit = price_cents - landed_cents
    contribution = (price_cents - landed_cents - outbound_shipping_cents
                    - packaging - fees - returns - warranty)
    net = contribution - operating - marketing
    return {
        "price_cents": price_cents,
        "landed_cost_cents": landed_cents,
        "outbound_shipping_cents": outbound_shipping_cents,
        "packaging_cents": packaging,
        "payment_fee_cents": fees,
        "expected_return_cents": returns,
        "warranty_reserve_cents": warranty,
        "operating_allocation_cents": operating,
        "marketing_allocation_cents": marketing,
        "gross_profit_cents": gross_profit,
        "gross_margin_pct": round(gross_profit / price_cents * 100, 2) if price_cents else 0.0,
        "contribution_profit_cents": contribution,
        "contribution_margin_pct": round(contribution / price_cents * 100, 2) if price_cents else 0.0,
        "estimated_net_profit_cents": net,
        "estimated_net_margin_pct": round(net / price_cents * 100, 2) if price_cents else 0.0,
    }


def _round_to_psychological(cents: int) -> int:
    """Smallest .99 (under $50) or $X4.95/$X9.95 price point that is >= cents.

    Never rounds down: a price below the baseline would erode the target margin.
    """
    if cents <= 0:
        return 99
    if cents < 5000:
        return ((cents + 100) // 100) * 100 - 1
    return ((cents + 504) // 500) * 500 - 5


def calculate_recommended_price(
    landed_cost_cents: int,
    category: str,
    demand_score: float = 5.0,
    opportunity_score: float = 60.0,
    brand_strength: float = 5.0,
    competitor_price_cents: Optional[int] = None,
    outbound_shipping_cents: int = 0,
    return_risk: float = 3.0,
    price_sensitivity: float = 7.0,
    weight_g: int = 200,
) -> dict:
    """Baseline price = landedCost / (1 - targetMargin), then market-adjusted."""
    margin = target_margin(category)
    # demand / brand pull the target margin up, price sensitivity pulls it down
    margin += (demand_score - 5) * 0.012
    margin += (brand_strength - 5) * 0.008
    margin -= (price_sensitivity - 5) * 0.010
    margin += (opportunity_score - 60) * 0.0008
    margin += (return_risk - 3) * 0.006  # risk reserve baked into price
    margin = max(MIN_ACCEPTABLE_MARGIN, min(0.65, margin))

    baseline = int(landed_cost_cents / (1 - margin))
    price = _round_to_psychological(baseline)

    flags = []
    if competitor_price_cents:
        ceiling = int(competitor_price_cents * 1.10)
        if price > ceiling:
            flags.append("PRICE_COMPETITIVENESS_WARNING")
    breakdown = cost_breakdown(landed_cost_cents, price, category, weight_g,
                               outbound_shipping_cents)
    if breakdown["contribution_margin_pct"] < MIN_ACCEPTABLE_MARGIN * 100:
        flags.append("MARGIN_ALERT")
    return {
        "recommended_price_cents": price,
        "applied_target_margin_pct": round(margin * 100, 2),
        "competitor_price_cents": competitor_price_cents,
        "flags": flags,
        "requires_admin_approval": bool(flags),
        **breakdown,
    }


# ---------------------------------------------------------------- opportunity score
SCORE_WEIGHTS = {
    "demand": 0.24, "margin": 0.20, "competition": 0.12, "repeat": 0.10,
    "shipping": 0.10, "local_gap": 0.12, "trend": 0.12,
}
RISK_WEIGHTS = {"return_risk": 0.45, "counterfeit_risk": 0.30, "shipping_risk": 0.25}


def shipping_score_from_weight(weight_g: int) -> float:
    if weight_g <= 100:
        return 10.0
    if weight_g <= 300:
        return 8.5
    if weight_g <= 700:
        return 7.0
    if weight_g <= 1500:
        return 5.0
    if weight_g <= 3000:
        return 3.0
    return 1.5


def margin_score(contribution_margin_pct: float) -> float:
    return max(0.0, min(10.0, contribution_margin_pct / 4.5))


def classify(score: float) -> str:
    if score >= 90:
        return "Exceptional opportunity"
    if score >= 80:
        return "Strong opportunity"
    if score >= 70:
        return "Good opportunity"
    if score >= 60:
        return "Test cautiously"
    return "Do not prioritize"


def decision(score: float, risk: float) -> str:
    if score >= 80 and risk <= 4:
        return "BUY"
    if score >= 65:
        return "TEST"
    if score >= 55:
        return "WATCH"
    return "REJECT"


def _signal(signals: dict, key: str, default: float) -> float:
    """A signal of 0 is real evidence (e.g. no demand); only None means unknown."""
    value = signals.get(key)
    return default if value is None else float(value)


def opportunity_score(signals: dict, contribution_margin_pct: float,
                      weight_g: int) -> dict:
    """signals: 0-10 scores. Missing signals are marked insufficient evidence."""
    missing = [k for k in ("demand", "competition", "repeat", "local_gap", "trend")
               if signals.get(k) is None]
    parts = {
        "demand": _signal(signals, "demand", 5),
        "margin": margin_score(contribution_margin_pct),
        "competition": _signal(signals, "competition", 5),
        "repeat": _signal(signals, "repeat", 5),
        "shipping": shipping_score_from_weight(weight_g),
        "local_gap": _signal(signals, "local_gap", 5),
        "trend": _signal(signals, "trend", 5),
    }
    positive = sum(parts[k] * w for k, w in SCORE_WEIGHTS.items())
    risks = {
        "return_risk": _signal(signals, "return_risk", 3),
        "counterfeit_risk": _signal(signals, "counterfeit_risk", 3),
        "shipping_risk": _signal(signals, "shipping_risk", 3),
    }
    risk_index = sum(risks[k] * w for k, w in RISK_WEIGHTS.items())
    raw = positive * 10 - risk_index * 3.2
    score = round(max(0.0, min(100.0, raw)), 1)
    return {
        "opportunity_score": score,
        "classification": classify(score),
        "risk_index": round(risk_index, 2),
        "risk_level": "high" if risk_index >= 6 else "medium" if risk_index >= 4 else "low",
        "decision": decision(score, risk_index),
        "component_scores": {k: round(v, 2) for k, v in parts.items()},
        "risk_scores": risks,
        "insufficient_evidence": missing,
        "confidence": "low" if len(missing) >= 3 else "medium" if missing else "high",
    }


def recommended_initial_quantity(score: float, landed_cost_cents: int,
                                 risk_index: float) -> int:
    """Small test quantities first; capital weighted to score and unit cost."""
    budget = 40000 if score >= 80 else 22000 if score >= 70 else 12000
    budget = int(budget * (1 - min(0.5, risk_index / 20)))
    if landed_cost_cents <= 0:
        return 0
    qty = budget // landed_cost_cents
    return max(5, min(120, qty))


# ---------------------------------------------------------------- performance ranking
def performance_score(metrics: dict) -> float:
    """Blend velocity, revenue, conversion and profit - never volume alone."""
    velocity = min(10.0, metrics.get("units_30d", 0) / 3)
    revenue = min(10.0, metrics.get("revenue_cents", 0) / 50000)
    profit = min(10.0, metrics.get("contribution_cents", 0) / 20000)
    views = metrics.get("views", 0)
    carts = metrics.get("cart_adds", 0)
    units = metrics.get("units_30d", 0)
    conversion = min(10.0, (units / views * 100) if views else 0)
    cart_rate = min(10.0, (carts / views * 100 / 2) if views else 0)
    margin = min(10.0, metrics.get("contribution_margin_pct", 0) / 4.5)
    return round(velocity * 0.22 + revenue * 0.18 + profit * 0.25
                 + conversion * 0.15 + cart_rate * 0.08 + margin * 0.12, 2)


def days_of_inventory(available: int, units_30d: int) -> Optional[float]:
    daily = units_30d / 30
    if daily <= 0:
        return None
    return round(available / daily, 1)


def stock_alert(available: int, reorder_point: int, units_30d: int) -> Optional[str]:
    dio = days_of_inventory(available, units_30d)
    if available <= 0:
        return "CRITICAL_STOCK"
    if dio is not None and dio < 7:
        return "CRITICAL_STOCK"
    if available <= reorder_point:
        return "REORDER_RECOMMENDED"
    if dio is not None and dio < 21:
        return "LOW_STOCK"
    if dio is not None and dio > 180:
        return "OVERSTOCK"
    return None


def usd(amount: float) -> int:
    return to_cents(amount)
