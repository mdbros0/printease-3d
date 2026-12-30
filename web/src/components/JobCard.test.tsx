import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { JobCard } from "./JobCard";
import { IDLE, PRINTING } from "../fixtures";
import { ToolpathHttpError, type Toolpath } from "../preview/toolpath";
import { mockApi } from "../testing";

const tpMock = vi.hoisted(() => ({ urls: [] as string[], result: null as unknown }));
vi.mock("../preview/toolpath", async (orig) => ({
  ...(await orig<typeof import("../preview/toolpath")>()),
  loadToolpath: vi.fn(async (url: string) => { tpMock.urls.push(url); if (tpMock.result instanceof Error) throw tpMock.result; return tpMock.result; }),
}));
vi.mock("../preview/scene", () => {
  const noop = () => {};
  class ToolpathScene {
    setMode = noop; setHidden = noop; setTravel = noop; setOneLayer = noop; setLayer = noop; setPath = noop; setLive = noop; setLiveParts = noop; resize = noop; dispose = noop;
  }
  return { ToolpathScene };
});
function tenLayers(): Toolpath {
  const n = 10;
  return {
    types: ["Outer wall"],
    layers: Array.from({ length: n }, (_, i) => ({ z: 0.2 * (i + 1), height: 0.2, firstSeg: i, firstTravel: 0 })),
    segStart: new Float32Array(n * 3), segEnd: new Float32Array(n * 3), travStart: new Float32Array(0), travEnd: new Float32Array(0),
    type: new Uint8Array(n), tool: new Uint8Array(n), speed: new Uint16Array(n), width: new Uint8Array(n),
  };
}

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("JobCard filament used", () => {
  it("shows the live grams and polls every 10 s while printing", async () => {
    vi.useFakeTimers();
    let g = 12.4;
    const calls = mockApi({ "GET /api/history/current": () => ({ body: { id: 1, filename: "x", used_g: g } }) });
    render(<JobCard status={PRINTING} onOpenFiles={() => {}} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByTitle("Filament used")).toHaveTextContent("≈ 12 g");
    g = 20;
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(screen.getByTitle("Filament used")).toHaveTextContent("≈ 20 g");
    expect(calls.filter((c) => c.url === "/api/history/current").length).toBe(2);
  });

  it("keeps showing the grams while paused", async () => {
    vi.useFakeTimers();
    mockApi({ "GET /api/history/current": { body: { id: 1, filename: "x", used_g: 12.4 } } });
    render(<JobCard status={{ ...PRINTING, state: "paused" }} onOpenFiles={() => {}} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByTitle("Filament used")).toHaveTextContent("≈ 12 g");
  });

  it("hides at 0 or when nothing is open", async () => {
    mockApi({ "GET /api/history/current": { body: { id: 1, filename: "x", used_g: 0 } } });
    const { rerender } = render(<JobCard status={PRINTING} onOpenFiles={() => {}} />);
    await act(async () => {});
    expect(screen.queryByTitle("Filament used")).toBeNull();
    mockApi({ "GET /api/history/current": { body: null } });
    rerender(<JobCard status={{ ...PRINTING, progress: 43 }} onOpenFiles={() => {}} />);
    expect(screen.queryByTitle("Filament used")).toBeNull();
  });

  it("does not poll when idle", () => {
    const calls = mockApi();
    render(<JobCard status={{ ...PRINTING, state: "idle" }} onOpenFiles={() => {}} />);
    expect(calls.some((c) => c.url === "/api/history/current")).toBe(false);
  });
});

describe("JobCard object map", () => {
  it("opens the map of the printing file on demand", async () => {
    const calls = mockApi({
      "GET /api/history/current": { body: null },
      [`GET /api/files/${encodeURIComponent(PRINTING.filename!)}/objects`]: { body: { labelled: true, bed: [256, 256], total_layers: 5, layer: 2, printing: [1],
        objects: [{ id: 1, name: "a", center: [10, 10], polygon: [[5, 5], [15, 5], [15, 15]], layers: [[1, 5]] }] } },
    });
    render(<JobCard status={PRINTING} onOpenFiles={() => {}} />);
    expect(calls.some((c) => c.url.endsWith("/objects"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Object map" }));
    expect(await screen.findByTestId("obj-1")).toHaveAttribute("data-state", "printing");
  });
});

describe("JobCard live layers", () => {
  const CHOTA = { ...PRINTING, filename: "chota_1_body_red_slot3.gcode", layer: 12, total_layers: 80 };
  beforeEach(() => {
    tpMock.urls = []; tpMock.result = tenLayers();
    mockApi({
      "GET /api/history/current": { body: null },
      "GET /api/files/chota_1_body_red_slot3.gcode/objects": { body: { labelled: true, bed: [256, 256], total_layers: 5, layer: 2, printing: [1],
        objects: [{ id: 1, name: "a", center: [10, 10], polygon: [[5, 5], [15, 5], [15, 15]], layers: [[1, 5]] }] } },
    });
  });

  it("shows Layers while printing and paused", () => {
    const { rerender } = render(<JobCard status={PRINTING} onOpenFiles={() => {}} />);
    expect(screen.getByRole("button", { name: "Layers" })).toBeInTheDocument();
    rerender(<JobCard status={{ ...PRINTING, state: "paused" }} onOpenFiles={() => {}} />);
    expect(screen.getByRole("button", { name: "Layers" })).toBeInTheDocument();
  });

  it("hides Layers when idle", () => {
    render(<JobCard status={IDLE} onOpenFiles={() => {}} />);
    expect(screen.queryByRole("button", { name: "Layers" })).toBeNull();
  });

  it("opens the live preview with the file url and follows the printer's layer", async () => {
    render(<JobCard status={CHOTA} onOpenFiles={() => {}} />);
    expect(tpMock.urls).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Layers" }));
    // the card's own "Layer" stat says 12 / 80; the preview maps it: 12 of 80 -> 1.5 of 10 -> 2
    await waitFor(() => expect(screen.getAllByTitle("Layer").some((e) => e.textContent?.endsWith(" 2 / 10"))).toBe(true));
    expect(tpMock.urls).toEqual(["/api/files/chota_1_body_red_slot3.gcode/toolpath"]);
    expect(screen.getByRole("button", { name: "Type" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Close layers" }));
    expect(screen.queryByLabelText("3D toolpath preview")).toBeNull();
  });

  it("Layers and Object map are exclusive", async () => {
    render(<JobCard status={CHOTA} onOpenFiles={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Layers" }));
    expect(await screen.findByLabelText("3D toolpath preview")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Object map" }));
    expect(screen.queryByLabelText("3D toolpath preview")).toBeNull();
    expect(screen.queryByRole("button", { name: "Object map" })).toBeNull();
  });

  it("busy 409 shows the server message", async () => {
    tpMock.result = new ToolpathHttpError(409, "The layer view needs the file; it can be read when the printer isn't printing");
    render(<JobCard status={CHOTA} onOpenFiles={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Layers" }));
    expect(await screen.findByText("The layer view needs the file; it can be read when the printer isn't printing")).toBeInTheDocument();
  });
});

