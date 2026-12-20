import { Info } from "@phosphor-icons/react";
import { DEMO_MODE } from "@/lib/config";

export default function DemoBanner({ dark = false }) {
  if (!DEMO_MODE) return null;
  return (
    <div
      data-testid="demo-banner"
      className={`border-b text-xs ${dark ? "border-white/10 bg-[#0055FF]/15 text-blue-100" : "border-brand/20 bg-brand-light text-brand"}`}
    >
      <div className="container-x flex items-center gap-2 py-2">
        <Info size={14} weight="bold" aria-hidden />
        <span>
          <strong className="font-semibold">Preview.</strong> The catalogue and dashboards are a snapshot of the real API;
          orders are simulated. Nothing is charged or shipped.
        </span>
      </div>
    </div>
  );
}
