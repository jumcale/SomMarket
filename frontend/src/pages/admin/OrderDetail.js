import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { dateTime, money, pct, titleCase } from "@/lib/format";
import { Panel, StatusPill } from "@/components/admin/ui";
import { ErrorState, Loading } from "@/components/store/States";

const REFUNDABLE = ["paid", "partially_refunded", "refund_pending", "paid_requires_refund"];

export default function OrderDetail() {
  const { number } = useParams();
  const queryClient = useQueryClient();
  const [target, setTarget] = useState("");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const { data: order, isLoading, error } = useQuery({
    queryKey: ["admin", "order", number], queryFn: () => api.get(`/admin/orders/${number}`),
  });
  const { data: meta } = useQuery({ queryKey: ["admin", "orders"], queryFn: () => api.get("/admin/orders") });

  if (isLoading) return <Loading label="Loading order" />;
  if (error) return <ErrorState error={error} title="Order not found" />;

  const run = async (fn, success) => {
    setBusy(true);
    try {
      await fn();
      toast.success(success);
      queryClient.invalidateQueries({ queryKey: ["admin"] });
    } catch (err) {
      toast.error(err.message);
    } finally {
      setBusy(false);
    }
  };
  const next = meta?.manual_transitions?.[order.status] || [];
  const econ = order.internal_economics || {};
  const remaining = order.total_cents - (order.refunded_cents || 0);

  return (
    <div className="space-y-4">
      <Link to="/admin/orders" className="text-sm text-muted-foreground hover:text-white">← Orders</Link>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-mono text-2xl font-bold">{order.order_number}</h1>
        <StatusPill status={order.status} />
        <span className="text-sm text-muted-foreground">{titleCase(order.payment_method)} · {titleCase(order.payment_status)}</span>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Panel title="Items" className="lg:col-span-2">
          <table className="w-full text-sm">
            <tbody className="divide-y divide-border">
              {order.items.map((i) => (
                <tr key={i.product_id}>
                  <td className="py-2">{i.name}<span className="block font-mono text-xs text-muted-foreground">{i.sku}</span></td>
                  <td className="py-2 text-right tabular-nums text-muted-foreground">{i.quantity} × {money(i.unit_price_cents)}</td>
                  <td className="py-2 text-right tabular-nums">{money(i.line_total_cents)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <dl className="mt-4 space-y-1 border-t border-border pt-4 text-sm">
            <div className="flex justify-between"><dt className="text-muted-foreground">Subtotal</dt><dd>{money(order.subtotal_cents)}</dd></div>
            {order.discount_cents > 0 && <div className="flex justify-between"><dt className="text-muted-foreground">Discount</dt><dd>−{money(order.discount_cents)}</dd></div>}
            <div className="flex justify-between"><dt className="text-muted-foreground">{order.shipping_method_name}</dt><dd>{money(order.shipping_cents)}</dd></div>
            <div className="flex justify-between font-semibold"><dt>Total</dt><dd>{money(order.total_cents)}</dd></div>
            {order.refunded_cents > 0 && <div className="flex justify-between text-red-300"><dt>Refunded</dt><dd>−{money(order.refund_settled_cents ?? order.refunded_cents)}</dd></div>}
          </dl>
        </Panel>
        <Panel title="Unit economics (internal)">
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between"><dt className="text-muted-foreground">Landed cost</dt><dd>{money(econ.landed_cost_cents)}</dd></div>
            <div className="flex justify-between"><dt className="text-muted-foreground">Gross profit</dt><dd>{money(econ.gross_profit_cents)}</dd></div>
            <div className="flex justify-between"><dt className="text-muted-foreground">Contribution</dt><dd>{money(econ.contribution_profit_cents)}</dd></div>
            <div className="flex justify-between"><dt className="text-muted-foreground">Contribution margin</dt><dd>{pct(econ.contribution_margin_pct)}</dd></div>
          </dl>
          <p className="mt-3 text-xs text-muted-foreground">Estimates from the pricing engine's cost model.</p>
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Panel title="Customer & delivery">
          <p className="text-sm">{order.customer_name}</p>
          <p className="text-sm text-muted-foreground">{order.customer_email} · {order.customer_phone}</p>
          <p className="mt-3 text-sm text-muted-foreground">
            {order.shipping_address?.line1}, {order.shipping_address?.city}, {order.shipping_address?.country}
          </p>
          {order.tracking_number && <p className="mt-3 font-mono text-xs">Tracking {order.tracking_number}</p>}
        </Panel>

        <Panel title="Actions">
          <div className="space-y-5">
            {order.payment_status !== "paid" && ["mobile_money", "bank_transfer"].includes(order.payment_method)
              && ["PENDING", "PAYMENT_PENDING"].includes(order.status) && (
              <div>
                <p className="mb-2 text-xs text-muted-foreground">Customer reference: {order.payment_reference || "not submitted"}</p>
                <button type="button" disabled={busy} className="btn w-full bg-[#0055FF] text-white hover:bg-[#0044cc]"
                  onClick={() => run(() => api.post(`/admin/orders/${number}/verify-payment`, { reference: order.payment_reference || "" }), "Payment verified")}>
                  Verify payment received
                </button>
              </div>
            )}
            {next.length > 0 && (
              <form className="flex gap-2" onSubmit={(e) => {
                e.preventDefault();
                if (target) run(() => api.patch(`/admin/orders/${number}/status`, { status: target, note: "Updated from dashboard" }), `Moved to ${titleCase(target)}`);
              }}>
                <label htmlFor="next-status" className="sr-only">Next status</label>
                <select id="next-status" data-testid="next-status" value={target} onChange={(e) => setTarget(e.target.value)} className="field bg-card py-2">
                  <option value="">Move to…</option>
                  {next.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
                </select>
                <button type="submit" disabled={busy || !target} className="btn border border-border hover:bg-white/10">Apply</button>
              </form>
            )}
            {REFUNDABLE.includes(order.payment_status) && remaining > 0 && (
              <form className="space-y-2" onSubmit={(e) => {
                e.preventDefault();
                run(() => api.post(`/admin/orders/${number}/refund`, {
                  reason, amount: amount ? Number(amount) : undefined,
                }), "Refund submitted");
              }}>
                <p className="label">Refund · {money(remaining)} refundable</p>
                <input type="number" min="0.01" step="0.01" max={remaining / 100} value={amount} onChange={(e) => setAmount(e.target.value)}
                  placeholder={`Amount (blank = ${money(remaining)})`} aria-label="Refund amount" className="field bg-card py-2" />
                <input required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason"
                  aria-label="Refund reason" className="field bg-card py-2" />
                <button type="submit" data-testid="refund-submit" disabled={busy} className="btn w-full border border-red-500/50 text-red-300 hover:bg-red-500/10">
                  {order.payment_method === "card" ? "Refund via Stripe" : "Record refund paid out"}
                </button>
              </form>
            )}
            {!next.length && !(REFUNDABLE.includes(order.payment_status) && remaining > 0) && (
              <p className="text-sm text-muted-foreground">No further actions for this order.</p>
            )}
          </div>
        </Panel>

        <Panel title="History">
          <ol className="space-y-3 text-sm">
            {(order.history || []).map((h, i) => (
              <li key={i} className="border-l-2 border-[#338ced] pl-3">
                <p>{titleCase(h.to_status)}</p>
                <p className="text-xs text-muted-foreground">{dateTime(h.created_at)} · {h.actor_email}{h.note ? ` · ${h.note}` : ""}</p>
              </li>
            ))}
          </ol>
          {order.refunds?.length > 0 && (
            <>
              <p className="label mt-5">Refunds</p>
              <ul className="mt-2 space-y-1 text-sm">
                {order.refunds.map((r) => (
                  <li key={r.id} className="flex justify-between"><span>{titleCase(r.method)} · {r.status}</span><span>{money(r.amount_cents)}</span></li>
                ))}
              </ul>
            </>
          )}
        </Panel>
      </div>
    </div>
  );
}
