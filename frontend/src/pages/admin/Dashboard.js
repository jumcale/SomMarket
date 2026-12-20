import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "@/lib/api";
import { date, money, moneyShort, pct, titleCase } from "@/lib/format";
import { DecisionBadge, Panel, ScoreGauge, SERIES, Stat, StatusPill, TableView } from "@/components/admin/ui";
import { ErrorState, Loading } from "@/components/store/States";

const AXIS = { stroke: "rgba(255,255,255,0.15)", tick: { fill: "#A1A1AA", fontSize: 11 }, tickLine: false };

function ChartTooltip({ active, payload, label, format }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="border border-border bg-[#09090B] px-3 py-2 text-xs shadow-lg">
      <p className="text-muted-foreground">{label}</p>
      <p className="mt-1 font-semibold tabular-nums text-white">{format(payload[0].value)}</p>
    </div>
  );
}

function HBars({ rows, valueKey, labelKey, format }) {
  const max = Math.max(1, ...rows.map((r) => r[valueKey]));
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r[labelKey]} className="grid grid-cols-[minmax(0,9rem)_1fr_auto] items-center gap-3 text-sm">
          <span className="truncate text-muted-foreground">{titleCase(r[labelKey])}</span>
          <span className="h-2 bg-white/5" aria-hidden>
            <span className="block h-2 rounded-r" style={{ width: `${(r[valueKey] / max) * 100}%`, background: SERIES }} />
          </span>
          <span className="tabular-nums">{format(r[valueKey])}</span>
        </li>
      ))}
    </ul>
  );
}

export default function Dashboard() {
  const dash = useQuery({ queryKey: ["admin", "dashboard"], queryFn: () => api.get("/admin/dashboard") });
  const analytics = useQuery({ queryKey: ["admin", "analytics"], queryFn: () => api.get("/admin/analytics") });
  if (dash.isLoading || analytics.isLoading) return <Loading label="Loading dashboard" />;
  if (dash.error || analytics.error) return <ErrorState error={dash.error || analytics.error} />;

  const d = dash.data;
  const a = analytics.data;
  const daily = a.daily.map((row) => ({ ...row, day: date(row.date).replace(/ \d{4}$/, "") }));
  const funnel = [
    { stage: "Product views", value: a.funnel.views },
    { stage: "Cart adds", value: a.funnel.cart_adds },
    { stage: "Checkouts", value: a.funnel.checkouts_started },
    { stage: "Paid orders", value: a.funnel.orders_paid },
  ];
  const payments = Object.entries(a.payment_mix).map(([method, orders]) => ({ method, orders }))
    .filter((p) => p.orders > 0).sort((x, y) => y.orders - x.orders);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="label">Overview</p>
          <h1 className="mt-1 text-3xl font-bold">Store performance</h1>
        </div>
        <Link to="orders" className="text-sm text-[#338ced] hover:underline">All orders →</Link>
      </div>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat testId="kpi-revenue" label="Revenue (paid)" value={moneyShort(d.revenue_cents)} hint={`${d.paid_orders_count} paid of ${d.orders_count} orders`} />
        <Stat label="Average order" value={money(d.aov_cents)} />
        <Stat label="Gross margin" value={pct(d.gross_margin_pct)} hint={`${money(d.gross_profit_cents)} gross profit`} />
        <Stat label="Contribution margin" value={pct(d.contribution_margin_pct)} hint="After shipping and payment fees" />
        <Stat label="Conversion" value={d.conversion_rate_pct == null ? "—" : pct(d.conversion_rate_pct)} hint="Paid orders / product views" />
        <Stat label="Inventory at cost" value={moneyShort(d.inventory_value_cents)} hint={`${d.products_published} of ${d.products_total} products live`} />
        <Stat label="Refunds" value={money(d.refunds_cents)} hint={`${d.refunds_count} order(s)`} />
        <Stat label="Failed payments" value={d.failed_payments} />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Panel title="Daily order value" className="lg:col-span-2">
          <div className="h-64" data-testid="chart-daily">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={daily} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                <CartesianGrid vertical={false} stroke="rgba(255,255,255,0.06)" />
                <XAxis dataKey="day" {...AXIS} interval="preserveStartEnd" minTickGap={24} />
                <YAxis {...AXIS} axisLine={false} width={48} tickFormatter={(v) => moneyShort(v)} />
                <Tooltip cursor={{ fill: "rgba(255,255,255,0.05)" }} content={<ChartTooltip format={money} />} />
                <Bar dataKey="revenue_cents" fill={SERIES} radius={[4, 4, 0, 0]} maxBarSize={18} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <TableView rows={a.daily} columns={[["Date", (r) => r.date], ["Orders", (r) => r.orders], ["Order value", (r) => money(r.revenue_cents)]]} />
        </Panel>
        <Panel title="Conversion funnel">
          <HBars rows={funnel} labelKey="stage" valueKey="value" format={(v) => v.toLocaleString()} />
          <p className="mt-4 text-xs text-muted-foreground">
            {a.customers} customers · repeat purchase rate {pct(a.repeat_purchase_rate_pct)}
          </p>
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Panel title="Revenue by category">
          <HBars rows={a.by_category.slice(0, 8)} labelKey="category" valueKey="revenue_cents" format={moneyShort} />
        </Panel>
        <Panel title="Payment method mix">
          <HBars rows={payments} labelKey="method" valueKey="orders" format={(v) => `${v} orders`} />
          <p className="mt-4 text-xs text-muted-foreground">Card payments appear once Stripe is configured.</p>
        </Panel>
        <Panel title="Stock needing attention">
          {d.low_stock.length ? (
            <ul className="divide-y divide-border text-sm">
              {d.low_stock.slice(0, 6).map((p) => (
                <li key={p.id} className="flex items-center justify-between gap-3 py-2">
                  <span className="truncate">{p.name}</span>
                  <span className="shrink-0 font-mono text-xs text-amber-300">{titleCase(p.stock_alert)} · {p.available_quantity}</span>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-muted-foreground">All stock levels healthy.</p>}
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-5">
        <Panel title="Potential winners (not yet sold)" className="lg:col-span-2">
          <ul className="divide-y divide-border">
            {d.potential_winners.slice(0, 5).map((p) => (
              <li key={p.id} className="flex items-center gap-3 py-2 text-sm">
                <ScoreGauge score={p.opportunity_score} decision={p.opportunity_decision} />
                <span className="min-w-0 flex-1 truncate">{p.name}</span>
                <DecisionBadge decision={p.opportunity_decision} />
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-muted-foreground">Scores are rule-based estimates from recorded signals, not market facts.</p>
        </Panel>
        <Panel title="Recent orders" className="lg:col-span-3">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="label text-left"><tr><th className="pb-2 font-medium">Order</th><th className="pb-2 font-medium">Customer</th><th className="pb-2 font-medium">Status</th><th className="pb-2 text-right font-medium">Total</th></tr></thead>
              <tbody className="divide-y divide-border">
                {d.recent_orders.map((o) => (
                  <tr key={o.order_number}>
                    <td className="py-2"><Link className="font-mono text-xs text-[#338ced] hover:underline" to={`orders/${o.order_number}`}>{o.order_number}</Link></td>
                    <td className="py-2">{o.customer_name}</td>
                    <td className="py-2"><StatusPill status={o.status} /></td>
                    <td className="py-2 text-right tabular-nums">{money(o.total_cents)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
      <ul className="space-y-1 text-xs text-muted-foreground">
        {d.data_notes.map((n) => <li key={n}>{n}</li>)}
      </ul>
    </div>
  );
}
