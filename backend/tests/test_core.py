"""Money, order state machine, auth tokens, configuration helpers."""
import jwt
import pytest
from fastapi import HTTPException

import core
from core import (ORDER_STATES, TRANSITIONS, can_transition, env_flag, parse_cors_origins,
                  to_cents)


class TestMoney:
    @pytest.mark.parametrize("amount,cents", [
        (19.99, 1999), (0.1 + 0.2, 30), (1.005, 101), (0.105, 11), (0, 0), (1234.5, 123450),
    ])
    def test_to_cents_is_exact_and_rounds_half_up(self, amount, cents):
        assert to_cents(amount) == cents


class TestOrderStateMachine:
    def test_transition_table_only_references_known_states(self):
        assert set(TRANSITIONS) == set(ORDER_STATES)
        for targets in TRANSITIONS.values():
            assert set(targets) <= set(ORDER_STATES)

    @pytest.mark.parametrize("terminal", ["REFUNDED", "CANCELLED"])
    def test_terminal_states(self, terminal):
        assert TRANSITIONS[terminal] == []

    @pytest.mark.parametrize("source,target,allowed", [
        ("PENDING", "PAID", True),
        ("PAID", "PROCESSING", True),
        ("SHIPPED", "DELIVERED", True),
        ("PENDING", "DELIVERED", False),
        ("DELIVERED", "PENDING", False),
        ("CANCELLED", "PAID", False),
    ])
    def test_can_transition(self, source, target, allowed):
        assert can_transition(source, target) is allowed

    async def test_transition_records_history(self, db):
        order = {"id": "ord_1", "status": "PENDING"}
        await db.orders.insert_one(dict(order))
        await core.transition_order(order, "PAID", {"email": "staff@x.io"}, note="paid")
        stored = await db.orders.find_one({"id": "ord_1"})
        history = await db.order_status_history.find_one({"order_id": "ord_1"})
        assert stored["status"] == "PAID"
        assert (history["from_status"], history["to_status"]) == ("PENDING", "PAID")
        assert history["actor_email"] == "staff@x.io"

    async def test_illegal_transition_is_rejected(self, db):
        order = {"id": "ord_2", "status": "PENDING"}
        await db.orders.insert_one(dict(order))
        with pytest.raises(HTTPException) as exc:
            await core.transition_order(order, "DELIVERED")
        assert exc.value.status_code == 409
        assert (await db.orders.find_one({"id": "ord_2"}))["status"] == "PENDING"

    async def test_same_state_is_a_noop(self, db):
        order = {"id": "ord_3", "status": "PAID"}
        await core.transition_order(order, "PAID")
        assert await db.order_status_history.count_documents({}) == 0


class TestTokens:
    async def test_access_token_resolves_user(self, db):
        await db.users.insert_one({"id": "usr_1", "email": "a@x.io", "role": "customer"})
        user = await core._user_from_jwt(core.create_access_token("usr_1", "a@x.io"))
        assert user["id"] == "usr_1"

    async def test_refresh_token_cannot_be_used_as_access_token(self, db):
        await db.users.insert_one({"id": "usr_1", "email": "a@x.io", "role": "customer"})
        assert await core._user_from_jwt(core.create_refresh_token("usr_1")) is None

    async def test_token_signed_with_other_secret_is_rejected(self, db):
        forged = jwt.encode({"sub": "usr_1", "type": "access"}, "a-different-secret-of-sufficient-length-xx", algorithm="HS256")
        assert await core._user_from_jwt(forged) is None

    def test_password_hashing(self):
        hashed = core.hash_password("s3cret-pass")
        assert hashed != "s3cret-pass"
        assert core.verify_password("s3cret-pass", hashed)
        assert not core.verify_password("wrong", hashed)
        assert not core.verify_password("x", "not-a-bcrypt-hash")


class TestRoles:
    @pytest.mark.parametrize("role,minimum,ok", [
        ("admin", "manager", True), ("manager", "manager", True),
        ("staff", "manager", False), ("customer", "staff", False),
    ])
    async def test_require_role(self, role, minimum, ok):
        dependency = core.require_role(minimum)
        if ok:
            assert (await dependency(user={"role": role}))["role"] == role
        else:
            with pytest.raises(HTTPException) as exc:
                await dependency(user={"role": role})
            assert exc.value.status_code == 403


class TestConfig:
    def test_cors_defaults_to_local_frontend_with_credentials(self):
        assert parse_cors_origins(None) == (["http://localhost:3000"], True)

    def test_cors_explicit_origins(self):
        origins, creds = parse_cors_origins("https://shop.example, https://admin.example/")
        assert origins == ["https://shop.example", "https://admin.example"]
        assert creds is True

    def test_cors_wildcard_disables_credentials(self):
        assert parse_cors_origins("*") == (["*"], False)

    @pytest.mark.parametrize("value,expected", [
        ("true", True), ("1", True), ("YES", True), ("false", False), ("0", False), ("", False),
    ])
    def test_env_flag(self, monkeypatch, value, expected):
        monkeypatch.setenv("SOME_FLAG", value)
        assert env_flag("SOME_FLAG") is expected

    def test_env_flag_default(self, monkeypatch):
        monkeypatch.delenv("SOME_FLAG", raising=False)
        assert env_flag("SOME_FLAG", default=True) is True
