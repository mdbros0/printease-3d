import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LogoutButton, Settings, urlB64ToUint8Array } from "./Settings";
import { mockApi } from "../testing";

const KEY = "BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U";
const PREFS = { started: true, first_layer_done: true, paused: true, runout: true, error: true,
                finished: true, bed_cooled: true, offline: true };
const SUB_JSON = { endpoint: "https://fcm.googleapis.com/fcm/send/abc", keys: { p256dh: "P", auth: "A" } };

function fakePush({ permission = "granted", existing = false } = {}) {
  let current: any = existing ? { toJSON: () => SUB_JSON, unsubscribe: vi.fn(async () => true) } : null;
  const pushManager = {
    getSubscription: vi.fn(async () => current),
    subscribe: vi.fn(async (opts: any) => {
      current = { toJSON: () => SUB_JSON, unsubscribe: vi.fn(async () => { current = null; return true; }), opts };
      return current;
    }),
  };
  vi.stubGlobal("Notification", { permission: "default", requestPermission: vi.fn(async () => permission) });
  vi.stubGlobal("PushManager", function PushManager() {});
  Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: { ready: Promise.resolve({ pushManager }) } });
  return pushManager;
}

afterEach(() => {
  vi.unstubAllGlobals();
  delete (navigator as any).serviceWorker;
});

describe("Settings", () => {
  it("subscribes with the server's VAPID key and sends the subscription", async () => {
    const pm = fakePush();
    const calls = mockApi({ "GET /api/push/key": { body: { key: KEY } }, "GET /api/push/prefs": { body: PREFS } });
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Enable notifications" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/push/subscribe")).toBe(true));
    const opts = pm.subscribe.mock.calls[0][0];
    expect(opts.userVisibleOnly).toBe(true);
    expect(Array.from(opts.applicationServerKey)).toEqual(Array.from(urlB64ToUint8Array(KEY)));
    expect(calls.find((c) => c.url === "/api/push/subscribe")!.body).toEqual(SUB_JSON);
    expect(await screen.findByRole("button", { name: "Send test" })).toBeInTheDocument();
  });

  it("explains when permission is denied", async () => {
    fakePush({ permission: "denied" });
    mockApi({ "GET /api/push/prefs": { body: PREFS } });
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Enable notifications" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/blocked/i);
  });

  it("sends a test and turns off", async () => {
    fakePush({ existing: true });
    const calls = mockApi({ "GET /api/push/prefs": { body: PREFS }, "POST /api/push/test": { body: { sent: 1, removed: 0 } } });
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Send test" }));
    expect(await screen.findByText(/sent to 1 device/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(calls.find((c) => c.url === "/api/push/unsubscribe")?.body)
      .toEqual({ endpoint: SUB_JSON.endpoint }));
    expect(await screen.findByRole("button", { name: "Enable notifications" })).toBeInTheDocument();
  });

  it("per-event toggles are saved on the server", async () => {
    fakePush({ existing: true });
    const calls = mockApi({ "GET /api/push/prefs": { body: PREFS },
                            "PUT /api/push/prefs": { body: { ...PREFS, first_layer_done: false } } });
    render(<Settings />);
    expect(screen.queryByRole("switch", { name: "First layer done" })).toBeNull();   // folded away at first
    await userEvent.click(await screen.findByRole("button", { name: /Which alerts.*on/ }));
    const t = await screen.findByRole("switch", { name: "First layer done" });
    expect(t).toHaveAttribute("aria-checked", "true");
    await userEvent.click(t);
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ first_layer_done: false }));
    expect(screen.getByRole("switch", { name: "First layer done" })).toHaveAttribute("aria-checked", "false");
  });

  it("says how to get notifications when the browser has no push (iPhone not installed)", async () => {
    mockApi({ "GET /api/push/prefs": { body: PREFS } });
    render(<Settings />);
    expect(await screen.findByText(/add to home screen/i)).toBeInTheDocument();
  });

  it("logs out", async () => {
    const calls = mockApi({ "GET /api/push/prefs": { body: PREFS } });
    const out = vi.fn();
    render(<LogoutButton onLoggedOut={out} />);
    await userEvent.click(screen.getByRole("button", { name: "Log out" }));
    await waitFor(() => expect(out).toHaveBeenCalled());
    expect(calls.some((c) => c.url === "/api/auth/logout")).toBe(true);
  });
});
