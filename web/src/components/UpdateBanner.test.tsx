import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { UpdateBanner } from "./UpdateBanner";
import { updates } from "../update";

describe("UpdateBanner", () => {
  it("appears when a new version is waiting and reloads into it", async () => {
    const apply = vi.fn();
    render(<UpdateBanner />);
    expect(screen.queryByText("New version of PrintEase 3D")).toBeNull();
    act(() => updates.ready(apply));
    expect(screen.getByText("New version of PrintEase 3D")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(apply).toHaveBeenCalled();
  });

  it("can be put off with Later", async () => {
    render(<UpdateBanner />);
    act(() => updates.ready(() => {}));
    await userEvent.click(screen.getByRole("button", { name: "Later" }));
    expect(screen.queryByText("New version of PrintEase 3D")).toBeNull();
  });
});
