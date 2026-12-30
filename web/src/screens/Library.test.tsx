import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Library, parseLibraryHash } from "./Library";
import { IDLE } from "../fixtures";
import { mockApi, setDesktop } from "../testing";

const MODEL = {
  id: "m1", name: "box", source: "phone", source_url: null, ext: "3mf", created: "2026-01-01", status: "ready", error: null,
  info: { kind: "bambu", app: "BambuStudio", colours_known: true,
          filaments: [{ index: 1, colour: "#ff0000", type: "PLA" }, { index: 2, colour: "#00ff00", type: "PLA" }, { index: 3, colour: "#0000ff", type: "PLA" }],
          plates: [1, 2, 3, 4, 5].map((i) => ({ index: i, name: `P${i}`, objects: [], colours: i === 1 ? [1, 2] : [3], missing_colours: [], thumbnail: null })) },
};
const READING = { ...MODEL, id: "m2", name: "wait", status: "reading", info: null };
const FAILED = { ...MODEL, id: "m3", name: "bad", status: "failed", error: "not a valid 3MF", info: null };
const FILE = { filename: "tag.gcode", size: 1000, print_time: 600, total_filament_used: 3.2, color_map: [] };
const base = { "GET /api/library/models": { body: [MODEL, READING, FAILED] }, "GET /api/files": { body: [FILE] } };

afterEach(() => { vi.unstubAllGlobals(); location.hash = ""; });

describe("Library", () => {
  it("lists models with plates, colour dots, reading and failed states", async () => {
    mockApi(base);
    render(<Library status={IDLE} />);
    expect(await screen.findByText("box")).toBeInTheDocument();
    expect(screen.getByText("5 plates")).toBeInTheDocument();
    const dots = screen.getAllByTestId("colour-dot");
    expect(dots.map((d) => (d as HTMLElement).style.backgroundColor)).toEqual(["rgb(255, 0, 0)", "rgb(0, 255, 0)"]);
    expect(screen.getByText("Reading…")).toBeInTheDocument();
    expect(screen.getByText("not a valid 3MF")).toBeInTheDocument();
  });

  it("search filters models by name as you type", async () => {
    mockApi(base);
    render(<Library status={IDLE} />);
    await screen.findByText("box");
    await userEvent.type(screen.getByRole("searchbox", { name: "Search models" }), "WA");
    expect(screen.queryByText("box")).toBeNull();
    expect(screen.getByText("wait")).toBeInTheDocument();
    await userEvent.clear(screen.getByRole("searchbox", { name: "Search models" }));
    await userEvent.type(screen.getByRole("searchbox", { name: "Search models" }), "zzz");
    expect(screen.getByText("No models match “zzz”")).toBeInTheDocument();
  });

  it("Projects tab lists projects and a project hash opens it", async () => {
    mockApi({ ...base, "GET /api/projects": { body: [{ id: 4, name: "Chota set", notes: "", created: "x", total: 2, done: 1 }] },
      "GET /api/projects/4": { body: { id: 4, name: "Chota set", notes: "", created: "x", total: 0, done: 0, items: [] } } });
    render(<Library status={IDLE} />);
    await userEvent.click(await screen.findByRole("tab", { name: "Projects" }));
    expect(location.hash).toBe("#library/projects");
    await userEvent.click(await screen.findByText("Chota set"));
    expect(location.hash).toBe("#library/project/4");
    expect(await screen.findByText("No plates yet")).toBeInTheDocument();
  });

  it("parses a model hash with a plate", () => {
    expect(parseLibraryHash("#library/model/m1/3")).toMatchObject({ section: "models", modelId: "m1", plate: 3 });
    expect(parseLibraryHash("#library/project/9")).toMatchObject({ section: "projects", projectId: 9 });
  });
  it("On printer shows the printer files and keeps the hash", async () => {
    mockApi(base);
    render(<Library status={IDLE} />);
    await userEvent.click(await screen.findByRole("tab", { name: "On printer" }));
    expect(await screen.findByText("tag")).toBeInTheDocument();
    expect(location.hash).toBe("#library/printer");
  });

  it("starts on the section named in the hash", async () => {
    location.hash = "#library/printer";
    mockApi(base);
    render(<Library status={IDLE} />);
    expect(await screen.findByText("tag")).toBeInTheDocument();
  });

  it("uploads a 3mf to the library", async () => {
    const calls = mockApi({ ...base, "POST /api/library/upload": { body: { model: MODEL, duplicate: false } } });
    render(<Library status={IDLE} />);
    await userEvent.upload(await screen.findByLabelText("Upload model or G-code"), new File(["x"], "box.3mf"));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/library/upload")).toBe(true));
  });

  it("shows an upload progress bar while a file is on its way", async () => {
    mockApi({ ...base, "POST /api/library/upload": { body: { model: MODEL, duplicate: false } } });
    let report: (e: { lengthComputable: boolean; loaded: number; total: number }) => void = () => {};
    const Fake = (globalThis as any).XMLHttpRequest;
    class Slow extends Fake {
      constructor() { super(); report = (e) => (this.upload as any).onprogress?.(e); }
      send() { /* held open until the test finishes */ }
    }
    vi.stubGlobal("XMLHttpRequest", Slow);
    render(<Library status={IDLE} />);
    await userEvent.upload(await screen.findByLabelText("Upload model or G-code"), new File(["x"], "box.3mf"));
    act(() => report({ lengthComputable: true, loaded: 50, total: 100 }));
    expect(await screen.findByRole("progressbar", { name: "Upload progress" })).toHaveAttribute("aria-valuenow", "50");
  });

  it("uploads a gcode straight to the printer", async () => {
    const calls = mockApi(base);
    render(<Library status={IDLE} />);
    await userEvent.upload(await screen.findByLabelText("Upload model or G-code"), new File(["G28"], "a.gcode"));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/files/upload")).toBe(true));
    expect(calls.some((c) => c.url === "/api/library/upload")).toBe(false);
    expect(location.hash).toBe("#library/printer");
  });

  it("a duplicate says so and opens the existing model", async () => {
    mockApi({ ...base, "GET /api/library/models/m1": { body: { ...MODEL, slices: [] } }, "POST /api/library/upload": { body: { model: MODEL, duplicate: true } } });
    render(<Library status={IDLE} />);
    await userEvent.upload(await screen.findByLabelText("Upload model or G-code"), new File(["x"], "box.3mf"));
    expect(location.hash).toBe("#library/model/m1");
    expect(await screen.findByRole("heading", { name: "box" })).toBeInTheDocument();
  });

  it("shows why an upload was refused", async () => {
    mockApi({ ...base, "POST /api/library/upload": { status: 400, body: { detail: "only .3mf and .stl go in the library" } } });
    render(<Library status={IDLE} />);
    await userEvent.upload(await screen.findByLabelText("Upload model or G-code"), new File(["x"], "box.3mf"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/only .3mf and .stl/);
  });

  it("desktop shows models as a grid", async () => {
    setDesktop(true);
    mockApi(base);
    render(<Library status={IDLE} />);
    await screen.findByText("box");
    expect(screen.getByRole("list").className).toContain("grid");
  });

  describe("select mode", () => {
    const M2 = { ...MODEL, id: "m4", name: "cube" };
    const two = { "GET /api/library/models": { body: [MODEL, M2] }, "GET /api/files": { body: [FILE] } };
    beforeEach(() => localStorage.setItem("printhub.favourites", JSON.stringify(["m1", "m4"])));
    afterEach(() => localStorage.clear());

    it("Combine opens the sheet with the ticked models' plates", async () => {
      mockApi({ ...two, "GET /api/library/presets": { body: { process: ["P"], default: "P" } } });
      render(<Library status={IDLE} />);
      await userEvent.click(await screen.findByRole("button", { name: "Select" }));
      expect(screen.getByRole("button", { name: "Combine" })).toBeDisabled();
      await userEvent.click(screen.getByRole("button", { name: "Select all" }));
      await userEvent.click(screen.getByRole("button", { name: "Combine" }));
      const sheet = screen.getByRole("dialog", { name: "Combine plates" });
      expect(within(sheet).getAllByRole("checkbox").length).toBeGreaterThanOrEqual(2);
    });

    it("toggles select mode, ticks cards, selects all and cancels", async () => {
      mockApi(two);
      render(<Library status={IDLE} />);
      await userEvent.click(await screen.findByRole("button", { name: "Select" }));
      expect(screen.getByText("0 selected")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Select box" }));
      expect(screen.getByRole("button", { name: "Select box" })).toHaveAttribute("aria-pressed", "true");
      expect(screen.getByText("1 selected")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Select all" }));
      expect(screen.getByText("2 selected")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Select box" }));
      expect(screen.getByText("1 selected")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
      expect(screen.queryByText(/selected$/)).toBeNull();
      expect(screen.getByRole("button", { name: "Open box" })).toBeInTheDocument();
    });

    it("a long press starts select mode with that card ticked", async () => {
      mockApi(two);
      render(<Library status={IDLE} />);
      const card = await screen.findByRole("button", { name: "Open cube" });
      vi.useFakeTimers({ shouldAdvanceTime: true });
      fireEvent.pointerDown(card);
      act(() => { vi.advanceTimersByTime(600); });
      fireEvent.pointerUp(card);
      fireEvent.click(card);
      vi.useRealTimers();
      expect(await screen.findByText("1 selected")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Select cube" })).toHaveAttribute("aria-pressed", "true");
    });

    it("confirms, posts the ids, drops them from favourites and leaves select mode", async () => {
      const calls = mockApi({ ...two, "POST /api/library/models/delete": { body: { deleted: ["m1", "m4"], skipped: [], missing: [] } } });
      render(<Library status={IDLE} />);
      await userEvent.click(await screen.findByRole("button", { name: "Select" }));
      await userEvent.click(screen.getByRole("button", { name: "Select all" }));
      await userEvent.click(screen.getByRole("button", { name: "Delete" }));
      const dialog = screen.getByRole("dialog", { name: "Delete 2 models?" });
      expect(dialog).toHaveTextContent("Their slices are deleted with them. This cannot be undone.");
      await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
      await waitFor(() => expect(calls.find((c) => c.url === "/api/library/models/delete")?.body).toEqual({ ids: ["m1", "m4"] }));
      await waitFor(() => expect(screen.queryByText("2 selected")).toBeNull());
      expect(JSON.parse(localStorage.getItem("printhub.favourites")!)).toEqual([]);
    });

    it("says how many were skipped and why", async () => {
      mockApi({ ...two, "POST /api/library/models/delete": { body: { deleted: ["m4"], skipped: [{ id: "m1", reason: "a slice of this model is queued or running" }], missing: [] } } });
      render(<Library status={IDLE} />);
      await userEvent.click(await screen.findByRole("button", { name: "Select" }));
      await userEvent.click(screen.getByRole("button", { name: "Select all" }));
      await userEvent.click(screen.getByRole("button", { name: "Delete" }));
      await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
      expect(await screen.findByText("1 model was not deleted: a slice of this model is queued or running.")).toBeInTheDocument();
      expect(JSON.parse(localStorage.getItem("printhub.favourites")!)).toEqual(["m1"]);
    });
  });
});

describe("Print together", () => {
  afterEach(() => { location.hash = ""; });

  it("offers it after 'Add all' and opens the first of the added files", async () => {
    let n = 0;
    const file = (id: string) => ({ id, type: "stl", name: `${id}.stl`, size: 10 });
    mockApi({ ...base,
      "GET /api/library/models": { body: [MODEL, { ...MODEL, id: "m9", name: "lid" }] },
      "GET /api/browse/printables/models/5": { body: { source: "printables", id: "5", name: "Box", author: "a", description: "", images: [],
        url: "https://www.printables.com/model/5", files: [file("11"), file("12")] } },
      "POST /api/browse/printables/import": () => ({ body: { model: { id: [MODEL.id, "m9"][n++] }, duplicate: false } }),
    } as never);
    location.hash = "library/browse/printables/5";
    render(<Library status={IDLE} />);
    await userEvent.click(await screen.findByRole("button", { name: "Add all 2 files" }));
    const banner = await screen.findByRole("region", { name: "Just added" });
    expect(banner).toHaveTextContent("2 files added");
    await userEvent.click(within(banner).getByRole("button", { name: "Print together" }));
    expect(location.hash).toBe(`#library/model/${MODEL.id}`);
  });
});
