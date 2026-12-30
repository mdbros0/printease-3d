import { act, renderHook } from "@testing-library/react";
import { useStatus } from "./useStatus";
import { PRINTING } from "./fixtures";

class FakeWS {
  static all: FakeWS[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  closed = false;
  constructor(public url: string) { FakeWS.all.push(this); }
  close() { this.closed = true; }
  open() { this.onopen?.(); }
  send(s: object) { this.onmessage?.({ data: JSON.stringify(s) }); }
  drop() { this.onclose?.(); }
}

beforeEach(() => { FakeWS.all = []; vi.useFakeTimers(); vi.stubGlobal("WebSocket", FakeWS); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("useStatus", () => {
  it("connects to /ws and keeps the latest state", () => {
    const { result } = renderHook(() => useStatus());
    expect(FakeWS.all[0].url).toMatch(/^ws:\/\/.+\/ws$/);
    act(() => { FakeWS.all[0].open(); FakeWS.all[0].send(PRINTING); });
    expect(result.current.status?.progress).toBe(42);
    act(() => FakeWS.all[0].send({ ...PRINTING, progress: 43 }));
    expect(result.current.status?.progress).toBe(43);
  });

  it("reconnects with backoff and shows reconnecting only after 5 s", () => {
    const { result } = renderHook(() => useStatus());
    act(() => { FakeWS.all[0].open(); FakeWS.all[0].drop(); });
    expect(result.current.reconnecting).toBe(false);
    act(() => vi.advanceTimersByTime(1000));
    expect(FakeWS.all.length).toBe(2); // retried after 1 s
    act(() => FakeWS.all[1].drop());
    act(() => vi.advanceTimersByTime(1999));
    expect(FakeWS.all.length).toBe(2); // backing off: 2 s now
    act(() => vi.advanceTimersByTime(1));
    expect(FakeWS.all.length).toBe(3);
    act(() => vi.advanceTimersByTime(2000));
    expect(result.current.reconnecting).toBe(true);
    act(() => { FakeWS.all[2].open(); FakeWS.all[2].send(PRINTING); });
    expect(result.current.reconnecting).toBe(false);
  });

  it("closes the socket on unmount", () => {
    const { unmount } = renderHook(() => useStatus());
    unmount();
    expect(FakeWS.all[0].closed).toBe(true);
  });

  it("asks to log in again when the socket is refused before ever opening", () => {
    const onUnauthorized = vi.fn();
    renderHook(() => useStatus(onUnauthorized));
    act(() => FakeWS.all[0].drop());
    act(() => vi.advanceTimersByTime(1000));
    act(() => FakeWS.all[1].drop());
    act(() => vi.advanceTimersByTime(2000));
    act(() => FakeWS.all[2].drop());
    expect(onUnauthorized).toHaveBeenCalled();
  });
});
