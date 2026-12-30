import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { History } from "./History";
import { IDLE } from "../fixtures";
import { mockApi } from "../testing";

const status = { ...IDLE, canvas: [
  { canvas_id: 0, tray_id: 0, material: "PLA", name: "Red", color: "#ff0000", status: 1 },
  { canvas_id: 0, tray_id: 2, material: "PLA", name: "Blue", color: "#0000ff", status: 1 }] };
const row = (extra = {}) => ({ id: 1, slice_id: "s1", filename: "box.gcode", name: "Box", started: "2026-01-02T10:00:00",
  ended: "2026-01-02T11:30:00", result: "completed", progress: 100, slot_map: [], trays_seen: [], used_mm: 0, used_g: 12.3,
  grams: null, deduction: "none", snapshots: {}, timelapse: null, ...extra });
const ROWS = [
  row({ snapshots: { finished: "/api/history/1/snapshot/finished", first_layer_done: "/api/history/1/snapshot/first_layer_done" },
    timelapse: { name: "t.mp4", ready: true, url: "/api/timelapses/t.mp4" } }),
  row({ id: 2, name: "Cube", result: "cancelled", used_g: 3, deduction: "needs_confirm", snapshots: { first_layer_done: "/api/history/2/snapshot/first_layer_done" } }),
  row({ id: 3, name: "Vase", result: "printing", ended: null, used_g: 0 }),
  row({ id: 4, name: "Odd", result: "unknown", ended: null }),
];
const REPRINT = { file: { filename: "box.gcode", color_map: [{ t: 0, color: "#0000ff", name: "Blue" }] }, slot_map: [{ t: 0, canvas_id: 0, tray_id: 2 }] };

describe("History", () => {
  it.each([
    ["completed", 4680, "1h 18m", "1h 30m · 12m longer"], ["completed", 5380, "1h 30m", "1h 30m · as estimated"],
    ["cancelled", 9000, "2h 30m", "1h 30m"], ["completed", null, null, "1h 30m"],
  ])("a %s print with an estimate of %s s says how it compared", async (result, estimated_s, estimate, took) => {
    mockApi({ "GET /api/history": { body: [row({ result, estimated_s })] } });
    render(<History status={status} />);
    await userEvent.click(await screen.findByText("Box"));
    const sheet = screen.getByRole("dialog");
    expect(within(sheet).getByText("Took").nextSibling).toHaveTextContent(new RegExp(`^${took}$`));
    if (estimate) expect(within(sheet).getByText("Estimated").nextSibling).toHaveTextContent(estimate);
    else expect(within(sheet).queryByText("Estimated")).toBeNull();
  });

  it("renders rows with chips, grams, snapshot and timelapse link", async () => {
    mockApi({ "GET /api/history": { body: ROWS } });
    render(<History status={status} />);
    const items = await screen.findAllByRole("listitem");
    expect(items).toHaveLength(4);
    expect(within(items[0]).getByText("Box")).toBeInTheDocument();
    expect(within(items[0]).getByText("Done")).toBeInTheDocument();
    expect(within(items[0]).getByText("12.3 g")).toBeInTheDocument();
    expect(within(items[0]).getByText("1h 30m")).toBeInTheDocument();
    expect(within(items[0]).getByRole("img")).toHaveAttribute("src", "/api/history/1/snapshot/finished");
    expect(within(items[0]).getByRole("link", { name: /timelapse/i })).toHaveAttribute("href", "#timelapses");
    expect(within(items[1]).getByText("Cancelled")).toBeInTheDocument();
    expect(within(items[1]).getByRole("img")).toHaveAttribute("src", "/api/history/2/snapshot/first_layer_done");
    expect(within(items[1]).getByText("Needs your OK")).toBeInTheDocument();
    expect(within(items[2]).getByText("Printing")).toBeInTheDocument();
    expect(within(items[3]).getByText("Unknown")).toBeInTheDocument();
    expect(within(items[3]).queryByRole("link")).toBeNull();
  });

  it("falls back to the file thumbnail when there is no snapshot", async () => {
    mockApi({ "GET /api/history": { body: [row()] } });
    render(<History status={status} />);
    expect(await screen.findByRole("img")).toHaveAttribute("src", "/api/files/box.gcode/thumbnail");
  });

  it("reprint opens the start screen with the slot from the slot map", async () => {
    const calls = mockApi({ "GET /api/history": { body: [row()] }, "POST /api/history/1/reprint": { body: REPRINT } });
    render(<History status={status} />);
    await userEvent.click(await screen.findByRole("button", { name: "Reprint Box" }));
    expect(calls.some((c) => c.method === "POST" && c.url === "/api/history/1/reprint")).toBe(true);
    expect(await screen.findByRole("combobox")).toHaveValue("2");
    expect(screen.getByRole("option", { name: /Slot 3/ })).toBeInTheDocument();
  });

  it("shows the server message on 409", async () => {
    mockApi({ "GET /api/history": { body: [row()] }, "POST /api/history/1/reprint": { status: 409, body: { detail: "Printer is busy" } } });
    render(<History status={status} />);
    await userEvent.click(await screen.findByRole("button", { name: "Reprint Box" }));
    expect(await screen.findByText("Printer is busy")).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    mockApi({ "GET /api/history": { body: [] } });
    render(<History status={status} />);
    expect(await screen.findByText("No prints yet")).toBeInTheDocument();
  });

  it("Needs your OK opens the deduction sheet with the suggested split", async () => {
    const calls = mockApi({ "GET /api/history": { body: [row({ id: 2, name: "Cube", deduction: "needs_confirm", grams: { suggested: { "2": 9.5 } } })] },
      "POST /api/history/2/deduct": { body: {} } });
    render(<History status={status} />);
    await userEvent.click(await screen.findByRole("button", { name: "Needs your OK" }));
    expect(screen.getByLabelText("Slot 3 grams")).toHaveValue(9.5);
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(calls.find((c) => c.url === "/api/history/2/deduct")?.body).toEqual({ grams: { "2": 9.5 } }));
  });

  it("shows a rating chip, or Rate for an unrated finished print", async () => {
    mockApi({ "GET /api/history": { body: [row(), row({ id: 2, name: "Cube", outcome: { outcome: "good", tags: [], note: "", updated: "x" } }),
      row({ id: 3, name: "Vase", result: "printing", ended: null })] } });
    render(<History status={status} />);
    const items = await screen.findAllByRole("listitem");
    expect(within(items[0]).getByRole("button", { name: "Rate Box" })).toBeInTheDocument();
    expect(within(items[1]).getByText(/Good/)).toBeInTheDocument();
    expect(within(items[2]).queryByRole("button", { name: /^Rate/ })).toBeNull();
  });

  it("rates a print as a problem with tags and a note", async () => {
    const calls = mockApi({ "GET /api/history": { body: [row()] },
      "PUT /api/history/1/outcome": { body: { outcome: "problem", tags: ["stringing"], note: "hairy", updated: "x" } } });
    render(<History status={status} />);
    await userEvent.click(await screen.findByRole("button", { name: "Rate Box" }));
    const sheet = await screen.findByRole("dialog");
    expect(within(sheet).getByText("How did it go?")).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Problem" }));
    await userEvent.click(within(sheet).getByRole("button", { name: "Stringing" }));
    await userEvent.type(within(sheet).getByRole("textbox", { name: "Note" }), "hairy");
    await userEvent.click(within(sheet).getByRole("button", { name: "Save rating" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ outcome: "problem", tags: ["stringing"], note: "hairy" }));
  });

  it("Queue again adds the print's slice to Up next", async () => {
    const calls = mockApi({ "GET /api/history": { body: [row({ slot_map: [{ t: 0, canvas_id: 0, tray_id: 2 }] })] }, "POST /api/queue": { body: { id: 3 } } });
    render(<History status={status} />);
    await userEvent.click(await screen.findByRole("button", { name: "Rate Box" }));
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Queue again" }));
    await waitFor(() => expect(calls.find((c) => c.url === "/api/queue")?.body).toEqual({ slice_id: "s1", slot_map: [{ t: 0, canvas_id: 0, tray_id: 2 }] }));
  });

  it("does not offer a rating while the print is still running", async () => {    mockApi({ "GET /api/history": { body: [row({ result: "printing", ended: null })] } });
    render(<History status={status} />);
    await userEvent.click(await screen.findByText("Box"));
    expect(within(await screen.findByRole("dialog")).queryByText("How did it go?")).toBeNull();
  });

  it("shows what a print cost", async () => {
    mockApi({ "GET /api/history": { body: [row({ cost: { filament: 0.84, energy: 0, total: 0.84, estimate: true, currency: "$" } })] } });
    render(<History status={status} />);
    const item = (await screen.findAllByRole("listitem"))[0];
    expect(within(item).getByText("$0.84 est.")).toBeInTheDocument();
  });
});
