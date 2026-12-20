import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { dateTime, money, titleCase } from "@/lib/format";
import { StatusPill } from "@/components/admin/ui";
import { ErrorState, Loading } from "@/components/store/States";

export default function Orders() {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "orders"], queryFn: () => api.get("/admin/orders") });

  const items = useMemo(() => {
    if (!data) return [];
    const needle = q.trim().toLowerCase();
    return data.items.filter((o) => (!status || o.status === status)
      && (!needle || [o.order_number, o.customer_email, o.customer_name].some((f) => f?.toLowerCase().includes(needle))));
  }, [data, status, q]);
  const counts = useMemo(() => (data?.items || []).reduce((acc, o) => ({ ...acc, [o.status]: (acc[o.status] || 0) + 1 }), {}), [data]);

  if (isLoading) return <Loading label="Loading orders" />;
  if (error) return <ErrorState error={error} />;

  return (
    <div className="space-y-4">
      <div><p className="label">Fulfilment</p><h1 className="mt-1 text-3xl font-bold">Orders</h1></div>
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter by status">
        <button type="button" onClick={() => setStatus("")} className={`border px-3 py-1.5 text-xs ${!status ? "border-[#338ced] text-white" : "border-border text-muted-foreground"}`}>
          All · {data.items.length}
        </button>
        {data.states.filter((s) => counts[s]).map((s) => (
          <button key={s} type="button" data-testid="status-filter" onClick={() => setStatus(s)}
            className={`border px-3 py-1.5 text-xs ${status === s ? "border-[#338ced] text-white" : "border-border text-muted-foreground hover:text-white"}`}>
            {titleCase(s)} · {counts[s]}
          </button>
        ))}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search order, name, email" aria-label="Search orders"
          className="field ml-auto w-full max-w-xs bg-card py-1.5 sm:w-64" />
      </div>
      <div className="overflow-x-auto border border-border bg-card">
        <table className="w-full text-sm" data-testid="orders-table">
          <thead className="label border-b border-border text-left">
            <tr>{["Order", "Placed", "Customer", "Payment", "Status", "Total"].map((h) => <th key={h} className="px-4 py-3 font-medium last:text-right">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-border">
            {items.map((o) => (
              <tr key={o.order_number} className="hover:bg-white/5">
                <td className="px-4 py-3"><Link to={o.order_number} className="font-mono text-xs text-[#338ced] hover:underline">{o.order_number}</Link></td>
                <td className="px-4 py-3 text-muted-foreground">{dateTime(o.created_at)}</td>
                <td className="px-4 py-3">{o.customer_name}<span className="block text-xs text-muted-foreground">{o.customer_email}</span></td>
                <td className="px-4 py-3">{titleCase(o.payment_method)}<span className="block text-xs text-muted-foreground">{titleCase(o.payment_status)}</span></td>
                <td className="px-4 py-3"><StatusPill status={o.status} /></td>
                <td className="px-4 py-3 text-right tabular-nums">{money(o.total_cents)}</td>
              </tr>
            ))}
            {!items.length && <tr><td colSpan={6} className="px-4 py-10 text-center text-muted-foreground">No orders match.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
