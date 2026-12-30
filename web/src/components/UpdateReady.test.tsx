import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi } from "../testing";
import { UpdateReady } from "./UpdateReady";

describe("UpdateReady", () => {
  beforeEach(() => localStorage.clear());

  it("says a new version is ready once, and leads to it", async () => {
    mockApi({ "POST /api/update/check": { body: { update: { version: "0.2.0", error: "" }, checked: 1 } } });
    const { unmount } = render(<UpdateReady hidden={false} />);
    await userEvent.click(await screen.findByRole("button", { name: "See" }));
    expect(location.hash).toBe("#settings");
    expect(screen.queryByText(/is ready/)).toBeNull();
    unmount();
    const calls = mockApi({ "POST /api/update/check": { body: { update: { version: "0.2.0", error: "" }, checked: 1 } } });
    render(<UpdateReady hidden={false} />);
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(screen.queryByText(/is ready/)).toBeNull();
  });
});
