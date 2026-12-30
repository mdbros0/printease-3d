import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ScheduledCard } from "./Scheduled";
import { nextAt, planTimes } from "../scheduled";
import { StartConfirm } from "../screens/StartConfirm";
import { mockApi } from "../testing";
import { IDLE } from "../fixtures";

const FILE = { filename: "chota.gcode", print_time: 4 * 3600, color_map: [{ t: 0, color: IDLE.canvas[0].color, name: "PLA" }] };

describe("plan times", () => {
  it("picks the next occurrence of a clock time and works back from a finish time", () => {
    const now = new Date(2030, 0, 1, 22, 0);
    expect(nextAt("23:30", now)).toEqual(new Date(2030, 0, 1, 23, 30));
    expect(nextAt("08:00", now)).toEqual(new Date(2030, 0, 2, 8, 0));
    const p = planTimes("finish", "08:00", 4 * 3600, now);
    expect(p.start).toEqual(new Date(2030, 0, 2, 3, 50));
    expect(p.finish).toEqual(new Date(2030, 0, 2, 8, 0));
    expect(planTimes("start", "23:00", 3600, now).finish).toEqual(new Date(2030, 0, 2, 0, 10));
  });
});

describe("StartConfirm later", () => {
  it("schedules only after the bed is confirmed clear", async () => {
    // noon: "finish by 08:00" is then tomorrow morning with 4 h to spare, whatever time the tests run
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 0, 1, 12, 0));
    onTestFinished(() => { vi.useRealTimers(); });
    const calls = mockApi({ "GET /api/spools": { body: { spools: [], slots: [] } }, "POST /api/scheduled": { body: { id: 1, state: "waiting" } } });
    const closed: boolean[] = [];
    render(<StartConfirm file={FILE} status={IDLE} onClose={(s) => closed.push(s)} />);
    await userEvent.click(screen.getByRole("radio", { name: "Later" }));
    await userEvent.click(screen.getByRole("radio", { name: "Finish by" }));
    const time = screen.getByLabelText("Time");
    await userEvent.clear(time);
    await userEvent.type(time, "08:00");
    const go = screen.getByRole("button", { name: "Schedule" });
    expect(go).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "The bed is clear and will stay clear until then" }));
    await userEvent.click(go);
    await waitFor(() => expect(closed).toEqual([true]));
    const body = calls.find((c) => c.url === "/api/scheduled")!.body as Record<string, unknown>;
    expect(body.bed_clear).toBe(true);
    expect(body.duration_s).toBe(4 * 3600);
    expect(typeof body.finish_at).toBe("string");
    expect(body.payload).toMatchObject({ filename: "chota.gcode", slot_map: [{ t: 0, canvas_id: IDLE.canvas[0].canvas_id, tray_id: IDLE.canvas[0].tray_id }] });
  });
});

describe("ScheduledCard", () => {
  it("shows the waiting print with Cancel", async () => {
    const start = new Date(2030, 0, 2, 3, 10).toISOString();
    const calls = mockApi({ "GET /api/scheduled": { body: { waiting: { id: 4, payload: { filename: "chota.gcode" }, start_at: start, finish_at: null, state: "waiting", reason: "" }, recent: [] } },
      "DELETE /api/scheduled/4": { body: { id: 4, state: "cancelled" } } });
    render(<ScheduledCard />);
    expect(await screen.findByText(/chota starts at 3:10/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel scheduled print" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("names a Print later slice by its model, before it is on the printer", async () => {
    const start = new Date(2030, 0, 2, 3, 10).toISOString();
    mockApi({ "GET /api/scheduled": { body: { recent: [], waiting: { id: 5, payload: { slice_id: "s1", name: "Miles Morales" },
      start_at: start, finish_at: null, state: "waiting", reason: "" } } } });
    render(<ScheduledCard />);
    expect(await screen.findByText(/Miles Morales starts at 3:10/i)).toBeInTheDocument();
  });

  it("reloads when the printer's state changes, so a started job leaves the card", async () => {
    const start = new Date(2030, 0, 2, 3, 10).toISOString();
    const job = { id: 4, payload: { filename: "chota.gcode" }, start_at: start, finish_at: null, state: "waiting", reason: "" };
    let waiting: unknown = job;
    mockApi({ "GET /api/scheduled": () => ({ body: { waiting, recent: [] } }) });
    const { rerender } = render(<ScheduledCard printerState="idle" />);
    expect(await screen.findByText(/chota starts at/i)).toBeInTheDocument();
    waiting = null;
    rerender(<ScheduledCard printerState="printing" />);
    await waitFor(() => expect(screen.queryByText(/chota starts at/i)).toBeNull());
  });

  it("explains a scheduled print that didn't start", async () => {
    mockApi({ "GET /api/scheduled": { body: { waiting: null, recent: [{ id: 3, payload: { filename: "x.gcode" }, start_at: new Date().toISOString(), finish_at: null, state: "failed", reason: "the printer was printing at the start time" }] } } });
    render(<ScheduledCard />);
    expect(await screen.findByText(/didn't start: the printer was printing/)).toBeInTheDocument();
  });

  it("says a finish time is too soon instead of talking about 24 hours", async () => {
    mockApi({ "GET /api/spools": { body: { spools: [], slots: [] } } });
    render(<StartConfirm file={FILE} status={IDLE} onClose={() => {}} />);
    await userEvent.click(screen.getByRole("radio", { name: "Later" }));
    await userEvent.click(screen.getByRole("radio", { name: "Finish by" }));
    const soon = new Date(Date.now() + 3600 * 1000);
    const hhmm = `${String(soon.getHours()).padStart(2, "0")}:${String(soon.getMinutes()).padStart(2, "0")}`;
    const time = screen.getByLabelText("Time");
    await userEvent.clear(time);
    await userEvent.type(time, hhmm);
    expect(screen.getByText(/too soon.*4h 10m.*Start now/)).toBeInTheDocument();
    expect(screen.queryByText(/24 hours/)).toBeNull();
  });

  it("a job from Up next is scheduled with its queue id and closes as scheduled", async () => {
    const calls = mockApi({ "GET /api/spools": { body: { spools: [], slots: [] } }, "POST /api/scheduled": { body: { id: 1, state: "waiting" } } });
    const closed: unknown[][] = [];
    render(<StartConfirm file={FILE} status={IDLE} queueId={7} initialWhen="later" onClose={(...a) => closed.push(a)} />);
    await userEvent.click(screen.getByRole("checkbox", { name: "The bed is clear and will stay clear until then" }));
    await userEvent.click(screen.getByRole("button", { name: "Schedule" }));
    await waitFor(() => expect(closed).toEqual([[true, "scheduled"]]));
    expect((calls.find((c) => c.url === "/api/scheduled")!.body as { payload: { queue_id: number } }).payload.queue_id).toBe(7);
  });
});
