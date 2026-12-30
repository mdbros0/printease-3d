import { act, render, screen, within } from "@testing-library/react";
import App, { tabFromHash } from "./App";
import { mockApi, setDesktop } from "./testing";

afterEach(() => { vi.unstubAllGlobals(); location.hash = ""; });

describe("tabs", () => {
  it.each([
    ["", "printer"], ["#printer", "printer"], ["#live", "printer"], ["#controls", "printer"],
    ["#files", "library"], ["#library", "library"], ["#library/printer", "library"], ["#library/model/abc", "library"], ["#me", "me"], ["#settings", "me"], ["#timelapses", "me"], ["#nonsense", "printer"],
  ])("%s opens %s", (hash, tab) => {
    location.hash = hash;
    expect(tabFromHash()).toBe(tab);
  });

  it("the bar has exactly Library, Printer, Me", async () => {
    mockApi({ "GET /api/auth/me": { body: { source: "app" } }, "GET /api/files": { body: [] }, "GET /api/library/models": { body: [] },
              "GET /api/timelapses": { body: [] }, "GET /api/push/prefs": { body: {} } });
    vi.stubGlobal("WebSocket", class { close() {} addEventListener() {} set onmessage(_: unknown) {} set onclose(_: unknown) {} set onopen(_: unknown) {} set onerror(_: unknown) {} });
    render(<App />);
    const nav = await screen.findByRole("navigation");
    expect(within(nav).getAllByRole("button").map((b) => b.textContent)).toEqual(["Library", "Printer", "Me"]);
  });
});

function boot() {
  mockApi({ "GET /api/auth/me": { body: { source: "app" } }, "GET /api/files": { body: [] }, "GET /api/library/models": { body: [] },
            "GET /api/timelapses": { body: [] }, "GET /api/push/prefs": { body: {} } });
  vi.stubGlobal("WebSocket", class { close() {} addEventListener() {} set onmessage(_: unknown) {} set onclose(_: unknown) {} set onopen(_: unknown) {} set onerror(_: unknown) {} });
}

describe("desktop shell", () => {
  it("desktop shows the sidebar and no bottom tabs", async () => {
    setDesktop(true); boot();
    const { container } = render(<App />);
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(nav.closest("aside")).not.toBeNull();
    expect(within(nav).getAllByRole("button").map((b) => b.textContent)).toEqual(["Printer", "Library", "Me"]);
    expect(within(container.querySelector("aside")!).getByText("Centauri Carbon 2")).toBeInTheDocument();
    expect(container.querySelectorAll("nav").length).toBe(1);
  });

  it("phone keeps the bottom tab bar", async () => {
    setDesktop(false); boot();
    const { container } = render(<App />);
    await screen.findByRole("navigation");
    expect(container.querySelector("aside")).toBeNull();
  });

  it("an open dialog survives crossing the desktop width", async () => {
    const flip = setDesktop(false);
    mockApi({ "GET /api/auth/me": { body: { source: "app" } },
              "GET /api/files": { body: [{ filename: "cube.gcode", print_time: 60, total_filament_used: 1 }] },
              "GET /api/library/models": { body: [] },
              "GET /api/timelapses": { body: [] }, "GET /api/push/prefs": { body: {} } });
    vi.stubGlobal("WebSocket", class { close() {} addEventListener() {} set onmessage(_: unknown) {} set onclose(_: unknown) {} set onopen(_: unknown) {} set onerror(_: unknown) {} });
    location.hash = "#library/printer";
    render(<App />);
    (await screen.findByRole("button", { name: "Delete cube.gcode" })).click();
    expect(await screen.findByRole("dialog", { name: "Delete cube?" })).toBeInTheDocument();
    act(() => flip(true));
    expect(screen.getByRole("dialog", { name: "Delete cube?" })).toBeInTheDocument();
  });

  it("switching width keeps the current tab", async () => {
    const flip = setDesktop(false); boot();
    location.hash = "#me";
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Me" })).toBeInTheDocument();
    act(() => flip(true));
    expect(await screen.findByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Me" })).toBeInTheDocument();
  });
});

describe("scroll position", () => {
  const change = (hash: string) => act(async () => { location.hash = hash; window.dispatchEvent(new HashChangeEvent("hashchange")); });

  it("going back to the browse list does not jump to the top; other pages still do", async () => {
    boot();
    mockApi({ "GET /api/auth/me": { body: { source: "app" } }, "GET /api/library/models": { body: [] }, "GET /api/browse/": { body: { items: [] } } });
    vi.stubGlobal("scrollTo", vi.fn());
    location.hash = "#library/browse";
    render(<App />);
    await screen.findByRole("navigation");
    const scrollTo = vi.fn();
    vi.stubGlobal("scrollTo", scrollTo);
    await change("#printer");  // any other page
    expect(scrollTo).toHaveBeenCalledWith(0, 0);
    scrollTo.mockClear();
    await change("#library/browse");
    expect(scrollTo).not.toHaveBeenCalled();
  });
});
