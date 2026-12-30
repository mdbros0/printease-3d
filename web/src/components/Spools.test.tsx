import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Spools } from "./Spools";
import { PRINTING } from "../fixtures";
import { mockApi } from "../testing";

afterEach(() => vi.unstubAllGlobals());

const sp = (extra = {}) => ({ id: 1, name: "Unveil White", material: "PLA", colour: "#FFFFFF", start_g: 1000,
  remaining_g: 420, tray_id: 0, archived: false, created: "x", ...extra });
const slot = (tray_id: number, spool: ReturnType<typeof sp> | null = null) => ({ tray_id, canvas_id: 0, material: "PLA", colour: "#FFFFFF", spool, mismatch: false });
const IDLE_ST = { ...PRINTING, state: "idle", active_tray: null };

describe("Spools", () => {
  it("shows remaining grams per slot and a Low badge under 150 g", () => {
    mockApi();
    const data = { spools: [sp(), sp({ id: 2, remaining_g: 120, tray_id: 1 })],
      slots: [slot(0, sp()), slot(1, sp({ id: 2, remaining_g: 120, tray_id: 1 })), slot(2), slot(3)] };
    render(<Spools status={IDLE_ST} spools={data} />);
    const slots = screen.getAllByTestId("slot");
    expect(within(slots[0]).getByText("420 g")).toBeInTheDocument();
    expect(within(slots[0]).queryByText("Low")).toBeNull();
    expect(within(slots[1]).getByText("120 g")).toBeInTheDocument();
    expect(within(slots[1]).getByText("Low")).toBeInTheDocument();
  });

  it("tapping a slot lists matching-material spools first and assigns one", async () => {
    const calls = mockApi({ "POST /api/spools/2/assign": { body: {} } });
    const petg = sp({ id: 3, name: "Clear PETG", material: "PETG", tray_id: null });
    const pla = sp({ id: 2, name: "Spare PLA", tray_id: null });
    const data = { spools: [petg, pla], slots: [slot(0), slot(1), slot(2), slot(3)] };
    const changed = vi.fn();
    render(<Spools status={IDLE_ST} spools={data} onSpoolsChanged={changed} />);
    await userEvent.click(screen.getByRole("button", { name: "Choose spool for slot 1" }));
    expect(screen.getByRole("dialog", { name: "Which spool is in slot 1?" })).toBeInTheDocument();
    const opts = screen.getAllByRole("button", { name: /Use / });
    expect(opts[0]).toHaveAccessibleName("Use Spare PLA");
    expect(opts[1]).toHaveAccessibleName("Use Clear PETG");
    expect(screen.getByRole("button", { name: "New spool…" })).toBeInTheDocument();
    await userEvent.click(opts[0]);
    expect(calls.find((c) => c.url === "/api/spools/2/assign")?.body).toEqual({ tray_id: 0 });
    expect(changed).toHaveBeenCalled();
  });
});
