import { openSystemPip, takeFrame } from "./systemPip";

const jpeg = (n: number) => [0xff, 0xd8, n, 0xff, 0x00, n, 0xff, 0xd9];

it("takes the newest whole frame and keeps the unfinished tail", () => {
  const { frame, rest } = takeFrame(new Uint8Array([1, 2, ...jpeg(1), 9, ...jpeg(2), 0xff, 0xd8, 3]));
  expect([...frame!]).toEqual(jpeg(2));
  expect([...rest]).toEqual([0xff, 0xd8, 3]);
});

it("has no frame until one is complete", () => {
  expect(takeFrame(new Uint8Array([0xff, 0xd8, 5])).frame).toBeNull();
});

it("says no where the browser cannot do it, so the in-app player is used", async () => {
  expect(await openSystemPip()).toBeNull();
});
