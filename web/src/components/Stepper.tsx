import type { ReactNode } from "react";
import { dateTime } from "../lib/format";

export type StepStatus = "done" | "paused" | "skipped" | "failed";

export interface Step {
  name: string;
  status: StepStatus;
  at?: string;
  actor?: string;
  body?: ReactNode;
}

const MARKS: Record<StepStatus, { symbol: string; style: string; label: string }> = {
  done: { symbol: "✓", style: "border-safe bg-safe text-white", label: "Done" },
  paused: { symbol: "‖", style: "border-approval bg-approval-bg text-approval", label: "Paused" },
  skipped: { symbol: "–", style: "border-line bg-surface text-muted", label: "Skipped" },
  failed: { symbol: "!", style: "border-blocked bg-blocked text-white", label: "Stopped" },
};

/** The steps carry the names of the target-architecture boxes. */
export function Stepper({ steps }: { steps: Step[] }) {
  return (
    <ol>
      {steps.map((step, index) => {
        const mark = MARKS[step.status];
        const last = index === steps.length - 1;
        return (
          <li key={step.name} className="relative flex gap-4">
            {!last && <span aria-hidden className="absolute bottom-0 left-[11px] top-6 w-px bg-line" />}
            <span
              aria-hidden
              className={`z-10 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold ${mark.style}`}
            >
              {mark.symbol}
            </span>
            <div className="min-w-0 flex-1 pb-6">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                <h2 className={step.status === "skipped" ? "text-muted" : ""}>{step.name}</h2>
                <p className="text-xs text-muted">
                  {mark.label}
                  {step.actor && ` · ${step.actor}`}
                  {step.at && ` · ${dateTime(step.at)}`}
                </p>
              </div>
              {step.body && <div className="mt-2 space-y-3">{step.body}</div>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
