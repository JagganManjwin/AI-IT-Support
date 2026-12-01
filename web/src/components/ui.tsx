import { Component, type ReactNode } from "react";
import type { Criticality, RunState } from "../api/types";
import { stateLabel } from "../lib/format";

export function Page({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-7xl space-y-6 px-8 py-7">
      <header>
        <h1>{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-muted">{subtitle}</p>}
      </header>
      {children}
    </div>
  );
}

/** One broken page must not blank the whole console. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <Page title="Something went wrong on this page">
        <p role="alert" className="text-muted">
          {this.state.error.message}
        </p>
        <button type="button" className="btn" onClick={() => window.location.reload()}>
          Reload
        </button>
      </Page>
    );
  }
}

export function Card({ title, aside, children }: { title?: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded border border-line bg-surface">
      {title && (
        <div className="flex items-center justify-between gap-4 border-b border-line px-4 py-3">
          <h2>{title}</h2>
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="px-4 py-8 text-center text-muted">{children}</p>;
}

/** Loading, failure or nothing to show: one of these is always visible instead of a blank panel. */
export function QueryState({ query }: { query: { isPending: boolean; error: Error | null } }) {
  if (query.error) {
    return (
      <p role="alert" className="px-4 py-8 text-center text-accent">
        Could not load this: {query.error.message}
      </p>
    );
  }
  return query.isPending ? <Empty>Loading…</Empty> : null;
}

export function Tag({ children, tone = "plain" }: { children: ReactNode; tone?: "plain" | "strong" | "accent" }) {
  const tones = {
    plain: "border-line text-muted",
    strong: "border-blocked text-ink",
    accent: "border-accent text-accent",
  };
  return (
    <span className={`inline-block whitespace-nowrap rounded border px-1.5 py-0.5 text-xs ${tones[tone]}`}>
      {children}
    </span>
  );
}

export function CriticalityTag({ level }: { level: Criticality }) {
  return <Tag tone={level === "standard" ? "plain" : "strong"}>{level}</Tag>;
}

export function StateTag({ state }: { state: RunState }) {
  const tones: Record<RunState, string> = {
    running: "text-muted",
    awaiting_approval: "text-approval",
    resolved: "text-safe",
    escalated: "text-ink",
  };
  return <span className={`whitespace-nowrap font-medium ${tones[state]}`}>{stateLabel[state]}</span>;
}

export function Mono({ children }: { children: ReactNode }) {
  return <span className="break-words font-mono text-[0.8125rem]">{children}</span>;
}

export function ErrorNote({ error }: { error: Error | null }) {
  return error ? (
    <p role="alert" className="rounded border border-accent px-3 py-2 text-accent">
      {error.message}
    </p>
  ) : null;
}
