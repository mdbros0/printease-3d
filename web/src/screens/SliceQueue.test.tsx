import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SliceQueue } from "./SliceQueue";
import { Library } from "./Library";
import { mockApi } from "../testing";
import type { ActiveSlice } from "../library";

const run: ActiveSlice = { id: "a", model_id: "m1", model_name: "Box", plate: 1, status: "running", created: "x",
  live: { stage: "slicing", progress: 0.4, eta_s: 30, queue_pos: null } };
const wait: ActiveSlice = { id: "b", model_id: "m2", model_name: "Lid", plate: 2, status: "queued", created: "x",
  live: { stage: "queued", progress: 0, eta_s: null, queue_pos: 1 } };

describe("SliceQueue", () => {
  it("lists the running slice with progress and the waiting one, and cancels one", async () => {
    const calls = mockApi({ "POST /api/slices/b/cancel": { body: { cancelled: true } } });
    const onChanged = vi.fn();
    render(<SliceQueue rows={[run, wait]} onChanged={onChanged} onBack={() => {}} onOpenModel={() => {}} />);
    expect(screen.getByText(/Plate 1 · Slicing · 40%/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Progress of Box" })).toHaveAttribute("aria-valuenow", "40");
    expect(screen.getByText(/Plate 2 · Waiting \(1 ahead\)/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel slicing Lid" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(calls.some((c) => c.method === "POST" && c.url === "/api/slices/b/cancel")).toBe(true);
  });

  it("Cancel all drops the waiting slice before the running one", async () => {
    const calls = mockApi({ "POST /api/slices/a/cancel": { body: { cancelled: true } }, "POST /api/slices/b/cancel": { body: { cancelled: true } } });
    render(<SliceQueue rows={[run, wait]} onChanged={() => {}} onBack={() => {}} onOpenModel={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel all" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "POST").map((c) => c.url)).toEqual(["/api/slices/b/cancel", "/api/slices/a/cancel"]));
  });

  it("shows an empty state, and opens the model from a row", async () => {
    const onOpen = vi.fn();
    const { rerender } = render(<SliceQueue rows={[]} onChanged={() => {}} onBack={() => {}} onOpenModel={onOpen} />);
    expect(screen.getByText("Nothing slicing")).toBeInTheDocument();
    rerender(<SliceQueue rows={[run]} onChanged={() => {}} onBack={() => {}} onOpenModel={onOpen} />);
    await userEvent.click(screen.getByRole("button", { name: "Open Box" }));
    expect(onOpen).toHaveBeenCalledWith("m1");
  });
});

describe("Library slicing banner", () => {
  afterEach(() => { location.hash = ""; });
  it("appears only while something slices and opens the queue", async () => {
    mockApi({ "GET /api/library/models": { body: [] }, "GET /api/slices/active": { body: [run, wait] } });
    render(<Library status={null} />);
    const banner = await screen.findByRole("button", { name: "Open the slicing queue" });
    expect(banner).toHaveTextContent("Slicing Box");
    expect(banner).toHaveTextContent("40% · 1 waiting");
    await userEvent.click(banner);
    expect(await screen.findByRole("region", { name: "Slicing queue" })).toBeInTheDocument();
  });
  it("is absent when the queue is empty", async () => {
    mockApi({ "GET /api/library/models": { body: [] }, "GET /api/slices/active": { body: [] } });
    render(<Library status={null} />);
    await screen.findByText("No models yet");
    expect(screen.queryByRole("button", { name: "Open the slicing queue" })).not.toBeInTheDocument();
  });
});

describe("combines in the slicing queue", () => {
  const job = (id: string, name: string, running: boolean) => ({ id, name, running, plates: 3, model_id: "m1", plate: 1 });
  afterEach(() => { location.hash = ""; });

  it("shows which one runs and which waits, next to the slices", () => {
    render(<SliceQueue rows={[run]} combining={[job("x", "Head – combined", true), job("y", "Rock – combined", false)]}
      onChanged={() => {}} onBack={() => {}} onOpenModel={() => {}} />);
    expect(screen.getByText("3 in the queue")).toBeInTheDocument();
    expect(screen.getByText("Head – combined").closest("li")).toHaveTextContent("3 plates · Combining…");
    expect(screen.getByText("Rock – combined").closest("li")).toHaveTextContent("3 plates · Waiting");
    expect(screen.queryByText("Nothing slicing")).toBeNull();
  });

  it("has a banner of its own when nothing slices, and the library reloads when it is done", async () => {
    const table: Record<string, { body: unknown }> = { "GET /api/library/models": { body: [] }, "GET /api/slices/active": { body: [] },
      "GET /api/library/combining": { body: [job("x", "Head – combined", true)] } };
    const calls = mockApi(table);
    render(<Library status={null} />);
    const banner = await screen.findByRole("button", { name: "Open the slicing queue" });
    expect(banner).toHaveTextContent("Combining Head – combined");
    const loads = () => calls.filter((c) => c.url === "/api/library/models").length;
    const before = loads();
    table["GET /api/library/combining"] = { body: [] };
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open the slicing queue" })).toBeNull(), { timeout: 5000 });
    await waitFor(() => expect(loads()).toBeGreaterThan(before));
  }, 10000);
});
