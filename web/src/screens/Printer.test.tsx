import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Printer } from "./Printer";
import { IDLE, OFFLINE, PRINTING } from "../fixtures";
import { mockApi, setDesktop } from "../testing";

const CAPS = { max_nozzle_c: 300, max_bed_c: 110, max_jog_mm: 50 };
const PAUSED = { ...PRINTING, state: "paused" };
const EMOJI = /\p{Extended_Pictographic}/u;
afterEach(() => vi.unstubAllGlobals());

function show(status: typeof PRINTING | null, extra: Partial<Parameters<typeof Printer>[0]> = {}) {
  return render(<Printer status={status} reconnecting={false} caps={CAPS} onOpenFiles={() => {}} {...extra} />);
}

describe("Printer", () => {
  it("turns the printer on when it is off, if Home Assistant is connected", async () => {
    const calls = mockApi({ "POST /api/power": { body: { asked: true } } });
    const { rerender } = show(OFFLINE, { caps: { ...CAPS, power: true } });
    await userEvent.click(screen.getByRole("button", { name: "Turn printer on" }));
    expect(calls.find((c) => c.url === "/api/power")!.body).toEqual({ on: true });
    expect(screen.getByRole("button", { name: /Turning on/ })).toBeDisabled();
    rerender(<Printer status={IDLE} reconnecting={false} caps={{ ...CAPS, power: true }} onOpenFiles={() => {}} />);
    expect(screen.queryByRole("button", { name: /Turning on|Turn printer on/ })).toBeNull();
  });

  it("asks before turning off and shows why it was refused", async () => {
    const calls = mockApi({ "POST /api/power": { status: 409, body: { detail: "Not turned off: the nozzle is still 120 °C" } } });
    show(IDLE, { caps: { ...CAPS, power: true } });
    await userEvent.click(screen.getByRole("button", { name: "Turn printer off" }));
    expect(calls.some((c) => c.url === "/api/power")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Turn off" }));
    expect(await screen.findByText(/still 120 °C/)).toBeInTheDocument();
    expect(calls.find((c) => c.url === "/api/power")!.body).toEqual({ on: false });
  });

  it("has no power button while printing, or without Home Assistant", () => {
    mockApi();
    const { unmount } = show(PRINTING, { caps: { ...CAPS, power: true } });
    expect(screen.queryByRole("button", { name: /Turn printer/ })).toBeNull();
    unmount();
    show(OFFLINE);
    expect(screen.queryByRole("button", { name: /Turn printer/ })).toBeNull();
  });

  it("shows the running print", () => {
    mockApi();
    show(PRINTING);
    expect(screen.getByText(/Printing · Balanced/)).toBeInTheDocument();
    expect(screen.getByText("42%")).toBeInTheDocument();
    expect(screen.getByTitle("Layer")).toHaveTextContent("12 / 80");
    expect(screen.getByText("tag v2")).toBeInTheDocument();
    expect(screen.getByTitle("Time left")).toHaveTextContent("21m");
    const t = new Date(PRINTING.finish_at!).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    expect(screen.getByTitle("Done at")).toHaveTextContent(t);
    expect(screen.getByTestId("tile-nozzle")).toHaveTextContent("215/ 215 °C");
    expect(screen.getByTestId("tile-bed")).toHaveTextContent("55/ 55 °C");
    expect(screen.getByTestId("tile-chamber")).toHaveTextContent("31");
    expect(screen.getByTestId("tile-fans")).toHaveTextContent("Part 100%");
    expect(screen.getByAltText("Camera")).toHaveAttribute("src", "/api/camera/stream");
    expect(screen.getByAltText("Thumbnail")).toHaveAttribute("src", PRINTING.thumbnail_url);
  });

  it("pause asks first, then posts", async () => {
    const calls = mockApi();
    show(PRINTING);
    await userEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(calls.filter((c) => c.url.startsWith("/api/control"))).toEqual([]);
    await userEvent.click(screen.getByRole("button", { name: "Yes, pause" }));
    await waitFor(() => expect(calls.map((c) => c.url)).toContain("/api/control/pause"));
  });

  it("paused offers resume and still a hold to stop", () => {
    mockApi();
    show(PAUSED);
    expect(screen.getByRole("button", { name: "Resume" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /hold to stop/i })).toBeInTheDocument();
  });

  it("idle shows a ready card whose Print button opens Files", async () => {
    mockApi({ "GET /api/timelapses": { body: [] } });
    const open = vi.fn();
    show(IDLE, { onOpenFiles: open });
    expect(screen.getByText("Ready to print")).toBeInTheDocument();
    expect(screen.queryByText(/Layer/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Print" }));
    expect(open).toHaveBeenCalled();
  });

  it("idle shows the most recent print", async () => {
    mockApi({ "GET /api/timelapses": { body: [
      { name: "a.mp4", task_name: "old.gcode", begin_time: 100, end_time: 200, size: 0, duration: 0, ready: false },
      { name: "b.mp4", task_name: "soapdish_2_box.gcode", begin_time: 300, end_time: 400, size: 0, duration: 0, ready: false },
    ] } });
    show(IDLE);
    expect(await screen.findByText("soapdish_2_box.gcode")).toBeInTheDocument();
  });

  it("offline: banner and controls disabled", () => {
    mockApi();
    show(OFFLINE);
    expect(screen.getByRole("alert")).toHaveTextContent(/offline/i);
    expect(screen.getByRole("switch", { name: "Light" })).toBeDisabled();
  });

  it("offline shows the slots as last seen", () => {
    mockApi();
    show({ ...OFFLINE, canvas_seen: todayAt930() });
    expect(screen.getByText("Printer off: slots as last seen 9:30 AM, may have changed")).toBeInTheDocument();
    expect(screen.queryByText("Slots show when the printer is back online")).toBeNull();
  });

  it("offline with no CANVAS data shows placeholder slots, not an empty bar", () => {
    mockApi();
    show({ ...OFFLINE, canvas: [] });
    expect(screen.getByText("Slots show when the printer is back online")).toBeInTheDocument();
  });

  it("reconnecting and first load", () => {
    mockApi();
    const { unmount } = render(<Printer status={PRINTING} reconnecting={true} caps={CAPS} onOpenFiles={() => {}} />);
    expect(screen.getByRole("status")).toHaveTextContent(/reconnecting/i);
    unmount();
    show(null);
    expect(screen.getByText(/connecting to the printer/i)).toBeInTheDocument();
  });

  it("missing thumbnail becomes a placeholder", () => {
    mockApi();
    show(PRINTING);
    fireEvent.error(screen.getByAltText("Thumbnail"));
    expect(screen.getByTestId("thumb-placeholder")).toBeInTheDocument();
  });

  it("auto refill toggle shows the printer's state and sends the opposite", async () => {
    const calls = mockApi({ "GET /api/timelapses": { body: [] } });
    show({ ...IDLE, auto_refill: false });
    const sw = screen.getByRole("switch", { name: "Auto refill" });
    expect(sw).toHaveAttribute("aria-checked", "false");
    await userEvent.click(sw);
    await waitFor(() => expect(calls.find((c) => c.url === "/api/control/auto_refill")?.body.params).toEqual({ on: true }));
  });

  it("no auto refill row when the printer does not report it", () => {
    mockApi({ "GET /api/timelapses": { body: [] } });
    show(IDLE);
    expect(screen.queryByRole("switch", { name: "Auto refill" })).not.toBeInTheDocument();
  });

  it("CANVAS: four slots, active marked, colour names, empty slot has no Load", () => {
    mockApi({ "GET /api/timelapses": { body: [] } });
    const canvas = IDLE.canvas.map((s, i) => (i === 2 ? { ...s, status: 0 } : s));
    show({ ...IDLE, canvas });
    expect(screen.getAllByTestId("slot")).toHaveLength(4);
    expect(screen.getByTestId("slot-active")).toHaveTextContent("4");
    expect(screen.getByText("White")).toBeInTheDocument();
    expect(screen.getByText("Empty")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Load slot/ })).toHaveLength(2);
  });

  it("tapping the Nozzle tile opens the control sheet", async () => {
    mockApi();
    show(IDLE);
    await userEvent.click(screen.getByRole("button", { name: "Nozzle" }));
    expect(screen.getByRole("dialog", { name: "Printer controls" })).toBeInTheDocument();
    expect(screen.getByLabelText("Nozzle °C")).toBeInTheDocument();
  });

  it("uses no emoji", () => {
    mockApi();
    const { container } = show(PRINTING);
    expect(EMOJI.test(container.textContent ?? "")).toBe(false);
  });

  describe("desktop", () => {
    it("desktop shows the controls panel without tapping", () => {
      setDesktop(true);
      mockApi();
      show(PRINTING);
      const panel = screen.getByRole("region", { name: "Printer controls" });
      expect(panel).toBeInTheDocument();
      expect(screen.queryByTestId("tile-nozzle")).toBeNull();
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(screen.getByRole("button", { name: "Pause" })).toBeInTheDocument();
    });

    it("phone still shows tiles and opens the sheet", async () => {
      setDesktop(false);
      mockApi();
      show(PRINTING);
      expect(screen.queryByRole("region", { name: "Printer controls" })).toBeNull();
      await userEvent.click(screen.getByTestId("tile-nozzle"));
      expect(screen.getByRole("dialog", { name: "Printer controls" })).toBeInTheDocument();
    });

    it("the panel follows live fan and target changes", async () => {
      setDesktop(true);
      mockApi();
      const r = show(PRINTING);
      await userEvent.click(screen.getByRole("button", { name: "Fans" }));
      expect(screen.getByRole("slider", { name: "Part fan" })).toHaveValue("100");
      r.rerender(<Printer status={{ ...PRINTING, fans: { ...PRINTING.fans, fan: 40 }, nozzle_target: 230 }}
        reconnecting={false} caps={CAPS} onOpenFiles={() => {}} />);
      expect(screen.getByRole("slider", { name: "Part fan" })).toHaveValue("40");
      await userEvent.click(screen.getByRole("button", { name: "Temp & Motion" }));
      expect(screen.getByLabelText("Nozzle °C")).toHaveValue(230);
    });

    it("a fan slider released outside itself still sends and keeps following live values", async () => {
      setDesktop(true);
      const calls = mockApi();
      const r = show(PRINTING);
      await userEvent.click(screen.getByRole("button", { name: "Fans" }));
      const slider = screen.getByRole("slider", { name: "Part fan" });
      fireEvent.pointerDown(slider);
      fireEvent.change(slider, { target: { value: "60" } });
      fireEvent.pointerUp(window);   // mouse released off the slider
      await waitFor(() => expect(calls.find((c) => c.url === "/api/control/fans")?.body?.params).toEqual({ name: "fan", percent: 60 }));
      r.rerender(<Printer status={{ ...PRINTING, fans: { ...PRINTING.fans, fan: 30 } }}
        reconnecting={false} caps={CAPS} onOpenFiles={() => {}} />);
      expect(screen.getByRole("slider", { name: "Part fan" })).toHaveValue("30");
    });

    it("offline disables the panel's controls", () => {
      setDesktop(true);
      mockApi();
      show(OFFLINE);
      const panel = screen.getByRole("region", { name: "Printer controls" });
      expect(panel.querySelector("fieldset")).toBeDisabled();
    });
  });
});

describe("Printer slot prompt", () => {
  const sl = (tray_id: number, spool: unknown, mismatch = false) => ({ tray_id, canvas_id: 0, material: "PLA", colour: "#F72221", spool, mismatch });
  const spool = { id: 1, name: "S", material: "PLA", colour: "#FFFFFF", start_g: 1000, remaining_g: 500, tray_id: 0, archived: false, created: "x" };

  it("asks which spool when a slot changed", async () => {
    mockApi({ "GET /api/spools": { body: { spools: [spool], slots: [sl(0, spool), sl(1, spool, true), sl(2, null), sl(3, spool)] } } });
    show({ ...IDLE });
    expect(await screen.findByText("Slot 2 now has PLA Black. Which spool is it?")).toBeInTheDocument();
  });

  it("asks when a loaded slot has no spool, and opens the sheet", async () => {
    mockApi({ "GET /api/spools": { body: { spools: [spool], slots: [sl(0, spool), sl(1, spool), sl(2, null), sl(3, spool)] } } });
    show({ ...IDLE });
    await userEvent.click(await screen.findByText("Slot 3 now has PLA Red. Which spool is it?"));
    expect(screen.getByRole("dialog", { name: "Which spool is in slot 3?" })).toBeInTheDocument();
  });

  it("no banner when every loaded slot has a matching spool", async () => {
    mockApi({ "GET /api/spools": { body: { spools: [spool], slots: [0, 1, 2, 3].map((n) => sl(n, spool)) } } });
    show({ ...IDLE });
    await screen.findAllByTestId("slot");
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText(/Which spool is it/)).toBeNull();
  });
});

describe("Printer slot prompt dismissal", () => {
  const sl = (tray_id: number, spool: unknown, mismatch = false) => ({ tray_id, canvas_id: 0, material: "PLA", colour: "#F72221", spool, mismatch });
  const spool = { id: 1, name: "S", material: "PLA", colour: "#FFFFFF", start_g: 1000, remaining_g: 500, tray_id: 0, archived: false, created: "x" };
  beforeEach(() => sessionStorage.clear());

  it("no banner for unspooled slots when no spool exists at all", async () => {
    mockApi({ "GET /api/spools": { body: { spools: [], slots: [0, 1, 2, 3].map((n) => sl(n, null)) } } });
    show({ ...IDLE });
    await screen.findAllByTestId("slot");
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText(/Which spool is it/)).toBeNull();
  });

  it("Not now dismisses for the session; a real change re-prompts", async () => {
    const body = { spools: [spool], slots: [sl(0, spool), sl(1, spool, true), sl(2, spool), sl(3, spool)] };
    mockApi({ "GET /api/spools": { body } });
    const { unmount } = show({ ...IDLE });
    await screen.findByText("Slot 2 now has PLA Black. Which spool is it?");
    await userEvent.click(screen.getByRole("button", { name: "Not now for slot 2" }));
    expect(screen.queryByText(/Which spool is it/)).toBeNull();
    unmount();
    mockApi({ "GET /api/spools": { body } });
    show({ ...IDLE });
    await screen.findAllByTestId("slot");
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText(/Which spool is it/)).toBeNull();
    unmount();
    mockApi({ "GET /api/spools": { body } });
    const changed = { ...IDLE, canvas: IDLE.canvas.map((c) => (c.tray_id === 1 ? { ...c, color: "#0000FF" } : c)) };
    show(changed);
    expect(await screen.findByText("Slot 2 now has PLA Blue. Which spool is it?")).toBeInTheDocument();
  });

  it("choosing No spool tracked clears that slot's prompt", async () => {
    const calls = mockApi({ "GET /api/spools": { body: { spools: [spool], slots: [sl(0, spool), sl(1, spool), sl(2, null), sl(3, spool)] } },
      "POST /api/spools/1/assign": { body: {} } });
    show({ ...IDLE });
    await userEvent.click(await screen.findByText("Slot 3 now has PLA Red. Which spool is it?"));
    // slot 3 has no spool, so the option is offered from the slot's own sheet only when one is tracked; use slot 1 via Spools
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await userEvent.click(screen.getByRole("button", { name: "Choose spool for slot 1" }));
    await userEvent.click(screen.getByRole("button", { name: "No spool tracked" }));
    expect(calls.find((c) => c.url === "/api/spools/1/assign")?.body).toEqual({ tray_id: null });
    expect(JSON.parse(sessionStorage.getItem("spoolPromptDismissed")!)).toContain("n|0|PLA|#FFFFFF");
  });
});

/** local ISO time today at 9:30, as the server writes canvas_seen */
function todayAt930() { const d = new Date(); const p = (n: number) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T09:30:00`; }
