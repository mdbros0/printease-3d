import { api, detailText } from "./api";
import { mockApi } from "./testing";

afterEach(() => vi.unstubAllGlobals());

describe("api errors", () => {
  it("shows FastAPI's validation list as words, never [object Object]", async () => {
    mockApi({ "POST /x": { status: 422, body: { detail: [{ loc: ["body"], msg: "Input should be a valid dictionary", type: "dict_type" }] } } });
    await expect(api("/x", { method: "POST", json: {} })).rejects.toThrow("The request was not accepted: Input should be a valid dictionary");
    expect(detailText({ weird: 1 }, 500)).toBe("HTTP 500");
    expect(detailText("Doesn't fit", 422)).toBe("Doesn't fit");
  });
});
