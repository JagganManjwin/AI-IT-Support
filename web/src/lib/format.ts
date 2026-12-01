import type { RunState, Scalar } from "../api/types";

export const percent = (rate: number) => `${Math.round(rate * 100)}%`;

export const dateTime = (iso: string) =>
  new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });

export const shortDateTime = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

export const duration = (seconds: number | null) => {
  if (seconds === null) return "—";
  if (seconds < 1) return "under 1 s";
  return seconds < 90 ? `${seconds.toFixed(1)} s` : `${Math.round(seconds / 60)} min`;
};

export const value = (scalar: Scalar | undefined) =>
  scalar === null || scalar === undefined ? "—" : typeof scalar === "boolean" ? (scalar ? "true" : "false") : String(scalar);

export const action = (id: string | null, params: Record<string, string> = {}) => {
  const args = Object.entries(params).map(([name, v]) => `${name}=${v}`);
  return id === null ? "no action" : args.length ? `${id}(${args.join(", ")})` : id;
};

export const stateLabel: Record<RunState, string> = {
  running: "Running",
  awaiting_approval: "Awaiting approval",
  resolved: "Resolved",
  escalated: "Escalated",
};
