import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { PartsSheet } from "./PartsSheet";
import type { PartsFile } from "./parts";
import type { PartEdit } from "./PlateView";

const at = (x: number) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, 50, 0, 1];
const mk = (id: string, name: string, x: number) => ({ id, object_id: id, name, colours: [1], transform: at(x), bbox: [x, 50, 0, x + 30.84, 68.5, 17.1], tris: 12, offset: 0, count: 0 });
const file: PartsFile = { origin: [0, 0], parts: [mk("1#0", "Lid", 10), mk("2#0", "Base", 60), mk("3#0", "Clip", 110)], positions: new Float32Array(0), colours: new Uint8Array(0) };

function Harness({ onEdit = () => {}, onArrange = () => {}, onDone = () => {} }: { onEdit?: (id: string) => void; onArrange?: () => void; onDone?: () => void }) {
  const [edits, setEdits] = useState<Record<string, PartEdit>>(Object.fromEntries(file.parts.map((p) => [p.id, { include: true, transform: p.transform }])));
  return <PartsSheet open file={file} edits={edits} onChange={setEdits} onEdit={onEdit} onArrange={onArrange} onClose={onDone} />;
}

describe("PartsSheet", () => {
  it("None then one checked says 1 of 3 will print; All brings them back", async () => {
    render(<Harness />);
    expect(screen.getByText("Parts · 3 of 3 will print")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "None" }));
    expect(screen.getByText("Parts · 0 of 3 will print")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Base" }));
    expect(screen.getByText("Parts · 1 of 3 will print")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Base" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Lid" })).not.toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    expect(screen.getByText("Parts · 3 of 3 will print")).toBeInTheDocument();
  });

  it("lists each part's size and opens the editor on that part with Pose", async () => {
    const onEdit = vi.fn();
    render(<Harness onEdit={onEdit} />);
    expect(screen.getAllByText("30.8 × 18.5 × 17.1 mm")).toHaveLength(3);
    await userEvent.click(screen.getAllByRole("button", { name: "Pose" })[1]);
    expect(onEdit).toHaveBeenCalledWith("2#0");
  });

  it("warns when nothing will print, and Auto-arrange and Done call back", async () => {
    const onArrange = vi.fn(), onDone = vi.fn();
    render(<Harness onArrange={onArrange} onDone={onDone} />);
    await userEvent.click(screen.getByRole("button", { name: "None" }));
    expect(screen.getByText("Pick at least one part to print")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Auto-arrange" }));
    expect(onArrange).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(onDone).toHaveBeenCalled();
  });

  it("groups copies, steps the count and offers a reset", async () => {
    const copies = [mk("1#0", "Ring", 10), mk("1#1", "Ring", 40), mk("1#2", "Ring", 70), mk("2#0", "Lid", 110)];
    const f: PartsFile = { ...file, parts: copies };
    const onCount = vi.fn(), onReset = vi.fn();
    function H() {
      const [edits, setEdits] = useState<Record<string, PartEdit>>(Object.fromEntries(f.parts.map((p) => [p.id, { include: true, transform: p.transform }])));
      return <PartsSheet open file={f} edits={edits} onChange={setEdits} onEdit={() => {}} onArrange={() => {}} onClose={() => {}}
        copies={{ own: { "1": 1, "2": 1 }, onCount, onReset }} />;
    }
    render(<H />);
    expect(screen.getByText("Ring ×3")).toBeInTheDocument();
    expect(screen.getByText(/3 of 3 printing/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "More Ring" }));
    expect(onCount).toHaveBeenCalledWith("1", 4);
    await userEvent.click(screen.getByRole("button", { name: "Fewer Ring" }));
    expect(onCount).toHaveBeenCalledWith("1", 2);
    expect(screen.getByRole("button", { name: "Fewer Lid" })).toBeDisabled();   // a plate's own part cannot go below 1
    expect(screen.queryByRole("checkbox", { name: "Ring 2" })).toBeNull();      // collapsed until asked for
    await userEvent.click(screen.getByRole("button", { name: "Show each Ring" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Ring 2" }));
    expect(screen.getByText(/2 of 3 printing/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reset copies" }));
    expect(onReset).toHaveBeenCalled();
  });

  it("disables the steppers while arranging", () => {
    render(<PartsSheet open file={file} edits={Object.fromEntries(file.parts.map((p) => [p.id, { include: true, transform: p.transform }]))}
      onChange={() => {}} onEdit={() => {}} onArrange={() => {}} onClose={() => {}} copies={{ own: {}, busy: true, onCount: () => {} }} />);
    expect(screen.getByRole("button", { name: "More Lid" })).toBeDisabled();
    expect(screen.getAllByText("Arranging…").length).toBeGreaterThan(0);
  });

  it("shows an added model with its filament choice and a Remove button, and offers Add model", async () => {
    const f: PartsFile = { ...file, parts: [mk("1#0", "Lid", 10), { ...mk("+0123456789ab#0", "Bar", 60), object_id: "+0123456789ab" }] };
    const onColour = vi.fn(), removeModel = vi.fn(), addModel = vi.fn();
    render(<PartsSheet open file={f} edits={Object.fromEntries(f.parts.map((p) => [p.id, { include: true, transform: p.transform }]))} onChange={() => {}}
      onEdit={() => {}} onArrange={() => {}} onClose={() => {}}
      copies={{ own: { "1": 1 }, onCount: () => {}, addModel, removeModel, filaments: [{ t: 1, color: "#fff" }, { t: 2, color: "#000" }], colourOf: () => 1, onColour }} />);
    expect(screen.getByText(/added model/)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Bar filament"), "2");
    expect(onColour).toHaveBeenCalledWith("+0123456789ab", 2);
    await userEvent.click(screen.getByRole("button", { name: "Remove Bar" }));
    expect(removeModel).toHaveBeenCalledWith("+0123456789ab");
    await userEvent.click(screen.getByRole("button", { name: "Add model to this plate" }));
    expect(addModel).toHaveBeenCalled();
  });
});
