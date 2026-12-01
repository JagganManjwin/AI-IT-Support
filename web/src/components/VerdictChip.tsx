import type { Verdict } from "../api/types";

const STYLES: Record<Verdict, string> = {
  SAFE_FOR_AUTOMATION: "border-transparent bg-safe-bg text-safe",
  HUMAN_APPROVAL_REQUIRED: "border-transparent bg-approval-bg text-approval",
  AUTOMATION_BLOCKED: "border-blocked bg-blocked-bg text-blocked",
};

/** Always carries the verdict as text, never colour alone. */
export function VerdictChip({ verdict, large = false }: { verdict: Verdict | null; large?: boolean }) {
  if (!verdict) return <span className="text-muted">—</span>;
  const size = large ? "px-3 py-1.5 text-sm" : "px-1.5 py-0.5 text-xs";
  return (
    <span className={`inline-block whitespace-nowrap rounded border font-medium ${size} ${STYLES[verdict]}`}>
      {verdict}
    </span>
  );
}
