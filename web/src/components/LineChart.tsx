import { clock12 } from "../format";
export interface ChartSeries { label: string; values: (number | null)[]; color: string; axis?: "left" | "right" }

const W = 600;
const PAD = { l: 34, r: 34, t: 8, b: 22 };

function niceMax(v: number): number {
  if (!(v > 0)) return 1;
  const step = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * step >= v) return m * step;
  return 10 * step;
}

function hhmm(ts: number): string {
  return clock12(new Date(ts * 1000));
}

/** Dependency-free SVG line chart: 5 gridlines, adaptive time ticks, gaps at nulls, no animation. */
export function LineChart({ series, t, height = 160, leftMax, rightMax, label }: {
  series: ChartSeries[]; t: number[]; height?: number; leftMax?: number; rightMax?: number; label?: string;
}) {
  const t0 = t[0] ?? 0;
  const t1 = t.length > 1 ? t[t.length - 1] : t0 + 1;
  const innerW = W - PAD.l - PAD.r;
  const innerH = height - PAD.t - PAD.b;
  const max = (axis: "left" | "right") => {
    const set = series.filter((s) => (s.axis ?? "left") === axis).flatMap((s) => s.values).filter((v): v is number => v != null);
    return set.length ? Math.max(...set) : 0;
  };
  const lMax = leftMax ?? niceMax(max("left"));
  const rMax = rightMax ?? niceMax(max("right"));
  const hasRight = series.some((s) => s.axis === "right");
  const x = (ts: number) => PAD.l + ((ts - t0) / (t1 - t0)) * innerW;
  const y = (v: number, m: number) => PAD.t + innerH - (Math.max(0, Math.min(v, m)) / m) * innerH;

  const path = (s: ChartSeries) => {
    const m = s.axis === "right" ? rMax : lMax;
    let d = "";
    let pen = false;
    s.values.forEach((v, i) => {
      if (v == null || t[i] == null) { pen = false; return; }
      if (pen && t[i] - t[i - 1] > 120) pen = false; // the printer was not recorded for a while: leave a gap
      d += `${pen ? "L" : "M"}${x(t[i]).toFixed(1)} ${y(v, m).toFixed(1)}`;
      pen = true;
    });
    return d;
  };

  const ticks: number[] = [];
  if (t.length > 1) {
    const d = new Date(t0 * 1000);
    d.setMinutes(0, 0, 0);
    const span = t1 - t0;
    const step = span <= 7200 ? 900 : span <= 8 * 3600 ? 3600 : span <= 14 * 3600 ? 7200 : 14400;
    const hs = step / 3600;
    if (hs >= 1) { if (d.getHours() % hs) d.setHours(d.getHours() + (hs - (d.getHours() % hs))); }
    else d.setMinutes(Math.floor(new Date(t0 * 1000).getMinutes() / 15) * 15 + 15);
    for (let ts = d.getTime() / 1000; ts <= t1; ts += step) if (ts >= t0) ticks.push(ts);
  }

  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${W} ${height}`} className="block w-full">
      {[0, 1, 2, 3, 4].map((i) => {
        const gy = PAD.t + (innerH * i) / 4;
        const frac = 1 - i / 4;
        return (
          <g key={i}>
            <line data-grid x1={PAD.l} x2={W - PAD.r} y1={gy} y2={gy} stroke="var(--color-line)" strokeWidth={1} />
            <text x={PAD.l - 4} y={gy + 3} textAnchor="end" fontSize={10} fill="var(--color-muted)">{Math.round(lMax * frac)}</text>
            {hasRight && <text x={W - PAD.r + 4} y={gy + 3} fontSize={10} fill="var(--color-muted)">{Math.round(rMax * frac)}</text>}
          </g>
        );
      })}
      {ticks.map((ts) => (
        <text key={ts} x={x(ts)} y={height - 6} textAnchor="middle" fontSize={10} fill="var(--color-muted)">{hhmm(ts)}</text>
      ))}
      {series.map((s) => (
        <path key={s.label} data-series={s.label} d={path(s)} fill="none" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
          style={{ stroke: s.color }} vectorEffect="non-scaling-stroke" />
      ))}
    </svg>
  );
}
