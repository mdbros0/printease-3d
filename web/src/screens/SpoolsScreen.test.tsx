import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SpoolsScreen } from "./SpoolsScreen";
import { mockApi } from "../testing";

afterEach(() => vi.unstubAllGlobals());

const sp = (extra = {}) => ({ id: 1, name: "Unveil White", material: "PLA", colour: "#FFFFFF", start_g: 1000,
  remaining_g: 420, tray_id: 0, archived: false, created: "2026-01-01", ...extra });
const DATA = { spools: [sp(), sp({ id: 2, name: "Old PETG", material: "PETG", colour: "#FF0000", remaining_g: 90, tray_id: null })],
  slots: [] };

describe("SpoolsScreen", () => {
  it("lists spools with grams, a bar, the slot and a low badge under 150 g", async () => {
    mockApi({ "GET /api/spools": { body: DATA } });
    render(<SpoolsScreen />);
    const items = await screen.findAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(within(items[0]).getByText("Unveil White")).toBeInTheDocument();
    expect(within(items[0]).getByText("420 / 1000 g")).toBeInTheDocument();
    expect(within(items[0]).getByText("Slot 1")).toBeInTheDocument();
    expect(within(items[0]).queryByText("Low")).toBeNull();
    expect(within(items[0]).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "42");
    expect(within(items[1]).getByText("Low")).toBeInTheDocument();
  });

  it("adds a spool", async () => {
    const calls = mockApi({ "GET /api/spools": { body: DATA }, "POST /api/spools": { body: sp({ id: 3 }) } });
    render(<SpoolsScreen />);
    await userEvent.click(await screen.findByRole("button", { name: "Add spool" }));
    await userEvent.type(screen.getByLabelText("Name"), "New PLA");
    await userEvent.clear(screen.getByLabelText("Start grams"));
    await userEvent.type(screen.getByLabelText("Start grams"), "800");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const post = calls.find((c) => c.method === "POST" && c.url === "/api/spools");
    expect(post?.body).toMatchObject({ name: "New PLA", material: "PLA", start_g: 800, remaining_g: 800 });
  });

  it("edits remaining grams and archives", async () => {
    const calls = mockApi({ "GET /api/spools": { body: DATA }, "PATCH /api/spools/1": { body: sp() } });
    render(<SpoolsScreen />);
    await userEvent.click(await screen.findByRole("button", { name: "Edit Unveil White" }));
    const rem = screen.getByLabelText("Remaining grams");
    await userEvent.clear(rem);
    await userEvent.type(rem, "300");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(calls.find((c) => c.method === "PATCH" && c.url === "/api/spools/1")?.body).toMatchObject({ remaining_g: 300 });
    await userEvent.click(screen.getByRole("button", { name: "Archive Unveil White" }));
    expect(calls.filter((c) => c.method === "PATCH").pop()?.body).toEqual({ archived: true });
  });
});
