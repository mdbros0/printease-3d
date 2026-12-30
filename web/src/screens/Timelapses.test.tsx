import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Timelapses } from "./Timelapses";
import { mockApi } from "../testing";

afterEach(() => vi.unstubAllGlobals());

describe("Timelapses", () => {
  it("lists ready timelapses with play and download", async () => {
    mockApi({ "GET /api/timelapses": { body: [
      { name: "cube_7.mp4", task_name: "cube.gcode", begin_time: 1765000100, end_time: 1765000700,
        size: 2_500_000, duration: 12, ready: true },
      { name: "b_8.mp4", task_name: "b.gcode", begin_time: 1765001000, end_time: 1765001100,
        size: 0, duration: 0, ready: false }] } });
    render(<Timelapses />);
    expect(await screen.findByText("cube")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download cube.gcode" })).toHaveAttribute("href", "/api/timelapses/cube_7.mp4");
    expect(screen.getByRole("button", { name: "Play cube.gcode" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Make the video of b.gcode" })).toBeInTheDocument();
  });

  it("asks the printer to build a video from the recorded frames, then shows it when ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let ready = false;
    const calls = mockApi({
      "GET /api/timelapses": () => ({ body: [{ name: "b_8", task_name: "b.gcode", begin_time: 1, end_time: 2, size: 0, duration: 0, ready }] }),
      "POST /api/timelapses/b_8/render": () => { ready = true; return { body: { ok: true } }; } } as never);
    render(<Timelapses />);
    await userEvent.click(await screen.findByRole("button", { name: "Make the video of b.gcode" }), { advanceTimers: vi.advanceTimersByTime } as never);
    await vi.advanceTimersByTimeAsync(5500);
    expect(await screen.findByRole("button", { name: "Play b.gcode" })).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/render"))).toBe(true);
    vi.useRealTimers();
  });
});
