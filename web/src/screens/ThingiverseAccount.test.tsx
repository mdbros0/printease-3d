import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi } from "../testing";
import { ThingiverseAccount } from "./ThingiverseAccount";

afterEach(() => vi.unstubAllGlobals());

it("saves a pasted token and can remove it", async () => {
  const calls = mockApi({ "GET /api/accounts/thingiverse": { body: { connected: false } }, "PUT /api/accounts/thingiverse": { body: { connected: true } },
    "DELETE /api/accounts/thingiverse": { body: { connected: false } } });
  render(<ThingiverseAccount />);
  await userEvent.type(await screen.findByLabelText("App Token"), " abc123 ");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await userEvent.click(await screen.findByRole("button", { name: "Remove token" }));
  expect(await screen.findByLabelText("App Token")).toHaveValue("");
  expect(calls.find((c) => c.method === "PUT")!.body).toEqual({ token: "abc123" });
});
