import { applyLocal, BACKUP_LOCAL_KEYS, checkBackup, readLocal } from "./backup";

beforeEach(() => localStorage.clear());

describe("backup", () => {
  it("reads only the listed keys", () => {
    localStorage.setItem("printhub.favourites", '["a"]');
    localStorage.setItem("printhub.token", "SECRET");
    localStorage.setItem("something.else", "x");
    expect(readLocal()).toEqual({ "printhub.favourites": '["a"]' });
    expect(BACKUP_LOCAL_KEYS.join()).not.toMatch(/token|code|push|bambu/i);
  });
  it("round-trips local settings and ignores unknown keys", () => {
    localStorage.setItem("printhub.autoslice", "1");
    localStorage.setItem("printhub.favourites", '["m1"]');
    const saved = readLocal();
    localStorage.clear();
    expect(applyLocal({ ...saved, "printhub.token": "EVIL" })).toBe(2);
    expect(localStorage.getItem("printhub.favourites")).toBe('["m1"]');
    expect(localStorage.getItem("printhub.token")).toBeNull();
  });
  it("validates the format version", () => {
    expect(checkBackup({ app: "printhub", format: 1 }).format).toBe(1);
    expect(checkBackup({ app: "printhub", format: 2 }).format).toBe(2);
    expect(() => checkBackup({ app: "printhub", format: 3 })).toThrow(/newer/);
    expect(() => checkBackup({ app: "other", format: 1 })).toThrow(/not a PrintEase 3D/);
    expect(() => checkBackup(null)).toThrow(/not a PrintEase 3D/);
  });
});
