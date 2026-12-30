import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Stats } from "./Stats";
import { mockApi } from "../testing";
import { sliceCost, formatCost } from "../stats";

const STATS = (extra = {}) => ({ range: "30d", prints: 12, completed: 10, cancelled: 2, hours: 31.5, grams: 1234.5, cost: 25.4,
  currency: "£", rated: 8, good: 6, by_filament: [{ material: "PLA", colour: "#000000", grams: 800, cost: 16 }],
  top_models: [{ name: "Chota", prints: 4 }], ...extra });
const SETTINGS = { currency: "£", fallback_per_kg: null, watts: null, kwh_price: null };

describe("Stats", () => {
  it("compares the slicer's times with the real ones, and leaves it out without any", async () => {
    mockApi({ "GET /api/stats?range=30d": { body: STATS({ timing: { prints: 3, estimated_s: 36000, actual_s: 38400, usual_diff_s: 600 } }) },
      "GET /api/stats?range=all": { body: STATS({ timing: null }) } });
    render(<Stats />);
    expect(await screen.findByText("10m longer")).toBeInTheDocument();
    expect(screen.getByText("10h")).toBeInTheDocument();
    expect(screen.getByText("10h 40m")).toBeInTheDocument();
    expect(screen.getByText(/From 3 finished prints/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    await waitFor(() => expect(screen.queryByText("Estimated vs actual")).toBeNull());
  });

  it("shows the totals and switches range", async () => {
    const calls = mockApi({ "GET /api/stats?range=30d": { body: STATS() }, "GET /api/stats?range=all": { body: STATS({ prints: 99 }) },
      "GET /api/stats/settings": { body: SETTINGS } });
    render(<Stats />);
    expect(await screen.findByText("12")).toBeInTheDocument();
    expect(screen.getByText("31h 30m")).toBeInTheDocument();
    expect(screen.getByText("1.23 kg")).toBeInTheDocument();
    expect(screen.getByText("£25.40")).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByText("Chota")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    expect(await screen.findByText("99")).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/stats?range=all")).toBe(true);
  });

  it("shows a dash when nothing has a cost, and saves cost settings", async () => {
    const calls = mockApi({ "GET /api/stats?range=30d": { body: STATS({ cost: null, rated: 0, good: 0 }) },
      "GET /api/stats/settings": { body: SETTINGS }, "PUT /api/stats/settings": { body: { ...SETTINGS, fallback_per_kg: 25 } } });
    render(<Stats />);
    const cost = await screen.findByText("Cost");
    expect(within(cost.parentElement!).getByText("—")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cost settings" }));
    const sheet = await screen.findByRole("dialog");
    await userEvent.type(within(sheet).getByLabelText("Fallback price per kg"), "25");
    await userEvent.click(within(sheet).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ currency: "£", fallback_per_kg: 25, watts: null, kwh_price: null }));
  });

  it("prices past prints after saving the settings and says how many", async () => {
    const calls = mockApi({ "GET /api/stats?range=30d": { body: STATS() }, "GET /api/stats/settings": { body: SETTINGS },
      "PUT /api/stats/settings": { body: SETTINGS }, "POST /api/stats/backfill": { body: { priced: 12, unpriced: 3 } } });
    render(<Stats />);
    await userEvent.click(await screen.findByRole("button", { name: "Cost settings" }));
    const sheet = await screen.findByRole("dialog");
    await userEvent.click(await within(sheet).findByRole("button", { name: "Price past prints" }));
    expect(await within(sheet).findByText(/Priced 12 past prints\. 3 have no price yet/)).toBeInTheDocument();
    const order = calls.filter((c) => c.method !== "GET").map((c) => `${c.method} ${c.url}`);
    expect(order).toEqual(["PUT /api/stats/settings", "POST /api/stats/backfill"]);
  });
});

describe("cost helpers", () => {
  const sp = (id: number, tray: number | null, price: number | null) => ({ id, name: "s", material: "PLA", colour: "#000000",
    start_g: 1000, remaining_g: 500, tray_id: tray, archived: false, created: "", price });
  it("costs a slice only when every used slot holds a priced spool", () => {
    expect(sliceCost([{ g: 50, tray: 0 }, { g: 0, tray: 3 }], [sp(1, 0, 20)])).toEqual({ low: 1, high: 1 });
    expect(sliceCost([{ g: 50, tray: 0 }, { g: 10, tray: 1 }], [sp(1, 0, 20)])).toBeNull();
    expect(sliceCost([{ g: 50, tray: 0 }], [sp(1, 0, null)])).toBeNull();
    // no slot picked yet: any loaded spool could print it
    const any = [{ g: 50, tray: undefined }];
    expect(sliceCost(any, [sp(1, 0, 20), sp(2, 1, 20)])).toEqual({ low: 1, high: 1 });
    expect(sliceCost(any, [sp(1, 0, 20), sp(2, 1, 30)])).toEqual({ low: 1, high: 1.5 });
    expect(sliceCost(any, [sp(1, 0, 20), sp(2, 1, null)])).toBeNull();
    expect(sliceCost(any, [])).toBeNull();
  });
  it("formats a cost", () => {
    expect(formatCost(0.8366, "$")).toBe("$0.84");
  });
});
