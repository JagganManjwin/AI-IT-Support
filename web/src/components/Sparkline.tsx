import { useState } from "react";

const WIDTH = 120;
const HEIGHT = 28;

/** A fixed 0–100 scale, so that noise on a healthy device does not look like a trend. */
export function Sparkline({ label, values }: { label: string; values: number[] }) {
  const [hovered, setHovered] = useState<number | null>(null);
  const x = (i: number) => (values.length > 1 ? (i / (values.length - 1)) * (WIDTH - 4) + 2 : WIDTH / 2);
  const y = (v: number) => HEIGHT - 2 - (Math.max(0, Math.min(100, v)) / 100) * (HEIGHT - 4);
  const shown = hovered ?? values.length - 1;
  const current = values[shown];
  if (current === undefined) return <p className="text-xs text-muted">{label}: no samples yet</p>;

  const onMove = (event: React.MouseEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const ratio = (event.clientX - box.left) / box.width;
    setHovered(Math.max(0, Math.min(values.length - 1, Math.round(ratio * (values.length - 1)))));
  };

  return (
    <div>
      <p className="flex justify-between gap-1 whitespace-nowrap text-xs text-muted">
        <span>{label}</span>
        <span className="tabular-nums">
          {hovered !== null && `${values.length - 1 - shown} ago `}
          {current.toFixed(1)}
        </span>
      </p>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="mt-1 h-7 w-full"
        role="img"
        aria-label={`${label}, last ${values.length} samples, now ${values[values.length - 1]?.toFixed(1)}`}
        preserveAspectRatio="none"
        onMouseMove={onMove}
        onMouseLeave={() => setHovered(null)}
      >
        <line x1={0} x2={WIDTH} y1={HEIGHT - 1} y2={HEIGHT - 1} stroke="#E6E2DE" vectorEffect="non-scaling-stroke" />
        <polyline
          points={values.map((v, i) => `${x(i)},${y(v)}`).join(" ")}
          fill="none"
          stroke="#5E5854"
          strokeWidth={1.5}
          strokeLinejoin="round"
          vectorEffect="non-scaling-stroke"
        />
        {hovered !== null && (
          <line x1={x(shown)} x2={x(shown)} y1={0} y2={HEIGHT} stroke="#9E1B1E" vectorEffect="non-scaling-stroke" />
        )}
      </svg>
    </div>
  );
}
