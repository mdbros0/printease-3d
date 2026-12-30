import { FIT, zoomed } from "./useZoom";

it("zooms towards the finger and never leaves the box", () => {
  expect(zoomed(FIT, 2, [100, 0], [0, 0], [400, 200])).toEqual({ scale: 2, x: -100, y: 0 });
  expect(zoomed({ scale: 2, x: 0, y: 0 }, 1, [0, 0], [999, 999], [400, 200])).toEqual({ scale: 2, x: 200, y: 100 });
});

it("stays between fitted and five times", () => {
  expect(zoomed(FIT, 0.2, [50, 50], [30, 30], [400, 200])).toEqual(FIT);
  expect(zoomed(FIT, 50, [0, 0], [0, 0], [400, 200]).scale).toBe(5);
});
