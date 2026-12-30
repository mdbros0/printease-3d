import { fireEvent, render, screen } from "@testing-library/react";
import { PartsList } from "./PartsList";

describe("PartsList", () => {
  it("groups identical parts with a count and says how many parts there are", () => {
    render(<PartsList names={[...Array(16).fill("Eyes.stl"), ...Array(4).fill("Body.stl")]} />);
    expect(screen.getByText("20 parts · 2 different")).toBeInTheDocument();
    expect(screen.getByText("×16")).toBeInTheDocument();
    expect(screen.getByText("×4")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("collapses a long list of different parts behind Show all", () => {
    const names = Array.from({ length: 9 }, (_, i) => `part-${i}`);
    render(<PartsList names={names} />);
    expect(screen.queryByText("part-8")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show all 9" }));
    expect(screen.getByText("part-8")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(screen.queryByText("part-8")).toBeNull();
  });

  it("reads '1 part' for a single object", () => {
    render(<PartsList names={["scraper.stl"]} />);
    expect(screen.getByText("1 part")).toBeInTheDocument();
  });
});
