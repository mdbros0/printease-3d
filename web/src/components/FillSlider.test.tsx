import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FillSlider } from "./ui";

function Harness({ initial, onCommit }: { initial: number; onCommit: () => void }) {
  const [v, setV] = useState(initial);
  return <FillSlider label="Part fan" value={v} onChange={setV} onCommit={onCommit} />;
}

describe("FillSlider", () => {
  it("fills to the value percentage", () => {
    render(<FillSlider label="Part fan" value={68} onChange={() => {}} onCommit={() => {}} />);
    expect(screen.getByTestId("fill-bar")).toHaveStyle({ width: "68%" });
    expect(screen.getByText("68%")).toBeInTheDocument();
  });

  it("shows Off at 0 and hides the handle", () => {
    render(<FillSlider label="Part fan" value={0} onChange={() => {}} onCommit={() => {}} />);
    expect(screen.getByText("Off")).toBeInTheDocument();
    expect(screen.queryByTestId("fill-handle")).toBeNull();
  });

  it("onChange reports the new value and ArrowRight commits", async () => {
    const onCommit = vi.fn();
    render(<Harness initial={50} onCommit={onCommit} />);
    screen.getByRole("slider", { name: "Part fan" }).focus();
    onCommit.mockClear();
    await userEvent.keyboard("{ArrowRight}");
    expect(onCommit).toHaveBeenCalledTimes(1);
    fireEvent.change(screen.getByRole("slider", { name: "Part fan" }), { target: { value: "70" } });
    expect(screen.getByText("70%")).toBeInTheDocument();
  });
});
