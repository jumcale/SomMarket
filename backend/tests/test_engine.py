"""Pricing, unit economics and opportunity scoring (pure functions)."""
import pytest

import engine
from engine import (calculate_recommended_price, classify, cost_breakdown, days_of_inventory,
                    decision, landed_cost, opportunity_score, packaging_cost_cents,
                    payment_fee_cents, performance_score, recommended_initial_quantity,
                    stock_alert)


class TestCosts:
    def test_landed_cost_adds_customs_on_goods_and_freight(self):
        assert landed_cost(1000, 200) == 1260  # (1000 + 200) * 1.05

    @pytest.mark.parametrize("method,expected", [
        ("card", 320),          # 2.9% + 30c
        ("mobile_money", 100),  # 1%
        ("cod", 150),           # 1.5%
        ("pickup", 0),
    ])
    def test_payment_fee_by_method(self, method, expected):
        assert payment_fee_cents(10000, method) == expected

    def test_packaging_has_a_minimum(self):
        assert packaging_cost_cents(50) == engine.PACKAGING_MIN_CENTS
        assert packaging_cost_cents(1000) == 150

    def test_cost_breakdown_is_internally_consistent(self):
        b = cost_breakdown(landed_cents=1000, price_cents=2500, category="audio",
                           weight_g=250, outbound_shipping_cents=300)
        expected_contribution = (b["price_cents"] - b["landed_cost_cents"]
                                 - b["outbound_shipping_cents"] - b["packaging_cents"]
                                 - b["payment_fee_cents"] - b["expected_return_cents"]
                                 - b["warranty_reserve_cents"])
        assert b["contribution_profit_cents"] == expected_contribution
        assert b["estimated_net_profit_cents"] == (
            expected_contribution - b["operating_allocation_cents"]
            - b["marketing_allocation_cents"])
        assert b["gross_profit_cents"] == 1500
        assert b["gross_margin_pct"] == 60.0

    def test_cost_breakdown_handles_zero_price(self):
        b = cost_breakdown(1000, 0, "audio", 100)
        assert b["gross_margin_pct"] == 0.0
        assert b["contribution_margin_pct"] == 0.0


class TestPsychologicalRounding:
    @pytest.mark.parametrize("cents", [1, 99, 100, 1234, 4899, 4900, 4999, 5000, 5001,
                                       5495, 5496, 12345])
    def test_never_rounds_below_the_baseline(self, cents):
        assert engine._round_to_psychological(cents) >= cents

    @pytest.mark.parametrize("cents,expected", [
        (1234, 1299), (4900, 4999), (4899, 4899), (5000, 5495), (5495, 5495), (0, 99),
    ])
    def test_price_points(self, cents, expected):
        assert engine._round_to_psychological(cents) == expected


class TestRecommendedPrice:
    def test_price_covers_landed_cost_and_ends_on_a_price_point(self):
        r = calculate_recommended_price(1000, "cables-adapters")
        price = r["recommended_price_cents"]
        assert price > 1000
        assert price % 100 == 99 or price % 500 == 495

    @pytest.mark.parametrize("kwargs", [
        dict(demand_score=10, brand_strength=10, price_sensitivity=0, opportunity_score=100,
             return_risk=10),
        dict(demand_score=0, brand_strength=0, price_sensitivity=10, opportunity_score=0,
             return_risk=0),
    ])
    def test_target_margin_is_clamped(self, kwargs):
        r = calculate_recommended_price(1000, "storage", **kwargs)
        assert engine.MIN_ACCEPTABLE_MARGIN * 100 <= r["applied_target_margin_pct"] <= 65

    def test_competitor_price_far_below_triggers_review(self):
        r = calculate_recommended_price(2000, "audio", competitor_price_cents=1500)
        assert "PRICE_COMPETITIVENESS_WARNING" in r["flags"]
        assert r["requires_admin_approval"] is True

    def test_no_flags_without_competitor_and_healthy_margin(self):
        r = calculate_recommended_price(1000, "cables-adapters")
        assert r["flags"] == []
        assert r["requires_admin_approval"] is False


class TestOpportunityScore:
    def test_missing_signals_lower_confidence(self):
        r = opportunity_score({}, contribution_margin_pct=30, weight_g=100)
        assert set(r["insufficient_evidence"]) == {"demand", "competition", "repeat",
                                                   "local_gap", "trend"}
        assert r["confidence"] == "low"
        assert 0 <= r["opportunity_score"] <= 100

    def test_zero_is_a_real_signal_not_missing(self):
        zero = opportunity_score({"demand": 0, "competition": 0, "repeat": 0,
                                  "local_gap": 0, "trend": 0}, 30, 100)
        unknown = opportunity_score({}, 30, 100)
        assert zero["component_scores"]["demand"] == 0
        assert zero["insufficient_evidence"] == []
        assert zero["opportunity_score"] < unknown["opportunity_score"]

    def test_zero_risk_is_respected(self):
        r = opportunity_score({"return_risk": 0, "counterfeit_risk": 0, "shipping_risk": 0},
                              30, 100)
        assert r["risk_index"] == 0

    def test_strong_low_risk_product_is_a_buy(self):
        signals = {"demand": 10, "competition": 9, "repeat": 9, "local_gap": 10, "trend": 9,
                   "return_risk": 1, "counterfeit_risk": 1, "shipping_risk": 1}
        r = opportunity_score(signals, contribution_margin_pct=45, weight_g=80)
        assert r["decision"] == "BUY"
        assert r["confidence"] == "high"

    @pytest.mark.parametrize("score,risk,expected", [
        (85, 3, "BUY"), (85, 5, "TEST"), (65, 1, "TEST"), (60, 1, "WATCH"), (50, 1, "REJECT"),
    ])
    def test_decision(self, score, risk, expected):
        assert decision(score, risk) == expected

    @pytest.mark.parametrize("score,label", [
        (95, "Exceptional opportunity"), (85, "Strong opportunity"), (75, "Good opportunity"),
        (65, "Test cautiously"), (10, "Do not prioritize"),
    ])
    def test_classify(self, score, label):
        assert classify(score) == label


class TestInventoryHelpers:
    def test_initial_quantity_bounds(self):
        assert recommended_initial_quantity(90, 0, 1) == 0
        assert recommended_initial_quantity(90, 1, 0) == 120
        assert recommended_initial_quantity(50, 100000, 10) == 5

    def test_days_of_inventory(self):
        assert days_of_inventory(30, 0) is None
        assert days_of_inventory(30, 30) == 30.0

    @pytest.mark.parametrize("available,reorder,units,expected", [
        (0, 5, 0, "CRITICAL_STOCK"),
        (5, 3, 30, "CRITICAL_STOCK"),       # 5 days left
        (4, 5, 0, "REORDER_RECOMMENDED"),
        (15, 3, 30, "LOW_STOCK"),           # 15 days left
        (400, 3, 30, "OVERSTOCK"),
        (60, 3, 30, None),
    ])
    def test_stock_alert(self, available, reorder, units, expected):
        assert stock_alert(available, reorder, units) == expected

    def test_performance_score_zero_when_no_activity(self):
        assert performance_score({}) == 0
