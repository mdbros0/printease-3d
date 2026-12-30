import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { mockApi } from "../testing";
import { PhoneCard } from "./PhoneCard";
import { PrinterConnection } from "./PrinterConnection";

afterEach(() => vi.unstubAllGlobals());

describe("PhoneCard", () => {
  it("switches the address on and shows the QR code", async () => {
    const calls = mockApi({ "GET /api/phone": { body: { step: "enable", url: "" } },
      "POST /api/phone": { body: { step: "ready", url: "https://pc.ts.net/", qr: ["10", "01"] } } });
    render(<PhoneCard />);
    await userEvent.click(await screen.findByRole("button", { name: "Switch on" }));
    const qr = await screen.findByRole("img", { name: /QR code/ });
    expect(qr).toHaveAttribute("viewBox", "0 0 10 10");
    expect(qr.querySelector("path")!.getAttribute("d")).toBe("M4 4h1v1h-1zM5 5h1v1h-1z");
    expect(screen.getByRole("link", { name: "https://pc.ts.net/" })).toBeInTheDocument();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });
  it("links to Tailscale when it is missing, and leaves an address in use alone", async () => {
    mockApi({ "GET /api/phone": { body: { step: "install", url: "https://tailscale.com/download" } } });
    const { unmount } = render(<PhoneCard />);
    expect(await screen.findByRole("link", { name: /Get Tailscale/ })).toHaveAttribute("href", "https://tailscale.com/download");
    unmount();
    mockApi({ "GET /api/phone": { body: { step: "busy", url: "" } } });
    render(<PhoneCard />);
    expect(await screen.findByText(/left alone/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Switch on" })).toBeNull();
  });
});

describe("PrinterConnection", () => {
  it("saves a new address with the code left empty", async () => {
    const tools = { orca: true, profiles: true, running: false, step: "", progress: 0, error: "" };
    const calls = mockApi({ "GET /api/printer-connection": { body: { host: "192.168.1.5", online: true, tools } },
      "POST /api/printer-connection": { body: { name: "", model: "" } } });
    render(<PrinterConnection />);
    const save = await screen.findByRole("button", { name: "Test and save" });
    expect(save).toBeDisabled();                                    // nothing changed yet
    const host = screen.getByLabelText("Printer address");
    await userEvent.clear(host);
    await userEvent.type(host, "192.168.1.6");
    await userEvent.click(save);
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Saved"));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ host: "192.168.1.6", code: "" });
  });
});
