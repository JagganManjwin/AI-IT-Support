// Mirrors docs/DATA_MODEL.md and src/autoresolve/api/schemas.py.

export type Verdict = "SAFE_FOR_AUTOMATION" | "HUMAN_APPROVAL_REQUIRED" | "AUTOMATION_BLOCKED";
export type RunState = "running" | "awaiting_approval" | "resolved" | "escalated";
export type Criticality = "standard" | "executive" | "critical";
export type Status = "ok" | "warn" | "crit";
export type Scalar = string | number | boolean | null;

export interface Device {
  id: string;
  hostname: string;
  user: string;
  email: string;
  department: string;
  model: string;
  os: string;
  criticality: Criticality;
}

export interface Telemetry {
  device_id: string;
  collected_at: string;
  cpu_pct: number;
  mem_pct: number;
  disk_total_gb: number;
  disk_free_gb: number;
  disk_free_pct: number;
  temp_cache_gb: number;
  top_processes: { name: string; cpu_pct: number; mem_mb: number }[];
  services: Record<string, "running" | "stopped">;
  dns_ok: boolean;
  dns_latency_ms: number;
  network_latency_ms: number;
  packet_loss_pct: number;
  vpn_connected: boolean;
  uptime_hours: number;
  app_crashes_24h: Record<string, number>;
}

export interface FleetItem {
  device: Device;
  telemetry: Telemetry;
  health: { cpu: Status; disk: Status; network: Status; services: Status };
  active_scenario: string | null;
}

export interface IssueSummary {
  device_id: string;
  caller: string;
  symptom: string;
  category: string;
  urgency: "low" | "medium" | "high";
  details: string;
  employee_request: string | null;
}

export interface Evidence {
  metric: string;
  observed: Scalar;
  interpretation: string;
}

export interface Diagnosis {
  root_cause: string;
  category: string;
  confidence: number;
  evidence: Evidence[];
  proposed_action: string | null;
  action_params: Record<string, string>;
  kb_refs: string[];
  reasoning: string;
}

export interface RuleResult {
  rule_id: string;
  name: string;
  effect: Verdict;
  reason: string;
}

export interface GovernanceDecision {
  verdict: Verdict;
  risk: string | null;
  rules_fired: RuleResult[];
  rules_evaluated: number;
  decided_at: string;
}

export interface CheckResult {
  metric: string;
  op: string;
  expected: Scalar;
  observed: Scalar;
  passed: boolean;
}

export interface Run {
  id: string;
  created_at: string;
  updated_at: string;
  device_id: string;
  scenario_id: string | null;
  state: RunState;
  issue: IssueSummary;
  telemetry: Telemetry | null;
  incident_number: string | null;
  knowledge: { id: string; title: string; action_id: string | null; score: number; excerpt: string }[];
  similar_incidents: {
    number: string;
    short_description: string;
    category: string;
    resolution_action: string | null;
    outcome: "resolved" | "escalated";
    score: number;
  }[];
  diagnosis: Diagnosis | null;
  decision: GovernanceDecision | null;
  approval: { approver: string; decision: "approved" | "rejected"; comment: string; at: string } | null;
  action_result: {
    action_id: string;
    params: Record<string, string>;
    status: "succeeded" | "failed" | "rejected";
    output: string;
    executed_at: string;
  } | null;
  validation: { recovered: boolean; checks: CheckResult[]; telemetry: Telemetry } | null;
  outcome_note: string | null;
}

export interface RunListItem {
  id: string;
  created_at: string;
  updated_at: string;
  device_id: string;
  user: string;
  scenario_id: string | null;
  state: RunState;
  symptom: string;
  category: string;
  proposed_action: string | null;
  verdict: Verdict | null;
  incident_number: string | null;
}

export interface AuditEvent {
  run_id: string;
  at: string;
  stage: string;
  actor: string;
  message: string;
  data: Record<string, unknown>;
}

export interface Scenario {
  id: string;
  title: string;
  description: string;
  default_device: string;
  complaint: string;
  clarification_answer: string;
  expected: { action: string | null; verdict: Verdict; rules: string[]; outcome: string; needs_approval: boolean };
}

export interface InjectResponse {
  device_id: string;
  scenario_id: string;
  complaint: string;
  clarification_answer: string;
}

export interface SessionResponse {
  session: {
    id: string;
    device_id: string;
    status: "gathering" | "ready" | "submitted";
    turns: { role: "employee" | "agent"; text: string; at: string }[];
  };
  reply: { ready: boolean; reply: string };
}

export interface ActionSpec {
  id: string;
  title: string;
  description: string;
  risk: "low" | "medium" | "high" | "prohibited";
  user_impact: string;
  params: Record<string, { required: boolean; allowed: string[] | null; protected: string[] | null }>;
  preconditions: { metric: string; op: string; value: Scalar }[];
  success_checks: { metric: string; op: string; value: Scalar }[];
}

export interface PolicyResponse {
  policy: {
    min_confidence_any: number;
    min_confidence_auto: number;
    min_historical_success_rate: number;
    min_historical_sample: number;
    max_auto_actions_per_device_24h: number;
    approval_required_for: string[];
    change_freeze_enabled: boolean;
    change_freeze_reason: string;
    disabled_rules: string[];
  };
  rules: { id: string; name: string; effect: Verdict; enabled: boolean; can_disable: boolean }[];
}

export interface Metrics {
  runs: number;
  resolved: number;
  escalated: number;
  awaiting_approval: number;
  auto_resolution_rate: number;
  approval_rate: number;
  blocked_rate: number;
  escalation_rate: number;
  median_seconds_to_resolve: number | null;
  by_verdict: Record<Verdict, number>;
  by_category: Record<string, number>;
}

export interface Health {
  status: "ok";
  llm_provider: string;
  llm_model: string | null;
  itsm_backend: string;
  itsm_url: string | null;
  version: string;
}
