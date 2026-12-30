/** Files shared to PrintEase 3D from Android's share sheet (the PWA's share target).
 *  The service worker receives the POST, parks the files here, and the app picks them up after it has loaded and
 *  signed in, so the upload carries the normal login. */
export const INBOX = "share-inbox";
export const SHARE_PATH = "/share-target";
const KEY = (i: number) => `/__shared/${i}`;

export async function parkShared(files: File[]): Promise<void> {
  await caches.delete(INBOX);
  const c = await caches.open(INBOX);
  await Promise.all(files.map((f, i) => c.put(KEY(i), new Response(f, {
    headers: { "x-name": encodeURIComponent(f.name), "content-type": f.type || "application/octet-stream" },
  }))));
}

/** The parked files, removed from the inbox so they are only ever uploaded once. */
export async function takeShared(): Promise<File[]> {
  if (typeof caches === "undefined" || !(await caches.has(INBOX))) return [];
  const c = await caches.open(INBOX);
  const out: File[] = [];
  for (const req of await c.keys()) {
    const r = await c.match(req);
    if (!r) continue;
    const name = decodeURIComponent(r.headers.get("x-name") ?? "model");
    out.push(new File([await r.blob()], name, { type: r.headers.get("content-type") ?? "" }));
  }
  await caches.delete(INBOX);
  return out;
}
