import { useCatalog, usePolicy } from "../api/client";
import type { ActionSpec, PolicyResponse } from "../api/types";
import { Card, Mono, Page, QueryState, Tag } from "../components/ui";
import { VerdictChip } from "../components/VerdictChip";
import { percent, value } from "../lib/format";

export function Governance() {
  const policy = usePolicy();
  const catalog = useCatalog();
  return (
    <Page
      title="Governance"
      subtitle="Deterministic rules over a closed catalog. The most restrictive effect wins, and every reason is reported."
    >
      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <Card title="Rules">{policy.data ? <Rules rules={policy.data.rules} /> : <QueryState query={policy} />}</Card>
        <Card title="Thresholds">
          {policy.data ? <Thresholds policy={policy.data.policy} /> : <QueryState query={policy} />}
        </Card>
      </div>
      <Card title="Action catalog">
        {catalog.data ? <Catalog actions={catalog.data} /> : <QueryState query={catalog} />}
      </Card>
    </Page>
  );
}

function Rules({ rules }: { rules: PolicyResponse["rules"] }) {
  return (
    <div className="overflow-x-auto">
      <table>
        <thead>
          <tr>
            <th scope="col">Rule</th>
            <th scope="col">Name</th>
            <th scope="col">Effect</th>
            <th scope="col">Enabled</th>
          </tr>
        </thead>
        <tbody>
          {rules.map((rule) => (
            <tr key={rule.id}>
              <td>
                <Mono>{rule.id}</Mono>
              </td>
              <td>{rule.name}</td>
              <td>
                <VerdictChip verdict={rule.effect} />
              </td>
              <td className={rule.enabled ? "" : "font-medium text-accent"}>
                {rule.can_disable ? (rule.enabled ? "Yes" : "No") : "Always"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Thresholds({ policy }: { policy: PolicyResponse["policy"] }) {
  const rows: [string, string][] = [
    ["Minimum confidence to act at all", policy.min_confidence_any.toFixed(2)],
    ["Minimum confidence without approval", policy.min_confidence_auto.toFixed(2)],
    ["Minimum historical success rate", percent(policy.min_historical_success_rate)],
    ["Minimum historical sample", String(policy.min_historical_sample)],
    ["Automated actions per device in 24 h", String(policy.max_auto_actions_per_device_24h)],
    ["Approval required for", policy.approval_required_for.join(", ") || "none"],
    ["Change freeze", policy.change_freeze_enabled ? policy.change_freeze_reason || "on" : "off"],
  ];
  return (
    <dl className="divide-y divide-line">
      {rows.map(([label, text]) => (
        <div key={label} className="flex justify-between gap-4 px-4 py-2">
          <dt className="text-muted">{label}</dt>
          <dd className="text-right tabular-nums">{text}</dd>
        </div>
      ))}
    </dl>
  );
}

const checks = (list: ActionSpec["preconditions"]) =>
  list.length === 0 ? (
    <span className="text-muted">none</span>
  ) : (
    list.map((check) => (
      <div key={check.metric}>
        <Mono>
          {check.metric} {check.op} {value(check.value)}
        </Mono>
      </div>
    ))
  );

function Catalog({ actions }: { actions: ActionSpec[] }) {
  return (
    <div className="overflow-x-auto">
      <table>
        <thead>
          <tr>
            <th scope="col">Action</th>
            <th scope="col">Risk</th>
            <th scope="col">User impact</th>
            <th scope="col">Must hold before</th>
            <th scope="col">Must hold after</th>
          </tr>
        </thead>
        <tbody>
          {actions.map((spec) => (
            <tr key={spec.id}>
              <td className="min-w-56">
                <Mono>{spec.id}</Mono>
                <p className="text-xs text-muted">{spec.description}</p>
              </td>
              <td>
                <Tag tone={spec.risk === "prohibited" ? "accent" : spec.risk === "low" ? "plain" : "strong"}>
                  {spec.risk}
                </Tag>
              </td>
              <td>{spec.user_impact}</td>
              <td>{checks(spec.preconditions)}</td>
              <td>{checks(spec.success_checks)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
