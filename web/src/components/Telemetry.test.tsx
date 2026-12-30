import { act, render, screen } from "@testing-library/react";
import { Telemetry } from "./Telemetry";
import { mockApi, setDesktop } from "../testing";

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

const NOW = 1_800_000_000;
const data = {
  t: [NOW - 7200, NOW - 3600, NOW],
  nozzle: [25, 200, 215.4], nozzle_target: [0, 220, 220],
  bed: [24, 60, 61.2], bed_target: [0, 60, 60],
  chamber: [23, null, 31.6],
  progress: [0, 40, 42], layer: [0, 70, 77],
};

describe("Telemetry", () => {
  it("renders both charts with the header values from the last sample", async () => {
    setDesktop(true);
    mockApi({ "GET /api/telemetry?hours=1": { body: data } });
    render(<Telemetry />);
    expect(await screen.findByText("Progress & layers")).toBeInTheDocument();
    expect(screen.getByText("Temperatures")).toBeInTheDocument();
    expect(screen.getByText("42%")).toBeInTheDocument();
    expect(screen.getByText("77")).toBeInTheDocument();
    expect(screen.getByText("215 °C")).toBeInTheDocument();
    expect(screen.getByText("61 °C")).toBeInTheDocument();
    expect(screen.getByText("32 °C")).toBeInTheDocument();
  });

  it("draws one path per series and breaks the line at nulls", async () => {
    setDesktop(true);
    mockApi({ "GET /api/telemetry?hours=1": { body: data } });
    render(<Telemetry />);
    const progress = await screen.findByRole("img", { name: "Progress & layers chart" });
    const temps = screen.getByRole("img", { name: "Temperatures chart" });
    expect(progress.querySelectorAll("path[data-series]")).toHaveLength(2);
    expect(temps.querySelectorAll("path[data-series]")).toHaveLength(3);
    const chamber = temps.querySelector('path[data-series="Chamber"]')!;
    expect((chamber.getAttribute("d")!.match(/M/g) ?? []).length).toBe(2);
    expect(temps.querySelectorAll("line[data-grid]")).toHaveLength(5);
  });

  it("shows the empty state", async () => {
    setDesktop(true);
    mockApi({ "GET /api/telemetry?hours=1": { body: { t: [], nozzle: [], nozzle_target: [], bed: [], bed_target: [], chamber: [], progress: [], layer: [] } } });
    render(<Telemetry />);
    expect(await screen.findByText("No data in this range yet: charts fill in as PrintEase 3D records the printer (every 10 s while printing).")).toBeInTheDocument();
  });

  it("refetches every 10 seconds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const calls = mockApi({ "GET /api/telemetry?hours=1": { body: data } });
    render(<Telemetry />);
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    expect(calls.filter((c) => c.url.startsWith("/api/telemetry"))).toHaveLength(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(calls.filter((c) => c.url.startsWith("/api/telemetry"))).toHaveLength(2);
  });
});
