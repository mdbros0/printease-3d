import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi } from "../testing";
import { UpdateCard } from "./UpdateCard";

describe("UpdateCard", () => {
  it("starts the update, and shows why it cannot", async () => {
    let busy = true;
    mockApi({ "GET /api/config": { body: { version: "0.1.5", update: { version: "0.2.0", error: "" } } },
      "POST /api/update": () => busy ? { status: 409, body: { detail: "The printer is busy. Update when it is done." } } : { body: { started: true } } });
    render(<UpdateCard />);
    await userEvent.click(await screen.findByRole("button", { name: "Update now" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("busy");
    busy = false;
    await userEvent.click(screen.getByRole("button", { name: "Update now" }));
    expect(await screen.findByRole("button", { name: "Updating…" })).toBeDisabled();
  });

  it("shows nothing without an update", async () => {
    const calls = mockApi({ "GET /api/config": { body: { version: "0.1.5", update: null } } });
    const { container } = render(<UpdateCard />);
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(container).toBeEmptyDOMElement();
  });
});
