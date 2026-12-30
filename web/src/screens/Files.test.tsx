import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Files } from "./Files";
import { IDLE } from "../fixtures";
import { mockApi, setDesktop } from "../testing";

const LIST = [{ filename: "tag.gcode", size: 1000, print_time: 600, total_filament_used: 3.2, color_map: [],
                thumbnail_url: "/api/files/tag.gcode/thumbnail" }];
afterEach(() => vi.unstubAllGlobals());

describe("Files", () => {
  it("lists files with time and grams", async () => {
    mockApi({ "GET /api/files": { body: LIST } });
    render(<Files status={IDLE} />);
    expect(await screen.findByText("tag")).toBeInTheDocument();
    expect(screen.getByTitle("Print time")).toHaveTextContent("10m");
    expect(screen.getByTitle("Filament")).toHaveTextContent("3.2 g");
  });

  it("delete asks first, then calls the API", async () => {
    const calls = mockApi({ "GET /api/files": { body: LIST } });
    render(<Files status={IDLE} />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete tag.gcode" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes, delete" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/files/tag.gcode")).toBe(true));
  });

  it("opens the start screen", async () => {
    mockApi({ "GET /api/files": { body: LIST } });
    render(<Files status={IDLE} />);
    await userEvent.click(await screen.findByRole("button", { name: "Print tag.gcode" }));
    expect(screen.getByRole("button", { name: "Start print" })).toBeInTheDocument();
  });

  it("clicking a file row opens its page", async () => {
    mockApi({ "GET /api/files": { body: LIST } });
    render(<Files status={IDLE} />);
    await userEvent.click(await screen.findByText("tag"));
    expect(screen.getByRole("heading", { name: "tag" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.queryByRole("heading", { name: "tag" })).toBeNull();
  });

  it("the file page's Print opens the start screen", async () => {
    mockApi({ "GET /api/files": { body: LIST } });
    render(<Files status={IDLE} />);
    await userEvent.click(await screen.findByRole("button", { name: "Open tag.gcode" }));
    await userEvent.click(screen.getByRole("button", { name: "Print" }));
    expect(screen.getByRole("button", { name: "Start print" })).toBeInTheDocument();
  });

  it("deleting from the file page closes it", async () => {
    const calls = mockApi({ "GET /api/files": { body: LIST } });
    render(<Files status={IDLE} />);
    await userEvent.click(await screen.findByRole("button", { name: "Open tag.gcode" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes, delete" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "tag" })).toBeNull());
  });

  it("desktop shows a file grid with the page as a side panel", async () => {
    setDesktop(true);
    mockApi({ "GET /api/files": { body: LIST } });
    render(<Files status={IDLE} />);
    await userEvent.click(await screen.findByRole("button", { name: "Open tag.gcode" }));
    const panel = screen.getByRole("complementary", { name: "File details" });
    expect(panel).toHaveTextContent("tag.gcode");
    expect(screen.getByRole("list")).toBeInTheDocument();   // grid still visible beside it
  });

  it("Queue adds a printer file to Up next", async () => {
    const calls = mockApi({ "GET /api/files": { body: LIST }, "POST /api/queue": { body: { id: 1 } } });
    render(<Files status={IDLE} />);
    await userEvent.click(await screen.findByRole("button", { name: "Queue tag.gcode" }));
    await waitFor(() => expect(calls.find((c) => c.url === "/api/queue")?.body).toEqual({ filename: "tag.gcode" }));
  });
});
