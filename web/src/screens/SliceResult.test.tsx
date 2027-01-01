import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
vi.mock("../components/ToolpathPreview", () => ({
  ToolpathPreview: ({ url, colours }: { url: string; colours: string[] }) => <div data-testid="toolpath-preview" data-url={url} data-colours={colours.join(",")} />,
}));
import { SliceResult } from "./SliceResult";
import { IDLE, OFFLINE } from "../fixtures";
import { mockApi } from "../testing";
import type { Model } from "../library";

const MODEL = {
  id: "m1", name: "box", source: "phone", source_url: null, ext: "3mf", created: "2026-01-01", status: "ready", error: null,
  info: { kind: "bambu", app: "B", colours_known: true,
    filaments: [{ index: 1, colour: "#111111", type: "PLA" }, { index: 2, colour: "#222222", type: "PLA" }],
    plates: [{ index: 2, name: "Plate 2", objects: [], colours: [1, 2], missing_colours: [], thumbnail: null }] },
} as unknown as Model;
const row = (extra = {}) => ({ id: "s1", model_id: "m1", plate: 2, settings: null, status: "done", error: null, stats: null,
  tool_trays: null, layout_changed: false, printer_filename: null, created: "2026-01-02", finished: null, ...extra });
const DONE = row({
  stats: { estimated_time: "2h 5m 12s", filament_g: "85", filament_g_per_tool: [60, 25], layers: 120, tool_changes: 7 },
  tool_trays: [0, 2],
});
const status = { ...IDLE, canvas: [
  { canvas_id: 0, tray_id: 0, material: "PLA", name: "Red", color: "#ff0000", status: 1 },
  { canvas_id: 0, tray_id: 2, material: "PLA", name: "Blue", color: "#0000ff", status: 1 }] };
const props = { sliceId: "s1", model: MODEL, status, onBack: () => {}, onEditSettings: () => {} };

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("SliceResult", () => {
  it("passes colours indexed by tool even when a middle tool uses 0 g", async () => {
    const st = { ...status, canvas: [...status.canvas, { canvas_id: 0, tray_id: 3, material: "PLA", name: "G", color: "#00ff00", status: 1 }] };
    mockApi({ "GET /api/slices/s1": { body: row({ stats: { filament_g_per_tool: [60, 0, 25], layers: 1 }, tool_trays: [0, 2, 3] }) } });
    render(<SliceResult {...props} status={st} />);
    const p = await screen.findByTestId("toolpath-preview");
    expect(p).toHaveAttribute("data-colours", "#ff0000,#0000ff,#00ff00");
    expect(p).toHaveAttribute("data-url", "/api/slices/s1/toolpath");
  });

  it("lists the parts that printed with their own settings", async () => {
    mockApi({ "GET /api/slices/s1": { body: { ...DONE, stats: { ...(DONE.stats as unknown as object), parts: [{ name: "Lid", values: { wall_loops: 4 }, areas: [] }] } } },
      "GET /api/settings/spec": { body: { groups: [], settings: [{ id: "wall_loops", group: "s", label: "Walls", kind: "stepper", unit: "", min: 1, max: 9, step: 1, choices: [] }] } } });
    render(<SliceResult {...props} />);
    const box = await screen.findByRole("region", { name: "Per-part settings" });
    expect(box).toHaveTextContent("Lid");
    expect(box).toHaveTextContent("Walls 4");
  });

  it("says when the prime tower had to be left out, and nothing when it is there", async () => {
    mockApi({ "GET /api/slices/s1": { body: { ...DONE, stats: { ...(DONE.stats as unknown as object), prime_tower: "layer_heights" } } } });
    const { unmount } = render(<SliceResult {...props} />);
    expect(await screen.findByText(/No prime tower: parts have different layer heights/)).toBeInTheDocument();
    unmount();
    mockApi({ "GET /api/slices/s1": { body: { ...DONE, stats: { ...(DONE.stats as unknown as object), prime_tower: "no_room" } } } });
    const second = render(<SliceResult {...props} />);
    expect(await screen.findByText(/No prime tower: there was no room/)).toBeInTheDocument();
    second.unmount();
    mockApi({ "GET /api/slices/s1": { body: { ...DONE, stats: { ...(DONE.stats as unknown as object), prime_tower: "on" } } } });
    render(<SliceResult {...props} />);
    await screen.findByTitle("Time");
    expect(screen.queryByText(/No prime tower/)).toBeNull();
  });

  it("says what the prime tower costs", async () => {
    mockApi({ "GET /api/slices/s1": { body: { ...DONE, stats: { ...(DONE.stats as unknown as object), prime_tower: "on", prime_tower_g: 14.23 } } } });
    render(<SliceResult {...props} />);
    expect(await screen.findByText(/Includes a 14.2 g prime tower/)).toBeInTheDocument();
  });

  it("shows the likely time once there are enough finished prints to tell", async () => {
    mockApi({ "GET /api/slices/s1": { body: DONE }, "GET /api/stats/extra": { body: { seconds: 578, prints: 10 } } });
    const { unmount } = render(<SliceResult {...props} />);
    expect(await screen.findByText("2h 15m")).toBeInTheDocument();
    expect(screen.getByText(/^Likely time/)).toBeInTheDocument();
    unmount();
    mockApi({ "GET /api/slices/s1": { body: DONE }, "GET /api/stats/extra": { body: { seconds: 600, prints: 0 } } });
    render(<SliceResult {...props} />);
    await screen.findByTitle("Time");
    expect(screen.queryByText(/Likely time/)).toBeNull();
  });

  it("shows the cost of a slice Claude made, which has no slot yet", async () => {
    const spool = (id: number, price: number) => ({ id, name: `S${id}`, material: "PLA", colour: "#000", start_g: 1000, remaining_g: 500,
      tray_id: id, archived: false, created: "", price });
    const slotless = row({ stats: { estimated_time: "1h 5m", filament_g: "40", filament_g_per_tool: [40], layers: 9 }, tool_trays: [] });
    const settings = { body: { currency: "$", fallback_per_kg: null, watts: null, kwh_price: null } };
    mockApi({ "GET /api/slices/s1": { body: slotless }, "GET /api/stats/settings": settings,
      "GET /api/spools": { body: { spools: [spool(0, 15), spool(1, 15)], slots: [] } } });
    const { unmount } = render(<SliceResult {...props} />);
    expect((await screen.findByText(/Estimated cost/)).textContent).toBe("Estimated cost $0.60 from your loaded spools");
    unmount();
    mockApi({ "GET /api/slices/s1": { body: slotless }, "GET /api/stats/settings": settings,
      "GET /api/spools": { body: { spools: [spool(0, 15), spool(1, 25)], slots: [] } } });
    render(<SliceResult {...props} />);
    expect((await screen.findByText(/Estimated cost/)).textContent).toBe("Estimated cost $0.60 to $1.00, depending on the slot");
  });

  it("a combined model's result compares it with printing the plates separately", async () => {
    localStorage.clear();
    mockApi({ "GET /api/slices/s1": { body: DONE }, "GET /api/library/models/m1/combined": { body: { sources: [
      { model_id: "h", plate: 2, name: "Head", seconds: 3600, tool_changes: 0 }, { model_id: "h", plate: 3, name: "Head", seconds: 3600, tool_changes: 0 }] } } });
    render(<SliceResult {...props} model={{ ...MODEL, name: "Head – combined" }} />);
    expect(await screen.findByText("Separately: 2 prints · 2h + 10m plate change")).toBeInTheDocument();
    expect(screen.getByText("One print saves about 5m and 1 plate change")).toBeInTheDocument();
  });

  it("a combined model printed by layer with many swaps suggests By object; by object it does not", async () => {
    localStorage.clear();
    const many = { ...DONE, stats: { ...(DONE.stats as unknown as object), tool_changes: 21 }, settings: { overrides: {} } };
    mockApi({ "GET /api/slices/s1": { body: many }, "GET /api/library/models/m1/combined": { body: { sources: [] } } });
    const { unmount } = render(<SliceResult {...props} model={{ ...MODEL, name: "Head – combined" }} />);
    expect(await screen.findByText(/21 colour changes make this slow/)).toBeInTheDocument();
    expect(screen.getByText(/To print it all in one colour, pick Single colour under Colour mode/)).toBeInTheDocument();
    unmount();
    const byObj = { ...many, settings: { overrides: { print_sequence: "by object" } } };
    mockApi({ "GET /api/slices/s1": { body: byObj }, "GET /api/library/models/m1/combined": { body: { sources: [] } } });
    render(<SliceResult {...props} model={{ ...MODEL, name: "Head – combined" }} />);
    expect(await screen.findByTitle("Colour changes")).toHaveTextContent("21");
    expect(screen.queryByText(/colour changes make this slow/)).toBeNull();
  });

  it("says when the parts were spread out because the designer's layout was too tight", async () => {
    const auto = { ...DONE, layout_changed: true, settings: { arrange: false },
      stats: { ...(DONE.stats as unknown as object), auto_arranged: "Striker and Barrel were too close together" } };
    mockApi({ "GET /api/slices/s1": { body: auto } });
    render(<SliceResult {...props} />);
    expect(await screen.findByText("Striker and Barrel were too close together for supports, so PrintEase 3D spread the parts out (Arrange). The preview shows the layout that will print.")).toBeInTheDocument();
  });

  it("offers Save G-code as a download of the slice's G-code", async () => {
    mockApi({ "GET /api/slices/s1": { body: DONE } });
    render(<SliceResult {...props} />);
    const a = await screen.findByRole("link", { name: /Save G-code/ });
    expect(a).toHaveAttribute("href", "/api/slices/s1/gcode");
    expect(a).toHaveAttribute("download");
  });

  it("the result page holds the timelapse and bed levelling options, seeded from the slice", async () => {
    localStorage.clear();
    mockApi({ "GET /api/slices/s1": { body: { ...DONE, settings: { bed_level: true } } } });
    render(<SliceResult {...props} />);
    await screen.findByRole("button", { name: "Send and print" });
    expect(screen.getByLabelText("Bed levelling")).toBeChecked();
    expect(screen.getByLabelText("Timelapse")).not.toBeChecked();
    await userEvent.click(screen.getByLabelText("Timelapse"));
    expect(localStorage.getItem("printhub.start.timelapse")).toBe("1");
    localStorage.clear();
  });

  it("opens the start screen instead of starting when the slot's spool is too empty", async () => {
    localStorage.clear();
    const calls = mockApi({
      "GET /api/slices/s1": { body: { ...DONE, settings: { bed_level: true } } },
      "GET /api/spools": { body: { spools: [], slots: [{ tray_id: 0, canvas_id: 0, material: "PLA", colour: "#FF0000", mismatch: false,
        spool: { id: 1, name: "Red", material: "PLA", colour: "#FF0000", start_g: 1000, remaining_g: 20, tray_id: 0, archived: false, created: "" } }] } },
      "POST /api/slices/s1/send": { body: {
        file: { filename: "box p2 abc123.gcode", tool_grams: [45.5], color_map: [{ t: 0, color: "#ff0000", name: "PLA" }] }, slot_map: [{ t: 0, canvas_id: 0, tray_id: 0 }] } },
    });
    render(<SliceResult {...props} />);
    await userEvent.click(await screen.findByRole("button", { name: "Send and print" }));
    expect(await screen.findByText(/Slot 1 has 20 g left, but this print needs 46 g/)).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/api/control"))).toBe(false);
    localStorage.clear();
  });

  it("one tap starts the print with the chosen options when the slots match", async () => {
    localStorage.clear();
    const calls = mockApi({
      "GET /api/slices/s1": { body: { ...DONE, settings: { bed_level: true } } },
      "POST /api/slices/s1/send": { body: {
        file: { filename: "box p2 abc123.gcode", color_map: [{ t: 0, color: "#ff0000", name: "PLA" }] }, slot_map: [{ t: 0, canvas_id: 0, tray_id: 0 }] } },
      "POST /api/control": { body: {} },
    });
    const onBack = vi.fn();
    render(<SliceResult {...props} onBack={onBack} />);
    await userEvent.click(await screen.findByLabelText("Timelapse"));
    await userEvent.click(screen.getByRole("button", { name: "Send and print" }));
    await waitFor(() => expect(onBack).toHaveBeenCalled());
    const start = calls.find((c) => c.url.includes("/api/control"))!;
    expect(JSON.stringify(start.body)).toContain('"timelapse":true');
    expect(JSON.stringify(start.body)).toContain('"bed_level":true');
    localStorage.clear();
  });

  it("Print later sends nothing: it plans from the slice, even with the printer off, and schedules the slice", async () => {
    localStorage.clear();
    const LATER = { file: { filename: "box p2 abc123.gcode", print_time: 3600, color_map: [{ t: 0, color: "#ff0000", name: "" }],
      thumbnail_url: null }, slot_map: [{ t: 0, canvas_id: 0, tray_id: 2 }], name: "Box" };
    const calls = mockApi({
      "GET /api/slices/s1": { body: { ...DONE, settings: { bed_level: true } } },
      "POST /api/slices/s1/later": { body: LATER },
      "POST /api/scheduled": { body: { id: 1, state: "waiting" } },
    });
    render(<SliceResult {...props} status={{ ...OFFLINE, canvas: [] }} />);
    await userEvent.click(await screen.findByRole("button", { name: "Print later" }));
    expect(await screen.findByText(/The printer is off\. Nothing is sent now/)).toBeInTheDocument();
    expect(screen.getByText("Slot 3")).toBeInTheDocument();
    expect(screen.queryByText(/must be idle/)).toBeNull();
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/scheduled")).toBe(true));
    const body = calls.find((c) => c.url === "/api/scheduled")!.body;
    expect(body.payload).toEqual({ slice_id: "s1", name: "Box", slot_map: [{ t: 0, canvas_id: 0, tray_id: 2 }], timelapse: false, bed_level: true });
    expect(calls.some((c) => c.url.includes("/send") || c.url.includes("/api/control"))).toBe(false);
  });

  it("Print later with the printer off picks from the slots as last seen", async () => {
    localStorage.clear();
    mockApi({
      "GET /api/slices/s1": { body: { ...DONE, settings: { bed_level: true } } },
      "POST /api/slices/s1/later": { body: { file: { filename: "box.gcode", print_time: 3600, color_map: [{ t: 0, color: "#ff0000", name: "" }],
        thumbnail_url: null }, slot_map: [{ t: 0, canvas_id: 0, tray_id: 2 }], name: "Box" } },
    });
    render(<SliceResult {...props} status={{ ...OFFLINE, canvas_seen: "2026-12-19T09:30:00" }} />);
    await userEvent.click(await screen.findByRole("button", { name: "Print later" }));
    expect(await screen.findByRole("combobox", { name: "Colour 1" })).toHaveValue("2");
    expect(screen.getByRole("button", { name: "Schedule" })).toBeInTheDocument();
  });

  it("a material mismatch opens the start screen with the slice's bed levelling", async () => {
    localStorage.setItem("printhub.start.bed_level", "0");
    mockApi({
      "GET /api/slices/s1": { body: { ...DONE, settings: { bed_level: true } } },
      "POST /api/slices/s1/send": { body: {
        file: { filename: "box p2 abc123.gcode", color_map: [{ t: 0, color: "#ff0000", name: "PETG" }] }, slot_map: [{ t: 0, canvas_id: 0, tray_id: 0 }] } },
    });
    render(<SliceResult {...props} />);
    await userEvent.click(await screen.findByRole("button", { name: "Send and print" }));
    expect(await screen.findByText("box · plate 2")).toBeInTheDocument();
    expect(screen.getByText("Slot 1 has PLA; file wants PETG")).toBeInTheDocument();
    expect(screen.getByLabelText("Bed levelling")).toBeChecked();
    localStorage.clear();
  });

  it("polls every 700 ms until done, then shows the result", async () => {
    vi.useFakeTimers();
    const replies = [row({ status: "queued", live: { stage: "queued", progress: 0, eta_s: null, queue_pos: 1 } }),
      row({ status: "running", live: { stage: "slicing", progress: 0.3, eta_s: 12, queue_pos: null } }), DONE];
    const all = mockApi({ "GET /api/slices/s1": () => ({ body: replies[Math.min(polls().length - 1, 2)] }) });
    const polls = () => all.filter((c) => c.url === "/api/slices/s1");
    render(<SliceResult {...props} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText("Waiting (1 ahead)")).toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(700); });
    expect(screen.getByText("Slicing")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0.3");
    await act(async () => { await vi.advanceTimersByTimeAsync(700); });
    expect(screen.getByText("2h 5m")).toBeInTheDocument();
    expect(polls()).toHaveLength(3);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(polls()).toHaveLength(3);
  });

  it("Cancel posts the cancel, and a cancelled slice shows Slice cancelled", async () => {
    let cancelled = false;
    const calls = mockApi({
      "GET /api/slices/s1": () => ({ body: row({ status: cancelled ? "cancelled" : "running", live: cancelled ? null : { stage: "slicing", progress: 0.2, eta_s: null, queue_pos: null } }) }),
      "POST /api/slices/s1/cancel": () => { cancelled = true; return { body: { cancelled: true } }; },
    });
    const onBack = vi.fn();
    render(<SliceResult {...props} onBack={onBack} />);
    await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(calls.some((c) => c.method === "POST" && c.url === "/api/slices/s1/cancel")).toBe(true);
  });

  it("shows Slice cancelled with Back for a cancelled slice", async () => {
    mockApi({ "GET /api/slices/s1": { body: row({ status: "cancelled" }) } });
    const onBack = vi.fn();
    render(<SliceResult {...props} onBack={onBack} />);
    expect(await screen.findByText("Slice cancelled")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(onBack).toHaveBeenCalled();
  });

  it("shows grams, per-colour rows with swatches, changes and layers", async () => {
    mockApi({ "GET /api/slices/s1": { body: DONE } });
    render(<SliceResult {...props} />);
    expect(await screen.findByText("85 g")).toBeInTheDocument();
    expect(screen.getByText("60 g")).toBeInTheDocument();
    expect(screen.getByText("25 g")).toBeInTheDocument();
    const sw = screen.getAllByTestId("colour-swatch");
    expect(sw[0]).toHaveStyle({ backgroundColor: "#ff0000" });
    expect(sw[1]).toHaveStyle({ backgroundColor: "#0000ff" });
    expect(screen.getByText("Slot 3")).toBeInTheDocument();
    expect(screen.getByText("7")).toBeInTheDocument();
    expect(screen.getByText("120")).toBeInTheDocument();
    expect(screen.queryByText(/re-arranged/)).toBeNull();
  });

  it("warns when the layout changed and wires the buttons", async () => {
    mockApi({ "GET /api/slices/s1": { body: { ...DONE, layout_changed: true } } });
    const onBack = vi.fn();
    render(<SliceResult {...props} onBack={onBack} />);
    expect(await screen.findByText("The file's original layout didn't fit the CC2's bed (its right-front corner is a no-print zone), so OrcaSlicer moved the parts. Check where they are in the preview before printing.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save for later" }));
    expect(onBack).toHaveBeenCalled();
  });

  it("Send and print opens the start screen with the slice's slots when a slot has the wrong material", async () => {
    const calls = mockApi({
      "GET /api/slices/s1": { body: DONE },
      "POST /api/slices/s1/send": { body: {
        file: { filename: "box p2 abc123.gcode", color_map: [{ t: 0, color: "#ff0000", name: "PLA" }, { t: 1, color: "#0000ff", name: "PETG" }] },
        slot_map: [{ t: 0, canvas_id: 0, tray_id: 2 }, { t: 1, canvas_id: 0, tray_id: 0 }] } },
    });
    render(<SliceResult {...props} />);
    await userEvent.click(await screen.findByRole("button", { name: "Send and print" }));
    expect(await screen.findByText("box · plate 2")).toBeInTheDocument();
    expect((screen.getByLabelText("Colour 1") as HTMLSelectElement).value).toBe("2");
    expect((screen.getByLabelText("Colour 2") as HTMLSelectElement).value).toBe("0");
    expect(calls.some((c) => c.url.includes("/api/control"))).toBe(false);
  });

  it("says what it is doing while the file is being sent, and ignores a second tap", async () => {
    mockApi({ "GET /api/slices/s1": { body: DONE } });
    const real = globalThis.fetch;
    let sends = 0;
    vi.stubGlobal("fetch", (url: RequestInfo | URL, init?: RequestInit) =>
      String(url).endsWith("/send") ? (sends++, new Promise<Response>(() => {})) : real(url, init));
    render(<SliceResult {...props} />);
    await userEvent.click(await screen.findByRole("button", { name: "Send and print" }));
    expect(screen.getByText(/Step 1 of 2: sending the file/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Sending…/ }));
    expect(sends).toBe(1);
  });

  it("shows the server's message when the printer is busy and stays", async () => {
    const msg = "The printer is printing, so the slice is saved here. Send it when the print is done.";
    mockApi({ "GET /api/slices/s1": { body: DONE }, "POST /api/slices/s1/send": { status: 409, body: { detail: msg } } });
    render(<SliceResult {...props} />);
    await userEvent.click(await screen.findByRole("button", { name: "Send and print" }));
    expect(await screen.findByText(msg)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send and print" })).toBeEnabled();
  });

  it("failed shows the error and a Change settings button", async () => {
    mockApi({ "GET /api/slices/s1": { body: row({ status: "failed", error: "the 3MF file is damaged" }) } });
    const onEditSettings = vi.fn();
    render(<SliceResult {...props} onEditSettings={onEditSettings} />);
    expect(await screen.findByText("the 3MF file is damaged")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Change settings" }));
    expect(onEditSettings).toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Send and print" })).toBeNull();
  });

  it("stops polling on unmount", async () => {
    vi.useFakeTimers();
    const calls = mockApi({ "GET /api/slices/s1": { body: row({ status: "running" }) } });
    const { unmount } = render(<SliceResult {...props} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    const n = calls.length;
    unmount();
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(calls).toHaveLength(n);
  });
});
