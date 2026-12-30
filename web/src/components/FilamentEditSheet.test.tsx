import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { FilamentEditSheet } from "./FilamentEditSheet";

const fields = [
  { id: "nozzle", label: "Nozzle temperature", unit: "°C", min: 170, max: 300, step: 5, warn: 260 },
  { id: "flow", label: "Flow ratio", unit: "", min: 0.8, max: 1.2, step: 0.01, warn: null },
  { id: "retract_len", label: "Retraction length", unit: "mm", min: 0, max: 6, step: 0.1, warn: null },
];
const data = (user: boolean, name = "Elegoo PLA @ECC2") => ({
  copy_name: "Elegoo PLA @ECC2 – My copy",
  name, user, stock: "Elegoo PLA @ECC2", fields, values: { nozzle: 255, flow: 0.98, retract_len: null }, stock_values: { nozzle: 255, flow: 0.98, retract_len: null },
});
const calls: { url: string; init?: RequestInit }[] = [];
function mock(user: boolean) {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const body = init?.method === "POST" ? data(true, "Elegoo PLA @ECC2 – My copy") : data(user);
    return new Response(JSON.stringify(body), { status: init?.method === "POST" ? 201 : 200, headers: { "content-type": "application/json" } });
  }));
}
afterEach(() => { vi.unstubAllGlobals(); calls.length = 0; });

describe("FilamentEditSheet", () => {
  it("saves a stock edit as a new copy and warns on a hot nozzle", async () => {
    mock(false);
    const onChanged = vi.fn();
    render(<FilamentEditSheet name="Elegoo PLA @ECC2" onClose={() => {}} onChanged={onChanged} />);
    await screen.findByText("255 °C");
    fireEvent.click(screen.getByLabelText("Increase Nozzle temperature"));
    expect(screen.getByText("260 °C")).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
    fireEvent.click(screen.getByLabelText("Increase Nozzle temperature"));
    expect(screen.getByRole("status").textContent).toContain("High nozzle temperature");
    expect(screen.getByText("Printer default")).toBeTruthy();
    fireEvent.click(screen.getByText("Save copy"));
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith("Elegoo PLA @ECC2 – My copy"));
    const post = calls.find((c) => c.init?.method === "POST")!;
    expect(JSON.parse(String(post.init!.body))).toEqual({ base: "Elegoo PLA @ECC2", name: "Elegoo PLA @ECC2 – My copy", values: { nozzle: 265 } });
  });

  it("offers rename, reset and a two-step delete for your own copy", async () => {
    mock(true);
    render(<FilamentEditSheet name="Mine" onClose={() => {}} onChanged={() => {}} />);
    await screen.findByText("Rename");
    expect((screen.getByText("Reset to stock") as HTMLButtonElement).disabled).toBe(true); // nothing differs from stock
    fireEvent.click(screen.getByText("Delete"));
    expect(screen.getByText("Delete for good")).toBeTruthy();
  });

  it("groups calibration values, sends a note and lists the dated history", async () => {
    const pa = { id: "pa", label: "Pressure advance", unit: "", min: 0, max: 0.2, step: 0.001, warn: null };
    const mine = { ...data(true, "Mine"), fields: [...fields, pa], values: { ...data(true).values, pa: 0.04 } };
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      const body = url.includes("/calibration") ? [{ id: 1, key: "pa", value: 0.04, note: "PA tower", on_date: "2026-12-10" }] : mine;
      return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    }));
    render(<FilamentEditSheet name="Mine" onClose={() => {}} onChanged={() => {}} />);
    const cal = await screen.findByRole("region", { name: "Calibration" });
    expect(cal.textContent).toContain("Pressure advance");
    expect(cal.textContent).toContain("0.040");
    expect(await screen.findByText(/Pressure advance 0\.04 · PA tower/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Increase Pressure advance"));
    fireEvent.change(screen.getByLabelText("Calibration note (optional)"), { target: { value: "PA tower 2" } });
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(calls.some((c) => c.init?.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.init?.method === "PUT")!;
    expect(JSON.parse(String(put.init!.body))).toEqual({ name: "Mine", values: { pa: 0.041 }, note: "PA tower 2" });
  });
});