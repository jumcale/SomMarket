import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { money, pct, titleCase } from "@/lib/format";
import { DecisionBadge, ScoreGauge } from "@/components/admin/ui";
import { ErrorState, Loading } from "@/components/store/States";

const DECISIONS = ["BUY", "TEST", "WATCH", "REJECT"];

export default function Products() {
  const [decision, setDecision] = useState("");
  const { data, isLoading, error } = useQuery({ queryKey: ["admin", "products"], queryFn: () => api.get("/admin/products") });
  const { data: profit } = useQuery({ queryKey: ["admin", "profitability"], queryFn: () => api.get("/admin/profitability") });
  const margins = useMemo(() => Object.fromEntries((profit?.rows || []).map((r) => [r.id, r])), [profit]);

  if (isLoading) return <Loading label="Loading products" />;
  if (error) return <ErrorState error={error} />;
  const items = data.items.filter((p) => !decision || p.opportunity_decision === decision);

  return (
    <div className="space-y-4">
      <div>
        <p className="label">Catalogue intelligence</p>
        <h1 className="mt-1 text-3xl font-bold">Products & opportunity</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted-foreground">
          Opportunity scores combine demand, margin, competition, repeat purchase, shipping weight, local gap and trend,
          minus return, counterfeit and shipping risk. Signals are labelled assumptions until evidence is attached.
        </p>
      </div>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by decision">
        <button type="button" onClick={() => setDecision("")} className={`border px-3 py-1.5 text-xs ${!decision ? "border-[#338ced]" : "border-border text-muted-foreground"}`}>All · {data.total}</button>
        {DECISIONS.map((d) => (
          <button key={d} type="button" onClick={() => setDecision(d)}
            className={`border px-3 py-1.5 text-xs ${decision === d ? "border-[#338ced]" : "border-border text-muted-foreground hover:text-white"}`}>
            {d} · {data.items.filter((p) => p.opportunity_decision === d).length}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto border border-border bg-card">
        <table className="w-full text-sm" data-testid="products-table">
          <thead className="label border-b border-border text-left">
            <tr>{["Score", "Product", "Decision", "Status", "Landed", "Price", "Contribution", "Risk", "Confidence"].map((h) => <th key={h} className="px-4 py-3 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-border tabular-nums">
            {items.map((p) => (
              <tr key={p.id} className="hover:bg-white/5">
                <td className="px-4 py-2"><ScoreGauge score={p.opportunity_score} decision={p.opportunity_decision} /></td>
                <td className="px-4 py-2">{p.name}<span className="block font-mono text-xs text-muted-foreground">{p.sku} · {titleCase(p.category)}</span></td>
                <td className="px-4 py-2"><DecisionBadge decision={p.opportunity_decision} /></td>
                <td className="px-4 py-2 text-muted-foreground">{titleCase(p.status)}</td>
                <td className="px-4 py-2">{money(p.landed_cost_cents)}</td>
                <td className="px-4 py-2">{money(p.price_cents)}</td>
                <td className={`px-4 py-2 ${margins[p.id]?.margin_alert ? "text-red-300" : ""}`}>{pct(margins[p.id]?.contribution_margin_pct)}</td>
                <td className="px-4 py-2">{titleCase(p.risk_level || "")}</td>
                <td className="px-4 py-2 text-muted-foreground">{titleCase(p.confidence || "")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
