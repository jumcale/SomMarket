import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { money } from "@/lib/format";
import OrderTimeline, { StatusBadge } from "@/components/store/OrderTimeline";

export default function TrackOrder() {
  const [params, setParams] = useSearchParams();
  const [number, setNumber] = useState(params.get("order") || "");
  const [email, setEmail] = useState(params.get("email") || "");
  const lookup = { order: params.get("order"), email: params.get("email") };
  const { data: order, error, isFetching } = useQuery({
    queryKey: ["track", lookup],
    queryFn: () => api.get("/track-order", { order_number: lookup.order, email: lookup.email }),
    enabled: Boolean(lookup.order && lookup.email),
    retry: false,
  });

  return (
    <div className="container-x py-16">
      <p className="label">Order status</p>
      <h1 className="mt-2 text-4xl font-extrabold sm:text-5xl">Track your order</h1>
      <form className="mt-8 grid max-w-2xl gap-3 sm:grid-cols-[1fr_1fr_auto]"
        onSubmit={(e) => { e.preventDefault(); setParams({ order: number.trim(), email: email.trim() }); }}>
        <label className="sr-only" htmlFor="order">Order number</label>
        <input id="order" data-testid="track-order-number" className="field" placeholder="Order number" required
          value={number} onChange={(e) => setNumber(e.target.value)} />
        <label className="sr-only" htmlFor="email">Email</label>
        <input id="email" data-testid="track-email" type="email" className="field" placeholder="Email used at checkout" required
          value={email} onChange={(e) => setEmail(e.target.value)} />
        <button type="submit" className="btn-primary" data-testid="track-submit">{isFetching ? "Looking…" : "Track"}</button>
      </form>
      {error && <p role="alert" className="mt-6 text-sm text-alert">{error.message}</p>}
      {order && (
        <section className="mt-12 max-w-4xl space-y-6">
          <div className="flex flex-wrap items-center gap-4">
            <h2 className="font-display text-2xl font-bold">{order.order_number}</h2>
            <StatusBadge status={order.status} />
          </div>
          <OrderTimeline order={order} />
          <dl className="grid gap-px border border-border bg-border text-sm sm:grid-cols-3">
            <div className="bg-white p-4"><dt className="label">Total</dt><dd className="mt-1">{money(order.total_cents)}</dd></div>
            <div className="bg-white p-4"><dt className="label">Delivery</dt><dd className="mt-1">{order.shipping_method_name}</dd></div>
            <div className="bg-white p-4"><dt className="label">Tracking</dt><dd className="mt-1">{order.tracking_number || "Assigned when shipped"}</dd></div>
          </dl>
        </section>
      )}
    </div>
  );
}
