import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { api, useFleet } from "../api/client";
import type { InjectResponse, Run } from "../api/types";
import { Card, Empty, ErrorNote, Mono, Page, QueryState, StateTag } from "../components/ui";
import { VerdictChip } from "../components/VerdictChip";

interface Turn {
  role: "employee" | "agent";
  text: string;
}

export function Chat() {
  const fleet = useFleet();
  const queries = useQueryClient();
  // The scenario lab passes what the employee would type, so a demo needs no copying.
  const [script, setScript] = useState(useLocation().state as InjectResponse | null);
  const [deviceId, setDeviceId] = useState(script?.device_id ?? "LT-0142");
  const [draft, setDraft] = useState(script?.complaint ?? "");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Braces matter: scrollIntoView may return a promise, and React would call that as a cleanup.
    void end.current?.scrollIntoView({ block: "nearest" });
  }, [turns, busy, run]);

  const reset = () => {
    setScript(null);
    setDraft("");
    setTurns([]);
    setSessionId(null);
    setRun(null);
    setError(null);
  };

  const send = async (event: FormEvent) => {
    event.preventDefault();
    const message = draft.trim();
    if (!message || busy) return;
    setBusy(true);
    setError(null);
    setDraft("");
    setTurns((all) => [...all, { role: "employee", text: message }]);
    try {
      const response = sessionId
        ? await api.sendMessage(sessionId, message)
        : await api.startSession(deviceId, message, script?.scenario_id);
      setSessionId(response.session.id);
      setTurns((all) => [...all, { role: "agent", text: response.reply.reply }]);
      if (response.reply.ready) {
        setRun(await api.submit(response.session.id));
        await queries.invalidateQueries();
      } else if (!sessionId && script) {
        setDraft(script.clarification_answer);
      }
    } catch (failure) {
      setError(failure as Error);
      setDraft(message);
      setTurns((all) => (all[all.length - 1]?.role === "employee" ? all.slice(0, -1) : all));
    } finally {
      setBusy(false);
    }
  };

  if (!fleet.data) {
    return (
      <Page title="Employee chat">
        <QueryState query={fleet} />
      </Page>
    );
  }
  const device = fleet.data.find((item) => item.device.id === deviceId)?.device;
  return (
    <Page title="Employee chat" subtitle="What an employee sees. The agent asks at most two questions, then checks the device.">
      <div className="max-w-3xl space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="flex items-center gap-2 text-muted">
            Signed in as
            <select
              className="field"
              value={deviceId}
              disabled={turns.length > 0}
              onChange={(e) => setDeviceId(e.target.value)}
            >
              {fleet.data.map(({ device: d }) => (
                <option key={d.id} value={d.id}>
                  {d.user} · {d.id}
                </option>
              ))}
            </select>
          </label>
          {turns.length > 0 && (
            <button type="button" className="btn" onClick={reset} disabled={busy}>
              New conversation
            </button>
          )}
        </div>
        <Card>
          <div role="log" aria-live="polite" aria-label="Conversation" className="min-h-72 space-y-3 p-4">
            {turns.length === 0 && <Empty>Describe the problem in your own words, {device?.user.split(" ")[0]}.</Empty>}
            {turns.map((turn, index) => (
              <div key={index} className={turn.role === "employee" ? "flex justify-end" : "flex"}>
                <p
                  className={`max-w-[80%] rounded px-3 py-2 ${
                    turn.role === "employee" ? "bg-ink text-white" : "border border-line bg-canvas"
                  }`}
                >
                  <span className="sr-only">{turn.role === "employee" ? "You: " : "Agent: "}</span>
                  {turn.text}
                </p>
              </div>
            ))}
            {busy && <p className="text-muted">The agent is working…</p>}
            {run && <RunCard run={run} />}
            <div ref={end} />
          </div>
          <form onSubmit={send} className="flex gap-2 border-t border-line p-3">
            <input
              aria-label="Message"
              className="field min-w-0 flex-1"
              value={draft}
              maxLength={2000}
              disabled={busy || run !== null}
              placeholder={run ? "This conversation is closed" : "Type a message"}
              onChange={(e) => setDraft(e.target.value)}
            />
            <button type="submit" className="btn btn-primary" disabled={busy || run !== null || !draft.trim()}>
              Send
            </button>
          </form>
        </Card>
        <ErrorNote error={error} />
      </div>
    </Page>
  );
}

const CLOSING: Record<Run["state"], string> = {
  resolved: "This has been fixed and checked on your device.",
  awaiting_approval: "A fix is ready and needs approval from the service desk first.",
  escalated: "A person from the service desk is taking over.",
  running: "Still working on it.",
};

function RunCard({ run }: { run: Run }) {
  return (
    <div className="rounded border border-line p-3">
      <p>{CLOSING[run.state]}</p>
      <p className="mt-2 flex flex-wrap items-center gap-3">
        <VerdictChip verdict={run.decision?.verdict ?? null} />
        <StateTag state={run.state} />
        <Mono>{run.incident_number}</Mono>
        <Link to={`/runs/${run.id}`}>Open run</Link>
      </p>
    </div>
  );
}
