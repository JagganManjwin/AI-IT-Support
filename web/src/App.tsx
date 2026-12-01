import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { useHealth, useMetrics } from "./api/client";
import { Empty, ErrorBoundary, Page, Tag } from "./components/ui";
import { Approvals } from "./pages/Approvals";
import { Audit } from "./pages/Audit";
import { Chat } from "./pages/Chat";
import { Fleet } from "./pages/Fleet";
import { Governance } from "./pages/Governance";
import { Lab } from "./pages/Lab";
import { Overview } from "./pages/Overview";
import { RunDetail } from "./pages/RunDetail";
import { Runs } from "./pages/Runs";

const NAV = [
  ["/", "Overview"],
  ["/chat", "Employee chat"],
  ["/runs", "Runs"],
  ["/approvals", "Approvals"],
  ["/fleet", "Fleet"],
  ["/lab", "Scenario lab"],
  ["/governance", "Governance"],
  ["/audit", "Audit"],
] as const;

export function App() {
  const { pathname } = useLocation();
  return (
    <div className="flex min-h-screen">
      <nav aria-label="Main" className="sticky top-0 h-screen w-52 shrink-0 border-r border-line bg-surface px-3 py-5">
        <p className="px-3 pb-5 text-base font-semibold tracking-tight">AutoResolve</p>
        <ul className="space-y-0.5">
          {NAV.map(([path, label]) => (
            <li key={path}>
              <NavLink
                to={path}
                end={path === "/"}
                className={({ isActive }) =>
                  `block rounded px-3 py-1.5 hover:bg-canvas hover:no-underline ${
                    isActive ? "bg-canvas font-medium text-accent" : "text-ink"
                  }`
                }
              >
                {label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <div className="min-w-0 flex-1">
        <TopBar />
        <main>
          {/* Keyed by path, so moving to another page recovers. */}
          <ErrorBoundary key={pathname}>
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/chat" element={<Chat />} />
            <Route path="/runs" element={<Runs />} />
            <Route path="/runs/:id" element={<RunDetail />} />
            <Route path="/approvals" element={<Approvals />} />
            <Route path="/fleet" element={<Fleet />} />
            <Route path="/lab" element={<Lab />} />
            <Route path="/governance" element={<Governance />} />
            <Route path="/audit" element={<Audit />} />
            <Route
              path="*"
              element={
                <Page title="Not found">
                  <Empty>There is no page at this address.</Empty>
                </Page>
              }
            />
          </Routes>
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}

function TopBar() {
  const health = useHealth();
  const metrics = useMetrics();
  const waiting = metrics.data?.awaiting_approval ?? 0;
  const llm = health.data?.llm_model ? `${health.data.llm_provider} · ${health.data.llm_model}` : "offline";
  const itsm = health.data?.itsm_backend === "servicenow" ? "ServiceNow PDI" : (health.data?.itsm_backend ?? "");
  return (
    <div className="flex items-center justify-end gap-3 border-b border-line bg-surface px-8 py-2.5 text-xs">
      {health.error ? (
        <span role="alert" className="text-accent">
          The API is not reachable
        </span>
      ) : (
        health.data && (
          <>
            <Tag>LLM: {llm}</Tag>
            <Tag>ITSM: {itsm}</Tag>
          </>
        )
      )}
      <NavLink to="/approvals" className={waiting ? "font-medium text-approval" : "text-muted"}>
        {waiting} awaiting approval
      </NavLink>
    </div>
  );
}
