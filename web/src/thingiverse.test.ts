import { browseDetail, browseImport, browseSearch } from "./browse";
import { mockApi } from "./testing";

describe("Thingiverse from the phone", () => {
  it("fetches from Thingiverse with the token and has the server tidy the answer", async () => {
    const calls = mockApi({
      "GET /api/browse/thingiverse/token": { body: { token: "tok" } },
      "POST /api/browse/thingiverse/map/search": { body: { items: [{ source: "thingiverse", id: "5", name: "Star" }] } },
      "GET https://api.thingiverse.com/search/star": { body: { hits: [{ id: 5 }] } } });
    const r = await browseSearch("thingiverse", "star", 1, { sort: "popular" });
    expect(r.items[0].name).toBe("Star");
    const tv = calls.find((c) => c.url.startsWith("https://api.thingiverse.com/search/star"))!;
    expect(tv.url).toContain("sort=popular");
    expect(calls.find((c) => c.url.includes("/map/search"))!.body).toEqual({ data: { hits: [{ id: 5 }] } });
  });

  it("downloads a file in the browser and uploads it to the library as a Thingiverse model", async () => {
    const calls = mockApi({
      "GET /api/browse/thingiverse/token": { body: { token: "tok" } },
      "GET https://api.thingiverse.com/things/5/files": { body: [] },
      "GET https://api.thingiverse.com/things/5": { body: { id: 5 } },
      "POST /api/browse/thingiverse/map/detail": { body: { id: "5", name: "Star", files: [], images: [] } },
      "GET https://api.thingiverse.com/files/11/download": { body: {} },
      "POST /api/library/upload": { body: { model: { id: "m" }, duplicate: false } } });
    expect((await browseDetail("thingiverse", "5")).name).toBe("Star");
    const r = await browseImport("thingiverse", "5", { id: "11", type: "stl", name: "star.stl", size: 1 });
    expect(r.model).toEqual({ id: "m" });
    expect(calls.some((c) => c.url === "https://api.thingiverse.com/files/11/download")).toBe(true);
    const up = calls.find((c) => c.url === "/api/library/upload")!.body as FormData;
    expect(up.get("source")).toBe("thingiverse");
    expect(up.get("model_id")).toBe("5");
  });
});
