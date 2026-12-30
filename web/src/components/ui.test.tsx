import { fireEvent, render, screen } from "@testing-library/react";
import { Sheet, Tabs } from "./ui";

describe("Sheet", () => {
  it("closes with X, a tap outside and Esc, not a tap inside", () => {
    const close = vi.fn();
    render(<Sheet label="Demo" title="Demo" onClose={close}><p>Body</p></Sheet>);
    fireEvent.click(screen.getByText("Body"));
    expect(close).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(screen.getByRole("dialog").parentElement!);
    expect(close).toHaveBeenCalledTimes(3);
  });

  it("Esc closes only the top one of two", () => {
    const under = vi.fn(), top = vi.fn();
    const both = (open: boolean) => <><Sheet label="Under" title="Under" onClose={under} />{open && <Sheet over label="Top" title="Top" onClose={top} />}</>;
    const { rerender } = render(both(true));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(top).toHaveBeenCalledTimes(1);
    expect(under).not.toHaveBeenCalled();
    rerender(both(false));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(under).toHaveBeenCalledTimes(1);
  });
});

it("Tabs marks the open one and reports a tap", () => {
  const pick = vi.fn();
  render(<Tabs label="T" value="a" options={[["a", "A"], ["b", "B"]] as const} onChange={pick} />);
  expect(screen.getByRole("tab", { name: "A" })).toHaveAttribute("aria-selected", "true");
  fireEvent.click(screen.getByRole("tab", { name: "B" }));
  expect(pick).toHaveBeenCalledWith("b");
});
