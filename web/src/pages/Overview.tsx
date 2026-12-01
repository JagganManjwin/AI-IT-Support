import { Link } from "react-router-dom";
import { useFleet, useMetrics, useRuns } from "../api/client";
import type { Metrics, Verdict } from "../api/types";
import { DeviceCard } from "../components/DeviceCard";
import { KpiTile } from "../components/KpiTile";
import { Card, Page, QueryState } from "../components/ui";
import { duration, percent } from "../lib/format";
import { RunsTable } from "./Runs";

export function Overview() {
  const metrics = useMetrics();
  const runs = useRuns({ limit: 8 });
  const fleet = useFleet();
  return (
    <Page title="Overview" subtitle="The LLM proposes, policy decides, telemetry verifies.">
      {metrics.data ? <Kpis metrics={metrics.data} /> : <QueryState query={metrics} />}
      <Card title="Recent runs" aside={<Link to="/runs">All runs</Link>}>
        {runs.data ? <RunsTable runs={runs.data} /> : <QueryState query={runs} />}
      </Card>
      <section>
        <h2 className="mb-3">Fleet health</h2>
        {fleet.data ? (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {fleet.data.map((item) => (
              <DeviceCard key={item.device.id} item={item} />
            ))}
          </div>
        ) : (
          <QueryState query={fleet} />
        )}
      </section>
    </Page>
  );
}

function Kpis({ metrics }: { metrics: Metrics }) {
  return (
    <>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <KpiTile
          label="Auto-resolution rate"
          value={percent(metrics.auto_resolution_rate)}
          detail="resolved without a person"
        />
        <KpiTile label="Awaiting approval" value={String(metrics.awaiting_approval)} detail="runs in the queue now" />
        <KpiTile label="Blocked" value={percent(metrics.blocked_rate)} detail="of governance decisions" />
        <KpiTile label="Escalated" value={percent(metrics.escalation_rate)} detail={`${metrics.escalated} of ${metrics.runs} runs`} />
        <KpiTile
          label="Median time to resolve"
          value={duration(metrics.median_seconds_to_resolve)}
          detail="run start to verified recovery"
        />
      </div>
      <VerdictMix counts={metrics.by_verdict} />
    </>
  );
}

const MIX: [Verdict, string][] = [
  ["SAFE_FOR_AUTOMATION", "#1F6B4A"],
  ["HUMAN_APPROVAL_REQUIRED", "#C98A1B"],
  ["AUTOMATION_BLOCKED", "#5A5A5A"],
];

function VerdictMix({ counts }: { counts: Record<Verdict, number> }) {
  const total = MIX.reduce((sum, [verdict]) => sum + counts[verdict], 0);
  return (
    <Card title="Verdict mix">
      <div className="px-4 py-4">
        {total === 0 ? (
          <p className="text-muted">No governance decisions yet.</p>
        ) : (
          <div className="flex h-3 gap-0.5" aria-hidden>
            {MIX.filter(([verdict]) => counts[verdict] > 0).map(([verdict, color]) => (
              <div
                key={verdict}
                title={`${verdict}: ${counts[verdict]} of ${total}`}
                className="rounded-sm"
                style={{ backgroundColor: color, flexGrow: counts[verdict] }}
              />
            ))}
          </div>
        )}
        <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-xs">
          {MIX.map(([verdict, color]) => (
            <li key={verdict} className="flex items-center gap-2">
              <span aria-hidden className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: color }} />
              <span>{verdict}</span>
              <span className="tabular-nums text-muted">
                {counts[verdict]}
                {total > 0 && ` (${percent(counts[verdict] / total)})`}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}
