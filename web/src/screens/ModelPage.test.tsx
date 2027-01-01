import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ModelPage } from "./ModelPage";
import { IDLE } from "../fixtures";
import { mockApi } from "../testing";

const fil = (i: number, c: string | null) => ({ index: i, colour: c, type: "PLA" });
const plate = (index: number, colours: number[], extra = {}) =>
  ({ index, name: `Plate ${index}`, objects: [`obj${index}`], colours, missing_colours: [], thumbnail: null, ...extra });
const MODEL = {
  id: "m1", name: "box", source: "phone", source_url: null, ext: "3mf", created: "2026-01-01", status: "ready", error: null,
  info: { kind: "bambu", app: "B", colours_known: true,
    filaments: [1, 2, 3, 4, 5, 6].map((i) => fil(i, `#${i}${i}${i}${i}${i}${i}`)),
    plates: [plate(1, [1, 2]), plate(2, [3]), plate(3, [1, 2, 3, 4, 5, 6]), plate(4, [1, 9], { missing_colours: [9] })],
    designer: { layer_height: "0.16" }, object_settings: { a: ["supports", "brim"], b: ["brim"] } },
  slices: [{ id: "s1", model_id: "m1", plate: 1, status: "done", error: null, created: "2026-01-02", finished: null,
             stats: { estimated_time: "1h 2m 3s", filament_g: "12.5" }, settings: null, tool_trays: null,
             layout_changed: false, printer_filename: null }],
};
const routes = (m: unknown = MODEL) => ({
  "GET /api/library/models/m1/defaults": { body: { process: "P", designer: {}, overrides: {} } },
  "GET /api/library/presets": { body: { process: ["P"], default: "P" } },
  "GET /api/library/models/m1": { body: m },
});
afterEach(() => vi.unstubAllGlobals());

describe("ModelPage past slices", () => {
  const slice = (id: string, p: number, created: string, status = "done") => ({ ...MODEL.slices[0], id, plate: p, created, status });
  const show = async (slices: unknown[]) => {
    mockApi(routes({ ...MODEL, slices }));
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await screen.findByText("Past slices");
    return screen.getAllByRole("button", { name: /^Plate \d.*Status/ });
  };

  it("marks the newest finished slice of each plate as Latest", async () => {
    const rows = await show([
      slice("a", 1, "2026-01-05T10:00:00", "failed"), slice("b", 1, "2026-01-04T10:00:00"),
      slice("c", 2, "2026-01-03T10:00:00"), slice("d", 1, "2026-01-02T10:00:00"),
    ]);
    expect(rows.map((r) => within(r).queryByText("Latest") !== null)).toEqual([false, true, true, false]);
  });

  it("shows when each slice was made", async () => {
    const [row] = await show([slice("a", 1, "2026-01-04T15:05:00")]);
    expect(within(row).getByText("Jan 4, 3:05 PM")).toBeInTheDocument();
  });
});

describe("ModelPage after a slice was opened", () => {
  it("reloads the list on the way back, so a new slice shows as Latest", async () => {
    const old = MODEL.slices[0];
    const table: Record<string, { body: unknown }> = { ...routes(), "GET /api/slices/s1": { body: old } };
    mockApi(table);
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: /^Plate 1.*Status/ }));
    table["GET /api/library/models/m1"] = { body: { ...MODEL, slices: [{ ...old, id: "s2", created: "2026-01-03" }, old] } };
    await userEvent.click((await screen.findAllByRole("button", { name: /back/i }))[0]);
    await waitFor(() => expect(screen.getAllByRole("button", { name: /^Plate 1.*Status/ })).toHaveLength(2));
    const rows = screen.getAllByRole("button", { name: /^Plate 1.*Status/ });
    expect(rows.map((r) => within(r).queryByText("Latest") !== null)).toEqual([true, false]);
  });
});

describe("ModelPage compare", () => {
  it("compares two picked slices", async () => {
    const s2 = { ...MODEL.slices[0], id: "s2", created: "2026-01-03", stats: { estimated_time: "1h 30m", filament_g: "15" } };
    mockApi(routes({ ...MODEL, slices: [s2, MODEL.slices[0]] }));
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Compare" }));
    const rows = screen.getAllByRole("button", { name: /^Plate 1.*Status/, pressed: false });
    expect(rows).toHaveLength(2);
    await userEvent.click(rows[0]);
    await userEvent.click(rows[1]);
    const dialog = await screen.findByRole("dialog", { name: "Compare slices" });
    expect(within(dialog).getByText("+2.5 g")).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog", { name: "Compare slices" })).toBeNull();
  });
});

describe("ModelPage delete", () => {
  it("deletes a past slice after confirming", async () => {
    const calls = mockApi({ ...routes(), "DELETE /api/slices/s1": { body: { ok: true } } });
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete slice of plate 1" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Yes, delete" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/slices/s1")).toBe(true));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Delete slice of plate 1" })).toBeNull());
  });

  it("clears the failed slices in one go and keeps the others", async () => {
    const failed = (id: string, plate: number) => ({ ...MODEL.slices[0], id, plate, status: "failed", stats: null, error: "x" });
    const calls = mockApi({ ...routes({ ...MODEL, slices: [failed("f1", 1), MODEL.slices[0], failed("f2", 2)] }),
      "DELETE /api/slices/f1": { body: { ok: true } }, "DELETE /api/slices/f2": { body: { ok: true } } });
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Clear failed (2)" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: /Clear failed/ })).toBeNull());
    expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual(["/api/slices/f1", "/api/slices/f2"]);
    expect(screen.getAllByRole("button", { name: /Delete slice of plate/ })).toHaveLength(1);
  });

  it("has no Clear failed button when nothing failed", async () => {
    mockApi(routes());
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await screen.findByRole("button", { name: /Plate 2/ });
    expect(screen.queryByRole("button", { name: /Clear failed/ })).toBeNull();
  });

  it("deletes the model and reports it", async () => {
    const onDeleted = vi.fn();
    const calls = mockApi({ ...routes(), "DELETE /api/library/models/m1": { body: { ok: true } } });
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} onDeleted={onDeleted} />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete this model" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Yes, delete" }));
    await waitFor(() => expect(onDeleted).toHaveBeenCalled());
    expect(calls.some((c) => c.method === "DELETE" && c.url === "/api/library/models/m1")).toBe(true);
  });

  it("leaves room under Delete this model, so the Slice bar never covers it", async () => {
    mockApi(routes());
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    const del = await screen.findByRole("button", { name: "Delete this model" });
    await screen.findByRole("button", { name: "Slice" });
    const room = screen.getAllByTestId("bar-room");
    expect(room).toHaveLength(1);
    expect(del.compareDocumentPosition(room[0]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows why a delete was refused", async () => {
    mockApi({ ...routes(), "DELETE /api/library/models/m1": { status: 409, body: { detail: "this model is busy" } } });
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete this model" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Yes, delete" }));
    expect(await screen.findByText("this model is busy")).toBeInTheDocument();
  });
});

describe("ModelPage", () => {
  it("lists plates, designer notes and past slices", async () => {
    mockApi(routes());
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    expect(await screen.findByRole("button", { name: /Plate 2/ })).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Plates" })).getAllByRole("button")).toHaveLength(4);
    expect(screen.getByText("Designer used 0.16 mm")).toBeInTheDocument();
    expect(screen.queryByText(/Not carried over/)).toBeNull();   // nothing was dropped
    expect(screen.getByTitle("Print time")).toHaveTextContent("1h 2m");
    expect(screen.getByTitle("Filament")).toHaveTextContent("12.5 g");
    expect(screen.getByTitle("Status")).toHaveTextContent("done");
  });

  it("names every designer setting that is really dropped, and only those", async () => {
    mockApi({ ...routes(), "GET /api/library/models/m1/dropped": { body: { dropped: [
      { where: "Whole model", names: ["Height ranges", "Outer wall speed"] }, { where: "Lid", names: ["Fuzzy skin"] }, { where: "Box", names: ["Fuzzy skin"] },
      { where: "A", names: ["Print order"] }, { where: "B", names: ["Hole size compensation"] }, { where: "C", names: ["Bridge flow"] }] } } });
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    const list = await screen.findByRole("list", { name: "Not carried over" });
    expect(list).toHaveTextContent("Whole model: Height ranges, Outer wall speed");
    expect(list).toHaveTextContent("Lid, Box: Fuzzy skin");   // parts that lost the same share a line
    expect(list).not.toHaveTextContent("Bridge flow");
    await userEvent.click(screen.getByRole("button", { name: "Show all 5" }));
    expect(list).toHaveTextContent("C: Bridge flow");
  });

  it("shows the designer's notes with their hints", async () => {
    mockApi({ ...routes(), "GET /api/library/models/m1/notes": { body: { title: "", designer: "DC93", text: "Da incollare",
      hints: [{ id: "glue", label: "Glue the parts together" }] } } });
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    expect(await screen.findByRole("region", { name: "From the designer" })).toHaveTextContent("Glue the parts together");
  });

  it("picking plate 3 shows its colours and the exact 6-colour warning", async () => {
    mockApi(routes());
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    expect(screen.queryByText(/CANVAS has 4/)).toBeNull();
    await userEvent.click(await screen.findByRole("button", { name: /Plate 3/ }));
    expect(screen.getByText("This plate uses 6 colours; CANVAS has 4.")).toBeInTheDocument();
    expect(await screen.findByLabelText("Colour 6 slot")).toBeInTheDocument();
  });

  it("warns about a colour missing from the file", async () => {
    mockApi(routes());
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: /Plate 4/ }));
    expect(screen.getByText("Colour 9 has no filament in the file; it prints with the slot you pick.")).toBeInTheDocument();
  });

  it("warns when the file does not say its colours", async () => {
    mockApi(routes({ ...MODEL, info: { ...MODEL.info, colours_known: false } }));
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    expect(await screen.findByText("This file doesn't say its colours; pick a slot for it.")).toBeInTheDocument();
  });
});

describe("ModelPage combine", () => {
  it("offers Combine plates on a model with 2+ plates and opens the result", async () => {
    mockApi({ ...routes(), "POST /api/library/combine": { body: { model: { ...MODEL, id: "c1", name: "box – combined" }, sources: [] } } });
    const opened = vi.fn();
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} onOpenModel={opened} />);
    await userEvent.click(await screen.findByRole("button", { name: "Combine plates" }));
    const sheet = screen.getByRole("dialog", { name: "Combine plates" });
    await userEvent.click(within(sheet).getByRole("checkbox", { name: "box · Plate 1" }));
    await userEvent.click(within(sheet).getByRole("checkbox", { name: "box · Plate 2" }));
    await waitFor(() => expect(within(sheet).getByRole("button", { name: "Combine" })).toBeEnabled());
    await userEvent.click(within(sheet).getByRole("button", { name: "Combine" }));
    await userEvent.click(await within(sheet).findByRole("button", { name: "Open box – combined" }));
    expect(opened).toHaveBeenCalledWith("c1");
  });

  it("has no Combine plates on a one-plate model", async () => {
    mockApi(routes({ ...MODEL, info: { ...MODEL.info, plates: [plate(1, [1])] } }));
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await screen.findByRole("group", { name: "Plates" });
    expect(screen.queryByRole("button", { name: "Combine plates" })).toBeNull();
  });
});

describe("ModelPage of a combined model", () => {
  const AGAIN = "POST /api/library/models/m1/combined/again";
  it("combines the same plates again and opens the new model", async () => {
    const calls = mockApi({ ...routes({ ...MODEL, combined: true }), [AGAIN]: { body: { model: { id: "m2" } } } });
    const onOpen = vi.fn();
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} onOpenModel={onOpen} />);
    await userEvent.click(await screen.findByRole("button", { name: "Combine again" }));
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith("m2"));
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });
  it("says why when that fails", async () => {
    mockApi({ ...routes({ ...MODEL, combined: true }), [AGAIN]: { status: 409, body: { detail: "Head is no longer in the library" } } });
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Combine again" }));
    expect(await screen.findByText("Head is no longer in the library")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Combine again" })).toBeEnabled();
  });
  it("other models have no such button", async () => {
    mockApi(routes());
    render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} />);
    await screen.findByText("Past slices");
    expect(screen.queryByRole("button", { name: "Combine again" })).toBeNull();
  });
});

describe("ModelPage while the laptop is still working", () => {
  const AGAIN = "POST /api/library/models/m1/combined/again";
  const GET = "GET /api/library/models/m1";
  const page = (extra = {}) => render(<ModelPage modelId="m1" status={IDLE} onBack={() => {}} {...extra} />);
  const busy = { busy: true, model_id: null, error: null };

  it("opens by itself once the file has been read", async () => {
    const table: Record<string, { body: unknown }> = { ...routes({ ...MODEL, status: "reading", info: null, slices: [] }) };
    mockApi(table);
    page({ initialPlate: 2 });
    expect(await screen.findByText("Reading…")).toBeInTheDocument();
    table[GET] = { body: MODEL };
    expect(await screen.findByRole("button", { name: "Plate 2" }, { timeout: 4000 })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByText("Reading…")).toBeNull();
  });

  it("still shows Combining after leaving and coming back, then offers the copy", async () => {
    const table: Record<string, { body: unknown }> = { ...routes({ ...MODEL, combined: true, rebuild: busy }) };
    mockApi(table);
    const onOpenModel = vi.fn(), refreshed = vi.fn();
    window.addEventListener("printhub:refresh", refreshed);
    page({ onOpenModel });
    expect(await screen.findByRole("button", { name: "Combining…" })).toBeDisabled();
    table[GET] = { body: { ...MODEL, combined: true, rebuild: { busy: false, model_id: "m2", error: null } } };
    await userEvent.click(await screen.findByRole("button", { name: "Open the new copy" }, { timeout: 4000 }));
    window.removeEventListener("printhub:refresh", refreshed);
    expect(refreshed).toHaveBeenCalled();
    expect(onOpenModel).toHaveBeenCalledWith("m2");
    expect(screen.getByRole("button", { name: "Combine again" })).toBeEnabled();
  });

  it("shows a failure that happened while away", async () => {
    mockApi(routes({ ...MODEL, combined: true, rebuild: { busy: false, model_id: null, error: "Does not fit" } }));
    page();
    expect(await screen.findByText("Does not fit")).toBeInTheDocument();
  });

  it("does not pull you to the new model once you have left", async () => {
    let finish = () => {};
    mockApi({ ...routes({ ...MODEL, combined: true }) });
    const plain = window.fetch;
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) => (`${init?.method ?? "GET"} ${url}` === AGAIN
      ? new Promise((r) => { finish = () => r(new Response(JSON.stringify({ model: { id: "m2", name: "Head (rebuilt)" } }))); }) : plain(url, init)));
    const onOpenModel = vi.fn(), refreshed = vi.fn();
    window.addEventListener("printhub:refresh", refreshed);
    const { unmount } = page({ onOpenModel });
    await userEvent.click(await screen.findByRole("button", { name: "Combine again" }));
    unmount();
    finish();
    await waitFor(() => expect(refreshed).toHaveBeenCalled());
    window.removeEventListener("printhub:refresh", refreshed);
    expect(onOpenModel).not.toHaveBeenCalled();
  });

  it("keeps waiting when only the phone lost the connection", async () => {
    const table: Record<string, { status?: number; body: unknown }> = { ...routes({ ...MODEL, combined: true }) };
    table[AGAIN] = { status: 502, body: { detail: "Network lost" } };
    mockApi(table);
    page();
    const button = await screen.findByRole("button", { name: "Combine again" });
    table[GET] = { body: { ...MODEL, combined: true, rebuild: busy } };
    await userEvent.click(button);
    expect(await screen.findByRole("button", { name: "Combining…" })).toBeDisabled();
    await waitFor(() => expect(screen.queryByText("Network lost")).toBeNull());
  });
});
