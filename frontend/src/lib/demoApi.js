/**
 * Demo backend for the static GitHub Pages preview.
 *
 * Reads come from a snapshot of real API responses (scripts/export_demo_data.py).
 * Cart, checkout and the demo session live in localStorage and follow the same
 * rules as the backend (commerce.py / routes_checkout.py). Admin writes are refused:
 * the preview is read-only for store operations.
 */
import { DEMO_BASE } from "./config";
import { ApiError } from "./errors";

const FREE_SHIPPING_THRESHOLD_CENTS = 7500;
const FREE_SHIPPING_METHODS = ["local_delivery", "domestic"];
const KEYS = { cart: "somtech.demo.cart", orders: "somtech.demo.orders", user: "somtech.demo.user" };
const MERCHANTS = {
  zaad: "*880* SomTech Merchant 63-4455566",
  edahab: "*770* SomTech Merchant 65-7788990",
};

const cache = new Map();
const delay = (ms = 120) => new Promise((resolve) => setTimeout(resolve, ms));

async function snapshot(name) {
  if (!cache.has(name)) {
    cache.set(name, fetch(`${DEMO_BASE}/${name}.json`).then((r) => {
      if (!r.ok) throw new ApiError("Not found", 404);
      return r.json();
    }));
  }
  try {
    return structuredClone(await cache.get(name));
  } catch (err) {
    cache.delete(name);
    throw err;
  }
}

const load = (key, fallback) => {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
};
const save = (key, value) => localStorage.setItem(key, JSON.stringify(value));

// ---------------------------------------------------------------- catalogue
const SORTS = {
  relevance: (a, b) => Number(b.featured) - Number(a.featured),
  newest: (a, b) => b.created_at.localeCompare(a.created_at),
  price_asc: (a, b) => a.price_cents - b.price_cents,
  price_desc: (a, b) => b.price_cents - a.price_cents,
};

async function listProducts(params = {}) {
  const all = await snapshot("products");
  const facetBase = all.filter((p) => (!params.category || p.category === params.category)
    && (!params.q || matches(p, params.q)));
  let items = facetBase;
  if (params.brand) {
    const brands = params.brand.split(",");
    items = items.filter((p) => brands.includes(p.brand));
  }
  if (params.in_stock) items = items.filter((p) => p.available_quantity > 0);
  if (params.min_price != null) items = items.filter((p) => p.price_cents >= params.min_price * 100);
  if (params.max_price != null) items = items.filter((p) => p.price_cents <= params.max_price * 100);
  items = [...items].sort(SORTS[params.sort] || SORTS.relevance);
  const prices = facetBase.map((p) => p.price_cents);
  return {
    items, total: items.length, page: 1, limit: items.length, pages: 1,
    facets: {
      brands: [...new Set(facetBase.map((p) => p.brand))].sort(),
      categories: [...new Set(facetBase.map((p) => p.category))].sort(),
      price_min_cents: prices.length ? Math.min(...prices) : 0,
      price_max_cents: prices.length ? Math.max(...prices) : 0,
    },
  };
}

function matches(product, q) {
  const needle = q.toLowerCase();
  return [product.name, product.brand, product.short_description, product.sku, ...(product.tags || [])]
    .some((field) => field?.toLowerCase().includes(needle));
}

// ---------------------------------------------------------------- cart
async function cartResponse() {
  const products = await snapshot("products");
  const items = load(KEYS.cart, []);
  const lines = items.flatMap((item) => {
    const p = products.find((x) => x.id === item.product_id);
    if (!p) return [];
    const quantity = Math.min(item.quantity, p.available_quantity);
    const unit = p.sale_price_cents || p.price_cents;
    return [{
      product_id: p.id, sku: p.sku, name: p.name, slug: p.slug, image: p.images?.[0],
      unit_price_cents: unit, quantity, line_total_cents: unit * quantity,
      available_quantity: p.available_quantity, category: p.category, weight_g: p.weight_g,
    }];
  });
  return {
    token: "demo", lines, removed: [], coupon_code: null,
    subtotal_cents: lines.reduce((sum, l) => sum + l.line_total_cents, 0),
    item_count: lines.reduce((sum, l) => sum + l.quantity, 0),
    free_shipping_threshold_cents: FREE_SHIPPING_THRESHOLD_CENTS,
  };
}

async function setQuantity(productId, quantity, { add = false } = {}) {
  const products = await snapshot("products");
  const product = products.find((p) => p.id === productId);
  if (!product) throw new ApiError("Product not available", 404);
  const items = load(KEYS.cart, []);
  const existing = items.find((i) => i.product_id === productId);
  const next = Math.min(25, add ? (existing?.quantity || 0) + quantity : quantity);
  if (next > product.available_quantity) {
    throw new ApiError(`Only ${product.available_quantity} unit(s) available`, 409);
  }
  const rest = items.filter((i) => i.product_id !== productId);
  save(KEYS.cart, next > 0 ? [...rest, { product_id: productId, quantity: next }] : rest);
  return cartResponse();
}

async function quote({ shipping_method, payment_method }) {
  const cart = await cartResponse();
  if (!cart.lines.length) throw new ApiError("Cart is empty", 400);
  const methods = await snapshot("shipping-methods");
  const method = methods.find((m) => m.code === shipping_method);
  if (!method) throw new ApiError("Invalid shipping method", 400);
  let shipping = method.cost_cents;
  if (FREE_SHIPPING_METHODS.includes(method.code) && cart.subtotal_cents >= FREE_SHIPPING_THRESHOLD_CENTS) {
    shipping = 0;
  }
  return {
    lines: cart.lines, subtotal_cents: cart.subtotal_cents, discount_cents: 0,
    shipping_cents: shipping, shipping_method: method.code, shipping_method_name: method.name,
    estimated_delivery: method.eta, payment_method,
    total_cents: cart.subtotal_cents + shipping, currency: "USD", coupon_code: null,
    free_shipping_threshold_cents: FREE_SHIPPING_THRESHOLD_CENTS,
  };
}

// ---------------------------------------------------------------- checkout
const ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const orderNumber = () =>
  `DEMO-${Array.from({ length: 8 }, () => ALPHABET[Math.floor(Math.random() * ALPHABET.length)]).join("")}`;

function paymentInstructions(order) {
  switch (order.payment_method) {
    case "cod":
      return { status: "PENDING", next_action: "await_delivery",
        instructions: "Pay the courier in cash when your order arrives. Please have the exact amount ready." };
    case "mobile_money":
      return { status: "PAYMENT_PENDING", next_action: "submit_transaction_reference",
        reference: order.order_number, wallet: order.payment_wallet,
        instructions: `Send ${(order.total_cents / 100).toFixed(2)} USD to ${MERCHANTS[order.payment_wallet] || MERCHANTS.zaad} `
          + `using reference ${order.order_number}, then submit the transaction ID below. `
          + "Our team verifies every transfer manually before dispatch." };
    default:
      return { status: "PAYMENT_PENDING", next_action: "submit_transaction_reference",
        reference: order.order_number,
        instructions: `Contact us on WhatsApp with reference ${order.order_number} and we will share `
          + "bank details for your region. Orders ship after funds clear." };
  }
}

async function checkout(body) {
  const totals = await quote(body);
  const now = new Date().toISOString();
  const order = {
    id: `ord_demo_${Date.now()}`, order_number: orderNumber(),
    customer_email: body.email.toLowerCase(), customer_name: body.address.full_name,
    customer_phone: body.address.phone, shipping_address: body.address,
    items: totals.lines, subtotal_cents: totals.subtotal_cents, discount_cents: 0,
    shipping_cents: totals.shipping_cents, total_cents: totals.total_cents, currency: "USD",
    shipping_method: totals.shipping_method, shipping_method_name: totals.shipping_method_name,
    estimated_delivery: totals.estimated_delivery, payment_method: body.payment_method,
    payment_wallet: body.payment_wallet || "zaad", payment_status: "pending",
    status: "PENDING", created_at: now, updated_at: now, demo: true,
  };
  const payment = paymentInstructions(order);
  order.status = payment.status;
  order.history = [{ from_status: null, to_status: "PENDING", note: "Order created", created_at: now }];
  if (payment.status !== "PENDING") {
    order.history.push({ from_status: "PENDING", to_status: payment.status, note: "Awaiting payment", created_at: now });
  }
  save(KEYS.orders, [order, ...load(KEYS.orders, [])]);
  save(KEYS.cart, []);
  return { order, payment };
}

function findOrder(number, email) {
  const order = load(KEYS.orders, []).find((o) => o.order_number === number.trim().toUpperCase()
    && (!email || o.customer_email === email.toLowerCase()));
  if (!order) throw new ApiError("No order found for that number and email", 404);
  return order;
}

// ---------------------------------------------------------------- auth (demo session only)
const DEMO_USERS = {
  customer: { id: "usr_demo_customer", name: "Demo Customer", email: "customer@example.com", role: "customer" },
  admin: { id: "usr_demo_admin", name: "Demo Admin", email: "admin@example.com", role: "admin" },
};

function currentUser() {
  const user = load(KEYS.user, null);
  if (!user) throw new ApiError("Not authenticated", 401);
  return user;
}

function requireStaff() {
  const user = currentUser();
  if (user.role === "customer") throw new ApiError("Insufficient permissions", 403);
}

const readOnly = () => {
  throw new ApiError("This is a read-only preview: store operations are disabled.", 403);
};

// ---------------------------------------------------------------- router
const ROUTES = [
  ["GET", /^\/settings$/, () => snapshot("settings")],
  ["GET", /^\/home$/, () => snapshot("home")],
  ["GET", /^\/categories$/, () => snapshot("categories")],
  ["GET", /^\/shipping-methods$/, () => snapshot("shipping-methods")],
  ["GET", /^\/payment-methods$/, () => snapshot("payment-methods")],
  ["GET", /^\/products$/, (_m, params) => listProducts(params)],
  ["GET", /^\/products\/([^/]+)$/, ([, slug]) => snapshot(`product/${slug}`)],
  ["GET", /^\/cart$/, () => cartResponse()],
  ["POST", /^\/cart\/items$/, (_m, body) => setQuantity(body.product_id, body.quantity, { add: true })],
  ["PATCH", /^\/cart\/items\/([^/]+)$/, ([, id], body) => setQuantity(id, body.quantity)],
  ["DELETE", /^\/cart\/items\/([^/]+)$/, ([, id]) => setQuantity(id, 0)],
  ["POST", /^\/cart\/quote$/, (_m, body) => quote(body)],
  ["POST", /^\/checkout$/, (_m, body) => checkout(body)],
  ["POST", /^\/payments\/mobile-money\/submit$/, (_m, body) => {
    findOrder(body.order_number, body.email);
    return { ok: true, message: "Thank you. Our team will verify the transfer and confirm your order." };
  }],
  ["GET", /^\/track-order$/, (_m, params) => findOrder(params.order_number, params.email)],
  ["GET", /^\/auth\/me$/, () => currentUser()],
  ["POST", /^\/auth\/demo$/, (_m, body) => {
    const user = DEMO_USERS[body.role] || DEMO_USERS.customer;
    save(KEYS.user, user);
    return user;
  }],
  ["POST", /^\/auth\/(login|register)$/, () => {
    throw new ApiError("Accounts are disabled in the preview. Use a demo session below.", 400);
  }],
  ["POST", /^\/auth\/forgot-password$/, () => ({ ok: true,
    message: "If the account exists, a reset link has been sent." })],
  ["POST", /^\/auth\/logout$/, () => {
    localStorage.removeItem(KEYS.user);
    return { ok: true };
  }],
  ["GET", /^\/account\/orders$/, () => {
    const user = currentUser();
    return { items: load(KEYS.orders, []).filter((o) => o.customer_email === user.email) };
  }],
  ["GET", /^\/admin\/orders\/([^/]+)$/, ([, number]) => {
    requireStaff();
    return snapshot(`admin/order/${number}`);
  }],
  ["GET", /^\/admin\/([a-z-]+)$/, ([, name]) => {
    requireStaff();
    return snapshot(`admin/${name}`);
  }],
  ["POST", /^\/admin\//, readOnly],
  ["PATCH", /^\/admin\//, readOnly],
  ["DELETE", /^\/admin\//, readOnly],
];

async function handle(method, path, payload) {
  await delay();
  for (const [verb, pattern, handler] of ROUTES) {
    const match = verb === method && path.match(pattern);
    if (match) return handler(match, payload || {});
  }
  throw new ApiError(`Not available in the preview (${method} ${path})`, 404);
}

export const demoApi = {
  get: (path, params) => handle("GET", path, params),
  post: (path, body) => handle("POST", path, body),
  patch: (path, body) => handle("PATCH", path, body),
  delete: (path) => handle("DELETE", path),
};
