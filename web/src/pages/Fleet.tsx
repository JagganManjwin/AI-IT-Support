import { useFleet } from "../api/client";
import { DeviceCard } from "../components/DeviceCard";
import { Page, QueryState } from "../components/ui";

export function Fleet() {
  const fleet = useFleet();
  return (
    <Page title="Fleet" subtitle="Simulated devices. Telemetry is sampled every few seconds while this page is open.">
      {fleet.data ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {fleet.data.map((item) => (
            <DeviceCard key={item.device.id} item={item} history />
          ))}
        </div>
      ) : (
        <QueryState query={fleet} />
      )}
    </Page>
  );
}
