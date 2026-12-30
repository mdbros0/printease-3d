import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Login } from "./Login";

function mockFetch(status: number, body: object = {}) {
  const f = vi.fn(async () => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", f);
  return f;
}

afterEach(() => vi.unstubAllGlobals());

describe("Login", () => {
  it("posts the PIN and reports success", async () => {
    const f = mockFetch(200, { ok: true });
    const done = vi.fn();
    render(<Login onLoggedIn={done} />);
    await userEvent.type(screen.getByLabelText("PIN"), "4826");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));
    await waitFor(() => expect(done).toHaveBeenCalled());
    const [url, init] = f.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/auth/login");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ pin: "4826" });
  });

  it("says when the PIN is wrong", async () => {
    mockFetch(401, { detail: "wrong PIN" });
    const done = vi.fn();
    render(<Login onLoggedIn={done} />);
    await userEvent.type(screen.getByLabelText("PIN"), "0000{enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(/wrong pin/i);
    expect(done).not.toHaveBeenCalled();
  });

  it("says the server is unreachable instead of 'Failed to fetch'", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    render(<Login onLoggedIn={() => {}} />);
    await userEvent.type(screen.getByLabelText("PIN"), "0000{enter}");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/can't reach printease 3d/i);
    expect(alert).toHaveTextContent(/tailscale/i);
  });

  it("can show the PIN while typing", async () => {
    render(<Login onLoggedIn={() => {}} />);
    const pin = screen.getByLabelText("PIN");
    await userEvent.type(pin, "4826");
    expect(pin).toHaveAttribute("type", "password");
    await userEvent.click(screen.getByRole("button", { name: "Show PIN" }));
    expect(pin).toHaveAttribute("type", "text");
    await userEvent.click(screen.getByRole("button", { name: "Hide PIN" }));
    expect(pin).toHaveAttribute("type", "password");
  });

  it("after a wrong PIN is ready for another try, and typing clears the message", async () => {
    mockFetch(401, { detail: "wrong PIN" });
    render(<Login onLoggedIn={() => {}} />);
    const pin = screen.getByLabelText("PIN");
    await userEvent.type(pin, "0000");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));
    await screen.findByRole("alert");
    await waitFor(() => expect(pin).toHaveFocus());
    expect(pin).toHaveValue("");
    await userEvent.type(pin, "4");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("explains the lockout", async () => {
    mockFetch(429, { detail: "too many attempts; try again in 5 minutes" });
    render(<Login onLoggedIn={() => {}} />);
    await userEvent.type(screen.getByLabelText("PIN"), "0000{enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(/try again/i);
  });
});
