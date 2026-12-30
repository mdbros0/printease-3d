/** fetch mock that records calls and answers per "METHOD path" (or path prefix). */
export type Reply = { status?: number; body?: unknown } | ((init: RequestInit) => { status?: number; body?: unknown });

export function mockApi(routes: Record<string, Reply> = {}) {
  const calls: { method: string; url: string; body: any }[] = [];
  const f = vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = (init.method ?? "GET").toUpperCase();
    let body: any = init.body;
    // like the server: a string body is JSON only when the request says so (a missing header is a real bug)
    const type = new Headers(init.headers).get("Content-Type") ?? "";
    if (typeof body === "string" && type.includes("application/json")) { try { body = JSON.parse(body); } catch { /* keep */ } }
    calls.push({ method, url, body });
    const key = Object.keys(routes).find((k) => k === `${method} ${url}`) ??
      Object.keys(routes).find((k) => `${method} ${url}`.startsWith(k));
    const r = key ? routes[key] : { body: { ok: true } };
    const { status = 200, body: out = {} } = typeof r === "function" ? r(init) : r;
    return new Response(JSON.stringify(out), { status });
  });
  vi.stubGlobal("fetch", f);
  // uploads go through XMLHttpRequest (progress events); route them to the same fetch mock
  class FakeXhr {
    status = 0; responseText = ""; withCredentials = false; upload: { onprogress: unknown } = { onprogress: null };
    onload: (() => void) | null = null; onerror: (() => void) | null = null;
    private url = "";
    open(_m: string, url: string) { this.url = url; }
    send(body: unknown) {
      f(this.url, { method: "POST", body: body as BodyInit }).then(async (r) => {
        this.status = r.status; this.responseText = await r.text(); this.onload?.();
      }, () => this.onerror?.());
    }
  }
  vi.stubGlobal("XMLHttpRequest", FakeXhr);
  return calls;
}

/** Pretend the window is desktop-wide (>= 1100 px) or phone-wide; returns a function that flips it live. */
export function setDesktop(on: boolean) {
  let matches = on;
  const listeners = new Set<(e: { matches: boolean }) => void>();
  vi.stubGlobal("matchMedia", (query: string) => ({
    get matches() { return matches; }, media: query,
    addEventListener: (_: string, l: (e: { matches: boolean }) => void) => listeners.add(l),
    removeEventListener: (_: string, l: (e: { matches: boolean }) => void) => listeners.delete(l),
  }));
  return (next: boolean) => { matches = next; listeners.forEach((l) => l({ matches: next })); };
}
