import { useQuery } from "@tanstack/react-query";
import type {
  ActionSpec,
  AuditEvent,
  FleetItem,
  Health,
  InjectResponse,
  Metrics,
  PolicyResponse,
  Run,
  RunListItem,
  Scenario,
  SessionResponse,
  Telemetry,
} from "./types";

const POLL_MS = 5000;

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { error?: { message?: string } } | null;
    throw new Error(payload?.error?.message ?? `The server answered ${response.status}`);
  }
  return (await response.json()) as T;
}

const get = <T>(path: string) => request<T>("GET", path);
const post = <T>(path: string, body?: unknown) => request<T>("POST", path, body);
const id = encodeURIComponent;

export const api = {
  startSession: (device_id: string, message: string, scenario_id?: string) =>
    post<SessionResponse>("/intake/sessions", { device_id, message, scenario_id }),
  sendMessage: (session: string, message: string) =>
    post<SessionResponse>(`/intake/sessions/${id(session)}/messages`, { message }),
  submit: (session: string) => post<Run>(`/intake/sessions/${id(session)}/submit`),
  startRun: (injected: InjectResponse) =>
    post<Run>("/runs", {
      device_id: injected.device_id,
      complaint: injected.complaint,
      clarification: injected.clarification_answer,
      scenario_id: injected.scenario_id,
    }),
  inject: (scenario: string, device_id?: string) =>
    post<InjectResponse>(`/scenarios/${id(scenario)}/inject`, { device_id }),
  reset: (device: string) => post<{ device_id: string }>(`/fleet/${id(device)}/reset`),
  approve: (run: string, approver: string, comment: string) =>
    post<Run>(`/runs/${id(run)}/approve`, { approver, comment }),
  reject: (run: string, approver: string, comment: string) =>
    post<Run>(`/runs/${id(run)}/reject`, { approver, comment }),
};

export const useHealth = () => useQuery({ queryKey: ["health"], queryFn: () => get<Health>("/health") });

export const useMetrics = () =>
  useQuery({ queryKey: ["metrics"], queryFn: () => get<Metrics>("/metrics"), refetchInterval: POLL_MS });

export const useFleet = () =>
  useQuery({ queryKey: ["fleet"], queryFn: () => get<FleetItem[]>("/fleet"), refetchInterval: POLL_MS });

export const useTelemetry = (device: string) =>
  useQuery({
    queryKey: ["telemetry", device],
    queryFn: () => get<Telemetry[]>(`/fleet/${id(device)}/telemetry?limit=50`),
    refetchInterval: POLL_MS,
  });

export const useRuns = (filters: { state?: string; verdict?: string; limit?: number } = {}) => {
  const query = new URLSearchParams();
  if (filters.state) query.set("state", filters.state);
  if (filters.verdict) query.set("verdict", filters.verdict);
  if (filters.limit) query.set("limit", String(filters.limit));
  return useQuery({
    queryKey: ["runs", filters],
    queryFn: () => get<RunListItem[]>(`/runs?${query}`),
    refetchInterval: POLL_MS,
  });
};

export const useRun = (run: string) =>
  useQuery({ queryKey: ["run", run], queryFn: () => get<Run>(`/runs/${id(run)}`), refetchInterval: POLL_MS });

export const useRunAudit = (run: string) =>
  useQuery({
    queryKey: ["run-audit", run],
    queryFn: () => get<AuditEvent[]>(`/runs/${id(run)}/audit`),
    refetchInterval: POLL_MS,
  });

export const useAudit = (stage: string) =>
  useQuery({
    queryKey: ["audit", stage],
    queryFn: () => get<AuditEvent[]>(`/audit?limit=200${stage ? `&stage=${id(stage)}` : ""}`),
    refetchInterval: POLL_MS,
  });

export const useScenarios = () =>
  useQuery({ queryKey: ["scenarios"], queryFn: () => get<Scenario[]>("/scenarios"), staleTime: Infinity });

export const useCatalog = () =>
  useQuery({ queryKey: ["catalog"], queryFn: () => get<ActionSpec[]>("/governance/catalog"), staleTime: Infinity });

export const usePolicy = () =>
  useQuery({ queryKey: ["policy"], queryFn: () => get<PolicyResponse>("/governance/policy"), staleTime: Infinity });
