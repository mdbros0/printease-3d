import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "../App";
import { mockApi } from "../testing";
import { Setup } from "./Setup";

const tools = (over = {}) => ({ orca: true, profiles: true, running: false, step: "", progress: 0, error: "", ...over });
const state = (over = {}) => ({ needed: true, tools: tools(), printer_host: "", printer_ok: false, ...over });
afterEach(() => { vi.unstubAllGlobals(); location.hash = ""; });

describe("Setup", () => {
  it("finds the printer, tests it, sets a PIN and opens the app", async () => {
    let connected = false;
    const calls = mockApi({
      "GET /api/setup": () => ({ body: state({ printer_ok: connected }) }),
      "POST /api/setup/find": { body: { found: ["192.168.1.50"] } },
      "POST /api/setup/printer": () => { connected = true; return { body: { name: "My CC2", model: "" } }; },
    });
    const done = vi.fn();
    render(<Setup onDone={done} />);
    await userEvent.click(await screen.findByRole("button", { name: "Find my printer" }));
    await waitFor(() => expect(screen.getByLabelText("Printer address")).toHaveValue("192.168.1.50"));
    await userEvent.type(screen.getByLabelText("Access code"), "abc123");
    await userEvent.click(screen.getByRole("button", { name: "Test connection" }));
    expect(await screen.findByText("Connected to My CC2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Finish" })).toBeDisabled();       // no PIN yet
    await userEvent.type(screen.getByLabelText(/^PIN/), "4826");
    await userEvent.click(screen.getByRole("button", { name: "Finish" }));
    await waitFor(() => expect(done).toHaveBeenCalled(), { timeout: 3000 });
    expect(calls.find((c) => c.url === "/api/setup/printer")!.body).toEqual({ host: "192.168.1.50", code: "abc123" });
    expect(calls.find((c) => c.url === "/api/setup/finish")!.body).toEqual({ pin: "4826" });
  });

  it("gets the small profiles by itself but asks before the big download", async () => {
    const calls = mockApi({ "GET /api/setup": { body: state({ tools: tools({ orca: false, profiles: false }) }) },
      "POST /api/setup/tools": { body: state({ tools: tools({ orca: false, running: true, step: "orca", progress: 0.42 }) }) } });
    const { unmount } = render(<Setup onDone={() => {}} />);
    const get = await screen.findByRole("button", { name: "Download" });
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.click(get);
    expect(await screen.findByText("42%")).toBeInTheDocument();
    unmount();
    const second = mockApi({ "GET /api/setup": { body: state({ tools: tools({ profiles: false }) }) }, "POST /api/setup/tools": { body: state() } });
    render(<Setup onDone={() => {}} />);
    expect(await screen.findByText("Slicer ready")).toBeInTheDocument();
    expect(second.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("says why the printer could not be reached", async () => {
    mockApi({ "GET /api/setup": { body: state({ printer_host: "10.0.0.9" }) },
      "POST /api/setup/printer": { status: 400, body: { detail: "The printer refused the access code." } } });
    render(<Setup onDone={() => {}} />);
    await userEvent.type(await screen.findByLabelText("Access code"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Test connection" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("refused the access code");
  });
});

describe("App before setup", () => {
  it("shows the setup page on the PC", async () => {
    mockApi({ "GET /api/auth/me": { status: 503, body: { detail: "x", code: "setup_needed" } }, "GET /api/setup": { body: state() } });
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Welcome to PrintEase 3D" })).toBeInTheDocument();
  });
  it("sends other devices to the PC", async () => {
    mockApi({ "GET /api/auth/me": { status: 403, body: { detail: "x", code: "setup_elsewhere" } } });
    render(<App />);
    expect(await screen.findByText(/on the PC where PrintEase 3D is installed/)).toBeInTheDocument();
  });
});
