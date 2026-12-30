import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { UpNext } from "./UpNext";
import { mockApi } from "../testing";
import { IDLE, OFFLINE, PRINTING } from "../fixtures";

const entry = (id: number, label: string) => ({ id, position: id, slice_id: null, filename: `${label}.gcode`, slot_map: [{ t: 0, canvas_id: 0, tray_id: 1 }],
  timelapse: false, bed_level: true, label, added: "x", estimated_time: 3600, filament_g: 12.5, model_id: null, plate: null });
const DATA = { entries: [entry(1, "chota_2"), entry(2, "chota_3")], last_print: { id: 9, name: "chota_1", result: "completed", rated: false } };

describe("UpNext", () => {
  it("shows nothing when the queue is empty", async () => {
    const calls = mockApi({ "GET /api/queue": { body: { entries: [], last_print: null } } });
    const { container } = render(<UpNext status={IDLE} />);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container).toBeEmptyDOMElement();
  });

  it("starts collapsed: the next job and Start next stay visible, the list opens on tap and is remembered", async () => {
    localStorage.clear();
    mockApi({ "GET /api/queue": { body: DATA } });
    const { unmount } = render(<UpNext status={IDLE} />);
    const card = await screen.findByRole("region", { name: "Up next" });
    const toggle = within(card).getByRole("button", { name: /Up next/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveTextContent("chota_2");
    expect(within(card).getByText("+1 more")).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Start next" })).toBeEnabled();
    expect(within(card).queryByRole("button", { name: "Remove chota_2" })).toBeNull();
    await userEvent.click(toggle);
    expect(within(card).getByRole("button", { name: "Remove chota_2" })).toBeInTheDocument();
    unmount();
    render(<UpNext status={IDLE} />);
    expect(await screen.findByRole("button", { name: "Remove chota_2" })).toBeInTheDocument();
  });

  it("a single job has no reorder arrows", async () => {
    localStorage.setItem("printhub.upnext.open", "1");
    mockApi({ "GET /api/queue": { body: { ...DATA, entries: [entry(1, "chota_2")] } } });
    render(<UpNext status={IDLE} />);
    expect(await screen.findByRole("button", { name: "Remove chota_2" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Move chota_2 up" })).toBeNull();
  });

  it("lists entries, offers rating the last print, reorders and removes", async () => {
    localStorage.setItem("printhub.upnext.open", "1");
    const calls = mockApi({ "GET /api/queue": { body: DATA }, "PATCH /api/queue/2": { body: entry(2, "chota_3") }, "DELETE /api/queue/1": { body: { ok: true } } });
    render(<UpNext status={IDLE} />);
    const card = await screen.findByRole("region", { name: "Up next" });
    expect(within(card).getAllByText("chota_2").length).toBeGreaterThan(0);
    expect(within(card).getByRole("link", { name: "Rate chota_1" })).toHaveAttribute("href", "#library/history/9");
    await userEvent.click(within(card).getByRole("button", { name: "Move chota_3 up" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ position: 0 }));
    await userEvent.click(within(card).getByRole("button", { name: "Remove chota_2" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("Start next prepares the first entry and opens the start screen; never while printing", async () => {
    const calls = mockApi({ "GET /api/queue": { body: DATA },
      "POST /api/queue/1/prepare": { body: { file: { filename: "chota_2.gcode", color_map: [{ t: 0, color: "#ff0000", name: "PLA" }] },
        slot_map: [{ t: 0, canvas_id: 0, tray_id: 1 }], timelapse: false, bed_level: true, queue_id: 1 } } });
    const { rerender } = render(<UpNext status={PRINTING} />);
    const card = await screen.findByRole("region", { name: "Up next" });
    expect(within(card).getByRole("button", { name: "Start next" })).toBeDisabled();
    rerender(<UpNext status={IDLE} />);
    await userEvent.click(within(card).getByRole("button", { name: "Start next" }));
    expect(await screen.findByLabelText("Colour 1")).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/queue/1/prepare")).toBe(true);
  });
});

describe("UpNext with the printer off", () => {
  it("plans the next slice for later, with its own slots, and keeps it queued", async () => {
    const calls = mockApi({ "GET /api/queue": { body: { entries: [{ ...entry(1, "Head"), slice_id: "s1", filename: null }], last_print: null } },
      "POST /api/slices/s1/later": { body: { name: "Head", slot_map: [], file: { filename: "Head p1.gcode", print_time: 3600, color_map: [{ t: 0, color: "#ff0000", name: "PLA" }] } } },
      "POST /api/scheduled": { body: { id: 1 } } });
    render(<UpNext status={OFFLINE} />);
    await userEvent.click(await screen.findByRole("button", { name: "Print later" }));
    expect(await screen.findByLabelText("Colour 1")).toHaveValue("1");
    expect(screen.getByText("PLA")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(calls.find((c) => c.url === "/api/scheduled" && c.method === "POST")?.body.payload)
      .toMatchObject({ slice_id: "s1", queue_id: 1, slot_map: [{ t: 0, canvas_id: 0, tray_id: 1 }] }));
    expect(calls.some((c) => c.method === "DELETE" || c.url.endsWith("/prepare"))).toBe(false);
  });

  it("a file on the printer needs the printer on", async () => {
    mockApi({ "GET /api/queue": { body: DATA } });
    render(<UpNext status={OFFLINE} />);
    expect(await screen.findByRole("button", { name: "Start next" })).toBeDisabled();
    expect(screen.getByText("The printer is off. Turn it on to start this.")).toBeInTheDocument();
  });
});

describe("UpNext combine", () => {
  it("offers to combine queued plates of library models into one print", async () => {
    localStorage.setItem("printhub.upnext.open", "1");
    const sl = (id: number, plate: number) => ({ ...entry(id, `Head p${plate}`), slice_id: `s${id}`, filename: null, model_id: "h1", plate });
    const head = { id: "h1", name: "Head", source: "phone", source_url: null, ext: "3mf", created: "x", status: "ready", error: null,
      info: { kind: "bambu", app: "B", colours_known: true, filaments: [{ index: 1, colour: "#ffffff", type: "PLA" }],
        plates: [1, 2, 3].map((i) => ({ index: i, name: `Plate ${i}`, objects: [], colours: [1], missing_colours: [], thumbnail: null })) } };
    mockApi({ "GET /api/queue": { body: { entries: [sl(1, 2), sl(2, 3), entry(3, "loose")], last_print: null } },
      "GET /api/library/models/h1": { body: head }, "GET /api/library/presets": { body: { process: ["P"], default: "P" } },
      "GET /api/library/models/h1/defaults": { body: { process: "P" } } });
    render(<UpNext status={IDLE} />);
    await userEvent.click(await screen.findByRole("button", { name: "Combine 2 into one print" }));
    expect(await screen.findByRole("checkbox", { name: "Head · Plate 2" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Head · Plate 3" })).toBeChecked();
  });
});
