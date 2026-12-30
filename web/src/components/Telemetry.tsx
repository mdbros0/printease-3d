import { useEffect, useState } from "react";
import { api } from "../api";
import { visibleInterval } from "../visibleInterval";
import { useDesktop } from "../useDesktop";
import { Chip, SectionHeading } from "./ui";
import { LineChart, type ChartSeries } from "./LineChart";

interface Data {
  t: number[]; nozzle: (number | null)[]; nozzle_target: (number | null)[]; bed: (number | null)[];
  bed_target: (number | null)[]; chamber: (number | null)[]; progress: (number | null)[]; layer: (number | null)[];
}

const ACCENT = "var(--color-accent)";
const MUTED = "var(--color-muted)";
const NOZZLE = "#F59E0B", BED = "#EF4444", CHAMBER = "#38BDF8";

const last = (a: (number | null)[]) => (a.length ? a[a.length - 1] : null);
const num = (v: number | null, unit = "") => (v == null ? "–" : `${Math.round(v)}${unit}`);

function Stat({ label, value, color }: { label: string; value: string; color: string }) {
  return (
    <div className="min-w-0">
      <p className="flex items-center gap-1.5 text-xs text-muted"><span className="h-2 w-2 rounded-full" style={{ background: color }} />{label}</p>
      <p className="num text-lg font-semibold">{value}</p>
    </div>
  );
}

function Card({ title, stats, children }: { title: string; stats: React.ReactNode; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="min-w-0 rounded-[20px] bg-card p-4">
      <SectionHeading className="mb-2">{title}</SectionHeading>
      <div className="mb-2 flex gap-5">{stats}</div>
      {children}
    </section>
  );
}

export function Telemetry() {
  const [data, setData] = useState<Data | null>(null);
  const [hours, setHours] = useState(1);
  const desktop = useDesktop();

  useEffect(() => {
    let live = true;
    const load = () => api<Data>(`/api/telemetry?hours=${hours}`).then((d) => { if (live && Array.isArray(d?.t)) setData(d); }, () => {});
    load();
    const stop = visibleInterval(load, 10_000);
    return () => { live = false; stop(); };
  }, [hours]);

  if (!data) return null;
  const ranges = (
    <div className="mb-3 flex gap-2" role="group" aria-label="Chart range">
      {[1, 6, 12, 24].map((h) => (
        <Chip key={h} on={hours === h} onClick={() => setHours(h)}>{`${h}h`}</Chip>
      ))}
    </div>
  );
  if (!data.t.length)
    return <div>{ranges}<p className="rounded-[20px] bg-card p-4 text-sm text-muted">No data in this range yet: charts fill in as PrintEase 3D records the printer (every 10 s while printing).</p></div>;

  const progress: ChartSeries[] = [
    { label: "Progress", values: data.progress, color: ACCENT },
    { label: "Layer", values: data.layer, color: MUTED, axis: "right" },
  ];
  const temps: ChartSeries[] = [
    { label: "Nozzle", values: data.nozzle, color: NOZZLE },
    { label: "Bed", values: data.bed, color: BED },
    { label: "Chamber", values: data.chamber, color: CHAMBER },
  ];
  return (
    <div>
    {ranges}
    <div className={desktop ? "grid grid-cols-2 gap-3" : "space-y-3"}>
      <Card title="Progress & layers" stats={<>
        <Stat label="Progress" value={num(last(data.progress), "%")} color={ACCENT} />
        <Stat label="Layer" value={num(last(data.layer))} color={MUTED} />
      </>}>
        <LineChart series={progress} t={data.t} leftMax={100} label="Progress & layers chart" />
      </Card>
      <Card title="Temperatures" stats={<>
        <Stat label="Nozzle" value={num(last(data.nozzle), " °C")} color={NOZZLE} />
        <Stat label="Bed" value={num(last(data.bed), " °C")} color={BED} />
        <Stat label="Chamber" value={num(last(data.chamber), " °C")} color={CHAMBER} />
      </>}>
        <LineChart series={temps} t={data.t} label="Temperatures chart" />
      </Card>
    </div>
    </div>
  );
}
