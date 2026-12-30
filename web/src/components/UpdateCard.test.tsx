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

  it("checks on request: up to date, a reason when it fails, then the update", async () => {
    const answers = [{ body: { update: null, checked: Date.now() / 1000 } }, { status: 502, body: { detail: "Could not reach GitHub." } },
      { body: { update: { version: "0.2.0", error: "" }, checked: Date.now() / 1000 } }];
    mockApi({ "GET /api/config": { body: { version: "0.1.8", update: null, checked: null, can_update: true } },
      "POST /api/update/check": () => answers.shift()! });
    render(<UpdateCard />);
    const button = await screen.findByRole("button", { name: "Check for updates" });
    expect(screen.getByRole("status")).toHaveTextContent("Not checked yet");
    await userEvent.click(button);
    expect(await screen.findByText("Up to date · just now")).toBeInTheDocument();
    await userEvent.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not reach GitHub.");
    await userEvent.click(button);
    expect(await screen.findByRole("button", { name: "Update now" })).toBeInTheDocument();
  });

  it("shows nothing in a copy that cannot update", async () => {
    const calls = mockApi({ "GET /api/config": { body: { version: "0.1.5", update: null } } });
    const { container } = render(<UpdateCard />);
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(container).toBeEmptyDOMElement();
  });
});
