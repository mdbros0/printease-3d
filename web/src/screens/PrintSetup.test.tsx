import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { PrintSetup } from "./PrintSetup";
import { loadParts } from "../editor/parts";
import { IDLE, OFFLINE } from "../fixtures";
import { mockApi, setDesktop } from "../testing";
import type { Model } from "../library";

const h = vi.hoisted(() => {
  const at = (x: number, y: number) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, 0, 1];
  const part = (id: string, name: string, x: number) => ({ id, object_id: id.split("#")[0], name, colours: [1], transform: at(x, 50),
    bbox: [x, 50, 0, x + 20, 70, 10], tris: 1, offset: 0, count: 0 });
  const flat = { origin: [0, 0], parts: [{ id: "+", object_id: "+", name: "Bar", colours: [1], transform: at(128, 128), bbox: [108, 123, 0, 148, 133, 8], tris: 1, offset: 0, count: 0 }],
    positions: new Float32Array(0), colours: new Uint8Array(0) };
  return { at, flat, file: { origin: [0, 0], parts: [part("1#0", "Lid", 10), part("2#0", "Base", 100)], positions: new Float32Array(0), colours: new Uint8Array(0) } };
});
vi.mock("../editor/parts", async (orig) => ({ ...(await orig<object>()), loadParts: vi.fn(async () => h.file),
  loadFlat: vi.fn(async (id: string) => { if (id === "multi") throw new Error("multicolour models cannot be combined yet"); return h.flat; }),
  loadMarks: vi.fn(async (url: string) => ({ url })) }));
vi.mock("../editor/PlateView", () => ({ PlateView: ({ edits, marks }: { edits: unknown; marks?: unknown }) => <div data-testid="plate-view" data-edits={JSON.stringify(edits)} data-marks={JSON.stringify(marks ?? null)} /> }));

const MODEL: Model = {
  id: "m1", name: "box", source: "phone", source_url: null, ext: "3mf", created: "2026-01-01", status: "ready", error: null,
  info: { kind: "bambu", app: "BambuStudio", colours_known: true,
    filaments: [{ index: 1, colour: "#ffffff", type: "PLA" }, { index: 2, colour: "#000000", type: "PLA" }, { index: 3, colour: "#ff0000", type: "PLA" }],
    plates: [
      { index: 1, name: "P1", objects: [], colours: [1, 2], missing_colours: [], thumbnail: null },
      { index: 2, name: "P2", objects: [], colours: [1, 2, 3], missing_colours: [], thumbnail: null }] },
};
const PROCESS = "0.20 Balanced – PrintEase";
const DISPLAY = "0.16 Display – PrintEase";
const PRESET = { layer_height: 0.2, wall_loops: 3, sparse_infill_density: 15, supports: false, support_style: "grid", support_on_build_plate_only: false };
const SPEC = {
  groups: [["quality", "Quality"], ["strength", "Strength"], ["support", "Support"]],
  settings: [
    { id: "layer_height", group: "quality", label: "Layer height", kind: "stepper", unit: "mm", min: 0.08, max: 0.32, step: 0.04, choices: [] },
    { id: "wall_loops", group: "strength", label: "Walls", kind: "stepper", unit: "", min: 1, max: 10, step: 1, choices: [] },
    { id: "sparse_infill_density", group: "strength", label: "Infill", kind: "stepper", unit: "%", min: 0, max: 100, step: 5, choices: [] },
    { id: "supports", group: "support", label: "Supports", kind: "toggle", unit: "", min: null, max: null, step: null, choices: [] },
    { id: "support_style", group: "support", label: "Support style", kind: "choice", unit: "", min: null, max: null, step: null,
      choices: [["grid", "Grid"], ["snug", "Snug"], ["trees", "Trees"]] },
  ],
};
const ROW = { id: "s1", model_id: "m1", plate: 1, status: "queued" };
const defaults = (extra = {}) => ({ process: PROCESS, designer: {}, overrides: PRESET, preset_values: PRESET, setup: null, suggested_newer: false, ...extra });
const routes = (extra = {}, d = {}) => ({
  "GET /api/library/models/m1/defaults": { body: defaults(d) },
  "GET /api/settings/spec": { body: SPEC },
  "GET /api/settings/presets": { body: [] },
  "GET /api/settings/preset-values": { body: { process: "0.12 Fine", values: { ...PRESET, layer_height: 0.12 } } },
  "GET /api/library/presets": { body: { process: ["0.12 Fine", PROCESS, DISPLAY], default: PROCESS } },
  "PUT /api/library/models/m1/plates/1/setup": { body: { setup: {}, updated: "x" } },
  ...extra,
});
const sliceRoute = { "POST /api/library/models/m1/slices": { status: 202, body: ROW } };
const STL_MODEL: Model = { ...MODEL, info: { ...MODEL.info!, kind: "stl", plates: [{ ...MODEL.info!.plates[0], index: 1 }] } };
const open = async (plate = 1, status = IDLE, onSliced = () => {}, model: Model = MODEL) => {
  render(<PrintSetup model={model} plate={plate} status={status} onSliced={onSliced} />);
  await screen.findByRole("button", { name: "Slice" });
};
const post = (calls: { method: string; url: string; body: any }[]) => calls.find((c) => c.method === "POST" && c.url.endsWith("/slices"))!.body;
afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

describe("PrintSetup", () => {
  it("shows the 3D view loading while a big model's parts download, so it does not look stuck", async () => {
    const { loadParts } = await import("../editor/parts");
    let finish!: (f: never) => void;
    vi.mocked(loadParts).mockImplementationOnce(() => new Promise((r) => { finish = r as (f: never) => void; }));
    mockApi(routes());
    await open();
    expect(screen.getByRole("status", { name: "Loading 3D view" })).toBeInTheDocument();
    expect(screen.queryByTestId("plate-view")).toBeNull();
    finish(h.file as never);
    expect(await screen.findByTestId("plate-view")).toBeInTheDocument();
    expect(screen.queryByRole("status", { name: "Loading 3D view" })).toBeNull();
  });

  it("says when the 3D view could not load and can try again", async () => {
    const { loadParts } = await import("../editor/parts");
    vi.mocked(loadParts).mockRejectedValueOnce(new Error("Parts request failed (500)"));
    mockApi(routes());
    await open();
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByTestId("plate-view")).toBeInTheDocument();
  });

  it("slices quietly on open when the Me setting is on, and not when it is off", async () => {
    localStorage.setItem("printhub.autoslice", "1");
    const calls = mockApi(routes(sliceRoute));
    const onSliced = vi.fn();
    await open(1, IDLE, onSliced);
    await waitFor(() => expect(calls.filter((c) => c.method === "POST").length).toBe(1));
    expect(onSliced).not.toHaveBeenCalled(); // stays on the setup screen
    localStorage.clear();
    const off = mockApi(routes(sliceRoute));
    await open();
    expect(off.some((c) => c.method === "POST")).toBe(false);
  });

  it("takes its initial values from /defaults", async () => {
    mockApi(routes());
    await open();
    expect(screen.getByRole("radio", { name: /^Everyday/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /^Display/ })).not.toBeChecked();
    expect(screen.queryByRole("radio", { name: "Draft" })).toBeNull();   // no layer-height chips any more
    expect(screen.getByLabelText("Process")).toHaveValue(PROCESS);
    expect(screen.getByRole("switch", { name: "Supports" })).not.toBeChecked();
    expect(screen.getByText("No changes · 0.20 mm · 3 walls · 15%")).toBeInTheDocument();
  });

  it("Everyday and Display pick the process, not a layer height; the request carries it", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open();
    await userEvent.click(screen.getByRole("radio", { name: /^Display/ }));
    expect(screen.getByRole("radio", { name: /^Display/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /^Everyday/ })).not.toBeChecked();
    expect(screen.getByLabelText("Process")).toHaveValue(DISPLAY);
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/slices"))).toBe(true));
    expect(post(calls).process).toBe(DISPLAY);
    expect(post(calls).overrides ?? {}).not.toHaveProperty("layer_height");
  });

  it("warns when an override changes the preset's layer height, and Undo puts it back", async () => {
    const calls = mockApi(routes(sliceRoute, { setup: { process: PROCESS, overrides: { layer_height: 0.28 } } }));
    await open();
    expect(screen.getByText("Layer height changed from the preset")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo layer height" }));
    expect(screen.queryByText("Layer height changed from the preset")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/slices"))).toBe(true));
    expect(post(calls).overrides ?? {}).not.toHaveProperty("layer_height");
  });

  it("small parts (under 15 x 15 mm) get a 3 mm brim as a suggestion that can be turned off", async () => {
    const small = { ...h.file, parts: h.file.parts.map((p, i) => ({ ...p, bbox: [i * 20, 0, 0, i * 20 + 12, 14, 5] })) };
    vi.mocked(loadParts).mockResolvedValueOnce(small as never);
    const calls = mockApi(routes(sliceRoute));
    await open();
    expect(await screen.findByText(/Brim on: small parts/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/slices"))).toBe(true));
    expect(post(calls).overrides).toMatchObject({ brim_type: "outer_only", brim_width: 3 });
    await userEvent.click(screen.getByRole("button", { name: "Turn off brim" }));
    expect(screen.queryByText(/Brim on: small parts/)).toBeNull();
  });

  it("one small part next to big ones is enough for the brim", async () => {
    const mixed = { ...h.file, parts: h.file.parts.map((p, i) => (i === 0 ? { ...p, bbox: [0, 0, 0, 12, 14, 5] } : p)) };
    vi.mocked(loadParts).mockResolvedValueOnce(mixed as never);
    mockApi(routes(sliceRoute));
    await open();
    expect(await screen.findByText(/Brim on: small parts/)).toBeInTheDocument();
    expect(screen.getByText(/Some parts are under 15 × 15 mm/)).toBeInTheDocument();
  });

  it("does not add a brim when every part is 15 mm or bigger", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open();                                     // the default parts are 20 x 20 mm
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/slices"))).toBe(true));
    expect(post(calls).overrides ?? {}).not.toHaveProperty("brim_type");
    expect(screen.queryByText(/Brim on: small parts/)).toBeNull();
  });

  it("the supports toggle updates the summary and the request", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open();
    expect(screen.getByText("Off")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: "Supports" }));
    expect(screen.getByRole("switch", { name: "Supports" })).toBeChecked();
    expect(screen.getByText("On · Grid")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(post(calls).overrides).toEqual({ supports: true });
  });

  it("the supports row opens Advanced settings at the Support group", async () => {
    mockApi(routes());
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Supports settings" }));
    const sheet = screen.getByRole("dialog", { name: "Advanced settings" });
    expect(within(sheet).getByRole("radiogroup", { name: "Support style" })).toBeInTheDocument();
    expect(within(sheet).queryByLabelText("Increase Walls")).toBeNull();
  });

  it("Advanced shows the override count after a stepper change and Reset clears it", async () => {
    mockApi(routes());
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Advanced settings" }));
    const sheet = screen.getByRole("dialog", { name: "Advanced settings" });
    await userEvent.click(within(sheet).getByRole("button", { name: /Strength/ }));
    await userEvent.click(within(sheet).getByLabelText("Increase Walls"));
    expect(within(sheet).getByText("1 change")).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Reset" }));
    expect(within(sheet).getByText("No changes")).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole("button", { name: "Done" }));
    expect(screen.getByText(/^No changes · /)).toBeInTheDocument();
  });

  it("Save current posts name, process and overrides", async () => {
    const calls = mockApi(routes({ "POST /api/settings/presets": { status: 201, body: { id: 1, name: "Tall", process: PROCESS, overrides: {}, created: "x" } } },
      { setup: { process: PROCESS, overrides: { layer_height: 0.12 } } }));
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Advanced settings" }));
    await userEvent.click(screen.getByRole("button", { name: "Save current" }));
    await userEvent.type(screen.getByLabelText("Preset name"), "Tall");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/settings/presets")).toBe(true));
    expect(calls.find((c) => c.url === "/api/settings/presets" && c.method === "POST")!.body)
      .toEqual({ name: "Tall", process: PROCESS, overrides: { layer_height: 0.12 } });
  });

  it("applying a saved preset sets the process and overrides", async () => {
    const saved = { id: 7, name: "Fine walls", process: "0.12 Fine", overrides: { wall_loops: 5 }, created: "x" };
    const calls = mockApi(routes({ "GET /api/settings/presets": { body: [saved] }, ...sliceRoute }));
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Advanced settings" }));
    await userEvent.click(screen.getByRole("button", { name: /Saved presets/ }));
    await userEvent.click(screen.getByRole("button", { name: "Apply Fine walls" }));
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.getByLabelText("Process")).toHaveValue("0.12 Fine");
    await waitFor(() => expect(calls.some((c) => c.url.startsWith("/api/settings/preset-values"))).toBe(true));
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(post(calls)).toMatchObject({ process: "0.12 Fine", overrides: { wall_loops: 5 } });
  });

  it("single colour sends every colour to the chosen slot", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open(2);
    await userEvent.click(screen.getByRole("radio", { name: "Single colour" }));
    expect(screen.queryByLabelText("Colour 1 slot")).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Single colour slot"), "2");
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(post(calls).slots).toEqual({ "1": 2, "2": 2, "3": 2 });
  });

  it("omits parts when nothing was edited, and sends them after Arrange moves a part", async () => {
    const moved = h.at(60, 80);
    const calls = mockApi(routes({
      ...sliceRoute,
      "POST /api/library/models/m1/plates/1/arrange": { body: { parts: [
        { id: "1#0", include: true, transform: moved }, { id: "2#0", include: true, transform: h.file.parts[1].transform }] } },
    }));
    await open();
    expect(await screen.findByText("Parts · 2 of 2")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/slices"))).toBe(true));
    expect("parts" in post(calls)).toBe(false);

    await userEvent.click(screen.getByRole("button", { name: "Arrange" }));
    await waitFor(() => expect(screen.getByTestId("plate-view").dataset.edits).toContain("60"));
    expect(calls.find((c) => c.url.endsWith("/arrange"))!.body.parts[0]).toEqual({ id: "1#0", include: true, transform: h.file.parts[0].transform });
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith("/slices")).length).toBe(2));
    const second = calls.filter((c) => c.url.endsWith("/slices"))[1].body;
    expect(second.parts).toEqual([{ id: "1#0", include: true, transform: moved }, { id: "2#0", include: true, transform: h.file.parts[1].transform }]);
  });

  it("copies: the stepper adds copies, arranges them by itself and slices them all", async () => {
    const calls = mockApi(routes({
      ...sliceRoute,
      "POST /api/library/models/m1/plates/1/arrange": { body: { parts: [
        { id: "1#0", include: true, transform: h.at(20, 20) }, { id: "2#0", include: true, transform: h.file.parts[1].transform },
        { id: "1#1", include: true, transform: h.at(60, 20) }, { id: "1#2", include: true, transform: h.at(100, 20) }], unplaced: [] } },
    }));
    await open();
    await userEvent.click(await screen.findByRole("button", { name: "Manage" }));
    const sheet = screen.getByRole("dialog", { name: "Parts" });
    await userEvent.click(within(sheet).getByRole("button", { name: "More Base" })); // 1# or 2#: whichever object the first row is
    await userEvent.click(within(sheet).getByRole("button", { name: "Done" }));
    expect(await screen.findByText("Parts · 3 of 3")).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/arrange"))).toBe(true), { timeout: 3000 });
    const sent = calls.find((c) => c.url.endsWith("/arrange"))!.body.parts;
    expect(sent).toHaveLength(3);
    expect(sent.filter((p: { id: string }) => p.id.startsWith("2#"))).toHaveLength(2);   // Base is object 2: one more copy
  });

  it("copies that do not fit are said plainly and kept off the plate", async () => {
    const calls = mockApi(routes({
      ...sliceRoute,
      "POST /api/library/models/m1/plates/1/arrange": { body: { parts: [
        { id: "1#0", include: true, transform: h.at(20, 20) }, { id: "2#0", include: true, transform: h.file.parts[1].transform },
        { id: "2#1", include: false, transform: h.file.parts[1].transform }], unplaced: ["2#1"] } },
    }));
    await open();
    await userEvent.click(await screen.findByRole("button", { name: "Manage" }));
    await userEvent.click(within(screen.getByRole("dialog", { name: "Parts" })).getByRole("button", { name: "More Base" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/arrange"))).toBe(true), { timeout: 3000 });
    expect((await screen.findAllByText(/2 of 3 fit on the plate/)).length).toBeGreaterThan(0);
  });

  it("print together: the other files join the plate on opening, once, and are arranged", async () => {
    const BAR = "0123456789ab";
    const calls = mockApi(routes({
      "POST /api/library/models/m1/plates/1/arrange": { body: { parts: [
        { id: "1#0", include: true, transform: h.at(20, 20) }, { id: "2#0", include: true, transform: h.file.parts[1].transform },
        { id: `+${BAR}#0`, include: true, transform: h.at(60, 20) }], unplaced: [] } },
    }));
    const done = vi.fn();
    render(<PrintSetup model={MODEL} plate={1} status={IDLE} onSliced={() => {}} together={[{ id: BAR, name: "Bar" }]} onTogether={done} />);
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/arrange"))).toBe(true), { timeout: 3000 });
    expect(calls.find((c) => c.url.endsWith("/arrange"))!.body.parts.map((p: { id: string }) => p.id)).toEqual(["1#0", "2#0", `+${BAR}#0`]);
    expect(done).toHaveBeenCalledTimes(1);
  });

  it("adds another model: it joins the plate, is arranged, and the slice sends it", async () => {
    const BAR = "0123456789ab";
    const calls = mockApi(routes({
      ...sliceRoute,
      "GET /api/library/models": { body: [{ ...MODEL, id: BAR, name: "Bar" }, { ...MODEL, id: "multi", name: "Two colours" }] },
      "POST /api/library/models/m1/plates/1/arrange": { body: { parts: [
        { id: "1#0", include: true, transform: h.at(20, 20) }, { id: "2#0", include: true, transform: h.file.parts[1].transform },
        { id: `+${BAR}#0`, include: true, transform: h.at(60, 20) }], unplaced: [] } },
    }));
    await open();
    await userEvent.click(await screen.findByRole("button", { name: "Manage" }));
    await userEvent.click(within(screen.getByRole("dialog", { name: "Parts" })).getByRole("button", { name: "Add model to this plate" }));
    const picker = await screen.findByRole("dialog", { name: "Add model to this plate" });
    await userEvent.click(await within(picker).findByRole("button", { name: /Two colours/ }));
    await userEvent.click(within(picker).getByRole("button", { name: "Add 1" }));
    expect(await within(picker).findByRole("alert")).toHaveTextContent("multicolour models cannot be combined yet");
    await userEvent.click(within(picker).getByRole("button", { name: /Two colours/ }));   // untick the refused one
    await userEvent.click(within(picker).getByRole("button", { name: /Bar/ }));
    await userEvent.click(within(picker).getByRole("button", { name: "Add 1" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add model to this plate" })).toBeNull());
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/arrange"))).toBe(true), { timeout: 3000 });
    expect(calls.find((c) => c.url.endsWith("/arrange"))!.body.parts.map((p: { id: string }) => p.id)).toEqual(["1#0", "2#0", `+${BAR}#0`]);
    expect(await screen.findByRole("button", { name: "Remove Bar" })).toBeInTheDocument();
    await userEvent.click(within(screen.getByRole("dialog", { name: "Parts" })).getByRole("button", { name: "Done" }));
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/slices"))).toBe(true));
    expect(post(calls).parts.map((p: { id: string }) => p.id)).toEqual(["1#0", "2#0", `+${BAR}#0`]);
  });

  it("Split into parts makes a new model and opens it; a refusal shows in the sheet", async () => {
    const calls = mockApi(routes({ "POST /api/library/models/m1/plates/1/split": { body: { model: { ...MODEL, id: "p1", name: "box – parts" }, pieces: 3, arranged: true } } }));
    const onOpenModel = vi.fn();
    const { unmount } = render(<PrintSetup model={MODEL} plate={1} status={IDLE} onSliced={() => {}} onOpenModel={onOpenModel} />);
    await userEvent.click(await screen.findByRole("button", { name: "Manage" }));
    await userEvent.click(screen.getByRole("button", { name: "Split into parts" }));
    await waitFor(() => expect(onOpenModel).toHaveBeenCalledWith("p1"));
    expect(calls.find((c) => c.url.endsWith("/split"))!.body).toEqual({ process: PROCESS });
    unmount();
    mockApi(routes({ "POST /api/library/models/m1/plates/1/split": { status: 422, body: { detail: "This model is one solid piece, so there is nothing to split" } } }));
    render(<PrintSetup model={MODEL} plate={1} status={IDLE} onSliced={() => {}} onOpenModel={onOpenModel} />);
    await userEvent.click(await screen.findByRole("button", { name: "Manage" }));
    await userEvent.click(screen.getByRole("button", { name: "Split into parts" }));
    expect(await screen.findByText(/one solid piece/)).toBeInTheDocument();
    expect(onOpenModel).toHaveBeenCalledTimes(1);
  });

  it("Manage skips a part: the count drops and the request sends include false", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open();
    await userEvent.click(await screen.findByRole("button", { name: "Manage" }));
    const sheet = screen.getByRole("dialog", { name: "Parts" });
    await userEvent.click(within(sheet).getByRole("checkbox", { name: "Base" }));
    await userEvent.click(within(sheet).getByRole("button", { name: "Done" }));
    expect(screen.getByText("Parts · 1 of 2")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/slices"))).toBe(true));
    expect(post(calls).parts).toEqual([{ id: "1#0", include: true, transform: h.file.parts[0].transform }, { id: "2#0", include: false, transform: h.file.parts[1].transform }]);
  });

  it("blocks Slice when every part is skipped", async () => {
    mockApi(routes({}, { setup: { parts: [{ id: "1#0", include: false }, { id: "2#0", include: false }] } }));
    await open();
    expect(await screen.findByText("Pick at least one part to print")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Slice" })).toBeDisabled();
  });

  it("Edit 3D opens the editor and a move there is sent with the slice", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open();
    await userEvent.click(await screen.findByRole("button", { name: "Edit 3D" }));
    const editor = screen.getByRole("dialog", { name: "3D editor" });
    await userEvent.click(within(editor).getByRole("tab", { name: "Move" }));
    await userEvent.click(within(editor).getByRole("button", { name: "Move right" }));
    await userEvent.click(within(editor).getByRole("button", { name: "Close editor" }));
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/slices"))).toBe(true));
    expect(post(calls).parts[0].transform.slice(12, 14)).toEqual([15, 50]);
  });

  it("strikes skipped parts and counts only included ones", async () => {
    mockApi(routes({}, { setup: { parts: [{ id: "2#0", include: false }] } }));
    await open();
    expect(await screen.findByText("Parts · 1 of 2")).toBeInTheDocument();
    expect(screen.getByText("Base")).toHaveClass("line-through");
    expect(screen.getByText("Lid")).not.toHaveClass("line-through");
  });

  it("sends bed_level, on by default and off once toggled", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open();
    expect(screen.getByText("On · levels before printing")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(post(calls).bed_level).toBe(true);
    await userEvent.click(screen.getByRole("switch", { name: "Bed levelling" }));
    expect(screen.getByText(/^Off · skips levelling/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith("/slices")).length).toBe(2));
    expect(calls.filter((c) => c.url.endsWith("/slices"))[1].body.bed_level).toBe(false);
  });

  it("bed levelling starts off when StartConfirm last remembered off", async () => {
    localStorage.setItem("printhub.start.bed_level", "0");
    mockApi(routes());
    await open();
    expect(screen.getByRole("switch", { name: "Bed levelling" })).not.toBeChecked();
  });

  it("saves the setup once, 800 ms after the last change", async () => {
    const calls = mockApi(routes());
    await open();
    await userEvent.click(screen.getByRole("radio", { name: /^Display/ }));
    await userEvent.click(screen.getByRole("switch", { name: "Bed levelling" }));
    const puts = () => calls.filter((c) => c.method === "PUT");
    expect(puts()).toHaveLength(0);
    await waitFor(() => expect(puts()).toHaveLength(1), { timeout: 2500 });
    expect(puts()[0].url).toBe("/api/library/models/m1/plates/1/setup");
    expect(puts()[0].body).toMatchObject({ process: DISPLAY, bed_level: false, colour_mode: "multi" });
  });

  it("restores a saved setup (slots, single colour, bed levelling)", async () => {
    mockApi(routes({}, { setup: { slots: { "2": 3 }, bed_level: true, process: PROCESS } }));
    await open();
    expect(screen.getByLabelText("Colour 2 slot")).toHaveValue("3");
    expect(screen.getByRole("switch", { name: "Bed levelling" })).toBeChecked();
  });

  it("'Use them' applies Claude's suggested settings", async () => {
    let fetched = 0;
    const calls = mockApi(routes({
      "GET /api/library/models/m1/defaults": () => {
        fetched++;
        return { body: fetched === 1 ? defaults({ suggested_newer: true }) : defaults({ overrides: { ...PRESET, wall_loops: 6 }, process: "0.12 Fine", preset_values: PRESET }) };
      },
    }));
    await open();
    expect(screen.getByText("Claude suggested new settings")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use them" }));
    await waitFor(() => expect(screen.queryByText("Claude suggested new settings")).toBeNull());
    expect(screen.getByLabelText("Process")).toHaveValue("0.12 Fine");
    expect(screen.getByText(/^1 change · .*6 walls/)).toBeInTheDocument();
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.body).not.toHaveProperty("process");
    expect(put.body).not.toHaveProperty("overrides");
  });

  it("warns when a slot holds a different material than the file wants", async () => {
    mockApi(routes());
    const petg = { ...IDLE, canvas: IDLE.canvas.map((c) => ({ ...c, material: "PETG" })) };
    await open(1, petg);
    expect(screen.getAllByText(/has PETG; the file wants PLA/).length).toBeGreaterThan(0);
  });

  it("sends the smooth build plate when chosen", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open(1, IDLE, vi.fn());
    await userEvent.click(screen.getByRole("radio", { name: "Smooth" }));
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(post(calls)).toMatchObject({ plate_type: "smooth" }));
  });

  it("an STL offers Auto-orient, off by default, and sends orient once switched on", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open(1, IDLE, vi.fn(), STL_MODEL);
    const tg = screen.getByRole("switch", { name: "Auto-orient" });
    expect(tg).toHaveAttribute("aria-checked", "false");
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(post(calls)).not.toHaveProperty("orient"));
  });

  it("Auto-orient on is carried in the request", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open(1, IDLE, vi.fn(), STL_MODEL);
    await userEvent.click(screen.getByRole("switch", { name: "Auto-orient" }));
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(post(calls)).toMatchObject({ orient: true }));
  });

  it("a 3MF has no Auto-orient (its plates are already laid out)", async () => {
    mockApi(routes());
    await open();
    expect(screen.queryByRole("switch", { name: "Auto-orient" })).toBeNull();
  });

  // the slot logic carried over from SliceSettings
  it("preselects white to slot 1 and black to slot 2, and posts the request", async () => {
    const calls = mockApi(routes(sliceRoute));
    const onSliced = vi.fn();
    await open(1, IDLE, onSliced);
    expect(screen.getByLabelText("Colour 1 slot")).toHaveValue("0");
    expect(screen.getByLabelText("Colour 2 slot")).toHaveValue("1");
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(onSliced).toHaveBeenCalledWith(ROW));
    expect(post(calls)).toEqual({ plate: 1, process: PROCESS, overrides: {}, slots: { "1": 0, "2": 1 }, bed_level: true, plate_type: "textured", profiles: {} });
  });

  it("sends a hand-picked filament profile for a slot", async () => {
    const calls = mockApi(routes({
      ...sliceRoute,
      "GET /api/library/filaments": { body: { auto: { "0": "Elegoo PLA @ECC2" },
        profiles: [{ name: "Unveil Matte PLA – White", material: "PLA", nozzle: 215, bed: 55, own: true },
                   { name: "Elegoo PLA @ECC2", material: "PLA", nozzle: 210, bed: 60, own: false }] } },
    }));
    await open();
    await userEvent.selectOptions(await screen.findByLabelText("Filament profile for slot 1"), "Unveil Matte PLA – White");
    expect(screen.getByText(/215 °C nozzle · 55 °C bed/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(post(calls).profiles).toEqual({ "0": "Unveil Matte PLA – White" });
  });

  it("sends a changed slot", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open();
    await userEvent.selectOptions(screen.getByLabelText("Colour 2 slot"), "3");
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(post(calls).slots).toEqual({ "1": 0, "2": 3 });
  });

  it("names slots by colour, not by repeating PLA", async () => {
    mockApi(routes());
    await open();
    const sel = screen.getByLabelText("Colour 1 slot");
    expect(sel.textContent).not.toMatch(/PLA PLA/);
    expect(sel.textContent).toMatch(/Slot 1 · White PLA/);
  });

  it("shows which colours share a slot", async () => {
    mockApi(routes());
    await open(2);
    await userEvent.selectOptions(screen.getByLabelText("Colour 3 slot"), "0");
    expect(screen.getByText("Slot 1 prints colours 1 and 3")).toBeInTheDocument();
  });

  it("offline: the slots as last seen, with their colours, and Slice still enabled", async () => {
    mockApi(routes());
    await open(1, { ...OFFLINE, canvas_seen: todayAt930() });
    expect(screen.getByText("Printer off: slots as last seen 9:30 AM")).toBeInTheDocument();
    expect(screen.queryByText("Printer offline: slots shown without colours")).toBeNull();
    expect(screen.getByRole("button", { name: "Slice" })).toBeEnabled();
  });

  it("offline with no slots ever seen: slots without colours, Slice still enabled", async () => {
    mockApi(routes());
    await open(1, { ...OFFLINE, canvas: [] });
    expect(screen.getByText("Printer offline: slots shown without colours")).toBeInTheDocument();
    expect(screen.getAllByRole("option", { name: "Slot 1" }).length).toBe(2);
    expect(screen.getByRole("button", { name: "Slice" })).toBeEnabled();
  });

  it("shows a server 400 as an error", async () => {
    mockApi(routes({ "POST /api/library/models/m1/slices": { status: 400, body: { detail: "layer_height must be 0.08-0.32" } } }));
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("layer_height must be 0.08-0.32");
  });

  it("phone: the plate view is stacked above the controls", async () => {
    setDesktop(false);
    mockApi(routes());
    await open();
    await screen.findByTestId("plate-view");
    expect(screen.queryByTestId("plate-column")).toBeNull();
  });

  it("desktop: the plate view is in the left column, the controls in the right", async () => {
    setDesktop(true);
    mockApi(routes());
    await open();
    const left = await screen.findByTestId("plate-column");
    const right = screen.getByTestId("controls-column");
    expect(within(left).getByTestId("plate-view")).toBeInTheDocument();
    expect(within(right).getByRole("button", { name: "Slice" })).toBeInTheDocument();
    expect(within(right).queryByTestId("plate-view")).toBeNull();
  });

  it("shows an error when the preset values for a new process cannot be loaded", async () => {
    mockApi(routes({ "GET /api/settings/preset-values": { status: 500, body: { detail: "preset gone" } } }));
    await open();
    await userEvent.selectOptions(screen.getByLabelText("Process"), "0.12 Fine");
    expect(await screen.findByRole("alert")).toHaveTextContent("preset gone");
  });

  it("shows an error when saving the setup fails", async () => {
    mockApi(routes({ "PUT /api/library/models/m1/plates/1/setup": { status: 500, body: { detail: "disk full" } } }));
    await open();
    await userEvent.click(screen.getByRole("switch", { name: "Bed levelling" }));
    expect(await screen.findByRole("alert", {}, { timeout: 2500 })).toHaveTextContent("disk full");
  });

});

/** local ISO time today at 9:30, as the server writes canvas_seen */
function todayAt930() { const d = new Date(); const p = (n: number) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T09:30:00`; }

describe("the designer's painted supports", () => {
  const MARKED: Model = { ...MODEL, info: { ...MODEL.info!, plates: MODEL.info!.plates.map((p) => ({ ...p, support_marks: p.index === 1 })) } };
  const marks = () => screen.queryByRole("switch", { name: "Use designer's painted supports" });

  const ON = { setup: { overrides: { supports: true } } };

  it("are offered, on, once Supports is on", async () => {
    const calls = mockApi(routes(sliceRoute));
    await open(1, IDLE, () => {}, MARKED);
    expect(marks()).toBeNull();
    expect(screen.getByText("Off · has painted supports")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("switch", { name: "Supports" }));
    expect(marks()).toBeChecked();
    expect(screen.queryByText(/has painted supports/)).toBeNull();
    expect(screen.getByText("This model has hand-painted support areas")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(post(calls).keep_support_marks).toBe(true));
  });

  it("are neither shown nor sent on a plate without any", async () => {
    const calls = mockApi(routes(sliceRoute, ON));
    await open();
    expect(marks()).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(post(calls)).not.toHaveProperty("keep_support_marks"));
  });

  it("can be switched off, which is remembered for the plate", async () => {
    const calls = mockApi(routes(sliceRoute, ON));
    await open(1, IDLE, () => {}, MARKED);
    await userEvent.click(marks()!);
    expect(marks()).not.toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Slice" }));
    await waitFor(() => expect(post(calls).keep_support_marks).toBe(false));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body.keep_support_marks).toBe(false), { timeout: 2000 });
  });

  it("stay off when they were saved off", async () => {
    mockApi(routes({}, { setup: { ...ON.setup, keep_support_marks: false } }));
    await open(1, IDLE, () => {}, MARKED);
    expect(marks()).not.toBeChecked();
  });

  it("are offered when a model added to the plate has them", async () => {
    const { loadFlat } = await import("../editor/parts");
    vi.mocked(loadFlat).mockResolvedValueOnce({ ...h.flat, support_marks: true } as never);
    mockApi(routes({}, { setup: { ...ON.setup, parts: [{ id: "1#0", include: true }, { id: "+aaaaaaaaaaaa#0", include: true, transform: h.at(50, 50) }] } }));
    await open();
    await waitFor(() => expect(marks()).toBeChecked());
  });

  const COVERAGE = { ...SPEC, settings: [...SPEC.settings, { id: "support_coverage", group: "support", label: "Support areas", kind: "choice", unit: "", min: null, max: null, step: null,
    choices: [["auto", "Auto"], ["critical", "Critical only"], ["painted", "Painted only"]] }] };
  // [what the marks say, the size of the marked face in mm, warned?]: a speck of "support here" is a slip of the brush
  it.each([[2, 10, true], [1, 10, false], [1, 0.05, true], [3, 0.05, false]])("marks of kind %i, %f mm: warns that there would be no supports: %s", async (state, mm, warns) => {
    const { loadMarks } = await import("../editor/parts");
    vi.mocked(loadMarks).mockResolvedValueOnce({ ...h.file, colours: new Uint8Array([2, state]), positions: new Float32Array([0, 0, 0, 9, 0, 0, 0, 9, 0, 0, 0, 0, mm, 0, 0, 0, mm, 0]) } as never);
    mockApi({ ...routes({}, { ...ON, overrides: { ...PRESET, support_coverage: "auto" }, preset_values: { ...PRESET, support_coverage: "auto" } }), "GET /api/settings/spec": { body: COVERAGE } });
    await open(1, IDLE, () => {}, MARKED);
    await waitFor(() => expect(screen.getByTestId("plate-view").dataset.marks).not.toBe("null"));
    await userEvent.click(screen.getByRole("button", { name: "Supports settings" }));
    const sheet = screen.getByRole("dialog", { name: "Advanced settings" });
    expect(within(sheet).getByRole("combobox", { name: "Support areas" })).toHaveTextContent("Auto + painted");
    expect(within(sheet).getByRole("option", { name: "Critical + painted" })).toBeInTheDocument();
    expect(within(sheet).getByText(`Based on the ${PROCESS} preset`)).toBeInTheDocument();
    expect(!!within(sheet).queryByText(/gives you no supports/)).toBe(warns);
  });

  it("show Auto again when they are switched off under Painted only, as the slicer will do", async () => {
    mockApi(routes({}, { setup: { overrides: { supports: true, support_style: "trees", support_coverage: "painted" } } }));
    await open(1, IDLE, () => {}, MARKED);
    expect(screen.getByText("On · Trees · only where painted")).toBeInTheDocument();
    await userEvent.click(marks()!);
    expect(screen.getByText("On · Trees")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Supports settings" }));
    expect(screen.queryByText(/only where painted/i)).toBeNull();
  });

  it("are drawn on the 3D plate while they are in use", async () => {
    mockApi(routes({}, ON));
    await open(1, IDLE, () => {}, MARKED);
    const drawn = () => JSON.parse(screen.getByTestId("plate-view").dataset.marks!);
    await waitFor(() => expect(drawn()).toEqual({ base: { url: "/api/library/models/m1/plates/1/marks" }, added: {} }));
    await userEvent.click(marks()!);
    expect(drawn()).toBeNull();
    await userEvent.click(marks()!);
    expect(drawn()).not.toBeNull();
    await userEvent.click(screen.getByRole("switch", { name: "Supports" }));
    expect(drawn()).toBeNull();
  });

  it("of an added model are drawn too", async () => {
    const { loadFlat } = await import("../editor/parts");
    vi.mocked(loadFlat).mockResolvedValueOnce({ ...h.flat, support_marks: true } as never);
    mockApi(routes({}, { setup: { ...ON.setup, parts: [{ id: "1#0", include: true }, { id: "+aaaaaaaaaaaa#0", include: true, transform: h.at(50, 50) }] } }));
    await open();
    await waitFor(() => expect(JSON.parse(screen.getByTestId("plate-view").dataset.marks!))
      .toEqual({ added: { aaaaaaaaaaaa: { url: "/api/library/models/aaaaaaaaaaaa/flat/marks" } } }));
  });
});
