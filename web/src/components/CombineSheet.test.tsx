import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CombineSheet, Separately, separatelyText } from "./CombineSheet";
import { mockApi } from "../testing";
import type { Model } from "../library";

const plate = (index: number, colours: number[]) => ({ index, name: `Plate ${index}`, objects: [], colours, missing_colours: [], thumbnail: null });
const HEAD: Model = {
  id: "h1", name: "Head", source: "phone", source_url: null, ext: "3mf", created: "x", status: "ready", error: null,
  info: { kind: "bambu", app: "BambuStudio", colours_known: true,
    filaments: [{ index: 1, colour: "#DE4343", type: "PLA" }, { index: 2, colour: "#ffffff", type: "PLA" }, { index: 3, colour: "#000000", type: "PLA" },
      { index: 4, colour: "#00FF00", type: "PLA" }, { index: 5, colour: "#0000FF", type: "PLA" }],
    plates: [plate(1, [1]), plate(2, [2]), plate(3, [3]), plate(4, [4, 5])] },
};
const ROCK: Model = { ...HEAD, id: "r1", name: "Rock", info: { ...HEAD.info!, filaments: [{ index: 1, colour: "#FFFFFF", type: "PLA" }], plates: [plate(1, [1])] } };
const BAL = "0.20 Balanced – PrintEase", DISP = "0.16 Display – PrintEase";
const routes = (extra = {}) => ({
  "GET /api/library/presets": { body: { process: [BAL, DISP], default: BAL } },
  "GET /api/library/models/h1/defaults": { body: { process: DISP } },
  "GET /api/library/models/r1/defaults": { body: { process: BAL } },
  ...extra,
});
const tick = (name: string) => userEvent.click(screen.getByRole("checkbox", { name }));
afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

describe("CombineSheet", () => {
  it("needs two plates, then posts them with the first plate's process and opens the result", async () => {
    const done = vi.fn();
    const calls = mockApi(routes({ "POST /api/library/combine": { body: { model: { ...HEAD, id: "c1", name: "Head – combined" },
      sources: [{ model_id: "h1", plate: 2, name: "Head", seconds: 600, tool_changes: 0 }, { model_id: "h1", plate: 3, name: "Head", seconds: 720, tool_changes: 0 }] } } }));
    render(<CombineSheet models={[HEAD]} onClose={() => {}} onDone={done} />);
    const go = screen.getByRole("button", { name: "Combine" });
    expect(go).toBeDisabled();
    await tick("Head · Plate 2");
    expect(go).toBeDisabled();
    await tick("Head · Plate 3");
    await waitFor(() => expect(screen.getByLabelText("Process")).toHaveValue(DISP));
    expect(screen.getByRole("radio", { name: "By object" })).toBeChecked();   // one-colour plates, 2 colours
    expect(screen.getByText("2 colours · About 1 colour swap: each plate prints whole, the tallest last")).toBeInTheDocument();
    await userEvent.click(go);
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ items: [{ model_id: "h1", plate: 2 }, { model_id: "h1", plate: 3 }], process: DISP, mode: "object" });
    expect(await screen.findByText("Separately: 2 prints · 22m + 10m plate change")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Open Head – combined" }));
    expect(done).toHaveBeenCalledWith("c1");
  });

  it("shares a colour across models, refuses more than 4 and warns when presets differ", async () => {
    mockApi(routes());
    render(<CombineSheet models={[HEAD, ROCK]} onClose={() => {}} onDone={() => {}} />);
    await tick("Head · Plate 2");
    await tick("Rock · Plate 1");
    expect(screen.getByText("1 colour · No colour swaps")).toBeInTheDocument();       // #ffffff and #FFFFFF are one filament
    expect(await screen.findByText(`Plates use different presets; using ${DISP}`)).toBeInTheDocument();
    await tick("Head · Plate 1");
    await tick("Head · Plate 3");
    await tick("Head · Plate 4");
    expect(screen.getByText("Needs 5 colours; CANVAS holds 4")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Combine" })).toBeDisabled();
  });

  it("shows why it does not fit", async () => {
    mockApi(routes({ "POST /api/library/combine": { status: 422, body: { detail: "Doesn't fit on one plate: 1 of 4 parts were left off" } } }));
    render(<CombineSheet models={[HEAD]} onClose={() => {}} onDone={() => {}} />);
    await tick("Head · Plate 2");
    await tick("Head · Plate 3");
    await userEvent.click(screen.getByRole("button", { name: "Combine" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Doesn't fit on one plate: 1 of 4 parts were left off");
  });
});

describe("separatelyText", () => {
  it("adds the plate change time, and says when a plate was never sliced", () => {
    const s = (seconds: number | null) => ({ model_id: "a", plate: 1, name: "A", seconds, tool_changes: 0 });
    expect(separatelyText([s(3600), s(1800), s(600)], 10)).toBe("Separately: 3 prints · 1h 40m + 20m plate changes");
    expect(separatelyText([s(3600), s(null)], 10)).toBe("Separately: 2 prints · at least 1h + 10m plate change (1 plate not sliced yet)");
  });
});

describe("print style", () => {
  it("is layer by layer when the plates share one colour, and can be switched", async () => {
    const calls = mockApi(routes({ "POST /api/library/combine": { status: 422, body: { detail: "x" } } }));
    render(<CombineSheet models={[HEAD, ROCK]} onClose={() => {}} onDone={() => {}} />);
    await tick("Head · Plate 2");
    await tick("Rock · Plate 1");
    expect(screen.getByRole("radio", { name: "By layer" })).toBeChecked();
    expect(screen.getByText("1 colour · No colour swaps")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "By object" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Combine" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Combine" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")!.body.mode).toBe("object");
  });

  it("a multicolour plate prints layer by layer", async () => {
    mockApi(routes());
    render(<CombineSheet models={[HEAD]} onClose={() => {}} onDone={() => {}} />);
    await tick("Head · Plate 2");
    await tick("Head · Plate 4");
    expect(screen.getByRole("radio", { name: "By layer" })).toBeChecked();
    expect(screen.getByText(/· Colours swap on every layer where they meet$/)).toBeInTheDocument();
  });
});

describe("Separately", () => {
  it("slices the plates that were never sliced, then shows the full comparison", async () => {
    let n = 0;
    const src = (seconds: number | null) => ({ model_id: "h1", plate: 2, name: "Head", seconds, tool_changes: 0 });
    const calls = mockApi({
      "GET /api/library/models/c1/combined": () => ({ body: { sources: n === 0 ? [src(600), src(null)] : [src(600), src(720)] } }),
      "POST /api/library/models/c1/combined/slice-sources": () => { n = 1; return { body: { queued: 1 } }; },
    });
    render(<Separately modelId="c1" pollMs={20} />);
    expect(await screen.findByText("Separately: 2 prints · at least 10m + 10m plate change (1 plate not sliced yet)")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Slice it" }));
    expect(calls.some((c) => c.method === "POST")).toBe(true);
    expect(await screen.findByText("Separately: 2 prints · 22m + 10m plate change")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Slice/ })).toBeNull();
  });
});

describe("Separately while the plates are slicing", () => {
  it("shows each plate's progress, says it runs in the background, and fills in by itself", async () => {
    let n = 0;
    const src = (plate: number, seconds: number | null, busy: unknown = null) => ({ model_id: "h1", plate, name: "Gun", seconds, tool_changes: 0, busy });
    mockApi({ "GET /api/library/models/c1/combined": () => {
      n += 1;
      return { body: { sources: n < 3 ? [src(1, null, { progress: 0.4, queue_pos: null }), src(2, null, { progress: 0, queue_pos: 1 })]
                                       : [src(1, 600), src(2, 720)] } };
    } });
    render(<Separately modelId="c1" pollMs={20} />);
    expect(await screen.findByText("Plate 1: slicing · 40%")).toBeInTheDocument();
    expect(screen.getByText("Plate 2: waiting in the queue")).toBeInTheDocument();
    expect(screen.getByText(/This runs in the background: you can leave this page/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Plate 1 slicing" })).toHaveAttribute("aria-valuenow", "40");
    expect(screen.queryByRole("button", { name: "Slice it" })).toBeNull();
    expect(await screen.findByText("Separately: 2 prints · 22m + 10m plate change")).toBeInTheDocument();
    expect(screen.queryByText(/This runs in the background/)).toBeNull();
  });
});

describe("Separately when a plate fails to slice", () => {
  it("says which plate failed and why, stops waiting, and offers Try again", async () => {
    let n = 0;
    const src = (plate: number, busy: unknown, failed: string | null) => ({ model_id: "h1", plate, name: "Gun", seconds: null, tool_changes: 0, busy, failed });
    const calls = mockApi({
      "GET /api/library/models/c1/combined": () => {
        n += 1;
        return { body: { sources: n < 2 ? [src(1, { progress: 0.2, queue_pos: null }, null), src(2, null, null)]
                                        : [src(1, null, "Striker and Barrel are too close together: their paths or supports collide. In Print setup open Parts and tap Arrange."), src(2, null, "Grip and Slide are too close together")] } };
      },
      "POST /api/library/models/c1/combined/slice-sources": { body: { queued: 2 } },
    });
    render(<Separately modelId="c1" pollMs={20} />);
    expect(await screen.findByText("Plate 1 couldn't be sliced: Striker and Barrel are too close together")).toBeInTheDocument();
    expect(screen.getByText("Plate 2 couldn't be sliced: Grip and Slide are too close together")).toBeInTheDocument();
    expect(screen.getByText("Try again spreads the parts out a little; it only affects this comparison.")).toBeInTheDocument();
    expect(screen.queryByText("Starting…")).toBeNull();
    expect(screen.queryByText(/This runs in the background/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(calls.some((c) => c.method === "POST")).toBe(true);
  });
});

describe("Separately next to the combined slice", () => {
  it("says how much one print saves", async () => {
    const src = (seconds: number) => ({ model_id: "h1", plate: 2, name: "Head", seconds, tool_changes: 0 });
    mockApi({ "GET /api/library/models/c1/combined": { body: { sources: [src(3000), src(2100)] } } });
    render(<Separately modelId="c1" combined="1h 23m 0s" overhead={10} />);
    // separately 85 min + 10 min change = 95 min vs 83 min combined
    expect(await screen.findByText("Separately: 2 prints · 1h 25m + 10m plate change")).toBeInTheDocument();
    expect(screen.getByText("One print saves about 12m and 1 plate change")).toBeInTheDocument();
  });
});

describe("combining queued jobs", () => {
  it("starts with the queued plates ticked and offers to take the separate jobs out", async () => {
    const out = vi.fn();
    mockApi(routes({ "POST /api/library/combine": { body: { model: { ...HEAD, id: "c1", name: "Head – combined" }, sources: [] } } }));
    render(<CombineSheet models={[HEAD]} initial={[{ model_id: "h1", plate: 2 }, { model_id: "h1", plate: 3 }]}
      onClose={() => {}} onDone={() => {}} onRemoveJobs={out} jobs={2} />);
    expect(screen.getByRole("checkbox", { name: "Head · Plate 2" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Head · Plate 3" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Head · Plate 1" })).not.toBeChecked();
    await userEvent.click(await screen.findByRole("button", { name: "Combine" }));
    await userEvent.click(await screen.findByRole("button", { name: "Take the 2 separate jobs out of Up next" }));
    expect(out).toHaveBeenCalled();
  });
});

describe("CombineSheet closed while it combines", () => {
  it("refreshes the library when the model is there", async () => {
    let finish = () => {};
    mockApi(routes());
    const plain = window.fetch;
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) => (url === "/api/library/combine"
      ? new Promise((r) => { finish = () => r(new Response(JSON.stringify({ model: { id: "n", name: "Head – combined" }, sources: [] }))); }) : plain(url, init)));
    const refreshed = vi.fn();
    window.addEventListener("printhub:refresh", refreshed);
    const { unmount } = render(<CombineSheet models={[HEAD]} onClose={() => {}} onDone={() => {}} />);
    await tick("Head · Plate 2");
    await tick("Head · Plate 3");
    await waitFor(() => expect(screen.getByRole("button", { name: "Combine" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Combine" }));
    expect(screen.getByText(/You can leave/)).toBeInTheDocument();
    unmount();
    finish();
    await waitFor(() => expect(refreshed).toHaveBeenCalled());
    window.removeEventListener("printhub:refresh", refreshed);
  });
});
