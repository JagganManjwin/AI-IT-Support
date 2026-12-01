import { useTelemetry } from "../api/client";
import type { FleetItem } from "../api/types";
import { Gauge } from "./Gauge";
import { Sparkline } from "./Sparkline";
import { CriticalityTag, Mono } from "./ui";

export function DeviceCard({ item, history = false }: { item: FleetItem; history?: boolean }) {
  const { device, telemetry, health } = item;
  const stopped = Object.entries(telemetry.services).filter(([, status]) => status === "stopped");
  const network = [
    telemetry.dns_ok ? null : "DNS failing",
    telemetry.vpn_connected ? null : "VPN down",
    telemetry.packet_loss_pct >= 2 ? `${telemetry.packet_loss_pct}% packet loss` : null,
  ].filter(Boolean);

  return (
    <article className="rounded border border-line bg-surface p-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <Mono>{device.id}</Mono>
          <p className="mt-0.5">{device.user}</p>
          <p className="text-xs text-muted">
            {device.department} · {device.model}
          </p>
        </div>
        <CriticalityTag level={device.criticality} />
      </div>
      <div className="mt-4 space-y-2.5">
        <Gauge label="CPU" percent={telemetry.cpu_pct} status={health.cpu} />
        <Gauge label="Memory" percent={telemetry.mem_pct} status="ok" />
        <Gauge label="Disk used" percent={100 - telemetry.disk_free_pct} status={health.disk} />
      </div>
      <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
        <dt className="text-muted">Network</dt>
        <dd className={`text-right ${health.network === "ok" ? "" : "font-medium text-accent"}`}>
          {network.length ? network.join(", ") : "Healthy"}
        </dd>
        <dt className="text-muted">Services</dt>
        <dd className={`text-right ${health.services === "ok" ? "" : "font-medium text-accent"}`}>
          {stopped.length ? `${stopped.map(([name]) => name).join(", ")} stopped` : "All running"}
        </dd>
      </dl>
      {history && <History deviceId={device.id} />}
    </article>
  );
}

function History({ deviceId }: { deviceId: string }) {
  const { data = [] } = useTelemetry(deviceId);
  return (
    <div className="mt-4 grid grid-cols-3 gap-4 border-t border-line pt-3">
      <Sparkline label="CPU" values={data.map((t) => t.cpu_pct)} />
      <Sparkline label="Memory" values={data.map((t) => t.mem_pct)} />
      <Sparkline label="Disk free" values={data.map((t) => t.disk_free_pct)} />
    </div>
  );
}
