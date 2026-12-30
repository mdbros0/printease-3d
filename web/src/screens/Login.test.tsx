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

  it("explains the lockout", async () => {
    mockFetch(429, { detail: "too many attempts; try again in 5 minutes" });
    render(<Login onLoggedIn={() => {}} />);
    await userEvent.type(screen.getByLabelText("PIN"), "0000{enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(/try again/i);
  });
});
