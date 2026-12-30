import { fireEvent, render, screen } from "@testing-library/react";
import { ObjectMap, ObjectMapView, type ObjectMapData } from "./ObjectMap";
import { mockApi } from "../testing";

afterEach(() => vi.unstubAllGlobals());

const square = (x: number, y: number): [number, number][] => [[x, y], [x + 20, y], [x + 20, y + 10], [x, y + 10]];
const DATA: ObjectMapData = {
  labelled: true, bed: [256, 256], total_layers: 50, layer: 5, printing: [2],
  objects: [
    { id: 1, name: "cube", center: [20, 15], polygon: square(10, 10), layers: [[1, 50]] },
    { id: 2, name: "ring", center: [110, 205], polygon: square(100, 200), layers: [[1, 50]] },
  ],
};

describe("ObjectMapView", () => {
  it("numbers objects, flips Y so the front is at the bottom, marks the printing one", () => {
    render(<ObjectMapView data={DATA} />);
    expect(screen.getByText("front")).toBeInTheDocument();
    expect(screen.getByTestId("obj-2")).toHaveAttribute("data-state", "printing");
    expect(screen.getByTestId("obj-1")).toHaveAttribute("data-state", "idle");
    // Y=10 (near the front) is drawn near the bottom: svg y = 256 - 10
    expect(screen.getByTestId("obj-1").querySelector("polygon")!.getAttribute("points")).toContain("10,246");
    expect(screen.getByTestId("obj-1")).toHaveTextContent("1");
    expect(screen.getByText(/amber is printing now/)).toBeInTheDocument();
  });

  it("selects an object for details and has no exclude button", () => {
    render(<ObjectMapView data={DATA} />);
    fireEvent.click(screen.getByTestId("obj-1"));
    expect(screen.getByTestId("obj-detail")).toHaveTextContent("1. cube");
    expect(screen.getByTestId("obj-detail")).toHaveTextContent("20 × 10 mm");
    expect(screen.getByTestId("obj-1")).toHaveAttribute("data-state", "selected");
    fireEvent.click(screen.getByTestId("obj-1"));
    expect(screen.queryByTestId("obj-detail")).toBeNull();
    expect(screen.queryByRole("button", { name: /exclude|skip/i })).toBeNull();
    expect(screen.getByText(/needs custom firmware/)).toBeInTheDocument();
  });
});

describe("ObjectMap", () => {
  it("loads only when asked", async () => {
    const calls = mockApi({ "GET /api/files/a.gcode/objects": { body: DATA } });
    render(<ObjectMap url="/api/files/a.gcode/objects" />);
    expect(calls).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Show object map" }));
    expect(await screen.findByTestId("obj-1")).toBeInTheDocument();
    expect(calls).toHaveLength(1);
  });

  it("says so when the file has no labels", async () => {
    mockApi({ "GET /api/x": { body: { ...DATA, labelled: false, objects: [] } } });
    render(<ObjectMap url="/api/x" autoLoad />);
    expect(await screen.findByText(/no object labels/)).toBeInTheDocument();
  });

  it("shows the server's reason on error", async () => {
    mockApi({ "GET /api/x": { status: 409, body: { detail: "the object map can be read when the printer isn't printing" } } });
    render(<ObjectMap url="/api/x" autoLoad />);
    expect(await screen.findByRole("alert")).toHaveTextContent("isn't printing");
  });

  it("refetches when the layer changes and keeps the old map on a failure", async () => {
    let fail = false;
    const calls = mockApi({ "GET /api/x": () => (fail ? { status: 500, body: { detail: "boom" } } : { body: DATA }) });
    const { rerender } = render(<ObjectMap url="/api/x" autoLoad layer={5} />);
    await screen.findByTestId("obj-1");
    fail = true;
    rerender(<ObjectMap url="/api/x" autoLoad layer={6} />);
    await vi.waitFor(() => expect(calls).toHaveLength(2));
    expect(screen.getByTestId("obj-1")).toBeInTheDocument();
  });
});

describe("ObjectMapView progress and many parts", () => {
  it("marks parts that finished before the current layer as done", () => {
    const data: ObjectMapData = { ...DATA, layer: 30, printing: [2], objects: [
      { id: 1, name: "cube", center: [20, 15], polygon: square(10, 10), layers: [[1, 20]] },
      { id: 2, name: "ring", center: [110, 205], polygon: square(100, 200), layers: [[1, 50]] },
      { id: 3, name: "later", center: [60, 60], polygon: square(50, 50), layers: [[40, 50]] }] };
    render(<ObjectMapView data={data} />);
    expect(screen.getByTestId("obj-1")).toHaveAttribute("data-state", "done");
    expect(screen.getByTestId("obj-2")).toHaveAttribute("data-state", "printing");
    expect(screen.getByTestId("obj-3")).toHaveAttribute("data-state", "idle");
    expect(screen.getByText(/green is finished \(1 of 3\)/)).toBeInTheDocument();
  });

  it("drops the numbers above 24 parts but stays tappable", () => {
    const objects = Array.from({ length: 30 }, (_, i) => ({
      id: i + 1, name: `p${i + 1}`, center: [10 + (i % 6) * 40, 10 + Math.floor(i / 6) * 40] as [number, number],
      polygon: square(5 + (i % 6) * 40, 5 + Math.floor(i / 6) * 40), layers: [[1, 50]] as [number, number][] }));
    render(<ObjectMapView data={{ ...DATA, objects, printing: [] }} />);
    expect(screen.queryByText("17")).toBeNull();
    expect(screen.getByText(/30 parts\./)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("obj-17"));
    expect(screen.getByTestId("obj-detail")).toHaveTextContent("17. p17");
  });
});
