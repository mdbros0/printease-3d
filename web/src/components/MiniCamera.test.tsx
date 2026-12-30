import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Camera } from "./Camera";
import { MiniCamera } from "./MiniCamera";
import { miniCamera } from "../miniCamera";

const streams = () => document.querySelectorAll('img[src="/api/camera/stream"]').length;

beforeEach(() => act(() => miniCamera.close()));

describe("MiniCamera", () => {
  it("is closed by default and opens from the full camera's button", async () => {
    render(<><Camera /><MiniCamera /></>);
    expect(screen.queryByTestId("mini-camera")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Mini player" }));
    // the full camera is on screen, so the mini player waits: never two streams
    expect(screen.queryByTestId("mini-camera")).toBeNull();
    expect(streams()).toBe(1);
  });

  it("appears once the full camera is gone, shows one stream, and closes cleanly", async () => {
    const { rerender } = render(<><Camera /><MiniCamera /></>);
    await userEvent.click(screen.getByRole("button", { name: "Mini player" }));
    rerender(<MiniCamera />);                        // navigated away from the Printer screen
    expect(screen.getByTestId("mini-camera")).toBeInTheDocument();
    expect(streams()).toBe(1);
    await userEvent.click(screen.getByRole("button", { name: "Close mini player" }));
    expect(screen.queryByTestId("mini-camera")).toBeNull();
    expect(streams()).toBe(0);
  });

  it("hides again when the full camera opens", async () => {
    act(() => miniCamera.open());
    const { rerender } = render(<MiniCamera />);
    expect(streams()).toBe(1);
    rerender(<><Camera /><MiniCamera /></>);
    expect(screen.queryByTestId("mini-camera")).toBeNull();
    expect(streams()).toBe(1);
  });

  it("drops the stream while the app is in the background", () => {
    act(() => miniCamera.open());
    render(<MiniCamera />);
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    act(() => { document.dispatchEvent(new Event("visibilitychange")); });
    expect(streams()).toBe(0);
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
  });
});
