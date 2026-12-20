import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { money, titleCase } from "@/lib/format";
import { ErrorState, Loading } from "@/components/store/States";

const ALERT_TONE = {
  CRITICAL_STOCK: "text-red-300", REORDER_RECOMMENDED: "text-amber-300", LOW_STOCK: "text-amber-300", OVERSTOCK: "text-sky-300",
};

export default function Inventory() {
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "inventory"], queryFn: () => api.get("/admin/inventory") });
  if (isLoading) return <Loading label="Loading inventory" />;
  if (error) return <ErrorState error={error} />;
  const rows = [...data.rows].sort((a, b) => (b.alert ? 1 : 0) - (a.alert ? 1 : 0) || b.capital_tied_cents - a.capital_tied_cents);
  const capital = rows.reduce((sum, r) => sum + r.capital_tied_cents, 0);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div><p className="label">Warehouse</p><h1 className="mt-1 text-3xl font-bold">Inventory</h1></div>
        <p className="text-sm text-muted-foreground">{rows.length} SKUs · {money(capital)} at landed cost · {data.active_reservations.length} active reservations</p>
      </div>
      <div className="overflow-x-auto border border-border bg-card">
        <table className="w-full text-sm" data-testid="inventory-table">
          <thead className="label border-b border-border text-left">
            <tr>{["Product", "Physical", "Reserved", "Available", "Sold", "Days left", "Capital", "Alert"].map((h) => <th key={h} className="px-4 py-3 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-border tabular-nums">
            {rows.map((r) => (
              <tr key={r.id} className="hover:bg-white/5">
                <td className="px-4 py-2">{r.name}<span className="block font-mono text-xs text-muted-foreground">{r.sku}</span></td>
                <td className="px-4 py-2">{r.stock_quantity}</td>
                <td className="px-4 py-2 text-muted-foreground">{r.reserved_quantity}</td>
                <td className="px-4 py-2">{r.available_quantity}</td>
                <td className="px-4 py-2 text-muted-foreground">{r.units_sold}</td>
                <td className="px-4 py-2">{r.days_of_inventory ?? "—"}</td>
                <td className="px-4 py-2">{money(r.capital_tied_cents)}</td>
                <td className={`px-4 py-2 font-mono text-xs ${ALERT_TONE[r.alert] || "text-muted-foreground"}`}>{r.alert ? titleCase(r.alert) : "OK"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
