import { cleanName, colourName, duration, hoursText, printTime } from "./format";

describe("colourName", () => {
  it.each([
    ["#FFFFFF", "White"], ["#000000", "Black"], ["#F72221", "Red"], ["#898989", "Grey"],
    ["#1e40af", "Blue"], ["#ffd400", "Yellow"], ["#22a447", "Green"],
  ])("%s is %s", (hex, name) => expect(colourName(hex)).toBe(name));

  it("tolerates bad input", () => expect(colourName("nope")).toBe(""));
});

describe("lengths of time", () => {
  it.each([[20, "0m"], [2040, "34m"], [10800, "3h"], [12840, "3h 34m"], [3599, "1h"], [131760, "36h 36m"]])("%d s is %s", (s, text) => expect(duration(s)).toBe(text));
  it("nothing for an unknown time", () => { expect(duration(null)).toBe(""); expect(hoursText(null)).toBe(""); });
  it.each([["3h 33m 59s", "3h 33m"], ["1d 12h 26m 3s", "36h 26m"], ["45s", "45s"], ["2h 0m 1s", "2h"], ["", ""]])("slicer time %s is %s", (raw, text) => expect(printTime(raw)).toBe(text));
});

describe("cleanName", () => {
  it.each([["Box p1 a035ab.gcode", "Box"], ["Box p2 a035ab.gcode", "Box · plate 2"], ["tag v2.gcode", "tag v2"], ["Soap p2 dish.GCODE", "Soap p2 dish"], ["Box", "Box"]])(
    "%s is %s", (raw, name) => expect(cleanName(raw)).toBe(name));
  it("is empty without a file", () => expect(cleanName(null)).toBe(""));
});
