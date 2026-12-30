import { afterEach, expect, it, vi } from "vitest";
import { parkShared, takeShared } from "./shareInbox";

function fakeCaches() {
  const stores = new Map<string, Map<string, Response>>();
  const open = async (n: string) => {
    const m = stores.get(n) ?? new Map(); stores.set(n, m);
    return { put: async (k: string, r: Response) => { m.set(k, r); }, keys: async () => [...m.keys()].map((k) => k),
      match: async (k: string) => m.get(k) };
  };
  vi.stubGlobal("caches", { open, has: async (n: string) => stores.has(n), delete: async (n: string) => stores.delete(n) });
}
afterEach(() => vi.unstubAllGlobals());

it("hands over the shared files once, with their names", async () => {
  fakeCaches();
  await parkShared([new File(["abc"], "benchy v2.stl"), new File(["z"], "all.zip", { type: "application/zip" })]);
  const got = await takeShared();
  expect(got.map((f) => f.name)).toEqual(["benchy v2.stl", "all.zip"]);
  expect(await takeShared()).toEqual([]);
});

it("is empty when nothing was shared", async () => {
  fakeCaches();
  expect(await takeShared()).toEqual([]);
});
