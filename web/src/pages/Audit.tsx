import { useState } from "react";
import { Link } from "react-router-dom";
import { useAudit } from "../api/client";
import type { AuditEvent } from "../api/types";
import { Card, Empty, Mono, Page, QueryState } from "../components/ui";
import { dateTime } from "../lib/format";

const STAGES = [
  "Intake",
  "Endpoint telemetry",
  "Incident",
  "Knowledge",
  "Diagnosis",
  "Governance",
  "Approval",
  "Remote action",
  "Validation",
  "Outcome",
];

export function Audit() {
  const [stage, setStage] = useState("");
  const [run, setRun] = useState("");
  const audit = useAudit(stage);
  const events = audit.data?.filter((event) => event.run_id.includes(run.trim()));
  return (
    <Page title="Audit" subtitle="Append-only, newest first. The database refuses changes and deletions.">
      <div className="flex flex-wrap gap-4">
        <label className="flex items-center gap-2 text-muted">
          Stage
          <select className="field" value={stage} onChange={(e) => setStage(e.target.value)}>
            <option value="">All</option>
            {STAGES.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-muted">
          Run
          <input
            className="field font-mono text-ink"
            placeholder="run-…"
            value={run}
            onChange={(e) => setRun(e.target.value)}
          />
        </label>
      </div>
      <Card>
        {!events ? (
          <QueryState query={audit} />
        ) : events.length === 0 ? (
          <Empty>{stage || run ? "No events match these filters." : "No events yet."}</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th scope="col">Time</th>
                  <th scope="col">Run</th>
                  <th scope="col">Stage</th>
                  <th scope="col">Actor</th>
                  <th scope="col">Message</th>
                </tr>
              </thead>
              <tbody>
                {events.map((event, index) => (
                  <Row key={`${event.run_id}-${event.at}-${index}`} event={event} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </Page>
  );
}

function Row({ event }: { event: AuditEvent }) {
  return (
    <tr>
      <td className="whitespace-nowrap text-muted">{dateTime(event.at)}</td>
      <td className="whitespace-nowrap">
        <Link to={`/runs/${event.run_id}`}>
          <Mono>{event.run_id}</Mono>
        </Link>
      </td>
      <td className="whitespace-nowrap">{event.stage}</td>
      <td className="whitespace-nowrap text-muted">{event.actor}</td>
      <td className="min-w-72">
        {event.message}
        {Object.keys(event.data).length > 0 && (
          <details>
            <summary className="cursor-pointer text-xs text-muted">Data</summary>
            <pre className="mt-1 max-h-96 max-w-2xl overflow-auto rounded border border-line bg-canvas p-2 font-mono text-xs">
              {JSON.stringify(event.data, null, 2)}
            </pre>
          </details>
        )}
      </td>
    </tr>
  );
}
