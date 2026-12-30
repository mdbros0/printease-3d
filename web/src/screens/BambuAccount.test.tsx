import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BambuAccount } from "./BambuAccount";
import { mockApi } from "../testing";

const api = () => mockApi({
  "GET /api/accounts/bambu": { body: { connected: false } },
  "POST /api/accounts/bambu/login": (init) => ({ body: { status: JSON.parse(init.body as string).code ? "ok" : "code_needed" } }) });
const logins = (calls: ReturnType<typeof api>) => calls.filter((c) => c.url.includes("/login")).map((c) => c.body);

describe("BambuAccount", () => {
  it("signs in with only an e-mail and a code", async () => {
    const calls = api(), done = vi.fn();
    render(<BambuAccount onConnected={done} />);
    await userEvent.type(await screen.findByLabelText("Bambu e-mail"), "a@b.c");
    await userEvent.click(screen.getByRole("button", { name: "E-mail me a code" }));
    await userEvent.type(await screen.findByLabelText("Verification code"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByText(/Signed in/)).toBeInTheDocument();
    expect(done).toHaveBeenCalledTimes(1);
    expect(logins(calls)).toEqual([{ email: "a@b.c", password: "", code: "" }, { email: "a@b.c", password: "", code: "123456" }]);
  });

  it("still takes a password, and never sends it with the code", async () => {
    const calls = api();
    render(<BambuAccount />);
    await userEvent.type(await screen.findByLabelText("Bambu e-mail"), "a@b.c");
    await userEvent.click(screen.getByRole("button", { name: "Use my password instead" }));
    await userEvent.type(screen.getByLabelText("Bambu password"), "pw");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await userEvent.type(await screen.findByLabelText("Verification code"), "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByText(/Signed in/)).toBeInTheDocument();
    expect(logins(calls)[0]).toEqual({ email: "a@b.c", password: "pw", code: "" });
    expect(logins(calls)[1]).toEqual({ email: "a@b.c", password: "", code: "123456" });
  });
});
