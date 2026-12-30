import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Maintenance, MaintenanceBanner } from "./Maintenance";
import { mockApi } from "../testing";

const task = (id: number, name: string, since_h: number, interval_h: number, builtin = true) =>
  ({ id, name, interval_h, since_h, due: since_h >= interval_h, done_on: "", builtin });
const LIST = { hours: 120, tasks: [task(1, "Clean nozzle and wiper", 55, 50), task(2, "Check belt tension", 20, 200), task(9, "Dry box", 3, 24, false)] };

describe("Maintenance", () => {
  it("lists tasks with a Due badge, and Done posts then reloads", async () => {
    const calls = mockApi({ "GET /api/maintenance": { body: LIST }, "POST /api/maintenance/1/done": { body: task(1, "Clean nozzle and wiper", 0, 50) } });
    render(<Maintenance />);
    const nozzle = (await screen.findByText("Clean nozzle and wiper")).closest("li")!;
    expect(within(nozzle).getByText("Due")).toBeInTheDocument();
    expect(within(nozzle).getByText("55 / 50 h")).toBeInTheDocument();
    const belt = screen.getByText("Check belt tension").closest("li")!;
    expect(within(belt).queryByText("Due")).toBeNull();
    await userEvent.click(within(nozzle).getByRole("button", { name: "Done: Clean nozzle and wiper" }));
    await waitFor(() => expect(calls.filter((c) => c.url === "/api/maintenance" && c.method === "GET")).toHaveLength(2));
  });

  it("only own tasks can be deleted; adding and editing send the right body", async () => {
    const calls = mockApi({ "GET /api/maintenance": { body: LIST }, "POST /api/maintenance": { body: task(10, "Oil", 0, 30, false) },
      "PATCH /api/maintenance/2": { body: task(2, "Check belt tension", 20, 150) }, "DELETE /api/maintenance/9": { body: { ok: true } } });
    render(<Maintenance />);
    await screen.findByText("Dry box");
    expect(screen.queryByRole("button", { name: "Delete Check belt tension" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Delete Dry box" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));

    await userEvent.click(screen.getByRole("button", { name: "Edit Check belt tension" }));
    const every = screen.getByLabelText("Every (hours)");
    await userEvent.clear(every);
    await userEvent.type(every, "150");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ name: "Check belt tension", interval_h: 150 }));

    await userEvent.click(screen.getByRole("button", { name: "Add task" }));
    await userEvent.type(screen.getByLabelText("Task"), "Oil");
    await userEvent.type(screen.getByLabelText("Every (hours)"), "30");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST" && c.url === "/api/maintenance")?.body).toEqual({ name: "Oil", interval_h: 30 }));
  });
});

describe("MaintenanceBanner", () => {
  it("names due tasks while idle and hides while printing", async () => {
    mockApi({ "GET /api/maintenance": { body: LIST } });
    const { rerender } = render(<MaintenanceBanner idle />);
    const link = await screen.findByRole("link", { name: /Maintenance due: Clean nozzle and wiper/ });
    expect(link).toHaveAttribute("href", "#maintenance");
    rerender(<MaintenanceBanner idle={false} />);
    expect(screen.queryByRole("link", { name: /Maintenance due/ })).toBeNull();
  });
});
