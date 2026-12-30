import { useState } from "react";
import { render, screen, within, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Editor } from "./Editor";
import { decompose, worldBounds } from "./transform";
import type { PartsFile } from "./parts";
import type { PartEdit } from "./PlateView";

const h = vi.hoisted(() => ({ props: {} as any }));
vi.mock("./PlateView", () => ({ PlateView: (p: unknown) => { h.props = p; return <div data-testid="plate-view" />; } }));

const cubeMesh = (s: number) => {
  const v = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]].map((p) => p.map((c) => c * s));
  const f = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]];
  return f.flatMap((t) => t.flatMap((i) => v[i]));
};
const at = (x: number, y: number) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, 0, 1];
const mk = (id: string, name: string, x: number) => ({ id, object_id: id.split("#")[0], name, colours: [1], transform: at(x, 50), bbox: [x, 50, 0, x + 10, 60, 10], tris: 12, offset: 0, count: 12 });
const file: PartsFile = {
  origin: [0, 0], parts: [mk("1#0", "Lid", 100), { ...mk("2#0", "Base", 150), offset: 12 }],
  positions: new Float32Array([...cubeMesh(10), ...cubeMesh(10)]), colours: new Uint8Array(24),
};
const start = (): Record<string, PartEdit> => Object.fromEntries(file.parts.map((p) => [p.id, { include: true, transform: p.transform }]));
const mesh0 = file.positions.subarray(0, 108);

let latest: Record<string, PartEdit> = start();
function Harness({ initial = start(), part = "1#0", onClose = () => {}, onArrange = () => {} }: { initial?: Record<string, PartEdit>; part?: string; onClose?: () => void; onArrange?: () => void }) {
  const [edits, setEdits] = useState(initial);
  latest = edits;
  return <Editor file={file} edits={edits} onChange={setEdits} partId={part} onClose={onClose} onArrange={onArrange} filamentColours={{}} />;
}
const tab = (name: string) => userEvent.click(screen.getByRole("tab", { name }));
const dims = () => (["X", "Y", "Z"] as const).map((a) => Number((screen.getByLabelText(`${a} size (mm)`) as HTMLInputElement).value));

beforeEach(() => { latest = start(); });

describe("Editor", () => {
  it("shows the part's angles, footprint and height in the header", () => {
    render(<Harness />);
    expect(screen.getByText("Part 1 · 0° X · 0° Y · 0° Z")).toBeInTheDocument();
    expect(screen.getByText("10.0 × 10.0 mm on plate · 10.0 mm tall")).toBeInTheDocument();
  });

  it("Move right with step 5 changes the position x by 5, and the centre button cycles 5 → 10 → 1", async () => {
    render(<Harness />);
    await tab("Move");
    await userEvent.click(screen.getByRole("button", { name: "Move right" }));
    expect(latest["1#0"].transform[12]).toBe(105);
    await userEvent.click(screen.getByRole("button", { name: "Step 5 mm" }));
    expect(screen.getByRole("button", { name: "Step 10 mm" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Step 10 mm" }));
    await userEvent.click(screen.getByRole("button", { name: "Move up" }));
    expect(latest["1#0"].transform[13]).toBe(51);
    await userEvent.click(screen.getByRole("button", { name: "Move left" }));
    expect(latest["1#0"].transform[12]).toBe(104);
  });

  it("dragging the part on the bed moves it", () => {
    render(<Harness />);
    act(() => h.props.onDrag("1#0", 3, -2));
    expect(latest["1#0"].transform.slice(12, 14)).toEqual([103, 48]);
  });

  it("several drag moves before a render all count", () => {
    render(<Harness />);
    act(() => { h.props.onDrag("1#0", 1, 0); h.props.onDrag("1#0", 1, 0); h.props.onDrag("1#0", 1, 2); });
    expect(latest["1#0"].transform.slice(12, 14)).toEqual([103, 52]);
  });

  it("Fit centres the part on the bed", async () => {
    render(<Harness />);
    await tab("Scale");
    await userEvent.click(screen.getByRole("button", { name: "Fit" }));
    const b = worldBounds(mesh0, latest["1#0"].transform);
    expect((b.min[0] + b.max[0]) / 2).toBeCloseTo(128);
    expect((b.min[1] + b.max[1]) / 2).toBeCloseTo(128);
    expect(b.min[2]).toBeCloseTo(0);
  });

  it("Lock ratio (on by default) scales all axes; off scales one", async () => {
    render(<Harness />);
    await tab("Scale");
    const x = screen.getByLabelText("X size (mm)");
    await userEvent.clear(x);
    await userEvent.type(x, "20");
    expect(dims()).toEqual([20, 20, 20]);
    expect(Math.round(worldBounds(mesh0, latest["1#0"].transform).max[2])).toBe(20);

    await userEvent.click(screen.getByRole("switch", { name: "Lock ratio" }));
    await userEvent.clear(screen.getByLabelText("Y size (mm)"));
    await userEvent.type(screen.getByLabelText("Y size (mm)"), "40");
    expect(dims()).toEqual([20, 40, 20]);
  });

  it("scale chips and Fit scale about the centre and keep the part on the bed", async () => {
    render(<Harness />);
    await tab("Scale");
    await userEvent.click(screen.getByRole("button", { name: "150%" }));
    expect(dims()).toEqual([15, 15, 15]);
    const b = worldBounds(mesh0, latest["1#0"].transform);
    expect((b.min[0] + b.max[0]) / 2).toBeCloseTo(105);
    expect(b.min[2]).toBeCloseTo(0);
    await userEvent.click(screen.getByRole("button", { name: "Fit" }));
    expect(dims()).toEqual([246, 246, 246]);
  });

  it("Rotate +90 on Z updates the header and the pose; Mirror X flips the determinant", async () => {
    render(<Harness />);
    await tab("Rotate");
    await userEvent.click(screen.getByRole("button", { name: "Rotate Z +90°" }));
    expect(screen.getByText("Part 1 · 0° X · 0° Y · 90° Z")).toBeInTheDocument();
    expect(decompose(latest["1#0"].transform).rot[2]).toBeCloseTo(90);
    await tab("Mirror");
    await userEvent.click(screen.getByRole("button", { name: "Mirror X" }));
    const m = latest["1#0"].transform;
    const det = m[0] * (m[5] * m[10] - m[6] * m[9]) - m[1] * (m[4] * m[10] - m[6] * m[8]) + m[2] * (m[4] * m[9] - m[5] * m[8]);
    expect(det).toBeLessThan(0);
  });

  it("Face: picking a face of the selected part turns it onto the bed", async () => {
    render(<Harness />);
    await tab("Face");
    expect(screen.getByText("Tap the face that should touch the bed")).toBeInTheDocument();
    act(() => h.props.onPick("1#0", [0, 0, 1]));
    const b = worldBounds(mesh0, latest["1#0"].transform);
    expect(b.min[2]).toBeCloseTo(0);
    expect(decompose(latest["1#0"].transform).rot[0]).toBeCloseTo(180);
  });

  it("picking a part selects it", async () => {
    render(<Harness />);
    act(() => h.props.onPick("2#0", [0, 0, 1]));
    expect(await screen.findByText(/^Part 2 · /)).toBeInTheDocument();
    expect(latest["2#0"].transform).toEqual(file.parts[1].transform);
  });

  it("Reset puts this part back to the file's pose", async () => {
    render(<Harness />);
    await tab("Move");
    await userEvent.click(screen.getByRole("button", { name: "Move right" }));
    await tab("Rotate");
    await userEvent.click(screen.getByRole("button", { name: "Rotate X +15°" }));
    expect(latest["1#0"].transform).not.toEqual(file.parts[0].transform);
    await userEvent.click(screen.getByRole("button", { name: "Reset" }));
    expect(latest["1#0"].transform).toEqual(file.parts[0].transform);
  });

  it("chips select parts (skipped ones struck through) and the eye shows ghosts", async () => {
    const init = start(); init["2#0"] = { include: false, transform: file.parts[1].transform };
    render(<Harness initial={init} />);
    expect(screen.getByRole("button", { name: "Base" })).toHaveClass("line-through");
    expect(screen.getByRole("button", { name: "Lid" })).not.toHaveClass("line-through");
    expect(h.props.ghosts).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Show skipped parts" }));
    expect(h.props.ghosts).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Base" }));
    expect(screen.getByText(/^Part 2 · /)).toBeInTheDocument();
  });

  it("warns for a part off the bed or in the no-print corner and draws it red", async () => {
    const init = start();
    init["1#0"] = { include: true, transform: at(-20, 50) };
    init["2#0"] = { include: true, transform: at(240, 5) };
    render(<Harness initial={init} />);
    expect(screen.getByText("Part 1 is off the bed")).toBeInTheDocument();
    expect(screen.getByText("Part 2 is in the printer's no-print corner")).toBeInTheDocument();
    expect(h.props.flags).toEqual({ "1#0": "off", "2#0": "corner" });
  });

  it("Auto-arrange and close call back", async () => {
    const onClose = vi.fn(), onArrange = vi.fn();
    render(<Harness onClose={onClose} onArrange={onArrange} />);
    await userEvent.click(screen.getByRole("button", { name: "Auto-arrange" }));
    expect(onArrange).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Close editor" }));
    expect(onClose).toHaveBeenCalled();
    expect(within(screen.getByRole("dialog", { name: "3D editor" })).getByTestId("plate-view")).toBeInTheDocument();
  });
});
