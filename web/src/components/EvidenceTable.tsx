import type { Evidence } from "../api/types";
import { value } from "../lib/format";
import { Mono } from "./ui";

export function EvidenceTable({ evidence }: { evidence: Evidence[] }) {
  if (evidence.length === 0) return <p className="text-muted">No telemetry evidence was cited.</p>;
  return (
    <div className="overflow-x-auto rounded border border-line">
      <table>
        <thead>
          <tr>
            <th scope="col">Metric</th>
            <th scope="col">Observed</th>
            <th scope="col">Interpretation</th>
          </tr>
        </thead>
        <tbody>
          {evidence.map((item) => (
            <tr key={item.metric}>
              <td>
                <Mono>{item.metric}</Mono>
              </td>
              <td>
                <Mono>{value(item.observed)}</Mono>
              </td>
              <td>{item.interpretation}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
