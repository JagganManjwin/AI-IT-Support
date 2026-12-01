import { Link, useParams } from "react-router-dom";
import { useHealth, useRun, useRunAudit } from "../api/client";
import type { AuditEvent, Diagnosis, Run, Telemetry } from "../api/types";
import { CheckTable } from "../components/CheckTable";
import { EvidenceTable } from "../components/EvidenceTable";
import { RuleTable } from "../components/RuleTable";
import { type Step, Stepper, type StepStatus } from "../components/Stepper";
import { Card, Mono, Page, QueryState, StateTag, Tag } from "../components/ui";
import { VerdictChip } from "../components/VerdictChip";
import { action, percent, value } from "../lib/format";

export function RunDetail() {
  const { id = "" } = useParams();
  const run = useRun(id);
  const audit = useRunAudit(id);
  const health = useHealth();
  if (!run.data || !audit.data) {
    return (
      <Page title="Run">
        <QueryState query={run.data ? audit : run} />
      </Page>
    );
  }
  return (
    <Page title={run.data.issue.symptom} subtitle={`${run.data.issue.caller} on ${run.data.device_id}`}>
      <div className="flex flex-wrap items-center gap-3">
        <StateTag state={run.data.state} />
        <VerdictChip verdict={run.data.decision?.verdict ?? null} />
        <Mono>{run.data.id}</Mono>
        {run.data.scenario_id && <Tag>scenario: {run.data.scenario_id}</Tag>}
        {run.data.state === "awaiting_approval" && (
          <Link to="/approvals" className="btn btn-primary hover:no-underline">
            Review in the approval queue
          </Link>
        )}
      </div>
      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <Card>
          <div className="px-5 pt-5">
            <Stepper steps={buildSteps(run.data, audit.data, health.data?.itsm_url ?? null)} />
          </div>
        </Card>
        <Snapshots run={run.data} />
      </div>
    </Page>
  );
}

function buildSteps(run: Run, audit: AuditEvent[], itsmUrl: string | null): Step[] {
  const eventsOf = (stage: string) => audit.filter((event) => event.stage === stage);
  const step = (name: string, status: StepStatus, body?: Step["body"]): Step => {
    const event = eventsOf(name)[name === "Approval" ? eventsOf(name).length - 1 : 0];
    return { name, status, at: event?.at, actor: event?.actor, body };
  };
  const happened = (name: string): StepStatus => (eventsOf(name).length ? "done" : "skipped");
  const { decision, approval, action_result: result, validation } = run;
  const waiting = run.state === "awaiting_approval";

  const approvalStatus: StepStatus =
    decision?.verdict !== "HUMAN_APPROVAL_REQUIRED"
      ? "skipped"
      : approval
        ? approval.decision === "approved"
          ? "done"
          : "failed"
        : "paused";

  return [
    step(
      "Intake",
      happened("Intake"),
      <>
        <p className="whitespace-pre-line">{run.issue.details}</p>
        <p className="text-xs text-muted">
          Category {run.issue.category} · urgency {run.issue.urgency}
          {run.issue.employee_request && ` · employee asked to: ${run.issue.employee_request}`}
        </p>
      </>,
    ),
    step("Endpoint telemetry", happened("Endpoint telemetry"), <p className="text-muted">Snapshot stored with the run.</p>),
    step(
      "Incident",
      happened("Incident"),
      run.incident_number && <IncidentNumber number={run.incident_number} itsmUrl={itsmUrl} />,
    ),
    step("Knowledge", happened("Knowledge"), <Knowledge run={run} />),
    step("Diagnosis", happened("Diagnosis"), run.diagnosis && <DiagnosisBody run={run} diagnosis={run.diagnosis} />),
    step(
      "Governance",
      happened("Governance"),
      decision && (
        <>
          <p className="flex flex-wrap items-center gap-3">
            <VerdictChip verdict={decision.verdict} large />
            <span className="text-muted">catalog risk: {decision.risk ?? "none"}</span>
          </p>
          <RuleTable decision={decision} />
        </>
      ),
    ),
    step(
      "Approval",
      approvalStatus,
      approval ? (
        <p>
          <span className="font-medium">{approval.decision === "approved" ? "Approved" : "Rejected"}</span> by{" "}
          {approval.approver}
          {approval.comment && `: ${approval.comment}`}
        </p>
      ) : waiting ? (
        <p>
          Waiting for a person to decide on <Mono>{action(run.diagnosis?.proposed_action ?? null)}</Mono>.
        </p>
      ) : (
        <p className="text-muted">
          {decision?.verdict === "AUTOMATION_BLOCKED" ? "Not possible: a blocked action cannot be approved." : "Not required."}
        </p>
      ),
    ),
    step(
      "Remote action",
      result ? (result.status === "succeeded" ? "done" : "failed") : "skipped",
      result ? (
        <p>
          <Mono>{action(result.action_id, result.params)}</Mono> {result.status}. {result.output}
        </p>
      ) : (
        <p className="text-muted">{waiting ? "Nothing runs before approval." : "Nothing was executed on the device."}</p>
      ),
    ),
    step(
      "Validation",
      validation ? (validation.recovered ? "done" : "failed") : "skipped",
      validation && (
        <>
          <p>{validation.recovered ? "Fresh telemetry confirms recovery." : "Fresh telemetry shows no recovery."}</p>
          <CheckTable checks={validation.checks} />
        </>
      ),
    ),
    step(
      "Outcome",
      run.state === "resolved" ? "done" : run.state === "escalated" ? "failed" : "skipped",
      <>
        <StateTag state={run.state} />
        {run.outcome_note && <p>{run.outcome_note}</p>}
      </>,
    ),
  ];
}

function IncidentNumber({ number, itsmUrl }: { number: string; itsmUrl: string | null }) {
  // LOC numbers are local fallbacks, so there is no remote record to link to.
  if (!itsmUrl || number.startsWith("LOC")) return <Mono>{number}</Mono>;
  const href = `${itsmUrl}/incident.do?sysparm_query=number=${encodeURIComponent(number)}`;
  return (
    <a href={href} target="_blank" rel="noreferrer">
      <Mono>{number}</Mono>
    </a>
  );
}

function Knowledge({ run }: { run: Run }) {
  if (run.knowledge.length === 0 && run.similar_incidents.length === 0) {
    return <p className="text-muted">Nothing relevant was found.</p>;
  }
  return (
    <>
      <ul className="space-y-1">
        {run.knowledge.map((hit) => (
          <li key={hit.id}>
            <Mono>{hit.id}</Mono> {hit.title}
          </li>
        ))}
      </ul>
      <details>
        <summary className="cursor-pointer text-muted">{run.similar_incidents.length} similar past incidents</summary>
        <ul className="mt-2 space-y-1">
          {run.similar_incidents.map((incident) => (
            <li key={incident.number}>
              <Mono>{incident.number}</Mono> {incident.short_description}{" "}
              <span className="text-muted">
                ({action(incident.resolution_action)}, {incident.outcome})
              </span>
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}

function DiagnosisBody({ run, diagnosis }: { run: Run; diagnosis: Diagnosis }) {
  return (
    <>
      <p className="font-medium">{diagnosis.root_cause}</p>
      <p>
        Proposes <Mono>{action(diagnosis.proposed_action, diagnosis.action_params)}</Mono>
      </p>
      <div className="flex items-center gap-3">
        <span className="text-xs text-muted">Confidence</span>
        <div aria-hidden className="h-1.5 w-40 overflow-hidden rounded-full bg-line">
          <div className="h-full bg-ink" style={{ width: percent(diagnosis.confidence) }} />
        </div>
        <span className="tabular-nums">{percent(diagnosis.confidence)}</span>
      </div>
      <EvidenceTable evidence={diagnosis.evidence} />
      <p className="text-muted">{diagnosis.reasoning}</p>
      {diagnosis.kb_refs.length > 0 && (
        <p className="text-xs text-muted">
          Runbooks relied on: <Mono>{diagnosis.kb_refs.join(", ")}</Mono> · {run.similar_incidents.length} similar incidents
        </p>
      )}
    </>
  );
}

// Width of the simulator's noise per metric; differences inside it are not worth pointing at.
const NOISE: Partial<Record<keyof Telemetry, number>> = {
  cpu_pct: 8,
  mem_pct: 6,
  dns_latency_ms: 6,
  network_latency_ms: 10,
};

const METRICS: [keyof Telemetry, string][] = [
  ["cpu_pct", "CPU %"],
  ["mem_pct", "Memory %"],
  ["disk_free_pct", "Disk free %"],
  ["disk_free_gb", "Disk free GB"],
  ["temp_cache_gb", "Temp cache GB"],
  ["dns_ok", "DNS working"],
  ["dns_latency_ms", "DNS latency ms"],
  ["vpn_connected", "VPN connected"],
  ["packet_loss_pct", "Packet loss %"],
  ["network_latency_ms", "Latency ms"],
  ["uptime_hours", "Uptime h"],
];

function Snapshots({ run }: { run: Run }) {
  const before = run.telemetry;
  const after = run.validation?.telemetry;
  if (!before) return null;
  const rows = METRICS.map(([key, label]) => ({
    label,
    before: value(before[key] as number | boolean),
    after: after ? value(after[key] as number | boolean) : "—",
    changed: after !== undefined && differs(before[key], after[key], NOISE[key] ?? 0),
  }));
  for (const [name, status] of Object.entries(before.services)) {
    const now = after?.services[name];
    if (status === "stopped" || (now !== undefined && now !== status)) {
      rows.push({ label: `Service ${name}`, before: status, after: now ?? "—", changed: now !== undefined && now !== status });
    }
  }
  return (
    <Card title="Device snapshot">
      <table>
        <thead>
          <tr>
            <th scope="col">Metric</th>
            <th scope="col" className="text-right">
              At diagnosis
            </th>
            <th scope="col" className="text-right">
              At validation
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.label} className={row.changed ? "bg-safe-bg" : ""}>
              <td className={row.changed ? "font-medium" : "text-muted"}>
                {row.label}
                {row.changed && <span className="sr-only"> (changed)</span>}
              </td>
              <td className="text-right">
                <Mono>{row.before}</Mono>
              </td>
              <td className="text-right">
                <Mono>{row.after}</Mono>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!after && <p className="border-t border-line px-3 py-2 text-xs text-muted">No validation took place.</p>}
    </Card>
  );
}

function differs(before: unknown, after: unknown, noise: number): boolean {
  if (typeof before === "number" && typeof after === "number") return Math.abs(before - after) > noise;
  return before !== after;
}
