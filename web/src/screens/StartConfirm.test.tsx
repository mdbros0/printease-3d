import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { shortages, StartConfirm, type FileEntry } from "./StartConfirm";
import { IDLE, PRINTING } from "../fixtures";
import { mockApi } from "../testing";

const FILE: FileEntry = {
  filename: "tag.gcode", size: 1000, print_time: 1973, total_filament_used: 12.4,
  thumbnail_url: "/api/files/tag.gcode/thumbnail",
  color_map: [{ t: 0, color: "#FFFFFF", name: "PLA" }, { t: 1, color: "#0A0A0A", name: "PLA" }],
};

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("StartConfirm", () => {
  it("shows one row per tool, pre-filled, and starts with that map", async () => {
    const all = mockApi();
    const calls = { get 0() { return all.find((c) => c.method === "POST")!; } };
    const done = vi.fn();
    render(<StartConfirm file={FILE} status={IDLE} onClose={done} />);
    expect(screen.getByText("tag")).toBeInTheDocument();
    expect(screen.getByText(/33m/)).toBeInTheDocument();
    expect(screen.getByText(/12\.4 g/)).toBeInTheDocument();
    expect((screen.getByLabelText("Colour 1") as HTMLSelectElement).value).toBe("0");
    expect((screen.getByLabelText("Colour 2") as HTMLSelectElement).value).toBe("1");
    await userEvent.click(screen.getByRole("button", { name: "Start print" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(calls[0].url).toBe("/api/control/start");
    expect(calls[0].body.params).toEqual({
      filename: "tag.gcode", timelapse: false, bed_level: true,
      slot_map: [{ t: 0, canvas_id: 0, tray_id: 0 }, { t: 1, canvas_id: 0, tray_id: 1 }]});
    expect(calls[0].body.request_id).toBeTruthy();
  });

  it("shows grams left per mapped slot, amber when low", async () => {
    const sp = (tray: number, rem: number) => ({ id: tray + 1, name: "S", material: "PLA", colour: "#FFFFFF", start_g: 1000, remaining_g: rem,
      tray_id: tray, archived: false, created: "" });
    mockApi({ "GET /api/spools": { body: { spools: [], slots: [
      { tray_id: 0, canvas_id: 0, material: "PLA", colour: "#FFFFFF", spool: sp(0, 800), mismatch: false },
      { tray_id: 1, canvas_id: 0, material: "PLA", colour: "#0A0A0A", spool: sp(1, 90), mismatch: false }] } } });
    render(<StartConfirm file={FILE} status={IDLE} onClose={() => {}} />);
    expect(await screen.findByText("800 g left")).toBeInTheDocument();
    const low = screen.getByText("90 g left");
    expect(low.className).toMatch(/text-warn/);
    expect(screen.getAllByTestId("start-spool-bar")).toHaveLength(2);
    expect((screen.getByLabelText("Colour 1") as HTMLSelectElement).value).toBe("0");
  });

  it("warns when a slot's spool holds less than the print needs, adding up colours that share it, but still starts", async () => {
    const spool = (tray: number, rem: number) => ({ tray_id: tray, canvas_id: 0, material: "PLA", colour: "#FFFFFF", mismatch: false,
      spool: { id: tray + 1, name: "S", material: "PLA", colour: "#FFFFFF", start_g: 1000, remaining_g: rem, tray_id: tray, archived: false, created: "" } });
    mockApi({ "GET /api/spools": { body: { spools: [], slots: [spool(0, 100.9), spool(1, 500)] } } });
    render(<StartConfirm file={{ ...FILE, tool_grams: [60, 70.2] }} status={IDLE} onClose={() => {}} />);
    await screen.findByText("101 g left");
    expect(screen.queryByText(/may run out/)).toBeNull();   // 60 g from slot 1, 70.2 g from slot 2: both fine
    await userEvent.selectOptions(screen.getByLabelText("Colour 2"), "0");
    expect(screen.getByText("Slot 1 has 100 g left, but this print needs 131 g. It may run out before the end.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start print" })).toBeEnabled();
  });

  it("knows a one-colour file's need from its total, and says nothing when it can't know", () => {
    const slots = [{ tray_id: 0, spool: { remaining_g: 10 } }] as never;
    const one = [{ t: 0, color: "", name: "" }], two = [...one, { t: 1, color: "", name: "" }];
    expect(shortages({ ...FILE, total_filament_used: 12.4 }, one, { 0: 0 }, slots)).toHaveLength(1);
    expect(shortages({ ...FILE, total_filament_used: 12.4 }, two, { 0: 0, 1: 0 }, slots)).toEqual([]);
    expect(shortages({ ...FILE, tool_grams: [12] }, one, { 0: 0 }, undefined)).toEqual([]);
    expect(shortages({ ...FILE, tool_grams: [12] }, one, { 0: 3 }, slots)).toEqual([]);
  });

  it("shows the likely time once enough prints say how much longer they take", async () => {
    mockApi({ "GET /api/stats/extra": { body: { seconds: 600, prints: 10 } } });
    render(<StartConfirm file={{ filename: "a.gcode", print_time: 17820, color_map: [] }} status={IDLE} onClose={() => {}} />);
    expect(await screen.findByText(/^Likely 5h 7m · done ~/)).toBeInTheDocument();
  });

  it("shows no bar when a slot has no spool record", async () => {
    mockApi({ "GET /api/spools": { body: { spools: [], slots: [] } } });
    render(<StartConfirm file={FILE} status={IDLE} onClose={() => {}} />);
    await waitFor(() => expect(screen.queryByTestId("start-spool-bar")).toBeNull());
  });

  it("initialMap preselects its slots instead of the colour match", () => {
    render(<StartConfirm file={FILE} status={IDLE} initialMap={{ 0: 2, 1: 0 }} onClose={() => {}} />);
    expect((screen.getByLabelText("Colour 1") as HTMLSelectElement).value).toBe("2");
    expect((screen.getByLabelText("Colour 2") as HTMLSelectElement).value).toBe("0");
  });

  it("an empty initialMap keeps the colour preselection", () => {
    render(<StartConfirm file={FILE} status={IDLE} initialMap={{}} onClose={() => {}} />);
    expect((screen.getByLabelText("Colour 1") as HTMLSelectElement).value).toBe("0");
    expect((screen.getByLabelText("Colour 2") as HTMLSelectElement).value).toBe("1");
  });

  it("is disabled unless the printer is idle", () => {
    render(<StartConfirm file={FILE} status={PRINTING} onClose={() => {}} />);
    expect(screen.getByRole("button", { name: "Start print" })).toBeDisabled();
    expect(screen.getByText(/printer is printing/i)).toBeInTheDocument();
  });

  it("is disabled when a mapped slot is empty, and warns on material mismatch", async () => {
    const canvas = IDLE.canvas.map((s) => (s.tray_id === 1 ? { ...s, status: 0 } : s.tray_id === 0 ? { ...s, material: "PETG" } : s));
    render(<StartConfirm file={FILE} status={{ ...IDLE, canvas }} onClose={() => {}} />);
    await userEvent.selectOptions(screen.getByLabelText("Colour 2"), "1");
    expect(screen.getByRole("button", { name: "Start print" })).toBeDisabled();
    expect(screen.getByText(/slot 2 is empty/i)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Colour 1"), "0");
    expect(screen.getByText(/PETG.*file wants PLA|file wants PLA/i)).toBeInTheDocument();
  });

  it("remembers the timelapse and bed levelling choices", async () => {
    mockApi();
    const { unmount } = render(<StartConfirm file={FILE} status={IDLE} onClose={() => {}} />);
    await userEvent.click(screen.getByLabelText("Timelapse"));
    await userEvent.click(screen.getByLabelText("Bed levelling"));
    unmount();
    render(<StartConfirm file={FILE} status={IDLE} onClose={() => {}} />);
    expect(screen.getByLabelText("Timelapse")).toBeChecked();
    expect(screen.getByLabelText("Bed levelling")).not.toBeChecked();  // on by default, so one click turned it off
  });

  it("the slice's bed levelling wins over the remembered choice", () => {
    localStorage.setItem("printhub.start.bed_level", "0");
    const { unmount } = render(<StartConfirm file={FILE} status={IDLE} bedLevel={true} onClose={() => {}} />);
    expect(screen.getByLabelText("Bed levelling")).toBeChecked();
    unmount();
    localStorage.setItem("printhub.start.bed_level", "1");
    render(<StartConfirm file={FILE} status={IDLE} bedLevel={false} onClose={() => {}} />);
    expect(screen.getByLabelText("Bed levelling")).not.toBeChecked();
    localStorage.clear();
  });

  it("a file without a colour map still maps one tool", () => {
    render(<StartConfirm file={{ ...FILE, color_map: [] }} status={IDLE} onClose={() => {}} />);
    expect(screen.getByLabelText("Colour 1")).toBeInTheDocument();
    expect(screen.queryByLabelText("Colour 2")).not.toBeInTheDocument();
  });

  it("shows the printer's refusal", async () => {
    mockApi({ "POST /api/control/start": { status: 409, body: { detail: "start needs the printer idle; it is homing" } } });
    render(<StartConfirm file={FILE} status={IDLE} onClose={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Start print" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/homing/);
  });
});
