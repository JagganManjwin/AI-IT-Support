import type { CheckResult } from "../api/types";
import { value } from "../lib/format";
import { Mono } from "./ui";

export function CheckTable({ checks }: { checks: CheckResult[] }) {
  return (
    <div className="overflow-x-auto rounded border border-line">
      <table>
        <thead>
          <tr>
            <th scope="col">Metric</th>
            <th scope="col">Expected</th>
            <th scope="col">Observed</th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {checks.map((check) => (
            <tr key={check.metric}>
              <td>
                <Mono>{check.metric}</Mono>
              </td>
              <td>
                <Mono>
                  {check.op} {value(check.expected)}
                </Mono>
              </td>
              <td>
                <Mono>{value(check.observed)}</Mono>
              </td>
              <td className={`font-medium ${check.passed ? "text-safe" : "text-accent"}`}>
                {check.passed ? "Pass" : "Fail"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
