import { titleCase } from "@/lib/format";

export const SERIES = "#338ced"; // validated against the dark surface (#121214)
const DECISION = {
  BUY: "border-decision-buy text-decision-buy",
  TEST: "border-decision-test text-decision-test",
  WATCH: "border-decision-watch text-decision-watch",
  REJECT: "border-decision-reject text-decision-reject",
};

export function Panel({ title, action, children, className = "" }) {
  return (
    <section className={`min-w-0 border border-border bg-card ${className}`}>
      {title && (
        <header className="flex items-center justify-between gap-3 border-b border-border px-5 py-3">
          <h2 className="text-sm font-semibold tracking-normal">{title}</h2>{action}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint, testId }) {
  return (
    <div className="border border-border bg-card p-5">
      <p className="label">{label}</p>
      <p data-testid={testId} className="mt-2 font-display text-3xl font-bold tabular-nums">{value}</p>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

/** Decision badge: colour is never the only signal; the word is always shown. */
export function DecisionBadge({ decision }) {
  if (!decision) return <span className="text-muted-foreground">—</span>;
  return (
    <span className={`inline-block border bg-black px-2 py-0.5 font-mono text-[11px] font-bold tracking-widest ${DECISION[decision] || ""}`}>
      {decision}
    </span>
  );
}

export function ScoreGauge({ score, decision, size = 44 }) {
  const r = size / 2 - 4;
  const circumference = 2 * Math.PI * r;
  const value = Math.max(0, Math.min(100, score || 0));
  const tone = { BUY: "#10B981", TEST: "#F59E0B", WATCH: "#3B82F6", REJECT: "#EF4444" }[decision] || SERIES;
  return (
    <svg width={size} height={size} role="img" aria-label={`Opportunity score ${value} of 100`}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="rgba(255,255,255,0.1)" strokeWidth="4" />
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={tone} strokeWidth="4" strokeLinecap="round"
        strokeDasharray={`${(value / 100) * circumference} ${circumference}`} transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <text x="50%" y="50%" dominantBaseline="central" textAnchor="middle" className="fill-white font-mono text-[11px] font-bold">
        {Math.round(value)}
      </text>
    </svg>
  );
}

export function StatusPill({ status }) {
  const bad = ["CANCELLED", "FAILED", "REFUNDED", "REFUND_PENDING"].includes(status);
  const good = status === "DELIVERED";
  return (
    <span className={`inline-block border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wider ${bad ? "border-red-500/60 text-red-300" : good ? "border-emerald-500/60 text-emerald-300" : "border-white/20 text-white/80"}`}>
      {titleCase(status)}
    </span>
  );
}

export function TableView({ columns, rows }) {
  return (
    <details className="mt-3 text-xs text-muted-foreground">
      <summary className="cursor-pointer hover:text-white">View as table</summary>
      <table className="mt-2 w-full">
        <thead><tr>{columns.map(([label]) => <th key={label} className="py-1 text-left font-medium">{label}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className="border-t border-border">
              {columns.map(([label, render]) => <td key={label} className="py-1 tabular-nums">{render(row)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}
