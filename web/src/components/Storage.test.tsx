import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Storage } from "./Storage";
import { mockApi } from "../testing";

const DISK = { "GET /api/storage": { body: { total: 500e6, used: 400e6, free: 100e6 } } };
const OLD = [{ filename: "a.gcode", size: 2e6, create_time: 1 }, { filename: "b.gcode", size: 3e6, create_time: 2 }];
afterEach(() => vi.unstubAllGlobals());

describe("Storage", () => {
  it("shows free space and a bar", async () => {
    mockApi(DISK);
    render(<Storage reloadKey={0} onChanged={() => {}} printing={false} />);
    expect(await screen.findByText(/100 MB free of 500 MB/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Storage used" })).toHaveAttribute("aria-valuenow", "80");
  });

  it("is hidden when the printer reports no storage", async () => {
    mockApi({ "GET /api/storage": { status: 502, body: { detail: "x" } } });
    render(<Storage reloadKey={0} onChanged={() => {}} printing={false} />);
    await waitFor(() => expect(screen.queryByText("Printer storage")).not.toBeInTheDocument());
  });

  it("lists old files first, deletes only after confirming, one at a time", async () => {
    const calls = mockApi({ ...DISK, "GET /api/files/cleanup?older_than_days=60": { body: OLD } });
    render(<Storage reloadKey={0} onChanged={() => {}} printing={false} />);
    await userEvent.click(await screen.findByRole("button", { name: "Free up space" }));
    expect(await screen.findByText("a.gcode")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Delete 2 files" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url))
      .toEqual(["/api/files/a.gcode", "/api/files/b.gcode"]));
  });

  it("cannot delete while printing", async () => {
    mockApi({ ...DISK, "GET /api/files/cleanup?older_than_days=60": { body: OLD } });
    render(<Storage reloadKey={0} onChanged={() => {}} printing />);
    await userEvent.click(await screen.findByRole("button", { name: "Free up space" }));
    expect(await screen.findByRole("button", { name: "Delete 2 files" })).toBeDisabled();
  });
});
