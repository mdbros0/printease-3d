import { act, fireEvent, render, screen } from "@testing-library/react";
import { HoldButton } from "./HoldButton";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("HoldButton", () => {
  it("fires only after a 1.5 s hold", () => {
    const fire = vi.fn();
    render(<HoldButton onHold={fire}>Cancel print</HoldButton>);
    const b = screen.getByRole("button", { name: /cancel print/i });
    fireEvent.pointerDown(b);
    act(() => vi.advanceTimersByTime(1499));
    expect(fire).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1));
    expect(fire).toHaveBeenCalledTimes(1);
    fireEvent.pointerUp(b);
    act(() => vi.advanceTimersByTime(5000));
    expect(fire).toHaveBeenCalledTimes(1);
  });

  it("releasing early does nothing", () => {
    const fire = vi.fn();
    render(<HoldButton onHold={fire}>Cancel print</HoldButton>);
    const b = screen.getByRole("button");
    fireEvent.pointerDown(b);
    act(() => vi.advanceTimersByTime(1000));
    fireEvent.pointerUp(b);
    fireEvent.pointerDown(b);
    act(() => vi.advanceTimersByTime(1000));
    fireEvent.pointerLeave(b);
    act(() => vi.advanceTimersByTime(3000));
    expect(fire).not.toHaveBeenCalled();
  });

  it("a plain click never fires", () => {
    const fire = vi.fn();
    render(<HoldButton onHold={fire}>Cancel print</HoldButton>);
    fireEvent.click(screen.getByRole("button"));
    expect(fire).not.toHaveBeenCalled();
  });
});
