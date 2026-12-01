import type { GovernanceDecision } from "../api/types";
import { Mono } from "./ui";
import { VerdictChip } from "./VerdictChip";

export function RuleTable({ decision }: { decision: GovernanceDecision }) {
  if (decision.rules_fired.length === 0) {
    return <p className="text-muted">All {decision.rules_evaluated} policy checks passed</p>;
  }
  return (
    <div className="overflow-x-auto rounded border border-line">
      <table>
        <thead>
          <tr>
            <th scope="col">Rule</th>
            <th scope="col">Name</th>
            <th scope="col">Effect</th>
            <th scope="col">Reason</th>
          </tr>
        </thead>
        <tbody>
          {decision.rules_fired.map((rule) => (
            <tr key={rule.rule_id}>
              <td>
                <Mono>{rule.rule_id}</Mono>
              </td>
              <td className="whitespace-nowrap">{rule.name}</td>
              <td>
                <VerdictChip verdict={rule.effect} />
              </td>
              <td className="min-w-48">{rule.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
