import { fireEvent, render, screen } from "@testing-library/react";
import { PartLines } from "./PartLines";

const rows = () => screen.getAllByRole("listitem").map((li) => [...li.children].map((c) => c.textContent).join(" | "));
const disc = (i: number) => ({ name: `disc ${i}`, text: ["Walls 2", "Brim Off"] });

describe("PartLines", () => {
  it("puts parts with the same settings on one line, naming up to three", () => {
    render(<PartLines lines={[{ name: "barrel", text: ["Walls 2"] }, disc(1), disc(2), { name: "lid", text: ["Walls 2"] }]} />);
    expect(rows()).toEqual(["barrel, lid | Walls 2", "disc 1, disc 2 | Walls 2 · Brim Off"]);
  });

  it("counts a bigger group, and Show each part names them all", () => {
    render(<PartLines lines={[{ name: "barrel", text: ["Walls 4"] }, ...[1, 2, 3, 4].map(disc)]} />);
    expect(rows()).toEqual(["barrel | Walls 4", "4 parts | Walls 2 · Brim Off"]);
    fireEvent.click(screen.getByRole("button", { name: "Show each part" }));
    expect(rows()).toHaveLength(5);
    expect(rows()[4]).toBe("disc 4 | Walls 2 · Brim Off");
    fireEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(rows()).toHaveLength(2);
  });

  it("does not join parts whose areas differ", () => {
    render(<PartLines lines={[{ ...disc(1), areas: ["Rib: Walls 8"] }, disc(2)]} />);
    expect(rows()).toHaveLength(2);
    expect(rows()[0]).toContain("Rib: Walls 8");
    expect(screen.queryByRole("button")).toBeNull();   // nothing is hidden
  });

  it("shows the first five of many different lines", () => {
    render(<PartLines lines={[1, 2, 3, 4, 5, 6, 7].map((i) => ({ name: `p${i}`, text: [`Walls ${i}`] }))} />);
    expect(rows()).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: "Show each part" }));
    expect(rows()).toHaveLength(7);
  });
});
