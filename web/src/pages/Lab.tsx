import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, useFleet, useScenarios } from "../api/client";
import type { FleetItem, InjectResponse, Scenario } from "../api/types";
import { Card, ErrorNote, Mono, Page, QueryState, StateTag, Tag } from "../components/ui";
import { VerdictChip } from "../components/VerdictChip";
import { action } from "../lib/format";

export function Lab() {
  const scenarios = useScenarios();
  const fleet = useFleet();
  return (
    <Page
      title="Scenario lab"
      subtitle="Inject a fault, then report it as the employee would. Injecting resets the device first, so faults never stack."
    >
      {fleet.data && <Devices fleet={fleet.data} />}
      {scenarios.data && fleet.data ? (
        <div className="grid items-start gap-4 lg:grid-cols-2 xl:grid-cols-3">
          {scenarios.data.map((scenario) => (
            <ScenarioCard key={scenario.id} scenario={scenario} fleet={fleet.data} />
          ))}
        </div>
      ) : (
        <QueryState query={scenarios.data ? fleet : scenarios} />
      )}
    </Page>
  );
}

function Devices({ fleet }: { fleet: FleetItem[] }) {
  const queries = useQueryClient();
  const reset = useMutation({ mutationFn: api.reset, onSuccess: () => queries.invalidateQueries() });
  return (
    <Card title="Devices">
      <ul className="grid gap-x-6 px-4 py-2 md:grid-cols-2 xl:grid-cols-3">
        {fleet.map(({ device, active_scenario }) => (
          <li key={device.id} className="flex items-center justify-between gap-3 py-1.5">
            <span className="min-w-0 truncate">
              <Mono>{device.id}</Mono> <span className="text-muted">{active_scenario ?? "healthy"}</span>
            </span>
            <button
              type="button"
              className="btn px-2 py-0.5 text-xs"
              disabled={reset.isPending || !active_scenario}
              aria-label={`Reset ${device.id}`}
              onClick={() => reset.mutate(device.id)}
            >
              Reset
            </button>
          </li>
        ))}
      </ul>
      {reset.error && <ErrorNote error={reset.error} />}
    </Card>
  );
}

function ScenarioCard({ scenario, fleet }: { scenario: Scenario; fleet: FleetItem[] }) {
  const navigate = useNavigate();
  const queries = useQueryClient();
  const [deviceId, setDeviceId] = useState(scenario.default_device);
  const [injected, setInjected] = useState<InjectResponse | null>(null);
  const refresh = () => queries.invalidateQueries();
  const inject = useMutation({
    mutationFn: () => api.inject(scenario.id, deviceId),
    onSuccess: (response) => {
      setInjected(response);
      run.reset();
      void refresh();
    },
  });
  const run = useMutation({ mutationFn: api.startRun, onSuccess: refresh });
  const { expected } = scenario;
  return (
    <article className="flex flex-col rounded border border-line bg-surface p-4">
      <h2>{scenario.title}</h2>
      <p className="mt-1 text-muted">{scenario.description}</p>
      <p className="mt-3 border-l-2 border-line pl-3">“{scenario.complaint}”</p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <VerdictChip verdict={expected.verdict} />
        {expected.rules.map((rule) => (
          <Tag key={rule}>{rule}</Tag>
        ))}
      </div>
      <p className="mt-2 text-xs text-muted">
        Expected on its own device: <Mono>{action(expected.action)}</Mono>, then {expected.outcome}
        {expected.needs_approval && " once approved"}
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <select
          aria-label={`Device for ${scenario.title}`}
          className="field"
          value={deviceId}
          onChange={(e) => {
            setDeviceId(e.target.value);
            setInjected(null);
          }}
        >
          {fleet.map(({ device }) => (
            <option key={device.id} value={device.id}>
              {device.id} ({device.criticality})
            </option>
          ))}
        </select>
        <button type="button" className="btn btn-primary" disabled={inject.isPending} onClick={() => inject.mutate()}>
          Inject
        </button>
      </div>
      {injected && (
        <div className="mt-3 space-y-2 border-t border-line pt-3">
          <p>
            Injected on <Mono>{injected.device_id}</Mono>.
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn" onClick={() => navigate("/chat", { state: injected })}>
              Open employee chat
            </button>
            <button type="button" className="btn" disabled={run.isPending} onClick={() => run.mutate(injected)}>
              {run.isPending ? "Running…" : "Run headless"}
            </button>
          </div>
          {run.data && (
            <p className="flex flex-wrap items-center gap-2" role="status">
              <VerdictChip verdict={run.data.decision?.verdict ?? null} />
              <StateTag state={run.data.state} />
              <Link to={`/runs/${run.data.id}`}>Open run</Link>
            </p>
          )}
        </div>
      )}
      <ErrorNote error={inject.error ?? run.error} />
    </article>
  );
}
