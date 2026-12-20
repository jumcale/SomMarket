# SomTech (SomMarket)

E-commerce platform for technology accessories in Somaliland and Somalia, with a
built-in pricing, margin and product-opportunity engine for the store operator.

> **Status:** the backend API is functional. The frontend is still the
> scaffold placeholder; the storefront and admin dashboard are not built yet.
> `design_guidelines.json` holds the intended design system.

## Stack

| Layer    | Technology                                                     |
|----------|----------------------------------------------------------------|
| API      | Python 3.12, FastAPI, Motor (async MongoDB driver)             |
| Database | MongoDB 7                                                      |
| Auth     | JWT in httpOnly cookies, bcrypt, role-based access (4 levels)  |
| Payments | Cash on delivery, Zaad/eDahab mobile money and bank transfer (verified by hand), Stripe card |
| Frontend | React 19, CRA + craco, Tailwind, shadcn/ui *(scaffold only)*    |

## Repository layout

```
backend/
  server.py           app setup, CORS, security headers, reservation sweeper
  core.py             db, money helpers, auth/RBAC, audit log, order state machine, stock reservation
  engine.py           landed cost, unit economics, price recommendation, opportunity score
  commerce.py         cart hydration, coupons, order totals (prices always read from the DB)
  routes_auth.py      register/login/refresh/logout, password reset, roles
  routes_shop.py      catalogue, cart, wishlist, reviews, order tracking
  routes_checkout.py  checkout, payment providers, Stripe webhook
  routes_admin.py     dashboard, analytics, products, inventory, orders, research, coupons
  seed_data.py        demo catalogue (seeded on first start)
  tests/              pytest suite (in-memory MongoDB mock)
frontend/             React app (placeholder)
docker-compose.yml    MongoDB + API for local development
```

## Running locally

### Option A: Docker Compose

```bash
cp backend/.env.example backend/.env     # set JWT_SECRET and ADMIN_PASSWORD
docker compose up --build
curl http://localhost:8001/api/health
```

### Option B: directly with Python

Requires Python 3.12+ and a MongoDB instance.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.runtime.txt
cp .env.example .env                     # point MONGO_URL at your MongoDB
uvicorn server:app --reload --port 8001
```

The API is served under `/api`. Interactive docs are at `http://localhost:8001/docs`.

### Frontend

```bash
cd frontend
cp .env.example .env
yarn install && yarn start               # http://localhost:3000
```

## Configuration

All settings come from environment variables. See `backend/.env.example` for
the full list. These matter most:

| Variable | Purpose |
|---|---|
| `MONGO_URL`, `DB_NAME` | Database connection (required) |
| `JWT_SECRET` | Token signing key (required; long random string) |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Admin account created on startup; its password is reset to this value on every start |
| `CORS_ORIGINS` | Comma-separated frontend origins. `*` disables auth cookies |
| `STRIPE_API_KEY` | Card payments only |
| `SEED_DEMO_USERS` | `true` seeds demo manager/staff/customer accounts with **known passwords**. Use in development only |
| `DEV_LOG_RESET_LINKS` | `true` writes password reset links to the log. Use in development only |

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest                # runs with 2 xdist workers (see pytest.ini)
pytest -n 0 -v        # serial, verbose
```

The tests use `mongomock-motor`, so no running MongoDB is needed. The mock
does not reproduce MongoDB's real concurrency or transactions; race conditions
need a real database to verify.

## Known limitations

- **Frontend not implemented.**
- **No email sender.** Password reset and order notifications are queued in
  the `notifications` collection, but nothing sends them yet.
- **Emergent dependencies:** card payments use `emergentintegrations`, and
  Google login uses Emergent's OAuth session endpoint. Both should be replaced
  (official `stripe` SDK, your own OAuth) before self-hosted production use.
- **Checkout is not a DB transaction:** stock reserved during a failed checkout
  is rolled back in application code, or freed by the 10-minute reservation
  sweeper after a crash.
- `requirements.txt` is a full freeze of the Emergent image. Use
  `requirements.runtime.txt` to deploy.
