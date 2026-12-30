import { afterEach, expect, test, vi } from "vitest";
import { visibleInterval } from "./visibleInterval";

function setVis(v: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { value: v, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}
afterEach(() => { vi.useRealTimers(); setVis("visible"); });

test("ticks while visible, pauses while hidden, catches up when shown", () => {
  vi.useFakeTimers();
  const fn = vi.fn();
  const stop = visibleInterval(fn, 1000);
  vi.advanceTimersByTime(3000);
  expect(fn).toHaveBeenCalledTimes(3);
  setVis("hidden");
  const before = fn.mock.calls.length;
  vi.advanceTimersByTime(10_000);
  expect(fn).toHaveBeenCalledTimes(before);
  setVis("visible");
  expect(fn).toHaveBeenCalledTimes(before + 1);
  stop();
  vi.advanceTimersByTime(5000);
  expect(fn).toHaveBeenCalledTimes(before + 1);
});
