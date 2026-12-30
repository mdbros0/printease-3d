import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AddModelSheet } from "./AddModelSheet";
import { mockApi } from "../testing";

const PAGE = "https://www.printables.com/model/5";
const m = (id: string, name: string, source_url: string | null) => ({ id, name, source_url, status: "ready" });
const MODELS = [m("h", "Base", PAGE), m("a", "Lid", PAGE), m("b", "Hinge", PAGE), m("c", "Cube", null), m("d", "Pin", PAGE)];

describe("AddModelSheet", () => {
  it("adds several at once, with the same design first and selectable in one tap", async () => {
    mockApi({ "GET /api/library/models": { body: MODELS } });
    const onAdd = vi.fn();
    render(<AddModelSheet open current={MODELS[0]} onPlate={["d"]} onAdd={onAdd} onClose={() => {}} />);
    expect(await screen.findByText("From the same design")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pin" })).not.toBeInTheDocument();   // already on the plate
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    await userEvent.click(screen.getByRole("button", { name: "Cube" }));
    await userEvent.click(screen.getByRole("button", { name: "Add 3" }));
    expect(onAdd.mock.calls[0][0].map((x: { id: string }) => x.id)).toEqual(["a", "b", "c"]);
  });
});
