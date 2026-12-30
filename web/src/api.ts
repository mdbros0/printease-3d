/** Thin fetch wrapper: JSON in/out, the server's `detail` as the error message. */
export class ApiError extends Error {
  constructor(public status: number, message: string, public code = "") { super(message); }
}

/** The server's `detail` as text: a string as is; FastAPI's validation list as its messages. */
export function detailText(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const msgs = detail.map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : "")).filter(Boolean);
    if (msgs.length) return `The request was not accepted: ${msgs.join("; ")}`;
  }
  return `HTTP ${status}`;
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  let r: Response;
  try {
    r = await fetch(path, {
      credentials: "same-origin",
      ...rest,
      headers: json !== undefined ? { "Content-Type": "application/json", ...rest.headers } : rest.headers,
      body: json !== undefined ? JSON.stringify(json) : rest.body,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    // the installed app opens from the phone's cache even when the laptop is out of reach
    throw new ApiError(0, "Can't reach PrintEase 3D. Check that Tailscale is on and the PC is awake.");
  }
  const text = await r.text();
  let body: any = null;
  try { body = text ? JSON.parse(text) : null; } catch { body = text; }
  if (!r.ok) {
    const detail = body && typeof body === "object" && "detail" in body ? detailText(body.detail, r.status) : `HTTP ${r.status}`;
    throw new ApiError(r.status, detail, body && typeof body === "object" && typeof body.code === "string" ? body.code : "");
  }
  return body as T;
}

/** POST a form with upload progress (fetch can't report bytes sent). onProgress gets 0..1. */
export function uploadForm<T = unknown>(path: string, form: FormData, onProgress?: (fraction: number) => void): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", path);
    x.withCredentials = true;
    x.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
    x.onerror = () => reject(new ApiError(0, "Can't reach PrintEase 3D. Check that Tailscale is on and the PC is awake."));
    x.onload = () => {
      let body: any = null;
      try { body = x.responseText ? JSON.parse(x.responseText) : null; } catch { body = x.responseText; }
      if (x.status >= 200 && x.status < 300) { resolve(body as T); return; }
      const detail = body && typeof body === "object" && "detail" in body ? detailText(body.detail, x.status) : `HTTP ${x.status}`;
      reject(new ApiError(x.status, detail, body && typeof body === "object" && typeof body.code === "string" ? body.code : ""));
    };
    x.send(form);
  });
}

/** A fresh id per user action, so a double-tap or retry is sent to the printer only once. */
export function requestId(): string {
  return crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export function control(action: string, params: Record<string, unknown> = {}, request_id = requestId()) {
  return api<{ ok: boolean; result: unknown }>(`/api/control/${action}`, { method: "POST", json: { params, request_id } });
}
