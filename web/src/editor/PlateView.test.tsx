import { render, screen, waitFor } from "@testing-library/react";
import { PlateView } from "./PlateView";
import type { PartsFile } from "./parts";

const h = vi.hoisted(() => ({ calls: [] as [string, ...unknown[]][], instances: 0 }));
vi.mock("./plateScene", () => {
  const rec = (name: string) => (...a: unknown[]) => { h.calls.push([name, ...a]); };
  class PlateScene {
    constructor(_c: unknown, _p: unknown, _f: unknown, public colours: unknown) { h.instances++; }
    setEdits = rec("setEdits"); setSelected = rec("setSelected"); setFlags = rec("setFlags"); setGhosts = rec("setGhosts"); setTinted = rec("setTinted"); setMarks = rec("setMarks"); resize = rec("resize"); dispose = rec("dispose");
  }
  return { PlateScene };
});

const part = { id: "1#0", object_id: "1", name: "Lid", colours: [1], transform: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 5, 0, 1],
  bbox: [5, 5, 0, 15, 15, 5], tris: 1, offset: 0, count: 0 };
const file: PartsFile = { origin: [0, 0], parts: [part], positions: new Float32Array(0), colours: new Uint8Array(0) };

beforeEach(() => { h.calls = []; h.instances = 0; });

describe("PlateView", () => {
  it("creates the scene once, applies edits and selection, and disposes on unmount", async () => {
    const edits = { "1#0": { include: false, transform: part.transform } };
    const { unmount } = render(<PlateView parts={file.parts} meshes={file} edits={edits} selected="1#0" />);
    await waitFor(() => expect(h.calls.some((c) => c[0] === "setEdits")).toBe(true));
    expect(h.instances).toBe(1);
    expect(h.calls.find((c) => c[0] === "setEdits")![2]).toEqual(edits);
    expect(h.calls.find((c) => c[0] === "setSelected")![1]).toBe("1#0");
    expect(screen.getByLabelText("3D plate view")).toBeInTheDocument();
    unmount();
    expect(h.calls.some((c) => c[0] === "dispose")).toBe(true);
  });

  it("draws the painted supports with a legend of what is there, and takes them off again", async () => {
    const marks = (...states: number[]) => ({ base: { ...file, colours: new Uint8Array(states) }, added: {} });
    const last = () => h.calls.filter((c) => c[0] === "setMarks").at(-1)?.[1];
    const both = marks(1, 4);
    const { rerender } = render(<PlateView parts={file.parts} meshes={file} edits={{}} marks={both} />);
    await waitFor(() => expect(last()).toBe(both));
    expect(screen.getByText("Support here")).toBeInTheDocument();
    expect(screen.getByText("No support here")).toBeInTheDocument();
    rerender(<PlateView parts={file.parts} meshes={file} edits={{}} marks={marks(2)} />);
    expect(screen.queryByText("Support here")).toBeNull();
    rerender(<PlateView parts={file.parts} meshes={file} edits={{}} />);
    expect(screen.queryByText("No support here")).toBeNull();
    expect(last()).toBeNull();
    expect(h.instances).toBe(1);
  });

  it("tints the parts with settings of their own and says what the colour means", async () => {
    const { rerender } = render(<PlateView parts={file.parts} meshes={file} edits={{}} tinted={["1#0"]} />);
    await waitFor(() => expect(h.calls.filter((c) => c[0] === "setTinted").at(-1)?.[1]).toEqual(["1#0"]));
    expect(screen.getByText("Own settings")).toBeInTheDocument();
    rerender(<PlateView parts={file.parts} meshes={file} edits={{}} tinted={[]} />);
    expect(screen.queryByText("Own settings")).toBeNull();
    expect(h.calls.filter((c) => c[0] === "setTinted").at(-1)?.[1]).toEqual([]);
  });
});
