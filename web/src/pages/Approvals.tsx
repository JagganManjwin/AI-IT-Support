import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { api, useCatalog, useFleet, useRun, useRuns } from "../api/client";
import type { Run } from "../api/types";
import { EvidenceTable } from "../components/EvidenceTable";
import { RuleTable } from "../components/RuleTable";
import { Card, CriticalityTag, Empty, ErrorNote, Mono, Page, QueryState, Tag } from "../components/ui";
import { action, percent } from "../lib/format";

const STORAGE_KEY = "autoresolve.approver";

function rememberedApprover(): string {
  try {
    return localStorage.getItem(STORAGE_KEY) ?? "";
  } catch {
    return ""; // storage can be blocked; typing the name again is fine
  }
}

function rememberApprover(name: string) {
  try {
    localStorage.setItem(STORAGE_KEY, name);
  } catch {
    // same as above
  }
}

export function Approvals() {
  const queue = useRuns({ state: "awaiting_approval" });
  const [approver, setApprover] = useState(rememberedApprover);
  const [decided, setDecided] = useState<Run | null>(null);
  return (
    <Page title="Approvals" subtitle="Nothing here has touched a device. Each action runs only if you approve it.">
      <label className="flex items-center gap-2 text-muted">
        Your name
        <input
          className="field text-ink"
          value={approver}
          maxLength={100}
          onChange={(e) => {
            setApprover(e.target.value);
            rememberApprover(e.target.value);
          }}
        />
      </label>
      {decided && (
        <p role="status" className="rounded border border-line bg-surface px-4 py-3">
          <Mono>{decided.incident_number}</Mono> {decided.approval?.decision}. The case is now{" "}
          <span className="font-medium">{decided.state}</span>. <Link to={`/runs/${decided.id}`}>Open run</Link>
        </p>
      )}
      {queue.data ? (
        queue.data.length === 0 ? (
          <Card>
            <Empty>Nothing is waiting for approval.</Empty>
          </Card>
        ) : (
          queue.data.map((item) => (
            <PendingRun key={item.id} runId={item.id} approver={approver.trim()} onDecided={setDecided} />
          ))
        )
      ) : (
        <Card>
          <QueryState query={queue} />
        </Card>
      )}
    </Page>
  );
}

function PendingRun({
  runId,
  approver,
  onDecided,
}: {
  runId: string;
  approver: string;
  onDecided: (run: Run) => void;
}) {
  const query = useRun(runId);
  const fleet = useFleet();
  const catalog = useCatalog();
  const queries = useQueryClient();
  const commentId = useId();
  const [comment, setComment] = useState("");
  const decide = useMutation({
    mutationFn: (approve: boolean) =>
      approve ? api.approve(runId, approver, comment.trim()) : api.reject(runId, approver, comment.trim()),
    onSuccess: (run) => {
      onDecided(run);
      void queries.invalidateQueries();
    },
  });

  const run = query.data;
  if (!run?.diagnosis || !run.decision) {
    return (
      <Card>
        <QueryState query={query} />
      </Card>
    );
  }
  const device = fleet.data?.find((item) => item.device.id === run.device_id)?.device;
  const spec = catalog.data?.find((entry) => entry.id === run.diagnosis?.proposed_action);
  return (
    <Card
      title={run.issue.symptom}
      aside={
        <Link to={`/runs/${run.id}`}>
          <Mono>{run.incident_number}</Mono>
        </Link>
      }
    >
      <div className="space-y-4 p-4">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <Mono>{run.device_id}</Mono>
          <span>{run.issue.caller}</span>
          {device && <CriticalityTag level={device.criticality} />}
        </div>
        <div>
          <p>
            Proposed: <Mono>{action(run.diagnosis.proposed_action, run.diagnosis.action_params)}</Mono>{" "}
            <Tag tone="strong">{run.decision.risk} risk</Tag>
          </p>
          <p className="mt-1 text-muted">
            {run.diagnosis.root_cause}. Confidence {percent(run.diagnosis.confidence)}.
            {spec && ` User impact: ${spec.user_impact}.`}
          </p>
        </div>
        <RuleTable decision={run.decision} />
        <EvidenceTable evidence={run.diagnosis.evidence} />
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-64 flex-1">
            <label htmlFor={commentId} className="mb-1 block text-xs text-muted">
              Comment (required to reject)
            </label>
            <input
              id={commentId}
              className="field w-full"
              value={comment}
              maxLength={1000}
              onChange={(e) => setComment(e.target.value)}
            />
          </div>
          <button
            type="button"
            className="btn"
            disabled={decide.isPending || !approver || !comment.trim()}
            onClick={() => decide.mutate(false)}
          >
            Reject
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={decide.isPending || !approver}
            onClick={() => decide.mutate(true)}
          >
            Approve and run
          </button>
        </div>
        {!approver && <p className="text-xs text-muted">Enter your name above to decide.</p>}
        <ErrorNote error={decide.error} />
      </div>
    </Card>
  );
}
