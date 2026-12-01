import { useState } from "react";
import { Link } from "react-router-dom";
import { useRuns } from "../api/client";
import type { RunListItem } from "../api/types";
import { Card, Empty, Mono, Page, QueryState, StateTag } from "../components/ui";
import { VerdictChip } from "../components/VerdictChip";
import { action, shortDateTime } from "../lib/format";

export function Runs() {
  const [state, setState] = useState("");
  const [verdict, setVerdict] = useState("");
  const runs = useRuns({ state, verdict });
  return (
    <Page title="Runs" subtitle="Every case the agent has handled, newest first.">
      <div className="flex flex-wrap gap-4">
        <label className="flex items-center gap-2 text-muted">
          State
          <select className="field" value={state} onChange={(e) => setState(e.target.value)}>
            <option value="">All</option>
            <option value="awaiting_approval">Awaiting approval</option>
            <option value="resolved">Resolved</option>
            <option value="escalated">Escalated</option>
            <option value="running">Running</option>
          </select>
        </label>
        <label className="flex items-center gap-2 text-muted">
          Verdict
          <select className="field" value={verdict} onChange={(e) => setVerdict(e.target.value)}>
            <option value="">All</option>
            <option>SAFE_FOR_AUTOMATION</option>
            <option>HUMAN_APPROVAL_REQUIRED</option>
            <option>AUTOMATION_BLOCKED</option>
          </select>
        </label>
      </div>
      <Card>{runs.data ? <RunsTable runs={runs.data} filtered={Boolean(state || verdict)} /> : <QueryState query={runs} />}</Card>
    </Page>
  );
}

export function RunsTable({ runs, filtered = false }: { runs: RunListItem[]; filtered?: boolean }) {
  if (runs.length === 0) {
    return (
      <Empty>
        {filtered ? (
          "No runs match these filters."
        ) : (
          <>
            No runs yet — inject a scenario from the <Link to="/lab">lab</Link>.
          </>
        )}
      </Empty>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table>
        <thead>
          <tr>
            <th scope="col">Run</th>
            <th scope="col">Device</th>
            <th scope="col">Reported</th>
            <th scope="col">Proposed action</th>
            <th scope="col">Verdict</th>
            <th scope="col">State</th>
            <th scope="col">Started</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={run.id} className="hover:bg-canvas">
              <td className="whitespace-nowrap">
                <Link to={`/runs/${run.id}`}>
                  <Mono>{run.incident_number ?? run.id}</Mono>
                </Link>
              </td>
              <td className="whitespace-nowrap">
                <Mono>{run.device_id}</Mono>
                <p className="text-xs text-muted">{run.user}</p>
              </td>
              <td className="max-w-56">
                <p className="truncate" title={run.symptom}>
                  {run.symptom}
                </p>
              </td>
              <td>
                <Mono>{action(run.proposed_action)}</Mono>
              </td>
              <td>
                <VerdictChip verdict={run.verdict} />
              </td>
              <td>
                <StateTag state={run.state} />
              </td>
              <td className="whitespace-nowrap text-muted">{shortDateTime(run.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
