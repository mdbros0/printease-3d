import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Me } from "./Me";
import { mockApi } from "../testing";

describe("Me", () => {
  beforeEach(() => { localStorage.clear(); location.hash = "#me"; mockApi({ "GET /api/timelapses": { body: [] }, "GET /api/spools": { body: { spools: [] } }, "GET /api/maintenance": { body: { tasks: [] } } }); });

  it("opens on Printing and switches to Settings", async () => {
    render(<Me />);
    expect(screen.getByRole("tab", { name: "Printing" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { name: "Spools" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Notifications" })).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Settings" }));
    expect(screen.getByRole("heading", { name: "Notifications" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Spools" })).toBeNull();
    expect(localStorage.getItem("printhub.me.group")).toBe("settings");
  });

  it("each group keeps its own sections open or closed", async () => {
    render(<Me />);
    expect(screen.getByRole("button", { name: "Stats" })).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(screen.getByRole("tab", { name: "Settings" }));
    expect(screen.getByRole("button", { name: "Printer connection" })).toHaveAttribute("aria-expanded", "false");
  });

  it("a #settings link opens the Settings group", () => {
    location.hash = "#settings";
    render(<Me />);
    expect(screen.getByRole("tab", { name: "Settings" })).toHaveAttribute("aria-selected", "true");
  });

  it("sections fold away, remember it, and a link opens its section", async () => {
    render(<Me />);
    const maint = screen.getByRole("button", { name: "Maintenance" });
    expect(maint).toHaveAttribute("aria-expanded", "false");          // closed by default
    expect(screen.getByRole("button", { name: "Spools" })).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(maint);
    expect(maint).toHaveAttribute("aria-expanded", "true");
    expect(localStorage.getItem("printhub.me.open.maintenance")).toBe("1");
  });

  it("#timelapses opens Printing with Timelapses unfolded", () => {
    location.hash = "#timelapses";
    render(<Me />);
    expect(screen.getByRole("button", { name: "Timelapses" })).toHaveAttribute("aria-expanded", "true");
  });
});
