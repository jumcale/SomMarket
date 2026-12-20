# SomTech (SomMarket)

E-commerce platform for technology accessories in Somaliland and Somalia, with a
built-in pricing, margin and product-opportunity engine for the store operator.

> **Status:** the backend API, the storefront and the admin dashboard work.
> A static preview runs on GitHub Pages in demo mode (see [Preview](#preview-github-pages)).

## Stack

| Layer    | Technology                                                     |
|----------|----------------------------------------------------------------|
| API      | Python 3.12, FastAPI, Motor (async MongoDB driver)             |
| Database | MongoDB 7                                                      |
| Auth     | JWT in httpOnly cookies, bcrypt, role-based access (4 levels)  |
| Payments | Cash on delivery, Zaad/eDahab mobile money and bank transfer (verified by hand), card via Stripe Checkout (official `stripe` SDK) |
| Frontend | React 19, React Router, TanStack Query, Tailwind, Recharts, Phosphor icons |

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
  payments_stripe.py  Stripe SDK adapter (Checkout Sessions, refunds, webhook verification)
  refunds.py          refund logic shared by the admin endpoint and Stripe webhooks
  routes_admin.py     dashboard, analytics, products, inventory, orders, research, coupons
  seed_data.py        demo catalogue (seeded on first start)
  tests/              pytest suite (in-memory MongoDB mock)
frontend/src/
  lib/                api client (live + demo transports), formatting, config
  context/            auth and cart state
  pages/store/        storefront: home, catalogue, product, checkout, tracking, account
  pages/admin/        admin (dark mode): dashboard, orders, inventory, products
scripts/
  export_demo_data.py snapshot of real API responses for the static preview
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
cp .env.example .env                     # REACT_APP_BACKEND_URL=http://localhost:8001
yarn install && yarn start               # http://localhost:3000
```

To sign in to the admin, use `ADMIN_EMAIL` / `ADMIN_PASSWORD` from `backend/.env`.

## Preview (GitHub Pages)

GitHub Pages only hosts static files, so the preview runs the frontend in
**demo mode** (`REACT_APP_DEMO_MODE=true`):

- Catalogue and admin data come from `scripts/export_demo_data.py`. The script
  runs the real API in-process on an in-memory database, seeds the catalogue and
  places simulated orders through the real checkout and admin endpoints. Every
  page is labelled as a preview.
- Cart, checkout and order tracking run in the browser (localStorage) with the
  same pricing and delivery rules as the backend. Nothing is charged or shipped.
- Admin actions (status changes, refunds) are disabled. Use the "Store admin
  dashboard" button on the sign-in page to explore it.

`.github/workflows/pages.yml` runs the backend tests, regenerates the snapshot,
builds and deploys on every push to `main`.

Build the preview locally:

```bash
pip install -r backend/requirements-dev.txt
python scripts/export_demo_data.py
cd frontend && PUBLIC_URL=/SomMarket yarn build:pages   # output in frontend/build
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
| `STRIPE_API_KEY` | Stripe secret key. When empty, the card option is hidden |
| `STRIPE_WEBHOOK_SECRET` | Signing secret for `/api/webhook/stripe`. Card orders are only confirmed by verified webhooks or status polling |
| `SEED_DEMO_USERS` | `true` seeds demo manager/staff/customer accounts with **known passwords**. Use in development only |
| `DEV_LOG_RESET_LINKS` | `true` writes password reset links to the log. Use in development only |

## Card payments (Stripe)

Card checkout uses Stripe Checkout. The API creates a session for the order
total and redirects the customer to Stripe. The order becomes `PAID` when a
verified webhook arrives, or when the confirmation page polls
`/api/payments/status/{session_id}`.

Local setup with test keys:

```bash
# backend/.env
STRIPE_API_KEY=sk_test_...
# Run the Stripe CLI and copy the whsec_... secret it prints:
stripe listen --forward-to localhost:8001/api/webhook/stripe
STRIPE_WEBHOOK_SECRET=whsec_...
```

In production, create a webhook endpoint in the Stripe dashboard for
`https://<your-domain>/api/webhook/stripe` with these events:
`checkout.session.completed`, `checkout.session.async_payment_succeeded`,
`checkout.session.async_payment_failed`, `checkout.session.expired`,
`refund.created`, `refund.updated` and `refund.failed`.

Safeguards:
- Amounts are sent in integer cents.
- A payment whose amount or currency differs from the order is not accepted.
- Sessions expire after 30 minutes and card stock is reserved for 32, so a
  session can't be paid after its stock was released.
- A payment that arrives for an order that was already cancelled is flagged
  `paid_requires_refund` instead of reviving the order.
- Stripe can't onboard merchants registered in Somaliland/Somalia, so card
  payments need an international Stripe account.

## Refunds

`POST /api/admin/orders/{order_number}/refund` (manager role or higher)

```json
{ "reason": "Item returned", "amount": 12.50, "restock": false }
```

- **`amount`** (USD) is optional. Leave it out to refund the remaining balance.
  You can make several partial refunds up to the order total.
- **`restock`** defaults to `true` for a full refund and `false` for a partial
  one. Restocking on a partial refund is rejected.
- **Card orders** are refunded through the Stripe Refunds API. The request has an
  idempotency key, so a double submit refunds only once. Refunds Stripe can't
  finish immediately leave the order in `REFUND_PENDING` until a `refund.*`
  webhook settles it. A refund that fails later releases the amount again and
  queues an `admin_refund_failed` notification.
- **Cash on delivery, mobile money and bank transfer** are recorded as paid out
  by staff. Recording one confirms that the money was returned.
- Only orders with a captured payment can be refunded. Cancel unpaid orders
  instead.
- `GET /api/admin/orders/{order_number}/refunds` lists an order's refunds.

Order fields: `refunded_cents` is the amount committed to refunds (pending plus
succeeded). `refund_settled_cents` is the amount actually paid back.
`payment_status` is one of `refund_pending`, `partially_refunded` or `refunded`.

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

- **No live deployment.** The Pages preview is static. A live store needs the
  API and MongoDB on a container host, with `REACT_APP_BACKEND_URL` pointing at
  it and the frontend's origin listed in `CORS_ORIGINS`.
- **No email sender.** Password reset and order notifications are queued in
  the `notifications` collection, but nothing sends them yet.
- **Emergent dependency:** Google login still uses Emergent's OAuth session
  endpoint and should be replaced with your own OAuth before self-hosted
  production use.
- **Refunds made in the Stripe dashboard aren't tracked.** Only refunds issued
  through `POST /api/admin/orders/{n}/refund` update the order.
- **Checkout is not a DB transaction:** stock reserved during a failed checkout
  is rolled back in application code, or freed by the 10-minute reservation
  sweeper after a crash.
- `requirements.txt` is a full freeze of the Emergent image. Use
  `requirements.runtime.txt` to deploy.
