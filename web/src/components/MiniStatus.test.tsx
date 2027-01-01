import { act, render, screen } from "@testing-library/react";
import { MiniStatus } from "./feedback";
import type { PrinterState } from "../types";

const PRINTING = { online: true, state: "printing", progress: 29, remaining_s: 10860, filename: "box.gcode" } as PrinterState;
const scrollTo = (y: number) => act(() => { Object.defineProperty(window, "scrollY", { value: y, configurable: true }); window.dispatchEvent(new Event("scroll")); });
afterEach(() => scrollTo(0));

describe("the Printing bar", () => {
  it("is full at the top, and only a small line with progress and time once scrolled", () => {
    render(<MiniStatus status={PRINTING} onOpen={() => {}} />);
    const bar = () => screen.getByRole("button", { name: "Open printer" });
    expect(bar()).toHaveTextContent("Printing · box");
    scrollTo(200);
    expect(bar()).not.toHaveTextContent("box");
    expect(bar()).toHaveTextContent("29% · 3h 1m left");
    scrollTo(0);
    expect(bar()).toHaveTextContent("Printing · box");
  });

  it("still says Paused when small", () => {
    render(<MiniStatus status={{ ...PRINTING, state: "paused" }} onOpen={() => {}} />);
    scrollTo(200);
    expect(screen.getByRole("button", { name: "Open printer" })).toHaveTextContent("Paused · 29%");
  });

  it("keeps the same room on the page, so nothing jumps while it shrinks", () => {
    render(<MiniStatus status={PRINTING} onOpen={() => {}} />);
    const room = screen.getByTestId("mini-status");
    const before = room.className;
    scrollTo(200);
    expect(room.className).toBe(before);
    expect(before).toMatch(/\bh-14\b/);
  });
});
