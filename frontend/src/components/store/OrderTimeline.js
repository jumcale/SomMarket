import { dateTime, titleCase } from "@/lib/format";

const FLOW = ["PENDING", "PAID", "PROCESSING", "PACKED", "SHIPPED", "DELIVERED"];

export function StatusBadge({ status }) {
  const tone = ["CANCELLED", "FAILED", "REFUNDED"].includes(status) ? "border-alert text-alert"
    : status === "DELIVERED" ? "border-[#15803D] text-[#15803D]" : "border-brand text-brand";
  return <span data-testid="order-status" className={`inline-block border px-2 py-0.5 text-xs font-semibold uppercase tracking-wider ${tone}`}>{titleCase(status)}</span>;
}

export default function OrderTimeline({ order }) {
  const reached = new Set((order.history || []).map((h) => h.to_status));
  reached.add(order.status);
  return (
    <ol className="grid grid-cols-2 gap-px border border-border bg-border sm:grid-cols-6">
      {FLOW.map((step) => {
        const done = reached.has(step) || (step === "PAID" && reached.has("PAYMENT_PENDING") && order.payment_status === "paid");
        const when = order.history?.find((h) => h.to_status === step)?.created_at;
        return (
          <li key={step} className={`p-3 text-xs ${done ? "bg-brand text-white" : "bg-white text-muted-foreground"}`}>
            <p className="font-semibold uppercase tracking-wider">{titleCase(step)}</p>
            <p className="mt-1 opacity-80">{when ? dateTime(when) : done ? "Done" : "—"}</p>
          </li>
        );
      })}
    </ol>
  );
}
