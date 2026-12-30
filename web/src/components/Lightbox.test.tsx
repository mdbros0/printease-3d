import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Lightbox } from "./Lightbox";

function Harness({ onClose }: { onClose: () => void }) {
  const [i, setI] = useState(0);
  return <Lightbox images={["https://x/a.jpg", "https://x/b.jpg", "https://x/c.jpg"]} index={i} onIndex={setI} onClose={onClose} />;
}

describe("Lightbox", () => {
  it("moves between pictures, wraps around and closes", async () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    expect(screen.getByText("1 / 3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next picture" }));
    expect(screen.getByText("2 / 3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Previous picture" }));
    await userEvent.click(screen.getByRole("button", { name: "Previous picture" }));
    expect(screen.getByText("3 / 3")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });

  it("has no arrows for a single picture", () => {
    render(<Lightbox images={["https://x/a.jpg"]} index={0} onIndex={() => {}} onClose={() => {}} />);
    expect(screen.queryByRole("button", { name: "Next picture" })).toBeNull();
    expect(screen.getByRole("button", { name: "Close picture" })).toBeInTheDocument();
  });
});
