import type { Status } from "../api/types";

const FILL: Record<Status, string> = { ok: "bg-muted", warn: "bg-approval", crit: "bg-accent" };
const WORD: Record<Status, string> = { ok: "", warn: "warning", crit: "critical" };

export function Gauge({ label, percent, status }: { label: string; percent: number; status: Status }) {
  return (
    <div>
      <div className="flex justify-between text-xs">
        <span className="text-muted">{label}</span>
        <span className="tabular-nums">
          {WORD[status] && <span className="mr-1.5 font-medium">{WORD[status]}</span>}
          {percent.toFixed(1)}%
        </span>
      </div>
      <div
        role="meter"
        aria-label={label}
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
        className="mt-1 h-1.5 overflow-hidden rounded-full bg-line"
      >
        <div className={`h-full rounded-full ${FILL[status]}`} style={{ width: `${Math.min(100, percent)}%` }} />
      </div>
    </div>
  );
}
