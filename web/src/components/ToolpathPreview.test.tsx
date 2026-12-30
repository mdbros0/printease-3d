import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ToolpathPreview } from "./ToolpathPreview";
import { ToolpathHttpError, type Toolpath } from "../preview/toolpath";

const h = vi.hoisted(() => ({ calls: [] as [string, ...unknown[]][], tp: null as unknown, instances: 0, canvases: [] as unknown[] }));

vi.mock("../preview/toolpath", async (orig) => ({
  ...(await orig<typeof import("../preview/toolpath")>()),
  loadToolpath: vi.fn(async () => { if (h.tp instanceof Error) throw h.tp; return h.tp; }),
}));
vi.mock("../preview/scene", () => {
  const rec = (name: string) => (...a: unknown[]) => { h.calls.push([name, ...a]); };
  class ToolpathScene {
    constructor(c: unknown) { h.instances++; h.canvases.push(c); }
    setMode = rec("setMode"); setHidden = rec("setHidden"); setTravel = rec("setTravel"); setOneLayer = rec("setOneLayer");
    setLayer = rec("setLayer"); setPath = rec("setPath"); setLive = rec("setLive"); setLiveParts = rec("setLiveParts"); resize = rec("resize"); dispose = rec("dispose");
  }
  return { ToolpathScene };
});

function makeTp(): Toolpath {
  return {
    types: ["Outer wall", "Sparse infill", "Support"],
    layers: [0, 1, 2].map((i) => ({ z: 0.2 * (i + 1), height: 0.2, firstSeg: i, firstTravel: 0 })),
    segStart: new Float32Array(9), segEnd: new Float32Array(9), travStart: new Float32Array(0), travEnd: new Float32Array(0),
    type: Uint8Array.from([0, 1, 2]), tool: Uint8Array.from([0, 1, 1]), speed: Uint16Array.from([20, 100, 200]), width: new Uint8Array(3),
  };
}
const last = (name: string) => [...h.calls].reverse().find((c) => c[0] === name);
const stats = { estimated_time: "6h 4m 19s", filament_g: "83.5", length_m: 27.8 };

beforeEach(() => { h.calls = []; h.tp = makeTp(); h.instances = 0; h.canvases = []; });

const open = async () => {
  render(<ToolpathPreview url="/api/slices/s1/toolpath" colours={["#ff0000", "#00ff00"]} stats={stats} />);
  await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("3 / 3"));
};

describe("ToolpathPreview", () => {
  it("shows stats, the layer label and starts in filament mode with a chip per tool plus Supports", async () => {
    await open();
    expect(await screen.findByText("83.5 g")).toBeInTheDocument();
    expect(screen.getByText("27.8 m")).toBeInTheDocument();
    expect(screen.getByText("6h 4m 19s")).toBeInTheDocument();
    expect(screen.getByTitle("Layer")).toHaveTextContent("3 / 3");
    expect(screen.getByTitle("Height")).toHaveTextContent("0.60 mm");
    expect(screen.getByRole("button", { name: "Tool 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Tool 2" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Supports" })).toBeInTheDocument();
    expect(last("setMode")).toEqual(["setMode", "filament", ["#ff0000", "#00ff00"]]);
  });

  it("type mode shows a chip per type present and tapping hides it", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Type" }));
    expect(last("setMode")![1]).toBe("type");
    expect(screen.getByRole("button", { name: "Outer wall" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sparse infill" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Bridge" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Sparse infill" }));
    expect(last("setHidden")![1]).toEqual(new Set([1]));
  });

  it("speed mode shows the legend", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Speed" }));
    expect(last("setMode")![1]).toBe("speed");
    expect(screen.getByText("20 mm/s")).toBeInTheDocument();
    expect(screen.getByText("200 mm/s")).toBeInTheDocument();
  });

  it("minus and plus change the layer", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Previous layer" }));
    expect(screen.getByTitle("Layer")).toHaveTextContent("2 / 3");
    expect(last("setLayer")![1]).toBe(2);
    fireEvent.click(screen.getByRole("button", { name: "Next layer" }));
    expect(screen.getByTitle("Layer")).toHaveTextContent("3 / 3");
    expect(screen.getByRole("button", { name: "Next layer" })).toBeDisabled();
  });

  it("Travel and 1 layer toggle the scene", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Travel" }));
    expect(last("setTravel")).toEqual(["setTravel", true]);
    fireEvent.click(screen.getByRole("button", { name: "1 layer" }));
    expect(last("setOneLayer")).toEqual(["setOneLayer", true]);
  });

  it("Path reveals the play slider and drives setPath", async () => {
    await open();
    expect(screen.queryByRole("slider", { name: "Path" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Path" }));
    const s = screen.getByRole("slider", { name: "Path" });
    expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument();
    fireEvent.change(s, { target: { value: "40" } });
    expect(last("setPath")![1]).toBeCloseTo(0.4);
    expect(screen.getByText("40%")).toBeInTheDocument();
  });

  it("layer slider sets the layer", async () => {
    await open();
    fireEvent.change(screen.getByRole("slider", { name: "Layer" }), { target: { value: "1" } });
    expect(screen.getByTitle("Layer")).toHaveTextContent("1 / 3");
    expect(screen.getByTitle("Height")).toHaveTextContent("0.20 mm");
  });

  it("shows a message when the toolpath fails to load and disposes the scene on unmount", async () => {
    const { loadToolpath } = await import("../preview/toolpath");
    vi.mocked(loadToolpath).mockRejectedValueOnce(new Error("nope"));
    const bad = render(<ToolpathPreview url="/x" colours={[]} stats={null} />);
    expect(await screen.findByText("Preview unavailable")).toBeInTheDocument();
    bad.unmount();
    h.calls = [];
    const ok = render(<ToolpathPreview url="/y" colours={["#fff"]} stats={null} />);
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("3 / 3"));
    ok.unmount();
    await waitFor(() => expect(last("dispose")).toBeTruthy());
  });

  it("builds a new scene on a fresh canvas when the url changes", async () => {
    const view = render(<ToolpathPreview url="/a" colours={["#fff"]} />);
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("3 / 3"));
    view.rerender(<ToolpathPreview url="/b" colours={["#fff"]} />);
    await waitFor(() => expect(h.instances).toBe(2));
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("3 / 3"));
    expect(h.calls.some((c) => c[0] === "dispose")).toBe(true);
    expect(h.canvases[0]).not.toBe(h.canvases[1]);
    expect((h.canvases[1] as HTMLCanvasElement).isConnected).toBe(true);
  });

  it("play advances through the layer and stops at the last layer", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Previous layer" }));
    fireEvent.click(screen.getByRole("button", { name: "Previous layer" })); // layer 1
    fireEvent.click(screen.getByRole("button", { name: "Path" }));
    fireEvent.change(screen.getByRole("slider", { name: "Path" }), { target: { value: "0" } });
    vi.useFakeTimers({ toFake: ["requestAnimationFrame", "cancelAnimationFrame", "performance"] });
    try {
      fireEvent.click(screen.getByRole("button", { name: "Play" }));
      await act(async () => { vi.advanceTimersByTime(1000); });
      expect(screen.getByTitle("Layer")).toHaveTextContent("1 / 3");
      const mid = (last("setPath")![1] as number);
      expect(mid).toBeGreaterThan(0.2);
      expect(mid).toBeLessThan(1);
      await act(async () => { vi.advanceTimersByTime(8000); });
      expect(screen.getByTitle("Layer")).toHaveTextContent("3 / 3");
      expect(screen.getByRole("button", { name: "Play" })).toBeInTheDocument(); // stopped
      expect(last("setPath")![1]).toBe(1);
    } finally { vi.useRealTimers(); }
  });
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

describe("ToolpathPreview live mode", () => {
  const URL = "/api/files/a.gcode/toolpath";
  const view = (layer: number | null, total: number | null = 10) =>
    <ToolpathPreview url={URL} colours={[]} hideStats live={{ layer, total }} />;
  beforeEach(() => { h.tp = tenLayers(); });

  it("follows the printer layer", async () => {
    const r = render(view(3));
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("3 / 10"));
    expect(last("setLive")).toEqual(["setLive", true]);
    r.rerender(view(4));
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("4 / 10"));
    expect(screen.queryByRole("button", { name: "Follow live" })).toBeNull();
  });

  it("stops following after a manual change", async () => {
    const r = render(view(5));
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("5 / 10"));
    fireEvent.click(screen.getByRole("button", { name: "Previous layer" }));
    expect(screen.getByTitle("Layer")).toHaveTextContent("4 / 10");
    r.rerender(view(6));
    expect(screen.getByTitle("Layer")).toHaveTextContent("4 / 10");
    expect(screen.getByRole("button", { name: "Follow live" })).toBeInTheDocument();
  });

  it("Follow live snaps back", async () => {
    const r = render(view(5));
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("5 / 10"));
    fireEvent.change(screen.getByRole("slider", { name: "Layer" }), { target: { value: "2" } });
    r.rerender(view(7));
    expect(screen.getByTitle("Layer")).toHaveTextContent("2 / 10");
    fireEvent.click(screen.getByRole("button", { name: "Follow live" }));
    expect(screen.getByTitle("Layer")).toHaveTextContent("7 / 10");
    expect(screen.queryByRole("button", { name: "Follow live" })).toBeNull();
  });

  it("null layer shows the last layer", async () => {
    render(view(null, null));
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("10 / 10"));
    expect(screen.queryByRole("button", { name: "Follow live" })).toBeNull();
  });

  it("live mode explains the bright and faint layers", async () => {
    render(view(5));
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("5 / 10"));
    expect(screen.getByText("Printing now")).toBeInTheDocument();
    expect(screen.getByText("Still to print")).toBeInTheDocument();
  });

  it("the legend toggles printed and still-to-print layers", async () => {
    render(view(5));
    await waitFor(() => expect(last("setLiveParts")).toEqual(["setLiveParts", true, true]));
    const ghosts = screen.getByRole("button", { name: "Still to print" });
    const printed = screen.getByRole("button", { name: "Printed" });
    expect(ghosts).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(ghosts);
    expect(ghosts).toHaveAttribute("aria-pressed", "false");
    expect(last("setLiveParts")).toEqual(["setLiveParts", true, false]);
    fireEvent.click(printed);
    expect(last("setLiveParts")).toEqual(["setLiveParts", false, false]);
    expect(screen.queryByRole("button", { name: "Printing now" })).toBeNull();
  });

  it("without colours from the page, the file's own filament colours are used", async () => {
    h.tp = Object.assign(tenLayers(), { fileColours: ["#000000"] });
    render(view(5));
    await waitFor(() => expect(last("setMode")).toEqual(["setMode", "filament", ["#000000"]]));
  });

  it("no live legend outside live mode", async () => {
    render(<ToolpathPreview url={URL} colours={[]} />);
    await waitFor(() => expect(screen.getByTitle("Layer")).toHaveTextContent("10 / 10"));
    expect(screen.queryByText("Printing now")).toBeNull();
  });

  it("initialMode type is applied", async () => {
    render(<ToolpathPreview url={URL} colours={[]} initialMode="type" />);
    await waitFor(() => expect(last("setMode")?.[1]).toBe("type"));
    expect(h.calls.find((c) => c[0] === "setLive")).toBeUndefined();
  });
});

describe("ToolpathPreview load errors", () => {
  it("a 409 shows the server's message", async () => {
    h.tp = new ToolpathHttpError(409, "The layer view needs the file; it can be read when the printer isn't printing");
    render(<ToolpathPreview url="/api/files/a.gcode/toolpath" colours={[]} />);
    expect(await screen.findByText("The layer view needs the file; it can be read when the printer isn't printing")).toBeInTheDocument();
    expect(screen.queryByText("Preview unavailable")).toBeNull();
  });
  it("another HTTP error keeps the generic text", async () => {
    h.tp = new ToolpathHttpError(500, "boom");
    render(<ToolpathPreview url="/api/files/a.gcode/toolpath" colours={[]} />);
    expect(await screen.findByText("Preview unavailable")).toBeInTheDocument();
  });
});

