import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DeductSheet } from "./DeductSheet";
import { mockApi } from "../testing";

afterEach(() => vi.unstubAllGlobals());

const row = (extra = {}) => ({ id: 7, name: "Box", used_g: 12.5, trays_seen: [2], grams: { suggested: { "2": 12.5 } }, ...extra });

describe("DeductSheet", () => {
  it("prefills the suggested split and posts it", async () => {
    const calls = mockApi({ "POST /api/history/7/deduct": { body: {} } });
    const done = vi.fn();
    render(<DeductSheet row={row()} onClose={done} />);
    expect(screen.getByLabelText("Slot 3 grams")).toHaveValue(12.5);
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(done).toHaveBeenCalledWith(true));
    expect(calls.find((c) => c.url === "/api/history/7/deduct")?.body).toEqual({ grams: { "2": 12.5 } });
  });

  it("without a suggestion defaults the measured grams to the first slot seen", async () => {
    const calls = mockApi();
    render(<DeductSheet row={row({ grams: null, trays_seen: [1, 3] })} onClose={() => {}} />);
    expect(screen.getByLabelText("Slot 2 grams")).toHaveValue(12.5);
    expect(screen.getByLabelText("Slot 4 grams")).toHaveValue(0);
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/history/7/deduct")).toBe(true));
    expect(calls.find((c) => c.url === "/api/history/7/deduct")?.body).toEqual({ grams: { "1": 12.5 } });
  });

  it("shows the server error and stays open", async () => {
    mockApi({ "POST /api/history/7/deduct": { status: 409, body: { detail: "not waiting" } } });
    const done = vi.fn();
    render(<DeductSheet row={row()} onClose={done} />);
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("not waiting")).toBeInTheDocument();
    expect(done).not.toHaveBeenCalled();
  });
});

describe("DeductSheet guards", () => {
  it("disables Confirm at zero total and falls back to four slots when allTrays is empty", () => {
    mockApi();
    render(<DeductSheet row={{ id: 1, name: "B", used_g: 0, trays_seen: [], grams: null }} allTrays={[]} onClose={() => {}} />);
    expect(screen.getByLabelText("Slot 4 grams")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();
  });
});
