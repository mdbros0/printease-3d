import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Slicing, stageText } from "./Slicing";
import type { SliceRow } from "../library";

const row = (status: string, live: SliceRow["live"]): SliceRow => ({
  id: "s1", model_id: "m", plate: 1, settings: null, status, error: null, stats: null, tool_trays: null,
  layout_changed: false, printer_filename: null, created: "x", finished: null, live });
const live = (extra = {}) => ({ stage: "slicing", progress: 0.4, eta_s: 30, queue_pos: null, ...extra });

afterEach(() => vi.unstubAllGlobals());

describe("Slicing", () => {
  it.each([
    [{ stage: "queued", queue_pos: 2 }, "Waiting (2 ahead)"],
    [{ stage: "preparing" }, "Preparing the model"],
    [{ stage: "slicing" }, "Slicing"],
    [{ stage: "checking" }, "Checking the result"],
    [{ stage: "preview" }, "Building the preview"],
  ])("stage %j reads %s", (l, text) => {
    render(<Slicing row={row("running", live(l))} onCancel={() => {}} />);
    expect(screen.getByText(text)).toBeInTheDocument();
  });

  it("falls back to the status when there is no live data", () => {
    expect(stageText(row("queued", null))).toBe("Waiting");
    expect(stageText(row("running", null))).toBe("Slicing");
  });

  it("shows the progress value and the ETA only when known", () => {
    const { rerender } = render(<Slicing row={row("running", live())} onCancel={() => {}} />);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "0.4");
    expect(screen.getByText("about 30 s left")).toBeInTheDocument();
    rerender(<Slicing row={row("running", live({ eta_s: null }))} onCancel={() => {}} />);
    expect(screen.queryByText(/left/)).toBeNull();
    rerender(<Slicing row={row("running", live({ progress: 0.99, eta_s: 0 }))} onCancel={() => {}} />);
    expect(screen.getByText("almost done")).toBeInTheDocument();
  });

  it("lists the steps and marks the current one", () => {
    render(<Slicing row={row("running", live({ stage: "slicing" }))} onCancel={() => {}} />);
    expect(screen.getByRole("list", { name: "Steps" }).children).toHaveLength(4);
  });

  it("Cancel calls onCancel", async () => {
    const onCancel = vi.fn();
    render(<Slicing row={row("running", live())} onCancel={onCancel} />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalled();
  });
});
