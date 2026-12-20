import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CheckCircle } from "@phosphor-icons/react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { money } from "@/lib/format";

function ReferenceForm({ order }) {
  const [reference, setReference] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    if (reference.trim().length < 4) {
      toast.error("Enter the transaction ID from your SMS");
      return;
    }
    setBusy(true);
    try {
      const res = await api.post("/payments/mobile-money/submit", {
        order_number: order.order_number, email: order.customer_email, transaction_reference: reference.trim(),
      });
      setSent(true);
      toast.success(res.message);
    } catch (err) {
      toast.error(err.message);
    } finally {
      setBusy(false);
    }
  };
  if (sent) return <p data-testid="reference-sent" className="mt-4 text-sm text-[#15803D]">Reference received. We will confirm by SMS once verified.</p>;
  return (
    <form onSubmit={submit} className="mt-4 flex flex-col gap-2 sm:flex-row">
      <label htmlFor="reference" className="sr-only">Transaction ID</label>
      <input id="reference" data-testid="reference-input" value={reference} onChange={(e) => setReference(e.target.value)}
        placeholder="Transaction ID, e.g. ZAAD123456" maxLength={60} className="field" />
      <button type="submit" disabled={busy} className="btn-primary shrink-0" data-testid="reference-submit">Submit reference</button>
    </form>
  );
}

export default function OrderConfirmation() {
  const [params] = useSearchParams();
  const number = params.get("order");
  let saved = null;
  try {
    saved = JSON.parse(sessionStorage.getItem("somtech.lastOrder"));
  } catch { /* ignore */ }
  const match = saved?.order?.order_number === number ? saved : null;

  if (!match) {
    return (
      <div className="container-x py-24">
        <h1 className="text-4xl font-extrabold">Order {number}</h1>
        <p className="mt-4 text-muted-foreground">Look up its status with your order number and email.</p>
        <Link to={`/track?order=${number || ""}`} className="btn-primary mt-8">Track this order</Link>
      </div>
    );
  }
  const { order, payment } = match;
  const needsReference = payment.next_action === "submit_transaction_reference";

  return (
    <div className="container-x py-16">
      <div className="max-w-3xl">
        <CheckCircle size={40} className="text-brand" weight="fill" aria-hidden />
        <p className="label mt-6">Order placed</p>
        <h1 className="mt-2 text-4xl font-extrabold sm:text-5xl">Thank you, {order.customer_name.split(" ")[0]}.</h1>
        <p className="mt-4 text-lg">
          Your order number is <strong data-testid="order-number" className="font-display">{order.order_number}</strong>.
          A confirmation goes to {order.customer_email}.
        </p>

        <section className="mt-10 border-2 border-ink p-6">
          <p className="label">Next step</p>
          <p data-testid="payment-instructions" className="mt-2">{payment.instructions}</p>
          {needsReference && <ReferenceForm order={order} />}
        </section>

        <section className="mt-10 border border-border">
          <h2 className="border-b border-border px-6 py-4 text-lg font-bold">Summary</h2>
          <ul className="divide-y divide-border text-sm">
            {order.items.map((item) => (
              <li key={item.product_id} className="flex justify-between px-6 py-3">
                <span>{item.name} × {item.quantity}</span><span>{money(item.line_total_cents)}</span>
              </li>
            ))}
          </ul>
          <dl className="space-y-1 border-t border-border px-6 py-4 text-sm">
            <div className="flex justify-between"><dt>Delivery · {order.shipping_method_name}</dt><dd>{order.shipping_cents ? money(order.shipping_cents) : "Free"}</dd></div>
            <div className="flex justify-between font-semibold"><dt>Total</dt><dd>{money(order.total_cents)}</dd></div>
            <div className="flex justify-between text-muted-foreground"><dt>Estimated delivery</dt><dd>{order.estimated_delivery}</dd></div>
          </dl>
        </section>
        <div className="mt-8 flex flex-wrap gap-3">
          <Link to={`/track?order=${order.order_number}&email=${encodeURIComponent(order.customer_email)}`} className="btn-outline">Track order</Link>
          <Link to="/shop" className="btn-ghost">Continue shopping</Link>
        </div>
      </div>
    </div>
  );
}
