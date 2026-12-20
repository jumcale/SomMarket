import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { money } from "@/lib/format";
import { useAuth } from "@/context/AuthContext";
import { useCart } from "@/context/CartContext";
import { FreeShippingMeter } from "@/components/store/CartSheet";
import { Loading } from "@/components/store/States";

const REGION_FOR_SHIPPING = {
  pickup: "Hargeisa", local_delivery: "Hargeisa", domestic: "Somaliland", regional: "East Africa",
  international: "International",
};
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function validate(form) {
  const errors = {};
  if (!EMAIL_RE.test(form.email)) errors.email = "Enter a valid email address";
  if (form.full_name.trim().length < 2) errors.full_name = "Enter your full name";
  if (form.phone.replace(/\D/g, "").length < 6) errors.phone = "Enter a reachable phone number";
  if (form.city.trim().length < 2) errors.city = "Enter your city";
  if (form.line1.trim().length < 3) errors.line1 = "Enter a street, district or landmark";
  return errors;
}

function Field({ id, label, error, touched, ...props }) {
  const show = touched && error;
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-medium">{label}</label>
      <input id={id} data-testid={`checkout-${id}`} aria-invalid={Boolean(show)} aria-describedby={show ? `${id}-error` : undefined}
        className={`field ${show ? "border-alert" : ""}`} {...props} />
      {show && <p id={`${id}-error`} className="mt-1 text-xs text-alert">{error}</p>}
    </div>
  );
}

function Step({ number, title, children }) {
  return (
    <section className="border border-border">
      <h2 className="flex items-center gap-3 border-b border-border px-6 py-4 text-lg font-bold">
        <span className="flex h-7 w-7 items-center justify-center bg-ink text-sm text-white">{number}</span>{title}
      </h2>
      <div className="p-6">{children}</div>
    </section>
  );
}

export default function Checkout() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { cart, isLoading: cartLoading } = useCart();
  const [touched, setTouched] = useState({});
  const [submitting, setSubmitting] = useState(false);
  const [form, setForm] = useState({
    email: user?.email || "", full_name: user?.name || "", phone: "", city: "Hargeisa",
    region: "Maroodi Jeex", country: "Somaliland", line1: "", instructions: "",
    shipping_method: "local_delivery", payment_method: "cod", payment_wallet: "zaad",
  });
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const blur = (key) => () => setTouched((t) => ({ ...t, [key]: true }));
  const errors = useMemo(() => validate(form), [form]);

  const { data: shipping = [] } = useQuery({ queryKey: ["shipping"], queryFn: () => api.get("/shipping-methods") });
  const region = REGION_FOR_SHIPPING[form.shipping_method];
  const { data: payments } = useQuery({
    queryKey: ["payment-methods", region], queryFn: () => api.get("/payment-methods", { region }),
  });
  const methods = payments?.methods || [];
  const paymentMethod = methods.some((m) => m.code === form.payment_method) ? form.payment_method : methods[0]?.code;

  const { data: quote, error: quoteError } = useQuery({
    queryKey: ["quote", form.shipping_method, paymentMethod, cart.subtotal_cents, cart.item_count],
    queryFn: () => api.post("/cart/quote", { shipping_method: form.shipping_method, payment_method: paymentMethod || "cod" }),
    enabled: cart.lines.length > 0,
    placeholderData: (previous) => previous,
  });

  if (cartLoading) return <Loading />;
  if (!cart.lines.length) {
    return (
      <div className="container-x py-24">
        <h1 className="text-4xl font-extrabold">Checkout</h1>
        <p className="mt-4 text-muted-foreground">Your cart is empty.</p>
        <Link to="/shop" className="btn-primary mt-8">Browse products</Link>
      </div>
    );
  }

  const submit = async (e) => {
    e.preventDefault();
    setTouched({ email: true, full_name: true, phone: true, city: true, line1: true });
    if (Object.keys(errors).length) {
      toast.error("Please complete the highlighted fields.");
      return;
    }
    setSubmitting(true);
    try {
      const { order, payment } = await api.post("/checkout", {
        email: form.email.trim(),
        address: { full_name: form.full_name.trim(), phone: form.phone.trim(), city: form.city.trim(),
          region: form.region.trim() || form.city.trim(), country: form.country.trim(), line1: form.line1.trim(),
          instructions: form.instructions.trim() || null },
        shipping_method: form.shipping_method, payment_method: paymentMethod,
        payment_wallet: paymentMethod === "mobile_money" ? form.payment_wallet : null,
        origin_url: window.location.origin + (process.env.PUBLIC_URL || ""),
      });
      sessionStorage.setItem("somtech.lastOrder", JSON.stringify({ order, payment }));
      queryClient.invalidateQueries({ queryKey: ["cart"] });
      if (payment.checkout_url) {
        window.location.assign(payment.checkout_url);
        return;
      }
      navigate(`/order-confirmation?order=${order.order_number}`);
    } catch (err) {
      toast.error(err.message);
      queryClient.invalidateQueries({ queryKey: ["cart"] });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="container-x py-12">
      <h1 className="text-4xl font-extrabold sm:text-5xl">Checkout</h1>
      {!user && (
        <p className="mt-3 text-sm text-muted-foreground">
          Checking out as a guest. Have an account? <Link to="/login?next=/checkout" className="text-brand underline">Sign in</Link>
        </p>
      )}
      <form onSubmit={submit} noValidate className="mt-10 grid gap-10 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-7">
          <Step number="1" title="Contact & address">
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="sm:col-span-2">
                <Field id="email" label="Email" type="email" autoComplete="email" value={form.email}
                  onChange={set("email")} onBlur={blur("email")} error={errors.email} touched={touched.email} />
              </div>
              <Field id="full_name" label="Full name" autoComplete="name" value={form.full_name}
                onChange={set("full_name")} onBlur={blur("full_name")} error={errors.full_name} touched={touched.full_name} />
              <Field id="phone" label="Phone (WhatsApp)" type="tel" autoComplete="tel" placeholder="+252 63 …"
                value={form.phone} onChange={set("phone")} onBlur={blur("phone")} error={errors.phone} touched={touched.phone} />
              <Field id="city" label="City" autoComplete="address-level2" value={form.city}
                onChange={set("city")} onBlur={blur("city")} error={errors.city} touched={touched.city} />
              <Field id="country" label="Country" autoComplete="country-name" value={form.country} onChange={set("country")} />
              <div className="sm:col-span-2">
                <Field id="line1" label="Address / district / landmark" autoComplete="street-address"
                  placeholder="e.g. Jigjiga Yar, near the Total station" value={form.line1}
                  onChange={set("line1")} onBlur={blur("line1")} error={errors.line1} touched={touched.line1} />
              </div>
              <div className="sm:col-span-2">
                <label htmlFor="instructions" className="mb-1 block text-sm font-medium">Delivery notes (optional)</label>
                <textarea id="instructions" rows={2} maxLength={300} className="field" value={form.instructions}
                  onChange={set("instructions")} />
              </div>
            </div>
          </Step>

          <Step number="2" title="Delivery">
            <fieldset className="grid gap-px border border-border bg-border">
              <legend className="sr-only">Delivery method</legend>
              {shipping.map((m) => (
                <label key={m.code} className={`flex cursor-pointer items-start gap-3 bg-white p-4 hover:bg-secondary ${form.shipping_method === m.code ? "outline outline-2 -outline-offset-2 outline-brand" : ""}`}>
                  <input type="radio" name="shipping" value={m.code} checked={form.shipping_method === m.code}
                    onChange={set("shipping_method")} className="mt-1 accent-[#002FA7]" data-testid="shipping-option" />
                  <span className="flex-1">
                    <span className="flex justify-between gap-3 text-sm font-medium">
                      {m.name}<span>{m.cost_cents ? money(m.cost_cents) : "Free"}</span>
                    </span>
                    <span className="block text-xs text-muted-foreground">{m.eta} · {m.description}</span>
                  </span>
                </label>
              ))}
            </fieldset>
          </Step>

          <Step number="3" title="Payment">
            <fieldset className="grid gap-px border border-border bg-border">
              <legend className="sr-only">Payment method</legend>
              {methods.map((m) => (
                <label key={m.code} className={`flex cursor-pointer items-start gap-3 bg-white p-4 hover:bg-secondary ${paymentMethod === m.code ? "outline outline-2 -outline-offset-2 outline-brand" : ""}`}>
                  <input type="radio" name="payment" value={m.code} checked={paymentMethod === m.code}
                    onChange={set("payment_method")} className="mt-1 accent-[#002FA7]" data-testid="payment-option" />
                  <span>
                    <span className="block text-sm font-medium">{m.label}</span>
                    <span className="block text-xs text-muted-foreground">{m.description}</span>
                  </span>
                </label>
              ))}
            </fieldset>
            {paymentMethod === "mobile_money" && (
              <div className="mt-4 flex gap-2" role="radiogroup" aria-label="Wallet">
                {[["zaad", "Zaad"], ["edahab", "eDahab"]].map(([code, label]) => (
                  <button key={code} type="button" role="radio" aria-checked={form.payment_wallet === code}
                    onClick={() => setForm((f) => ({ ...f, payment_wallet: code }))}
                    className={`border px-4 py-2 text-sm ${form.payment_wallet === code ? "border-brand bg-brand text-white" : "border-border"}`}>
                    {label}
                  </button>
                ))}
              </div>
            )}
          </Step>
        </div>

        <aside className="lg:col-span-5">
          <div className="border border-border lg:sticky lg:top-24">
            <h2 className="border-b border-border px-6 py-4 text-lg font-bold">Order summary</h2>
            <ul className="divide-y divide-border">
              {cart.lines.map((l) => (
                <li key={l.product_id} className="flex gap-3 px-6 py-4 text-sm">
                  <img src={l.image} alt="" className="h-14 w-14 bg-secondary object-cover" />
                  <span className="flex-1">{l.name}<span className="block text-muted-foreground">× {l.quantity}</span></span>
                  <span>{money(l.line_total_cents)}</span>
                </li>
              ))}
            </ul>
            <div className="space-y-4 border-t border-border p-6">
              <FreeShippingMeter subtotal={cart.subtotal_cents} threshold={cart.free_shipping_threshold_cents} />
              <dl className="space-y-2 text-sm">
                <div className="flex justify-between"><dt>Subtotal</dt><dd>{money(quote?.subtotal_cents ?? cart.subtotal_cents)}</dd></div>
                <div className="flex justify-between"><dt>Delivery</dt><dd>{quote ? (quote.shipping_cents ? money(quote.shipping_cents) : "Free") : "…"}</dd></div>
                {quote?.discount_cents > 0 && <div className="flex justify-between text-success"><dt>Discount</dt><dd>−{money(quote.discount_cents)}</dd></div>}
                <div className="flex justify-between border-t border-border pt-3 text-base font-semibold">
                  <dt>Total</dt><dd data-testid="checkout-total" className="font-display text-xl">{quote ? money(quote.total_cents) : "…"}</dd>
                </div>
              </dl>
              {quoteError && <p className="text-sm text-alert">{quoteError.message}</p>}
              <button type="submit" data-testid="place-order" disabled={submitting || !paymentMethod} className="btn-primary w-full">
                {submitting ? "Placing order…" : "Place order"}
              </button>
              <p className="text-xs text-muted-foreground">Stock is reserved while you complete payment.</p>
            </div>
          </div>
        </aside>
      </form>
    </div>
  );
}
